"""User-scoped Linux service registration; no root or system-wide changes."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from .background import indexer_path, js_path
from .client_config import installed_executable
from .models import Model
from .service import DevelopmentService

UNIT = "dev-mcp-index.service"
MARKER = "# Managed by dev-mcp service install"


class UnitResult(Model):
    path: Path
    action: str
    changed: bool
    started: bool = False


# Quote a systemd argument without interpreting shell or unit specifiers.
def quote(value):
    value = str(value)
    if any(char in value for char in "\n\r\0"):
        raise ValueError("Invalid service argument")
    return (
        '"'
        + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
        + '"'
    )


# Resolve the current user's systemd configuration directory.
def unit_path():
    if sys.platform != "linux":
        raise ValueError("Native service registration currently supports Linux systemd --user")
    return (
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user" / UNIT
    )


# Construct a user unit using the installed executable and selected worker paths.
def unit_text(indexer, js_worker, interval):
    service = DevelopmentService()
    command = [
        installed_executable(),
        "service",
        "run",
        "--indexer",
        indexer_path(indexer),
        "--interval",
        str(interval),
    ]
    worker = js_path(js_worker)
    if worker:
        command += ["--js-worker", worker]
    env = [
        "DEV_MCP_CONFIG=" + str(service.configuration),
        "DEV_MCP_REGISTRY=" + str(service.registry.path),
        "PATH=" + os.environ.get("PATH", ""),
    ]
    return "\n".join(
        [
            MARKER,
            "[Unit]",
            "Description=Dev MCP continuous code intelligence",
            "After=default.target",
            "[Service]",
            "Type=simple",
            "ExecStart=" + " ".join(quote(arg) for arg in command),
            *["Environment=" + quote(value) for value in env],
            "Restart=on-failure",
            "RestartSec=5",
            "UMask=0077",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


# Prevent accidental replacement of unrelated user-created units.
def read_unit(path):
    if path.is_symlink():
        raise ValueError("Service unit must not be a symlink")
    if not path.exists():
        return None
    content = path.read_text(encoding="utf-8")
    if not content.startswith(MARKER + "\n"):
        raise ValueError("Existing service unit is not managed by Dev MCP")
    return content


# Atomically write the unit and optionally enable it at user login.
def install(indexer=None, js_worker=None, interval=15, dry_run=False, start=True):
    if not 5 <= interval <= 3600:
        raise ValueError("interval must be 5–3600 seconds")
    path = unit_path()
    previous = read_unit(path)
    content = unit_text(indexer, js_worker, interval)
    result = UnitResult(
        path=path, action="planned" if dry_run else "installed", changed=previous != content
    )
    if dry_run:
        return result
    path.parent.mkdir(parents=True, exist_ok=True)
    if previous != content:
        temp = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as stream:
                temp = Path(stream.name)
                stream.write(content)
            if read_unit(path) != previous:
                raise ValueError("Service unit changed concurrently")
            temp.replace(path)
        finally:
            if temp:
                temp.unlink(missing_ok=True)
    if start:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=30)
        subprocess.run(["systemctl", "--user", "enable", "--now", UNIT], check=True, timeout=30)
        result.started = True
    return result


# Manage the existing user unit without touching other services.
def control(action):
    path = unit_path()
    if read_unit(path) is None:
        raise ValueError("Dev MCP user service not installed")
    if action not in {"start", "stop", "restart", "uninstall"}:
        raise ValueError("Unsupported service action")
    if action == "uninstall":
        subprocess.run(["systemctl", "--user", "disable", "--now", UNIT], check=True, timeout=30)
        path.unlink()
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=30)
    else:
        subprocess.run(["systemctl", "--user", action, UNIT], check=True, timeout=30)
    return UnitResult(
        path=path, action=action, changed=True, started=action in {"start", "restart"}
    )
