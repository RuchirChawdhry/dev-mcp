import json
import sys
from collections.abc import Callable

from cyclopts import App
from pydantic import BaseModel
from rich.console import Console
from rich.pretty import Pretty

from .agent_models import AgentClient, Profile
from .forge_models import IssueState, RunLimit, RunScope
from .models import ErrorResult
from .package_models import Ecosystem
from .service import DevelopmentService

app = App(name="dev-mcp", help="Local multi-project development intelligence.")
projects = App(name="projects")
project_app = App(name="project")
tasks = App(name="tasks")
git = App(name="git")
context = App(name="context")
config = App(name="config")
verification = App(name="verification")
index = App(name="index")
search = App(name="search")
python_app = App(name="python")
api = App(name="api")
ui = App(name="ui")
database_app = App(name="database")
environment_app = App(name="environment")
forge_app = App(name="forge")
copier_app = App(name="copier")
agent_app = App(name="agent")
packages_app = App(name="packages")
client_app = App(name="client")
service_app = App(name="service")
for group in (
    projects,
    project_app,
    tasks,
    git,
    context,
    config,
    verification,
    index,
    search,
    python_app,
    api,
    ui,
    database_app,
    environment_app,
    forge_app,
    copier_app,
    agent_app,
    packages_app,
    client_app,
    service_app,
):
    app.command(group)


# Serialize results consistently for agent callers.
def emit(value: BaseModel | list[BaseModel], as_json: bool) -> None:
    data = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else [item.model_dump(mode="json") for item in value]
    )
    if as_json:
        print(json.dumps(data, ensure_ascii=True, indent=2))
    else:
        Console().print(Pretty(data, expand_all=True))


# Return consistent machine-readable results and failures.
def invoke_local(action: Callable, as_json: bool, *args):
    try:
        value = action(*args)
    except Exception as exc:
        # CLI errors never masquerade as successful JSON results.
        if as_json:
            print(ErrorResult(error=type(exc).__name__, detail=str(exc)).model_dump_json())
        else:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    emit(value, as_json)
    return value


# Route CLI operations through the shared service.
def invoke(action: Callable, as_json: bool, *args):
    return invoke_local(lambda: action(DevelopmentService(), *args), as_json)


# Start the local stdio MCP server.
@app.command
def serve():
    """Start the local stdio MCP server."""
    from .server import create_server

    create_server().run(transport="stdio", show_banner=False)


# Discover projects without executing project commands.
@app.command
def discover(
    path: str | None = None,
    *,
    max_depth: int | None = None,
    register: bool = False,
    json: bool = False,
):
    """Discover projects without executing project commands."""
    invoke(DevelopmentService.discover_projects, json, path, max_depth, register)


# Check the standalone development tool environment.
@app.command
def doctor(*, json: bool = False):
    """Check the standalone development tool environment."""
    result = invoke(DevelopmentService.doctor, json)
    if not result.ok:
        raise SystemExit(1)


# List registered projects (stored snapshots).
@projects.command(name="list")
def list_projects(*, json: bool = False):
    """List registered projects (stored snapshots)."""
    invoke(DevelopmentService.list_projects, json)


# Register a project root or a path within it.
@projects.command
def register(path: str, *, json: bool = False):
    """Register a project root or a path within it."""
    invoke(DevelopmentService.register_project, json, path)


# Remove a registered project by ID or unique name.
@projects.command
def unregister(project: str, *, json: bool = False):
    """Remove a registered project by ID or unique name."""
    invoke(DevelopmentService.unregister_project, json, project)


# Add a global workspace discovery root.
@config.command(name="add-workspace")
def add_workspace(path: str, *, json: bool = False):
    """Add a global workspace discovery root."""
    invoke(DevelopmentService.add_workspace, json, path)


# Inspect live project metadata.
@project_app.command(name="context")
def project_context(project: str | None = None, *, json: bool = False):
    """Inspect live project metadata."""
    invoke(DevelopmentService.project_context, json, project)


# Inspect project capabilities.
@project_app.command(name="capabilities")
def project_capabilities(project: str | None = None, *, json: bool = False):
    """Inspect project capabilities."""
    invoke(DevelopmentService.project_capabilities, json, project)


# Inspect bounded project structure.
@project_app.command(name="structure")
def project_structure(
    project: str | None = None, *, max_depth: int = 2, limit: int = 100, json: bool = False
):
    """Inspect bounded project structure."""
    invoke(DevelopmentService.project_structure, json, project, max_depth, limit)


