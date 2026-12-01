"""One-off isolated D-Bus transport reproduction; no host service changes."""
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from dev_mcp.service import DevelopmentService

def normalize(response):
    structured = response.structured_content
    if not structured:
        structured = json.loads(response.content[0].text)
    return {k: structured.get(k) for k in ("state","exit_code","stdout","stderr","detail")}

async def run():
    with tempfile.TemporaryDirectory() as directory:
        base = pathlib.Path(directory)
        root = base / "project"
        root.mkdir()
        (root / "Taskfile.yml").write_text("version: '3'\ntasks:\n  probe:\n    cmds:\n      - busctl --user list --no-pager --no-legend\n")
        config = base / "config.yml"
        config.write_text("trusted_projects:\n  - " + json.dumps(str(root)) + "\n")
        settings = {"DEV_MCP_CONFIG":str(config),"DEV_MCP_REGISTRY":str(base / "registry.sqlite3")}
        os.environ.update(settings)
        session = {k:os.environ[k] for k in ("DBUS_SESSION_BUS_ADDRESS","XDG_RUNTIME_DIR") if k in os.environ}
        assert "DBUS_SESSION_BUS_ADDRESS" in session
        direct = DevelopmentService().run_task(str(root),"probe",timeout=10)
        print("DIRECT",direct.state,direct.exit_code,flush=True)
        assert direct.state == "succeeded", direct.stderr
        results = {}
        for client in ("sdk","fastmcp"):
            for forward in (False,True):
                env = {**settings,**(session if forward else {})}
                if client=="sdk":
                    params=StdioServerParameters(command=sys.executable,args=["-m","dev_mcp","serve"],env=env)
                    async with stdio_client(params) as (read,write):
                        async with ClientSession(read,write) as s:
                            await s.initialize()
                            response=await s.call_tool("run_task",{"project":str(root),"task":"probe","timeout":10})
                else:
                    transport=StdioTransport(command=sys.executable,args=["-m","dev_mcp","serve"],env=env,cwd=str(root),keep_alive=False)
                    async with Client(transport,timeout=25) as s:
                        response=await s.call_tool("run_task",{"project":str(root),"task":"probe","timeout":10})
                result=normalize(response)
                results[f"{client}/{forward}"]=result["state"]
                print("RESULT",client,"forward=",forward,json.dumps(result),flush=True)
        print("MATRIX",json.dumps(results),flush=True)
        assert results["sdk/True"]=="succeeded"
        assert results["fastmcp/True"]=="succeeded"

asyncio.run(asyncio.wait_for(run(),timeout=120))
