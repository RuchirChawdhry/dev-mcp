# Dev MCP

Standalone local development intelligence for AI agents. One installation, multiple projects. The Cyclopts CLI and FastMCP stdio server share typed Pydantic services. No project needs to vendor this code.

## Install and inspect

During development, from this repository:

```sh
uv sync --locked
uv run dev-mcp --help
uv run dev-mcp doctor --json
uv run dev-mcp discover ~/projects --register --json
uv run dev-mcp projects list --json
uv run dev-mcp project context ./ --json
```

Install the released version from its Git tag with `uv tool install "git+https://github.com/RuchirChawdhry/dev-mcp.git@v0.9.0"`. The package is not yet published to PyPI.

## Agent integration

Configure your client to run `dev-mcp serve` as a local stdio MCP server. Use the absolute installed executable path if the client's PATH differs.

```json
{
  "mcpServers": {
    "dev-mcp": {
      "command": "dev-mcp",
      "args": ["serve"]
    }
  }
}
```

Discover projects, then pass their returned ID or explicit path to tools. Never switch a global active project. Omitted selectors resolve from the server's startup working directory, not from an agent's terminal after it changes directory. Registration stores a snapshot; inspection refreshes metadata from disk. Same-name projects and worktrees remain distinct.

See [technology adapters](docs/adapters.md), [code intelligence](docs/indexing.md) and [execution and verification](docs/execution.md). See [configuration](docs/configuration.md), [commands and tools](docs/commands.md) and [architecture](docs/architecture.md).

## Development

Install the repository's Git pre-commit hook once per checkout:

```sh
uv sync --locked
uv run pre-commit install
```

The hook runs `uv run ruff check --fix --force-exclude` on staged Python files. If Ruff changes files, review and stage the fixes, then retry the commit. Unfixable lint errors block commits. CI still runs non-mutating lint checks.

Run the hook manually across tracked files with `uv run pre-commit run --all-files`.

```sh
uv lock --check
uv run ruff check .
uv run ruff format --check .
# Format changes with: uv run ruff format .
uv run pytest --ctrf report.json --benchmark-json=benchmarks.json --cov=dev_mcp
uv build
```

The benchmark suite measures synthetic discovery, context lookup, execution, indexing and retrieval, not agentic throughput yet. See [measured baselines](docs/performance.md).

## Scope of v1.0

Recursive local Taskfile discovery, operation provenance, static project metadata, YAML configuration, SQLite WAL registry, Git status, Task inventory, typed project context, CLI/MCP parity. Controlled Go Task execution, cancellation, history, focused test selection and CTRF/JUnit inspection are included. Persistent incremental source indexing, BM25 search, symbol discovery, lexical references and related-test candidates are included. Python, FastAPI, Svelte, SQLite and environment adapters add static framework inspection. No arbitrary shell tool, project source rewriting, FastAPI runtime imports or forge network operations yet. Dev MCP is development infrastructure, not application code.

## Forge intelligence

Use `dev-mcp forge runs`, `dev-mcp forge failures` and `dev-mcp forge issues` for concise repository/account summaries via your authenticated gh or tea CLI. See [forge adapter](docs/forge.md).

## Copier intelligence

Inspect recorded template provenance, questions, feature flags, local updates, literal customization candidates and generation/update plans. See [Copier adapter](docs/copier.md). Dev MCP does not execute Copier rendering or update commands.

## Agent onboarding and recovery

Use `dev-mcp agent context . --json` for compact onboarding, `agent instructions` for root-to-target rules, and `agent hook-config codex` or `agent hook-config claude` for review-only post-compaction hooks. See [agent integration](docs/agent.md).

## Package discovery

Use `dev-mcp packages search`, `dev-mcp packages dependencies` and `dev-mcp packages documentation` to discover existing libraries before implementing new functionality. See [package discovery](docs/packages.md) for ecosystem coverage and limitations.

For Linux user-session commands through Codex, see [MCP environment forwarding](docs/execution.md#linux-user-session-commands-through-mcp). Missing standard user-bus variables can be recovered automatically for task subprocesses.

## Agent-first CLI installation

Install the CLI once and run `dev-mcp install codex --json` or `dev-mcp install claude --json`. See [client installation](docs/client-installation.md) and the [approved 28-tool MCP inventory](docs/mcp-audit.md). Client administration does not require a running MCP server and does not add MCP tools. All remaining operations are CLI-only.

## Continuous code intelligence

See [background service](docs/background-service.md) for the central SQLite catalog, Go indexer, independent AST workers, automatic Git discovery and Linux user-service installation. The curated MCP surface stays at 28 tools. Service administration is CLI-only.

## Development tasks

Use [Go Task](https://taskfile.dev/) from the repository root. See [development lifecycle](docs/development.md) for setup, validation, build, benchmark and service tasks.

```sh
task --list
task setup
task check
task test
task build
task service:status
```
