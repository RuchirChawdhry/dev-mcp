from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GlobalConfig(Model):
    schema_version: Literal[1] = 1
    workspaces: list[Path] = Field(default_factory=list)
    trusted_projects: list[Path] = Field(default_factory=list)
    registry_path: Path | None = None
    max_depth: int = Field(default=4, ge=0, le=12)
    max_projects: int = Field(default=200, ge=1, le=2000)


class ServiceConfig(Model):
    host: Literal["127.0.0.1", "::1", "localhost"] = "127.0.0.1"
    port: int = Field(ge=1, le=65535)


class ProjectConfig(Model):
    schema_version: Literal[1] = 1
    name: str | None = None
    stacks: list[str] = Field(default_factory=list)
    tasks: dict[str, str] = Field(default_factory=dict)
    documentation: list[str] = Field(default_factory=list)
    test_runner: (
        Literal["pytest", "playwright", "vitest", "jest", "ctest", "cargo", "gradle", "go"] | None
    ) = None
    test_reports: list[str] = Field(default_factory=list)
    index_exclude: list[str] = Field(default_factory=list)
    index_knip: bool = False
    openapi_path: str | None = None
    generated_types_path: str | None = None
    database_paths: list[str] = Field(default_factory=list)
    services: dict[str, ServiceConfig] = Field(default_factory=dict)
    forge_provider: Literal["github", "gitea"] | None = None
    forge_remote: str = "origin"
    copier_template: str | None = None
    copier_answers_file: str | None = None


class GitIdentity(Model):
    root: Path
    git_dir: Path
    worktree: bool


class Project(Model):
    id: str
    name: str
    root: Path
    stacks: list[str]
    manifests: list[str]
    git: GitIdentity | None = None
    template_source: str | None = None
    template_version: str | None = None
    features: dict[str, bool] = Field(default_factory=dict)
    documentation: list[str] = Field(default_factory=list)


class DiscoveryResult(Model):
    projects: list[Project]
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class TaskInfo(Model):
    name: str
    description: str = ""
    internal: bool = False
    source: str | None = None
    aliases: list[str] = Field(default_factory=list)


class TaskInventory(Model):
    project_id: str
    source: str | None = None
    tasks: list[TaskInfo] = Field(default_factory=list)
    includes: list[str] = Field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class CapabilityEvidence(Model):
    task: str
    source: str | None = None
    inferred_by: Literal["exact", "synonym", "alias", "namespace", "configured"]


class Capabilities(Model):
    project_id: str
    operations: dict[str, str]
    evidence: dict[str, CapabilityEvidence] = Field(default_factory=dict)
    git: bool
    stacks: list[str]
    warnings: list[str] = Field(default_factory=list)


class Structure(Model):
    project_id: str
    paths: list[str]
    truncated: bool


class GitChange(Model):
    path: str
    staged: str
    unstaged: str
    original_path: str | None = None


class GitStatus(Model):
    project_id: str
    branch: str | None = None
    changes: list[GitChange] = Field(default_factory=list)
    total: int = 0
    available: bool = True
    detail: str | None = None


class Diagnostic(Model):
    name: str
    status: Literal["ok", "warning", "error"]
    detail: str


class DoctorResult(Model):
    ok: bool
    checks: list[Diagnostic]


class ContextSummary(Model):
    project_id: str
    summary: str


class RegistryResult(Model):
    project_id: str
    removed: bool


class ConfigResult(Model):
    path: Path
    config: GlobalConfig


class ErrorResult(Model):
    error: str
    detail: str


class TaskDetail(Model):
    project_id: str
    task: TaskInfo
    commands: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    accepts_cli_args: bool = False
    warnings: list[str] = Field(default_factory=list)


class ExecutionResult(Model):
    id: str
    project_id: str
    task: str
    state: Literal["running", "succeeded", "failed", "cancelled", "timed_out", "abandoned"]
    started_at: float
    finished_at: float | None = None
    duration_seconds: float | None = None
    timeout_seconds: int
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    output_truncated: bool = False
    cancel_requested: bool = False
    detail: str | None = None


class TaskBatchResult(Model):
    project_id: str
    ok: bool
    results: list[ExecutionResult] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)


class CancellationResult(Model):
    project_id: str
    execution_id: str
    requested: bool


class TestRunner(Model):
    name: Literal["pytest", "playwright", "vitest", "jest", "ctest", "cargo", "gradle", "go"]
    evidence: str
    selected: bool = False


class TestRunnerInventory(Model):
    project_id: str
    task: str | None = None
    runners: list[TestRunner] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TestFailure(Model):
    name: str
    suite: str | None = None
    file: str | None = None
    line: int | None = None
    message: str = ""
    trace: str = ""
    status: Literal["failed", "error"] = "failed"


class TestReport(Model):
    path: str
    format: Literal["ctrf", "junit"]
    modified_at: float
    total: int
    passed: int
    failed: int
    skipped: int
    other: int = 0
    failures: list[TestFailure] = Field(default_factory=list)
    freshness: Literal["fresh", "stale", "unknown"] = "unknown"
    newer_sources: list[str] = Field(default_factory=list)


class TestResults(Model):
    project_id: str
    reports: list[TestReport] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
