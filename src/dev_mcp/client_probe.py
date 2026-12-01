"""Optional local transport smoke test. Protocol imports stay at this boundary."""

import asyncio
import os

from .agent_models import AgentClient
from .client_config import FORWARD, inspect_client
from .client_models import ClientProbe


# Keep verify client behavior consistent across callers.
def verify_client(client: AgentClient, override: str | None = None) -> ClientProbe:
    configured = inspect_client(client, override)
    if not configured.configured or configured.executable is None:
        return ClientProbe(
            client=client, connected=False, detail="Install this client registration first"
        )

    # Keep probe behavior consistent across callers.
    async def probe():
        from fastmcp import Client
        from fastmcp.client.transports import StdioTransport

        env = {name: os.environ[name] for name in FORWARD if name in os.environ}
        async with Client(
            StdioTransport(
                command=configured.executable, args=["serve"], env=env, keep_alive=False
            ),
            timeout=20,
        ) as connection:
            tools = await connection.list_tools()
            result = await connection.call_tool("list_projects")
            return ClientProbe(
                client=client,
                connected=not result.is_error,
                tool_count=len(tools),
                detail="Local stdio list_projects probe; does not launch the agent client",
            )

    try:
        return asyncio.run(asyncio.wait_for(probe(), timeout=30))
    except Exception as exc:
        return ClientProbe(
            client=client, connected=False, detail=f"Local stdio probe failed: {type(exc).__name__}"
        )