# List statically discovered Task commands.
@tasks.command(name="list")
def list_tasks(project: str | None = None, *, json: bool = False):
    """List statically discovered Task commands."""
    invoke(DevelopmentService.list_tasks, json, project)


# Expose inspect task through the complete CLI.
@tasks.command(name="inspect")
def inspect_task(project: str, task: str, *, json: bool = False):
    invoke(DevelopmentService.inspect_task, json, project, task)


# Expose run task through the complete CLI.
@tasks.command(name="run")
def run_task(
    project: str,
    task: str,
    *,
    args: list[str] | None = None,
    timeout: int = 300,
    json: bool = False,
):
    result = invoke(DevelopmentService.run_task, json, project, task, timeout, args)
    if result.state != "succeeded":
        raise SystemExit(1)


# Run 1–10 public tasks in order, stopping on failure; arguments require one task.
@tasks.command(name="run-many")
def run_tasks(
    project: str,
    tasks: list[str],
    *,
    timeout: int = 300,
    args: list[str] | None = None,
    json: bool = False,
):
    """Run 1–10 public tasks in order, stopping on failure; arguments require one task."""
    result = invoke(DevelopmentService.run_tasks, json, project, tasks, timeout, args)
    if not result.ok:
        raise SystemExit(1)


# Expose running tasks through the complete CLI.
@tasks.command(name="running")
def running_tasks(project: str, *, limit: int = 20, json: bool = False):
    invoke(DevelopmentService.running_tasks, json, project, limit)


# Expose cancel task through the complete CLI.
@tasks.command(name="cancel")
def cancel_task(project: str, execution_id: str, *, json: bool = False):
    result = invoke(DevelopmentService.cancel_task, json, project, execution_id)
    if not result.requested:
        raise SystemExit(1)


# Expose task results through the complete CLI.
@tasks.command(name="results")
def task_results(project: str, *, limit: int = 20, json: bool = False):
    invoke(DevelopmentService.task_results, json, project, limit)


# Guard runners against regressions.
@verification.command(name="runners")
def test_runners(project: str, *, json: bool = False):
    invoke(DevelopmentService.discover_test_runners, json, project)


# Expose run checks through the complete CLI.
@verification.command(name="check")
def run_checks(project: str, *, scope: str = "check", timeout: int = 300, json: bool = False):
    result = invoke(DevelopmentService.run_checks, json, project, scope, timeout)
    if result.state != "succeeded":
        raise SystemExit(1)


# Expose run tests through the complete CLI.
@verification.command(name="test")
def run_tests(
    project: str,
    *,
    files: list[str] | None = None,
    match: str | None = None,
    timeout: int = 600,
    json: bool = False,
):
    result = invoke(DevelopmentService.run_tests, json, project, files, match, timeout)
    if result.state != "succeeded":
        raise SystemExit(1)


# Guard results against regressions.
@verification.command(name="results")
def test_results(project: str, *, json: bool = False):
    invoke(DevelopmentService.test_results, json, project)


# Inspect working-tree status.
@git.command(name="status")
def git_status(project: str | None = None, *, json: bool = False):
    """Inspect working-tree status."""
    invoke(DevelopmentService.git_status, json, project)


# Return compact context for an agent.
@context.command(name="summary")
def context_summary(project: str | None = None, *, json: bool = False):
    """Return compact context for an agent."""
    invoke(DevelopmentService.context_summary, json, project)


# Expose index refresh through the complete CLI.
@index.command(name="refresh")
def index_refresh(project: str, *, force: bool = False, json: bool = False):
    invoke(DevelopmentService.index_refresh, json, project, force)


# Expose index stats through the complete CLI.
@index.command(name="stats")
def index_stats(project: str, *, live: bool = True, json: bool = False):
    invoke(DevelopmentService.index_stats, json, project, live)


# Expose index clear through the complete CLI.
@index.command(name="clear")
def index_clear(project: str, *, json: bool = False):
    invoke(DevelopmentService.index_clear, json, project)


# Expose index watch through the complete CLI.
@index.command(name="watch")
def index_watch(project: str, *, seconds: int = 30, json: bool = False):
    invoke(DevelopmentService.index_watch, json, project, seconds)


