"""Curated agent-facing MCP adapter. The complete interface remains the CLI."""

import asyncio

from fastmcp import FastMCP

from .adapter_models import (
    ComponentInventory,
    DatabaseSchema,
    DatabaseStatus,
    EndpointInventory,
    ImportInventory,
    PageInventory,
    PythonInventory,
    UsageInventory,
)
from .agent_models import AgentClient, CheckpointInventory, Documentation, Instructions
from .forge_models import ActionRuns, Issues, IssueState, RunLimit, RunScope
from .index_models import CodeSearch, ReferenceSearch, SymbolSearch
from .models import ContextSummary, TaskBatchResult
from .package_models import Ecosystem, PackageResult
from .service import DevelopmentService


# Route create server through the shared core.
def create_server(service: DevelopmentService | None = None) -> FastMCP:
    service = service or DevelopmentService()
    server = FastMCP(
        "dev-mcp",
        instructions=(
            "Agent-first development intelligence. Use list_projects or a project path, "
            "then project_context and agent_instructions. Use compact_context for bounded live state. "
            "Use search_code and search_symbols before broad reads; references prefer AST with lexical fallback. "
            "Use list_tasks then run_tasks in explicitly trusted projects and inspect test_results. "
            "For operations not exposed here, use dev-mcp --help in the terminal. "
            "For setup use dev-mcp install CLIENT; never modify Dev MCP during application work."
        ),
    )
    for method in (
        service.list_projects,
        service.project_context,
        service.list_tasks,
        service.task_results,
        service.test_results,
    ):
        server.tool(method)

    # Run 1–10 trusted public tasks sequentially, stopping on failure. Timeout is per task; args require one task.
    @server.tool
    async def run_tasks(
        project: str, tasks: list[str], timeout: int = 300, args: list[str] | None = None
    ) -> TaskBatchResult:
        """Run 1–10 trusted public tasks sequentially, stopping on failure. Timeout is per task; args require one task."""
        return await asyncio.to_thread(service.run_tasks, project, tasks, timeout, args)

    # Return a bounded live project summary suitable for agent context recovery.
    @server.tool
    async def compact_context(project: str | None = None) -> ContextSummary:
        """Return a bounded live project summary suitable for agent context recovery."""
        return await asyncio.to_thread(service.context_summary, project)

    # List current project's nonexpired checkpoint metadata, newest first. Restore using the CLI.
    @server.tool
    async def list_checkpoints(
        project: str, client: AgentClient | None = None, limit: int = 10
    ) -> CheckpointInventory:
        """List current project's nonexpired checkpoint metadata, newest first. Restore using the CLI."""
        return await asyncio.to_thread(service.list_checkpoints, project, client, limit)

    # Search code with BM25 ranking, snippets and source ranges.
    @server.tool
    async def search_code(
        project: str, query: str, limit: int = 20, refresh_index: bool = True
    ) -> CodeSearch:
        """Search code with BM25 ranking, snippets and source ranges."""
        return await asyncio.to_thread(service.search_code, project, query, limit, refresh_index)

    # Search AST or heuristic source definitions by name and kind.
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

    # Return AST identifier occurrences with lexical fallback and line locations.
    @server.tool
    async def find_references(
        project: str, identifier: str, limit: int = 50, refresh_index: bool = True
    ) -> ReferenceSearch:
        """Return AST identifier occurrences with lexical fallback and line locations."""
        return await asyncio.to_thread(
            service.find_references, project, identifier, limit, refresh_index
        )

    # Discover Python modules and packages.
    @server.tool
    async def list_modules(project: str, query: str = "", limit: int = 100) -> PythonInventory:
        """Discover Python modules and packages."""
        return await asyncio.to_thread(service.list_modules, project, query, limit)

    # Inspect static Python import declarations.
    @server.tool
    async def list_imports(project: str, module: str = "", limit: int = 100) -> ImportInventory:
        """Inspect static Python import declarations."""
        return await asyncio.to_thread(service.list_imports, project, module, limit)

    # List static FastAPI routes and mounted prefixes.
    @server.tool
    async def list_api_endpoints(project: str) -> EndpointInventory:
        """List static FastAPI routes and mounted prefixes."""
        return await asyncio.to_thread(service.list_endpoints, project)

    # Find literal endpoint consumer and test candidates.
    @server.tool
    async def find_endpoint_consumers(project: str, path: str, limit: int = 50) -> UsageInventory:
        """Find literal endpoint consumer and test candidates."""
        return await asyncio.to_thread(service.find_endpoint_consumers, project, path, limit)

    # Discover Svelte components and heuristic prop declarations.
    @server.tool
    async def list_components(
        project: str, search: str = "", category: str = "all", limit: int = 100
    ) -> ComponentInventory:
        """Discover Svelte components and heuristic prop declarations."""
        return await asyncio.to_thread(service.list_components, project, search, category, limit)

    # Find direct and barrel import candidates for a Svelte component.
    @server.tool
    async def find_component_usage(project: str, component: str, limit: int = 50) -> UsageInventory:
        """Find direct and barrel import candidates for a Svelte component."""
        return await asyncio.to_thread(service.find_component_usage, project, component, limit)

    # Discover literal page registrations and Svelte page files.
    @server.tool
    async def list_pages(project: str, limit: int = 100) -> PageInventory:
        """Discover literal page registrations and Svelte page files."""
        return await asyncio.to_thread(service.list_pages, project, limit)

    # Inspect SQLite schema, indexes and constraints without reading records.
    @server.tool
    async def database_schema(
        project: str, database: str | None = None, table: str | None = None
    ) -> DatabaseSchema:
        """Inspect SQLite schema, indexes and constraints without reading records."""
        return await asyncio.to_thread(service.database_schema, project, database, table)

    # Inspect SQLite metadata and optional integrity checks read-only.
    @server.tool
    async def database_status(
        project: str, database: str | None = None, integrity: str = "none"
    ) -> DatabaseStatus:
        """Inspect SQLite metadata and optional integrity checks read-only."""
        return await asyncio.to_thread(service.database_status, project, database, integrity)

    # Show latest one or five Actions runs for a repository or the authenticated account.
    @server.tool
    async def recent_runs(
        project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show latest one or five Actions runs for a repository or the authenticated account."""
        return await asyncio.to_thread(service.recent_runs, project, scope, limit)

    # Show latest one or five failed Actions runs for a repository or account.
    @server.tool
    async def failing_runs(
        project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show latest one or five failed Actions runs for a repository or account."""
        return await asyncio.to_thread(service.failing_runs, project, scope, limit)

    # Show concise issues for the selected repository, excluding pull requests.
    @server.tool
    async def list_issues(
        project: str | None = None, state: IssueState = "open", limit: int = 10
    ) -> Issues:
        """Show concise issues for the selected repository, excluding pull requests."""
        return await asyncio.to_thread(service.list_issues, project, state, limit)

    # Locate applicable instruction files.
    @server.tool
    async def agent_instructions(project: str, target: str | None = None) -> Instructions:
        """Locate applicable instruction files."""
        return await asyncio.to_thread(service.agent_instructions, project, target)

    # Discover documentation references.
    @server.tool
    async def agent_docs(project: str, target: str | None = None) -> Documentation:
        """Discover documentation references."""
        return await asyncio.to_thread(service.agent_docs, project, target)

    # Find existing packages by name or keywords where supported. No installation.
    @server.tool
    async def search_packages(
        query: str, ecosystem: Ecosystem | None = None, project: str | None = None, limit: int = 10
    ) -> PackageResult:
        """Find existing packages by name or keywords where supported. No installation."""
        return await asyncio.to_thread(service.search_packages, query, ecosystem, project, limit)

    # Inspect direct declared dependencies, not a resolved graph.
    @server.tool
    async def package_deps(
        package: str, ecosystem: Ecosystem | None = None, project: str | None = None
    ) -> PackageResult:
        """Inspect direct declared dependencies, not a resolved graph."""
        return await asyncio.to_thread(service.package_dependencies, package, ecosystem, project)

    # Find package documentation and project links; do not fetch them.
    @server.tool
    async def search_package_docs(
        package: str, ecosystem: Ecosystem | None = None, project: str | None = None
    ) -> PackageResult:
        """Find package documentation and project links; do not fetch them."""
        return await asyncio.to_thread(service.package_documentation, package, ecosystem, project)

    return server
