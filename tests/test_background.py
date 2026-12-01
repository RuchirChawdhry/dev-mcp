"""Integration coverage for the central database and independent catalog/workers."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from dev_mcp.background import catalog_once, git_roots, status
from dev_mcp.index_store import IndexStore
from dev_mcp.worker import analyze, claim, drain, publish


# Create a real Git checkout with tracked and ignored source.
@pytest.fixture
def git_project(make_project):
    if not shutil.which("git"):
        pytest.skip("Git unavailable")
    root = make_project("catalog-fixture")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (root / "logic.py").write_text(
        "import os\n\ndef indexed():\n    return os.name\n", encoding="utf-8"
    )
    (root / "ignored.py").write_text("ignoredtoken", encoding="utf-8")
    (root / "omit.py").write_text("excludedtoken", encoding="utf-8")
    (root / ".dev-mcp.yml").write_text("index_exclude: [omit.py]\n", encoding="utf-8")
    return root


# Exercise the actual Go binary; never substitute a mock indexer.
@pytest.fixture
def binary():
    path = os.environ.get("DEV_MCP_TEST_INDEXER")
    if not path or not Path(path).is_file():
        pytest.skip("Build Go indexer and set DEV_MCP_TEST_INDEXER")
    return path


# Verify the legacy index migrates once, including FTS data.
def test_central_database_migration(service, make_project):
    root = make_project("migration")
    (root / "example.py").write_text("def migrated(): pass\n", encoding="utf-8")
    service.index_refresh(str(root))
    assert service.index.path == service.registry.path
    legacy = service.index.legacy
    with sqlite3.connect(service.index.path) as source, sqlite3.connect(legacy) as target:
        source.backup(target)
        source.execute("PRAGMA foreign_keys=ON")
        source.execute("DELETE FROM indexed_projects")
    reopened = IndexStore(service.registry.path)
    with reopened.connect() as db:
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] > 0
        assert (
            db.execute("SELECT count(*) FROM code_fts WHERE code_fts MATCH 'migrated'").fetchone()[
                0
            ]
            == 1
        )
    with reopened.connect(write=True) as db:
        db.execute("DELETE FROM indexed_projects")
    with IndexStore(service.registry.path).connect() as db:
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 0


# Verify automatic discovery of nested Git repositories without following symlinks.
def test_discovery_scope(git_project, tmp_path):
    hidden = tmp_path / ".hidden"
    hidden.mkdir()
    (hidden / ".git").mkdir()
    assert list(git_roots([tmp_path])) == [git_project]


# Parse declarations and references using actual Python and C/C++ AST engines.
def test_native_ast_engines():
    py = analyze(
        "python", "main.py", "import sys\nclass Engine:\n    def run(self): return sys.version\n"
    )
    assert any(row["qualified_name"] == "Engine.run" for row in py["symbols"])
    assert py["imports"] == [{"name": "sys", "line": 1}]
    cpp = analyze("cpp", "main.cpp", "class Engine { public: int run() { return 1; } };")
    assert cpp["engine"] == "tree-sitter-cpp"
    assert {row["name"] for row in cpp["symbols"]} >= {"Engine", "run"}


# Run the Go catalog and workers end-to-end, then verify updates and stale result rejection.
def test_catalog_and_workers(service, git_project, binary):
    assert catalog_once(service, binary, [git_project.parent])
    project = service.resolve(str(git_project))
    assert any(row.id == project.id for row in service.list_projects())
    assert service.search_code(project.id, "indexed").hits
    assert not service.search_code(project.id, "ignoredtoken").hits
    assert not service.search_code(project.id, "excludedtoken").hits
    assert not service.search_symbols(project.id, "indexed").hits
    job, source = claim(service.index, "python")
    assert "indexed" in source
    (git_project / "logic.py").write_text("def changed(): pass\n", encoding="utf-8")
    assert catalog_once(service, binary, [git_project.parent])
    assert not publish(service.index, job, "done", result=analyze("python", job["path"], source))
    drain(service.index, "python", once=True)
    assert service.search_symbols(project.id, "changed").hits
    assert not service.search_symbols(project.id, "indexed").hits
    (git_project / "logic.py").unlink()
    assert catalog_once(service, binary, [git_project.parent])
    assert not service.search_code(project.id, "changed").hits
    with service.index.connect(write=True) as db:
        db.execute("DELETE FROM service_state")


# Check CLI service lifecycle in one-shot mode and automatic workers.
def test_supervisor_once(service, git_project, binary):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "dev_mcp",
            "service",
            "run",
            "--indexer",
            binary,
            "--root",
            str(git_project.parent),
            "--once",
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    data = json.loads(result.stdout)
    assert data["jobs"]["done"] >= 1
    assert not status(service).active
    assert service.search_symbols(str(git_project), "indexed", refresh_index=False).hits
