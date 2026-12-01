import asyncio

from fastmcp import Client

from dev_mcp.server import create_server


def test_mcp_shared_services(service, make_project):
    root = make_project("mcp")
    expected = service.project_context(str(root))

    async def verify():
        async with Client(create_server(service)) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == {
                "discover_projects", "list_projects", "register_project", "unregister_project",
                "add_workspace", "project_context", "project_capabilities", "project_structure",
                "list_tasks", "git_status", "doctor", "context_summary",
            }
            result = await client.call_tool("project_context", {"project": str(root)})
            assert expected.id in str(result)
            assert expected.name in str(result)

    asyncio.run(verify())
