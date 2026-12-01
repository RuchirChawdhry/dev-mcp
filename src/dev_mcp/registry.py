import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from .models import Project, RegistryResult


class Registry:
    # Keep reusable state local to this instance.
    def __init__(self, path: Path):
        self.path = path
        self._initialize_lock = Lock()

    # Coordinate database access across processes.
    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA busy_timeout = 10000")
            with self._initialize_lock:
                db.execute("PRAGMA journal_mode = WAL")
                db.execute(
                    "CREATE TABLE IF NOT EXISTS projects ("
                    "id TEXT PRIMARY KEY, root TEXT NOT NULL UNIQUE, name TEXT NOT NULL, "
                    "metadata TEXT NOT NULL)"
                )
            with db:
                yield db
        finally:
            db.close()

    # Keep register behavior consistent across callers.
    def register(self, project: Project) -> Project:
        with self.connect() as db:
            db.execute(
                "INSERT INTO projects(id, root, name, metadata) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET root=excluded.root, name=excluded.name, "
                "metadata=excluded.metadata",
                (project.id, str(project.root), project.name, project.model_dump_json()),
            )
        return project

    # Keep list behavior consistent across callers.
    def list(self) -> list[Project]:
        with self.connect() as db:
            rows = db.execute("SELECT metadata FROM projects ORDER BY name, root").fetchall()
        return [Project.model_validate_json(row[0]) for row in rows]

    # Keep lookup behavior consistent across callers.
    def lookup(self, selector: str) -> Project:
        projects = self.list()
        exact = [p for p in projects if p.id == selector]
        if exact:
            return exact[0]
        matches = [p for p in projects if p.name == selector]
        if not matches:
            raise ValueError(f"Unknown project: {selector}")
        if len(matches) != 1:
            raise ValueError("Ambiguous project name; use an ID or explicit path")
        return matches[0]

    # Keep unregister behavior consistent across callers.
    def unregister(self, selector: str) -> RegistryResult:
        project = self.lookup(selector)
        with self.connect() as db:
            removed = db.execute("DELETE FROM projects WHERE id=?", (project.id,)).rowcount == 1
        return RegistryResult(project_id=project.id, removed=removed)
