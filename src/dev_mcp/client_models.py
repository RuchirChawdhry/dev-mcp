"""CLI-only client administration results; never include environment values."""

from typing import Literal

from pydantic import Field

from .agent_models import AgentClient
from .models import Model


class ClientRegistration(Model):
    client: AgentClient
    config_path: str
    state: Literal[
        "missing", "configured", "installed", "updated", "unchanged", "removed", "planned"
    ]
    configured: bool
    changed: bool = False
    client_available: bool
    executable: str | None = None
    forwarding: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ClientProbe(Model):
    client: AgentClient
    connected: bool
    tool_count: int = 0
    doctor_ok: bool | None = None
    detail: str
