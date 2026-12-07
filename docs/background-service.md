# Continuous code intelligence — v1.0

The intended user is the agent. The CLI and 28 curated MCP tools are adapters over the same local database and core. No LLM is required for indexing or analysis.

## Architecture

The existing registry SQLite database is the single central database, in WAL mode. Projects, executions, checkpoints, catalog files, FTS5 chunks, symbols, structural identifier occurrences, analysis jobs and graph-analysis results share that database. The previous separate .code-index.sqlite3 database is imported once, left intact as a backup, and is not consulted afterwards. An already populated central index plus a legacy file requires explicit migration review rather than merging potentially conflicting row IDs.

The Python service supervisor discovers normal Git working directories (including Git worktrees), registers project metadata and maintains one Go catalog process with newline-framed structured requests. The persistent process reuses its SQLite connection and compiles exclusion patterns only when the corresponding configuration changes. One-shot invocations remain available for testing and recovery. Go obtains tracked and nonignored untracked paths from Git, checks signatures, reads changed UTF-8 source, maintains FTS and queues analysis in a transaction. It does not parse ASTs. Each specialized language worker is a separate process with a durable SQLite queue. Workers read the indexed source snapshot and publish only when both file digest and job lease match. Deleted or changed files invalidate their prior AST results, while unchanged lexical chunks retain their row IDs. Workers can reuse successful structural results across projects with identical content, language, relative path and parser version; project-specific rows remain isolated. Cache entries are bounded and orphaned entries are removed with file revisions. Unsupported/missing analyzers and parse failures are explicit job states.

| Worker | Engines | Stored outputs |
| --- | --- | --- |
| Python | Python native ast | Qualified declarations, imports, identifier occurrences |
| PowerShell | Native PowerShell AST + PSScriptAnalyzer | Functions/types, command/variable occurrences, built-in diagnostics |
| JS/TS/Svelte | Oxc, tsquery, ast-grep, Svelte compiler | Declarations, imports, identifiers, structural calls, parse diagnostics |
| C/C++ | Tree-sitter C/C++ grammars | Functions/types, identifiers, includes, parse diagnostics |
| JS/TS project graph | Knip | Project-level graph and unused dependency/export reports |

Knip can load executable project configuration. It is scheduled only if the global configuration explicitly trusts the project AND its .dev-mcp.yml contains index_knip: true. Automatic file indexing never grants execution trust. PowerShell input with obvious module-loading directives is skipped; parsing is not a security sandbox. Other languages are text-indexed and marked unsupported for AST analysis. References are structural identifier occurrences, not a type-checked call graph; lexical fallback is explicitly labeled.

## Install from a source checkout

Requirements: Python 3.12+, Go 1.23+, Git, Node 24+, npm, PowerShell 7 and PSScriptAnalyzer for the PowerShell worker. The Go module and JS dependencies are locked; setup builds the catalog and installs the owned JS worker into the Dev MCP user data directory. No target project dependencies are installed.

```sh
git clone https://github.com/RuchirChawdhry/dev-mcp.git
cd dev-mcp
uv tool install .
dev-mcp service setup "$PWD" --json
dev-mcp service install --dry-run --json
dev-mcp service install --json
dev-mcp service status --json
```

Install PSScriptAnalyzer in your own PowerShell environment if absent:
```powershell
Install-Module PSScriptAnalyzer -Scope CurrentUser -Repository PSGallery
```

The Linux user unit enables the service at login without elevation. It runs in the current user's security context. To keep it alive when logged out, the user's systemd manager must support lingering; Dev MCP does not enable lingering automatically. Do not use a system-wide root service.

```sh
dev-mcp service control restart --json
dev-mcp service control stop --json
dev-mcp service control start --json
dev-mcp service control uninstall --json
journalctl --user -u dev-mcp-index.service
```

Foreground or one-shot (also useful on Windows/macOS; native service registration is Linux-only in this milestone):

```sh
dev-mcp service run --root ~/projects --once --json
dev-mcp service run --root ~/projects
dev-mcp service analysis PROJECT --json
dev-mcp service analysis PROJECT --path src/example.ts --json
dev-mcp service knip PROJECT --json
dev-mcp service retry PROJECT --json
```

For a source checkout, `task install` installs the CLI and owned worker runtime; `task service:install` registers the user service. Use `task service:start`, `task service:stop`, `task service:restart`, `task service:status` (JSON), and `task service:uninstall` to manage it. See [development tasks](development.md). These tasks act on the installed CLI, not a temporary uv environment.

## Automatic discovery and freshness

Default scope is configured workspaces, or the current user's home if none are set. Every eligible Git checkout is discovered automatically, not manually registered. The Go catalog indexes eligible UTF-8 text even without a recognized source extension. Hidden/generated directories and symlinks are skipped. Discovery is bounded to 12 levels, 100,000 directories, and max_projects from global config (default 200). File inventory retains the 512 KiB per-file bound. The Go catalog streams Git inventory and commits batches of at most 128 changed/deleted files or 8 MiB of source; the previous project-wide file and byte caps are removed. Interrupted reconciliation leaves an incomplete snapshot, with committed signatures reused on restart. Files with credential-like names and explicit index_exclude globs are skipped, as are binary/invalid UTF-8 files. Character-class globs in the Go catalog are currently refused; use * and ? or review the configuration. Automatic discovery is not a permission grant to run tasks or Knip.

The supervisor watches native workspace notifications and reconciles at startup, checkout/ignore-policy changes, directory changes and recovery. Ordinary edits submit changed paths only; new paths are checked by a batched Git ignore command. The --interval option controls idle worker-supervision wakeups rather than periodic repository scans. Independent workers claim durable jobs. The service publishes a heartbeat every 10 seconds, restarts exited workers on subsequent cycles, and reports job counts. Search reads saved catalog results while the service is active. It warns about pending/failed AST results. Explicit manual refresh/clear/watch require stopping the service. If the service is not running, the previous synchronous Python indexing path remains available for compatibility, including non-Git directories. After installing an unavailable analyzer, retry its failed jobs using the CLI.

The database stores source locally; it is not exposed via an HTTP listener. Do not index confidential repositories without considering local retention. The service unit uses a restrictive umask; normal direct CLI storage follows local user permissions. Native systemd service start has not been tested on the user's machine; the CI lifecycle test supervises actual continuous processes and separately validates unit-file generation. Parser tests use actual language engines in an isolated CI workspace. No compiler-semantic C++ resolution, authenticated LLM sessions, or agent-throughput claims are made.
