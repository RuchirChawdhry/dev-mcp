"""Workspace-local SQLite inspection; never creates or writes databases."""

import ast
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from ..adapter_models import (
    AdapterCapability,
    DatabaseInventory,
    DatabaseLocation,
    DatabaseObject,
    DatabaseSchema,
    DatabaseStatus,
    DatabaseTable,
)
from ..config import load_project
from ..models import Project
from .common import call_name, literal, local_path, python_trees

SUFFIXES = {".db", ".sqlite", ".sqlite3"}


class SQLiteAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        locations = discover_databases(project).databases
        if not locations:
            return None
        return AdapterCapability(
            name="sqlite",
            operations=["discover_databases", "database_schema", "database_status"],
            evidence=[row.path for row in locations[:10]],
        )


# Discover databases in a single reusable operation.
def discover_databases(project: Project) -> DatabaseInventory:
    config = load_project(project.root)
    result = DatabaseInventory(project_id=project.id)
    choices = {}
    if config.database_paths:
        choices.update({path: ".dev-mcp.yml" for path in config.database_paths[:30]})
        result.truncated = len(config.database_paths) > 30
    else:
        trees, warnings, truncated = python_trees(project)
        result.warnings.extend(warnings)
        result.truncated = truncated
        for file, tree in trees.items():
            if Path(file).name not in {"config.py", "settings.py"}:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    name, value = node.target.id, node.value
                elif (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                ):
                    name, value = node.targets[0].id, node.value
                else:
                    continue
                if name.lower() not in {"database", "database_path", "db_path"}:
                    continue
                if isinstance(value, ast.Call) and call_name(value.func) == "Path" and value.args:
                    value = value.args[0]
                path = literal(value)
                if isinstance(path, str) and Path(path).suffix.lower() in SUFFIXES:
                    choices[path] = f"{file}:{node.lineno}"
        for folder in (project.root, project.root / "data", project.root / "db"):
            if folder.is_dir() and folder.resolve().is_relative_to(project.root):
                for path in sorted(folder.iterdir())[:2000]:
                    if path.suffix.lower() in SUFFIXES and path.is_file():
                        choices.setdefault(
                            path.relative_to(project.root).as_posix(), "conventional path"
                        )
    seen = set()
    for value, source in list(choices.items())[:30]:
        try:
            path = local_path(project, value)
            if path.suffix.lower() not in SUFFIXES:
                raise ValueError("Unsupported database suffix")
            relative = path.relative_to(project.root).as_posix()
        except ValueError:
            result.warnings.append("Ignored database path outside workspace or unsupported suffix")
            continue
        if relative not in seen:
            result.databases.append(
                DatabaseLocation(path=relative, source=source, exists=path.is_file())
            )
            seen.add(relative)
    result.truncated |= len(choices) > 30
    result.warnings.append(
        "Static defaults and configured paths only; environment overrides are not loaded."
    )
    return result


# Keep database path behavior consistent across callers.
def database_path(project: Project, database: str | None) -> Path:
    if database is None:
        existing = [row.path for row in discover_databases(project).databases if row.exists]
        if len(existing) != 1:
            raise ValueError("Select a workspace-local database path explicitly")
        database = existing[0]
    path = local_path(project, database)
    if path.suffix.lower() not in SUFFIXES or not path.is_file():
        raise ValueError("Existing SQLite database required")
    return path


# Keep open database behavior consistent across callers.
@contextmanager
def open_database(path: Path):
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        deadline = time.monotonic() + 3
        connection.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        yield connection
    finally:
        connection.close()


# Keep database schema behavior consistent across callers.
def database_schema(
    project: Project, database: str | None = None, table: str | None = None
) -> DatabaseSchema:
    path = database_path(project, database)
    result = DatabaseSchema(project_id=project.id, path=path.relative_to(project.root).as_posix())
    with open_database(path) as connection:
        rows = connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' "
            "AND (? IS NULL OR tbl_name=?) ORDER BY type,name LIMIT 201",
            (table, table),
        ).fetchall()
        result.truncated = len(rows) > 200
        for row in rows[:200]:
            result.objects.append(
                DatabaseObject(
                    name=row["name"],
                    kind=row["type"],
                    table=row["tbl_name"],
                    ddl=row["sql"][:4000] if row["sql"] else None,
                )
            )
            if row["type"] != "table":
                continue
            name = row["name"]
            item = DatabaseTable(name=name)
            item.columns = [
                dict(r)
                for r in connection.execute(
                    "SELECT * FROM pragma_table_xinfo(?) LIMIT 201", (name,)
                )
            ]
            item.foreign_keys = [
                dict(r)
                for r in connection.execute(
                    "SELECT * FROM pragma_foreign_key_list(?) LIMIT 201", (name,)
                )
            ]
            for index in connection.execute("SELECT * FROM pragma_index_list(?) LIMIT 51", (name,)):
                if len(item.indexes) >= 50:
                    result.truncated = True
                    break
                entry = dict(index)
                entry["columns"] = [
                    dict(r)
                    for r in connection.execute(
                        "SELECT * FROM pragma_index_xinfo(?) LIMIT 201", (entry["name"],)
                    )
                ]
                result.truncated |= len(entry["columns"]) > 200
                entry["columns"] = entry["columns"][:200]
                item.indexes.append(entry)
            result.truncated |= len(item.columns) > 200 or len(item.foreign_keys) > 200
            item.columns = item.columns[:200]
            item.foreign_keys = item.foreign_keys[:200]
            result.tables.append(item)
    return result


# Keep database status behavior consistent across callers.
def database_status(
    project: Project,
    database: str | None = None,
    integrity: Literal["none", "quick", "full"] = "none",
) -> DatabaseStatus:
    if integrity not in {"none", "quick", "full"}:
        raise ValueError("Invalid integrity mode")
    path = database_path(project, database)
    result = DatabaseStatus(
        project_id=project.id,
        path=path.relative_to(project.root).as_posix(),
        size_bytes=path.stat().st_size,
        integrity_mode=integrity,
    )
    wal = Path(str(path) + "-wal")
    if wal.is_file() and wal.resolve().is_relative_to(project.root):
        result.wal_bytes = wal.stat().st_size
    try:
        with open_database(path) as connection:
            for name in (
                "journal_mode",
                "user_version",
                "page_size",
                "page_count",
                "freelist_count",
            ):
                result.statistics[name] = connection.execute("PRAGMA " + name).fetchone()[0]
            if integrity != "none":
                pragma = "quick_check" if integrity == "quick" else "integrity_check"
                result.integrity = [
                    str(row[0])[:300] for row in connection.execute("PRAGMA " + pragma + "(20)")
                ]
                result.healthy = result.integrity == ["ok"]
    except sqlite3.DatabaseError as exc:
        result.warnings.append(f"SQLite inspection incomplete: {exc}")
        result.healthy = None
    return result
