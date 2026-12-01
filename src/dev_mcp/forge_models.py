from typing import Literal

from pydantic import Field

from .adapter_models import AdapterResult
from .models import Model

ForgeProvider = Literal["github", "gitea"]
RunScope = Literal["repo", "account"]
RunLimit = Literal[1, 5]
IssueState = Literal["open", "closed", "all"]


class ForgeTarget(Model):
    provider: ForgeProvider
    host: str
    repository: str
    remote: str = "origin"


class ActionRun(Model):
    repository: str
    id: int
    workflow: str
    branch: str | None = None
    status: str
    conclusion: str | None = None
    created_at: str | None = None
    url: str | None = None


class ActionRuns(AdapterResult):
    forge: ForgeTarget
    scope: RunScope
    failed_only: bool
    runs: list[ActionRun] = Field(default_factory=list)
    repositories_checked: int | None = None


class Issue(Model):
    number: int
    title: str
    state: str
    labels: list[str] = Field(default_factory=list)
    updated_at: str | None = None
    url: str | None = None


class Issues(AdapterResult):
    forge: ForgeTarget
    issues: list[Issue] = Field(default_factory=list)
