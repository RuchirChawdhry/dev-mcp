"""Bounded source discovery and stat-based incremental refresh."""

import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .config import load_project
from .index_models import IndexRefresh, IndexStats
from .index_store import IndexStore
from .models import Project
from .symbols import extract_symbols

LANGUAGES = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".svelte": "svelte",
    ".vue": "vue",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".rs": "rust",
    ".go": "go",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".java": "java",
    ".cs": "csharp",
    ".lua": "lua",
    ".ps1": "powershell",
    ".sh": "shell",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
    ".scss": "css",
    ".md": "markdown",
    ".toml": "toml",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".cmake": "cmake",
}
SKIP_DIRS = {
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    "__pycache__",
    "coverage",
    "reports",
    "test-results",
    "playwright-report",
    "screenshots",
    "data",
    "secrets",
}
MAX_FILE_BYTES = 512 * 1024
MAX_FILES = 10000
MAX_ENTRIES = 100000
MAX_BYTES = 64 * 1024 * 1024
CHUNK_LINES = 40


@dataclass(frozen=True)
class Candidate:
    path: str
    mtime_ns: int
    size: int
    language: str


# Keep language for behavior consistent across callers.
def language_for(path: Path) -> str | None:
    if path.name == "CMakeLists.txt":
        return "cmake"
    return LANGUAGES.get(path.suffix.lower())


# Keep permitted behavior consistent across callers.
def permitted(relative: str, excludes: list[str]) -> bool:
    parts = Path(relative).parts
    if not parts or any(part.startswith(".") or part.lower() in SKIP_DIRS for part in parts):
        return False
    name = parts[-1].lower()
    if any(
        term in name for term in ("secret", "credential", "private_key", "private-key", "password")
    ):
        return False
    if name.endswith((".lock", ".min.js", ".min.css", ".pem", ".key")) or name in {
        "pnpm-lock.yaml",
        "yarn.lock",
        "package-lock.json",
        "uv.lock",
    }:
        return False
    return not any(fnmatch.fnmatchcase(relative, pattern) for pattern in excludes)


# Keep git paths behavior consistent across callers.
def git_paths(project: Project) -> list[str] | None:
    if project.git is None or project.git.root != project.root:
        return None
    git = shutil.which("git")
    if git is None:
        return None
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    result = subprocess.run(
        [
            git,
            "-c",
            "core.fsmonitor=false",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ],
        cwd=project.root,
        env=env,
        capture_output=True,
        timeout=15,
        check=True,
    )
    return sorted(set(os.fsdecode(value) for value in result.stdout.split(b"\0") if value))


# Keep scan behavior consistent across callers.
def scan(project: Project) -> tuple[dict[str, Candidate], bool, int, list[str]]:
    root = project.root
    excludes = load_project(root).index_exclude
    candidates: dict[str, Candidate] = {}
    warnings = []
    complete = True
    skipped = 0
    total_bytes = 0
    try:
        paths = git_paths(project)
    except (OSError, subprocess.SubprocessError):
        paths = None
        warnings.append("Git inventory unavailable; using conservative directory scan")
        complete = False

    # Keep walk paths behavior consistent across callers.
    def walk_paths():
        nonlocal complete

        # Keep failed behavior consistent across callers.
        def failed(exc):
            nonlocal complete
            complete = False

        for directory, dirs, files in os.walk(root, followlinks=False, onerror=failed):
            base = Path(directory)
            dirs[:] = sorted(
                name
                for name in dirs
                if permitted((base / name).relative_to(root).as_posix(), excludes)
                and not (base / name).is_symlink()
                and not getattr(base / name, "is_junction", lambda: False)()
                and not (base / name / ".git").exists()
            )
            for name in sorted(files):
                yield (base / name).relative_to(root).as_posix()

    for position, relative in enumerate(paths if paths is not None else walk_paths()):
        if position >= MAX_ENTRIES or len(candidates) >= MAX_FILES:
            complete = False
            break
        if not permitted(relative, excludes):
            continue
        path = root / relative
        language = language_for(path)
        if not language:
            continue
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or path.resolve() != path:
                skipped += 1
                continue
            if info.st_size > MAX_FILE_BYTES:
                skipped += 1
                continue
            if total_bytes + info.st_size > MAX_BYTES:
                complete = False
                break
            candidates[relative] = Candidate(relative, info.st_mtime_ns, info.st_size, language)
            total_bytes += info.st_size
        except FileNotFoundError:
            continue
        except OSError:
            complete = False
            skipped += 1
    if not complete:
        warnings.append("Source inventory incomplete; prior unseen entries retained")
    return candidates, complete, skipped, warnings