# Expose search code through the complete CLI.
@search.command(name="code")
def search_code(
    project: str, query: str, *, limit: int = 20, refresh_index: bool = True, json: bool = False
):
    invoke(DevelopmentService.search_code, json, project, query, limit, refresh_index)


# Expose search across projects through the complete CLI.
@search.command(name="projects")
def search_across_projects(query: str, *, limit: int = 20, json: bool = False):
    invoke(DevelopmentService.search_across_projects, json, query, limit)


# Expose search symbols through the complete CLI.
@search.command(name="symbols")
def search_symbols(
    project: str,
    query: str = "",
    *,
    kind: str | None = None,
    limit: int = 30,
    refresh_index: bool = True,
    json: bool = False,
):
    invoke(DevelopmentService.search_symbols, json, project, query, kind, limit, refresh_index)


# Expose find references through the complete CLI.
@search.command(name="references")
def find_references(
    project: str,
    identifier: str,
    *,
    limit: int = 50,
    refresh_index: bool = True,
    json: bool = False,
):
    invoke(DevelopmentService.find_references, json, project, identifier, limit, refresh_index)


# Expose find related tests through the complete CLI.
@search.command(name="tests")
def find_related_tests(
    project: str,
    identifier: str,
    *,
    limit: int = 50,
    refresh_index: bool = True,
    json: bool = False,
):
    invoke(DevelopmentService.find_related_tests, json, project, identifier, limit, refresh_index)


# Discover supported technology adapters and evidence.
@project_app.command(name="adapters")
def list_adapters(project: str, *, json: bool = False):
    """Discover supported technology adapters and evidence."""
    invoke(DevelopmentService.list_adapters, json, project)


# Discover Python modules and packages.
@python_app.command(name="modules")
def list_modules(project: str, *, query: str = "", limit: int = 100, json: bool = False):
    """Discover Python modules and packages."""
    invoke(DevelopmentService.list_modules, json, project, query, limit)


# Inspect static Python import declarations.
@python_app.command(name="imports")
def list_imports(project: str, *, module: str = "", limit: int = 100, json: bool = False):
    """Inspect static Python import declarations."""
    invoke(DevelopmentService.list_imports, json, project, module, limit)


# Discover literal FastAPI apps and routers.
@api.command(name="entrypoints")
def discover_entrypoints(project: str, *, json: bool = False):
    """Discover literal FastAPI apps and routers."""
    invoke(DevelopmentService.discover_entrypoints, json, project)


# List static FastAPI routes and mounted prefixes.
@api.command(name="endpoints")
def list_endpoints(project: str, *, json: bool = False):
    """List static FastAPI routes and mounted prefixes."""
    invoke(DevelopmentService.list_endpoints, json, project)


# Inspect a static route and matching saved OpenAPI operation.
@api.command(name="endpoint")
def inspect_endpoint(project: str, method: str, path: str, *, json: bool = False):
    """Inspect a static route and matching saved OpenAPI operation."""
    invoke(DevelopmentService.inspect_endpoint, json, project, method, path)


# Compare saved OpenAPI operations with static routes and generated path presence.
@api.command(name="contract")
def inspect_openapi(project: str, *, json: bool = False):
    """Compare saved OpenAPI operations with static routes and generated path presence."""
    invoke(DevelopmentService.inspect_openapi, json, project)


# Find literal endpoint consumer and test candidates.
@api.command(name="consumers")
def find_endpoint_consumers(project: str, path: str, *, limit: int = 50, json: bool = False):
    """Find literal endpoint consumer and test candidates."""
    invoke(DevelopmentService.find_endpoint_consumers, json, project, path, limit)


# Discover Svelte components and heuristic prop declarations.
@ui.command(name="components")
def list_components(
    project: str, *, search: str = "", category: str = "all", limit: int = 100, json: bool = False
):
    """Discover Svelte components and heuristic prop declarations."""
    invoke(DevelopmentService.list_components, json, project, search, category, limit)


# Find direct and barrel import candidates for a Svelte component.
@ui.command(name="usage")
def find_component_usage(project: str, component: str, *, limit: int = 50, json: bool = False):
    """Find direct and barrel import candidates for a Svelte component."""
    invoke(DevelopmentService.find_component_usage, json, project, component, limit)


# Discover literal page registrations and Svelte page files.
@ui.command(name="pages")
def list_pages(project: str, *, limit: int = 100, json: bool = False):
    """Discover literal page registrations and Svelte page files."""
    invoke(DevelopmentService.list_pages, json, project, limit)


