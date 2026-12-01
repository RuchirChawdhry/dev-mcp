import asyncio
import os
import sys

from fastmcp import Client
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dev_mcp.server import create_server


def test_mcp_shared_services(service, make_project):
    root = make_project("mcp")
    expected = service.project_context(str(root))

    async def verify():
        async with Client(create_server(service)) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == {
                "discover_projects",
                "list_projects",
                "register_project",
                "unregister_project",
                "add_workspace",
                "project_context",
                "project_capabilities",
                "project_structure",
                "list_tasks",
                "git_status",
                "doctor",
                "context_summary",
                "inspect_task",
                "run_task",
                "running_tasks",
                "cancel_task",
                "task_results",
                "discover_test_runners",
                "run_checks",
                "run_tests",
                "test_results",
                "index_refresh",
                "index_stats",
                "index_clear",
                "index_watch",
                "search_code",
                "search_across_projects",
                "search_symbols",
                "find_references",
                "find_related_tests",
                "list_adapters",
                "list_modules",
                "list_imports",
                "discover_entrypoints",
                "list_endpoints",
                "inspect_endpoint",
                "inspect_openapi",
                "find_endpoint_consumers",
                "list_components",
                "find_component_usage",
                "list_pages",
                "discover_databases",
                "database_schema",
                "database_status",
                "dependency_status",
                "service_status",
                "recent_runs",
                "failing_runs",
                "list_issues",
                "template_origin",
                "template_answers",
                "template_features",
                "template_status",
                "template_compare",
                "template_dependencies",
                "template_docs",
                "template_doctor",
                "plan_generation",
                "plan_update",
                "agent_instructions",
                "agent_docs",
                "agent_tools",
                "agent_context",
                "agent_snapshot",
                "agent_restore",
                "agent_clear_snapshot",
                "agent_hook_config",
                "agent_doctor",
                "search_packages",
                "package_dependencies",
                "package_documentation",
            }
            result = await client.call_tool("project_context", {"project": str(root)})
            assert expected.id in str(result)
            assert expected.name in str(result)

    asyncio.run(verify())


def test_standalone_stdio_transport(service, make_project):
    root = make_project("stdio")
    registered = service.register_project(str(root))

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
                assert "project_context" in {tool.name for tool in listed.tools}
                response = await session.call_tool("project_context", {"project": registered.id})
                assert not response.is_error
                assert registered.id in str(response)
                assert registered.name in str(response)

    asyncio.run(asyncio.wait_for(verify(), timeout=45))
