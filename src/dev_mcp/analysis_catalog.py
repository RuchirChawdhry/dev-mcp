"""Bounded inspection and repair of persisted analysis state."""

import json
import time

from pydantic import Field

from .models import Model
from .worker import LANGUAGES


class FileAnalysis(Model):
    path: str
    language: str
    state: str
    detail: str = ""
    engine: str | None = None
    payload: dict | None = None


class AnalysisInventory(Model):
    project_id: str
    files: list[FileAnalysis] = Field(default_factory=list)
    truncated: bool = False
    requeued: int = 0


# Provide compact state for all files or detailed results for one indexed path.
def report(service, selector, path=None, limit=100):
    if not 1 <= limit <= 100:
        raise ValueError("limit must be 1–100")
    project = service.resolve(selector)
    with service.index.connect() as db:
        rows = db.execute(
            "SELECT f.path,f.language,j.state,j.detail,a.engine,a.payload FROM files f "
            "LEFT JOIN analysis_jobs j ON j.file_id=f.id AND j.digest=f.digest "
            "LEFT JOIN analysis_details a ON a.file_id=f.id AND a.digest=f.digest "
            "WHERE f.project_id=? AND (? IS NULL OR f.path=?) ORDER BY f.path LIMIT ?",
            (project.id, path, path, limit + 1),
        ).fetchall()
    return AnalysisInventory(
        project_id=project.id,
        truncated=len(rows) > limit,
        files=[
            FileAnalysis(
                path=row[0],
                language=row[1],
                state=row[2] or "not queued",
                detail=row[3] or "",
                engine=row[4],
                payload=json.loads(row[5]) if path and row[5] else None,
            )
            for row in rows[:limit]
        ],
    )


# Retry supported file engines and opted-in graph jobs without touching source files.
def retry(service, selector):
    project = service.resolve(selector)
    languages = [language for values in LANGUAGES.values() for language in values]
    with service.index.connect(write=True) as db:
        count = db.execute(
            "UPDATE analysis_jobs SET state='queued',updated_at=?,detail='' "
            "WHERE state IN ('failed','unsupported') AND file_id IN (SELECT id FROM files WHERE project_id=?) "
            "AND language IN (" + ",".join("?" for _ in languages) + ")",
            (time.time(), project.id, *languages),
        ).rowcount
        count += db.execute(
            "UPDATE project_analysis SET state='queued',updated_at=?,detail='' "
            "WHERE project_id=? AND state='failed'",
            (time.time(), project.id),
        ).rowcount
    return AnalysisInventory(project_id=project.id, requeued=count)
