# Configuration

Global config uses the platform user configuration directory (platformdirs), under dev-mcp/config.yml. Override with DEV_MCP_CONFIG. The registry is stored in the platform data directory under dev-mcp/registry.sqlite3; override with DEV_MCP_REGISTRY or registry_path in YAML. Relative global paths resolve relative to the configuration file.

```yaml
schema_version: 1
workspaces:
  - /home/me/projects
max_depth: 4
max_projects: 200
```

Add a workspace via `dev-mcp config add-workspace /home/me/projects`. ruamel.yaml preserves existing comments when editing. Pydantic rejects unknown or invalid fields. Concurrent configuration writes are not coordinated; make config changes from one process at a time.

Optional project manifest .dev-mcp.yml:

```yaml
schema_version: 1
name: my-app
stacks:
  - fastapi
  - svelte
tasks:
  verify: check
  doctor: doctor:json
documentation:
  - https://taskfile.dev/docs/guide
  - http://git.local/api/swagger
```

Task discovery follows bounded local includes, namespaces, aliases and flattened includes without evaluating templates or executing tasks. Optional missing includes are ignored; cycles, ambiguous conflicts, remote includes and paths outside the workspace are reported. Capability mappings prefer exact task names, recognized synonyms and aliases, then unique namespaced matches; explicit configuration overrides these. The evidence field identifies the selected task, source and reason. Ambiguous matches are not selected. Dynamic declarations are not expanded. Do not store credentials in configuration. Paths and project metadata may appear in tool output.

Execution requires an explicit global trusted_projects entry. Project test_runner and test_reports fields are optional. See [execution](execution.md).

Project index_exclude patterns can exclude additional source paths from the local code index. See [code intelligence](indexing.md) for defaults, limits, and privacy considerations.

Optional framework adapter fields: openapi_path, generated_types_path, database_paths and services. See [technology adapters](adapters.md).

Optional forge_provider and forge_remote select the forge for a project. See [forge intelligence](forge.md).

Optional copier_template selects a local template checkout; copier_answers_file selects a workspace-relative answers file. See [Copier intelligence](copier.md).

Agent hook configuration is printed for review; Dev MCP never automatically edits Codex or Claude Code settings. See [agent integration](agent.md).

Package discovery accepts an explicit ecosystem or infers one from an unambiguous project. It reuses installed managers and configured sources. See [package discovery](packages.md).
