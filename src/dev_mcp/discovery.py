import hashlib
import json
import os
import tomllib
from pathlib import Path

from .adapters.copier import SENSITIVE, source_display, yaml_mapping
from .config import PROJECT_CONFIG, load_project
from .models import DiscoveryResult, GitIdentity, Project

MARKERS = (
    PROJECT_CONFIG,
    ".copier-answers.yml",
    ".copier-answers.yaml",
    "copier.yml",
    "copier.yaml",
    "Taskfile.yml",
    "Taskfile.yaml",
    "taskfile.yml",
    "taskfile.yaml",
    "Taskfile.dist.yml",
    "Taskfile.dist.yaml",
    "taskfile.dist.yml",
    "taskfile.dist.yaml",
    "pyproject.toml",
    "package.json",
    "CMakeLists.txt",
    "Cargo.toml",
    "build.gradle",
    "build.gradle.kts",
    "go.mod",
    "pom.xml",
    "Justfile",
    "justfile",
    ".git",
)
SKIP = {".git", ".venv", "node_modules", "vendor", "dist", "build", "target", "__pycache__"}
MAX_SCAN_DIRS = 10000


# Keep identity behavior consistent across callers.
def identity(root: Path) -> str:
    canonical = os.path.normcase(str(root.resolve()))
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()[:24]


# Keep markers behavior consistent across callers.
def markers(root: Path) -> list[str]:
    return [marker for marker in MARKERS if (root / marker).exists()]


# Find root in a single reusable operation.
def find_root(path: Path) -> Path:
    path = path.expanduser().resolve(strict=True)
    if path.is_file():
        path = path.parent
    # Prefer the enclosing Git checkout or an explicit project manifest over
    # nested package manifests such as frontend/package.json.
    candidates = [path, *path.parents]
    for candidate in candidates:
        if (candidate / PROJECT_CONFIG).is_file() or (candidate / ".git").exists():
            return candidate
    for candidate in candidates:
        if markers(candidate):
            return candidate
    raise ValueError(f"No project markers found for {path}")


# Keep git identity behavior consistent across callers.
def git_identity(root: Path) -> GitIdentity | None:
    for candidate in (root, *root.parents):
        dotgit = candidate / ".git"
        if dotgit.is_dir():
            return GitIdentity(root=candidate, git_dir=dotgit.resolve(), worktree=False)
        if dotgit.is_file():
            line = dotgit.read_text(encoding="utf-8").strip()
            if line.startswith("gitdir: "):
                git_dir = (candidate / line[8:]).resolve()
                return GitIdentity(
                    root=candidate, git_dir=git_dir, worktree=(git_dir / "commondir").is_file()
                )
    return None


# Keep package data behavior consistent across callers.
def package_data(root: Path) -> dict:
    path = root / "package.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


# Inspect project in a single reusable operation.
def inspect_project(root: Path) -> Project:
    root = root.resolve(strict=True)
    config = load_project(root)
    found = markers(root)
    stacks = set(config.stacks)
    name = root.name
    python = root / "pyproject.toml"
    if python.is_file():
        stacks.add("python")
        manifest = tomllib.loads(python.read_text(encoding="utf-8")).get("project", {})
        name = manifest.get("name", name)
        if any(dep.lower().startswith("fastapi") for dep in manifest.get("dependencies", [])):
            stacks.add("fastapi")
    for directory in (root, root / "frontend"):
        package = package_data(directory)
        if not package:
            continue
        stacks.add("javascript")
        if directory == root:
            name = package.get("name", name)
        else:
            found.append("frontend/package.json")
        dependencies = package.get("dependencies", {}) | package.get("devDependencies", {})
        if "typescript" in dependencies or (directory / "tsconfig.json").exists():
            stacks.add("typescript")
        if "svelte" in dependencies:
            stacks.add("svelte")
        if package.get("engines", {}).get("vscode"):
            stacks.add("vscode-extension")
        if (directory / "manifest.json").is_file():
            extension = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if "manifest_version" in extension:
                stacks.add("browser-extension")
    for marker, stack in {
        "CMakeLists.txt": "cmake",
        "Cargo.toml": "rust",
        "go.mod": "go",
        "build.gradle": "gradle",
        "build.gradle.kts": "gradle-kotlin",
        "pom.xml": "maven",
    }.items():
        if marker in found:
            stacks.add(stack)
    answers_path = root / (config.copier_answers_file or ".copier-answers.yml")
    if not answers_path.is_file() and not config.copier_answers_file:
        answers_path = root / ".copier-answers.yaml"
    if not answers_path.resolve().is_relative_to(root):
        raise ValueError("Copier answers path escapes project")
    if answers_path.is_symlink():
        raise ValueError("Symlink Copier answers are not supported")
    if answers_path.is_file() and answers_path.stat().st_size > 1024 * 1024:
        raise ValueError("Copier answers exceed inspection size limit")
    answers = yaml_mapping(answers_path.read_bytes()) if answers_path.is_file() else {}
    if not isinstance(answers, dict):
        raise ValueError(f"Expected YAML mapping in {answers_path}")
    return Project(
        id=identity(root),
        name=config.name or name,
        root=root,
        stacks=sorted(stacks),
        manifests=found,
        git=git_identity(root),
        template_source=source_display(answers.get("_src_path")),
        template_version=answers.get("_commit")
        if isinstance(answers.get("_commit"), str)
        else None,
        features={
            k: v
            for k, v in answers.items()
            if isinstance(k, str)
            and k.startswith("enable_")
            and not SENSITIVE.search(k)
            and isinstance(v, bool)
        },
        documentation=config.documentation,
    )


# Keep discover behavior consistent across callers.
def discover(path: Path, max_depth: int, max_projects: int) -> DiscoveryResult:
    path = path.expanduser().resolve(strict=True)
    if not path.is_dir():
        path = path.parent
    result = DiscoveryResult(projects=[])
    queue = [(path, 0, False)]
    visited = 0
    while queue:
        directory, depth, inside = queue.pop()
        visited += 1
        if visited > MAX_SCAN_DIRS or len(result.projects) >= max_projects:
            result.truncated = True
            break
        try:
            found = markers(directory)
            explicit = PROJECT_CONFIG in found or ".git" in found or ".copier-answers.yml" in found
            if found and (explicit or not inside):
                result.projects.append(inspect_project(directory))
                inside = True
            if depth < max_depth:
                children = sorted(directory.iterdir(), reverse=True)
                queue.extend(
                    (child, depth + 1, inside)
                    for child in children
                    if child.name not in SKIP
                    and not child.name.startswith(".")
                    and not child.is_symlink()
                    and child.is_dir()
                    and not getattr(child, "is_junction", lambda: False)()
                )
        except (OSError, ValueError, TypeError) as exc:
            result.warnings.append(f"{directory}: {exc}")
        except Exception as exc:
            # Malformed third-party manifests must not prevent discovering other roots.
            result.warnings.append(f"{directory}: {type(exc).__name__}: {exc}")
    return result
