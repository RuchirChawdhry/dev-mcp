"""Static Svelte inspection. No Node process or project compiler imports."""

import posixpath
import re
from pathlib import PurePosixPath

from ..adapter_models import (
    AdapterCapability,
    Component,
    ComponentInventory,
    ComponentProp,
    Page,
    PageInventory,
    Usage,
    UsageInventory,
)
from ..models import Project
from .common import MAX_ITEMS, sources

SCRIPTS = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.S | re.I)
LEGACY_PROP = re.compile(r"\bexport\s+let\s+([A-Za-z_$][\w$]*)\s*(?::\s*([^=;\n]+))?")
RUNE_PROP = re.compile(
    r"\b(?:let|const)\s+(\{[^{}]{1,1500}\}|[A-Za-z_$][\w$]*)\s*(?::\s*([^=\n]{1,500}))?\s*=\s*\$props\s*(?:<([^>\n]{1,500})>)?\s*\(",
    re.S,
)


class SvelteAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        if "svelte" not in project.stacks:
            return None
        return AdapterCapability(
            name="svelte",
            operations=["list_components", "find_component_usage", "list_pages"],
            evidence=["Svelte dependency"],
        )


# Keep category behavior consistent across callers.
def category(path: str) -> str:
    parts = PurePosixPath(path).parts
    if "pages" in parts or "routes" in parts:
        return "page"
    if "ui" in parts and "components" in parts:
        return "ui"
    return "application"


# Keep props behavior consistent across callers.
def props(source: str) -> list[ComponentProp]:
    result = []
    for script in SCRIPTS.finditer(source):
        text = script.group(1)
        for match in LEGACY_PROP.finditer(text):
            result.append(
                ComponentProp(
                    binding=match[1],
                    annotation=match[2].strip() if match[2] else None,
                    syntax="legacy",
                )
            )
        for match in RUNE_PROP.finditer(text):
            annotation = match[2] or match[3]
            result.append(
                ComponentProp(
                    binding=match[1].strip(),
                    annotation=annotation.strip() if annotation else None,
                    syntax="runes",
                )
            )
    return result[:100]


# List components in a single reusable operation.
def list_components(
    project: Project, search: str = "", category_filter: str = "all", limit: int = 100
) -> ComponentInventory:
    if category_filter not in {"all", "page", "ui", "application"} or not 1 <= limit <= MAX_ITEMS:
        raise ValueError("Invalid component category or limit")
    texts, warnings, truncated = sources(project, {"svelte"})
    result = ComponentInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    for path, source in sorted(texts.items()):
        kind = category(path)
        if (
            category_filter != "all" and kind != category_filter
        ) or search.casefold() not in path.casefold():
            continue
        if len(result.components) >= limit:
            result.truncated = True
            break
        result.components.append(
            Component(name=PurePosixPath(path).stem, path=path, category=kind, props=props(source))
        )
    result.warnings.append(
        "Heuristic Svelte props; complex destructuring and type expressions may be incomplete."
    )
    return result


IMPORTS = re.compile(r"\bimport\s+([\w$*{},\s]+?)\s+from\s+['\x22]([^'\x22\n]+)['\x22]")


# Keep component usage behavior consistent across callers.
def component_usage(project: Project, component: str, limit: int = 50) -> UsageInventory:
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError("limit must be 1–200")
    texts, warnings, truncated = sources(project, {"svelte", "typescript", "javascript"})
    matches = [
        path
        for path in texts
        if path.endswith(".svelte") and (path == component or PurePosixPath(path).stem == component)
    ]
    if len(matches) != 1:
        raise ValueError("Component missing or ambiguous; use its project-relative path")
    target = matches[0]
    name = PurePosixPath(target).stem
    result = UsageInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    for path, source in sorted(texts.items()):
        if path == target:
            continue
        for match in IMPORTS.finditer(source):
            binding, specifier = match.groups()
            if specifier.startswith("$lib/"):
                prefix = (
                    target.split("/src/", 1)[0] + "/src/lib/" if "/src/" in target else "src/lib/"
                )
                candidate = prefix + specifier.removeprefix("$lib/")
            elif specifier.startswith("."):
                candidate = posixpath.normpath(str(PurePosixPath(path).parent / specifier))
            else:
                continue
            candidate = re.sub(r"/index\.(?:ts|js)$", "", candidate)
            direct = candidate == target or candidate + ".svelte" == target
            barrel = candidate == str(PurePosixPath(target).parent) and (
                name in re.findall(r"[\w$]+", binding) or "*" in binding
            )
            if not direct and not barrel:
                continue
            if len(result.usages) >= limit:
                result.truncated = True
                return result
            result.usages.append(
                Usage(
                    path=path,
                    line=source.count("\n", 0, match.start()) + 1,
                    kind="import" if direct else "barrel-candidate",
                    detail=specifier,
                )
            )
    result.warnings.append(
        "Static import candidates; no TypeScript module resolution or runtime usage guarantee."
    )
    return result


# List pages in a single reusable operation.
def list_pages(project: Project, limit: int = 100) -> PageInventory:
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError("limit must be 1–200")
    texts, warnings, truncated = sources(project, {"svelte", "typescript", "javascript"})
    result = PageInventory(project_id=project.id, warnings=warnings, truncated=truncated)
    registered = set()
    for path, content in sorted(texts.items()):
        if PurePosixPath(path).stem not in {"navigation", "routes", "pages"} or path.endswith(
            ".svelte"
        ):
            continue
        for block in re.finditer(r"\{[^{}]{1,2500}\}", content, re.S):
            values = {
                match[1]: match[2]
                for match in re.finditer(
                    r"\b(id|label|route|component)\s*:\s*['\x22]([^'\x22\n]+)['\x22]", block[0]
                )
            }
            if not {"id", "label"} <= values.keys():
                continue
            component = values.get("component")
            source = None
            if component:
                candidates = [
                    p
                    for p in texts
                    if p.endswith(".svelte") and (p == component or p.endswith("/" + component))
                ]
                if len(candidates) == 1:
                    source = candidates[0]
                    registered.add(source)
            result.pages.append(
                Page(
                    id=values["id"],
                    label=values["label"],
                    route=values.get("route"),
                    source=source,
                    registry=path,
                    line=content.count("\n", 0, block.start()) + 1,
                )
            )
            if len(result.pages) >= limit:
                result.truncated = True
                return result
    for path in sorted(texts):
        if not path.endswith(".svelte") or category(path) != "page" or path in registered:
            continue
        parts = PurePosixPath(path).parts
        route = None
        if "routes" in parts and parts[-1] == "+page.svelte":
            route = "/" + "/".join(
                part for part in parts[parts.index("routes") + 1 : -1] if not part.startswith("(")
            )
        result.pages.append(Page(label=PurePosixPath(path).stem, source=path, route=route))
        if len(result.pages) >= limit:
            result.truncated = True
            break
    result.warnings.append(
        "Literal navigation objects and conventional page files; dynamic registrations omitted."
    )
    return result
