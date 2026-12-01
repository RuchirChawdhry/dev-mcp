# Technology adapters

Dev MCP v0.5 adds read-only framework inspection behind shared Pydantic contracts. Every operation receives an explicit project selector. The CLI and MCP use the same service methods. Framework packages do not have to be installed in the Dev MCP environment.

## Commands and tools

| CLI | MCP |
| --- | --- |
| dev-mcp project adapters PROJECT | list_adapters |
| dev-mcp python modules PROJECT | list_modules |
| dev-mcp python imports PROJECT | list_imports |
| dev-mcp api entrypoints PROJECT | discover_entrypoints |
| dev-mcp api endpoints PROJECT | list_endpoints |
| dev-mcp api endpoint PROJECT METHOD PATH | inspect_endpoint |
| dev-mcp api contract PROJECT | inspect_openapi |
| dev-mcp api consumers PROJECT PATH | find_endpoint_consumers |
| dev-mcp ui components PROJECT | list_components |
| dev-mcp ui usage PROJECT COMPONENT | find_component_usage |
| dev-mcp ui pages PROJECT | list_pages |
| dev-mcp database discover PROJECT | discover_databases |
| dev-mcp database schema PROJECT | database_schema |
| dev-mcp database status PROJECT | database_status |
| dev-mcp environment dependencies PROJECT | dependency_status |
| dev-mcp environment services PROJECT | service_status |

Examples:

```sh
dev-mcp project adapters ./ --json
dev-mcp python imports ./ --module app.main --json
dev-mcp api endpoints ./ --json
dev-mcp api endpoint ./ GET '/api/items/{id}' --json
dev-mcp api contract ./ --json
dev-mcp ui components ./ --category ui --json
dev-mcp ui usage ./ Button --json
dev-mcp ui pages ./ --json
dev-mcp database schema ./ --table items --json
dev-mcp database status ./ --integrity quick --json
dev-mcp environment dependencies ./ --json
dev-mcp environment services ./ --probe --json
```

## Configuration

Optional project .dev-mcp.yml fields:

```yaml
schema_version: 1
openapi_path: frontend/openapi.json
generated_types_path: frontend/src/lib/generated/api.d.ts
database_paths:
  - data/app.sqlite3
services:
  api:
    host: 127.0.0.1
    port: 8000
  frontend:
    port: 5173
```

Without overrides, the adapters inspect recognized project conventions. Source enumeration reuses the bounded index scanner and exclusion rules. Paths must resolve within the project. Framework inspections read source without importing the application or running Node or Task.

## Python and FastAPI

Python AST inspection identifies module/package paths and import declarations. Imports are classified as local using project module roots, not a complete Python import resolver. FastAPI inspection finds literal top-level FastAPI/APIRouter declarations, decorators and statically resolvable include_router calls with literal prefixes. Dynamic registration, factory-local applications and arbitrary variable expressions are not resolved. Unmounted routers are marked as such.

OpenAPI inspection uses an existing JSON artifact (including the Copier template's frontend/openapi.json). It compares saved operations to static mounted routes and checks path presence in generated TypeScript declarations. Endpoint details include bounded saved operation/schema information, where available. This is not live runtime OpenAPI, a complete generated-type comparison or proof of contract freshness. To regenerate or check the contract, use the project's trusted Task through the existing execution interface. Endpoint consumers are literal path-prefix candidates, not resolved HTTP calls.

## Svelte

Inspect components, categories, Svelte 5 $props bindings and legacy export let declarations. Direct relative and $lib imports plus conventional barrel imports provide usage candidates. Literal navigation objects with id/label/route/component fields and conventional page files provide page discovery. This is heuristic, not a Svelte/TypeScript compiler pass. Complex types, dynamic imports and dynamic navigation may be missed.

## SQLite

Discover explicit workspace database paths, literal Python settings defaults and conventional database files. No environment secrets or .env files are loaded. Inspect existing databases via SQLite mode=ro, query_only and trusted_schema=OFF. Schema inspection returns metadata rather than application rows. Size, WAL size and page statistics are available; quick/full integrity checks are opt-in and bounded by a progress deadline. Database inspection requires an explicit path if several existing candidates are found. Read-only mode is not a secure sandbox for hostile database files and SQLite may require WAL shared-memory sidecars; inspect trusted local databases.

## Environment

Read pyproject.toml and uv.lock, target .venv distribution metadata, package.json, pnpm lock importers and local node_modules package metadata. Compare declared, installed and locked versions; environment markers are not evaluated against Dev MCP's interpreter. No dependency installation, registry calls or lock resolution occurs. Unsupported package managers, custom Python environments and out-of-workspace Node links may produce incomplete results. Direct URL requirements are omitted.

Inspect configured loopback ports or infer ports from literal Vite and Caddy configuration. psutil reports listening processes, PID, memory, uptime and workspace ownership where permitted. Optional TCP probes connect only to fixed numeric loopback addresses. Listener status is not proof of HTTP readiness; no application requests are sent.

## Benchmarks

```sh
uv run --locked pytest tests/test_adapter_benchmarks.py --benchmark-json=benchmarks.json
```

Synthetic fixtures measure discovery of 100 FastAPI routes and 100 Svelte components. CI publishes benchmark and coverage artifacts. These are component measurements, not end-to-end agent throughput.
