import asyncio

from fastmcp import FastMCP

from .adapter_models import (
    AdapterInventory,
    ComponentInventory,
    DatabaseInventory,
    DatabaseSchema,
    DatabaseStatus,
    DependencyInventory,
    EndpointDetail,
    EndpointInventory,
    EntrypointInventory,
    ImportInventory,
    OpenAPIResult,
    PageInventory,
    PythonInventory,
    ServiceInventory,
    UsageInventory,
)
from .agent_models import (
    AgentClient,
    AgentContext,
    AgentDiagnostics,
    AgentTools,
    Documentation,
    HookConfiguration,
    Instructions,
    Profile,
    RestoredContext,
    Snapshot,
)
from .copier_models import (
    AnswerInventory,
    CopierPlan,
    FeatureDependencies,
    FeatureInventory,
    Provenance,
    TemplateComparison,
    TemplateDocs,
    TemplateDoctor,
    VersionInventory,
)
from .forge_models import ActionRuns, Issues, IssueState, RunLimit, RunScope
from .index_models import (
    CodeSearch,
    IndexRefresh,
    IndexStats,
    ReferenceSearch,
    SymbolSearch,
    WatchResult,
)
from .models import ExecutionResult, RegistryResult
from .package_models import Ecosystem, PackageResult
from .service import DevelopmentService


