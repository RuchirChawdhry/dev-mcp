"""Local SQLite index, separate from the project registry."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

SCHEMA = """
CREATE TABLE IF NOT EXISTS indexed_projects (
    project_id TEXT PRIMARY KEY, root TEXT NOT NULL, indexed_at REAL NOT NULL,
    complete INTEGER NOT NULL, skipped INTEGER NOT NULL, warnings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES indexed_projects(project_id)
        ON DELETE CASCADE,
    path TEXT NOT NULL, mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,
    digest TEXT NOT NULL, language TEXT NOT NULL, UNIQUE(project_id, path)
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    line INTEGER NOT NULL, text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_file ON chunks(file_id);
CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name TEXT NOT NULL, qualified_name TEXT NOT NULL, kind TEXT NOT NULL,
    line INTEGER NOT NULL, end_line INTEGER NOT NULL, method TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS symbols_file ON symbols(file_id);
CREATE INDEX IF NOT EXISTS symbols_name ON symbols(name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS analysis_cache (
    id INTEGER PRIMARY KEY, digest TEXT NOT NULL, language TEXT NOT NULL,
    path TEXT NOT NULL, version TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE(digest, language, path, version)
);

CREATE VIRTUAL TABLE IF NOT EXISTS code_fts USING fts5(
    text, content='chunks', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO code_fts(rowid,text) VALUES (new.id,new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO code_fts(code_fts,rowid,text) VALUES ('delete',old.id,old.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO code_fts(code_fts,rowid,text) VALUES ('delete',old.id,old.text);
    INSERT INTO code_fts(rowid,text) VALUES (new.id,new.text);
END;
"""


class IndexStore:
    def __init__(self, registry_path: Path):
        self.path = registry_path.with_name(registry_path.name + ".code-index.sqlite3")
        self._initialize_lock = Lock()
        self._ready = False

    @contextmanager
    def connect(self, write: bool = False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("PRAGMA foreign_keys=ON")
            with self._initialize_lock:
                if not self._ready:
                    db.execute("PRAGMA journal_mode=WAL")
                    db.executescript(SCHEMA)
                    self._ready = True
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def indexed_ids(self) -> set[str]:
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT project_id FROM indexed_projects")}
