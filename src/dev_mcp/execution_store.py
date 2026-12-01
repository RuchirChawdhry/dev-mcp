"""SQLite-backed execution history shared by CLI and MCP processes."""

import time

from .models import ExecutionResult
from .registry import Registry


class ExecutionStore:
    # Keep reusable state local to this instance.
    def __init__(self, registry: Registry):
        self.registry = registry

    # Keep table behavior consistent across callers.
    def _table(self, db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS executions (id TEXT PRIMARY KEY, "
            "project_id TEXT NOT NULL, started_at REAL NOT NULL, state TEXT NOT NULL, "
            "cancel_requested INTEGER NOT NULL DEFAULT 0, result TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS executions_project ON executions(project_id, started_at)"
        )

    # Keep save behavior consistent across callers.
    def save(self, result: ExecutionResult) -> None:
        with self.registry.connect() as db:
            self._table(db)
            db.execute(
                "INSERT INTO executions(id, project_id, started_at, state, result) VALUES(?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET state=excluded.state, result=excluded.result",
                (
                    result.id,
                    result.project_id,
                    result.started_at,
                    result.state,
                    result.model_dump_json(),
                ),
            )

    # Keep list behavior consistent across callers.
    def list(
        self, project_id: str, limit: int = 20, running_only: bool = False
    ) -> list[ExecutionResult]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be 1–100")
        with self.registry.connect() as db:
            self._table(db)
            query = "SELECT result, cancel_requested FROM executions WHERE project_id=?"
            if running_only:
                query += " AND state='running'"
            rows = db.execute(
                query + " ORDER BY started_at DESC LIMIT ?", (project_id, limit)
            ).fetchall()
        result = []
        for raw, cancelled in rows:
            item = ExecutionResult.model_validate_json(raw)
            item.cancel_requested = bool(cancelled)
            if (
                item.state == "running"
                and time.time() > item.started_at + item.timeout_seconds + 30
            ):
                item.state = "abandoned"
                item.detail = "Runner stopped reporting; process termination not confirmed"
            if not running_only or item.state == "running":
                result.append(item)
        return result

    # Keep cancel behavior consistent across callers.
    def cancel(self, project_id: str, execution_id: str) -> bool:
        with self.registry.connect() as db:
            self._table(db)
            return (
                db.execute(
                    "UPDATE executions SET cancel_requested=1 WHERE id=? AND project_id=? AND state='running'",
                    (execution_id, project_id),
                ).rowcount
                == 1
            )

    # Keep cancelled behavior consistent across callers.
    def cancelled(self, execution_id: str) -> bool:
        with self.registry.connect() as db:
            self._table(db)
            row = db.execute(
                "SELECT cancel_requested FROM executions WHERE id=?", (execution_id,)
            ).fetchone()
        return bool(row and row[0])