def create_server(service: DevelopmentService | None = None) -> FastMCP:
    service = service or DevelopmentService()
    server = FastMCP(
        "dev-mcp",
        instructions=(
            "Local development intelligence. Discover and list projects, then pass an explicit "
            "project ID or path to inspection tools. Never modify Dev MCP during application work. "
            "Discovery is static. Execution requires explicit user trust in the global configuration. "
            "Use run_tests and test_results for focused verification; report freshness is mtime-based. "
            "Use search_code and search_symbols before broad source reads. References and related tests are lexical. "
            "Use agent_context for compact onboarding and agent_instructions for applicable project rules."
        ),
    )
    for method in (
        service.discover_projects,
        service.list_projects,
        service.register_project,
        service.unregister_project,
        service.add_workspace,
        service.project_context,
        service.project_capabilities,
        service.project_structure,
        service.list_tasks,
        service.inspect_task,
        service.running_tasks,
        service.cancel_task,
        service.task_results,
        service.discover_test_runners,
        service.test_results,
        service.git_status,
        service.doctor,
        service.context_summary,
        service.search_across_projects,
    ):
        server.tool(method)

    @server.tool
    async def run_task(
        project: str, task: str, timeout: int = 300, args: list[str] | None = None
    ) -> ExecutionResult:
        """Run a public Task in a user-trusted project; cancellation is a separate operation."""
        return await asyncio.to_thread(service.run_task, project, task, timeout, args)

    @server.tool
    async def run_checks(project: str, scope: str = "check", timeout: int = 300) -> ExecutionResult:
        """Run the mapped check task or a named public task in a trusted project."""
        return await asyncio.to_thread(service.run_checks, project, scope, timeout)

    @server.tool
    async def run_tests(
        project: str, files: list[str] | None = None, match: str | None = None, timeout: int = 600
    ) -> ExecutionResult:
        """Run mapped tests; focused selection requires a supported runner and CLI_ARGS forwarding."""
        return await asyncio.to_thread(service.run_tests, project, files, match, timeout)

    @server.tool
    async def index_refresh(project: str, force: bool = False) -> IndexRefresh:
        """Refresh the local source index; force re-reads every eligible file."""
        return await asyncio.to_thread(service.index_refresh, project, force)

    @server.tool
    async def index_stats(project: str, live: bool = True) -> IndexStats:
        """Inspect index counts and freshness."""
        return await asyncio.to_thread(service.index_stats, project, live)

    @server.tool
    async def index_clear(project: str) -> IndexStats:
        """Clear one project's local index without deleting project files."""
        return await asyncio.to_thread(service.index_clear, project)

    @server.tool
    async def index_watch(project: str, seconds: int = 30) -> WatchResult:
        """Watch a project for a bounded foreground interval and refresh on file changes."""
        return await asyncio.to_thread(service.index_watch, project, seconds)

    @server.tool
    async def search_code(
        project: str, query: str, limit: int = 20, refresh_index: bool = True
    ) -> CodeSearch:
        """Search code with BM25 ranking, snippets and source ranges."""
        return await asyncio.to_thread(service.search_code, project, query, limit, refresh_index)

    @server.tool
    async def search_symbols(
        project: str,
        query: str = "",
        kind: str | None = None,
        limit: int = 30,
        refresh_index: bool = True,
    ) -> SymbolSearch:
        """Search AST or heuristic source definitions by name and kind."""
        return await asyncio.to_thread(
            service.search_symbols, project, query, kind, limit, refresh_index
        )

    @server.tool
    async def find_references(
        project: str, identifier: str, limit: int = 50, refresh_index: bool = True
    ) -> ReferenceSearch:
        """Return lexical identifier matches with line locations."""
        return await asyncio.to_thread(
            service.find_references, project, identifier, limit, refresh_index
        )

    @server.tool
    async def find_related_tests(
        project: str, identifier: str, limit: int = 50, refresh_index: bool = True
    ) -> ReferenceSearch:
        """Return candidate tests mentioning an identifier, not coverage results."""
        return await asyncio.to_thread(
            service.find_related_tests, project, identifier, limit, refresh_index
        )

    @server.tool
    async def list_adapters(project: str) -> AdapterInventory:
        """Discover supported technology adapters and evidence."""
        return await asyncio.to_thread(service.list_adapters, project)

    @server.tool
    async def list_modules(project: str, query: str = "", limit: int = 100) -> PythonInventory:
        """Discover Python modules and packages."""
        return await asyncio.to_thread(service.list_modules, project, query, limit)

    @server.tool
    async def list_imports(project: str, module: str = "", limit: int = 100) -> ImportInventory:
        """Inspect static Python import declarations."""
        return await asyncio.to_thread(service.list_imports, project, module, limit)

    @server.tool
    async def discover_entrypoints(project: str) -> EntrypointInventory:
        """Discover literal FastAPI apps and routers."""
        return await asyncio.to_thread(service.discover_entrypoints, project)

    @server.tool
    async def list_endpoints(project: str) -> EndpointInventory:
        """List static FastAPI routes and mounted prefixes."""
        return await asyncio.to_thread(service.list_endpoints, project)

    @server.tool
    async def inspect_endpoint(project: str, method: str, path: str) -> EndpointDetail:
        """Inspect a static route and matching saved OpenAPI operation."""
        return await asyncio.to_thread(service.inspect_endpoint, project, method, path)

    @server.tool
    async def inspect_openapi(project: str) -> OpenAPIResult:
        """Compare saved OpenAPI operations with static routes and generated path presence."""
        return await asyncio.to_thread(service.inspect_openapi, project)

    @server.tool
    async def find_endpoint_consumers(project: str, path: str, limit: int = 50) -> UsageInventory:
        """Find literal endpoint consumer and test candidates."""
        return await asyncio.to_thread(service.find_endpoint_consumers, project, path, limit)

    @server.tool
    async def list_components(
        project: str, search: str = "", category: str = "all", limit: int = 100
    ) -> ComponentInventory:
        """Discover Svelte components and heuristic prop declarations."""
        return await asyncio.to_thread(service.list_components, project, search, category, limit)

    @server.tool
    async def find_component_usage(project: str, component: str, limit: int = 50) -> UsageInventory:
        """Find direct and barrel import candidates for a Svelte component."""
        return await asyncio.to_thread(service.find_component_usage, project, component, limit)

    @server.tool
    async def list_pages(project: str, limit: int = 100) -> PageInventory:
        """Discover literal page registrations and Svelte page files."""
        return await asyncio.to_thread(service.list_pages, project, limit)

    @server.tool
    async def discover_databases(project: str) -> DatabaseInventory:
        """Discover workspace-local SQLite database configuration."""
        return await asyncio.to_thread(service.discover_databases, project)

    @server.tool
    async def database_schema(
        project: str, database: str | None = None, table: str | None = None
    ) -> DatabaseSchema:
        """Inspect SQLite schema, indexes and constraints without reading records."""
        return await asyncio.to_thread(service.database_schema, project, database, table)

    @server.tool
    async def database_status(
        project: str, database: str | None = None, integrity: str = "none"
    ) -> DatabaseStatus:
        """Inspect SQLite metadata and optional integrity checks read-only."""
        return await asyncio.to_thread(service.database_status, project, database, integrity)

    @server.tool
    async def dependency_status(project: str, limit: int = 150) -> DependencyInventory:
        """Compare project declarations, lock metadata and installed versions."""
        return await asyncio.to_thread(service.dependency_status, project, limit)

    @server.tool
    async def service_status(project: str, probe: bool = False) -> ServiceInventory:
        """Inspect configured loopback listeners and optional TCP reachability."""
        return await asyncio.to_thread(service.service_status, project, probe)

    @server.tool
    async def recent_runs(
        project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show latest one or five Actions runs for a repository or the authenticated account."""
        return await asyncio.to_thread(service.recent_runs, project, scope, limit)

    @server.tool
    async def failing_runs(
        project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show latest one or five failed Actions runs for a repository or account."""
        return await asyncio.to_thread(service.failing_runs, project, scope, limit)

    @server.tool
    async def list_issues(
        project: str | None = None, state: IssueState = "open", limit: int = 10
    ) -> Issues:
        """Show concise issues for the selected repository, excluding pull requests."""
        return await asyncio.to_thread(service.list_issues, project, state, limit)

    @server.tool
    async def template_origin(project: str, template: str | None = None) -> Provenance:
        """Discover recorded Copier source and revision."""
        return await asyncio.to_thread(service.template_origin, project, template)

    @server.tool
    async def template_answers(
        project: str, template: str | None = None, ref: str | None = None
    ) -> AnswerInventory:
        """Inspect static questions and non-secret saved answers."""
        return await asyncio.to_thread(service.template_answers, project, template, ref)

    @server.tool
    async def template_features(
        project: str, template: str | None = None, ref: str | None = None
    ) -> FeatureInventory:
        """Discover enabled, disabled and unknown feature flags."""
        return await asyncio.to_thread(service.template_features, project, template, ref)

    @server.tool
    async def template_status(project: str, template: str | None = None) -> VersionInventory:
        """Inspect locally available versions and update candidates."""
        return await asyncio.to_thread(service.template_status, project, template)

    @server.tool
    async def template_compare(
        project: str, template: str | None = None, ref: str | None = None, limit: int = 100
    ) -> TemplateComparison:
        """Compare static template layout and literal files with the generated project."""
        return await asyncio.to_thread(service.template_compare, project, template, ref, limit)

    @server.tool
    async def template_dependencies(
        project: str, template: str | None = None, ref: str | None = None
    ) -> FeatureDependencies:
        """Identify feature-conditioned dependency candidates."""
        return await asyncio.to_thread(service.template_dependencies, project, template, ref)

    @server.tool
    async def template_docs(
        project: str, template: str | None = None, ref: str | None = None
    ) -> TemplateDocs:
        """Locate project and template documentation and instructions."""
        return await asyncio.to_thread(service.template_docs, project, template, ref)

    @server.tool
    async def template_doctor(
        project: str, template: str | None = None, ref: str | None = None
    ) -> TemplateDoctor:
        """Check static Copier compatibility and review requirements."""
        return await asyncio.to_thread(service.template_doctor, project, template, ref)

    @server.tool
    async def plan_generation(
        project: str, destination: str, template: str | None = None, ref: str | None = None
    ) -> CopierPlan:
        """Plan Copier generation without running it."""
        return await asyncio.to_thread(service.plan_generation, project, destination, template, ref)

    @server.tool
    async def plan_update(
        project: str, template: str | None = None, ref: str | None = None
    ) -> CopierPlan:
        """Plan a Copier update without running it."""
        return await asyncio.to_thread(service.plan_update, project, template, ref)

    @server.tool
    async def agent_instructions(project: str, target: str | None = None) -> Instructions:
        """Locate applicable instruction files."""
        return await asyncio.to_thread(service.agent_instructions, project, target)

    @server.tool
    async def agent_docs(project: str, target: str | None = None) -> Documentation:
        """Discover documentation references."""
        return await asyncio.to_thread(service.agent_docs, project, target)

    @server.tool
    async def agent_tools(project: str) -> AgentTools:
        """Discover relevant development tools."""
        return await asyncio.to_thread(service.agent_tools, project)

    @server.tool
    async def agent_context(
        project: str,
        profile: Profile = "compact",
        target: str | None = None,
        task: str | None = None,
        query: str | None = None,
        budget: int = 4000,
    ) -> AgentContext:
        """Build budgeted project context."""
        return await asyncio.to_thread(
            service.agent_context, project, profile, target, task, query, budget
        )

    @server.tool
    async def agent_snapshot(
        project: str,
        client: AgentClient,
        session: str,
        task: str | None = None,
        target: str | None = None,
        completed: list[str] | None = None,
        next_steps: list[str] | None = None,
    ) -> Snapshot:
        """Save an explicit session checkpoint."""
        return await asyncio.to_thread(
            service.agent_snapshot, project, client, session, task, target, completed, next_steps
        )

    @server.tool
    async def agent_restore(
        project: str,
        client: AgentClient,
        session: str,
        budget: int = 4000,
        target: str | None = None,
    ) -> RestoredContext:
        """Restore a checkpoint with fresh project state."""
        return await asyncio.to_thread(
            service.agent_restore, project, client, session, budget, target
        )

    @server.tool
    async def agent_clear_snapshot(
        project: str, client: AgentClient, session: str
    ) -> RegistryResult:
        """Clear a session checkpoint."""
        return await asyncio.to_thread(service.agent_clear_snapshot, project, client, session)

    @server.tool
    async def agent_hook_config(client: AgentClient) -> HookConfiguration:
        """Print a review-only hook configuration."""
        return await asyncio.to_thread(service.agent_hook_config, client)

    @server.tool
    async def agent_doctor(project: str) -> AgentDiagnostics:
        """Inspect agent integration."""
        return await asyncio.to_thread(service.agent_doctor, project)

    @server.tool
    async def search_packages(query: str, ecosystem: Ecosystem | None = None,
                              project: str | None = None, limit: int = 10) -> PackageResult:
        """Find existing packages by name or keywords where supported. No installation."""
        return await asyncio.to_thread(service.search_packages, query, ecosystem, project, limit)

    @server.tool
    async def package_dependencies(package: str, ecosystem: Ecosystem | None = None,
                                   project: str | None = None) -> PackageResult:
        """Inspect direct declared dependencies, not a resolved graph."""
        return await asyncio.to_thread(service.package_dependencies, package, ecosystem, project)

    @server.tool
    async def package_documentation(package: str, ecosystem: Ecosystem | None = None,
                                    project: str | None = None) -> PackageResult:
        """Find package documentation and project links; do not fetch them."""
        return await asyncio.to_thread(service.package_documentation, package, ecosystem, project)

    return server
