# CLI and MCP operations

Every inspection operation returns a typed response. Pass --json for machine-readable CLI output; CLI errors produce a nonzero exit code.

| CLI | MCP |
| --- | --- |
| dev-mcp discover [path] | CLI-only |
| dev-mcp projects list | list_projects |
| dev-mcp projects register PATH | CLI-only |
| dev-mcp projects unregister PROJECT | CLI-only |
| dev-mcp config add-workspace PATH | CLI-only |
| dev-mcp project context [PROJECT] | project_context |
| dev-mcp project capabilities [PROJECT] | CLI-only |
| dev-mcp project structure [PROJECT] | CLI-only |
| dev-mcp tasks list [PROJECT] | list_tasks |
| dev-mcp git status [PROJECT] | CLI-only |
| dev-mcp doctor | CLI-only |
| dev-mcp context summary [PROJECT] | compact_context |

PROJECT is a registered ID, unique registered name or explicit path. Use ./relative for an explicit relative path. Discovery accepts --max-depth and --register. Structure accepts --max-depth and --limit. Registry changes are explicit. Discovery without a path scans configured workspace roots or the current directory.

After agent compaction, recover the project ID and call context_summary. This contains stable project context and a compact live Git status summary, not previous conversation history. See README for stdio configuration.

See [approved MCP inventory](mcp-audit.md#approved-v09-mcp-surface-authoritative) for the exact 28 tools and CLI equivalents. See [execution](execution.md), [indexing](indexing.md), [adapters](adapters.md), [Copier](copier.md), [agent integration](agent.md), and [packages](packages.md) for the complete CLI capabilities.

## CLI-only client administration

`dev-mcp install CLIENT`, `dev-mcp uninstall CLIENT`, `dev-mcp client status CLIENT`, `dev-mcp client verify CLIENT`. See [client installation](client-installation.md).

## Continuous service (CLI-only)

See [background service](background-service.md): `dev-mcp service setup`, `install`, `run`, `status`, `control`, `analysis`, `knip`, `retry`.
