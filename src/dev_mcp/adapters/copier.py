"""Inspect Copier metadata without executing Copier, Jinja, hooks or migrations."""

import fnmatch
import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, urlunsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from ruamel.yaml import YAML

from ..adapter_models import AdapterCapability
from ..config import load_project
from ..copier_models import (
    AnswerInventory,
    CompatibilityCheck,
    CopierPlan,
    Feature,
    FeatureDependencies,
    FeatureDependency,
    FeatureInventory,
    FileComparison,
    Provenance,
    Question,
    TemplateComparison,
    TemplateDocs,
    TemplateDoctor,
    TemplateDocument,
    TemplateVersion,
    VersionInventory,
)
from ..models import Project

CONFIG_NAMES = ("copier.yml", "copier.yaml")
MAX_DOC = 1024 * 1024
MAX_FILES = 10000
DOCS = "https://copier.readthedocs.io/en/stable/"
SENSITIVE = re.compile(
    r"secret|password|passwd|token|credential|api.?key|private.?key|auth|connection.?string", re.I
)


# Keep relative path behavior consistent across callers.
def relative_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise ValueError("Expected a workspace-relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in value:
        raise ValueError("Path escapes the selected directory")
    return path.as_posix()


# Keep safe file behavior consistent across callers.
def safe_file(root: Path, value: str) -> Path:
    path = root / relative_path(value)
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or resolved != path:
        raise ValueError("Symlink or path outside selected directory")
    return path


# Keep small read behavior consistent across callers.
def small_read(path: Path, limit: int = MAX_DOC) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File exceeds inspection size limit")
    return data


# Keep yaml mapping behavior consistent across callers.
def yaml_mapping(raw: bytes) -> dict:
    parser = YAML(typ="safe")
    parser.allow_duplicate_keys = False
    result = {}
    for doc in parser.load_all(raw.decode("utf-8-sig")):
        if doc is None:
            continue
        if not isinstance(doc, dict) or not all(isinstance(key, str) for key in doc):
            raise ValueError("Copier YAML must contain string-key mappings")
        for key, value in doc.items():
            if (
                key in {"_exclude", "_skip_if_exists", "_jinja_extensions", "_secret_questions"}
                and isinstance(result.get(key), list)
                and isinstance(value, list)
            ):
                result[key] += value
            else:
                result[key] = value
    return result


# Keep source display behavior consistent across callers.
def source_display(value) -> str | None:
    if not isinstance(value, str):
        return None
    if "://" in value:
        try:
            parts = urlsplit(value)
            host = parts.hostname
            if not host:
                return "[source omitted]"
            if ":" in host:
                host = f"[{host}]"
            port = f":{parts.port}" if parts.port else ""
            return urlunsplit((parts.scheme, host + port, parts.path, "", ""))
        except ValueError:
            return "[source omitted]"
    return value[:500]


# Keep answers behavior consistent across callers.
def answers(project: Project) -> tuple[str | None, dict]:
    config = load_project(project.root)
    value = config.copier_answers_file or ".copier-answers.yml"
    path = safe_file(project.root, value)
    if not path.is_file() and not config.copier_answers_file:
        alternate = safe_file(project.root, ".copier-answers.yaml")
        if alternate.is_file():
            path = alternate
    if not path.is_file():
        return None, {}
    return path.relative_to(project.root).as_posix(), yaml_mapping(small_read(path))


# Keep template root behavior consistent across callers.
def template_root(project: Project, template: str | None = None) -> Path | None:
    configured = template or load_project(project.root).copier_template
    if configured:
        path = Path(configured).expanduser()
        path = (project.root / path).resolve(strict=True)
        if not path.is_dir():
            raise ValueError("Template must be an existing local directory")
        return path
    if any((project.root / name).is_file() for name in CONFIG_NAMES):
        return project.root
    return None


# Keep git behavior consistent across callers.
def git(root: Path, *args: str, required: bool = True) -> bytes | None:
    executable = shutil.which("git")
    if executable is None:
        if required:
            raise ValueError("Git is required for local template version inspection")
        return None
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    try:
        proc = subprocess.run(
            [
                executable,
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "protocol.allow=never",
                "-C",
                str(root),
                *args,
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        if required:
            raise ValueError("Local Git inspection failed") from None
        return None
    if proc.returncode:
        if required:
            raise ValueError("Local Git object or reference is unavailable")
        return None
    return proc.stdout


# Keep revision behavior consistent across callers.
def revision(root: Path, ref: str) -> str | None:
    if (
        not isinstance(ref, str)
        or not ref
        or len(ref) > 200
        or ref.startswith("-")
        or not re.fullmatch(r"[A-Za-z0-9._/+~-]+", ref)
    ):
        return None
    output = git(
        root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}", required=False
    )
    return output.decode("ascii").strip() if output else None


@dataclass(frozen=True)
class Snapshot:
    root: Path
    commit: str | None = None

    # Keep read behavior consistent across callers.
    def read(self, path: str, limit: int = MAX_DOC) -> bytes:
        path = relative_path(path)
        if self.commit is None:
            return small_read(safe_file(self.root, path), limit)
        obj = f"{self.commit}:{path}"
        size = git(self.root, "cat-file", "-s", obj)
        if int(size) > limit:
            raise ValueError("Git blob exceeds inspection size limit")
        return git(self.root, "cat-file", "blob", obj)

    # Keep config behavior consistent across callers.
    def config(self) -> tuple[str, dict]:
        for name in CONFIG_NAMES:
            if self.commit is None and not (self.root / name).is_file():
                continue
            if (
                self.commit
                and git(self.root, "cat-file", "-e", f"{self.commit}:{name}", required=False)
                is None
            ):
                continue
            try:
                return name, yaml_mapping(self.read(name))
            except Exception as exc:
                raise ValueError(
                    f"Cannot statically parse {name}: {type(exc).__name__}; YAML includes or custom tags require manual review"
                ) from None
        raise ValueError("Local template has no copier.yml or copier.yaml at selected revision")


# Keep provenance behavior consistent across callers.
def provenance(project: Project, template: str | None = None) -> Provenance:
    file, data = answers(project)
    root = template_root(project, template)
    source = source_display(data.get("_src_path"))
    ref = data.get("_commit")
    result = Provenance(
        project_id=project.id,
        kind="generated" if file else "template" if root == project.root else "unknown",
        answers_file=file,
        source=source,
        recorded_ref=ref if isinstance(ref, str) else None,
        local_template=str(root) if root else None,
    )
    if root:
        result.config_file = next((name for name in CONFIG_NAMES if (root / name).is_file()), None)
    if file and not root:
        result.warnings.append(
            "No local template selected; supply template or configure copier_template. No remote lookup performed."
        )
    if file and (not source or not result.recorded_ref):
        result.warnings.append("Incomplete recorded Copier provenance")
    return result


# Keep snapshot behavior consistent across callers.
def snapshot(project: Project, template: str | None = None, ref: str | None = None) -> Snapshot:
    root = template_root(project, template)
    if root is None:
        raise ValueError("Select an existing local template with template or copier_template")
    _, data = answers(project)
    chosen = ref or data.get("_commit")
    if chosen:
        top = git(root, "rev-parse", "--show-toplevel", required=False)
        if not top or Path(os.fsdecode(top).strip()).resolve() != root:
            raise ValueError("Template must be the root of its local Git checkout")
        commit = revision(root, chosen)
        if commit is None:
            raise ValueError(
                "Requested template revision not available locally; refusing to substitute current files"
            )
        return Snapshot(root, commit)
    return Snapshot(root)


class CopierAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        file, _ = answers(project)
        if file or any((project.root / name).is_file() for name in CONFIG_NAMES):
            return AdapterCapability(
                name="copier",
                operations=[
                    "template_origin",
                    "template_answers",
                    "template_features",
                    "template_status",
                    "template_compare",
                    "template_dependencies",
                    "template_docs",
                    "template_doctor",
                    "plan_generation",
                    "plan_update",
                ],
                evidence=[file or "Copier configuration"],
            )
        return None


# Keep dynamic behavior consistent across callers.
def dynamic(value) -> bool:
    return isinstance(value, str) and any(mark in value for mark in ("{{", "{%", "{#"))


# Keep safe value behavior consistent across callers.
def safe_value(value):
    if isinstance(value, str):
        if "://" in value or "token=" in value.lower() or len(value) > 200:
            return "[omitted]"
        return value
    return value if isinstance(value, (bool, int, float)) else None


# Keep questions behavior consistent across callers.
def questions(
    project: Project, template: str | None = None, ref: str | None = None
) -> AnswerInventory:
    origin = provenance(project, template)
    _, data = answers(project)
    result = AnswerInventory(project_id=project.id, provenance=origin)
    definitions = {}
    secret_names = set()
    if origin.local_template:
        try:
            _, definitions = snapshot(project, template, ref).config()
            result.schema_available = True
            secret_names = set(definitions.get("_secret_questions") or [])
        except (ValueError, TypeError, OSError) as exc:
            result.warnings.append(str(exc))
    keys = sorted({key for key in (*definitions, *data) if not key.startswith("_")})
    result.answer_keys = [key for key in keys if key in data][:200]
    for key in keys[:200]:
        raw = definitions.get(key)
        definition = (
            raw if isinstance(raw, dict) else {"default": raw} if key in definitions else {}
        )
        secret = bool(SENSITIVE.search(key) or key in secret_names or definition.get("secret"))
        default = definition.get("default")
        choices = definition.get("choices")
        # Unknown/custom questions are not trusted to identify secret values.
        reveal = not secret and key in definitions
        value = data.get(key)
        row = Question(
            name=key,
            type=str(definition["type"]) if "type" in definition else None,
            answered=key in data,
            secret=secret,
            has_default="default" in definition,
            dynamic_default=dynamic(default),
            conditional=definition.get("when", True) is not True,
            value=safe_value(value) if reveal or (isinstance(value, bool) and not secret) else None,
            default=safe_value(default) if reveal and not dynamic(default) else None,
        )
        if reveal and isinstance(choices, list):
            row.choices = [
                str(item)[:100]
                for item in choices[:30]
                if isinstance(item, (str, int, bool)) and not dynamic(item)
            ]
        result.questions.append(row)
    result.truncated = len(keys) > 200
    result.warnings.append(
        "Literal metadata only; secret values, unknown non-boolean answers and structured values are omitted."
    )
    return result


# Keep features behavior consistent across callers.
def features(
    project: Project, template: str | None = None, ref: str | None = None
) -> FeatureInventory:
    info = questions(project, template, ref)
    result = FeatureInventory(
        project_id=project.id, warnings=info.warnings, truncated=info.truncated
    )
    for question in info.questions:
        if question.secret or not (
            question.name.startswith(("enable_", "with_", "use_"))
            or question.type == "bool"
            or isinstance(question.value, bool)
        ):
            continue
        if isinstance(question.value, bool):
            row = Feature(name=question.name, enabled=question.value, source="answer")
        elif (
            not question.answered
            and not question.conditional
            and isinstance(question.default, bool)
        ):
            row = Feature(name=question.name, enabled=question.default, source="default")
        else:
            row = Feature(name=question.name, source="unknown")
        result.features.append(row)
    return result


# Keep parsed version behavior consistent across callers.
def parsed_version(value: str | None) -> Version | None:
    if not value:
        return None
    try:
        return Version(value)
    except InvalidVersion:
        return None


# Keep remote identity behavior consistent across callers.
def remote_identity(value: str) -> str | None:
    if value.startswith("gh:"):
        value = "https://github.com/" + value[3:]
    if value.startswith("gl:"):
        value = "https://gitlab.com/" + value[3:]
    if "://" in value:
        try:
            parts = urlsplit(value)
            if parts.hostname and parts.path:
                return parts.hostname.lower() + "/" + parts.path.strip("/").removesuffix(".git")
        except ValueError:
            return None
    match = re.fullmatch(r"(?:[^@\s]+@)?([A-Za-z0-9.-]+):([^\s]+)", value)
    if match:
        return match[1].lower() + "/" + match[2].strip("/").removesuffix(".git")
    return None


# Keep source matches behavior consistent across callers.
def source_matches(project: Project, root: Path, source: str | None) -> bool | None:
    if not source:
        return None
    if Path(source).is_absolute():
        return Path(source).resolve() == root
    expected = remote_identity(source)
    raw = git(root, "config", "--get", "remote.origin.url", required=False)
    actual = remote_identity(os.fsdecode(raw).strip()) if raw else None
    return expected == actual if expected and actual else None


# Keep version metadata behavior consistent across callers.
def version_metadata(project: Project, template: str | None = None) -> VersionInventory:
    origin = provenance(project, template)
    result = VersionInventory(project_id=project.id, provenance=origin)
    if not origin.local_template:
        result.warnings.append("No local template; remote versions are unknown.")
        return result
    root = Path(origin.local_template)
    top = git(root, "rev-parse", "--show-toplevel", required=False)
    if not top or Path(os.fsdecode(top).strip()).resolve() != root:
        result.warnings.append("Template is not the root of a local Git checkout.")
        return result
    result.checkout_commit = revision(root, "HEAD")
    result.source_matches = source_matches(project, root, origin.source)
    if result.source_matches is False:
        result.warnings.append("Selected local template source differs from recorded provenance.")
    elif origin.source and result.source_matches is None:
        result.warnings.append("Local template source identity could not be confirmed.")
    if origin.recorded_ref:
        result.recorded_commit = revision(root, origin.recorded_ref)
        if result.recorded_commit:
            version = parsed_version(origin.recorded_ref)
            if version is not None:
                result.recorded_version = str(version)
        else:
            result.warnings.append("Recorded revision is unavailable locally.")
    raw = git(
        root,
        "for-each-ref",
        "--format=%(refname:strip=2)%09%(objectname)%09%(*objectname)",
        "refs/tags",
    )
    tags = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            continue
        tag, object_id, peeled = fields
        version = parsed_version(tag)
        if version is not None:
            tags.append((version, tag, peeled or object_id))
    tags.sort(reverse=True)
    result.tags = [
        TemplateVersion(
            tag=tag,
            version=str(version),
            prerelease=version.is_prerelease or version.is_devrelease,
            commit=commit,
        )
        for version, tag, commit in tags[:100]
    ]
    result.truncated = len(tags) > 100
    if result.recorded_commit and result.recorded_version is None:
        equivalent = [version for version, _, commit in tags if commit == result.recorded_commit]
        if equivalent:
            result.recorded_version = str(equivalent[0])
    stable = [
        (version, tag)
        for version, tag, _ in tags
        if not version.is_prerelease and not version.is_devrelease
    ]
    if stable:
        result.latest_local_stable = stable[0][1]
    return result


# Keep template status behavior consistent across callers.
def template_status(project: Project, template: str | None = None) -> VersionInventory:
    result = version_metadata(project, template)
    recorded = parsed_version(result.recorded_version)
    latest = parsed_version(result.latest_local_stable)
    if result.source_matches is False:
        result.warnings.append("Update status unknown because template source does not match.")
    elif recorded is not None and latest is not None:
        result.update = (
            "available" if latest > recorded else "ahead" if latest < recorded else "current"
        )
    elif result.recorded_commit:
        latest_commit = next(
            (row.commit for row in result.tags if row.tag == result.latest_local_stable), None
        )
        if latest_commit == result.recorded_commit:
            result.update = "current"
    result.warnings.append(
        "Only locally present Git tags were inspected; no fetch or remote latest-version claim."
    )
    return result


SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "coverage",
}
DEFAULT_EXCLUDES = {"copier.yml", "copier.yaml", ".git", ".DS_Store", "__pycache__"}


# Keep file inventory behavior consistent across callers.
def file_inventory(snap: Snapshot, prefix: str = ".") -> tuple[list[str], bool]:
    prefix = relative_path(prefix)
    prefix_path = "" if prefix == "." else prefix + "/"
    values = []
    scanned = 0
    if snap.commit:
        raw = git(snap.root, "ls-tree", "-r", "-z", snap.commit, "--", prefix)
        for record in raw.split(b"\0"):
            if not record:
                continue
            scanned += 1
            if scanned > MAX_FILES:
                return sorted(values), True
            header, _, path = record.partition(b"\t")
            if header.split(b" ")[0] not in {b"100644", b"100755"}:
                continue
            path = os.fsdecode(path)
            if path.startswith(prefix_path):
                values.append(path)
    else:
        root = safe_file(snap.root, prefix)
        if not root.is_dir():
            raise ValueError("Template subdirectory is unavailable")
        for directory, dirs, files in os.walk(root, followlinks=False):
            base = Path(directory)
            dirs[:] = sorted(
                name
                for name in dirs
                if name not in SKIP_DIRS
                and not (base / name).is_symlink()
                and not getattr(base / name, "is_junction", lambda: False)()
            )
            scanned += len(dirs) + len(files)
            if scanned > MAX_FILES:
                return sorted(values), True
            for name in sorted(files):
                path = base / name
                if path.is_file() and not path.is_symlink() and path.resolve() == path:
                    values.append(path.relative_to(snap.root).as_posix())
    return sorted(values), False


# Keep template layout behavior consistent across callers.
def template_layout(snap: Snapshot, config: dict):
    prefix = config.get("_subdirectory", ".") or "."
    suffix = config.get("_templates_suffix", ".jinja")
    if not isinstance(prefix, str) or dynamic(prefix) or not isinstance(suffix, str):
        raise ValueError("Dynamic template layout requires actual Copier rendering")
    prefix = relative_path(prefix)
    excludes = config.get("_exclude", []) or []
    if not isinstance(excludes, list) or any(not isinstance(item, str) for item in excludes):
        raise ValueError("Invalid template exclusions")
    paths, truncated = file_inventory(snap, prefix)
    entries = []
    prefix_path = "" if prefix == "." else prefix + "/"
    for path in paths:
        relative = path.removeprefix(prefix_path)
        parts = PurePosixPath(relative).parts
        if any(part in SKIP_DIRS or part in DEFAULT_EXCLUDES for part in parts):
            continue
        if any(
            fnmatch.fnmatchcase(relative, pattern)
            or fnmatch.fnmatchcase(PurePosixPath(relative).name, pattern)
            for pattern in excludes
            if not pattern.startswith("!") and not dynamic(pattern)
        ):
            continue
        templated = not suffix or relative.endswith(suffix)
        destination = relative.removesuffix(suffix) if suffix and templated else relative
        entries.append((path, destination, templated or dynamic(destination)))
    return entries, truncated


# Keep compare structure behavior consistent across callers.
def compare_structure(
    project: Project, template: str | None = None, ref: str | None = None, limit: int = 100
) -> TemplateComparison:
    if not 1 <= limit <= 200:
        raise ValueError("limit must be 1–200")
    snap = snapshot(project, template, ref)
    _, config = snap.config()
    entries, truncated = template_layout(snap, config)
    result = TemplateComparison(
        project_id=project.id,
        baseline_commit=snap.commit,
        baseline="selected" if ref else "recorded" if snap.commit else "working-tree",
        truncated=truncated,
    )
    mapped = set()
    for source, dest, templated in entries:
        if dynamic(dest):
            item = FileComparison(path=dest, template_path=source, status="dynamic")
        else:
            mapped.add(dest)
            try:
                path = safe_file(project.root, dest)
                state = "present" if path.is_file() else "missing"
                if templated:
                    state = "dynamic"
                item = FileComparison(
                    path=dest, template_path=source, status=state, exists=path.is_file()
                )
            except ValueError:
                item = FileComparison(path=dest, template_path=source, status="unknown")
        result.files.append(item)
    actual, incomplete = file_inventory(Snapshot(project.root))
    result.truncated |= incomplete
    for path in actual:
        if path not in mapped and path not in {
            ".copier-answers.yml",
            ".copier-answers.yaml",
            ".dev-mcp.yml",
        }:
            result.files.append(FileComparison(path=path, status="extra_candidate"))
    # Compare only literal, non-rendered files. Never claim a modified Jinja file
    # is a customization without an actual rendered baseline.
    for item in result.files:
        if item.status != "present" or not item.template_path:
            continue
        try:
            expected = snap.read(item.template_path)
            current = small_read(safe_file(project.root, item.path))
            item.status = "identical" if current == expected else "modified"
        except (ValueError, OSError):
            item.status = "unknown"
    for item in result.files:
        result.counts[item.status] = result.counts.get(item.status, 0) + 1
    result.files.sort(key=lambda item: (item.status not in {"modified", "missing"}, item.path))
    result.truncated |= len(result.files) > limit
    result.files = result.files[:limit]
    result.warnings.append(
        "Static layout comparison only; rendered paths, exclusions and feature-dependent output may differ."
    )
    result.warnings.append(
        "Modified literal files and extra paths are customization candidates, not proof of user edits."
    )
    return result


BLOCK = re.compile(r"\{%-?\s*(if|elif|else|endif)\b\s*(.*?)\s*-?%\}", re.S)
DEPENDENCY = re.compile(
    r"['\x22]([A-Za-z0-9_@][A-Za-z0-9_.@/+-]*(?:\[[A-Za-z0-9_,.-]+\])?)(?:[<>=!~^][^'\x22\n]*)?['\x22]"
)
NODE_KEY = re.compile(r"['\x22]((?:@[\w.-]+/)?[\w.-]+)['\x22]\s*:\s*['\x22]")


# Keep declared dependencies behavior consistent across callers.
def declared_dependencies(project: Project) -> dict[str, set[str]]:
    result = {"python": set(), "node": set()}
    try:
        path = safe_file(project.root, "pyproject.toml")
        if path.is_file():
            data = tomllib.loads(small_read(path).decode("utf-8"))
            groups = [data.get("project", {}).get("dependencies", [])]
            groups.extend(data.get("dependency-groups", {}).values())
            groups.extend(data.get("project", {}).get("optional-dependencies", {}).values())
            for group in groups:
                for raw in group if isinstance(group, list) else []:
                    if isinstance(raw, str):
                        try:
                            result["python"].add(canonicalize_name(Requirement(raw).name))
                        except InvalidRequirement:
                            pass
    except (OSError, ValueError, TypeError):
        pass
    for value in ("package.json", "frontend/package.json"):
        try:
            path = safe_file(project.root, value)
            if path.is_file():
                data = json.loads(small_read(path))
                for key in (
                    "dependencies",
                    "devDependencies",
                    "optionalDependencies",
                    "peerDependencies",
                ):
                    result["node"].update(data.get(key, {}))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return result


# Keep feature dependencies behavior consistent across callers.
def feature_dependencies(
    project: Project, template: str | None = None, ref: str | None = None
) -> FeatureDependencies:
    snap = snapshot(project, template, ref)
    _, config = snap.config()
    layout, truncated = template_layout(snap, config)
    state = {row.name: row.enabled for row in features(project, template, ref).features}
    result = FeatureDependencies(project_id=project.id, truncated=truncated)
    declared = declared_dependencies(project)
    seen = set()
    for path, destination, _ in layout:
        basename = PurePosixPath(destination).name
        if basename not in {"pyproject.toml", "package.json"}:
            continue
        ecosystem = "python" if basename == "pyproject.toml" else "node"
        try:
            content = snap.read(path).decode("utf-8")
        except (OSError, ValueError, UnicodeError):
            result.warnings.append(f"Could not inspect dependency template: {path}")
            continue
        guards: list[str] = []
        cursor = 0

        # Inspect segment in a single reusable operation.
        def inspect_segment(segment, offset):
            if not guards:
                return
            # Only simple positive/negative boolean guards are attributable.
            for guard in guards:
                match = re.fullmatch(r"(not\s+)?([A-Za-z_]\w*)", guard)
                if not match or match[2] not in state:
                    continue
                for item in (DEPENDENCY if ecosystem == "python" else NODE_KEY).finditer(segment):
                    if ecosystem == "python":
                        name = canonicalize_name(item[1].split("[", 1)[0])
                    else:
                        name = item[1]
                    if name in {
                        "dependencies",
                        "devDependencies",
                        "optionalDependencies",
                        "peerDependencies",
                    }:
                        continue
                    line = content.count("\n", 0, offset + item.start()) + 1
                    key = (match[2], name, path, line)
                    if key in seen:
                        continue
                    if len(result.dependencies) >= 200:
                        result.truncated = True
                        return
                    seen.add(key)
                    result.dependencies.append(
                        FeatureDependency(
                            feature=match[2],
                            name=name,
                            ecosystem=ecosystem,
                            template_path=path,
                            line=line,
                            condition=guard,
                            enabled=state[match[2]],
                            declared_in_project=name in declared[ecosystem]
                            if not dynamic(destination)
                            else None,
                        )
                    )

        for block in BLOCK.finditer(content):
            inspect_segment(content[cursor : block.start()], cursor)
            action, condition = block[1], block[2].strip()
            if action == "if":
                guards.append(condition)
            elif action in {"elif", "else"} and guards:
                # An elif/else branch also depends on earlier conditions; do not guess.
                guards[-1] = "[complex branch]"
            elif action == "endif" and guards:
                guards.pop()
            cursor = block.end()
        inspect_segment(content[cursor:], cursor)
    result.warnings.append(
        "Lexical dependency candidates from simple Jinja guards; not rendered dependency sets or lock resolution."
    )
    return result


# Keep template docs behavior consistent across callers.
def template_docs(
    project: Project, template: str | None = None, ref: str | None = None
) -> TemplateDocs:
    result = TemplateDocs(project_id=project.id)
    snapshots = [("project", Snapshot(project.root))]
    if template_root(project, template):
        try:
            snapshots.append(("template", snapshot(project, template, ref)))
        except ValueError as exc:
            result.warnings.append(str(exc))
    for scope, snap in snapshots:
        files, truncated = file_inventory(snap)
        result.truncated |= truncated
        for path in files:
            name = PurePosixPath(path).name.lower()
            if name in {"agents.md", "claude.md", "agents.md.jinja", "claude.md.jinja"}:
                kind = "instructions"
            elif name in {
                "readme.md",
                "llms.txt",
                "llms-full.txt",
                "readme.md.jinja",
                "llms.txt.jinja",
            } or ("docs" in PurePosixPath(path).parts and name.endswith((".md", ".md.jinja"))):
                kind = "documentation"
            else:
                continue
            if len(result.documents) >= 100:
                result.truncated = True
                break
            result.documents.append(TemplateDocument(scope=scope, path=path, kind=kind))
    for path in ("generating/", "configuring/", "updating/"):
        result.documents.append(
            TemplateDocument(scope="reference", path=DOCS + path, kind="reference")
        )
    return result


# Keep installed copier behavior consistent across callers.
def installed_copier() -> str | None:
    # Only query installed CLI; do not use uvx (which might install it).
    executable = shutil.which("copier")
    if executable:
        try:
            proc = subprocess.run(
                [executable, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            match = re.search(r"\b\d+\.\d+(?:\.\d+)?(?:[a-zA-Z0-9.+-]*)", proc.stdout)
            if proc.returncode == 0 and match:
                return match[0]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


# Keep template doctor behavior consistent across callers.
def template_doctor(
    project: Project, template: str | None = None, ref: str | None = None
) -> TemplateDoctor:
    result = TemplateDoctor(project_id=project.id)

    # Append a bounded result using the shared representation.
    def add(name, status, detail):
        result.checks.append(CompatibilityCheck(name=name, status=status, detail=detail))

    origin = provenance(project, template)
    add("provenance", "ok" if origin.kind != "unknown" else "error", origin.kind)
    version = installed_copier()
    add(
        "copier_cli",
        "ok" if version else "unknown",
        version or "Copier CLI unavailable on PATH; no installation attempted",
    )
    if not origin.local_template:
        add("local_template", "error", "Select a local template")
        return result
    try:
        snap = snapshot(project, template, ref)
        _, config = snap.config()
        add("template_config", "ok", "Readable static YAML at selected revision")
    except (ValueError, OSError) as exc:
        add("template_config", "error", str(exc))
        return result
    minimum = parsed_version(str(config.get("_min_copier_version", "")))
    installed = parsed_version(version)
    if minimum:
        add(
            "minimum_copier",
            "unknown" if installed is None else "ok" if installed >= minimum else "error",
            f"Requires Copier >= {minimum}; installed CLI: {version or 'unknown'}",
        )
    unsafe = [key for key in ("_tasks", "_migrations", "_jinja_extensions") if config.get(key)]
    add(
        "template_execution",
        "warning" if unsafe else "ok",
        "Review executable template settings: " + ", ".join(unsafe)
        if unsafe
        else "No executable settings declared in inspected YAML",
    )
    try:
        template_layout(snap, config)
        add("layout", "ok", "Static layout inspectable")
    except (ValueError, OSError) as exc:
        add("layout", "warning", str(exc))
    expected_answers = config.get("_answers_file", ".copier-answers.yml")
    if origin.kind == "generated":
        add(
            "answers_file",
            "ok" if expected_answers == origin.answers_file else "warning",
            "Answers file agrees with template"
            if expected_answers == origin.answers_file
            else "Custom/dynamic answers path requires review",
        )
        status = (
            git(
                project.root, "status", "--porcelain=v1", "--untracked-files=normal", required=False
            )
            if project.git
            else None
        )
        add(
            "working_tree",
            "unknown" if status is None else "warning" if status else "ok",
            "Commit or save local changes before update"
            if status
            else "Clean Git worktree"
            if status == b""
            else "No Git worktree status",
        )
        info = questions(project, template, ref)
        missing = [
            row.name
            for row in info.questions
            if not row.answered and not row.has_default and not row.conditional and not row.secret
        ]
        if missing:
            add("missing_answers", "warning", ", ".join(missing[:30]))
    result.ready_for_review = not any(row.status == "error" for row in result.checks)
    result.warnings.append(
        "Static compatibility diagnostics, not a guarantee of successful generation or update."
    )
    return result


# Keep plan generation behavior consistent across callers.
def plan_generation(
    project: Project, destination: str, template: str | None = None, ref: str | None = None
) -> CopierPlan:
    root = template_root(project, template)
    if root is None:
        raise ValueError("Select a local template")
    dest = (project.root / Path(destination).expanduser()).resolve()
    result = CopierPlan(
        project_id=project.id,
        operation="copy",
        template=str(root),
        destination=str(dest),
        cwd=str(project.root),
    )
    result.target_ref = ref or template_status(project, template).latest_local_stable
    if result.target_ref is None and revision(root, "HEAD"):
        result.target_ref = "HEAD"
        result.warnings.append("No stable local tag; HEAD selects an unreleased revision.")
    doctor = template_doctor(project, template, result.target_ref)
    result.checks = doctor.checks
    info = questions(project, template, result.target_ref)
    result.questions = [row.name for row in info.questions]
    result.required_questions = [
        row.name for row in info.questions if not row.has_default and not row.conditional
    ]
    result.warnings.extend(info.warnings)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        result.checks.append(
            CompatibilityCheck(
                name="destination", status="error", detail="Destination exists and is not empty"
            )
        )
    if dest == root or dest.is_relative_to(root):
        result.checks.append(
            CompatibilityCheck(
                name="destination",
                status="error",
                detail="Choose a destination outside the template checkout",
            )
        )
    result.ready_for_review = doctor.ready_for_review and not any(
        row.status == "error" for row in result.checks
    )
    if result.ready_for_review:
        result.argv = ["copier", "copy"]
        if result.target_ref:
            result.argv.extend(["--vcs-ref", result.target_ref])
        result.argv.extend([str(root), str(dest)])
    result.steps = [
        "Review template source and executable settings.",
        "Supply explicit project answers interactively; never embed secrets in commands.",
        "Run the proposed command yourself after review.",
        "Review generated files and answers; run the project's setup and verification commands.",
    ]
    result.warnings.append(
        "Plan only. No Copier command, template task, migration, render or file write was performed."
    )
    return result


# Keep plan update behavior consistent across callers.
def plan_update(
    project: Project, template: str | None = None, ref: str | None = None
) -> CopierPlan:
    origin = provenance(project, template)
    versions = template_status(project, template)
    chosen = ref or versions.latest_local_stable
    result = CopierPlan(
        project_id=project.id,
        operation="update",
        template=origin.local_template,
        destination=str(project.root),
        cwd=str(project.root),
        target_ref=chosen,
    )
    result.warnings.extend(versions.warnings)
    if origin.kind != "generated" or not origin.source or not origin.recorded_ref:
        result.checks.append(
            CompatibilityCheck(
                name="provenance",
                status="error",
                detail="Recorded source and revision are required",
            )
        )
    if versions.source_matches is False:
        result.checks.append(
            CompatibilityCheck(
                name="source_identity",
                status="error",
                detail="Local template does not match recorded source",
            )
        )
    if not versions.recorded_commit:
        result.checks.append(
            CompatibilityCheck(
                name="baseline", status="error", detail="Recorded baseline unavailable locally"
            )
        )
    if not chosen:
        result.checks.append(
            CompatibilityCheck(
                name="target", status="error", detail="No local stable release selected"
            )
        )
    if not ref and versions.update != "available":
        result.checks.append(
            CompatibilityCheck(
                name="update",
                status="error",
                detail="No confirmed newer local stable release; select a target explicitly for review",
            )
        )
    if chosen and origin.local_template:
        doctor = template_doctor(project, template, chosen)
        result.checks.extend(doctor.checks)
        if origin.local_template and not revision(Path(origin.local_template), chosen):
            result.checks.append(
                CompatibilityCheck(
                    name="target", status="error", detail="Target revision unavailable locally"
                )
            )
        current = parsed_version(versions.recorded_version)
        target_version = parsed_version(chosen)
        if current is not None and target_version is not None and target_version < current:
            result.checks.append(
                CompatibilityCheck(
                    name="target_version",
                    status="error",
                    detail="Downgrades are not supported by this plan",
                )
            )
        info = questions(project, template, chosen)
        result.questions = [row.name for row in info.questions if not row.answered]
        result.required_questions = [
            row.name
            for row in info.questions
            if not row.answered and not row.has_default and not row.conditional
        ]
        result.warnings.extend(info.warnings)
    if project.git is None:
        result.checks.append(
            CompatibilityCheck(
                name="git", status="error", detail="Copier update requires a Git project"
            )
        )
    status = (
        git(project.root, "status", "--porcelain=v1", "--untracked-files=normal", required=False)
        if project.git
        else None
    )
    if status != b"":
        result.checks.append(
            CompatibilityCheck(
                name="clean_worktree",
                status="error",
                detail="Commit local changes before updating; unable to confirm a clean worktree",
            )
        )
    result.ready_for_review = not any(row.status == "error" for row in result.checks)
    if result.ready_for_review:
        result.argv = ["copier", "update", "--vcs-ref", chosen]
        if origin.answers_file and origin.answers_file != ".copier-answers.yml":
            result.argv.extend(["--answers-file", origin.answers_file])
        result.argv.append(str(project.root))
    result.steps = [
        "Verify the selected local checkout matches the recorded source and that the target tag is available to Copier.",
        "Commit local changes and retain the recorded answers file.",
        "Inspect the target template's changes, tasks and migrations.",
        "Review new questions and run the proposed update yourself.",
        "Resolve conflicts, inspect lockfile changes and run project verification.",
    ]
    result.warnings.append(
        "Plan only. Copier update uses recorded provenance and may fetch the source when you run it; no commands were executed."
    )
    return result
