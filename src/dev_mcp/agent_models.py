"""Typed agent context contracts."""

from typing import Literal

from pydantic import Field

from .adapter_models import AdapterResult
from .models import Model

Profile = Literal["compact", "onboarding", "task"]
AgentClient = Literal["codex", "claude"]


class InstructionFile(Model):
    path: str
    scope: str
    kind: Literal["agents", "claude", "configured"]
    text: str
    sha256: str
    truncated: bool = False


class Instructions(AdapterResult):
    target: str | None = None
    files: list[InstructionFile] = Field(default_factory=list)


class DocumentReference(Model):
    path: str
    kind: Literal["local", "url"]
    source: str


class Documentation(AdapterResult):
    references: list[DocumentReference] = Field(default_factory=list)


class ToolHint(Model):
    name: str
    purpose: str
    cli: str
    available: bool | None = None


class AgentTools(AdapterResult):
    tools: list[ToolHint] = Field(default_factory=list)


class ContextSection(Model):
    name: str
    text: str


class AgentContext(AdapterResult):
    profile: Profile
    budget_tokens: int
    token_upper_bound: int = 0
    text: str = ""
    included: list[str] = Field(default_factory=list)
    omitted: list[str] = Field(default_factory=list)
    target: str | None = None


class Snapshot(Model):
    project_id: str
    client: AgentClient
    session: str
    saved_at: float
    target: str | None = None
    task: str | None = None
    completed: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    instruction_hashes: dict[str, str] = Field(default_factory=dict)


class CheckpointSummary(Model):
    client: AgentClient
    session: str
    saved_at: float
    target: str | None = None
    task: str | None = None


class CheckpointInventory(AdapterResult):
    checkpoints: list[CheckpointSummary] = Field(default_factory=list)


class RestoredContext(AdapterResult):
    context: AgentContext
    snapshot_found: bool = False
    saved_at: float | None = None
    changed_instructions: list[str] = Field(default_factory=list)


class HookConfiguration(Model):
    client: AgentClient
    path: str
    settings: dict
    instructions: list[str] = Field(default_factory=list)


class AgentDiagnostic(Model):
    name: str
    status: Literal["ok", "warning", "unknown"]
    detail: str


class AgentDiagnostics(AdapterResult):
    checks: list[AgentDiagnostic] = Field(default_factory=list)
