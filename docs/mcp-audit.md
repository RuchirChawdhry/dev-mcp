# MCP surface audit — v0.9.0

The intended user of Dev MCP is the agent. The CLI is the complete machine-readable interface; MCP is a convenience adapter for frequent development operations, not a requirement for using the core. Every MCP operation must have a CLI equivalent. The inverse is not required. Assess value by agent time, token consumption, exploratory calls and errors; the recommendations below are qualitative, not measured per-tool productivity gains.

Historical audit of the original 71 tools follows. Its preliminary recommendations are superseded by the user's explicit 28-tool selection below. Removed MCP registrations remain available through their existing CLI commands. Five existing operations are renamed and list_checkpoints is new; run_tasks adds batch execution.

| Area | Recommendation | Tools | Reason |
| --- | --- | --- | --- |
| Project discovery | retain | `discover_projects`, `list_projects`, `project_context`, `project_capabilities`, `project_structure` | Find the correct project and reduce exploratory reads; discovery is read-only by default. |
| Registry administration | cli-only candidate | `register_project`, `unregister_project`, `add_workspace` | Persistent administrative changes are infrequent; use CLI. Retiring registration also requires removing the MCP discover_projects register option. |
| Task execution | retain | `list_tasks`, `inspect_task`, `run_task`, `running_tasks`, `cancel_task`, `task_results` | Structured discover/execute/observe loop and cross-client cancellation in trusted projects. |
| Verification | retain | `discover_test_runners`, `run_checks`, `run_tests`, `test_results` | Focused tests and concise structured results save exploratory commands. |
| Git and diagnostics | retain | `git_status`, `doctor`, `context_summary` | Current state, server environment diagnostics, compact project summary. |
| Index operations | retain | `index_refresh`, `index_stats` | Agents need freshness control and index status when investigating code. |
| Index maintenance | cli-only candidate | `index_clear`, `index_watch` | Destructive cache reset and long-lived foreground monitoring belong in CLI; normal search refreshes the index. |
| Code search | retain | `search_code`, `search_across_projects`, `search_symbols`, `find_references`, `find_related_tests` | Core retrieval and evidence; ranked and bounded. |
| Technology discovery | retain | `list_adapters`, `list_modules`, `list_imports` | Capability routing and static Python structure. |
| API intelligence | retain | `discover_entrypoints`, `list_endpoints`, `inspect_endpoint`, `inspect_openapi`, `find_endpoint_consumers` | Reduce contract exploration and correlate backend/frontend changes. |
| UI intelligence | retain | `list_components`, `find_component_usage`, `list_pages` | Locate actual components and page structure. |
| Database and runtime | retain | `discover_databases`, `database_schema`, `database_status`, `dependency_status`, `service_status` | Structured schema, dependencies and service state; not generic shell access. |
| Forge | retain | `recent_runs`, `failing_runs`, `list_issues` | Frequently needed concise CI/issue state across GitHub/Gitea. |
| Copier inspection | retain | `template_origin`, `template_answers`, `template_features`, `template_status`, `template_compare`, `template_dependencies`, `template_docs`, `template_doctor` | Template provenance and compatibility directly support agent edits. |
| Copier planning | retain | `plan_generation`, `plan_update` | Review-only native command plans, prevent destructive recopy. |
| Context | retain | `agent_instructions`, `agent_docs`, `agent_tools`, `agent_context` | Discover applicable rules and compact capability-aware context. |
| Session checkpoints | retain | `agent_snapshot`, `agent_restore`, `agent_clear_snapshot` | Explicit task notes and restoration; clearing session-specific notes is part of the workflow. |
| Client infrastructure | cli-only candidate | `agent_hook_config`, `agent_doctor` | Configuration generation and client installation diagnostics are administrative; retain general doctor in MCP. |
| Package discovery | retain | `search_packages`, `package_dependencies`, `package_documentation` | Avoid reinventing libraries and discover relevant reference metadata. |

## Candidates' CLI equivalents

| Tool | CLI |
| --- | --- |
| register_project | `dev-mcp projects register` |
| unregister_project | `dev-mcp projects unregister` |
| add_workspace | `dev-mcp config add-workspace` |
| index_clear | `dev-mcp index clear` |
| index_watch | `dev-mcp index watch` |
| agent_hook_config | `dev-mcp agent hook-config` |
| agent_doctor | `dev-mcp agent doctor` |

Review actual usage and benchmark representative agent workflows before further pruning or adding tools. Do not replace useful specialized tools with generic shell execution or expand the MCP inventory to mirror administrative CLI commands.

## Approved v0.9 MCP surface (authoritative)

Exactly 28 tools. No legacy aliases or administrative tools.

| MCP tool | CLI equivalent (prefix `dev-mcp`) |
| --- | --- |
| `list_projects` | `projects list` |
| `project_context` | `project context` |
| `list_tasks` | `tasks list` |
| `run_tasks` | `tasks run-many` |
| `task_results` | `tasks results` |
| `compact_context` | `context summary` |
| `test_results` | `verification results` |
| `search_code` | `search code` |
| `search_symbols` | `search symbols` |
| `find_references` | `search references` |
| `list_modules` | `python modules` |
| `list_imports` | `python imports` |
| `list_api_endpoints` | `api endpoints` |
| `find_endpoint_consumers` | `api consumers` |
| `list_components` | `ui components` |
| `find_component_usage` | `ui usage` |
| `list_pages` | `ui pages` |
| `database_schema` | `database schema` |
| `database_status` | `database status` |
| `recent_runs` | `forge runs` |
| `failing_runs` | `forge failures` |
| `list_issues` | `forge issues` |
| `agent_instructions` | `agent instructions` |
| `agent_docs` | `agent docs` |
| `list_checkpoints` | `agent checkpoints` |
| `search_packages` | `packages search` |
| `package_deps` | `packages dependencies` |
| `search_package_docs` | `packages documentation` |

Every other operation is CLI-only. Use `dev-mcp --help` for discovery. `run_tasks` accepts 1–10 public Task names, executes in order and stops at first failure. Timeout is per task; optional args require one task. `list_checkpoints` returns project-scoped nonexpired metadata, not conversation transcripts or checkpoint bodies. Restore/save/clear remain CLI-only.
