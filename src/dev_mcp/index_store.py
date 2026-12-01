"""Code index and durable analysis queue in the central registry database."""

import sqlite3
import time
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
CREATE TABLE IF NOT EXISTS analysis_jobs (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    digest TEXT NOT NULL, language TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued', updated_at REAL NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS analysis_queue ON analysis_jobs(language,state,updated_at);
CREATE TABLE IF NOT EXISTS analysis_details (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    digest TEXT NOT NULL, engine TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ast_refs (
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name TEXT NOT NULL, line INTEGER NOT NULL, kind TEXT NOT NULL,
    PRIMARY KEY(file_id,name,line,kind)
);
CREATE INDEX IF NOT EXISTS ast_ref_name ON ast_refs(name,file_id);
CREATE TABLE IF NOT EXISTS project_analysis (
    project_id TEXT PRIMARY KEY REFERENCES indexed_projects(project_id) ON DELETE CASCADE,
    digest TEXT NOT NULL, state TEXT NOT NULL, updated_at REAL NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}', detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS service_state (
    name TEXT PRIMARY KEY, heartbeat REAL NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analysis_cache (
    id INTEGER PRIMARY KEY, digest TEXT NOT NULL, language TEXT NOT NULL,
    path TEXT NOT NULL, version TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE(digest,language,path,version)
);
CREATE INDEX IF NOT EXISTS files_digest_path ON files(digest,language,path);
CREATE TRIGGER IF NOT EXISTS analysis_cache_delete AFTER DELETE ON files BEGIN
    DELETE FROM analysis_cache WHERE digest=old.digest AND language=old.language AND path=old.path
    AND NOT EXISTS(SELECT 1 FROM files WHERE digest=old.digest AND language=old.language AND path=old.path);
END;
CREATE TRIGGER IF NOT EXISTS analysis_cache_update AFTER UPDATE OF digest ON files
WHEN old.digest != new.digest BEGIN
    DELETE FROM analysis_cache WHERE digest=old.digest AND language=old.language AND path=old.path
    AND NOT EXISTS(SELECT 1 FROM files WHERE digest=old.digest AND language=old.language AND path=old.path);
END;
CREATE TABLE IF NOT EXISTS index_migrations (name TEXT PRIMARY KEY);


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
    # Share one database with project, task and checkpoint storage.
    def __init__(self, registry_path: Path):
        self.path = registry_path
        self.legacy = registry_path.with_name(registry_path.name + ".code-index.sqlite3")
        self._initialize_lock = Lock()
        self._ready = False

    # Serialize schema setup and coordinate writers across processes.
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
                    self._migrate(db)
                    self._ready = True
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    # Import old snapshots once without deleting the legacy file.
    def _migrate(self, db):
        if not self.legacy.is_file():
            return
        db.execute("ATTACH DATABASE ? AS legacy_index", (str(self.legacy),))
        try:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM index_migrations WHERE name='legacy-index-v1'"
            ).fetchone():
                tables = {
                    row[0] for row in db.execute("SELECT name FROM legacy_index.sqlite_master")
                }
                if {"indexed_projects", "files", "chunks", "symbols"} <= tables:
                    if db.execute("SELECT 1 FROM indexed_projects LIMIT 1").fetchone():
                        raise ValueError(
                            "Central index already populated; preserve legacy index for manual migration"
                        )
                    for table in ("indexed_projects", "files", "chunks", "symbols"):
                        db.execute(
                            f"INSERT OR IGNORE INTO main.{table} SELECT * FROM legacy_index.{table}"
                        )
                    db.execute("INSERT INTO index_migrations VALUES('legacy-index-v1')")
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.execute("DETACH DATABASE legacy_index")

    # Tell readers whether the background catalog is currently being maintained.
    def active(self) -> bool:
        with self.connect() as db:
            row = db.execute("SELECT heartbeat FROM service_state WHERE name='catalog'").fetchone()
        return row is not None and time.time() - row[0] < 120

    # Restrict cross-project retrieval to stored snapshots.
    def indexed_ids(self) -> set[str]:
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT project_id FROM indexed_projects")}
