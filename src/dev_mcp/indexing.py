"""Bounded source discovery and stat-based incremental refresh."""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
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
BATCH_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Candidate:
    path: str
    mtime_ns: int
    size: int
    language: str


# Map file extensions to the supported structural analysis language.
def language_for(path: Path) -> str | None:
    if path.name == "CMakeLists.txt":
        return "cmake"
    return LANGUAGES.get(path.suffix.lower())


# Reuse compiled glob patterns across files and configuration generations.
@lru_cache(maxsize=128)
def compiled_excludes(excludes: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(fnmatch.translate(pattern)) for pattern in excludes)


# Apply the same exclusion policy to inventory and notification paths.
def permitted(relative: str, excludes: list[str] | tuple[str, ...]) -> bool:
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
    return not any(pattern.fullmatch(relative) for pattern in compiled_excludes(tuple(excludes)))


# Yield Git's NUL-delimited paths without constructing a sorted duplicate list.
def nul_paths(raw: bytes):
    start = 0
    while (end := raw.find(b"\0", start)) != -1:
        if end > start:
            yield os.fsdecode(raw[start:end])
        start = end + 1


# Obtain authoritative tracked and nonignored untracked paths during reconciliation.
def git_paths(project: Project):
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
    return nul_paths(result.stdout)


# Build a candidate from existing enumeration metadata where possible.
def candidate_for(
    root: Path, relative: str, info=None, *, validate_path: bool = True
) -> Candidate | None:
    path = root / relative
    language = language_for(path)
    if not language:
        return None
    info = info if info is not None else path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
        return None
    if validate_path and path.resolve() != path:
        return None
    return Candidate(relative, info.st_mtime_ns, info.st_size, language)


# Walk non-Git trees using DirEntry metadata and prune unsafe subtrees.
def walk_entries(root: Path, excludes: list[str], failed):
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = Path(entry.path)
                    relative = path.relative_to(root).as_posix()
                    if not permitted(relative, excludes):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if (
                                not getattr(path, "is_junction", lambda: False)()
                                and not (path / ".git").exists()
                            ):
                                pending.append(path)
                        else:
                            info = entry.stat(follow_symlinks=False) if language_for(path) else None
                            yield relative, info
                    except OSError:
                        failed()
        except OSError:
            failed()


# Keep adapter inventories bounded; reconciliation indexes all eligible source files.
def scan(
    project: Project, *, bounded: bool = True
) -> tuple[dict[str, Candidate], bool, int, list[str]]:
    root = project.root
    excludes = load_project(root).index_exclude
    candidates: dict[str, Candidate] = {}
    warnings = []
    complete = True
    skipped = 0
    total_bytes = 0

    # Record inaccessible directories without treating unseen files as deleted.
    def failed():
        nonlocal complete
        complete = False

    try:
        paths = git_paths(project)
    except (OSError, subprocess.SubprocessError):
        paths = None
        warnings.append("Git inventory unavailable; using conservative directory scan")
        complete = False

    entries = (
        ((relative, None) for relative in paths)
        if paths is not None
        else walk_entries(root, excludes, failed)
    )
    for position, (relative, info) in enumerate(entries):
        if bounded and (position >= MAX_ENTRIES or len(candidates) >= MAX_FILES):
            complete = False
            break
        if relative in candidates or not permitted(relative, excludes):
            continue
        if not language_for(root / relative):
            continue
        try:
            candidate = candidate_for(root, relative, info, validate_path=info is None)
            if candidate is None:
                skipped += 1
                continue
            if bounded and total_bytes + candidate.size > MAX_BYTES:
                complete = False
                break
            candidates[relative] = candidate
            total_bytes += candidate.size
        except FileNotFoundError:
            continue
        except OSError:
            complete = False
            skipped += 1
    if not complete:
        warnings.append("Source inventory incomplete; prior unseen entries retained")
    return candidates, complete, skipped, warnings


# Validate a changed file against its enumerated metadata before decoding it.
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


# Include the parser implementation and interpreter version in persisted cache keys.
PARSER_VERSION = hashlib.sha256(
    Path(extract_symbols.__code__.co_filename).read_bytes()
).hexdigest() + ":" + sys.version.split()[0]


