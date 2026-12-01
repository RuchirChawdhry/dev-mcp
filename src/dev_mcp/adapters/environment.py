"""Read target dependency metadata and inspect configured local services."""

import importlib.metadata
import re
import socket
import time
import tomllib
from pathlib import Path

import psutil
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion

from ..adapter_models import (
    AdapterCapability,
    Dependency,
    DependencyInventory,
    ServiceHealth,
    ServiceInventory,
    ServiceListener,
)
from ..config import load_project, read_yaml
from ..models import Project
from .common import MAX_ITEMS, json_document, local_path, read_document


class EnvironmentAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability:
        return AdapterCapability(
            name="environment",
            operations=["dependency_status", "service_status"],
            evidence=["local project metadata"],
        )


# Keep toml document behavior consistent across callers.
def toml_document(project: Project, path: str):
    return tomllib.loads(read_document(project, path))


# Keep installed python behavior consistent across callers.
def installed_python(project: Project):
    environment = project.root / ".venv"
    locations = [
        environment / "Lib/site-packages",
        *sorted((environment / "lib").glob("python*/site-packages")),
    ]
    paths = [
        str(path)
        for path in locations
        if path.is_dir() and path.resolve().is_relative_to(project.root)
    ]
    versions = {}
    for item in importlib.metadata.distributions(path=paths):
        name = item.metadata.get("Name")
        if name:
            versions[canonicalize_name(name)] = item.version
    return bool(paths), versions


# Keep dependency status behavior consistent across callers.
def dependency_status(project: Project, limit: int = 150) -> DependencyInventory:
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError("limit must be 1–200")
    result = DependencyInventory(project_id=project.id)
    rows = []
    if (project.root / "pyproject.toml").is_file():
        data = toml_document(project, "pyproject.toml")
        result.python_environment, installed = installed_python(project)
        locked = {}
        if (project.root / "uv.lock").is_file():
            for package in toml_document(project, "uv.lock").get("package", []):
                if isinstance(package.get("name"), str) and isinstance(package.get("version"), str):
                    locked.setdefault(canonicalize_name(package["name"]), set()).add(
                        package["version"]
                    )
        groups = {"runtime": data.get("project", {}).get("dependencies", [])}
        groups.update({f"dev:{k}": v for k, v in data.get("dependency-groups", {}).items()})
        groups.update(
            {
                f"optional:{k}": v
                for k, v in data.get("project", {}).get("optional-dependencies", {}).items()
            }
        )
        for group, values in groups.items():
            if not isinstance(values, list):
                continue
            for raw in values:
                if not isinstance(raw, str):
                    continue
                try:
                    req = Requirement(raw)
                except InvalidRequirement:
                    continue
                name = canonicalize_name(req.name)
                version = installed.get(name)
                versions = sorted(locked.get(name, ()))
                # Do not evaluate environment markers using Dev MCP's interpreter.
                issues = []
                if not versions and (project.root / "uv.lock").is_file():
                    issues.append("missing_lock_candidate")
                if (
                    result.python_environment
                    and version is None
                    and group == "runtime"
                    and req.marker is None
                ):
                    issues.append("missing_install")
                if version and req.specifier and req.marker is None:
                    try:
                        if version not in req.specifier:
                            issues.append("installed_outside_requirement")
                    except InvalidVersion:
                        issues.append("invalid_installed_version")
                if version and versions and version not in versions:
                    issues.append("installed_not_in_lock")
                declared = str(req.specifier) + (f"; {req.marker}" if req.marker else "")
                if req.url:
                    declared = "[direct URL omitted]"
                rows.append(
                    Dependency(
                        ecosystem="python",
                        group=group,
                        name=req.name,
                        declared=declared,
                        installed=version,
                        locked=versions,
                        issues=issues,
                        manifest="pyproject.toml",
                    )
                )
    for directory in ("", "frontend/"):
        manifest = directory + "package.json"
        if not (project.root / manifest).is_file():
            continue
        package = json_document(project, manifest)
        lock = {}
        lockfile = directory + "pnpm-lock.yaml"
        if (project.root / lockfile).is_file():
            path = local_path(project, lockfile)
            if path.stat().st_size <= 4 * 1024 * 1024:
                raw_lock = read_yaml(path)
                if isinstance(raw_lock, dict):
                    lock = raw_lock.get("importers", {}).get(".", {})
        elif directory and (project.root / "pnpm-lock.yaml").is_file():
            path = local_path(project, "pnpm-lock.yaml")
            if path.stat().st_size <= 4 * 1024 * 1024:
                raw_lock = read_yaml(path)
                if isinstance(raw_lock, dict):
                    lock = raw_lock.get("importers", {}).get(directory.rstrip("/"), {})
        for group in ("dependencies", "devDependencies", "optionalDependencies"):
            for name, declared in package.get(group, {}).items():
                if not re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]+", name) or ".." in name.split("/"):
                    continue
                entry = lock.get(group, {}).get(name, {})
                if not isinstance(entry, dict):
                    entry = {}
                locked_version = str(entry.get("version", "")).split("(", 1)[0]
                version = None
                location = directory + "node_modules/" + name + "/package.json"
                if (project.root / location).is_file():
                    try:
                        version = json_document(project, location).get("version")
                    except (ValueError, OSError):
                        pass
                issues = []
                if (
                    version
                    and locked_version
                    and version != locked_version
                    and not locked_version.startswith(("link:", "file:"))
                ):
                    issues.append("installed_not_in_lock")
                if entry and entry.get("specifier") != declared:
                    issues.append("lock_specifier_mismatch")
                if version is None and group != "optionalDependencies":
                    issues.append("missing_install_or_external_link")
                safe = str(declared)
                if (
                    "://" in safe
                    or "git+" in safe
                    or "@" in safe
                    and not safe.startswith(("npm:", "workspace:"))
                ):
                    safe = "[non-version specifier omitted]"
                if "://" in locked_version or "git+" in locked_version:
                    locked_version = ""
                rows.append(
                    Dependency(
                        ecosystem="node",
                        group=group,
                        name=name,
                        declared=safe,
                        installed=version,
                        locked=[locked_version] if locked_version else [],
                        issues=issues,
                        manifest=manifest,
                    )
                )
    result.dependencies = rows[:limit]
    result.truncated = len(rows) > limit
    result.warnings.append(
        "Metadata only; no package execution, environment marker evaluation, lock resolution or remote registry checks."
    )
    return result


