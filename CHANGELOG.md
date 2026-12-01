# Changelog

## 1.0.0 (development)

- Consolidate registry, code index, executions and checkpoint storage in a central SQLite database; migrate legacy indexes once.
- Add modular Go Git catalog, durable digest-scoped worker queues, automatic discovery and CLI-managed Linux user service.
- Add Python, PowerShell/PSScriptAnalyzer, JS/TS/Oxc/tsquery/ast-grep/Svelte, C/C++ Tree-sitter and trusted opt-in Knip analysis.
- Store structural identifiers and use AST-aware reference search. Keep 28 MCP tools and the complete CLI.
- Add intent comments and a comment-presence check, plus real worker acceptance tests.

## 0.9.0 (unreleased)

- Document the agent-first shared core and audit all 71 MCP tools; implement the approved 28-tool MCP interface while retaining all prior CLI operations.
- Add ordered run_tasks batches and nonexpired project-scoped list_checkpoints; rename context_summary, list_endpoints, package_dependencies and package_documentation in MCP only.
- Add CLI-only Codex and Claude Code user registration, repair, dry run, status, local verification and uninstall; merge safe environment forwarding without storing values.
- Enforce protocol-independent core and CLI execution with blocked-import regression tests. Add tomlkit for round-trip Codex configuration edits.

## 0.8.2

- Recover missing Linux session-bus environment for trusted Task subprocesses from a validated current-user runtime directory/socket.
- Report inherited, recovered or unavailable session variables in doctor.
- Test real SDK and FastMCP stdio calls through Task and an isolated D-Bus daemon.
- Document selective Codex forwarding for custom session environments.

## 0.8.1

- Replace deprecated MCP CallToolResult.isError access with is_error in the stdio integration test.

## 0.8.0 (unreleased)

- Add exactly three package discovery operations for Python, npm/pnpm, APT, vcpkg, Conan, pkg-config, WinGet, Scoop, Homebrew on Linux/macOS, .NET, LuaRocks and Go.
- Reuse native metadata commands and official PyPI JSON metadata; distinguish partial, unsupported and unavailable capabilities.
- Add parser fixtures, local native integration tests, benchmarks and documentation. No Cargo/Rust adapter or new runtime dependencies.

## 0.7.0 (unreleased)

- Add project-scoped instruction and documentation discovery, capability-aware context profiles and task-specific lexical candidates.
- Add conservative context budgets, explicit session-scoped checkpoints and live restoration.
- Add Codex and Claude Code review-only hook configurations, CLI hook runner and integration diagnostics.
- Add nine shared CLI/MCP operations, subprocess tests and context benchmarks.

## 0.6.0 (unreleased)

- Add revision-aware Copier provenance, questions, features and local release detection.
- Compare literal template files, discover customization and feature dependency candidates, locate documentation, and diagnose compatibility.
- Produce review-only copy/update plans without executing Copier or Jinja.
- Add ten CLI/MCP operations, real generated-project tests and template inspection benchmarks.

## 0.5.1 (unreleased)

- Add three minimal read-only forge operations: recent runs, failed runs and issues, via authenticated gh and tea subprocesses.
- Support repository and account scopes, one/five run limits and compact issue lists.

## 0.5.0 (unreleased)

- Add typed technology adapters for Python, FastAPI, Svelte, SQLite and environment inspection.
- Discover literal routes, saved OpenAPI contracts, component props, imports and navigation candidates.
- Inspect local SQLite schema and health, target dependency metadata and loopback listener status.
- Add 16 shared CLI/MCP operations, adapter isolation tests and framework benchmarks.

## 0.4.0 (unreleased)

- Add persistent incremental SQLite FTS5 source index and BM25-ranked retrieval.
- Add bounded filesystem watching, index statistics, freshness and clearing.
- Add AST/heuristic symbol discovery and lexical references and related tests.
- Add cross-project snapshot search, CLI/MCP parity and indexing benchmarks.

## 0.3.0 (unreleased)

- Add controlled execution, task inspection, arguments, cancellation and history.
- Add runner discovery, focused verification and bounded CTRF/JUnit report parsing.
- Report mtime-based freshness, actionable failures and latest verification in context.
- Add concurrent project execution tests and execution benchmarks.

## 0.2.0 (unreleased)

- Resolve bounded, workspace-local Taskfile includes and namespaces without executing tasks.
- Explain capability mappings with source and inference evidence.
- Validate standalone MCP stdio and Ruff pre-commit behavior.
- Publish coverage, benchmark evidence and cross-platform validation.
- Prepare reproducible dependency locking and formatting enforcement.

Task execution is outside this stabilization milestone.
