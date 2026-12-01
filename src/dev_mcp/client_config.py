"""User-level MCP registration. Independent of the MCP runtime."""

import json
import os
import shutil
import stat
import sys
from collections.abc import MutableMapping
from pathlib import Path
from tempfile import NamedTemporaryFile

import tomlkit

from .agent_models import AgentClient
from .client_models import ClientRegistration

SERVER = "dev-mcp"
MAX_CONFIG = 8 * 1024 * 1024
FORWARD = (
    "PATH",
    "HOME",
    "USERPROFILE",
    "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "SSH_AUTH_SOCK",
    "DEV_MCP_CONFIG",
    "DEV_MCP_REGISTRY",
)
ENTRY_NAMES = {"dev-mcp", "dev-mcp.exe"}


# Keep client config behavior consistent across callers.
def client_config(client: AgentClient, override: str | None = None) -> Path:
    if client not in {"codex", "claude"}:
        raise ValueError("Unsupported client")
    if override:
        return Path(override).expanduser().absolute()
    if client == "codex":
        return (
            Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()
            / "config.toml"
        )
    custom = os.environ.get("CLAUDE_CONFIG_DIR")
    return (
        (Path(custom).expanduser().absolute() / ".claude.json")
        if custom
        else Path.home() / ".claude.json"
    )


# Keep installed executable behavior consistent across callers.
def installed_executable() -> str:
    invoked = Path(sys.argv[0])
    if invoked.name.lower() in ENTRY_NAMES and invoked.is_file():
        return str(invoked.absolute())
    found = shutil.which(SERVER)
    if found:
        # Preserve the stable uv tool shim path, not a resolved versioned venv path.
        return str(Path(found).absolute())
    raise ValueError("Install dev-mcp as a CLI tool and ensure dev-mcp is on PATH")


# Read raw in a single reusable operation.
def read_raw(path: Path) -> tuple[bytes | None, int]:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, 0o600
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        raise ValueError("Client configuration must be a regular file, not a symlink")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise ValueError("Client configuration is not owned by the current user")
    if info.st_size > MAX_CONFIG:
        raise ValueError("Client configuration exceeds the size limit")
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG + 1)
    if len(raw) > MAX_CONFIG:
        raise ValueError("Client configuration exceeds the size limit")
    return raw, stat.S_IMODE(info.st_mode)


# Keep unique object behavior consistent across callers.
def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON keys")
        value[key] = item
    return value


# Load config in a single reusable operation.
def load_config(client: AgentClient, raw: bytes | None):
    try:
        if client == "codex":
            return tomlkit.parse(raw.decode("utf-8") if raw is not None else "")
        value = (
            json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            if raw is not None
            else {}
        )
        if not isinstance(value, dict):
            raise ValueError
        return value
    except Exception:
        # Parser messages may contain configuration values or credentials.
        raise ValueError("Invalid client configuration; no files changed") from None


# Keep server key behavior consistent across callers.
def server_key(client: AgentClient) -> str:
    return "mcp_servers" if client == "codex" else "mcpServers"


# Keep registration behavior consistent across callers.
def registration(client: AgentClient, document):
    key = server_key(client)
    servers = document.get(key, {})
    if not isinstance(servers, MutableMapping):
        raise ValueError("Invalid MCP server configuration")
    value = servers.get(SERVER)
    if value is not None and not isinstance(value, MutableMapping):
        raise ValueError("Existing dev-mcp registration conflicts; review it manually")
    return value


# Check dev mcp before using the result.
def is_dev_mcp(entry) -> bool:
    if entry is None:
        return False
    command = entry.get("command")
    return (
        isinstance(command, str)
        and Path(command).name.lower() in ENTRY_NAMES
        and entry.get("args") == ["serve"]
        and entry.get("type", "stdio") == "stdio"
        and "url" not in entry
    )


