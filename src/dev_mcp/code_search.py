"""Bounded lexical retrieval. FTS syntax is never accepted directly from clients."""

import re

from .index_models import (
    CodeHit,
    CodeSearch,
    ReferenceHit,
    ReferenceSearch,
    SymbolHit,
    SymbolSearch,
)
from .index_store import IndexStore
from .registry import Registry
from .symbols import is_test_path

MAX_LIMIT = 100


# Validate limit in a single reusable operation.
def validate_limit(limit: int) -> None:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit must be 1–100")


# Keep fts query behavior consistent across callers.
def fts_query(query: str) -> str:
    if len(query) > 500:
        raise ValueError("Query exceeds 500 characters")
    words = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
    if not words or len(words) > 20:
        raise ValueError("Query must contain 1–20 searchable terms")
    return " AND ".join(f'"{word}"' for word in words)


# Keep code search behavior consistent across callers.
def code_search(
    store: IndexStore, project_ids: list[str], query: str, limit: int = 20
) -> CodeSearch:
    validate_limit(limit)
    expression = fts_query(query)
    result = CodeSearch(query=query, project_ids=project_ids)
    if not project_ids:
        return result
    placeholders = ",".join("?" for _ in project_ids)
    with store.connect() as db:
        rows = db.execute(
            f"SELECT f.project_id,f.path,f.language,c.line,c.text,bm25(code_fts) AS score,"
            f"snippet(code_fts,0,'','',' … ',32) AS excerpt "
            f"FROM code_fts JOIN chunks c ON c.id=code_fts.rowid "
            f"JOIN files f ON f.id=c.file_id WHERE code_fts MATCH ? "
            f"AND f.project_id IN ({placeholders}) ORDER BY score,f.project_id,f.path,c.line LIMIT ?",
            (expression, *project_ids, limit + 1),
        ).fetchall()
        result.truncated = len(rows) > limit
        for row in rows[:limit]:
            result.hits.append(
                CodeHit(
                    project_id=row["project_id"],
                    path=row["path"],
                    language=row["language"],
                    line=row["line"],
                    end_line=row["line"] + max(0, len(row["text"].splitlines()) - 1),
                    score=row["score"],
                    snippet=row["excerpt"][:600],
                )
            )
    return result


# Keep cross project search behavior consistent across callers.
def cross_project_search(
    store: IndexStore, registry: Registry, query: str, limit: int = 20
) -> CodeSearch:
    # Registration is the explicit cross-project search boundary. No implicit workspace scan.
    registered = registry.list()
    indexed = store.indexed_ids()
    ids = [project.id for project in registered if project.id in indexed]
    omitted = len(registered) - len(ids)
    result = code_search(store, ids[:500], query, limit)
    result.warnings.append(
        "Cross-project results are saved snapshots; refresh individual projects before relying on them."
    )
    if omitted:
        result.warnings.append(f"{omitted} registered projects have no index")
    if len(ids) > 500:
        result.warnings.append("Cross-project search limited to 500 projects")
        result.truncated = True
    return result


# Keep symbol search behavior consistent across callers.
def symbol_search(
    store: IndexStore, project_ids: list[str], query: str, kind: str | None = None, limit: int = 30
) -> SymbolSearch:
    validate_limit(limit)
    if len(query) > 200 or (not query.strip() and kind is None):
        raise ValueError("Supply a symbol name or kind")
    if kind is not None and kind not in {
        "function",
        "class",
        "type",
        "interface",
        "component",
        "test",
    }:
        raise ValueError("Unknown symbol kind")
    result = SymbolSearch(query=query, project_ids=project_ids)
    if not project_ids:
        return result
    placeholders = ",".join("?" for _ in project_ids)
    with store.connect() as db:
        rows = db.execute(
            f"SELECT f.project_id,f.path,f.language,s.name,s.qualified_name,s.kind,s.line,s.end_line,s.method "
            f"FROM symbols s JOIN files f ON f.id=s.file_id WHERE f.project_id IN ({placeholders}) "
            "AND (? IS NULL OR s.kind=?) AND instr(lower(s.qualified_name),lower(?))>0 "
            "ORDER BY CASE WHEN lower(s.name)=lower(?) THEN 0 WHEN instr(lower(s.name),lower(?))=1 THEN 1 ELSE 2 END,"
            "f.project_id,f.path,s.line LIMIT ?",
            (*project_ids, kind, kind, query, query, query, limit + 1),
        ).fetchall()
    result.truncated = len(rows) > limit
    result.hits = [SymbolHit.model_validate(dict(row)) for row in rows[:limit]]
    return result


