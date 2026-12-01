"""Run the catalog and independent language workers without a model or MCP client."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread

from platformdirs import user_data_path
from watchfiles import watch

from . import knip_worker
from .config import load_global, load_project, resolve_config_path
from .discovery import inspect_project
from .indexing import SKIP_DIRS
from .models import Model
from .service import DevelopmentService
from .worker import LANGUAGES


class BackgroundStatus(Model):
    active: bool
    database: Path
    heartbeat: float | None = None
    projects: int = 0
    files: int = 0
    jobs: dict[str, int]
    detail: str = ""


# Resolve the installed binary without depending on the target repository.
def indexer_path(value=None):
    name = "dev-mcp-indexer.exe" if os.name == "nt" else "dev-mcp-indexer"
    candidate = Path(value).expanduser() if value else user_data_path("dev-mcp") / "bin" / name
    if candidate.is_file():
        return str(candidate.resolve())
    if not value and shutil.which(name):
        return shutil.which(name)
    raise ValueError("Go indexer not installed; run service setup or provide --indexer")


# Resolve the independently installed JS worker with its own node_modules.
def js_path(value=None):
    candidate = (
        Path(value).expanduser() if value else user_data_path("dev-mcp") / "js" / "worker.mjs"
    )
    return str(candidate.resolve()) if candidate.is_file() else None


# Discover normal Git checkouts and worktrees without traversing symlinks or generated trees.
def git_roots(roots, limit=200, depth=12):
    seen = set()
    visited = 0
    for root in roots:
        root = Path(root).expanduser().resolve()
        if not root.is_dir():
            continue
        for directory, dirs, _ in os.walk(root, followlinks=False):
            visited += 1
            if visited > 100_000:
                print("Git discovery directory limit reached", file=sys.stderr)
                return
            base = Path(directory)
            level = len(base.relative_to(root).parts)
            dirs[:] = sorted(
                name
                for name in dirs
                if level < depth
                and not name.startswith(".")
                and name.lower() not in SKIP_DIRS
                and not (base / name).is_symlink()
                and not getattr(base / name, "is_junction", lambda: False)()
            )
            marker = base / ".git"
            if (
                not marker.is_symlink()
                and (marker.is_dir() or marker.is_file())
                and base not in seen
            ):
                seen.add(base)
                yield base
                if len(seen) >= limit:
                    return


# Resolve the watched workspace boundary once per supervisor startup.
def workspace_roots(service, roots=None):
    config = load_global(service.configuration)
    if roots is None:
        roots = [resolve_config_path(p, service.configuration) for p in config.workspaces] or [
            Path.home()
        ]
    return list(dict.fromkeys(Path(root).expanduser().resolve() for root in roots))


# Apply configured roots, with home-directory Git discovery enabled by default.
def catalog_projects(service, roots=None):
    config = load_global(service.configuration)
    roots = workspace_roots(service, roots)
    projects = []
    for root in git_roots(roots, config.max_projects):
        try:
            project = inspect_project(root)
            if project.git is None or project.git.root != root:
                continue
            settings = load_project(root)
            service.registry.register(project)
            projects.append(
                {
                    "ID": project.id,
                    "Root": str(root),
                    "Exclude": settings.index_exclude,
                    "Knip": settings.index_knip,
                }
            )
        except (OSError, ValueError, RecursionError) as exc:
            print(f"Skip project {root}: {type(exc).__name__}", file=sys.stderr)
    return projects


# Publish service freshness for query clients and operational diagnostics.
def heartbeat(service, detail):
    with service.index.connect(write=True) as db:
        db.execute(
            "INSERT INTO service_state VALUES('catalog',?,?) "
            "ON CONFLICT(name) DO UPDATE SET heartbeat=excluded.heartbeat,detail=excluded.detail",
            (time.time(), detail[:300]),
        )


# Return aggregate queue status without disclosing source text or environment values.
def status(service):
    with service.index.connect() as db:
        row = db.execute(
            "SELECT heartbeat,detail FROM service_state WHERE name='catalog'"
        ).fetchone()
        jobs = dict(db.execute("SELECT state,count(*) FROM analysis_jobs GROUP BY state"))
        projects = db.execute("SELECT count(*) FROM indexed_projects").fetchone()[0]
        files = db.execute("SELECT count(*) FROM files").fetchone()[0]
    return BackgroundStatus(
        active=bool(row and time.time() - row[0] < 120),
        database=service.index.path,
        heartbeat=row[0] if row else None,
        detail=row[1] if row else "",
        projects=projects,
        files=files,
        jobs=jobs,
    )


# Dispatch a catalog cycle to the Go process using structured arguments.
def catalog_once(service, binary, roots=None):
    return dispatch_catalog(service, binary, catalog_projects(service, roots))


class CatalogSession:
    # Reuse a single Go process, connection and compiled policy cache across events.
    def __init__(self, service, binary):
        self.command = [binary, "--db", str(service.index.path), "--stream"]
        self.process = None
        self.reader = None
        self.replies = Queue()

    # Transfer line-framed responses from blocking stdout into a timed request queue.
    def start(self):
        self.process = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
        )
        self.replies = Queue()
        process, replies = self.process, self.replies

        # Report EOF so the caller can restart a failed indexer immediately.
        def read():
            try:
                for line in process.stdout:
                    replies.put(line)
            finally:
                replies.put(None)

        self.reader = Thread(target=read, daemon=True)
        self.reader.start()

    # Close the old process before recovery or supervisor shutdown.
    def close(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.reader.join(timeout=5)
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        self.process.stdout.close()
        self.process = None

    # Submit a bounded request; failed IPC forces reconciliation on a fresh process.
    def request(self, projects):
        try:
            if self.process is None or self.process.poll() is not None:
                self.close()
                self.start()
            self.process.stdin.write(json.dumps(projects) + "\n")
            self.process.stdin.flush()
            line = self.replies.get(timeout=600)
            if line is None:
                raise ValueError("Go indexer exited")
            response = json.loads(line)
            for result in response.get("Results") or []:
                print(json.dumps(result), file=sys.stderr)
            return response["OK"]
        except (OSError, ValueError, Empty) as exc:
            print(f"Catalog session failed: {exc}", file=sys.stderr)
            self.close()
            return False


# Submit only the selected projects or notified paths to the Go indexer.
def dispatch_catalog(service, binary, projects, session=None):
    if not projects:
        return True
    heartbeat(service, "cataloguing")
    if session is not None:
        ok = session.request(projects)
    else:
        result = subprocess.run(
            [binary, "--db", str(service.index.path)],
            input=json.dumps(projects),
            text=True,
            timeout=600,
            stdout=subprocess.PIPE,
            check=False,
        )
        if result.stdout:
            print(result.stdout, end="", file=sys.stderr)
        ok = result.returncode == 0
    if ok:
        knip_worker.enqueue(service, [item for item in projects if item.get("Knip")])
    heartbeat(service, "ready" if ok else "catalog incomplete")
    return ok


# Distinguish checkout and exclusion changes from routine source edits.
def policy_change(relative):
    parts = relative.parts
    if ".git" in parts:
        tail = parts[parts.index(".git") + 1 :]
        return tail in {(), ("index",), ("HEAD",), ("info", "exclude"), ("config",)}
    return relative.name in {".gitignore", ".dev-mcp.yml"}


# Avoid discovery inside hidden, generated or symlinked directories.
def discovery_path(path, roots):
    for root in roots:
        if path.is_relative_to(root):
            relative = path.relative_to(root)
            return (
                not any(
                    part.startswith(".") or part.lower() in SKIP_DIRS for part in relative.parts
                )
                and path.resolve() == path
            )
    return False


# Use the saved catalog to recognize deleted directory subtrees.
def has_descendants(service, project_id, relative):
    prefix = relative.as_posix() + "/"
    with service.index.connect() as db:
        return (
            db.execute(
                "SELECT 1 FROM files WHERE project_id=? AND path>=? AND path<? LIMIT 1",
                (project_id, prefix, relative.as_posix() + "0"),
            ).fetchone()
            is not None
        )


# Route notifications to the nearest Git root, refreshing policy only on reconciliation.
def changed_projects(service, roots, projects, changes):
    if not changes:
        return []
    grouped = {}
    reconcile = set()
    removed_roots = set()
    for change, raw in changes:
        path = Path(raw)
        if change == 1 and path.is_dir() and discovery_path(path, roots):
            for item in catalog_projects(service, [path]):
                root = Path(item["Root"])
                if root not in projects:
                    projects[root] = item
                    reconcile.add(root)
        if ".git" in path.parts:
            root = Path(*path.parts[: path.parts.index(".git")])
            if (
                root not in projects
                and (root / ".git").exists()
                and discovery_path(root, roots)
            ):
                for item in catalog_projects(service, [root]):
                    discovered = Path(item["Root"])
                    if discovered not in projects:
                        projects[discovered] = item
                        reconcile.add(discovered)
        if change == 3:
            removed_roots.update(
                root for root in projects if root.is_relative_to(path) or path == root / ".git"
            )
        for root in (path, *path.parents):
            if root not in projects:
                continue
            relative = path.relative_to(root)
            if policy_change(relative):
                reconcile.add(root)
            elif any(part.startswith(".") or part.lower() in SKIP_DIRS for part in relative.parts):
                pass
            elif path.is_dir() or (
                change == 3 and has_descendants(service, projects[root]["ID"], relative)
            ):
                reconcile.add(root)
            elif relative.parts:
                grouped.setdefault(root, set()).add(relative.as_posix())
            break
    for root in removed_roots:
        if not (root / ".git").exists():
            with service.index.connect(write=True) as db:
                db.execute(
                    "DELETE FROM indexed_projects WHERE project_id=?", (projects[root]["ID"],)
                )
            del projects[root]
    output = []
    for root in reconcile | grouped.keys():
        if root not in projects:
            continue
        item = projects[root]
        if root in reconcile:
            settings = load_project(root)
            item.update(Exclude=settings.index_exclude, Knip=settings.index_knip)
            output.append(item)
        else:
            output.append({**item, "Paths": sorted(grouped[root])})
    return output


# Supervise independent language processes and restart exited workers.
def start_worker(service, worker, js_worker, once=False):
    command = [
        sys.executable,
        "-m",
        "dev_mcp.worker",
        "--db",
        str(service.index.path),
        "--worker",
        worker,
    ]
    if js_worker:
        command += ["--js-worker", js_worker]
    if once:
        command.append("--once")
    return subprocess.Popen(command, stdin=subprocess.DEVNULL)


# Run a bounded catalog cycle for acceptance tests or continuously as a service.
def run_service(indexer=None, js_worker=None, interval=15, roots=None, once=False):
    if not 5 <= interval <= 3600:
        raise ValueError("interval must be 5–3600 seconds")
    service = DevelopmentService()
    binary = indexer_path(indexer)
    js_worker = js_path(js_worker)

    stop = Event()
    workers = {}
    session = CatalogSession(service, binary)

    # Keep signal handling limited to the supervisor; children are stopped in finally.
    # Translate service termination into orderly child shutdown.
    def shutdown(_signal, _frame):
        stop.set()

    with service.index.connect(write=True) as db:
        row = db.execute("SELECT heartbeat FROM service_state WHERE name='catalog'").fetchone()
        if row and time.time() - row[0] < 120:
            raise ValueError("A catalog service already owns this database")
        db.execute(
            "INSERT OR REPLACE INTO service_state VALUES('catalog',?,'starting')", (time.time(),)
        )

    # Keep the ownership lease alive even during long catalog cycles.
    def pulse():
        while not stop.wait(10):
            with service.index.connect(write=True) as db:
                db.execute(
                    "UPDATE service_state SET heartbeat=? WHERE name='catalog'", (time.time(),)
                )

    old_handlers = {sig: signal.signal(sig, shutdown) for sig in (signal.SIGINT, signal.SIGTERM)}
    thread = Thread(target=pulse, daemon=True)
    thread.start()
    try:
        # Start workers once and restart only exited children.
        def supervise():
            for language in (*LANGUAGES, "knip"):
                child = workers.get(language)
                if child is None or child.poll() is not None:
                    workers[language] = start_worker(service, language, js_worker, once)

        if once:
            ok = catalog_once(service, binary, roots)
            supervise()
            failed = [child.wait(timeout=600) for child in workers.values()]
            if not ok or any(failed):
                raise RuntimeError("One or more catalog/worker processes failed")
        else:
            roots = [root for root in workspace_roots(service, roots) if root.is_dir()]
            if not roots:
                raise ValueError("No existing workspace roots to watch")
            projects = None
            # Timeout wakes supervise workers only; it never triggers a routine inventory.
            for changes in watch(
                *roots,
                stop_event=stop,
                watch_filter=None,
                debounce=300,
                rust_timeout=interval * 1000,
                yield_on_timeout=True,
                raise_interrupt=False,
            ):
                if projects is None:
                    projects = {
                        Path(item["Root"]): item for item in catalog_projects(service, roots)
                    }
                    ok = dispatch_catalog(service, binary, list(projects.values()), session)
                else:
                    pending = changed_projects(service, roots, projects, changes)
                    ok = dispatch_catalog(service, binary, pending, session)
                if not ok:
                    # An interrupted batch is incomplete and must be reconciled on recovery.
                    projects = None
                supervise()
    finally:
        stop.set()
        session.close()
        thread.join(timeout=35)
        for child in workers.values():
            if child.poll() is None:
                child.terminate()
        for child in workers.values():
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        with service.index.connect(write=True) as db:
            db.execute("DELETE FROM service_state WHERE name='catalog'")
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
    if once:
        return status(service)


# Build and install only Dev MCP's own Go and JS worker dependencies.
def setup(source):
    root = Path(source).expanduser().resolve()
    if (
        not (root / "indexer/go.mod").is_file()
        or not (root / "src/dev_mcp/worker_assets/js/package.json").is_file()
    ):
        raise ValueError("Provide a Dev MCP v1.0 source checkout")
    destination = user_data_path("dev-mcp")
    binary = destination / "bin" / ("dev-mcp-indexer.exe" if os.name == "nt" else "dev-mcp-indexer")
    binary.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["go", "build", "-o", str(binary), "."], cwd=root / "indexer", check=True)
    js = destination / "js"
    js.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json", "worker.mjs"):
        shutil.copy2(root / "src/dev_mcp/worker_assets/js" / name, js / name)
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=js, check=True)
    return status(DevelopmentService())
