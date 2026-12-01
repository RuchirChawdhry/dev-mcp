"""Typed technology adapter contracts."""

from typing import Literal

from pydantic import Field

from .models import Model


class AdapterResult(Model):
    project_id: str
    warnings: list[str] = Field(default_factory=list)
    truncated: bool = False


class AdapterCapability(Model):
    name: str
    operations: list[str]
    evidence: list[str]


class AdapterInventory(AdapterResult):
    adapters: list[AdapterCapability] = Field(default_factory=list)


class SourceLocation(Model):
    path: str
    line: int = 1


class PythonModule(Model):
    name: str
    path: str
    package: bool = False


class PythonInventory(AdapterResult):
    modules: list[PythonModule] = Field(default_factory=list)


class ImportReference(SourceLocation):
    module: str
    names: list[str] = Field(default_factory=list)
    level: int = 0
    local: bool = False


class ImportInventory(AdapterResult):
    imports: list[ImportReference] = Field(default_factory=list)


class Entrypoint(SourceLocation):
    module: str
    name: str
    kind: Literal["application", "router"]
    prefix: str = ""


class EntrypointInventory(AdapterResult):
    entrypoints: list[Entrypoint] = Field(default_factory=list)


class Endpoint(SourceLocation):
    method: str
    path_template: str
    handler: str
    module: str
    mounted: bool
    router: str
    parameters: list[str] = Field(default_factory=list)


class EndpointInventory(AdapterResult):
    endpoints: list[Endpoint] = Field(default_factory=list)


class EndpointDetail(AdapterResult):
    endpoint: Endpoint
    operation: dict | None = None
    schemas: dict = Field(default_factory=dict)


class ContractOperation(Model):
    method: str
    path: str
    operation_id: str | None = None


class OpenAPIResult(AdapterResult):
    source: str | None = None
    version: str | None = None
    operations: list[ContractOperation] = Field(default_factory=list)
    missing_from_contract: list[str] = Field(default_factory=list)
    missing_from_static: list[str] = Field(default_factory=list)
    generated_types: str | None = None
    missing_generated_paths: list[str] = Field(default_factory=list)
    comparison: Literal["saved-artifact", "unavailable"] = "unavailable"


class Usage(SourceLocation):
    kind: str
    detail: str = ""


class UsageInventory(AdapterResult):
    usages: list[Usage] = Field(default_factory=list)


class ComponentProp(Model):
    binding: str
    annotation: str | None = None
    syntax: Literal["legacy", "runes"]


class Component(SourceLocation):
    name: str
    category: Literal["page", "ui", "application"]
    props: list[ComponentProp] = Field(default_factory=list)
    method: Literal["heuristic"] = "heuristic"


class ComponentInventory(AdapterResult):
    components: list[Component] = Field(default_factory=list)


class Page(Model):
    id: str | None = None
    label: str
    route: str | None = None
    source: str | None = None
    registry: str | None = None
    line: int = 1


class PageInventory(AdapterResult):
    pages: list[Page] = Field(default_factory=list)


class DatabaseLocation(Model):
    path: str
    source: str
    exists: bool


class DatabaseInventory(AdapterResult):
    databases: list[DatabaseLocation] = Field(default_factory=list)


class DatabaseObject(Model):
    name: str
    kind: str
    table: str
    ddl: str | None = None


class DatabaseTable(Model):
    name: str
    columns: list[dict] = Field(default_factory=list)
    foreign_keys: list[dict] = Field(default_factory=list)
    indexes: list[dict] = Field(default_factory=list)


class DatabaseSchema(AdapterResult):
    path: str
    objects: list[DatabaseObject] = Field(default_factory=list)
    tables: list[DatabaseTable] = Field(default_factory=list)


class DatabaseStatus(AdapterResult):
    path: str
    size_bytes: int
    wal_bytes: int = 0
    statistics: dict[str, int | str] = Field(default_factory=dict)
    integrity_mode: Literal["none", "quick", "full"] = "none"
    integrity: list[str] = Field(default_factory=list)
    healthy: bool | None = None


class Dependency(Model):
    ecosystem: Literal["python", "node"]
    group: str
    name: str
    declared: str
    installed: str | None = None
    locked: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    manifest: str


class DependencyInventory(AdapterResult):
    dependencies: list[Dependency] = Field(default_factory=list)
    python_environment: bool = False


class ServiceListener(Model):
    address: str
    pid: int | None = None
    process: str | None = None
    rss_bytes: int | None = None
    uptime_seconds: float | None = None
    workspace_owned: bool | None = None


class ServiceHealth(Model):
    name: str
    host: str
    port: int
    source: str
    listening: bool | None = None
    reachable: bool | None = None
    listeners: list[ServiceListener] = Field(default_factory=list)


class ServiceInventory(AdapterResult):
    services: list[ServiceHealth] = Field(default_factory=list)
    ownership_available: bool = False