# Discover workspace-local SQLite database configuration.
@database_app.command(name="discover")
def discover_databases(project: str, *, json: bool = False):
    """Discover workspace-local SQLite database configuration."""
    invoke(DevelopmentService.discover_databases, json, project)


# Inspect SQLite schema, indexes and constraints without reading records.
@database_app.command(name="schema")
def database_schema(
    project: str, *, database: str | None = None, table: str | None = None, json: bool = False
):
    """Inspect SQLite schema, indexes and constraints without reading records."""
    invoke(DevelopmentService.database_schema, json, project, database, table)


# Inspect SQLite metadata and optional integrity checks read-only.
@database_app.command(name="status")
def database_status(
    project: str, *, database: str | None = None, integrity: str = "none", json: bool = False
):
    """Inspect SQLite metadata and optional integrity checks read-only."""
    invoke(DevelopmentService.database_status, json, project, database, integrity)


# Compare project declarations, lock metadata and installed versions.
@environment_app.command(name="dependencies")
def dependency_status(project: str, *, limit: int = 150, json: bool = False):
    """Compare project declarations, lock metadata and installed versions."""
    invoke(DevelopmentService.dependency_status, json, project, limit)


# Inspect configured loopback listeners and optional TCP reachability.
@environment_app.command(name="services")
def service_status(project: str, *, probe: bool = False, json: bool = False):
    """Inspect configured loopback listeners and optional TCP reachability."""
    invoke(DevelopmentService.service_status, json, project, probe)


# Show recent Actions runs.
@forge_app.command(name="runs")
def recent_runs(
    project: str | None = None, *, scope: RunScope = "repo", limit: RunLimit = 5, json: bool = False
):
    """Show recent Actions runs."""
    invoke(DevelopmentService.recent_runs, json, project, scope, limit)


# Show recent failed Actions runs.
@forge_app.command(name="failures")
def failing_runs(
    project: str | None = None, *, scope: RunScope = "repo", limit: RunLimit = 5, json: bool = False
):
    """Show recent failed Actions runs."""
    invoke(DevelopmentService.failing_runs, json, project, scope, limit)


# Show repository issues.
@forge_app.command(name="issues")
def list_issues(
    project: str | None = None, *, state: IssueState = "open", limit: int = 10, json: bool = False
):
    """Show repository issues."""
    invoke(DevelopmentService.list_issues, json, project, state, limit)


# Discover recorded Copier source and revision.
@copier_app.command(name="origin")
def template_origin(project: str, *, template: str | None = None, json: bool = False):
    """Discover recorded Copier source and revision."""
    invoke(DevelopmentService.template_origin, json, project, template)


