"""FastAPI static inspection; never imports the target application."""

import ast
import json

from ..adapter_models import (
    AdapterCapability,
    ContractOperation,
    Endpoint,
    EndpointDetail,
    EndpointInventory,
    Entrypoint,
    EntrypointInventory,
    OpenAPIResult,
    Usage,
    UsageInventory,
)
from ..config import load_project
from ..models import Project
from ..symbols import is_test_path
from .common import (
    MAX_ITEMS,
    call_name,
    json_document,
    literal,
    local_path,
    python_trees,
    read_document,
    sources,
)
from .python import module_name

METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace", "websocket"}


class FastAPIAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        if "fastapi" not in project.stacks:
            return None
        return AdapterCapability(
            name="fastapi",
            operations=[
                "discover_entrypoints",
                "list_endpoints",
                "inspect_endpoint",
                "inspect_openapi",
                "find_endpoint_consumers",
            ],
            evidence=["FastAPI dependency"],
        )


# Keep keyword behavior consistent across callers.
def keyword(call, name, default=None):
    node = next((item.value for item in call.keywords if item.arg == name), None)
    return literal(node) if node is not None else default


# Keep declarations behavior consistent across callers.
def declarations(trees):
    rows = {}
    for path, tree in trees.items():
        module = module_name(path)[0]
        aliases = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module == "fastapi":
                aliases.update({item.asname or item.name: item.name for item in node.names})
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            else:
                continue
            if not isinstance(value, ast.Call):
                continue
            name = call_name(value.func)
            name = aliases.get(name, name)
            if name not in {"FastAPI", "APIRouter"}:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    prefix = keyword(value, "prefix", "")
                    rows[(module, target.id)] = Entrypoint(
                        path=path,
                        line=node.lineno,
                        module=module,
                        name=target.id,
                        kind="application" if name == "FastAPI" else "router",
                        prefix=prefix if isinstance(prefix, str) else "",
                    )
    return rows


# Discover entrypoints in a single reusable operation.
def discover_entrypoints(project: Project) -> EntrypointInventory:
    trees, warnings, truncated = python_trees(project)
    rows = list(declarations(trees).values())
    return EntrypointInventory(
        project_id=project.id,
        entrypoints=rows[:MAX_ITEMS],
        warnings=warnings,
        truncated=truncated or len(rows) > MAX_ITEMS,
    )


# Keep imported names behavior consistent across callers.
def imported_names(tree, module, is_package):
    mapping = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = module.split(".") if is_package else module.split(".")[:-1]
                if node.level > len(parts) + 1:
                    continue
                base = ".".join([*parts[: len(parts) - node.level + 1], *([base] if base else [])])
            for item in node.names:
                mapping[item.asname or item.name] = (base, item.name)
        elif isinstance(node, ast.Import):
            for item in node.names:
                if item.asname:
                    mapping[item.asname] = (item.name, "")
    return mapping


# Resolve name in a single reusable operation.
def resolve_name(node, module, aliases, declared):
    if isinstance(node, ast.Name):
        return aliases.get(node.id, (module, node.id))
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        base, name = aliases.get(node.value.id, (module, node.value.id))
        return (".".join(part for part in (base, name) if part), node.attr)
    return None


# Keep endpoint inventory behavior consistent across callers.
def endpoint_inventory(project: Project) -> EndpointInventory:
    trees, warnings, truncated = python_trees(project)
    declared = declarations(trees)
    edges = {}
    endpoints = []
    result = EndpointInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    for path, tree in trees.items():
        module, package = module_name(path)
        aliases = imported_names(tree, module, package)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "include_router"
                and node.args
            ):
                parent = resolve_name(node.func.value, module, aliases, declared)
                child = resolve_name(node.args[0], module, aliases, declared)
                prefix = keyword(node, "prefix", "")
                if parent in declared and child in declared and isinstance(prefix, str):
                    edges.setdefault(child, []).append((parent, prefix))
                else:
                    if len(result.warnings) < 30:
                        result.warnings.append(f"Unresolved include_router: {path}:{node.lineno}")
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                router = resolve_name(dec.func.value, module, aliases, declared)
                if router not in declared:
                    continue
                method = dec.func.attr
                if method not in METHODS and method != "api_route":
                    continue
                route = literal(dec.args[0]) if dec.args else keyword(dec, "path")
                methods = keyword(dec, "methods", []) if method == "api_route" else [method]
                if not isinstance(route, str) or not isinstance(methods, (list, tuple)):
                    if len(result.warnings) < 30:
                        result.warnings.append(f"Dynamic route omitted: {path}:{node.lineno}")
                    continue
                for verb in methods:
                    if isinstance(verb, str):
                        endpoints.append((router, route, verb.upper(), path, module, node))

    # Keep prefixes behavior consistent across callers.
    def prefixes(key, chain=()):
        if key in chain or len(chain) >= 16:
            return []
        row = declared[key]
        if row.kind == "application":
            return [row.prefix]
        values = []
        for parent, extra in edges.get(key, []):
            values.extend(prefix + extra + row.prefix for prefix in prefixes(parent, (*chain, key)))
            if len(values) >= 30:
                break
        return values[:30]

    for router, route, verb, path, module, node in endpoints:
        mounted = prefixes(router)
        for prefix in dict.fromkeys(mounted or [declared[router].prefix]):
            if len(result.endpoints) >= MAX_ITEMS:
                result.truncated = True
                return result
            result.endpoints.append(
                Endpoint(
                    method=verb,
                    path_template=prefix + route,
                    handler=node.name,
                    module=module,
                    path=path,
                    line=node.lineno,
                    mounted=bool(mounted),
                    router=router[1],
                    parameters=[
                        arg.arg
                        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                    ],
                )
            )
    result.endpoints.sort(key=lambda item: (item.path_template, item.method, item.path, item.line))
    result.warnings.append(
        "Static literal routes only; dynamic registration and factory-local apps may be omitted."
    )
    return result


