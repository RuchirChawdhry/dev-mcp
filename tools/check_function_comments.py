"""Enforce a short intent comment before every named function."""

import ast
import re
from pathlib import Path


# Identify the function's opening line, including decorators.
def opening(node):
    return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]) - 1


# Require a preceding nonempty comment at the declaration's indentation.
def has_comment(lines, start, marker):
    indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
    index = start - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    return (
        index >= 0
        and lines[index].startswith(indent + marker)
        and bool(lines[index].strip()[len(marker) :].strip())
    )


# Use Python syntax to check nested, decorated and async functions accurately.
def python_errors(path):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    return [
        f"{path}:{node.lineno}: missing intent comment for {node.name}"
        for node in ast.walk(ast.parse(text, filename=str(path)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not has_comment(lines, opening(node), "#")
    ]


# Check named Go and JS function declarations without loading their runtimes.
def other_errors(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    pattern = (
        r"^\s*func\s+(?:\([^)]*\)\s*)?\w+\s*\("
        if path.suffix == ".go"
        else r"^\s*(?:export\s+)?(?:async\s+)?function\s+\w+\s*\("
    )
    return [
        f"{path}:{index + 1}: missing intent comment"
        for index, line in enumerate(lines)
        if re.match(pattern, line) and not has_comment(lines, index, "//")
    ]


# Fail CI on uncommented functions instead of deleting working code.
def main():
    paths = (
        sorted(Path("src").rglob("*.py")) + sorted(Path("tests").rglob("*.py")) + [Path(__file__)]
    )
    paths = [path for path in paths if "node_modules" not in path.parts]
    errors = [error for path in paths for error in python_errors(path)]
    other = list(Path("indexer").glob("*.go")) + list(
        Path("src/dev_mcp/worker_assets").rglob("*.mjs")
    )
    errors.extend(
        error for path in other if "node_modules" not in path.parts for error in other_errors(path)
    )
    for error in errors:
        print(error)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
