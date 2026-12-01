import os
import shutil
import subprocess
from pathlib import Path

from .config import load_project, read_yaml
from .discovery import SKIP
from .models import Capabilities, GitChange, GitStatus, Project, Structure, TaskInfo, TaskInventory

TASKFILES = ("Taskfile.yml", "Taskfile.yaml", "taskfile.yml", "taskfile.yaml")
OPERATIONS = ("setup", "doctor", "build", "test", "check", "lint", "format", "dev", "screenshots")


def list_tasks(project: Project) -> TaskInventory:
    """Read literal task declarations, without running Task or expanding templates."""
    inventory = TaskInventory(project_id=project.id)
    path = next((project.root / name for name in TASKFILES if (project.root / name).is_file()), None)
    if path is None:
        return inventory
    inventory.source = path.name
    data = read_yaml(path)
    if not isinstance(data, dict):
        raise ValueError("Taskfile must contain a mapping")
    includes = data.get("includes", {})
    if isinstance(includes, dict):
        inventory.includes = sorted(str(key) for key in includes)
    if inventory.includes:
        inventory.warnings.append("Included and computed tasks are not expanded in v0.1")
    tasks = data.get("tasks", {})
    if not isinstance(tasks, dict):
        raise ValueError("Taskfile tasks must contain a mapping")
    for name, value in tasks.items():
        metadata = value if isinstance(value, dict) else {}
        description = metadata.get("desc", "")
        inventory.tasks.append(
            TaskInfo(
                name=str(name),
                description=description if isinstance(description, str) else "",
                internal=metadata.get("internal") is True,
            )
        )
    inventory.tasks.sort(key=lambda task: task.name)
    return inventory


def capabilities(project: Project) -> Capabilities:
    inventory = list_tasks(project)
    config = load_project(project.root)
    available = {item.name for item in inventory.tasks if not item.internal}
    operations = {name: name for name in OPERATIONS if name in available}
    warnings = inventory.warnings.copy()
    for operation, task in config.tasks.items():
        if task in available:
            operations[operation] = task
        else:
            warnings.append(f"Configured task not discovered: {operation} -> {task}")
    return Capabilities(
        project_id=project.id, operations=operations, git=project.git is not None,
        stacks=project.stacks, warnings=warnings,
    )


def structure(project: Project, max_depth: int = 2, limit: int = 100) -> Structure:
    if not 0 <= max_depth <= 8 or not 1 <= limit <= 1000:
        raise ValueError("max_depth must be 0–8 and limit must be 1–1000")
    paths: list[str] = []
    if max_depth == 0:
        return Structure(project_id=project.id, paths=paths, truncated=False)
    queue = [(project.root, 1)]
    while queue:
        directory, depth = queue.pop()
        for path in sorted(directory.iterdir()):
            if path.name in SKIP or path.name.startswith(".") or path.is_symlink():
                continue
            if len(paths) >= limit:
                return Structure(project_id=project.id, paths=paths, truncated=True)
            paths.append(path.relative_to(project.root).as_posix() + ("/" if path.is_dir() else ""))
            if (
                path.is_dir() and depth < max_depth
                and not getattr(path, "is_junction", lambda: False)()
            ):
                queue.append((path, depth + 1))
    return Structure(project_id=project.id, paths=paths, truncated=False)


def git_status(project: Project) -> GitStatus:
    if project.git is None or not shutil.which("git"):
        return GitStatus(project_id=project.id, available=False, detail="No Git checkout or Git executable")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
             "status", "--porcelain=v1", "-z", "--branch", "--ignore-submodules=all"],
            cwd=project.root, capture_output=True, timeout=15, check=False, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return GitStatus(project_id=project.id, available=False, detail=str(exc))
    if proc.returncode:
        return GitStatus(
            project_id=project.id, available=False,
            detail=proc.stderr.decode("utf-8", errors="replace").strip()[:1000],
        )
    records = iter(proc.stdout.decode("utf-8", errors="replace").split("\0"))
    branch = next(records, "").removeprefix("## ")
    changes = []
    for record in records:
        if len(record) < 4:
            continue
        original = next(records, None) if "R" in record[:2] or "C" in record[:2] else None
        changes.append(
            GitChange(path=record[3:], staged=record[0], unstaged=record[1], original_path=original)
        )
    return GitStatus(project_id=project.id, branch=branch, changes=changes[:500], total=len(changes))


def executable_path(name: str) -> Path | None:
    path = shutil.which(name)
    return Path(path) if path else None
