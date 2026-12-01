# Architecture

Cyclopts and FastMCP call DevelopmentService; neither owns project selection. Pydantic defines models at the boundaries. Config reads safe YAML and uses round-trip YAML only for explicit edits. The SQLite registry uses one connection per operation, WAL, busy timeout and canonical path-derived IDs. Registry snapshots are not live state.

Discovery recognizes Git checkouts, worktrees, explicit project manifests, Copier answers, Taskfiles and language manifests. It skips common generated directories, symlink directories and Windows junctions. Nested independent Git or explicit projects are discovered; ordinary nested packages are part of their parent. Discovery is bounded by depth, project count and directory count. Malformed manifests are reported as warnings when scanning.

Trust boundary: the local stdio client has access to the user's filesystem. Registration does not sandbox paths or authorize future code execution. Only globally trusted project roots may execute public Taskfile tasks. Static discovery does not run project commands. Git status uses Git with fsmonitor disabled and optional locks off. No arbitrary shell or network tools are included. Do not expose the server publicly.

v0.2 hardens discovery and validation. v0.3 adds controlled Task execution, shared SQLite execution history, cancellation and report intelligence. v0.4 adds a separate SQLite WAL code index, FTS5, stat-based refresh, native filesystem notifications and AST/heuristic symbol discovery. Cross-project search is limited to registered saved indexes. See [indexing](indexing.md). Framework-specific runtime inspection must run in the selected project's environment, not Dev MCP's environment. Broader throughput measurement requires a controlled agent benchmark with and without this tool.

Technology adapters use typed results, the bounded project source scanner and explicit project selection. Framework inspection never imports the target application. SQLite inspection is workspace-local and read-only; service probes are loopback-only and opt-in.

Copier inspection is static and revision-aware. It reads local Git objects without checkout/fetch, separates literal file differences from dynamic rendering, and returns review-only plans rather than executing template code.

Agent context assembly uses bounded local metadata and instruction resolution. Explicit checkpoints are keyed by project/worktree, client and session in SQLite, with seven-day restore eligibility. Hook handlers rebuild live state and never parse transcripts.

Package discovery uses typed responses from bounded native package-manager metadata calls, with official PyPI metadata as an exact-name fallback. No package installation or arbitrary command interface is exposed.

## Agent-first interface boundary

The agent is the intended user of both the CLI and MCP. The CLI is the complete machine-readable interface; MCP is an optional convenience adapter at runtime. Core services and client administration do not import FastMCP or the MCP SDK. The existing distribution retains FastMCP as a dependency for backward-compatible stdio installs, but CLI/core operations do not require loading it. Client configuration is CLI-only; see [MCP audit](mcp-audit.md).

The approved MCP interface exposes exactly 28 tools; see the authoritative inventory in mcp-audit.md. All existing CLI operations remain available.

## Persistent filesystem indexing

The CLI-only `index daemon` command watches configured workspace roots, discovers Git repositories, registers their static metadata and processes native file notifications. Source reads are concurrent and committed in bounded batches; ordinary edits preserve unchanged derived rows. The current implementation remains Python and is a transitional foundation for the planned Go indexer. See [indexing](indexing.md).
