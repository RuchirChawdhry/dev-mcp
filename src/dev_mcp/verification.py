"""Static runner detection and controlled verification through project Taskfiles."""

import json
import tomllib

from .config import load_project
from .inspection import capabilities
from .models import Project, TestRunner, TestRunnerInventory


def discover_runners(project: Project) -> TestRunnerInventory:
    config = load_project(project.root)
    result = TestRunnerInventory(project_id=project.id, task=capabilities(project).operations.get("test"))
    found: dict[str, str] = {}
    manifest = project.root / "pyproject.toml"
    if manifest.is_file():
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
        groups = data.get("dependency-groups", {})
        deps = data.get("project", {}).get("dependencies", []) + [
            dep for group in groups.values() if isinstance(group, list) for dep in group if isinstance(dep, str)
        ]
        if "pytest" in data.get("tool", {}) or any(dep.startswith("pytest") for dep in deps):
            found["pytest"] = "pyproject.toml"
    if any((project.root / name).is_file() for name in ("pytest.ini", "conftest.py", "tests/conftest.py")):
        found["pytest"] = "pytest configuration"
    for directory in (project.root, project.root / "frontend"):
        path = directory / "package.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            deps = data.get("dependencies", {}) | data.get("devDependencies", {})
            for package, runner in (("@playwright/test", "playwright"), ("vitest", "vitest"), ("jest", "jest")):
                if package in deps:
                    found[runner] = path.relative_to(project.root).as_posix()
    for marker, runner in (("CMakeLists.txt", "ctest"), ("Cargo.toml", "cargo"),
                           ("build.gradle", "gradle"), ("build.gradle.kts", "gradle"), ("go.mod", "go")):
        if (project.root / marker).is_file():
            found[runner] = marker
    if config.test_runner:
        found[config.test_runner] = ".dev-mcp.yml"
    chosen = config.test_runner or (next(iter(found)) if len(found) == 1 else None)
    for name, source in sorted(found.items()):
        result.runners.append(TestRunner(name=name, evidence=source, selected=name == chosen))
    if len(found) > 1 and not chosen:
        result.warnings.append("Multiple possible runners; configure test_runner for focused testing")
    if not result.task:
        result.warnings.append("No test Task mapped; configure tasks.test")
    return result