# Read source in a single reusable operation.
def read_source(project: Project, candidate: Candidate) -> tuple[str, str]:
    path = project.root / candidate.path
    if path.resolve() != path:
        raise ValueError("Source escaped or changed path")
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
        info = os.fstat(stream.fileno())
    if (
        len(raw) != candidate.size
        or info.st_mtime_ns != candidate.mtime_ns
        or info.st_size != candidate.size
        or len(raw) > MAX_FILE_BYTES
    ):
        raise ValueError("Source changed during refresh")
    if b"\0" in raw:
        raise ValueError("Binary source")
    return raw.decode("utf-8-sig"), hashlib.sha256(raw).hexdigest()


# Keep replace content behavior consistent across callers.
def replace_content(db, file_id: int, text: str, path: str, language: str) -> None:
    db.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))
    db.execute("DELETE FROM symbols WHERE file_id=?", (file_id,))
    db.execute("DELETE FROM ast_refs WHERE file_id=?", (file_id,))
    db.execute("DELETE FROM analysis_details WHERE file_id=?", (file_id,))
    db.execute("DELETE FROM analysis_jobs WHERE file_id=?", (file_id,))
    db.executemany(
        "INSERT INTO symbols(file_id,name,qualified_name,kind,line,end_line,method) VALUES(?,?,?,?,?,?,?)",
        [
            (file_id, s.name, s.qualified_name, s.kind, s.line, s.end_line, s.method)
            for s in extract_symbols(text, path, language)
        ],
    )
    lines = text.splitlines()
    for offset in range(0, len(lines), CHUNK_LINES):
        db.execute(
            "INSERT INTO chunks(file_id,line,text) VALUES(?,?,?)",
            (file_id, offset + 1, "\n".join(lines[offset : offset + CHUNK_LINES])),
        )


# Keep stats from db behavior consistent across callers.
def stats_from_db(db, project_id: str) -> IndexStats:
    meta = db.execute("SELECT * FROM indexed_projects WHERE project_id=?", (project_id,)).fetchone()
    if meta is None:
        return IndexStats(project_id=project_id)
    counts = db.execute(
        "SELECT count(*), coalesce(sum(size),0) FROM files WHERE project_id=?", (project_id,)
    ).fetchone()
    chunks = db.execute(
        "SELECT count(*) FROM chunks JOIN files ON files.id=chunks.file_id WHERE project_id=?",
        (project_id,),
    ).fetchone()[0]
    symbols = db.execute(
        "SELECT count(*) FROM symbols JOIN files ON files.id=symbols.file_id WHERE project_id=?",
        (project_id,),
    ).fetchone()[0]
    return IndexStats(
        project_id=project_id,
        indexed_at=meta["indexed_at"],
        files=counts[0],
        bytes=counts[1],
        chunks=chunks,
        symbols=symbols,
        complete=bool(meta["complete"]),
        skipped=meta["skipped"],
        warnings=json.loads(meta["warnings"]),
        freshness="fresh" if meta["complete"] else "unknown",
    )


