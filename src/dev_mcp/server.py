from fastmcp import FastMCP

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
        service.git_status,
        service.doctor,
        service.context_summary,
    ):
        server.tool(method)
    return server
