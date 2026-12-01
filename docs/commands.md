# CLI and MCP operations

Every inspection operation returns a typed response. Pass --json for machine-readable CLI output; CLI errors produce a nonzero exit code.

| CLI | MCP |
| --- | --- |
| dev-mcp discover [path] | discover_projects |
| dev-mcp projects list | list_projects |
| dev-mcp projects register PATH | register_project |
| dev-mcp projects unregister PROJECT | unregister_project |
| dev-mcp config add-workspace PATH | add_workspace |
| dev-mcp project context [PROJECT] | project_context |
| dev-mcp project capabilities [PROJECT] | project_capabilities |
| dev-mcp project structure [PROJECT] | project_structure |
| dev-mcp tasks list [PROJECT] | list_tasks |
| dev-mcp git status [PROJECT] | git_status |
| dev-mcp doctor | doctor |
| dev-mcp context summary [PROJECT] | context_summary |

PROJECT is a registered ID, unique registered name or explicit path. Use ./relative for an explicit relative path. Discovery accepts --max-depth and --register. Structure accepts --max-depth and --limit. Registry changes are explicit. Discovery without a path scans configured workspace roots or the current directory.

After agent compaction, recover the project ID and call context_summary. This contains stable project context and a compact live Git status summary, not previous conversation history. See README for stdio configuration.

See [execution and verification](execution.md) for the nine additional CLI/MCP operations, trust configuration, examples and limitations.

See [code intelligence](indexing.md) for nine additional CLI/MCP operations for indexing and retrieval.

See [technology adapters](adapters.md) for sixteen additional CLI/MCP operations and examples.

See [forge intelligence](forge.md) for recent runs, failures and issues.

See [Copier intelligence](copier.md) for ten additional CLI/MCP operations.

See [agent integration](agent.md) for nine CLI/MCP operations and the CLI-only hook runner.

See [package discovery](packages.md) for three additional CLI/MCP operations.

## CLI-only client administration

`dev-mcp install CLIENT`, `dev-mcp uninstall CLIENT`, `dev-mcp client status CLIENT`, `dev-mcp client verify CLIENT`. See [client installation](client-installation.md).
