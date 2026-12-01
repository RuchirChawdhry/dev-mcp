"""Typed, read-only Copier intelligence."""

from typing import Literal

from pydantic import Field

from .adapter_models import AdapterResult
from .models import Model


class Provenance(AdapterResult):
    kind: Literal["generated", "template", "unknown"]
    answers_file: str | None = None
    source: str | None = None
    recorded_ref: str | None = None
    local_template: str | None = None
    config_file: str | None = None


class Question(Model):
    name: str
    type: str | None = None
    answered: bool = False
    secret: bool = False
    value: bool | str | int | float | None = None
    default: bool | str | int | float | None = None
    has_default: bool = False
    conditional: bool = False
    dynamic_default: bool = False
    choices: list[str] = Field(default_factory=list)


class AnswerInventory(AdapterResult):
    provenance: Provenance
    questions: list[Question] = Field(default_factory=list)
    answer_keys: list[str] = Field(default_factory=list)
    schema_available: bool = False


class Feature(Model):
    name: str
    enabled: bool | None = None
    source: Literal["answer", "default", "unknown"]


class FeatureInventory(AdapterResult):
    features: list[Feature] = Field(default_factory=list)


class TemplateVersion(Model):
    tag: str
    version: str
    prerelease: bool
    commit: str | None = None


class VersionInventory(AdapterResult):
    provenance: Provenance
    recorded_commit: str | None = None
    recorded_version: str | None = None
    checkout_commit: str | None = None
    source_matches: bool | None = None
    tags: list[TemplateVersion] = Field(default_factory=list)
    latest_local_stable: str | None = None
    update: Literal["available", "current", "ahead", "unknown"] = "unknown"


class FileComparison(Model):
    path: str
    template_path: str | None = None
    exists: bool | None = None
    status: Literal[
        "present", "missing", "identical", "modified", "dynamic", "extra_candidate", "unknown"
    ]


class TemplateComparison(AdapterResult):
    baseline_commit: str | None = None
    baseline: Literal["recorded", "selected", "working-tree"]
    files: list[FileComparison] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class FeatureDependency(Model):
    feature: str
    name: str
    ecosystem: Literal["python", "node"]
    template_path: str
    line: int
    condition: str
    enabled: bool | None = None
    declared_in_project: bool | None = None


class FeatureDependencies(AdapterResult):
    dependencies: list[FeatureDependency] = Field(default_factory=list)


class TemplateDocument(Model):
    scope: Literal["project", "template", "reference"]
    path: str
    kind: Literal["instructions", "documentation", "reference"]


class TemplateDocs(AdapterResult):
    documents: list[TemplateDocument] = Field(default_factory=list)


class CompatibilityCheck(Model):
    name: str
    status: Literal["ok", "warning", "error", "unknown"]
    detail: str


class TemplateDoctor(AdapterResult):
    checks: list[CompatibilityCheck] = Field(default_factory=list)
    ready_for_review: bool = False


class CopierPlan(AdapterResult):
    operation: Literal["copy", "update"]
    template: str | None = None
    destination: str
    target_ref: str | None = None
    argv: list[str] = Field(default_factory=list)
    cwd: str
    questions: list[str] = Field(default_factory=list)
    required_questions: list[str] = Field(default_factory=list)
    checks: list[CompatibilityCheck] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    ready_for_review: bool = False
