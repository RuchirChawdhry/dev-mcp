"""Bounded package-manager inspection, never installation or arbitrary commands."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from ..package_models import PackageDependency, PackageHit, PackageLink, PackageResult

MAX_OUTPUT = 4 * 1024 * 1024
MAX_RESULTS = 100
NAME = re.compile(r"[A-Za-z0-9@][A-Za-z0-9_.@/+:-]{0,199}")


# Keep validate behavior consistent across callers.
def validate(query: str, exact: bool = False) -> str:
    query = query.strip()
    if not query or len(query) > 200 or query.startswith("-") or any(ord(c) < 32 for c in query):
        raise ValueError("Invalid package query")
    if exact and (not NAME.fullmatch(query) or ".." in query.split("/") or "://" in query):
        raise ValueError("Use a literal package identifier, not a path, URL or command")
    return query


# Keep executable path behavior consistent across callers.
def executable_path(manager: str) -> str | None:
    found = shutil.which(manager)
    if found or manager != "brew":
        return found
    candidates = (
        ("/home/linuxbrew/.linuxbrew/bin/brew",)
        if sys.platform.startswith("linux")
        else (("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if sys.platform == "darwin" else ())
    )
    return next(
        (path for path in candidates if Path(path).is_file() and os.access(path, os.X_OK)), None
    )


# Isolate execution from surrounding orchestration.
def run(manager: str, *args: str) -> str:
    executable = executable_path(manager)
    if not executable:
        raise FileNotFoundError(f"{manager} is not on PATH")
    # Never use a project-controlled working directory or shell interpolation.
    env = dict(os.environ)
    env.update(
        LC_ALL="C",
        LANG="C",
        NO_COLOR="1",
        HOMEBREW_NO_AUTO_UPDATE="1",
        HOMEBREW_NO_ANALYTICS="1",
        HOMEBREW_NO_ENV_HINTS="1",
        GIT_TERMINAL_PROMPT="0",
        GOTOOLCHAIN="local",
        GOWORK="off",
        GOFLAGS="",
        NPM_CONFIG_IGNORE_SCRIPTS="true",
        NPM_CONFIG_UPDATE_NOTIFIER="false",
        DOTNET_CLI_TELEMETRY_OPTOUT="1",
        DOTNET_NOLOGO="1",
    )
    with (
        tempfile.TemporaryDirectory(prefix="dev-mcp-packages-") as cwd,
        tempfile.TemporaryFile() as output,
    ):
        command = [executable, *args]
        if os.name == "nt" and Path(executable).suffix.lower() in {".cmd", ".bat"}:
            # Windows may invoke batch shims through cmd.exe. Reject metacharacters
            # instead of attempting to pass arbitrary strings to the shell.
            if any(re.search(r"[&|<>^%!\"\r\n]", arg) for arg in args):
                raise ValueError("Unsafe argument for Windows batch shim")
        try:
            proc = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
                timeout=20,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ValueError(f"{manager} metadata request timed out") from None
        if proc.returncode:
            raise ValueError(f"{manager} metadata request failed (exit {proc.returncode})")
        output.seek(0)
        raw = output.read(MAX_OUTPUT + 1)
        if len(raw) > MAX_OUTPUT:
            raise ValueError(f"{manager} metadata response exceeded limit")
        return raw.decode("utf-8-sig", errors="replace")


# Keep obj behavior consistent across callers.
def obj(text: str):
    return json.loads(text)


# Keep clean behavior consistent across callers.
def clean(value, limit: int = 300) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split())[:limit] or None


# Keep hit behavior consistent across callers.
def hit(result: PackageResult, name, version=None, description=None):
    if isinstance(name, str) and name and len(result.packages) < MAX_RESULTS:
        result.packages.append(
            PackageHit(name=name[:200], version=clean(version, 100), description=clean(description))
        )
    else:
        result.truncated = True


# Keep dep behavior consistent across callers.
def dep(result: PackageResult, name, constraint=None, kind="runtime"):
    if isinstance(name, str) and name and len(result.dependencies) < MAX_RESULTS:
        result.dependencies.append(
            PackageDependency(name=name[:200], constraint=clean(constraint, 200), kind=kind)
        )
    else:
        result.truncated = True


# Keep link behavior consistent across callers.
def link(result: PackageResult, label, value):
    if not isinstance(value, str):
        return
    value = value.removeprefix("git+")
    try:
        parts = urlsplit(value)
        if (
            parts.scheme not in {"https", "http"}
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            return
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return
    if (
        len(result.links) < 20
        and len(url) <= 1000
        and not any(row.url == url for row in result.links)
    ):
        result.links.append(PackageLink(label=clean(label, 80) or "Reference", url=url))


# Keep unsupported behavior consistent across callers.
def unsupported(result: PackageResult, message: str):
    result.status = "unsupported"
    result.warnings.append(message)


# Keep partial behavior consistent across callers.
def partial(result: PackageResult, message: str):
    result.status = "partial"
    result.warnings.append(message)