# Inspect static questions and non-secret saved answers.
@copier_app.command(name="answers")
def template_answers(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Inspect static questions and non-secret saved answers."""
    invoke(DevelopmentService.template_answers, json, project, template, ref)


# Discover enabled, disabled and unknown feature flags.
@copier_app.command(name="features")
def template_features(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Discover enabled, disabled and unknown feature flags."""
    invoke(DevelopmentService.template_features, json, project, template, ref)


# Inspect locally available versions and update candidates.
@copier_app.command(name="status")
def template_status(project: str, *, template: str | None = None, json: bool = False):
    """Inspect locally available versions and update candidates."""
    invoke(DevelopmentService.template_status, json, project, template)


# Compare static template layout and literal files with the generated project.
@copier_app.command(name="compare")
def template_compare(
    project: str,
    *,
    template: str | None = None,
    ref: str | None = None,
    limit: int = 100,
    json: bool = False,
):
    """Compare static template layout and literal files with the generated project."""
    invoke(DevelopmentService.template_compare, json, project, template, ref, limit)


# Identify feature-conditioned dependency candidates.
@copier_app.command(name="dependencies")
def template_dependencies(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Identify feature-conditioned dependency candidates."""
    invoke(DevelopmentService.template_dependencies, json, project, template, ref)


# Locate project and template documentation and instructions.
@copier_app.command(name="docs")
def template_docs(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Locate project and template documentation and instructions."""
    invoke(DevelopmentService.template_docs, json, project, template, ref)


# Check static Copier compatibility and review requirements.
@copier_app.command(name="doctor")
def template_doctor(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Check static Copier compatibility and review requirements."""
    invoke(DevelopmentService.template_doctor, json, project, template, ref)


# Plan Copier generation without running it.
@copier_app.command(name="plan-copy")
def plan_generation(
    project: str,
    destination: str,
    *,
    template: str | None = None,
    ref: str | None = None,
    json: bool = False,
):
    """Plan Copier generation without running it."""
    invoke(DevelopmentService.plan_generation, json, project, destination, template, ref)


# Plan a Copier update without running it.
@copier_app.command(name="plan-update")
def plan_update(
    project: str, *, template: str | None = None, ref: str | None = None, json: bool = False
):
    """Plan a Copier update without running it."""
    invoke(DevelopmentService.plan_update, json, project, template, ref)


# Locate applicable instruction files.
@agent_app.command(name="instructions")
def agent_instructions(project: str, *, target: str | None = None, json: bool = False):
    """Locate applicable instruction files."""
    invoke(DevelopmentService.agent_instructions, json, project, target)


# Discover documentation references.
@agent_app.command(name="docs")
def agent_docs(project: str, *, target: str | None = None, json: bool = False):
    """Discover documentation references."""
    invoke(DevelopmentService.agent_docs, json, project, target)


# Discover relevant development tools.
@agent_app.command(name="tools")
def agent_tools(project: str, *, json: bool = False):
    """Discover relevant development tools."""
    invoke(DevelopmentService.agent_tools, json, project)


# Build budgeted project context.
@agent_app.command(name="context")
def agent_context(
    project: str,
    *,
    profile: Profile = "compact",
    target: str | None = None,
    task: str | None = None,
    query: str | None = None,
    budget: int = 4000,
    json: bool = False,
):
    """Build budgeted project context."""
    invoke(DevelopmentService.agent_context, json, project, profile, target, task, query, budget)


# Save an explicit session checkpoint.
@agent_app.command(name="snapshot")
def agent_snapshot(
    project: str,
    client: AgentClient,
    session: str,
    *,
    task: str | None = None,
    target: str | None = None,
    completed: list[str] | None = None,
    next_steps: list[str] | None = None,
    json: bool = False,
):
    """Save an explicit session checkpoint."""
    invoke(
        DevelopmentService.agent_snapshot,
        json,
        project,
        client,
        session,
        task,
        target,
        completed,
        next_steps,
    )


# List nonexpired checkpoint metadata for one project.
@agent_app.command(name="checkpoints")
def list_checkpoints(
    project: str, *, client: AgentClient | None = None, limit: int = 10, json: bool = False
):
    """List nonexpired checkpoint metadata for one project."""
    invoke(DevelopmentService.list_checkpoints, json, project, client, limit)


# Restore a checkpoint with fresh project state.
@agent_app.command(name="restore")
def agent_restore(
    project: str,
    client: AgentClient,
    session: str,
    *,
    budget: int = 4000,
    target: str | None = None,
    json: bool = False,
):
    """Restore a checkpoint with fresh project state."""
    invoke(DevelopmentService.agent_restore, json, project, client, session, budget, target)


# Clear a session checkpoint.
@agent_app.command(name="clear")
def agent_clear_snapshot(project: str, client: AgentClient, session: str, *, json: bool = False):
    """Clear a session checkpoint."""
    invoke(DevelopmentService.agent_clear_snapshot, json, project, client, session)


# Print a review-only hook configuration.
@agent_app.command(name="hook-config")
def agent_hook_config(client: AgentClient, *, json: bool = False):
    """Print a review-only hook configuration."""
    invoke(DevelopmentService.agent_hook_config, json, client)


# Inspect agent integration.
@agent_app.command(name="doctor")
def agent_doctor(project: str, *, json: bool = False):
    """Inspect agent integration."""
    invoke(DevelopmentService.agent_doctor, json, project)


# Consume a post-compaction hook event on stdin; emit client hook JSON.
@agent_app.command(name="hook")
def agent_hook(client: AgentClient):
    """Consume a post-compaction hook event on stdin; emit client hook JSON."""
    from .agent_hooks import run_hook

    run_hook(client, DevelopmentService())


# Search package metadata; infer ecosystem from an unambiguous project.
@packages_app.command(name="search")
def search_packages(
    query: str,
    *,
    ecosystem: Ecosystem | None = None,
    project: str | None = None,
    limit: int = 10,
    json: bool = False,
):
    """Search package metadata; infer ecosystem from an unambiguous project."""
    invoke(DevelopmentService.search_packages, json, query, ecosystem, project, limit)


# Inspect direct declared package dependencies.
@packages_app.command(name="dependencies")
def package_dependencies(
    package: str,
    *,
    ecosystem: Ecosystem | None = None,
    project: str | None = None,
    json: bool = False,
):
    """Inspect direct declared package dependencies."""
    invoke(DevelopmentService.package_dependencies, json, package, ecosystem, project)


# Find package documentation and project URLs.
@packages_app.command(name="documentation")
def package_documentation(
    package: str,
    *,
    ecosystem: Ecosystem | None = None,
    project: str | None = None,
    json: bool = False,
):
    """Find package documentation and project URLs."""
    invoke(DevelopmentService.package_documentation, json, package, ecosystem, project)


# Install or repair the user-level Dev MCP registration, without starting the agent.
@app.command
def install(
    client: AgentClient,
    *,
    config_file: str | None = None,
    dry_run: bool = False,
    json: bool = False,
):
    """Install or repair the user-level Dev MCP registration, without starting the agent."""
    from .client_config import configure_client

    invoke_local(configure_client, json, client, config_file, dry_run, False)


# Remove only the user-level Dev MCP registration; keep the installed CLI.
@app.command
def uninstall(
    client: AgentClient,
    *,
    config_file: str | None = None,
    dry_run: bool = False,
    json: bool = False,
):
    """Remove only the user-level Dev MCP registration; keep the installed CLI."""
    from .client_config import configure_client

    invoke_local(configure_client, json, client, config_file, dry_run, True)


# Inspect registration and forwarding names without launching an MCP process.
@client_app.command(name="status")
def client_status(client: AgentClient, *, config_file: str | None = None, json: bool = False):
    """Inspect registration and forwarding names without launching an MCP process."""
    from .client_config import inspect_client

    invoke_local(inspect_client, json, client, config_file)


# Probe the registered executable over local stdio without launching the agent.
@client_app.command(name="verify")
def client_verify(client: AgentClient, *, config_file: str | None = None, json: bool = False):
    """Probe the registered executable over local stdio without launching the agent."""
    from .client_probe import verify_client

    result = invoke_local(verify_client, json, client, config_file)
    if not result.connected:
        raise SystemExit(1)


# Install the Go binary and owned JavaScript worker runtime from a source checkout.
@service_app.command(name="setup")
def service_setup(source: str, *, json: bool = False):
    from .background import setup

    invoke_local(setup, json, source)


# Run the supervisor independently of MCP.
@service_app.command(name="run")
def service_run(
    *,
    indexer: str | None = None,
    js_worker: str | None = None,
    interval: int = 15,
    root: list[str] | None = None,
    once: bool = False,
    json: bool = False,
):
    from .background import run_service

    result = run_service(indexer, js_worker, interval, root, once)
    if result is not None:
        emit(result, json)


# Show central catalog and queue state.
@service_app.command(name="status")
def background_status(*, json: bool = False):
    from .background import status

    invoke(status, json)


# Register a persistent user-level systemd service.
@service_app.command(name="install")
def service_install(
    *,
    indexer: str | None = None,
    js_worker: str | None = None,
    interval: int = 15,
    dry_run: bool = False,
    start: bool = True,
    json: bool = False,
):
    from .service_manager import install

    invoke_local(install, json, indexer, js_worker, interval, dry_run, start)


# Control or remove only the managed background unit.
@service_app.command(name="control")
def service_control(action: str, *, json: bool = False):
    from .service_manager import control

    invoke_local(control, json, action)


# Inspect saved project-level dependency and export analysis.
@service_app.command(name="knip")
def service_knip(project: str, *, json: bool = False):
    from .knip_worker import report

    invoke(report, json, project)


# Expose the command-line entry point.
# Inspect saved AST results without parsing the source again.
@service_app.command(name="analysis")
def service_analysis(
    project: str, *, path: str | None = None, limit: int = 100, json: bool = False
):
    from .analysis_catalog import report

    invoke(report, json, project, path, limit)


# Retry failed analyzers after installing or repairing their dependencies.
@service_app.command(name="retry")
def service_retry(project: str, *, json: bool = False):
    from .analysis_catalog import retry

    invoke(retry, json, project)


# Expose the shared command-line application.
def main():
    app()
