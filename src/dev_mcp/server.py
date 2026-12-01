import asyncio

from fastmcp import FastMCP

from .index_models import (
    CodeSearch,
    IndexRefresh,
    IndexStats,
    ReferenceSearch,
    SymbolSearch,
    WatchResult,
)
from .models import ExecutionResult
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
            "Use search_code and search_symbols before broad source reads. References and related tests are lexical."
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

    return server
