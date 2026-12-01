from typing import Literal

from pydantic import Field

from .models import Model


class IndexStats(Model):
    project_id: str
    indexed_at: float | None = None
    files: int = 0
    chunks: int = 0
    symbols: int = 0
    bytes: int = 0
    freshness: Literal["missing", "fresh", "stale", "unknown"] = "missing"
    changed: int = 0
    removed: int = 0
    skipped: int = 0
    complete: bool = True
    warnings: list[str] = Field(default_factory=list)


class IndexRefresh(Model):
    stats: IndexStats
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    duration_ms: float = 0


class WatchResult(Model):
    project_id: str
    refreshes: int
    events: int
    stats: IndexStats
