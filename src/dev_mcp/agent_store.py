"""Explicit, session-scoped agent checkpoints in the local registry."""

import re
import time

from .agent_context import instruction_files
from .agent_models import AgentClient, CheckpointInventory, CheckpointSummary, Snapshot
from .execution import redact
from .models import Project
from .registry import Registry

TTL_SECONDS = 7 * 24 * 60 * 60


# Validate session in a single reusable operation.
def validate_session(client: AgentClient, session: str) -> None:
    if client not in {"codex", "claude"} or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,150}", session):
        raise ValueError("Invalid client/session identifier")


class SnapshotStore:
    # Keep reusable state local to this instance.
    def __init__(self, registry: Registry):
        self.registry = registry

    # Keep prepare behavior consistent across callers.
    def prepare(self, db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS agent_snapshots ("
            "project_id TEXT NOT NULL, client TEXT NOT NULL, session TEXT NOT NULL, "
            "saved_at REAL NOT NULL, payload TEXT NOT NULL, "
            "PRIMARY KEY(project_id,client,session))"
        )

    # Keep save behavior consistent across callers.
    def save(
        self,
        project: Project,
        client: AgentClient,
        session: str,
        task: str | None = None,
        target: str | None = None,
        completed: list[str] | None = None,
        next_steps: list[str] | None = None,
    ) -> Snapshot:
        validate_session(client, session)
        if task is not None and (not task.strip() or len(task) > 500):
            raise ValueError("Task must contain 1–500 characters")
        for values in (completed or [], next_steps or []):
            if len(values) > 10 or any(len(value) > 300 for value in values):
                raise ValueError("Maximum 10 checkpoint entries of 300 characters each")
        instructions = instruction_files(project, target)
        snap = Snapshot(
            project_id=project.id,
            client=client,
            session=session,
            saved_at=time.time(),
            task=redact(task) if task else None,
            target=target,
            completed=[redact(value) for value in completed or []],
            next_steps=[redact(value) for value in next_steps or []],
            instruction_hashes={item.path: item.sha256 for item in instructions.files},
        )
        with self.registry.connect() as db:
            self.prepare(db)
            db.execute(
                "DELETE FROM agent_snapshots WHERE saved_at < ?", (time.time() - TTL_SECONDS,)
            )
            db.execute(
                "INSERT INTO agent_snapshots VALUES(?,?,?,?,?) "
                "ON CONFLICT(project_id,client,session) DO UPDATE SET saved_at=excluded.saved_at,payload=excluded.payload",
                (project.id, client, session, snap.saved_at, snap.model_dump_json()),
            )
        return snap

    # Keep load behavior consistent across callers.
    def load(self, project: Project, client: AgentClient, session: str) -> Snapshot | None:
        validate_session(client, session)
        with self.registry.connect() as db:
            self.prepare(db)
            row = db.execute(
                "SELECT payload FROM agent_snapshots WHERE project_id=? AND client=? "
                "AND session=? AND saved_at>=?",
                (project.id, client, session, time.time() - TTL_SECONDS),
            ).fetchone()
        return Snapshot.model_validate_json(row[0]) if row else None

    # Keep list behavior consistent across callers.
    def list(
        self, project: Project, client: AgentClient | None = None, limit: int = 10
    ) -> CheckpointInventory:
        if not 1 <= limit <= 50:
            raise ValueError("limit must be 1–50")
        if client is not None and client not in {"codex", "claude"}:
            raise ValueError("Invalid client")
        query = "SELECT payload FROM agent_snapshots WHERE project_id=? AND saved_at>=?"
        params = [project.id, time.time() - TTL_SECONDS]
        if client is not None:
            query += " AND client=?"
            params.append(client)
        query += " ORDER BY saved_at DESC, client, session LIMIT ?"
        params.append(limit + 1)
        with self.registry.connect() as db:
            self.prepare(db)
            rows = db.execute(query, params).fetchall()
        checkpoints = []
        for row in rows[:limit]:
            snap = Snapshot.model_validate_json(row[0])
            checkpoints.append(
                CheckpointSummary(
                    client=snap.client,
                    session=snap.session,
                    saved_at=snap.saved_at,
                    task=snap.task,
                    target=snap.target,
                )
            )
        return CheckpointInventory(
            project_id=project.id, checkpoints=checkpoints, truncated=len(rows) > limit
        )

    # Keep clear behavior consistent across callers.
    def clear(self, project: Project, client: AgentClient, session: str) -> bool:
        validate_session(client, session)
        with self.registry.connect() as db:
            self.prepare(db)
            return (
                db.execute(
                    "DELETE FROM agent_snapshots WHERE project_id=? AND client=? AND session=?",
                    (project.id, client, session),
                ).rowcount
                == 1
            )
