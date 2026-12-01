import os
import shutil
import subprocess
from pathlib import Path

from .config import load_project
from .discovery import SKIP
from .models import Capabilities, CapabilityEvidence, GitChange, GitStatus, Project, Structure
from .taskfiles import list_tasks

OPERATIONS = ("setup", "doctor", "build", "test", "check", "lint", "format", "dev", "screenshots")


# Keep capabilities behavior consistent across callers.
def capabilities(project: Project) -> Capabilities:
    inventory = list_tasks(project)
    config = load_project(project.root)
    public = {item.name: item for item in inventory.tasks if not item.internal}
    aliases: dict[str, list[str]] = {}
    for item in public.values():
        for alias in item.aliases:
            aliases.setdefault(alias, []).append(item.name)
    operations = {}
    evidence = {}
    warnings = inventory.warnings.copy()
    synonyms = {
        "setup": ("install", "bootstrap"),
        "doctor": ("doctor:json", "diagnostics"),
        "check": ("verify", "validate"),
        "lint": ("lint:all",),
        "format": ("fmt", "format:fix"),
        "dev": ("develop", "start"),
        "test": ("test:all", "tests"),
        "build": ("build:all",),
        "screenshots": ("screenshots:all",),
    }
    for operation in OPERATIONS:
        candidates = (operation, *synonyms.get(operation, ()))
        selected = None
        origin = None
        for candidate in candidates:
            if candidate in public:
                selected, origin = candidate, "exact" if candidate == operation else "synonym"
                break
            if len(aliases.get(candidate, [])) == 1:
                selected, origin = aliases[candidate][0], "alias"
                break
        if selected is None:
            matches = [name for name in public if name.split(":")[-1] in candidates]
            if len(matches) == 1:
                selected, origin = matches[0], "namespace"
            elif matches:
                warnings.append(f"Ambiguous operation {operation}: {', '.join(sorted(matches))}")
        if selected is not None:
            operations[operation] = selected
            evidence[operation] = CapabilityEvidence(
                task=selected, source=public[selected].source, inferred_by=origin
            )
    for operation, task in config.tasks.items():
        target = (
            task
            if task in public
            else (aliases[task][0] if len(aliases.get(task, [])) == 1 else None)
        )
        if target:
            operations[operation] = target
            evidence[operation] = CapabilityEvidence(
                task=target, source=public[target].source, inferred_by="configured"
            )
        else:
            operations.pop(operation, None)
            evidence.pop(operation, None)
            warnings.append(f"Configured task not discovered: {operation} -> {task}")
    return Capabilities(
        project_id=project.id,
        operations=operations,
        evidence=evidence,
        git=project.git is not None,
        stacks=project.stacks,
        warnings=warnings,
    )


# Keep structure behavior consistent across callers.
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
                path.is_dir()
                and depth < max_depth
                and not getattr(path, "is_junction", lambda: False)()
            ):
                queue.append((path, depth + 1))
    return Structure(project_id=project.id, paths=paths, truncated=False)


# Keep git status behavior consistent across callers.
def git_status(project: Project) -> GitStatus:
    if project.git is None or not shutil.which("git"):
        return GitStatus(
            project_id=project.id, available=False, detail="No Git checkout or Git executable"
        )
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        proc = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.untrackedCache=false",
                "status",
                "--porcelain=v1",
                "-z",
                "--branch",
                "--ignore-submodules=all",
            ],
            cwd=project.root,
            capture_output=True,
            timeout=15,
            check=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return GitStatus(project_id=project.id, available=False, detail=str(exc))
    if proc.returncode:
        return GitStatus(
            project_id=project.id,
            available=False,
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
    return GitStatus(
        project_id=project.id, branch=branch, changes=changes[:500], total=len(changes)
    )


# Keep executable path behavior consistent across callers.
def executable_path(name: str) -> Path | None:
    path = shutil.which(name)
    return Path(path) if path else None
