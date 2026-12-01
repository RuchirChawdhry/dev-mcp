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
            "Discovery does not execute project commands; Task inventories are static."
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
        service.git_status,
        service.doctor,
        service.context_summary,
    ):
        server.tool(method)
    @server.tool
    async def run_task(project: str, task: str, timeout: int = 300, args: list[str] | None = None) -> ExecutionResult:
        """Run a public Task in a user-trusted project; cancellation is a separate operation."""
        return await asyncio.to_thread(service.run_task, project, task, timeout, args)

    return server