# Reuse structural facts across identical relative paths in different projects.
def cached_symbols(db, digest: str, text: str, path: str, language: str, force: bool):
    key = (digest, language, path, PARSER_VERSION)
    row = db.execute(
        "SELECT payload FROM analysis_cache WHERE digest=? AND language=? AND path=? AND version=?",
        key,
    ).fetchone()
    if row is not None and not force:
        return [tuple(item) for item in json.loads(row[0])]
    symbols = [
        (s.name, s.qualified_name, s.kind, s.line, s.end_line, s.method)
        for s in extract_symbols(text, path, language)
    ]
    db.execute(
        "INSERT INTO analysis_cache(digest,language,path,version,payload) VALUES(?,?,?,?,?) "
        "ON CONFLICT(digest,language,path,version) DO UPDATE SET payload=excluded.payload",
        (*key, json.dumps(symbols)),
    )
    return symbols


# Preserve unchanged symbol and FTS chunk rows instead of rebuilding the entire file.
def replace_content(
    db, file_id: int, text: str, path: str, language: str, digest: str, force: bool
) -> None:
    symbols = cached_symbols(db, digest, text, path, language, force)
    existing = db.execute(
        "SELECT id,name,qualified_name,kind,line,end_line,method FROM symbols WHERE file_id=?",
        (file_id,),
    ).fetchall()
    old = {tuple(row)[1:]: row[0] for row in existing}
    new = set(symbols)
    db.executemany(
        "DELETE FROM symbols WHERE id=?",
        [(row_id,) for key, row_id in old.items() if key not in new],
    )
    db.executemany(
        "INSERT INTO symbols(file_id,name,qualified_name,kind,line,end_line,method) VALUES(?,?,?,?,?,?,?)",
        [(file_id, *symbol) for symbol in dict.fromkeys(symbols) if symbol not in old],
    )
    old_chunks = {
        row["line"]: (row["id"], row["text"])
        for row in db.execute("SELECT id,line,text FROM chunks WHERE file_id=?", (file_id,))
    }
    lines = text.splitlines()
    for offset in range(0, len(lines), CHUNK_LINES):
        line = offset + 1
        chunk = "\n".join(lines[offset : offset + CHUNK_LINES])
        existing_chunk = old_chunks.pop(line, None)
        if existing_chunk is None:
            db.execute("INSERT INTO chunks(file_id,line,text) VALUES(?,?,?)", (file_id, line, chunk))
        elif existing_chunk[1] != chunk:
            db.execute("UPDATE chunks SET text=? WHERE id=?", (chunk, existing_chunk[0]))
    db.executemany("DELETE FROM chunks WHERE id=?", [(row[0],) for row in old_chunks.values()])


# Aggregate the currently committed index state.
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


# Bound memory and transaction size while allowing arbitrarily many batches.
def batches(candidates):
    batch = []
    size = 0
    for candidate in candidates:
        if batch and (len(batch) >= 128 or size + candidate.size > BATCH_BYTES):
            yield batch
            batch = []
            size = 0
        batch.append(candidate)
        size += candidate.size
    if batch:
        yield batch


# Read changed source concurrently without holding SQLite's writer lock.
def read_candidate(project: Project, candidate: Candidate):
    try:
        return candidate, read_source(project, candidate), None
    except (UnicodeError, OSError, ValueError) as exc:
        return candidate, None, exc


# Guard committed batches against another process starting a newer refresh.
def check_generation(db, project_id: str, generation: float):
    row = db.execute(
        "SELECT indexed_at FROM indexed_projects WHERE project_id=?", (project_id,)
    ).fetchone()
    if row is None or row[0] != generation:
        raise ValueError("Index refresh superseded by another refresh or clear")


