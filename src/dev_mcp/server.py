import asyncio

from fastmcp import FastMCP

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
            "Use run_tests and test_results for focused verification; report freshness is mtime-based."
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

    return server
