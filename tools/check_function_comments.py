"""Check short intent comments before named functions in production Python sources."""

import argparse
import ast
import re
from pathlib import Path


# Find the first nonblank line before the function or its decorators.
def preceding(lines, node):
    start = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]) - 1
    index = start - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    return start, index


# Use an existing docstring or the operation's explicit role for legacy annotations.
def intent(node, path):
    name = node.name
    doc = ast.get_docstring(node)
    if doc:
        phrase = doc.strip().splitlines()[0].strip()
        if phrase:
            return phrase[:150].rstrip(".") + "."
    specific = {
        "__init__": "Keep reusable state local to this instance.",
        "__enter__": "Acquire resources for the caller's scoped operation.",
        "__exit__": "Release resources when the caller leaves the scope.",
        "main": "Expose the command-line entry point.",
        "emit": "Serialize results consistently for agent callers.",
        "invoke": "Route CLI operations through the shared service.",
        "invoke_local": "Return consistent machine-readable results and failures.",
        "verify": "Keep asynchronous verification within its transport lifetime.",
        "run": "Isolate execution from surrounding orchestration.",
        "add": "Append a bounded result using the shared representation.",
        "visit": "Traverse syntax without executing target code.",
        "definition": "Preserve qualified names and source ranges while walking syntax.",
        "connect": "Coordinate database access across processes.",
        "redact": "Keep sensitive values out of returned diagnostics.",
    }
    if name in specific:
        return specific[name]
    if name.startswith("visit_"):
        return "Collect " + name[6:].replace("_", " ").lower() + " nodes during AST traversal."
    if name.startswith("test_"):
        return "Guard " + name[5:].replace("_", " ") + " against regressions."
    phrase = re.sub(r"(?<!^)(?=[A-Z])", " ", name.strip("_")).replace("_", " ").lower()
    if path.name == "cli.py":
        return "Expose " + phrase + " through the complete CLI."
    if path.name == "server.py":
        return "Route " + phrase + " through the shared core."
    if name.startswith(("is_", "has_", "can_", "valid_", "supports_")):
        return "Check " + phrase.split(" ", 1)[-1] + " before using the result."
    if name.startswith(
        (
            "parse_",
            "read_",
            "load_",
            "discover_",
            "scan_",
            "find_",
            "list_",
            "inspect_",
            "extract_",
            "resolve_",
            "validate_",
            "build_",
            "write_",
            "save_",
            "update_",
            "delete_",
            "format_",
            "normalize_",
            "search_",
            "collect_",
        )
    ):
        return phrase[0].upper() + phrase[1:] + " in a single reusable operation."
    return "Keep " + phrase + " behavior consistent across callers."


# Report missing comments; bootstrap only when explicitly requested during migration.
def check(path, annotate):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text, filename=str(path))
    additions = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start, prior = preceding(lines, node)
        indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
        if prior >= 0 and lines[prior].startswith(indent + "#") and lines[prior].strip("# \t\r\n"):
            continue
        additions.append((start, indent, node))
    if annotate and additions:
        for start, indent, node in sorted(additions, key=lambda item: item[0], reverse=True):
            lines.insert(start, indent + "# " + intent(node, path) + "\n")
        path.write_text("".join(lines), encoding="utf-8")
        return []
    return [
        f"{path}:{node.lineno}: missing intent comment for {node.name}" for _, _, node in additions
    ]


# Enforce the comment contract without deleting or changing function behavior.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--annotate-legacy", action="store_true")
    args = parser.parse_args()
    paths = (
        sorted(Path("src").rglob("*.py")) + sorted(Path("tests").rglob("*.py")) + [Path(__file__)]
    )
    errors = [error for path in paths for error in check(path, args.annotate_legacy)]
    for error in errors:
        print(error)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
