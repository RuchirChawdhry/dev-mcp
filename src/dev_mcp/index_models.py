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


class CodeHit(Model):
    project_id: str
    path: str
    language: str
    line: int
    end_line: int
    score: float
    snippet: str


class CodeSearch(Model):
    query: str
    project_ids: list[str] = Field(default_factory=list)
    hits: list[CodeHit] = Field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class Symbol(Model):
    name: str
    qualified_name: str
    kind: Literal["function", "class", "type", "interface", "component", "test"]
    line: int
    end_line: int
    method: Literal["ast", "heuristic"]


class SymbolHit(Symbol):
    project_id: str
    path: str
    language: str


class SymbolSearch(Model):
    query: str
    project_ids: list[str] = Field(default_factory=list)
    hits: list[SymbolHit] = Field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class ReferenceHit(Model):
    project_id: str
    path: str
    line: int
    snippet: str
    test_name: str | None = None


class ReferenceSearch(Model):
    identifier: str
    project_ids: list[str] = Field(default_factory=list)
    hits: list[ReferenceHit] = Field(default_factory=list)
    truncated: bool = False
    method: Literal["lexical", "ast", "mixed"] = "lexical"
    warnings: list[str] = Field(default_factory=list)
