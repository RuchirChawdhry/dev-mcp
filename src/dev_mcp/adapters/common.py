"""Shared bounded, workspace-local static inspection."""

import ast
import json
from pathlib import Path
from typing import Protocol

from ..adapter_models import AdapterCapability, AdapterInventory
from ..indexing import read_source, scan
from ..models import Project

MAX_ITEMS = 200
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024


class TechnologyAdapter(Protocol):
    def capability(self, project: Project) -> AdapterCapability | None: ...


def local_path(project: Project, value: str) -> Path:
    path = (project.root / value).resolve()
    if not path.is_relative_to(project.root):
        raise ValueError("Path must remain inside the selected project")
    return path


def read_document(project: Project, value: str, max_bytes: int = MAX_DOCUMENT_BYTES) -> str:
    path = local_path(project, value)
    if not path.is_file():
        raise ValueError(f"Missing project file: {value}")
    with path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes or b"\0" in data:
        raise ValueError("Unsupported document size or encoding")
    return data.decode("utf-8-sig")


def json_document(project: Project, value: str) -> dict:
    data = json.loads(read_document(project, value))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def sources(project: Project, languages: set[str]):
    candidates, complete, skipped, warnings = scan(project)
    texts = {}
    for path, candidate in candidates.items():
        if candidate.language not in languages:
            continue
        try:
            texts[path] = read_source(project, candidate)[0]
        except (OSError, UnicodeError, ValueError):
            skipped += 1
    if skipped:
        warnings.append(f"{skipped} source candidates skipped")
    return texts, warnings, not complete


def python_trees(project: Project):
    texts, warnings, truncated = sources(project, {"python"})
    trees = {}
    for path, source in texts.items():
        try:
            trees[path] = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            if len(warnings) < 30:
                warnings.append(f"Cannot parse Python: {path}")
    return trees, warnings, truncated


def literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return None


def call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def inventory(project: Project, adapters: list[TechnologyAdapter]) -> AdapterInventory:
    result = AdapterInventory(project_id=project.id)
    for adapter in adapters:
        capability = adapter.capability(project)
        if capability is not None:
            result.adapters.append(capability)
    return result
