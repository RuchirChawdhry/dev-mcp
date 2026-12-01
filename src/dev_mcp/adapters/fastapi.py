"""FastAPI static inspection; never imports the target application."""

import ast

from ..adapter_models import AdapterCapability, Endpoint, EndpointInventory, Entrypoint, EntrypointInventory
from ..models import Project
from .common import MAX_ITEMS, call_name, literal, python_trees
from .python import module_name

METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace", "websocket"}


class FastAPIAdapter:
    def capability(self, project: Project) -> AdapterCapability | None:
        if "fastapi" not in project.stacks:
            return None
        return AdapterCapability(name="fastapi", operations=["discover_entrypoints", "list_endpoints",
            "inspect_endpoint", "inspect_openapi", "find_endpoint_consumers"], evidence=["FastAPI dependency"])


def keyword(call, name, default=None):
    node = next((item.value for item in call.keywords if item.arg == name), None)
    return literal(node) if node is not None else default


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
                        path=path, line=node.lineno, module=module, name=target.id,
                        kind="application" if name == "FastAPI" else "router",
                        prefix=prefix if isinstance(prefix, str) else "",
                    )
    return rows


def discover_entrypoints(project: Project) -> EntrypointInventory:
    trees, warnings, truncated = python_trees(project)
    rows = list(declarations(trees).values())
    return EntrypointInventory(project_id=project.id, entrypoints=rows[:MAX_ITEMS],
        warnings=warnings, truncated=truncated or len(rows) > MAX_ITEMS)


def imported_names(tree, module, is_package):
    mapping = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = module.split(".") if is_package else module.split(".")[:-1]
                if node.level > len(parts) + 1:
                    continue
                base = ".".join([*parts[:len(parts)-node.level+1], *([base] if base else [])])
            for item in node.names:
                mapping[item.asname or item.name] = (base, item.name)
        elif isinstance(node, ast.Import):
            for item in node.names:
                if item.asname:
                    mapping[item.asname] = (item.name, "")
    return mapping


def resolve_name(node, module, aliases, declared):
    if isinstance(node, ast.Name):
        return aliases.get(node.id, (module, node.id))
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        base, name = aliases.get(node.value.id, (module, node.value.id))
        return (".".join(part for part in (base, name) if part), node.attr)
    return None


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
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router" and node.args:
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
            result.endpoints.append(Endpoint(method=verb, path_template=prefix + route,
                handler=node.name, module=module, path=path, line=node.lineno,
                mounted=bool(mounted), router=router[1],
                parameters=[arg.arg for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]))
    result.endpoints.sort(key=lambda item: (item.path_template, item.method, item.path, item.line))
    result.warnings.append("Static literal routes only; dynamic registration and factory-local apps may be omitted.")
    return result