# Keep service status behavior consistent across callers.
def service_status(project: Project, probe: bool = False) -> ServiceInventory:
    result = ServiceInventory(project_id=project.id)
    config = load_project(project.root)
    services = {
        name: (item.host, item.port, ".dev-mcp.yml") for name, item in config.services.items()
    }
    if not services:
        for path in (
            "frontend/vite.config.ts",
            "frontend/vite.config.js",
            "vite.config.ts",
            "vite.config.js",
        ):
            if not (project.root / path).is_file():
                continue
            content = read_document(project, path)
            api = re.search(
                r"['\x22]/api['\x22]\s*:\s*['\x22]http://127\.0\.0\.1:(\d{1,5})['\x22]", content
            )
            frontend = re.search(r"\bport\s*:\s*(\d{1,5})\b", content)
            if api:
                services.setdefault("api", ("127.0.0.1", int(api[1]), path))
            if frontend:
                services.setdefault("frontend", ("127.0.0.1", int(frontend[1]), path))
        if (project.root / "Caddyfile").is_file():
            content = read_document(project, "Caddyfile")
            match = re.search(r"(?m)^http://:(\d{1,5})\s*\{", content)
            if match:
                services.setdefault("proxy", ("127.0.0.1", int(match[1]), "Caddyfile"))
    try:
        listeners = [
            item
            for item in psutil.net_connections(kind="inet")
            if item.status == psutil.CONN_LISTEN
        ]
        result.ownership_available = True
    except (psutil.Error, OSError):
        listeners = []
        result.warnings.append("Listener ownership unavailable; permissions may be restricted.")
    for name, (host, port, source) in sorted(services.items())[:20]:
        if host not in {"127.0.0.1", "::1", "localhost"} or not 1 <= port <= 65535:
            result.warnings.append(f"Skipped non-loopback or invalid service: {name}")
            continue
        item = ServiceHealth(name=name, host=host, port=port, source=source)
        addresses = (
            {"127.0.0.1", "::1", "0.0.0.0", "::"}
            if host == "localhost"
            else ({"127.0.0.1", "0.0.0.0"} if host == "127.0.0.1" else {"::1", "::"})
        )
        for listener in listeners:
            if listener.laddr.port != port or listener.laddr.ip not in addresses:
                continue
            entry = ServiceListener(address=listener.laddr.ip, pid=listener.pid)
            if listener.pid:
                try:
                    proc = psutil.Process(listener.pid)
                    entry.process = proc.name()
                    entry.rss_bytes = proc.memory_info().rss
                    entry.uptime_seconds = round(time.time() - proc.create_time(), 2)
                    entry.workspace_owned = Path(proc.cwd()).resolve().is_relative_to(project.root)
                except (psutil.Error, OSError):
                    pass
            item.listeners.append(entry)
        if result.ownership_available:
            item.listening = bool(item.listeners)
        if probe:
            try:
                # Fixed numeric loopback addresses avoid DNS, redirects and remote requests.
                with socket.create_connection(
                    ("127.0.0.1" if host == "localhost" else host, port), timeout=0.4
                ):
                    item.reachable = True
            except OSError:
                item.reachable = False
        result.services.append(item)
    result.truncated = len(services) > 20
    result.warnings.append(
        "Port/listener status is not application readiness; TCP probes are opt-in."
    )
    return result