# Keep refresh behavior consistent across callers.
def refresh(store: IndexStore, project: Project, force: bool = False) -> IndexRefresh:
    started = time.monotonic()
    with store.connect(write=True) as db:
        candidates, complete, skipped, warnings = scan(project)
        previous = {
            row["path"]: row
            for row in db.execute("SELECT * FROM files WHERE project_id=?", (project.id,))
        }
        db.execute(
            "INSERT INTO indexed_projects VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET root=excluded.root",
            (project.id, str(project.root), time.time(), 0, 0, "[]"),
        )
        result = IndexRefresh(stats=IndexStats(project_id=project.id))
        for relative, candidate in candidates.items():
            old = previous.pop(relative, None)
            if (
                old
                and not force
                and (old["mtime_ns"], old["size"]) == (candidate.mtime_ns, candidate.size)
            ):
                result.unchanged += 1
                continue
            try:
                text, digest = read_source(project, candidate)
            except (UnicodeError, OSError, ValueError) as exc:
                skipped += 1
                if not isinstance(exc, UnicodeError):
                    complete = False
                    warnings.append(f"Skipped unreadable or changing source: {relative}")
                # Never retain content for an unreadable or changed candidate.
                if old:
                    db.execute("DELETE FROM files WHERE id=?", (old["id"],))
                    result.deleted += 1
                continue
            if old and old["digest"] == digest and not force:
                db.execute(
                    "UPDATE files SET mtime_ns=?,size=? WHERE id=?",
                    (candidate.mtime_ns, candidate.size, old["id"]),
                )
                result.unchanged += 1
                continue
            db.execute(
                "INSERT INTO files(project_id,path,mtime_ns,size,digest,language) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(project_id,path) DO UPDATE SET mtime_ns=excluded.mtime_ns,size=excluded.size,"
                "digest=excluded.digest,language=excluded.language",
                (
                    project.id,
                    relative,
                    candidate.mtime_ns,
                    candidate.size,
                    digest,
                    candidate.language,
                ),
            )
            file_id = db.execute(
                "SELECT id FROM files WHERE project_id=? AND path=?", (project.id, relative)
            ).fetchone()[0]
            replace_content(db, file_id, text, relative, candidate.language)
            if old:
                result.updated += 1
            else:
                result.added += 1
        if complete:
            for old in previous.values():
                db.execute("DELETE FROM files WHERE id=?", (old["id"],))
                result.deleted += 1
        else:
            # Exclusions and explicit deletes still revoke previously indexed content.
            excludes = load_project(project.root).index_exclude
            for relative, old in previous.items():
                path = project.root / relative
                if (
                    not permitted(relative, excludes)
                    or not path.is_file()
                    or path.resolve() != path
                ):
                    db.execute("DELETE FROM files WHERE id=?", (old["id"],))
                    result.deleted += 1
        db.execute(
            "UPDATE indexed_projects SET indexed_at=?,complete=?,skipped=?,warnings=? WHERE project_id=?",
            (time.time(), int(complete), skipped, json.dumps(warnings), project.id),
        )
        result.stats = stats_from_db(db, project.id)
    result.duration_ms = round((time.monotonic() - started) * 1000, 3)
    return result


# Keep index stats behavior consistent across callers.
def index_stats(store: IndexStore, project: Project, live: bool = True) -> IndexStats:
    with store.connect() as db:
        result = stats_from_db(db, project.id)
        if result.indexed_at is None:
            return result
        previous = {
            row["path"]: (row["mtime_ns"], row["size"])
            for row in db.execute(
                "SELECT path,mtime_ns,size FROM files WHERE project_id=?", (project.id,)
            )
        }
    if not live:
        result.freshness = "unknown"
        return result
    candidates, complete, skipped, warnings = scan(project)
    current = {path: (candidate.mtime_ns, candidate.size) for path, candidate in candidates.items()}
    result.changed = sum(previous.get(path) != signature for path, signature in current.items())
    result.removed = len(previous.keys() - current.keys())
    result.skipped = max(result.skipped, skipped)
    result.complete = result.complete and complete
    result.warnings = sorted(set(result.warnings + warnings))
    if not result.complete:
        result.freshness = "unknown"
    elif result.changed or result.removed:
        result.freshness = "stale"
    else:
        result.freshness = "fresh"
    return result


# Remove indexed source and symbols for one project, not its registry record.
def clear_index(store: IndexStore, project: Project) -> IndexStats:
    """Remove indexed source and symbols for one project, not its registry record."""
    with store.connect(write=True) as db:
        db.execute("DELETE FROM indexed_projects WHERE project_id=?", (project.id,))
    return IndexStats(project_id=project.id)
