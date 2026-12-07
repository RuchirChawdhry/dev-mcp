"""Dogfood the actual repository's Taskfile without touching the installed service."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = {
    "setup",
    "build",
    "build:go",
    "build:python",
    "lint",
    "format",
    "check",
    "test",
    "test:core",
    "test:workers",
    "test:integration",
    "benchmark",
    "install",
    "clean",
    "service:install",
    "service:start",
    "service:stop",
    "service:restart",
    "service:status",
    "service:uninstall",
}


# Ensure agents can statically discover all repository tasks without executing them.
def test_repository_task_inventory(service):
    inventory = service.list_tasks(str(ROOT))
    public = {task.name for task in inventory.tasks if not task.internal}
    assert REQUIRED <= public
    assert not inventory.warnings
    assert set(inventory.includes) == {"python", "go", "js", "ps", "service"}
    assert all(task.description for task in inventory.tasks if task.name in REQUIRED)
    status = service.inspect_task(str(ROOT), "service:status")
    assert status.commands == ["dev-mcp service status --json"]


# Exercise native Go Task and the real CLI against an isolated central database.
@pytest.mark.skipif(not shutil.which("task"), reason="Go Task unavailable")
def test_native_task_status(service):
    env = dict(os.environ)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    if not shutil.which("dev-mcp", path=env["PATH"]):
        pytest.fail("Installed CLI entry point unavailable")
    listed = subprocess.run(
        ["task", "--list", "--json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    names = {item["name"] for item in json.loads(listed.stdout)["tasks"]}
    assert REQUIRED <= names
    result = subprocess.run(
        ["task", "service:status"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    payload = json.loads(result.stdout)
    assert not payload["active"]
    assert Path(payload["database"]) == service.registry.path
    assert payload["projects"] == payload["files"] == 0
