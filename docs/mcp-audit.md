# MCP surface audit — v0.9.0

The intended user of Dev MCP is the agent. The CLI is the complete machine-readable interface; MCP is a convenience adapter for frequent development operations, not a requirement for using the core. Every MCP operation must have a CLI equivalent. The inverse is not required. Assess value by agent time, token consumption, exploratory calls and errors; the recommendations below are qualitative, not measured per-tool productivity gains.

All 71 existing tools are reviewed below. 64 are recommended for retention and seven for CLI-only operation. This release does not remove existing tools: the seven candidates require a deliberate API change after review. No new MCP tools are introduced by client configuration.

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
