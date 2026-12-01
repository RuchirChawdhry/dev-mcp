import asyncio
import os
import sys

from fastmcp import Client
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dev_mcp.server import create_server


# Guard mcp shared services against regressions.
def test_mcp_shared_services(service, make_project):
    root = make_project("mcp")
    expected = service.project_context(str(root))

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == {
                "list_projects",
                "project_context",
                "list_tasks",
                "run_tasks",
                "task_results",
                "compact_context",
                "test_results",
                "search_code",
                "search_symbols",
                "find_references",
                "list_modules",
                "list_imports",
                "list_api_endpoints",
                "find_endpoint_consumers",
                "list_components",
                "find_component_usage",
                "list_pages",
                "database_schema",
                "database_status",
                "recent_runs",
                "failing_runs",
                "list_issues",
                "agent_instructions",
                "agent_docs",
                "list_checkpoints",
                "search_packages",
                "package_deps",
                "search_package_docs",
            }
            result = await client.call_tool("project_context", {"project": str(root)})
            assert expected.id in str(result)
            assert expected.name in str(result)

    asyncio.run(verify())


# Guard standalone stdio transport against regressions.
def test_standalone_stdio_transport(service, make_project):
    root = make_project("stdio")
    registered = service.register_project(str(root))

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "dev_mcp", "serve"],
            env=dict(os.environ),
        )
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                listed = await session.list_tools()
                assert {tool.name for tool in listed.tools} == {
                    "list_projects",
                    "project_context",
                    "list_tasks",
                    "run_tasks",
                    "task_results",
                    "compact_context",
                    "test_results",
                    "search_code",
                    "search_symbols",
                    "find_references",
                    "list_modules",
                    "list_imports",
                    "list_api_endpoints",
                    "find_endpoint_consumers",
                    "list_components",
                    "find_component_usage",
                    "list_pages",
                    "database_schema",
                    "database_status",
                    "recent_runs",
                    "failing_runs",
                    "list_issues",
                    "agent_instructions",
                    "agent_docs",
                    "list_checkpoints",
                    "search_packages",
                    "package_deps",
                    "search_package_docs",
                }
                response = await session.call_tool("project_context", {"project": registered.id})
                assert not response.is_error
                assert registered.id in str(response)
                assert registered.name in str(response)

    asyncio.run(asyncio.wait_for(verify(), timeout=45))
