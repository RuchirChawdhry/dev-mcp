"""Exercise the real stdio -> Dev MCP -> Go Task -> D-Bus chain."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from contextlib import contextmanager

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dev_mcp import session_env
from dev_mcp.execution import runner_environment

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux user runtime semantics")


# Keep runtime behavior consistent across callers.
@pytest.fixture
def runtime(tmp_path, monkeypatch):
    directory = tmp_path / "runtime"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(session_env, "default_runtime", lambda uid: directory)
    return directory


# Guard missing variables recovered without mutating parent against regressions.
def test_missing_variables_recovered_without_mutating_parent(runtime):
    with socket.socket(socket.AF_UNIX) as bus:
        bus.bind(str(runtime / "bus"))
        supplied = {"PATH": "/usr/bin"}
        result = session_env.session_environment(supplied)
        assert result["XDG_RUNTIME_DIR"] == str(runtime)
        assert result["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={runtime}/bus"
        assert supplied == {"PATH": "/usr/bin"}


# Guard preserve forwarded variables against regressions.
def test_preserve_forwarded_variables(runtime):
    supplied = {
        "XDG_RUNTIME_DIR": "/custom/runtime",
        "DBUS_SESSION_BUS_ADDRESS": "unix:abstract=custom",
    }
    assert session_env.session_environment(supplied) == supplied


# Guard reject unsafe paths against regressions.
def test_reject_unsafe_paths(runtime, tmp_path, monkeypatch):
    runtime.chmod(0o755)
    assert session_env.session_environment({}) == {}
    runtime.chmod(0o700)
    (runtime / "bus").touch()
    assert "DBUS_SESSION_BUS_ADDRESS" not in session_env.session_environment({})
    (runtime / "bus").unlink()
    with socket.socket(socket.AF_UNIX) as bus:
        actual = tmp_path / "external"
        bus.bind(str(actual))
        (runtime / "bus").symlink_to(actual)
        assert "DBUS_SESSION_BUS_ADDRESS" not in session_env.session_environment({})
        (runtime / "bus").unlink()
    alias = tmp_path / "alias"
    alias.symlink_to(runtime, target_is_directory=True)
    monkeypatch.setattr(session_env, "default_runtime", lambda uid: alias)
    assert session_env.session_environment({}) == {}


# Guard runner environment retains explicit values against regressions.
def test_runner_environment_retains_explicit_values(runtime, monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:abstract=custom")
    monkeypatch.setenv("VIRTUAL_ENV", "/unrelated")
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    env = runner_environment()
    assert env["XDG_RUNTIME_DIR"] == str(runtime)
    assert env["DBUS_SESSION_BUS_ADDRESS"] == "unix:abstract=custom"
    assert "VIRTUAL_ENV" not in env


# Keep isolated bus behavior consistent across callers.
@contextmanager
def isolated_bus(directory):
    with subprocess.Popen(
        [
            "dbus-daemon",
            "--session",
            "--nofork",
            "--nopidfile",
            "--address=unix:path=" + str(directory / "bus"),
            "--print-address=1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as daemon:
        try:
            import select

            readable, _, _ = select.select([daemon.stdout], [], [], 10)
            assert readable, "D-Bus daemon did not start"
            address = daemon.stdout.readline().strip()
            assert address.startswith("unix:path=")
            yield address
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait()


# Guard real stdio session bus recovery against regressions.
@pytest.mark.parametrize("transport", ["sdk", "fastmcp"])
@pytest.mark.skipif(
    not all(shutil.which(name) for name in ("task", "dbus-daemon", "busctl")),
    reason="Requires native Task and D-Bus executables",
)
def test_real_stdio_session_bus_recovery(tmp_path, monkeypatch, transport):
    directory = tmp_path / "run"
    directory.mkdir(mode=0o700)
    root = tmp_path / "project"
    root.mkdir()
    (root / "Taskfile.yml").write_text(
        "version: '3'\ntasks:\n  probe:\n    cmds:\n      - printenv DBUS_SESSION_BUS_ADDRESS\n      - busctl --user list --no-pager --no-legend\n",
        encoding="utf-8",
    )
    config = tmp_path / "config.yml"
    config.write_text("trusted_projects:\n  - " + json.dumps(str(root)) + "\n", encoding="utf-8")
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    env = {
        "DEV_MCP_CONFIG": str(config),
        "DEV_MCP_REGISTRY": str(tmp_path / "registry.sqlite3"),
        "XDG_RUNTIME_DIR": str(directory),
        "PATH": os.environ["PATH"],
    }

    # Keep call behavior consistent across callers.
    async def call():
        args = ["-m", "dev_mcp", "serve"]
        inputs = {"project": str(root), "tasks": ["probe"], "timeout": 15}
        if transport == "sdk":
            params = StdioServerParameters(command=sys.executable, args=args, env=env)
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    return await session.call_tool("run_tasks", inputs)
        async with Client(
            StdioTransport(command=sys.executable, args=args, env=env, keep_alive=False),
            timeout=30,
        ) as client:
            return await client.call_tool("run_tasks", inputs)

    with isolated_bus(directory):
        response = asyncio.run(asyncio.wait_for(call(), timeout=45))
        assert not response.is_error, response
        payload = response.structured_content or json.loads(response.content[0].text)
        assert payload["ok"], payload
        payload = payload["results"][0]
        assert payload["state"] == "succeeded", payload
        assert f"unix:path={directory}/bus" in payload["stdout"]
        assert "org.freedesktop.DBus" in payload["stdout"]
