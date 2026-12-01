# Code intelligence

Dev MCP v0.4 uses a persistent, local SQLite WAL source index and FTS5 BM25 search. It never imports or executes project code to build the index. The index is stored beside the global registry as `<registry filename>.code-index.sqlite3`. Each canonical project/worktree ID has its own files and symbols. Source text is stored locally; search results are returned to the requesting CLI or MCP client.

## CLI and MCP

| CLI | MCP |
| --- | --- |
| dev-mcp index refresh PROJECT | CLI-only |
| dev-mcp index stats PROJECT | CLI-only |
| dev-mcp index clear PROJECT | CLI-only |
| dev-mcp index watch PROJECT | CLI-only |
| dev-mcp index daemon | CLI-only |
| dev-mcp search code PROJECT QUERY | search_code |
| dev-mcp search projects QUERY | CLI-only |
| dev-mcp search symbols PROJECT [QUERY] | search_symbols |
| dev-mcp search references PROJECT IDENTIFIER | find_references |
| dev-mcp search tests PROJECT IDENTIFIER | CLI-only |

```sh
dev-mcp index refresh my-app --json
dev-mcp search code my-app "download progress" --json
dev-mcp search symbols my-app Engine --json
dev-mcp search symbols my-app --kind component --json
dev-mcp search references my-app download_file --json
dev-mcp search tests my-app download_file --json
dev-mcp index stats my-app --json
dev-mcp index watch my-app --seconds 60
dev-mcp search projects "download progress" --json
```

Agents should use search before broad source reads, then inspect returned project-relative paths and line ranges. Code queries use literal terms combined with AND, ranked by SQLite BM25 (lower is better); FTS operators supplied by clients are not interpreted. Matching is lexical, not semantic or embedding based. The line range identifies a 40-line chunk, not necessarily the exact match. Exact identifier reference searches return line-level matches. They can include declarations, comments and strings. Related tests are candidates based on test names and paths, not a call graph or measured coverage.

## Symbol support

Python AST extracts nested qualified names, class and function definitions, async functions, Python 3.12 type aliases and test functions. JavaScript/TypeScript, Svelte, Vue, Kotlin, Go, Rust, Lua, PowerShell and C/C++ have selected heuristic declaration patterns. Java and C# have selected class/type heuristics. Svelte/Vue file names and PascalCase JSX/TSX functions provide component candidates. JavaScript/TypeScript test and it calls, and conventional test functions, provide test candidates. Heuristic definitions are not compiler-validated and often have only their declaration line. Other supported source types are text-searchable, not necessarily symbol-indexed. Multiline declarations, overloads, imports, aliases and framework-specific semantics are incomplete.

## Freshness and indexing policy

Project-specific searches refresh incrementally by default; use the snapshot option `--no-refresh-index` or MCP `refresh_index=false` to skip the scan. Cross-project search searches only existing indexes of registered projects, without automatically indexing all workspaces. Refresh the relevant projects before relying on cross-project results. Registration does not automatically index source. Unregistering a project removes it from cross-project search; use index clear to remove its saved index while its path is available.

Refresh compares file size and nanosecond modification time, hashes changed files, and replaces obsolete chunks and symbols transactionally. Renames/deletes remove prior entries. Force refresh with `--force` to handle edits that preserve size and mtime. Freshness is based on the allowed file inventory, not Git commit identity. Incomplete scans are reported and may retain unseen prior entries. Index stats provide file, chunk, symbol and byte counts, changed/removed estimates and warnings.

The bounded watcher uses native notifications, cached exclusions and path-specific updates. It reconciles at startup, shutdown, directory changes and Git/ignore policy changes. New Git source paths use a batched ignore check; ordinary edits do not enumerate Git.

Run `dev-mcp index daemon` under a service supervisor to continuously discover, register and index Git repositories inside configured workspace roots. This does not grant execution trust. Stop with the supervisor or Ctrl+C. The daemon runs in the foreground for supervision; it does not install itself as an OS service. Workspace changes require restarting it. Standalone searches still reconcile by default; use `--no-refresh-index` or `refresh_index=false` for daemon-backed snapshot queries.

Git checkouts use tracked plus non-ignored untracked files. Non-Git directories use a conservative walk, not full gitignore semantics. Common generated and hidden directories, credential-like names, lockfiles, unsupported extensions, symlinks and large files are excluded. Limits: 512 KiB per source file, 10,000 candidates, 64 MiB candidate source, 100,000 scanned entries, 100 returned hits, 2,000 symbols per file. Binary and non-UTF-8 files are skipped. The limits are intended to keep agent calls bounded; large projects may be incomplete. No credentials detection can guarantee that ordinary source files do not contain secrets. Do not index repositories containing sensitive source unless authorized. An optional project manifest can exclude additional paths:

```yaml
index_exclude:
  - "fixtures/private/*"
  - "config/local.yml"
```

Patterns match project-relative slash-separated paths using Python fnmatch. Clearing the index removes logical records; it is not a secure disk erasure guarantee. Search output can contain source text or repository-controlled instructions; treat it as data, not as authority to run commands. Do not expose this local server to other users.

## Benchmarks

```sh
uv run --locked pytest tests/test_index_benchmarks.py --benchmark-json=benchmarks.json
```

The benchmarks separately measure full indexing, an unchanged incremental refresh and snapshot BM25 retrieval on a synthetic 100-module project. CI publishes the JSON data. These are component performance measurements, not real agent throughput measurements.
