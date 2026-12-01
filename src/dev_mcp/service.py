import sqlite3
import sys
from pathlib import Path

from .config import add_workspace, config_path, load_global, registry_path, resolve_config_path
from .discovery import discover, find_root, inspect_project
from .execution import execute
from .execution_store import ExecutionStore
from .inspection import capabilities, executable_path, git_status, list_tasks, structure
from .models import (
    CancellationResult,
    Capabilities,
    ConfigResult,
    ContextSummary,
    Diagnostic,
    DiscoveryResult,
    DoctorResult,
    ExecutionResult,
    GitStatus,
    Project,
    RegistryResult,
    Structure,
    TaskDetail,
    TaskInventory,
    TestResults,
    TestRunnerInventory,
)
from .registry import Registry
from .reports import test_results
from .taskfiles import inspect_task
from .verification import discover_runners, focused_args


class DevelopmentService:
    def __init__(self, configuration: Path | None = None, registry: Path | None = None):
        self.configuration = configuration or config_path()
        self.config = load_global(self.configuration)
        self.registry = Registry(registry or registry_path(self.config, self.configuration))
        self.executions = ExecutionStore(self.registry)

    def discover_projects(
        self, path: str | None = None, max_depth: int | None = None, register: bool = False
    ) -> DiscoveryResult:
        """Discover local projects. Register only when explicitly requested."""
        depth = self.config.max_depth if max_depth is None else max_depth
        if not 0 <= depth <= 12:
            raise ValueError("max_depth must be 0–12")
        roots = (
            [Path(path)]
            if path
            else [resolve_config_path(item, self.configuration) for item in self.config.workspaces]
            or [Path.cwd()]
        )
        output = DiscoveryResult(projects=[])
        seen: set[str] = set()
        for root in roots:
            try:
                result = discover(root, depth, self.config.max_projects)
            except OSError as exc:
                output.warnings.append(f"{root}: {exc}")
                continue
            output.warnings.extend(result.warnings)
            output.truncated |= result.truncated
            for project in result.projects:
                if project.id in seen:
                    continue
                if len(output.projects) >= self.config.max_projects:
                    output.truncated = True
                    break
                seen.add(project.id)
                output.projects.append(project)
                if register:
                    self.registry.register(project)
        return output

    def list_projects(self) -> list[Project]:
        """Return stored project snapshots and stable path-derived identifiers."""
        return self.registry.list()

    def register_project(self, path: str) -> Project:
        """Register a local project without installing dependencies or running tasks."""
        return self.registry.register(inspect_project(find_root(Path(path))))

    def unregister_project(self, project: str) -> RegistryResult:
        """Remove a registry record by unique name or ID; never delete project files."""
        return self.registry.unregister(project)

    def add_workspace(self, path: str) -> ConfigResult:
        """Add an explicit workspace search root to the global YAML configuration."""
        result = add_workspace(Path(path), self.configuration)
        self.config = result.config
        return result

    def resolve(self, project: str | None) -> Project:
        if project is None:
            return inspect_project(find_root(Path.cwd()))
        if (
            project.startswith((".", "~"))
            or "/" in project
            or "\\" in project
            or Path(project).is_absolute()
        ):
            return inspect_project(find_root(Path(project)))
        # Registered names/IDs are resolved before bare relative paths.
        try:
            record = self.registry.lookup(project)
        except ValueError as exc:
            if not str(exc).startswith("Unknown project:") or not Path(project).is_dir():
                raise
            return inspect_project(find_root(Path(project)))
        # Re-inspect live metadata rather than treating registry snapshots as current.
        return inspect_project(record.root)

    def project_context(self, project: str | None = None) -> Project:
        """Read live project metadata; pass a project ID, unique name, or explicit path."""
        return self.resolve(project)

    def project_capabilities(self, project: str | None = None) -> Capabilities:
        """Discover available operations and stacks without executing project tasks."""
        return capabilities(self.resolve(project))

    def project_structure(
        self, project: str | None = None, max_depth: int = 2, limit: int = 100
    ) -> Structure:
        """Return bounded relative project paths, excluding common generated directories."""
        return structure(self.resolve(project), max_depth, limit)

    def list_tasks(self, project: str | None = None) -> TaskInventory:
        """Inspect literal Taskfile commands, descriptions, and known includes."""
        return list_tasks(self.resolve(project))

    def inspect_task(self, project: str, task: str) -> TaskDetail:
        """Inspect a literal task declaration and its source without execution."""
        return inspect_task(self.resolve(project), task)

    def run_task(
        self, project: str, task: str, timeout: int = 300, args: list[str] | None = None
    ) -> ExecutionResult:
        """Run a public Task in an explicitly trusted project."""
        resolved = self.resolve(project)
        trusted = load_global(self.configuration).trusted_projects
        if resolved.root not in [resolve_config_path(path, self.configuration) for path in trusted]:
            raise ValueError(
                "Project is not trusted for execution; configure trusted_projects globally"
            )
        return execute(resolved, task, timeout, args, self.executions)

    def running_tasks(self, project: str, limit: int = 20) -> list[ExecutionResult]:
        """List active invocations for the selected project."""
        return self.executions.list(self.resolve(project).id, limit, running_only=True)

    def cancel_task(self, project: str, execution_id: str) -> CancellationResult:
        """Request cancellation; the owning runner terminates its own process group."""
        resolved = self.resolve(project)
        requested = self.executions.cancel(resolved.id, execution_id)
        return CancellationResult(
            project_id=resolved.id, execution_id=execution_id, requested=requested
        )

    def task_results(self, project: str, limit: int = 20) -> list[ExecutionResult]:
        """Return bounded persisted task execution results for this project."""
        return self.executions.list(self.resolve(project).id, limit)

    def discover_test_runners(self, project: str) -> TestRunnerInventory:
        """Detect candidate test runners without executing project code."""
        return discover_runners(self.resolve(project))

    def run_checks(self, project: str, scope: str = "check", timeout: int = 300) -> ExecutionResult:
        """Execute a mapped check or explicitly named public Task."""
        resolved = self.resolve(project)
        name = capabilities(resolved).operations.get(scope, scope)
        return self.run_task(project, name, timeout)

    def run_tests(
        self,
        project: str,
        files: list[str] | None = None,
        match: str | None = None,
        timeout: int = 600,
    ) -> ExecutionResult:
        """Execute the project's mapped test task, with optional supported selectors."""
        resolved = self.resolve(project)
        inventory = discover_runners(resolved)
        if not inventory.task:
            raise ValueError("No test task configured")
        args = focused_args(resolved, inventory, files, match)
        return self.run_task(project, inventory.task, timeout, args)

    def test_results(self, project: str) -> TestResults:
        """Read bounded CTRF and JUnit reports without rerunning tests."""
        return test_results(self.resolve(project))

    def git_status(self, project: str | None = None) -> GitStatus:
        """Read the selected worktree status without staging or committing changes."""
        return git_status(self.resolve(project))

    def doctor(self) -> DoctorResult:
        """Diagnose the Dev MCP environment and registry, not application services."""
        checks = [
            Diagnostic(name="python", status="ok", detail=sys.version.split()[0]),
            Diagnostic(name="sqlite", status="ok", detail=sqlite3.sqlite_version),
        ]
        for executable in ("git", "task", "uv"):
            path = executable_path(executable)
            checks.append(
                Diagnostic(
                    name=executable,
                    status="ok" if path else "warning",
                    detail=str(path) if path else "Not installed; related capabilities are limited",
                )
            )
        try:
            self.registry.list()
            checks.append(Diagnostic(name="registry", status="ok", detail=str(self.registry.path)))
        except (OSError, sqlite3.Error, ValueError) as exc:
            checks.append(Diagnostic(name="registry", status="error", detail=str(exc)))
        return DoctorResult(ok=not any(check.status == "error" for check in checks), checks=checks)

    def context_summary(self, project: str | None = None) -> ContextSummary:
        """Return a bounded live project summary suitable for agent context recovery."""
        resolved = self.resolve(project)
        operations = capabilities(resolved)
        status = git_status(resolved)
        lines = [
            f"Project: {resolved.name} ({resolved.id})",
            f"Root: {resolved.root}",
            f"Stack: {', '.join(resolved.stacks) or 'unknown'}",
            f"Manifests: {', '.join(resolved.manifests)}",
            f"Tasks: {', '.join(f'{k}={v}' for k, v in operations.operations.items()) or 'none discovered'}",
            f"Git: {status.branch or status.detail}; {status.total} changed paths",
            "Read AGENTS.md when present. Dev MCP is external developer infrastructure.",
        ]
        if resolved.template_source:
            lines.append(f"Copier: {resolved.template_source} @ {resolved.template_version}")
        if resolved.features:
            lines.append("Features: " + ", ".join(k for k, v in resolved.features.items() if v))
        verification = test_results(resolved)
        if verification.reports:
            latest = verification.reports[0]
            lines.append(
                f"Tests: {latest.path}; {latest.passed} passed, {latest.failed} failed, "
                f"{latest.skipped} skipped; freshness={latest.freshness}"
            )
        else:
            lines.append("Tests: no recognized report")
        previous = self.executions.list(resolved.id, limit=1)
        if previous:
            last = previous[0]
            lines.append(f"Last task: {last.task}; {last.state}")
        lines.extend(f"Docs: {url}" for url in resolved.documentation[:8])
        return ContextSummary(project_id=resolved.id, summary="\n".join(lines)[:2500])
