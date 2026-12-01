"""Claim and publish digest-scoped AST results independently of the indexer."""

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .index_store import IndexStore
from .symbols import python_symbols

LANGUAGES = {
    "python": ("python",),
    "javascript": ("javascript", "typescript", "svelte"),
    "powershell": ("powershell",),
    "cpp": ("c", "cpp"),
    "other": (),
}
ASSETS = Path(__file__).parent / "worker_assets"


# Parse Python without importing the target application.
def python_analysis(text):
    tree = ast.parse(text)
    refs = [
        {"name": node.id, "line": node.lineno, "kind": "identifier"}
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
    ]
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend({"name": alias.name, "line": node.lineno} for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append({"name": "." * node.level + (node.module or ""), "line": node.lineno})
    return {
        "engine": "python-ast",
        "symbols": [s.model_dump() for s in python_symbols(text)],
        "references": refs,
        "imports": imports,
    }


# Walk native C/C++ grammars without invoking a compiler or reading headers.
def cpp_analysis(text, language):
    import tree_sitter_c
    import tree_sitter_cpp
    from tree_sitter import Language, Parser

    grammar = tree_sitter_c if language == "c" else tree_sitter_cpp
    raw = text.encode("utf-8")
    root = Parser(Language(grammar.language())).parse(raw).root_node
    symbols, refs, imports = [], [], []
    pending = [root]
    kinds = {
        "function_definition": "function",
        "class_specifier": "class",
        "struct_specifier": "type",
        "enum_specifier": "type",
        "type_definition": "type",
    }
    while pending:
        node = pending.pop()
        pending.extend(reversed(node.named_children))
        if node.type in {"identifier", "field_identifier", "type_identifier"}:
            refs.append(
                {
                    "name": node.text.decode("utf-8"),
                    "line": node.start_point.row + 1,
                    "kind": "identifier",
                }
            )
        if node.type == "preproc_include":
            path = node.child_by_field_name("path")
            if path:
                imports.append(
                    {"name": path.text.decode("utf-8"), "line": node.start_point.row + 1}
                )
        if node.type not in kinds:
            continue
        name = node.child_by_field_name("name") or node.child_by_field_name("declarator")
        while name is not None and name.type not in {
            "identifier",
            "field_identifier",
            "type_identifier",
            "qualified_identifier",
            "operator_name",
        }:
            name = name.child_by_field_name("declarator") or name.child_by_field_name("name")
        if name is not None:
            label = name.text.decode("utf-8")
            symbols.append(
                {
                    "name": label,
                    "qualified_name": label,
                    "kind": kinds[node.type],
                    "line": node.start_point.row + 1,
                    "end_line": node.end_point.row + 1,
                    "method": "ast",
                }
            )
    return {
        "engine": "tree-sitter-" + language,
        "symbols": symbols,
        "references": refs,
        "imports": imports,
        "diagnostics": [{"rule": "syntax-error"}] if root.has_error else [],
    }


# Bound external parser time and output, passing only the indexed source on stdin.
def external_analysis(command, payload):
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as output:
        process = subprocess.run(
            command,
            input=json.dumps(payload).encode(),
            stdout=output,
            stderr=subprocess.DEVNULL,
            cwd=directory,
            timeout=45,
            check=False,
        )
        if process.returncode:
            raise ValueError(f"Analyzer exited {process.returncode}")
        output.seek(0)
        raw = output.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Analyzer output exceeds limit")
    return json.loads(raw)


# Route source to the requested language engine without executing project code.
def analyze(language, path, text, js_worker=None):
    if language == "python":
        return python_analysis(text)
    if language in {"c", "cpp"}:
        return cpp_analysis(text, language)
    if language == "powershell":
        if re.search(r"(?im)\busing\s+module\b|#requires[^\r\n]*-modules?\b", text):
            raise NotImplementedError("Module-loading parse directives require explicit review")
        executable = shutil.which("pwsh")
        if not executable:
            raise FileNotFoundError("PowerShell not installed")
        return external_analysis(
            [
                executable,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(ASSETS / "powershell.ps1"),
            ],
            {"path": path, "text": text},
        )
    if language in LANGUAGES["javascript"]:
        executable = shutil.which("node")
        if not executable or not js_worker or not Path(js_worker).is_file():
            raise FileNotFoundError("Install the JS worker dependencies and provide its entrypoint")
        return external_analysis(
            [executable, str(Path(js_worker).resolve())],
            {"path": path, "text": text, "language": language},
        )
    raise NotImplementedError("No AST worker for this language")


# Lease one pending job and read its immutable indexed chunks in one transaction.
def claim(store, worker):
    with store.connect(write=True) as db:
        languages = LANGUAGES[worker]
        known = [lang for values in LANGUAGES.values() for lang in values]
        values = languages or known
        predicate = ("IN" if languages else "NOT IN") + " (" + ",".join("?" for _ in values) + ")"
        row = db.execute(
            f"SELECT j.file_id,j.digest,j.language,f.path FROM analysis_jobs j JOIN files f "
            f"ON f.id=j.file_id WHERE j.language {predicate} AND "
            "(j.state='queued' OR (j.state='running' AND j.updated_at<?)) "
            "ORDER BY j.updated_at,j.file_id LIMIT 1",
            (*values, time.time() - 180),
        ).fetchone()
        if not row:
            return None
        lease = time.time()
        db.execute(
            "UPDATE analysis_jobs SET state='running',updated_at=? WHERE file_id=?",
            (lease, row["file_id"]),
        )
        text = "\n".join(
            chunk[0]
            for chunk in db.execute(
                "SELECT text FROM chunks WHERE file_id=? ORDER BY line", (row["file_id"],)
            )
        )
        return {**dict(row), "lease": lease}, text


# Bind cached structural results to the parser implementation and installed engine versions.
def cache_version(worker, js_worker):
    digest = hashlib.sha256()
    digest.update(sys.version.encode())
    for path in (Path(__file__), Path(python_symbols.__code__.co_filename)):
        digest.update(path.read_bytes())
    try:
        if worker == "cpp":
            for package in ("tree-sitter", "tree-sitter-c", "tree-sitter-cpp"):
                digest.update(version(package).encode())
        elif worker == "javascript":
            if not js_worker:
                return None
            entry = Path(js_worker)
            for path in (entry, entry.parent / "package-lock.json"):
                digest.update(path.read_bytes())
            digest.update(subprocess.check_output(["node", "--version"], timeout=5))
        elif worker == "powershell":
            # Include installed module versions; skip caching if the engine is unavailable.
            digest.update((ASSETS / "powershell.ps1").read_bytes())
            digest.update(
                subprocess.check_output(
                    [
                        "pwsh",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        "$PSVersionTable.PSVersion; Get-Module -ListAvailable PSScriptAnalyzer | "
                        "Select-Object Name,Version,Path | ConvertTo-Json -Compress",
                    ],
                    timeout=15,
                )
            )
        elif worker != "python":
            return None
    except (OSError, PackageNotFoundError, subprocess.SubprocessError):
        return None
    return digest.hexdigest()


# Retrieve a reusable parser result without conflating project-specific file records.
def cached_result(store, job, parser_version):
    if parser_version is None:
        return None
    with store.connect() as db:
        row = db.execute(
            "SELECT payload FROM analysis_cache WHERE digest=? AND language=? AND path=? AND version=?",
            (job["digest"], job["language"], job["path"], parser_version),
        ).fetchone()
    return json.loads(row[0]) if row else None


# Publish only if the catalog still points at the analyzed digest.
def publish(store, job, state, detail="", result=None, parser_version=None):
    with store.connect(write=True) as db:
        live = db.execute(
            "SELECT digest,state,updated_at FROM analysis_jobs WHERE file_id=?", (job["file_id"],)
        ).fetchone()
        if not live or tuple(live) != (job["digest"], "running", job["lease"]):
            return False
        if result is not None:
            from .index_models import Symbol

            symbols = [Symbol.model_validate(item) for item in result.get("symbols", [])[:2000]]
            db.execute("DELETE FROM symbols WHERE file_id=?", (job["file_id"],))
            db.executemany(
                "INSERT INTO symbols(file_id,name,qualified_name,kind,line,end_line,method) "
                "VALUES(?,?,?,?,?,?,?)",
                [
                    (job["file_id"], s.name, s.qualified_name, s.kind, s.line, s.end_line, s.method)
                    for s in symbols
                ],
            )
            payload = {
                key: result.get(key, [])[:4000]
                for key in ("references", "imports", "diagnostics", "calls")
            }
            db.execute("DELETE FROM ast_refs WHERE file_id=?", (job["file_id"],))
            db.executemany(
                "INSERT OR IGNORE INTO ast_refs VALUES(?,?,?,?)",
                [
                    (
                        job["file_id"],
                        str(ref["name"])[:200],
                        int(ref["line"]),
                        str(ref.get("kind", "identifier"))[:50],
                    )
                    for ref in payload["references"]
                    if ref.get("name") and 0 < int(ref["line"])
                ],
            )
            db.execute(
                "INSERT OR REPLACE INTO analysis_details VALUES(?,?,?,?)",
                (job["file_id"], job["digest"], result["engine"], json.dumps(payload)),
            )
        if result is not None and state == "done" and parser_version:
            cached = json.dumps(
                {
                    "engine": result["engine"],
                    "symbols": [symbol.model_dump() for symbol in symbols],
                    **payload,
                }
            )
            if len(cached.encode()) <= 4 * 1024 * 1024:
                db.execute(
                    "INSERT OR IGNORE INTO analysis_cache(digest,language,path,version,payload) "
                    "VALUES(?,?,?,?,?)",
                    (job["digest"], job["language"], job["path"], parser_version, cached),
                )
                db.execute(
                    "DELETE FROM analysis_cache WHERE id IN "
                    "(SELECT id FROM analysis_cache ORDER BY id DESC LIMIT -1 OFFSET 4096)"
                )
        db.execute(
            "UPDATE analysis_jobs SET state=?,detail=?,updated_at=? WHERE file_id=?",
            (state, detail[:300], time.time(), job["file_id"]),
        )
        return True


# Process jobs until the queue is empty or the service stops.
def drain(store, worker, js_worker=None, once=False):
    parser_version = cache_version(worker, js_worker)
    while True:
        item = claim(store, worker)
        if item is None:
            if once:
                return
            time.sleep(1)
            continue
        job, source = item
        try:
            result = cached_result(store, job, parser_version)
            if result is None:
                result = analyze(job["language"], job["path"], source, js_worker)
            publish(store, job, "done", result=result, parser_version=parser_version)
        except (FileNotFoundError, ImportError, NotImplementedError) as exc:
            publish(store, job, "unsupported", str(exc))
        except (ValueError, SyntaxError, subprocess.SubprocessError, RecursionError) as exc:
            publish(store, job, "failed", type(exc).__name__)


# Run an isolated language worker from the service supervisor.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--worker", choices=(*LANGUAGES, "knip"), required=True)
    parser.add_argument("--js-worker")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.worker == "knip":
        from . import knip_worker
        from .service import DevelopmentService

        knip_worker.drain(DevelopmentService(registry=Path(args.db)), args.js_worker, args.once)
    else:
        drain(IndexStore(Path(args.db)), args.worker, args.js_worker, args.once)


if __name__ == "__main__":
    main()
