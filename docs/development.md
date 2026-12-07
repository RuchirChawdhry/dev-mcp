# Development lifecycle

Install Go Task, uv, Git, Go, Node/npm and PowerShell 7 first. Commands below run from the root Taskfile, with static includes in taskfiles/. No new MCP tools.

| Task | Purpose |
| --- | --- |
| task setup | Sync locked Python/Go/JS dependencies; install PSScriptAnalyzer if absent |
| task build | Build Go binary under build/ and Python packages under dist/ |
| task build:go | Build the native indexer only |
| task build:python | Build Python distribution only |
| task lint | Ruff, Go vet, JS syntax, PowerShell analyzer errors |
| task format | Format Python and Go; JS and PowerShell have check tasks but no autoformatter dependency |
| task check | All lint checks, lock and intent-comment verification, Go formatting |
| task test | Native Go tests, real worker integration suite, remaining Python tests |
| task test:core | Core Python tests and report.json |
| task test:workers | Check/build Go, install JS/PSSA, then integration tests |
| task test:integration | Test built native indexer and installed worker libraries; index-service-report.json |
| task benchmark | Python benchmarks (benchmarks.json) |
| task python:coverage | Collect Python coverage; real worker tests may skip without integration environment |
| task install | Explicitly install the current CLI via uv and its worker runtime |
| task service:install | Install and enable the current user's Linux systemd service |
| task service:start / stop / restart | Control only the installed user service |
| task service:status | Return the installed CLI's JSON service heartbeat, files, projects and queue counts |
| task service:uninstall | Remove the managed service; retain indexed data |
| task clean | Remove repository-generated build and report artifacts; retain dependencies and indexed data |

Run task setup once before task check or task build. CI invokes task test:core and task test:workers separately so test modules are not duplicated; the shared Python composite still performs its standard setup/lint/help smoke test. The benchmark and coverage workflows use the same task definitions, while the paired Go benchmark keeps explicit baseline and candidate builds. Service operations call the installed dev-mcp executable and are never dependencies of build, check or test. They are Linux-specific except status, which uses the portable CLI status command. Status describes the Dev MCP database heartbeat, not systemctl's unit status. For systemd diagnostics use systemctl --user status dev-mcp-index.service.

Use task --list to discover names and descriptions. All includes are local static paths so Dev MCP's list_tasks tool can discover them without evaluating commands.
