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
