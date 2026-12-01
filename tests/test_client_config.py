import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from dev_mcp import client_config


# Keep executable behavior consistent across callers.
@pytest.fixture
def executable(monkeypatch):
    path = str(Path(sys.executable).parent / ("dev-mcp.exe" if os.name == "nt" else "dev-mcp"))
    monkeypatch.setattr(client_config, "installed_executable", lambda: path)
    return path


# Guard codex install repair preserve and remove against regressions.
def test_codex_install_repair_preserve_and_remove(tmp_path, executable):
    path = tmp_path / "config.toml"
    path.write_text(
        '# Keep comment\nmodel = "example"\n\n[mcp_servers.other]\ncommand = "other"\n'
        '\n[mcp_servers.dev-mcp]\ncommand = "dev-mcp"\nargs = ["serve"]\n'
        'env_vars = ["CUSTOM"]\ntool_timeout_sec = 123\n',
        encoding="utf-8",
    )
    before = path.read_bytes()
    planned = client_config.configure_client("codex", str(path), dry_run=True)
    assert planned.state == "planned" and path.read_bytes() == before
    result = client_config.configure_client("codex", str(path))
    assert result.state == "updated" and result.changed
    text = path.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert "# Keep comment" in text
    assert data["model"] == "example" and data["mcp_servers"]["other"]["command"] == "other"
    entry = data["mcp_servers"]["dev-mcp"]
    assert entry["command"] == executable
    assert entry["tool_timeout_sec"] == 123
    assert set(entry["env_vars"]) == set(client_config.FORWARD) | {"CUSTOM"}
    after = path.read_bytes()
    assert client_config.configure_client("codex", str(path)).state == "unchanged"
    assert path.read_bytes() == after
    removed = client_config.configure_client("codex", str(path), remove=True)
    assert removed.state == "removed"
    assert tomllib.loads(path.read_text())["mcp_servers"] == {"other": {"command": "other"}}


# Guard new codex registration against regressions.
def test_new_codex_registration(tmp_path, executable):
    path = tmp_path / "new" / "config.toml"
    assert not path.exists()
    result = client_config.configure_client("codex", str(path))
    assert result.state == "installed" and result.configured
    entry = tomllib.loads(path.read_text())["mcp_servers"]["dev-mcp"]
    assert entry["args"] == ["serve"] and entry["command"] == executable
    assert "DBUS_SESSION_BUS_ADDRESS" in entry["env_vars"]
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600


# Guard claude preserve and forward against regressions.
def test_claude_preserve_and_forward(tmp_path, executable, monkeypatch):
    path = tmp_path / ".claude.json"
    path.write_text(
        json.dumps(
            {
                "projects": {"example": {"trust": False}},
                "mcpServers": {"other": {"command": "other"}},
            }
        )
    )
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "secret-session-address")
    result = client_config.configure_client("claude", str(path))
    assert result.state == "installed"
    data = json.loads(path.read_text())
    assert data["projects"] == {"example": {"trust": False}}
    assert data["mcpServers"]["other"] == {"command": "other"}
    entry = data["mcpServers"]["dev-mcp"]
    assert entry["command"] == executable
    assert entry["env"]["DBUS_SESSION_BUS_ADDRESS"] == "$" + "{DBUS_SESSION_BUS_ADDRESS:-}"
    assert "secret-session-address" not in path.read_text()
    assert "secret-session-address" not in result.model_dump_json()
    assert client_config.configure_client("claude", str(path)).state == "unchanged"
    assert client_config.configure_client("claude", str(path), remove=True).state == "removed"


# Guard conflicting or invalid config never overwritten against regressions.
@pytest.mark.parametrize(
    ("client", "raw"),
    [
        ("codex", '[mcp_servers.dev-mcp]\nurl = "https://example.org"\n'),
        ("claude", '{"mcpServers":{"dev-mcp":{"command":"other","args":[]}}}'),
        ("codex", "[invalid"),
        ("claude", '{"a":1,"a":2}'),
    ],
)
def test_conflicting_or_invalid_config_never_overwritten(tmp_path, executable, client, raw):
    path = tmp_path / "config"
    path.write_text(raw, encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        client_config.configure_client(client, str(path))
    assert path.read_bytes() == before


# Guard defaults and dry run against regressions.
def test_defaults_and_dry_run(tmp_path, monkeypatch, executable):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    assert client_config.client_config("codex") == tmp_path / "codex" / "config.toml"
    assert client_config.client_config("claude") == tmp_path / "claude" / ".claude.json"
    result = client_config.configure_client("codex", dry_run=True)
    assert result.state == "planned"
    assert not (tmp_path / "codex").exists()


# Guard cli install status verify and uninstall against regressions.
def test_cli_install_status_verify_and_uninstall(tmp_path, service):
    if not shutil.which("dev-mcp"):
        pytest.skip("Installed CLI entry point unavailable")
    path = tmp_path / "codex.toml"

    # Keep cli behavior consistent across callers.
    def cli(*args):
        process = subprocess.run(
            [sys.executable, "-m", "dev_mcp", *args, "--config-file", str(path), "--json"],
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        return json.loads(process.stdout)

    assert cli("install", "codex")["state"] == "installed"
    assert cli("client", "status", "codex")["configured"]
    result = cli("client", "verify", "codex")
    assert result["connected"] and result["tool_count"] == 28
    assert cli("uninstall", "codex")["state"] == "removed"
    assert not cli("client", "status", "codex")["configured"]


# Guard core and cli do not import mcp against regressions.
def test_core_and_cli_do_not_import_mcp(tmp_path, service):
    script = """
import importlib.abc
import sys

class BlockProtocol(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'fastmcp', 'mcp'}:
            raise ImportError('Protocol import attempted: ' + fullname)
        return None

sys.meta_path.insert(0, BlockProtocol())
from dev_mcp.service import DevelopmentService
from dev_mcp.client_config import inspect_client
from dev_mcp.cli import app
assert DevelopmentService().doctor().checks
assert not inspect_client('codex', sys.argv[1]).configured
assert not any(name.split('.')[0] in {'fastmcp', 'mcp'} for name in sys.modules)
app(['client', 'status', 'codex', '--config-file', sys.argv[1], '--json'])
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "config.toml")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not json.loads(result.stdout)["configured"]
