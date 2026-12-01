"""Static Python package, module and import inspection."""

import ast
from pathlib import PurePosixPath

from ..adapter_models import (
    AdapterCapability,
    ImportInventory,
    ImportReference,
    PythonInventory,
    PythonModule,
)
from ..models import Project
from .common import MAX_ITEMS, python_trees


# Keep module name behavior consistent across callers.
def module_name(path: str) -> tuple[str, bool]:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[0] == "src" and len(parts) > 1:
        parts.pop(0)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    return ".".join(parts), package


class PythonAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        if "python" not in project.stacks and not (project.root / "app").is_dir():
            return None
        return AdapterCapability(
            name="python",
            operations=["list_modules", "list_imports"],
            evidence=["Python project manifests or app directory"],
        )


# List modules in a single reusable operation.
def list_modules(project: Project, query: str = "", limit: int = 100) -> PythonInventory:
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError("limit must be 1–200")
    trees, warnings, truncated = python_trees(project)
    modules = []
    for path in sorted(trees):
        name, package = module_name(path)
        if query.casefold() in name.casefold():
            modules.append(PythonModule(name=name, path=path, package=package))
    return PythonInventory(
        project_id=project.id,
        modules=modules[:limit],
        warnings=warnings,
        truncated=truncated or len(modules) > limit,
    )


# List imports in a single reusable operation.
def list_imports(project: Project, module: str = "", limit: int = 100) -> ImportInventory:
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError("limit must be 1–200")
    trees, warnings, truncated = python_trees(project)
    roots = {module_name(path)[0].split(".")[0] for path in trees}
    result = ImportInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    for path, tree in sorted(trees.items()):
        if module and module.casefold() not in module_name(path)[0].casefold():
            continue
        for node in ast.walk(tree):
            rows = []
            if isinstance(node, ast.Import):
                rows = [(alias.name, [alias.asname or alias.name], 0) for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                rows = [(node.module or "", [alias.name for alias in node.names], node.level)]
            for name, names, level in rows:
                if len(result.imports) >= limit:
                    result.truncated = True
                    return result
                result.imports.append(
                    ImportReference(
                        path=path,
                        line=node.lineno,
                        module=name,
                        names=names,
                        level=level,
                        local=bool(level or name.split(".")[0] in roots),
                    )
                )
    return result