# Keep forwarding names behavior consistent across callers.
def forwarding_names(client: AgentClient, entry) -> list[str]:
    if not entry:
        return []
    if client == "codex":
        values = entry.get("env_vars", [])
        if not isinstance(values, list):
            raise ValueError("Invalid env_vars in Dev MCP registration")
        return sorted(
            {
                value if isinstance(value, str) else value.get("name", "")
                for value in values
                if isinstance(value, (str, MutableMapping))
            }
            - {""}
        )
    values = entry.get("env", {})
    if not isinstance(values, MutableMapping):
        raise ValueError("Invalid env in Dev MCP registration")
    return sorted(values)


# Update entry in a single reusable operation.
def update_entry(client: AgentClient, entry, executable: str) -> None:
    entry["command"] = executable
    entry["args"] = ["serve"]
    if client == "codex":
        names = set(forwarding_names(client, entry))
        values = entry.get("env_vars")
        if values is None:
            entry["env_vars"] = list(FORWARD)
        else:
            for name in FORWARD:
                if name not in names:
                    values.append(name)
    else:
        entry["type"] = "stdio"
        env = entry.setdefault("env", {})
        if not isinstance(env, MutableMapping):
            raise ValueError("Invalid env in Dev MCP registration")
        # Dynamic references, never persist current bus addresses or credential values.
        for name in FORWARD:
            env.setdefault(name, "$" + "{" + name + ":-}")


# Write config in a single reusable operation.
def write_config(path: Path, original: bytes | None, mode: int, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".dev-mcp-", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        if read_raw(path)[0] != original:
            raise ValueError(
                "Client configuration changed concurrently; close the client and retry"
            )
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


# Inspect client in a single reusable operation.
def inspect_client(client: AgentClient, override: str | None = None) -> ClientRegistration:
    path = client_config(client, override)
    raw, _ = read_raw(path)
    entry = registration(client, load_config(client, raw))
    if entry is not None and not is_dev_mcp(entry):
        raise ValueError("Existing dev-mcp registration conflicts; review it manually")
    result = ClientRegistration(
        client=client,
        config_path=str(path),
        state="configured" if entry is not None else "missing",
        configured=entry is not None,
        client_available=shutil.which(client) is not None,
        executable=entry.get("command") if entry is not None else None,
        forwarding=forwarding_names(client, entry),
    )
    if entry is not None:
        missing = set(FORWARD) - set(result.forwarding)
        if missing:
            result.warnings.append("Missing explicit forwarding: " + ", ".join(sorted(missing)))
        if entry.get("enabled") is False:
            result.warnings.append("Server disabled by existing user policy; not changed")
    if not result.client_available:
        result.warnings.append("Agent client executable not found on PATH")
    return result


# Keep configure client behavior consistent across callers.
def configure_client(
    client: AgentClient, override: str | None = None, dry_run: bool = False, remove: bool = False
) -> ClientRegistration:
    path = client_config(client, override)
    raw, mode = read_raw(path)
    document = load_config(client, raw)
    entry = registration(client, document)
    if entry is not None and not is_dev_mcp(entry):
        raise ValueError("Existing dev-mcp registration conflicts; review it manually")
    result = inspect_client(client, override)
    if remove and entry is None:
        return result
    if remove:
        del document[server_key(client)][SERVER]
        state = "removed"
    else:
        executable = installed_executable()
        if entry is None:
            servers = document.setdefault(server_key(client), {})
            servers[SERVER] = {}
            entry = servers[SERVER]
            state = "installed"
        else:
            state = "updated"
        update_entry(client, entry, executable)
        result.executable = executable
        result.forwarding = forwarding_names(client, entry)
    text = (
        tomlkit.dumps(document)
        if client == "codex"
        else json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    )
    content = text.encode("utf-8")
    # Preserve a byte-for-byte existing config on semantically unchanged installs.
    if not remove and raw is not None and load_config(client, raw) == document:
        result.state = "unchanged"
        return result
    if dry_run:
        result.state = "planned"
        result.warnings.append(
            "Would "
            + ("remove" if remove else state.removesuffix("ed"))
            + " user registration; no files written"
        )
        return result
    write_config(path, raw, mode, content)
    result = inspect_client(client, override)
    result.state = state
    result.changed = True
    return result
