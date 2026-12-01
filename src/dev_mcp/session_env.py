"""Recover only the current user's Linux runtime environment, never another session's."""

import os
import stat
import sys
from pathlib import Path
from urllib.parse import quote

from .models import Diagnostic


# Keep owned runtime behavior consistent across callers.
def owned_runtime(path: Path, uid: int) -> bool:
    try:
        info = path.lstat()
        return (
            path.is_absolute()
            and path.resolve() == path
            and stat.S_ISDIR(info.st_mode)
            and info.st_uid == uid
            and stat.S_IMODE(info.st_mode) == 0o700
        )
    except (OSError, RuntimeError, ValueError):
        return False


# Keep owned socket behavior consistent across callers.
def owned_socket(path: Path, uid: int) -> bool:
    try:
        info = path.lstat()
        return stat.S_ISSOCK(info.st_mode) and info.st_uid == uid and path.resolve() == path
    except (OSError, RuntimeError, ValueError):
        return False


# Keep default runtime behavior consistent across callers.
def default_runtime(uid: int) -> Path:
    return Path("/run/user") / str(uid)


# Copy inherited values and fill only missing standard Linux user-bus variables.
def session_environment(env: dict[str, str]) -> dict[str, str]:
    """Copy inherited values and fill only missing standard Linux user-bus variables."""
    result = dict(env)
    if sys.platform != "linux":
        return result
    uid = os.getuid()
    if uid != os.geteuid():
        return result
    runtime = result.get("XDG_RUNTIME_DIR")
    directory = Path(runtime) if runtime else default_runtime(uid)
    if not owned_runtime(directory, uid):
        return result
    if not runtime:
        result["XDG_RUNTIME_DIR"] = str(directory)
    if not result.get("DBUS_SESSION_BUS_ADDRESS"):
        bus = directory / "bus"
        if owned_socket(bus, uid):
            result["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + quote(str(bus), safe="/")
    return result


# Keep session diagnostics behavior consistent across callers.
def session_diagnostics() -> list[Diagnostic]:
    if sys.platform != "linux":
        return []
    effective = session_environment(dict(os.environ))
    checks = []
    for name in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if os.environ.get(name):
            status, detail = "ok", "Inherited from MCP launcher; connectivity not verified"
        elif effective.get(name):
            status, detail = (
                "ok",
                "Recovered from the current user's owned runtime directory for task subprocesses; connectivity not verified",
            )
        else:
            status, detail = (
                "warning",
                "Unavailable; forward this variable from the active user session in the MCP client configuration",
            )
        checks.append(Diagnostic(name=name, status=status, detail=detail))
    return checks