# Commit completed source batches; interrupted refreshes resume from saved signatures.
def apply_refresh(
    store: IndexStore,
    project: Project,
    candidates: dict[str, Candidate],
    complete: bool,
    skipped: int,
    warnings: list[str],
    force: bool,
    *,
    removed: set[str] | None = None,
    generation: float,
) -> IndexRefresh:
    result = IndexRefresh(stats=IndexStats(project_id=project.id))
    with store.connect() as db:
        if removed is None:
            previous = {
                row["path"]: row
                for row in db.execute("SELECT * FROM files WHERE project_id=?", (project.id,))
            }
        else:
            previous = {}
            for path in candidates.keys() | removed:
                row = db.execute(
                    "SELECT * FROM files WHERE project_id=? AND path=?", (project.id, path)
                ).fetchone()
                if row is not None:
                    previous[path] = row

    # Select only changed signatures before sending any files to reader threads.
    def changed_candidates():
        for path, candidate in candidates.items():
            old = previous.get(path)
            if (
                old
                and not force
                and removed is None
                and (old["mtime_ns"], old["size"]) == (candidate.mtime_ns, candidate.size)
            ):
                result.unchanged += 1
            else:
                yield candidate

    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch in batches(changed_candidates()):
            prepared = list(pool.map(lambda item: read_candidate(project, item), batch))
            with store.connect(write=True) as db:
                check_generation(db, project.id, generation)
                for candidate, data, error in prepared:
                    relative = candidate.path
                    old = previous.get(relative)
                    if error is not None:
                        skipped += 1
                        if not isinstance(error, UnicodeError):
                            complete = False
                            warnings.append(f"Skipped unreadable or changing source: {relative}")
                        if old:
                            db.execute("DELETE FROM files WHERE id=?", (old["id"],))
                            result.deleted += 1
                        continue
                    text, digest = data
                    if old and old["digest"] == digest and not force:
                        db.execute(
                            "UPDATE files SET mtime_ns=?,size=? WHERE id=?",
                            (candidate.mtime_ns, candidate.size, old["id"]),
                        )
                        result.unchanged += 1
                        continue
                    file_id = db.execute(
                        "INSERT INTO files(project_id,path,mtime_ns,size,digest,language) VALUES(?,?,?,?,?,?) "
                        "ON CONFLICT(project_id,path) DO UPDATE SET mtime_ns=excluded.mtime_ns,size=excluded.size,"
                        "digest=excluded.digest,language=excluded.language RETURNING id",
                        (project.id, relative, candidate.mtime_ns, candidate.size, digest, candidate.language),
                    ).fetchone()[0]
                    replace_content(db, file_id, text, relative, candidate.language, digest, force)
                    if old:
                        result.updated += 1
                    else:
                        result.added += 1

    unseen = previous.keys() - candidates.keys() if removed is None else removed & previous.keys()
    excludes = load_project(project.root).index_exclude if not complete else []
    unseen_paths = list(unseen)
    for offset in range(0, len(unseen_paths), 128):
        with store.connect(write=True) as db:
            check_generation(db, project.id, generation)
            for relative in unseen_paths[offset : offset + 128]:
                path = project.root / relative
                if (
                    complete
                    or removed is not None
                    or not permitted(relative, excludes)
                    or not path.is_file()
                    or path.resolve() != path
                ):
                    db.execute("DELETE FROM files WHERE id=?", (previous[relative]["id"],))
                    result.deleted += 1

    with store.connect(write=True) as db:
        check_generation(db, project.id, generation)
        db.execute(
            "UPDATE indexed_projects SET complete=?,skipped=?,warnings=? WHERE project_id=?",
            (int(complete), skipped, json.dumps(warnings), project.id),
        )
        db.execute(
            "DELETE FROM analysis_cache WHERE id IN "
            "(SELECT id FROM analysis_cache ORDER BY id DESC LIMIT -1 OFFSET 4096)"
        )
        result.stats = stats_from_db(db, project.id)
    return result


# Mark the snapshot incomplete before scanning so interrupted indexing is visible.
def begin_refresh(store: IndexStore, project: Project) -> float:
    with store.connect(write=True) as db:
        generation = time.time()
        db.execute(
            "INSERT INTO indexed_projects VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) "
            "DO UPDATE SET root=excluded.root,indexed_at=excluded.indexed_at,complete=0,warnings=excluded.warnings",
            (project.id, str(project.root), generation, 0, 0, '["Index refresh in progress"]'),
        )
    return generation