# Load contract in a single reusable operation.
def load_contract(project: Project):
    config = load_project(project.root)
    choices = (
        [config.openapi_path]
        if config.openapi_path
        else [
            "openapi.json",
            "frontend/openapi.json",
            "docs/openapi.json",
            "frontend/src/lib/generated/openapi.json",
        ]
    )
    for value in choices:
        path = local_path(project, value)
        if path.is_file():
            data = json_document(project, value)
            if not isinstance(data.get("paths"), dict):
                raise ValueError("OpenAPI paths must be an object")
            return value, data
    return None, {}


# Inspect openapi in a single reusable operation.
def inspect_openapi(project: Project) -> OpenAPIResult:
    source, contract = load_contract(project)
    result = OpenAPIResult(project_id=project.id, source=source)
    if source is None:
        result.warnings.append(
            "No saved OpenAPI JSON; export in the project environment or configure openapi_path."
        )
        return result
    result.comparison = "saved-artifact"
    result.version = str(contract.get("openapi", "unknown"))
    for path, item in contract["paths"].items():
        if not isinstance(item, dict):
            continue
        for method, operation in item.items():
            if method in METHODS - {"websocket"} and isinstance(operation, dict):
                result.operations.append(
                    ContractOperation(
                        method=method.upper(), path=path, operation_id=operation.get("operationId")
                    )
                )
    static = endpoint_inventory(project)
    declared = {
        f"{row.method} {row.path_template}"
        for row in static.endpoints
        if row.mounted and row.method != "WEBSOCKET"
    }
    actual = {f"{row.method} {row.path}" for row in result.operations}
    result.missing_from_contract = sorted(declared - actual)[:MAX_ITEMS]
    result.missing_from_static = sorted(actual - declared)[:MAX_ITEMS]
    result.truncated = static.truncated or len(result.operations) > MAX_ITEMS
    generated = (
        load_project(project.root).generated_types_path or "frontend/src/lib/generated/api.d.ts"
    )
    if local_path(project, generated).is_file():
        content = read_document(project, generated)
        result.generated_types = generated
        result.missing_generated_paths = sorted(
            {
                row.path
                for row in result.operations
                if f'"{row.path}"' not in content and f"'{row.path}'" not in content
            }
        )[:MAX_ITEMS]
    result.operations = result.operations[:MAX_ITEMS]
    result.warnings.append(
        "Saved artifact may be stale; static comparison and generated path presence are not schema equivalence."
    )
    return result


# Inspect endpoint in a single reusable operation.
def inspect_endpoint(project: Project, method: str, path: str) -> EndpointDetail:
    inventory = endpoint_inventory(project)
    matches = [
        row
        for row in inventory.endpoints
        if row.method == method.upper() and row.path_template == path
    ]
    if len(matches) != 1:
        raise ValueError(
            "Endpoint missing or ambiguous in static discovery; inspect OpenAPI separately."
        )
    result = EndpointDetail(project_id=project.id, endpoint=matches[0], warnings=inventory.warnings)
    _, contract = load_contract(project)
    operation = contract.get("paths", {}).get(path, {}).get(method.lower())
    if isinstance(operation, dict):
        # Limit returned operation and transitive schemas rather than dumping an entire contract.
        if len(json.dumps(operation)) <= 16000:
            result.operation = operation
        else:
            result.truncated = True
        schemas = contract.get("components", {}).get("schemas", {})
        queue = [operation]
        seen = set()
        while queue and len(seen) < 30:
            value = queue.pop()
            if isinstance(value, dict):
                ref = value.get("$ref", "")
                if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                    name = ref.rsplit("/", 1)[-1].replace("~1", "/").replace("~0", "~")
                    if name in schemas and name not in seen:
                        seen.add(name)
                        schema = schemas[name]
                        if len(json.dumps(schema)) <= 8000:
                            result.schemas[name] = schema
                            queue.append(schema)
                        else:
                            result.truncated = True
                queue.extend(value.values())
            elif isinstance(value, list):
                queue.extend(value)
        result.truncated |= bool(queue)
    else:
        result.warnings.append("No matching saved OpenAPI operation.")
    return result


# Keep endpoint consumers behavior consistent across callers.
def endpoint_consumers(project: Project, path: str, limit: int = 50) -> UsageInventory:
    if not path.startswith("/") or len(path) > 500 or not 1 <= limit <= MAX_ITEMS:
        raise ValueError("Provide a literal endpoint path and limit 1–200")
    prefix = path.split("{", 1)[0].rstrip("/")
    if not prefix:
        raise ValueError("Endpoint has no sufficiently specific literal prefix")
    texts, warnings, truncated = sources(
        project, {"javascript", "typescript", "svelte", "vue", "python"}
    )
    result = UsageInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    for file, content in sorted(texts.items()):
        if "/generated/" in file or file.startswith("app/"):
            continue
        for line, raw in enumerate(content.splitlines(), 1):
            if prefix in raw:
                if len(result.usages) >= limit:
                    result.truncated = True
                    return result
                result.usages.append(
                    Usage(
                        path=file,
                        line=line,
                        kind="test" if is_test_path(file) else "consumer",
                        detail="Literal endpoint path/prefix occurrence",
                    )
                )
    result.warnings.append("Candidate consumers only; not resolved network calls.")
    return result
