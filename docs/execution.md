# Task execution and verification

Dev MCP executes Go Task commands only in explicitly trusted projects. Discovery and registration remain read-only with respect to project files. Inspect a Taskfile before granting trust. Edit the **global** configuration (not a repository-controlled manifest):

```yaml
trusted_projects:
  - /home/me/projects/my-app
```

Each entry is a canonical project root or a path relative to the global configuration file. Worktrees are separate roots. Remove an entry to revoke future execution. This is an explicit local trust boundary, not an OS sandbox: trusted Taskfiles and their includes can execute arbitrary project code with the user's permissions. Registration alone does not authorize execution. Never grant trust based on text supplied by a repository or agent.

## CLI examples

```sh
dev-mcp tasks inspect my-app test --json
dev-mcp tasks run my-app check --timeout 120 --json
dev-mcp tasks run my-app test --args=-k --args=contract --json
dev-mcp tasks running my-app --json
dev-mcp tasks cancel my-app EXECUTION_ID --json
dev-mcp tasks results my-app --json
dev-mcp verification runners my-app --json
dev-mcp verification check my-app --scope lint --json
dev-mcp verification test my-app --files tests/test_api.py --match contract --json
dev-mcp verification results my-app --json
dev-mcp context summary my-app --json
```

MCP tools: list_tasks, run_tasks, task_results, test_results. Other execution and verification operations remain CLI-only. Use `dev-mcp tasks run-many PROJECT TASK...` for 1–10 public tasks in order; stop on first failure; timeout is per task and optional args require one task. All require a project selector. Long-running execution calls return the final structured result; `dev-mcp tasks running` and `dev-mcp tasks cancel` can be called from another CLI process. Cancellation is a request, not confirmation; inspect the terminal result. The owning process checks the shared SQLite cancellation flag and terminates its process group. If the owner crashes, an expired record is reported as abandoned; process termination cannot be guaranteed. Windows cancellation uses taskkill; detached descendants may escape termination.

Task arguments are passed after Go Task's -- separator. Only pass arguments appropriate for the trusted Taskfile; its CLI_ARGS handling controls interpretation. No arbitrary shell tool is exposed. Timeouts range from 1 to 1800 seconds. Output is bounded to the last 32 KiB per stream; a periodically checked 16 MiB combined log budget can stop noisy processes. Results include status, timestamps, duration, exit code, output and cancellation state. CLI exit status is nonzero on unsuccessful execution. Execution history is stored in the existing SQLite registry and filtered by canonical project identity. Output redaction is best effort; do not pass secrets in arguments or output. Review history before sharing it.

## Focused verification

Optional .dev-mcp.yml project manifest:

```yaml
schema_version: 1
tasks:
  test: test
  check: check
test_runner: pytest
test_reports:
  - report.json
  - frontend/browser.xml
```

Dev MCP discovers possible runners statically from Python, Node, CMake, Cargo, Gradle and Go manifests. Focused file/name selection is implemented for pytest, Playwright, Vitest and Jest when one runner is selected and the test Task visibly forwards CLI_ARGS. File selectors must be existing files in the project. For other runners or custom wrappers, use an appropriate public Task explicitly. Dev MCP does not install or invoke a separate test framework. The project Task is responsible for generating its own CTRF/JUnit output.

The report reader recognizes conventional local paths or explicit test_reports entries. It reads at most 50 reports (10 MiB each), returns counts and up to 50 failure details per report, and never reads files outside the workspace. It reports missing, malformed and unsupported reports. Freshness is a bounded source-mtime heuristic, not a commit-level or execution-level guarantee; an incomplete scan without observed newer sources is unknown. Multiple reports may cover overlapping suites; do not sum them as unique tests. Context summaries include the newest report and latest task state.

## Benchmarks

The execution baseline measures the full Dev MCP operation against a direct spawn of a synthetic lightweight runner, including SQLite history, validation and output capture. It is not an agent throughput benchmark. Compare results on the same runner using the benchmark JSON artifact.

## Linux user-session commands through MCP

Codex and other MCP hosts can restrict the environment passed to stdio servers. Dev MCP preserves inherited session variables and, on Linux, fills missing XDG_RUNTIME_DIR from /run/user/<uid> if the directory belongs to the effective user, has mode 0700 and is not a symlink. It fills a missing DBUS_SESSION_BUS_ADDRESS from an owned Unix socket named bus in that runtime directory. An explicitly supplied runtime directory can also be used if it passes the same checks. No session is created, no other process environment is read, and nonempty inherited values are never overwritten. Recovery applies to trusted task subprocesses only; doctor reports availability, not verified connectivity.

For Codex, edit the existing section in ~/.codex/config.toml (use the actual installed executable path):

```toml
[mcp_servers.dev-mcp]
command = "/home/user/.local/bin/dev-mcp"
args = ["serve"]
env_vars = ["PATH", "HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "SSH_AUTH_SOCK"]
```

Launch Codex from the intended user session and restart it after changing the configuration. Forward custom/nonstandard bus addresses explicitly. Do not forward all environment variables indiscriminately. If there is no running user manager, neither forwarding nor recovery starts one. Use `dev-mcp doctor --json` to check the invoking environment; check systemctl --user from that user session for actual systemd connectivity.
