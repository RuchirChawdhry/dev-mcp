"""FastAPI static inspection; never imports the target application."""

import ast

from ..adapter_models import AdapterCapability, Entrypoint, EntrypointInventory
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