# Reconcile the complete inventory explicitly; ordinary notifications use refresh_paths.
def refresh(store: IndexStore, project: Project, force: bool = False) -> IndexRefresh:
    started = time.monotonic()
    generation = begin_refresh(store, project)
    candidates, complete, skipped, warnings = scan(project, bounded=False)
    result = apply_refresh(
        store, project, candidates, complete, skipped, warnings, force, generation=generation
    )
    result.duration_ms = round((time.monotonic() - started) * 1000, 3)
    return result


# Check new paths in one Git subprocess without enumerating the whole repository.
def ignored_paths(project: Project, paths: set[str]) -> set[str]:
    git = shutil.which("git")
    if git is None:
        raise ValueError("Git unavailable")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    result = subprocess.run(
        [git, "-c", "core.fsmonitor=false", "check-ignore", "-z", "--stdin"],
        input=b"".join(os.fsencode(path) + b"\0 for path in paths),
        cwd=project.root,
        env=env,
        capture_output=True,
        timeout=15,
    )
    if result.returncode not in (0, 1):
        raise ValueError("Git ignore check failed")
    return set(nul_paths(result.stdout))


# Update only notified files, reconciling exceptional directory and policy events.
def refresh_paths(
    store: IndexStore, project: Project, paths: set[str], excludes: list[str]
) -> IndexRefresh:
    with store.connect() as db:
        meta = db.execute(
            "SELECT complete,skipped,warnings FROM indexed_projects WHERE project_id=?",
            (project.id,),
        ).fetchone()
        known = {
            path
            for path in paths
            if db.execute(
                "SELECT 1 FROM files WHERE project_id=? AND path=?", (project.id, path)
            ).fetchone()
        }
    if meta is None or not meta[0]:
        return refresh(store, project)
    candidates = {}
    removed = set()
    for relative in paths:
        path = project.root / relative
        if path.is_dir():
            return refresh(store, project)
        if not path.exists() and relative not in known:
            # Only a deleted subtree containing indexed files requires reconciliation.
            prefix = relative + "/"
            with store.connect() as db:
                descendant = db.execute(
                    "SELECT 1 FROM files WHERE project_id=? AND substr(path,1,?)=? LIMIT 1",
                    (project.id, len(prefix), prefix),
                ).fetchone()
            if descendant:
                return refresh(store, project)
        if not language_for(path):
            continue
        if not permitted(relative, excludes):
            removed.add(relative)
            continue
        try:
            candidate = candidate_for(project.root, relative)
        except FileNotFoundError:
            candidate = None
        except OSError:
            return refresh(store, project)
        if candidate is None:
            removed.add(relative)
        else:
            candidates[relative] = candidate
    new_paths = candidates.keys() - known
    if project.git is not None and new_paths:
        try:
            for relative in ignored_paths(project, new_paths):
                candidates.pop(relative, None)
        except (OSError, ValueError, subprocess.SubprocessError):
            return refresh(store, project)
    if not candidates and not removed:
        with store.connect() as db:
            return IndexRefresh(stats=stats_from_db(db, project.id))
    started = time.monotonic()
    generation = begin_refresh(store, project)
    result = apply_refresh(
        store,
        project,
        candidates,
        True,
        meta[1],
        json.loads(meta[2]),
        False,
        removed=removed,
        generation=generation,
    )
    result.duration_ms = round((time.monotonic() - started) * 1000, 3)
    return result


# Compare the saved inventory with disk only for explicit live statistics.
def index_stats(store: IndexStore, project: Project, live: bool = True) -> IndexStats:
    with store.connect() as db:
        result = stats_from_db(db, project.id)
        if result.indexed_at is None:
            return result
        if not live:
            result.freshness = "unknown"
            return result
        previous = {
            row["path"]: (row["mtime_ns"], row["size"])
            for row in db.execute(
                "SELECT path,mtime_ns,size FROM files WHERE project_id=?", (project.id,)
            )
        }
    candidates, complete, skipped, warnings = scan(project, bounded=False)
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


# Remove a project's index without deleting its registry record.
def clear_index(store: IndexStore, project: Project) -> IndexStats:
    """Remove indexed source and symbols for one project, not its registry record."""
    with store.connect(write=True) as db:
        db.execute("DELETE FROM indexed_projects WHERE project_id=?", (project.id,))
    return IndexStats(project_id=project.id)
