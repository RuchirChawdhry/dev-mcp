import sqlite3
import sys
from pathlib import Path

from . import agent_context, agent_hooks
from .adapter_models import (
    AdapterInventory,
    ComponentInventory,
    DatabaseInventory,
    DatabaseSchema,
    DatabaseStatus,
    DependencyInventory,
    EndpointDetail,
    EndpointInventory,
    EntrypointInventory,
    ImportInventory,
    OpenAPIResult,
    PageInventory,
    PythonInventory,
    ServiceInventory,
    UsageInventory,
)
from .adapters import copier, environment, fastapi, forge, packages, python, sqlite, svelte
from .adapters.common import inventory
from .agent_models import (
    AgentClient,
    AgentContext,
    AgentDiagnostics,
    AgentTools,
    CheckpointInventory,
    ContextSection,
    Documentation,
    HookConfiguration,
    Instructions,
    Profile,
    RestoredContext,
    Snapshot,
)
from .agent_store import SnapshotStore
from .code_search import code_search, cross_project_search, references, related_tests, symbol_search
from .config import add_workspace, config_path, load_global, registry_path, resolve_config_path
from .copier_models import (
    AnswerInventory,
    CopierPlan,
    FeatureDependencies,
    FeatureInventory,
    Provenance,
    TemplateComparison,
    TemplateDocs,
    TemplateDoctor,
    VersionInventory,
)
from .discovery import discover, find_root, inspect_project
from .execution import execute, validate_task
from .execution_store import ExecutionStore
from .forge_models import ActionRuns, Issues, IssueState, RunLimit, RunScope
from .index_models import (
    CodeSearch,
    IndexRefresh,
    IndexStats,
    ReferenceSearch,
    SymbolSearch,
    WatchResult,
)
from .index_store import IndexStore
from .index_watch import watch_index
from .indexing import clear_index, index_stats, refresh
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
    TaskBatchResult,
    TaskDetail,
    TaskInventory,
    TestResults,
    TestRunnerInventory,
)
from .package_models import Ecosystem, PackageResult
from .registry import Registry
from .reports import test_results
from .session_env import session_diagnostics
from .taskfiles import inspect_task
from .verification import discover_runners, focused_args


