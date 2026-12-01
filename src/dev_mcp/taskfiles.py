"""Static, workspace-local Go Task inventory. No shell or template evaluation."""

from pathlib import Path

from .config import read_yaml
from .models import Project, TaskDetail, TaskInfo, TaskInventory

TASKFILES = (
    "Taskfile.yml",
    "Taskfile.yaml",
    "taskfile.yml",
    "taskfile.yaml",
    "Taskfile.dist.yml",
    "Taskfile.dist.yaml",
    "taskfile.dist.yml",
    "taskfile.dist.yaml",
)
MAX_FILES = 128
MAX_DEPTH = 16
MAX_TASKS = 2000
MAX_FILE_BYTES = 1024 * 1024


# Keep taskfile at behavior consistent across callers.
def taskfile_at(path: Path) -> Path | None:
    if path.is_file():
        return path
    if path.is_dir():
        return next((path / name for name in TASKFILES if (path / name).is_file()), None)
    return None


# Keep static path behavior consistent across callers.
def static_path(value: str) -> bool:
    return bool(value) and not any(token in value for token in ("{{", "}}", "$", "://", "\n"))


# List tasks in a single reusable operation.
def list_tasks(project: Project) -> TaskInventory:
    root = project.root.resolve()
    inventory = TaskInventory(project_id=project.id)
    entry = taskfile_at(root)
    if entry is None:
        return inventory
    inventory.source = entry.relative_to(root).as_posix()
    found: dict[str, TaskInfo] = {}
    files = 0

    # Keep walk behavior consistent across callers.
    def walk(
        path: Path,
        namespace: str,
        chain: tuple[Path, ...],
        internal: bool = False,
        aliases: tuple[str, ...] = (),
    ) -> None:
        nonlocal files
        path = path.resolve()
        if not path.is_relative_to(root):
            inventory.warnings.append("Skipped include outside project root")
            return
        if path in chain:
            inventory.warnings.append(f"Cyclic Taskfile include: {path.relative_to(root)}")
            return
        if len(chain) >= MAX_DEPTH or files >= MAX_FILES or len(found) >= MAX_TASKS:
            inventory.truncated = True
            return
        files += 1
        source = path.relative_to(root).as_posix()
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Taskfile exceeds size limit")
            data = read_yaml(path)
            if not isinstance(data, dict):
                raise ValueError("Expected a YAML mapping")
        except Exception as exc:
            inventory.warnings.append(f"{source}: {type(exc).__name__}")
            return
        includes = data.get("includes", {}) or {}
        if not isinstance(includes, dict):
            inventory.warnings.append(f"{source}: invalid includes")
            includes = {}
        for key, declaration in includes.items():
            if files >= MAX_FILES:
                inventory.truncated = True
                break
            key = str(key)
            options = {"taskfile": declaration} if isinstance(declaration, str) else declaration
            if not isinstance(options, dict):
                inventory.warnings.append(f"{source}: invalid include {key}")
                continue
            child_namespace = namespace + key + ":"
            inventory.includes.append(child_namespace.rstrip(":"))
            target = options.get("taskfile")
            if not isinstance(target, str) or not static_path(target):
                inventory.warnings.append(f"{source}: unresolved dynamic or remote include {key}")
                continue
            candidate = (path.parent / target).resolve()
            if not candidate.is_relative_to(root):
                inventory.warnings.append(f"{source}: include {key} is outside project root")
                continue
            child = taskfile_at(candidate)
            if child is None:
                if options.get("optional") is not True:
                    inventory.warnings.append(f"{source}: missing include {key}")
                continue
            flatten = options.get("flatten") is True
            names = (
                [item for item in options.get("aliases", []) or [] if isinstance(item, str)]
                if isinstance(options.get("aliases", []), list)
                else []
            )
            child_aliases = tuple(prefix + key + ":" for prefix in aliases)
            child_aliases += tuple(
                prefix + alias + ":" for prefix in (namespace, *aliases) for alias in names
            )
            if flatten:
                child_aliases = aliases
            walk(
                child,
                namespace if flatten else child_namespace,
                (*chain, path),
                internal or options.get("internal") is True,
                child_aliases,
            )
        tasks = data.get("tasks", {}) or {}
        if not isinstance(tasks, dict):
            inventory.warnings.append(f"{source}: invalid tasks")
            return
        for name, declaration in tasks.items():
            if len(found) >= MAX_TASKS:
                inventory.truncated = True
                break
            name = str(name)
            if not static_path(name) or "*" in name:
                inventory.warnings.append(f"{source}: unresolved task pattern {name}")
                continue
            metadata = declaration if isinstance(declaration, dict) else {}
            description = metadata.get("desc", "")
            local_aliases = metadata.get("aliases", []) or []
            local_aliases = (
                [a for a in local_aliases if isinstance(a, str) and static_path(a)]
                if isinstance(local_aliases, list)
                else []
            )
            qualified = namespace + name
            task_aliases = [namespace + alias for alias in local_aliases]
            task_aliases.extend(
                prefix + item for prefix in aliases for item in (name, *local_aliases)
            )
            if qualified in found:
                inventory.warnings.append(f"Conflicting task declaration: {qualified}; omitted")
                conflicts.add(qualified)
            found[qualified] = TaskInfo(
                name=qualified,
                source=source,
                description=description if isinstance(description, str) else "",
                internal=internal or metadata.get("internal") is True,
                aliases=sorted(set(task_aliases)),
            )

    conflicts: set[str] = set()
    walk(entry, "", ())
    inventory.tasks = [found[key] for key in sorted(found) if key not in conflicts]
    inventory.includes = sorted(set(inventory.includes))
    return inventory


# Inspect task in a single reusable operation.
def inspect_task(project: Project, name: str) -> TaskDetail:
    inventory = list_tasks(project)
    exact = [task for task in inventory.tasks if task.name == name]
    matches = exact or [task for task in inventory.tasks if name in task.aliases]
    if len(matches) != 1:
        raise ValueError(f"Task is unknown or ambiguous: {name}")
    task = matches[0]
    source = (project.root / (task.source or "")).resolve()
    if not source.is_relative_to(project.root) or not source.is_file():
        raise ValueError("Task source is unavailable")
    data = read_yaml(source)
    # Flattened and namespaced includes still use the literal declaration key.
    declarations = data.get("tasks", {}) or {}
    keys = [
        key for key in declarations if task.name == str(key) or task.name.endswith(":" + str(key))
    ]
    if not keys:
        raise ValueError("Task declaration is unavailable")
    key = max(keys, key=lambda item: len(str(item)))
    value = declarations[key]
    metadata = (
        value
        if isinstance(value, dict)
        else {"cmds": value if isinstance(value, list) else [value]}
    )
    commands = metadata.get("cmds", []) or []
    deps = metadata.get("deps", []) or []

    # Keep describe behavior consistent across callers.
    def describe(item):
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            return str(item.get("cmd", item.get("task", "[structured declaration]")))
        return "[structured declaration]"

    raw = [describe(item) for item in commands] if isinstance(commands, list) else []
    return TaskDetail(
        project_id=project.id,
        task=task,
        commands=[item[:1000] for item in raw[:30]],
        dependencies=[describe(item)[:200] for item in deps[:30]] if isinstance(deps, list) else [],
        accepts_cli_args=any("CLI_ARGS" in item for item in raw),
        warnings=["Literal declarations only; execution may evaluate project code."],
    )
