# Configuration

Global config uses the platform user configuration directory (platformdirs), under dev-mcp/config.yml. Override with DEV_MCP_CONFIG. The registry is stored in the platform data directory under dev-mcp/registry.sqlite3; override with DEV_MCP_REGISTRY or registry_path in YAML. Relative global paths resolve relative to the configuration file.

```yaml
schema_version: 1
workspaces:
  - /home/me/projects
max_depth: 4
max_projects: 200
```

Add a workspace via `dev-mcp config add-workspace /home/me/projects`. ruamel.yaml preserves existing comments when editing. Pydantic rejects unknown or invalid fields. Concurrent configuration writes are not coordinated in v0.1; make config changes from one process at a time.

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

Project capabilities are inferred from recognized manifests and literal Taskfile declarations. Explicit task mappings only resolve to discovered non-internal tasks. Included or dynamically generated tasks are reported but not expanded. Do not store credentials in configuration. Paths and project metadata may appear in tool output.