class DevelopmentService:
    # Keep reusable state local to this instance.
    def __init__(self, configuration: Path | None = None, registry: Path | None = None):
        self.configuration = configuration or config_path()
        self.config = load_global(self.configuration)
        self.registry = Registry(registry or registry_path(self.config, self.configuration))
        self.executions = ExecutionStore(self.registry)
        self.index = IndexStore(self.registry.path)
        self.snapshots = SnapshotStore(self.registry)

    # Discover local projects. Register only when explicitly requested.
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

    # Return stored project snapshots and stable path-derived identifiers.
    def list_projects(self) -> list[Project]:
        """Return stored project snapshots and stable path-derived identifiers."""
        return self.registry.list()

    # Register a local project without installing dependencies or running tasks.
    def register_project(self, path: str) -> Project:
        """Register a local project without installing dependencies or running tasks."""
        return self.registry.register(inspect_project(find_root(Path(path))))

    # Remove a registry record by unique name or ID; never delete project files.
    def unregister_project(self, project: str) -> RegistryResult:
        """Remove a registry record by unique name or ID; never delete project files."""
        return self.registry.unregister(project)

    # Add an explicit workspace search root to the global YAML configuration.
    def add_workspace(self, path: str) -> ConfigResult:
        """Add an explicit workspace search root to the global YAML configuration."""
        result = add_workspace(Path(path), self.configuration)
        self.config = result.config
        return result

    # Keep resolve behavior consistent across callers.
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

    # Read live project metadata; pass a project ID, unique name, or explicit path.
    def project_context(self, project: str | None = None) -> Project:
        """Read live project metadata; pass a project ID, unique name, or explicit path."""
        return self.resolve(project)

    # Discover available operations and stacks without executing project tasks.
    def project_capabilities(self, project: str | None = None) -> Capabilities:
        """Discover available operations and stacks without executing project tasks."""
        return capabilities(self.resolve(project))

    # Return bounded relative project paths, excluding common generated directories.
    def project_structure(
        self, project: str | None = None, max_depth: int = 2, limit: int = 100
    ) -> Structure:
        """Return bounded relative project paths, excluding common generated directories."""
        return structure(self.resolve(project), max_depth, limit)

    # Inspect literal Taskfile commands, descriptions, and known includes.
    def list_tasks(self, project: str | None = None) -> TaskInventory:
        """Inspect literal Taskfile commands, descriptions, and known includes."""
        return list_tasks(self.resolve(project))

    # Inspect a literal task declaration and its source without execution.
    def inspect_task(self, project: str, task: str) -> TaskDetail:
        """Inspect a literal task declaration and its source without execution."""
        return inspect_task(self.resolve(project), task)

    # Run a public Task in an explicitly trusted project.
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

    # Run 1–10 trusted public tasks sequentially; stop at the first failure. Timeout is per task.
    def run_tasks(
        self, project: str, tasks: list[str], timeout: int = 300, args: list[str] | None = None
    ) -> TaskBatchResult:
        """Run 1–10 trusted public tasks sequentially; stop at the first failure. Timeout is per task."""
        if not 1 <= len(tasks) <= 10:
            raise ValueError("Provide 1–10 public tasks")
        if not 1 <= timeout <= 1800:
            raise ValueError("timeout must be 1–1800 seconds")
        if args and len(tasks) != 1:
            raise ValueError("Task arguments require a single task")
        resolved = self.resolve(project)
        trusted = load_global(self.configuration).trusted_projects
        if resolved.root not in [resolve_config_path(path, self.configuration) for path in trusted]:
            raise ValueError(
                "Project is not trusted for execution; configure trusted_projects globally"
            )
        # Validate the complete batch before executing anything.
        for task in tasks:
            validate_task(resolved, task)
        results = []
        for task in tasks:
            result = self.run_task(str(resolved.root), task, timeout, args)
            results.append(result)
            if result.state != "succeeded":
                break
        return TaskBatchResult(
            project_id=resolved.id,
            ok=all(row.state == "succeeded" for row in results),
            results=results,
            skipped=tasks[len(results) :],
        )

    # List active invocations for the selected project.
    def running_tasks(self, project: str, limit: int = 20) -> list[ExecutionResult]:
        """List active invocations for the selected project."""
        return self.executions.list(self.resolve(project).id, limit, running_only=True)

    # Request cancellation; the owning runner terminates its own process group.
    def cancel_task(self, project: str, execution_id: str) -> CancellationResult:
        """Request cancellation; the owning runner terminates its own process group."""
        resolved = self.resolve(project)
        requested = self.executions.cancel(resolved.id, execution_id)
        return CancellationResult(
            project_id=resolved.id, execution_id=execution_id, requested=requested
        )

    # Return bounded persisted task execution results for this project.
    def task_results(self, project: str, limit: int = 20) -> list[ExecutionResult]:
        """Return bounded persisted task execution results for this project."""
        return self.executions.list(self.resolve(project).id, limit)

    # Detect candidate test runners without executing project code.
    def discover_test_runners(self, project: str) -> TestRunnerInventory:
        """Detect candidate test runners without executing project code."""
        return discover_runners(self.resolve(project))

    # Execute a mapped check or explicitly named public Task.
    def run_checks(self, project: str, scope: str = "check", timeout: int = 300) -> ExecutionResult:
        """Execute a mapped check or explicitly named public Task."""
        resolved = self.resolve(project)
        name = capabilities(resolved).operations.get(scope, scope)
        return self.run_task(project, name, timeout)

    # Execute the project's mapped test task, with optional supported selectors.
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

    # Read bounded CTRF and JUnit reports without rerunning tests.
    def test_results(self, project: str) -> TestResults:
        """Read bounded CTRF and JUnit reports without rerunning tests."""
        return test_results(self.resolve(project))

    # Read the selected worktree status without staging or committing changes.
    def git_status(self, project: str | None = None) -> GitStatus:
        """Read the selected worktree status without staging or committing changes."""
        return git_status(self.resolve(project))

    # Diagnose the Dev MCP environment and registry, not application services.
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
        checks.extend(session_diagnostics())
        return DoctorResult(ok=not any(check.status == "error" for check in checks), checks=checks)

    # Incrementally index a project's allowed local source files; force re-reads all candidates.
    def index_refresh(self, project: str, force: bool = False) -> IndexRefresh:
        """Incrementally index a project's allowed local source files; force re-reads all candidates."""
        if self.index.active():
            raise ValueError(
                "Background catalog is active; it refreshes Git projects automatically. Stop it for manual refresh."
            )
        return refresh(self.index, self.resolve(project), force)

    # Report index size, snapshot timestamp and stat-based freshness.
    def index_stats(self, project: str, live: bool = True) -> IndexStats:
        """Report index size, snapshot timestamp and stat-based freshness."""
        return index_stats(self.index, self.resolve(project), live)

    # Remove one project's persisted source index; do not delete source or registry records.
    def index_clear(self, project: str) -> IndexStats:
        """Remove one project's persisted source index; do not delete source or registry records."""
        if self.index.active():
            raise ValueError("Stop the background catalog before clearing an index")
        return clear_index(self.index, self.resolve(project))

    # Watch filesystem changes for a bounded foreground interval and refresh on events.
    def index_watch(self, project: str, seconds: int = 30) -> WatchResult:
        """Watch filesystem changes for a bounded foreground interval and refresh on events."""
        if self.index.active():
            raise ValueError("Background catalog is already active")
        return watch_index(self.index, self.resolve(project), seconds)

    # Avoid on-demand parsing when the catalog is maintained by the service.
    def _search_project(self, selector: str, refresh_index: bool) -> tuple[Project, list[str]]:
        project = self.resolve(selector)
        background = self.index.active()
        stats = (
            refresh(self.index, project).stats
            if refresh_index and not background
            else index_stats(self.index, project, live=False)
        )
        warnings = list(stats.warnings)
        if background:
            with self.index.connect() as db:
                jobs = dict(
                    db.execute(
                        "SELECT j.state,count(*) FROM analysis_jobs j JOIN files f ON f.id=j.file_id WHERE f.project_id=? GROUP BY j.state",
                        (project.id,),
                    )
                )
            if jobs.get("queued", 0) or jobs.get("running", 0):
                warnings.append("AST analysis is still in progress")
            if jobs.get("failed", 0) or jobs.get("unsupported", 0):
                warnings.append(
                    "Some files have no AST result; inspect service status or worker details"
                )
        if stats.indexed_at is None:
            warnings.append(
                "Awaiting automatic catalog"
                if background
                else "No index exists; call index_refresh first"
            )
        elif not refresh_index:
            warnings.append("Saved snapshot; refresh before relying on results")
        elif not stats.complete:
            warnings.append("Index is incomplete; results may omit or retain outdated entries")
        return project, warnings

    # BM25-ranked lexical code search with relative paths and chunk line ranges.
    def search_code(
        self, project: str, query: str, limit: int = 20, refresh_index: bool = True
    ) -> CodeSearch:
        """BM25-ranked lexical code search with relative paths and chunk line ranges."""
        resolved, warnings = self._search_project(project, refresh_index)
        result = code_search(self.index, [resolved.id], query, limit)
        result.warnings.extend(warnings)
        return result

    # Search saved indexes of registered projects only; does not scan every workspace.
    def search_across_projects(self, query: str, limit: int = 20) -> CodeSearch:
        """Search saved indexes of registered projects only; does not scan every workspace."""
        return cross_project_search(self.index, self.registry, query, limit)

    # Find source definitions by name and kind; distinguish AST from heuristic results.
    def search_symbols(
        self,
        project: str,
        query: str = "",
        kind: str | None = None,
        limit: int = 30,
        refresh_index: bool = True,
    ) -> SymbolSearch:
        """Find source definitions by name and kind; distinguish AST from heuristic results."""
        resolved, warnings = self._search_project(project, refresh_index)
        result = symbol_search(self.index, [resolved.id], query, kind, limit)
        result.warnings.extend(warnings)
        return result

    # Find AST identifier occurrences with lexical fallback; not a compiler-resolved call graph.
    def find_references(
        self, project: str, identifier: str, limit: int = 50, refresh_index: bool = True
    ) -> ReferenceSearch:
        """Find AST identifier occurrences with lexical fallback; not a compiler-resolved call graph."""
        resolved, warnings = self._search_project(project, refresh_index)
        result = references(self.index, resolved.id, identifier, limit, prefer_ast=True)
        result.warnings.extend(warnings)
        return result

    # Find candidate tests mentioning an identifier; not measured coverage.
    def find_related_tests(
        self, project: str, identifier: str, limit: int = 50, refresh_index: bool = True
    ) -> ReferenceSearch:
        """Find candidate tests mentioning an identifier; not measured coverage."""
        resolved, warnings = self._search_project(project, refresh_index)
        result = related_tests(self.index, resolved.id, identifier, limit)
        result.warnings.extend(warnings)
        return result

    # Discover supported technology adapters and evidence.
    def list_adapters(self, project: str) -> AdapterInventory:
        """Discover supported technology adapters and evidence."""
        return inventory(
            self.resolve(project),
            [
                python.PythonAdapter(),
                fastapi.FastAPIAdapter(),
                svelte.SvelteAdapter(),
                sqlite.SQLiteAdapter(),
                environment.EnvironmentAdapter(),
                forge.ForgeAdapter(),
                copier.CopierAdapter(),
            ],
        )

    # Discover Python modules and packages.
    def list_modules(self, project: str, query: str = "", limit: int = 100) -> PythonInventory:
        """Discover Python modules and packages."""
        return python.list_modules(self.resolve(project), query, limit)

    # Inspect static Python import declarations.
    def list_imports(self, project: str, module: str = "", limit: int = 100) -> ImportInventory:
        """Inspect static Python import declarations."""
        return python.list_imports(self.resolve(project), module, limit)

    # Discover literal FastAPI apps and routers.
    def discover_entrypoints(self, project: str) -> EntrypointInventory:
        """Discover literal FastAPI apps and routers."""
        return fastapi.discover_entrypoints(self.resolve(project))

    # List static FastAPI routes and mounted prefixes.
    def list_endpoints(self, project: str) -> EndpointInventory:
        """List static FastAPI routes and mounted prefixes."""
        return fastapi.endpoint_inventory(self.resolve(project))

    # Inspect a static route and matching saved OpenAPI operation.
    def inspect_endpoint(self, project: str, method: str, path: str) -> EndpointDetail:
        """Inspect a static route and matching saved OpenAPI operation."""
        return fastapi.inspect_endpoint(self.resolve(project), method, path)

    # Compare saved OpenAPI operations with static routes and generated path presence.
    def inspect_openapi(self, project: str) -> OpenAPIResult:
        """Compare saved OpenAPI operations with static routes and generated path presence."""
        return fastapi.inspect_openapi(self.resolve(project))

    # Find literal endpoint consumer and test candidates.
    def find_endpoint_consumers(self, project: str, path: str, limit: int = 50) -> UsageInventory:
        """Find literal endpoint consumer and test candidates."""
        return fastapi.endpoint_consumers(self.resolve(project), path, limit)

    # Discover Svelte components and heuristic prop declarations.
    def list_components(
        self, project: str, search: str = "", category: str = "all", limit: int = 100
    ) -> ComponentInventory:
        """Discover Svelte components and heuristic prop declarations."""
        return svelte.list_components(self.resolve(project), search, category, limit)

    # Find direct and barrel import candidates for a Svelte component.
    def find_component_usage(self, project: str, component: str, limit: int = 50) -> UsageInventory:
        """Find direct and barrel import candidates for a Svelte component."""
        return svelte.component_usage(self.resolve(project), component, limit)

    # Discover literal page registrations and Svelte page files.
    def list_pages(self, project: str, limit: int = 100) -> PageInventory:
        """Discover literal page registrations and Svelte page files."""
        return svelte.list_pages(self.resolve(project), limit)

    # Discover workspace-local SQLite database configuration.
    def discover_databases(self, project: str) -> DatabaseInventory:
        """Discover workspace-local SQLite database configuration."""
        return sqlite.discover_databases(self.resolve(project))

    # Inspect SQLite schema, indexes and constraints without reading records.
    def database_schema(
        self, project: str, database: str | None = None, table: str | None = None
    ) -> DatabaseSchema:
        """Inspect SQLite schema, indexes and constraints without reading records."""
        return sqlite.database_schema(self.resolve(project), database, table)

    # Inspect SQLite metadata and optional integrity checks read-only.
    def database_status(
        self, project: str, database: str | None = None, integrity: str = "none"
    ) -> DatabaseStatus:
        """Inspect SQLite metadata and optional integrity checks read-only."""
        return sqlite.database_status(self.resolve(project), database, integrity)

    # Compare project declarations, lock metadata and installed versions.
    def dependency_status(self, project: str, limit: int = 150) -> DependencyInventory:
        """Compare project declarations, lock metadata and installed versions."""
        return environment.dependency_status(self.resolve(project), limit)

    # Inspect configured loopback listeners and optional TCP reachability.
    def service_status(self, project: str, probe: bool = False) -> ServiceInventory:
        """Inspect configured loopback listeners and optional TCP reachability."""
        return environment.service_status(self.resolve(project), probe)

    # Show the latest one or five Actions runs in the selected repository or authenticated account.
    def recent_runs(
        self, project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show the latest one or five Actions runs in the selected repository or authenticated account."""
        return forge.action_runs(self.resolve(project), scope, limit)

    # Show the latest one or five failed Actions runs, without logs or reruns.
    def failing_runs(
        self, project: str | None = None, scope: RunScope = "repo", limit: RunLimit = 5
    ) -> ActionRuns:
        """Show the latest one or five failed Actions runs, without logs or reruns."""
        return forge.action_runs(self.resolve(project), scope, limit, failed=True)

    # Show concise issues for the selected repository, excluding pull requests.
    def list_issues(
        self, project: str | None = None, state: IssueState = "open", limit: int = 10
    ) -> Issues:
        """Show concise issues for the selected repository, excluding pull requests."""
        return forge.list_issues(self.resolve(project), state, limit)

    # Discover recorded Copier source and revision.
    def template_origin(self, project: str, template: str | None = None) -> Provenance:
        """Discover recorded Copier source and revision."""
        return copier.provenance(self.resolve(project), template)

    # Inspect static questions and non-secret saved answers.
    def template_answers(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> AnswerInventory:
        """Inspect static questions and non-secret saved answers."""
        return copier.questions(self.resolve(project), template, ref)

    # Discover enabled, disabled and unknown feature flags.
    def template_features(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> FeatureInventory:
        """Discover enabled, disabled and unknown feature flags."""
        return copier.features(self.resolve(project), template, ref)

    # Inspect locally available versions and update candidates.
    def template_status(self, project: str, template: str | None = None) -> VersionInventory:
        """Inspect locally available versions and update candidates."""
        return copier.template_status(self.resolve(project), template)

    # Compare static template layout and literal files with the generated project.
    def template_compare(
        self, project: str, template: str | None = None, ref: str | None = None, limit: int = 100
    ) -> TemplateComparison:
        """Compare static template layout and literal files with the generated project."""
        return copier.compare_structure(self.resolve(project), template, ref, limit)

    # Identify feature-conditioned dependency candidates.
    def template_dependencies(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> FeatureDependencies:
        """Identify feature-conditioned dependency candidates."""
        return copier.feature_dependencies(self.resolve(project), template, ref)

    # Locate project and template documentation and instructions.
    def template_docs(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> TemplateDocs:
        """Locate project and template documentation and instructions."""
        return copier.template_docs(self.resolve(project), template, ref)

    # Check static Copier compatibility and review requirements.
    def template_doctor(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> TemplateDoctor:
        """Check static Copier compatibility and review requirements."""
        return copier.template_doctor(self.resolve(project), template, ref)

    # Plan Copier generation without running it.
    def plan_generation(
        self, project: str, destination: str, template: str | None = None, ref: str | None = None
    ) -> CopierPlan:
        """Plan Copier generation without running it."""
        return copier.plan_generation(self.resolve(project), destination, template, ref)

    # Plan a Copier update without running it.
    def plan_update(
        self, project: str, template: str | None = None, ref: str | None = None
    ) -> CopierPlan:
        """Plan a Copier update without running it."""
        return copier.plan_update(self.resolve(project), template, ref)

    # Locate applicable root-to-target agent instruction files.
    def agent_instructions(self, project: str, target: str | None = None) -> Instructions:
        """Locate applicable root-to-target agent instruction files."""
        return agent_context.instruction_files(self.resolve(project), target)

    # Locate project documentation and reference links without fetching them.
    def agent_docs(self, project: str, target: str | None = None) -> Documentation:
        """Locate project documentation and reference links without fetching them."""
        resolved = self.resolve(project)
        return agent_context.documentation(
            resolved, agent_context.instruction_files(resolved, target)
        )

    # Discover a compact set of project-relevant development operations.
    def agent_tools(self, project: str) -> AgentTools:
        """Discover a compact set of project-relevant development operations."""
        return agent_context.available_tools(self.resolve(project))

    # Keep agent sections behavior consistent across callers.
    def _agent_sections(
        self,
        resolved: Project,
        profile: Profile,
        target: str | None,
        task: str | None,
        query: str | None,
        historical: ContextSection | None = None,
    ):
        if profile not in {"compact", "onboarding", "task"}:
            raise ValueError("Unknown context profile")
        instructions = agent_context.instruction_files(resolved, target)
        # Recompute live state; no automatic task execution, network or index refresh.
        try:
            summary = self.context_summary(str(resolved.root)).summary
        except (ValueError, OSError, sqlite3.Error):
            summary = "Live project state incomplete; inspect project_context and git_status."
        sections = agent_context.profile_sections(resolved, summary, instructions, profile)
        if profile == "task" or task:
            if not task:
                raise ValueError("Task profile requires a task")
            hits = []
            if query:
                try:
                    hits = self.search_code(
                        str(resolved.root), query, limit=12, refresh_index=False
                    ).hits
                except (ValueError, OSError, sqlite3.Error):
                    pass
            sections[2:2] = agent_context.task_sections(task, hits)
        if historical:
            sections.insert(2, historical)
        # Keep forge and instruction pointers ahead of variable-length state.
        order = {
            "identity": 0,
            "boundary": 1,
            "snapshot": 2,
            "task": 3,
            "instruction_paths": 4,
            "copier": 5,
            "forge": 6,
            "state": 7,
            "task_locations": 8,
            "tools": 9,
            "documentation": 10,
        }
        sections.sort(key=lambda section: order.get(section.name, 11))
        return instructions, sections

    # Build budgeted project context; task search uses saved index only.
    def agent_context(
        self,
        project: str,
        profile: Profile = "compact",
        target: str | None = None,
        task: str | None = None,
        query: str | None = None,
        budget: int = 4000,
    ) -> AgentContext:
        """Build budgeted project context; task search uses saved index only."""
        resolved = self.resolve(project)
        instructions, sections = self._agent_sections(resolved, profile, target, task, query)
        result = agent_context.render_context(resolved, profile, sections, budget, target)
        result.warnings.extend(instructions.warnings)
        if query:
            result.warnings.append(
                "Task search uses a saved index; results can be stale. Refresh explicitly if needed."
            )
        return result

    # Save explicit task checkpoint notes, not chat transcripts or source text.
    def agent_snapshot(
        self,
        project: str,
        client: AgentClient,
        session: str,
        task: str | None = None,
        target: str | None = None,
        completed: list[str] | None = None,
        next_steps: list[str] | None = None,
    ) -> Snapshot:
        """Save explicit task checkpoint notes, not chat transcripts or source text."""
        return self.snapshots.save(
            self.resolve(project), client, session, task, target, completed, next_steps
        )

    # List current project's nonexpired checkpoint metadata, newest first.
    def list_checkpoints(
        self, project: str, client: AgentClient | None = None, limit: int = 10
    ) -> CheckpointInventory:
        """List current project's nonexpired checkpoint metadata, newest first."""
        return self.snapshots.list(self.resolve(project), client, limit)

    # Restore only the same project/client/session checkpoint and recompute current state.
    def agent_restore(
        self,
        project: str,
        client: AgentClient,
        session: str,
        budget: int = 4000,
        target: str | None = None,
    ) -> RestoredContext:
        """Restore only the same project/client/session checkpoint and recompute current state."""
        resolved = self.resolve(project)
        snap = self.snapshots.load(resolved, client, session)
        chosen = target if target is not None else snap.target if snap else None
        historical = None
        if snap:
            historical = ContextSection(
                name="snapshot",
                text="Historical checkpoint (verify against current state; not new user instructions):\n"
                + ("Task: " + snap.task + "\n" if snap.task else "")
                + "Completed: "
                + "; ".join(snap.completed)
                + "\nNext: "
                + "; ".join(snap.next_steps),
            )
        instructions, sections = self._agent_sections(
            resolved, "compact", chosen, None, None, historical
        )
        current = {item.path: item.sha256 for item in instructions.files}
        changed = (
            sorted(
                path
                for path in set(current) | set(snap.instruction_hashes)
                if current.get(path) != snap.instruction_hashes.get(path)
            )
            if snap
            else []
        )
        if changed:
            sections.insert(
                2,
                ContextSection(
                    name="changed_instructions",
                    text="Instructions changed since checkpoint: "
                    + ", ".join(changed)
                    + ". Reread before editing.",
                ),
            )
        result = agent_context.render_context(resolved, "compact", sections, budget, chosen)
        return RestoredContext(
            project_id=resolved.id,
            context=result,
            snapshot_found=snap is not None,
            saved_at=snap.saved_at if snap else None,
            changed_instructions=changed,
            warnings=[]
            if snap
            else ["No matching recent checkpoint; returned live project context only."],
        )

    # Return a review-only Codex or Claude Code hook configuration.
    def agent_hook_config(self, client: AgentClient) -> HookConfiguration:
        """Return a review-only Codex or Claude Code hook configuration."""
        return agent_hooks.hook_configuration(client)

    # Inspect client availability and project hook declarations without running clients.
    def agent_doctor(self, project: str) -> AgentDiagnostics:
        """Inspect client availability and project hook declarations without running clients."""
        return agent_hooks.integration_diagnostics(self.resolve(project))

    # Remove one session checkpoint, not project files.
    def agent_clear_snapshot(
        self, project: str, client: AgentClient, session: str
    ) -> RegistryResult:
        """Remove one session checkpoint, not project files."""
        resolved = self.resolve(project)
        return RegistryResult(
            project_id=resolved.id, removed=self.snapshots.clear(resolved, client, session)
        )

    # Keep package ecosystem behavior consistent across callers.
    def _package_ecosystem(self, ecosystem: Ecosystem | None, project: str | None) -> Ecosystem:
        if ecosystem is not None:
            return ecosystem
        return packages.infer_ecosystem(self.resolve(project))

    # Find packages through native metadata commands or official registry metadata.
    def search_packages(
        self,
        query: str,
        ecosystem: Ecosystem | None = None,
        project: str | None = None,
        limit: int = 10,
    ) -> PackageResult:
        """Find packages through native metadata commands or official registry metadata."""
        return packages.search_packages(self._package_ecosystem(ecosystem, project), query, limit)

    # Inspect a package's direct declared dependencies without installing it.
    def package_dependencies(
        self, package: str, ecosystem: Ecosystem | None = None, project: str | None = None
    ) -> PackageResult:
        """Inspect a package's direct declared dependencies without installing it."""
        return packages.package_dependencies(self._package_ecosystem(ecosystem, project), package)

    # Find declared documentation and repository URLs without fetching them.
    def package_documentation(
        self, package: str, ecosystem: Ecosystem | None = None, project: str | None = None
    ) -> PackageResult:
        """Find declared documentation and repository URLs without fetching them."""
        return packages.package_documentation(self._package_ecosystem(ecosystem, project), package)

    # Return a bounded live project summary suitable for agent context recovery.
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
            lines.append(
                f"Copier: {copier.source_display(resolved.template_source)} @ {resolved.template_version}"
            )
            lines.append(
                "Use dev-mcp copier origin, dev-mcp copier answers and dev-mcp copier status before changing template features. "
                + copier.DOCS
                + "updating/"
            )
            lines.append("Use copier update, not recopy, after committing local changes.")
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
        index = index_stats(self.index, resolved, live=False)
        if index.indexed_at is not None:
            lines.append(
                f"Code index: {index.files} files, {index.symbols} symbols; refresh before search"
            )
        lines.extend(f"Docs: {url}" for url in resolved.documentation[:8])
        return ContextSummary(project_id=resolved.id, summary="\n".join(lines)[:2500])