MAX_REFERENCE_CHUNKS = 1000


# Keep references behavior consistent across callers.
def references(
    store: IndexStore,
    project_id: str,
    identifier: str,
    limit: int = 50,
    tests_only: bool = False,
    prefer_ast: bool = False,
) -> ReferenceSearch:
    validate_limit(limit)
    if (
        len(identifier) > 150
        or not re.fullmatch(r"[\w$]+", identifier)
        or not re.search(r"[^\W_]", identifier)
    ):
        raise ValueError("Use one literal identifier")
    # FTS is a candidate generator; exact token boundaries are checked on each source line.
    expression = fts_query(identifier)
    pattern = re.compile(r"(?<![\w$])" + re.escape(identifier) + r"(?![\w$])")
    result = ReferenceSearch(identifier=identifier, project_ids=[project_id])
    result.warnings.append(
        "Lexical matches, including declarations, comments and strings; not semantic references."
    )
    with store.connect() as db:
        ast_available = False
        if prefer_ast and not tests_only:
            ast_available = (
                db.execute(
                    "SELECT 1 FROM analysis_details a JOIN files f ON f.id=a.file_id "
                    "WHERE f.project_id=? AND a.digest=f.digest LIMIT 1",
                    (project_id,),
                ).fetchone()
                is not None
            )
        if ast_available:
            ast_rows = db.execute(
                "SELECT DISTINCT f.path,r.line FROM ast_refs r JOIN files f ON f.id=r.file_id "
                "JOIN analysis_details a ON a.file_id=f.id AND a.digest=f.digest "
                "WHERE f.project_id=? AND r.name=? ORDER BY f.path,r.line LIMIT ?",
                (project_id, identifier, limit + 1),
            ).fetchall()
            result.method = "ast"
            result.warnings = [
                "AST identifier occurrences, not compiler-resolved references; lexical fallback for files without AST results."
            ]
            result.truncated = len(ast_rows) > limit
            result.hits = [
                ReferenceHit(
                    project_id=project_id, path=row["path"], line=row["line"], snippet=identifier
                )
                for row in ast_rows[:limit]
            ]
        rows = db.execute(
            "SELECT f.id,f.path,c.line,c.text FROM code_fts JOIN chunks c ON c.id=code_fts.rowid "
            "JOIN files f ON f.id=c.file_id WHERE code_fts MATCH ? AND f.project_id=? "
            "AND (?=0 OR NOT EXISTS (SELECT 1 FROM analysis_details a WHERE a.file_id=f.id AND a.digest=f.digest)) "
            "ORDER BY f.path,c.line LIMIT ?",
            (expression, project_id, int(ast_available), MAX_REFERENCE_CHUNKS + 1),
        ).fetchall()
        result.truncated = result.truncated or len(rows) > MAX_REFERENCE_CHUNKS
        test_symbols = {}
        for row in rows[:MAX_REFERENCE_CHUNKS]:
            if tests_only:
                if row["id"] not in test_symbols:
                    test_symbols[row["id"]] = db.execute(
                        "SELECT name,line,end_line,method FROM symbols WHERE file_id=? AND kind='test' ORDER BY line",
                        (row["id"],),
                    ).fetchall()
                definitions = test_symbols[row["id"]]
                if not is_test_path(row["path"]) and not definitions:
                    continue
            for offset, raw in enumerate(row["text"].splitlines()):
                if not pattern.search(raw):
                    continue
                test_name = None
                line_number = row["line"] + offset
                if tests_only:
                    for definition in definitions:
                        if definition["line"] <= line_number <= definition["end_line"]:
                            test_name = definition["name"]
                        elif (
                            definition["method"] == "heuristic"
                            and is_test_path(row["path"])
                            and 0 <= line_number - definition["line"] <= 100
                        ):
                            test_name = definition["name"]
                    if not is_test_path(row["path"]) and test_name is None:
                        continue
                if len(result.hits) >= limit:
                    result.truncated = True
                    return result
                if ast_available:
                    result.method = "mixed"
                result.hits.append(
                    ReferenceHit(
                        project_id=project_id,
                        path=row["path"],
                        line=line_number,
                        snippet=raw.strip()[:400],
                        test_name=test_name,
                    )
                )
    return result


# Keep related tests behavior consistent across callers.
def related_tests(
    store: IndexStore, project_id: str, identifier: str, limit: int = 50
) -> ReferenceSearch:
    result = references(store, project_id, identifier, limit, tests_only=True)
    result.warnings.append(
        "Candidate tests are inferred from test paths and discovered definitions, not coverage."
    )
    return result
