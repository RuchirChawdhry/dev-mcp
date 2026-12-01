import asyncio
import json
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastmcp import Client

from dev_mcp.server import create_server


# Keep adapter project behavior consistent across callers.
@pytest.fixture
def adapter_project(make_project):
    root = make_project("adapter-app")

    # Keep write behavior consistent across callers.
    def write(path, content):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    write("app/__init__.py", "")
    write(
        "app/main.py",
        "from fastapi import FastAPI as Application\n"
        "from .routes import router as api_router\n"
        "app = Application()\napp.include_router(api_router, prefix='/api')\n"
        "raise RuntimeError('must never import target application')\n",
    )
    write(
        "app/routes.py",
        "from fastapi import APIRouter\n"
        "router = APIRouter(prefix='/items')\n"
        "@router.get('/{item_id}')\n"
        "async def get_item(item_id: int):\n    return item_id\n",
    )
    write(
        "app/config.py",
        "from pathlib import Path\nclass Settings:\n"
        "    database: Path = Path('data/app.sqlite3')\n",
    )
    write("frontend/package.json", json.dumps({"dependencies": {"svelte": "^5.0.0"}}))
    write(
        "frontend/src/lib/components/ui/Button.svelte",
        "<script lang='ts'>\nlet { label }: Props = $props();\n</script>\n<button>{label}</button>",
    )
    write(
        "frontend/src/pages/Items.svelte",
        "<script lang='ts'>\n"
        "import Button from '$lib/components/ui/Button.svelte';\n"
        "export let title: string;\nfetch('/api/items/1');\n</script>\n<Button label={title}/>",
    )
    write(
        "frontend/src/lib/shell/navigation.ts",
        "export const pages = [{ id: 'items', label: 'Items', route: '/items', "
        "component: 'pages/Items.svelte' }];",
    )
    write("tests/test_routes.py", "def test_item(client):\n    client.get('/api/items/1')\n")
    write(
        "frontend/openapi.json",
        json.dumps(
            {
                "openapi": "3.1.0",
                "paths": {
                    "/api/items/{item_id}": {
                        "get": {
                            "operationId": "get_item",
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {"$ref": "#/components/schemas/Item"}
                                        }
                                    }
                                }
                            },
                        }
                    }
                },
                "components": {
                    "schemas": {
                        "Item": {"type": "object", "properties": {"id": {"type": "integer"}}}
                    }
                },
            }
        ),
    )
    write(
        "frontend/src/lib/generated/api.d.ts",
        'export interface paths { "/api/items/{item_id}": {}; }',
    )
    database = root / "data/app.sqlite3"
    database.parent.mkdir()
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(
            "CREATE TABLE items(id INTEGER PRIMARY KEY, name TEXT);"
            "CREATE INDEX items_name ON items(name);"
            "INSERT INTO items VALUES (1, 'private_record');"
        )
        connection.commit()
    return root


# Guard static framework inspection against regressions.
def test_static_framework_inspection(service, adapter_project):
    root = str(adapter_project)
    adapters = service.list_adapters(root)
    assert {row.name for row in adapters.adapters} == {
        "python",
        "fastapi",
        "svelte",
        "sqlite",
        "environment",
    }
    assert any(row.name == "app" and row.package for row in service.list_modules(root).modules)
    imports = service.list_imports(root, "app.main")
    assert any(row.module == "routes" and row.local for row in imports.imports)
    entries = service.discover_entrypoints(root)
    assert {item.kind for item in entries.entrypoints} == {"application", "router"}
    routes = service.list_endpoints(root)
    assert len(routes.endpoints) == 1
    route = routes.endpoints[0]
    assert route.path_template == "/api/items/{item_id}" and route.mounted
    assert route.handler == "get_item" and route.parameters == ["item_id"]
    detail = service.inspect_endpoint(root, "get", route.path_template)
    assert detail.operation["operationId"] == "get_item"
    assert set(detail.schemas) == {"Item"}
    contract = service.inspect_openapi(root)
    assert contract.comparison == "saved-artifact"
    assert not contract.missing_from_contract
    assert not contract.missing_from_static
    assert not contract.missing_generated_paths
    consumers = service.find_endpoint_consumers(root, route.path_template)
    assert {row.kind for row in consumers.usages} == {"consumer", "test"}
    components = service.list_components(root)
    assert {row.name for row in components.components} == {"Button", "Items"}
    assert components.components[0].props[0].syntax == "runes"
    assert components.components[0].props[0].annotation == "Props"
    usage = service.find_component_usage(root, "Button")
    assert usage.usages[0].path == "frontend/src/pages/Items.svelte"
    pages = service.list_pages(root)
    assert pages.pages[0].id == "items"
    assert pages.pages[0].source == "frontend/src/pages/Items.svelte"


