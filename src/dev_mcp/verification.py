"""Static runner detection and controlled verification through project Taskfiles."""

import json
import tomllib

from .config import load_project
from .inspection import capabilities
from .models import Project, TestRunner, TestRunnerInventory
from .taskfiles import inspect_task


# Discover runners in a single reusable operation.
def discover_runners(project: Project) -> TestRunnerInventory:
    config = load_project(project.root)
    result = TestRunnerInventory(
        project_id=project.id, task=capabilities(project).operations.get("test")
    )
    found: dict[str, str] = {}
    manifest = project.root / "pyproject.toml"
    if manifest.is_file():
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        groups = data.get("dependency-groups", {})
        deps = data.get("project", {}).get("dependencies", []) + [
            dep
            for group in groups.values()
            if isinstance(group, list)
            for dep in group
            if isinstance(dep, str)
        ]
        if "pytest" in data.get("tool", {}) or any(dep.startswith("pytest") for dep in deps):
            found["pytest"] = "pyproject.toml"
    if any(
        (project.root / name).is_file()
        for name in ("pytest.ini", "conftest.py", "tests/conftest.py")
    ):
        found["pytest"] = "pytest configuration"
    for directory in (project.root, project.root / "frontend"):
        path = directory / "package.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            deps = data.get("dependencies", {}) | data.get("devDependencies", {})
            for package, runner in (
                ("@playwright/test", "playwright"),
                ("vitest", "vitest"),
                ("jest", "jest"),
            ):
                if package in deps:
                    found[runner] = path.relative_to(project.root).as_posix()
    for marker, runner in (
        ("CMakeLists.txt", "ctest"),
        ("Cargo.toml", "cargo"),
        ("build.gradle", "gradle"),
        ("build.gradle.kts", "gradle"),
        ("go.mod", "go"),
    ):
        if (project.root / marker).is_file():
            found[runner] = marker
    if config.test_runner:
        found[config.test_runner] = ".dev-mcp.yml"
    chosen = config.test_runner or (next(iter(found)) if len(found) == 1 else None)
    for name, source in sorted(found.items()):
        result.runners.append(TestRunner(name=name, evidence=source, selected=name == chosen))
    if len(found) > 1 and not chosen:
        result.warnings.append(
            "Multiple possible runners; configure test_runner for focused testing"
        )
    if not result.task:
        result.warnings.append("No test Task mapped; configure tasks.test")
    return result


# Keep focused args behavior consistent across callers.
def focused_args(
    project: Project, inventory: TestRunnerInventory, files: list[str] | None, match: str | None
) -> list[str]:
    files = files or []
    if not files and not match:
        return []
    if not inventory.task:
        raise ValueError("No test task configured")
    if not inspect_task(project, inventory.task).accepts_cli_args:
        raise ValueError("Test task does not visibly forward CLI_ARGS; use a focused project Task")
    if len(files) > 30:
        raise ValueError("At most 30 test files")
    safe_files = []
    for file in files:
        path = (project.root / file).resolve()
        if not path.is_relative_to(project.root) or not path.is_file() or file.startswith("-"):
            raise ValueError("Test files must be existing workspace-relative files")
        safe_files.append(path.relative_to(project.root).as_posix())
    runner = next((item.name for item in inventory.runners if item.selected), None)
    flags = {"pytest": "-k", "playwright": "--grep", "vitest": "-t", "jest": "-t"}
    if runner not in flags:
        raise ValueError(
            "Focused arguments require an unambiguous pytest, Playwright, Vitest or Jest runner"
        )
    if match:
        safe_files.extend([flags[runner], match])
    return safe_files
