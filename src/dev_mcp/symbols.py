"""Source symbols: Python AST and labeled, best-effort lexical declarations."""

import ast
import re
from pathlib import Path

from .index_models import Symbol

IDENTIFIER = r"[A-Za-z_$][\w$]*"
FUNCTIONS = {
    "javascript": (
        rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+({IDENTIFIER})\s*\(",
        rf"^\s*(?:export\s+)?(?:const|let|var)\s+({IDENTIFIER})\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|{IDENTIFIER})\s*=>",
    ),
    "typescript": (
        rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+({IDENTIFIER})\s*[<(]",
        rf"^\s*(?:export\s+)?(?:const|let|var)\s+({IDENTIFIER})\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^)]*\)|{IDENTIFIER})\s*=>",
    ),
    "kotlin": (
        rf"^\s*(?:(?:public|private|internal|suspend|override|inline|open)\s+)*fun\s+({IDENTIFIER})\s*\(",
    ),
    "rust": (rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+({IDENTIFIER})\s*[<(]",),
    "go": (rf"^\s*func\s+(?:\([^)]*\)\s*)?({IDENTIFIER})\s*[\[(]",),
    "lua": (rf"^\s*(?:local\s+)?function\s+({IDENTIFIER})\s*\(",),
    "powershell": (rf"^\s*function\s+({IDENTIFIER}(?:-[\w]+)*)\s*[\x7b(]",),
    "c": (rf"^\s*(?:[\w:*&]+\s+)+({IDENTIFIER})\s*\([^;]*\)\s*\{{",),
    "cpp": (rf"^\s*(?:[\w:*&<>]+\s+)+({IDENTIFIER})\s*\([^;]*\)\s*(?:const\s*)?\{{",),
}
CLASS = re.compile(
    rf"^\s*(?:(?:export|default|public|private|internal|abstract|open|final|data|sealed|static|partial)\s+)*class\s+({IDENTIFIER})\b"
)
MAX_SYMBOLS = 2000


# Keep python symbols behavior consistent across callers.
def python_symbols(text: str) -> list[Symbol]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    symbols = []

    class Visitor(ast.NodeVisitor):
        # Keep reusable state local to this instance.
        def __init__(self):
            self.scope = []

        # Preserve qualified names and source ranges while walking syntax.
        def definition(self, node, kind):
            if len(symbols) >= MAX_SYMBOLS:
                return
            qualified = ".".join([*self.scope, node.name])
            symbols.append(
                Symbol(
                    name=node.name,
                    qualified_name=qualified,
                    kind=kind,
                    line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    method="ast",
                )
            )
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        # Collect functiondef nodes during AST traversal.
        def visit_FunctionDef(self, node):
            self.definition(node, "test" if node.name.startswith("test_") else "function")

        visit_AsyncFunctionDef = visit_FunctionDef

        # Collect classdef nodes during AST traversal.
        def visit_ClassDef(self, node):
            self.definition(node, "class")

        # Collect typealias nodes during AST traversal.
        def visit_TypeAlias(self, node):
            if len(symbols) < MAX_SYMBOLS:
                name = node.name.id
                symbols.append(
                    Symbol(
                        name=name,
                        qualified_name=".".join([*self.scope, name]),
                        kind="type",
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        method="ast",
                    )
                )

    try:
        Visitor().visit(tree)
    except RecursionError:
        pass
    return symbols


# Check test path before using the result.
def is_test_path(path: str) -> bool:
    item = Path(path)
    name = item.name.lower()
    return (
        any(
            part.lower() in {"tests", "test", "__tests__", "spec", "specs", "androidtest"}
            for part in item.parts[:-1]
        )
        or name.startswith(("test_", "test-", "test."))
        or bool(re.search(r"(?:_test|\.test|\.spec|_spec|test)\.[a-z]+$", name))
    )


# Extract symbols in a single reusable operation.
def extract_symbols(text: str, path: str, language: str) -> list[Symbol]:
    if language == "python":
        return python_symbols(text)
    result = []
    if language in {"svelte", "vue"}:
        name = Path(path).stem
        result.append(
            Symbol(
                name=name,
                qualified_name=name,
                kind="component",
                line=1,
                end_line=max(1, len(text.splitlines())),
                method="heuristic",
            )
        )
    patterns = FUNCTIONS.get(language, ())
    if language in {"svelte", "vue"}:
        patterns = FUNCTIONS["typescript"]
    for line, raw in enumerate(text.splitlines(), 1):
        if len(result) >= MAX_SYMBOLS:
            break
        if language in {"javascript", "typescript", "svelte", "vue"}:
            test = re.match(
                r"^\s*(?:test|it)(?:\.(?:only|skip|todo|concurrent))?\s*\(\s*(['\x22])(.+?)\1", raw
            )
            if test:
                name = test.group(2)[:200]
                result.append(
                    Symbol(
                        name=name,
                        qualified_name=name,
                        kind="test",
                        line=line,
                        end_line=line,
                        method="heuristic",
                    )
                )
                continue
        match = (
            CLASS.match(raw)
            if language
            in {"javascript", "typescript", "cpp", "csharp", "java", "kotlin", "svelte", "vue"}
            else None
        )
        kind = "class"
        if not match:
            kind = "function"
            for pattern in patterns:
                match = re.match(pattern, raw)
                if match:
                    break
        if not match and language in {
            "typescript",
            "svelte",
            "vue",
            "kotlin",
            "java",
            "csharp",
            "go",
            "rust",
            "cpp",
            "c",
        }:
            match = re.match(
                rf"^\s*(?:(?:export|public|private|internal|pub|abstract)\s+)*(interface|type|typealias|struct|enum|trait)\s+({IDENTIFIER})\b",
                raw,
            )
            if match:
                kind = "interface" if match.group(1) in {"interface", "trait"} else "type"
                name = match.group(2)
                result.append(
                    Symbol(
                        name=name,
                        qualified_name=name,
                        kind=kind,
                        line=line,
                        end_line=line,
                        method="heuristic",
                    )
                )
                continue
        if match:
            name = match.group(1)
            if (
                kind == "function"
                and is_test_path(path)
                and (name.startswith(("test_", "Test")) or name.endswith("Test"))
            ):
                kind = "test"
            if (
                kind == "function"
                and Path(path).suffix.lower() in {".jsx", ".tsx"}
                and name[0].isupper()
            ):
                kind = "component"
            result.append(
                Symbol(
                    name=name,
                    qualified_name=name,
                    kind=kind,
                    line=line,
                    end_line=line,
                    method="heuristic",
                )
            )
    return result