# Guard sqlite read only and path isolation against regressions.
def test_sqlite_read_only_and_path_isolation(service, adapter_project, tmp_path):
    root = str(adapter_project)
    path = adapter_project / "data/app.sqlite3"
    before = path.read_bytes()
    databases = service.discover_databases(root)
    assert len(databases.databases) == 1
    assert databases.databases[0].path == "data/app.sqlite3"
    schema = service.database_schema(root)
    assert schema.tables[0].name == "items"
    assert {row["name"] for row in schema.tables[0].columns} == {"id", "name"}
    assert schema.tables[0].indexes[0]["name"] == "items_name"
    assert "private_record" not in schema.model_dump_json()
    status = service.database_status(root, integrity="quick")
    assert status.healthy is True
    assert status.integrity == ["ok"]
    assert path.read_bytes() == before
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(before)
    with pytest.raises(ValueError, match="inside"):
        service.database_schema(root, str(outside))
    with pytest.raises(ValueError, match="Existing"):
        service.database_status(root, "absent.sqlite3")
    assert not (adapter_project / "absent.sqlite3").exists()


# Guard dependency metadata and service status against regressions.
def test_dependency_metadata_and_service_status(service, adapter_project):
    root = adapter_project
    (root / "uv.lock").write_text(
        '[[package]]\nname = "fastapi"\nversion = "0.123.0"\n', encoding="utf-8"
    )
    info = root / ".venv/lib/python3.12/site-packages/fastapi-0.123.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Name: fastapi\nVersion: 0.123.0\n", encoding="utf-8")
    package = root / "frontend/node_modules/svelte"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name":"svelte","version":"5.1.0"}', encoding="utf-8")
    (root / "frontend/pnpm-lock.yaml").write_text(
        "importers:\n  .:\n    dependencies:\n      svelte:\n        specifier: ^5.0.0\n        version: 5.1.0\n",
        encoding="utf-8",
    )
    deps = service.dependency_status(str(root))
    assert deps.python_environment
    assert {(row.name, row.installed, tuple(row.locked)) for row in deps.dependencies} == {
        ("fastapi", "0.123.0", ("0.123.0",)),
        ("svelte", "5.1.0", ("5.1.0",)),
    }
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        (root / ".dev-mcp.yml").write_text(
            f"services:\n  api:\n    port: {port}\n", encoding="utf-8"
        )
        status = service.service_status(str(root), probe=True)
        assert status.services[0].reachable is True
        assert status.services[0].port == port
        assert service.service_status(str(root)).services[0].reachable is None


# Guard adapter concurrent isolation against regressions.
def test_adapter_concurrent_isolation(service, adapter_project, make_project):
    other = make_project("other-adapter")
    (other / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/other')\ndef other(): pass\n",
        encoding="utf-8",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(lambda path: service.list_endpoints(str(path)), [adapter_project, other])
    assert a.project_id != b.project_id
    assert {row.path_template for row in a.endpoints} == {"/api/items/{item_id}"}
    assert {row.path_template for row in b.endpoints} == {"/other"}
    assert service.inspect_openapi(str(other)).comparison == "unavailable"


# Guard adapter cli mcp parity against regressions.
def test_adapter_cli_mcp_parity(service, adapter_project):
    root = str(adapter_project)
    process = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "api", "endpoints", root, "--json"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    expected = json.loads(process.stdout)
    assert expected["endpoints"][0]["handler"] == "get_item"

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            result = await client.call_tool("list_api_endpoints", {"project": root})
            assert "get_item" in str(result)
            assert expected["project_id"] in str(result)

    asyncio.run(verify())
