"""Integration coverage for the central database and independent catalog/workers."""

import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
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
    refs = service.find_references(project.id, "changed")
    assert refs.method == "ast"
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


# Verify the actual JS/TS worker runtime and all three file-level parsers.
def test_js_ast_engine():
    path = os.environ.get("DEV_MCP_TEST_JS_WORKER")
    if not path:
        pytest.skip("Install the JS worker and set DEV_MCP_TEST_JS_WORKER")
    result = analyze(
        "typescript",
        "example.ts",
        "import { x } from './dep'; export function run(n: number) { return x(n); }",
        path,
    )
    assert result["engine"] == "oxc+tsquery+ast-grep"
    assert any(row["name"] == "run" for row in result["symbols"])
    assert any(row["name"] == "./dep" for row in result["imports"])
    assert any(row["name"] == "x" for row in result["calls"])
    svelte = analyze(
        "svelte", "Panel.svelte", "<script lang='ts'>let x = 1;</script><p>{x}</p>", path
    )
    assert any(row["kind"] == "component" for row in svelte["symbols"])


# Verify PowerShell's own AST and PSScriptAnalyzer produce actual results.
def test_powershell_ast_engine():
    if not os.environ.get("DEV_MCP_TEST_PSSA"):
        pytest.skip("Install PSScriptAnalyzer and set DEV_MCP_TEST_PSSA")
    result = analyze("powershell", "example.ps1", "function Get-Example { Write-Host 'hello' }")
    assert result["engine"] == "powershell-ast+PSScriptAnalyzer"
    assert any(row["name"] == "Get-Example" for row in result["symbols"])
    assert any(row["name"] == "Write-Host" for row in result["references"])
    assert isinstance(result["diagnostics"], list)


# Require opt-in and global trust before Knip may load project configuration.
def test_knip_worker(service, git_project, binary):
    from dev_mcp import knip_worker

    path = os.environ.get("DEV_MCP_TEST_JS_WORKER")
    if not path:
        pytest.skip("Install the JS worker and set DEV_MCP_TEST_JS_WORKER")
    (git_project / "package.json").write_text(
        '{"name":"fixture","type":"module","scripts":{"start":"node index.js"}}', encoding="utf-8"
    )
    (git_project / "index.js").write_text("console.log('hello');\n", encoding="utf-8")
    (git_project / ".dev-mcp.yml").write_text("index_knip: true\n", encoding="utf-8")
    assert catalog_once(service, binary, [git_project.parent])
    assert knip_worker.report(service, str(git_project)).state == "missing"
    service.configuration.write_text(
        "trusted_projects:\n  - " + json.dumps(str(git_project)) + "\n"
    )
    assert catalog_once(service, binary, [git_project.parent])
    assert knip_worker.report(service, str(git_project)).state == "queued"
    knip_worker.drain(service, path, once=True)
    assert knip_worker.report(service, str(git_project)).state == "done"
    with service.index.connect(write=True) as db:
        db.execute("DELETE FROM service_state")


# Prevent automatic service installation from modifying real user configuration in tests.
def test_service_unit_dry_run(service, binary, tmp_path, monkeypatch):
    if sys.platform != "linux":
        pytest.skip("systemd user unit")
    from dev_mcp import service_manager

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(service_manager, "installed_executable", lambda: "/tmp/dev-mcp")
    planned = service_manager.install(binary, dry_run=True)
    assert planned.action == "planned"
    assert not planned.path.exists()
    installed = service_manager.install(binary, start=False)
    text = installed.path.read_text()
    assert "ExecStart=" in text and "service" in text and "Restart=on-failure" in text
    assert str(service.registry.path) in text
    assert not service_manager.install(binary, start=False).changed


# Keep the supervisor alive across edits and prove workers publish new results automatically.
def test_continuous_service_refresh(service, git_project, binary):
    if sys.platform != "linux":
        pytest.skip("POSIX service process lifecycle")
    command = [
        sys.executable,
        "-m",
        "dev_mcp",
        "service",
        "run",
        "--indexer",
        binary,
        "--root",
        str(git_project.parent),
        "--interval",
        "5",
    ]

    # Wait for observable state instead of relying on a fixed startup delay.
    def await_symbol(name):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            assert child.poll() is None
            if (
                service.index.active()
                and service.search_symbols(str(git_project), name, refresh_index=False).hits
            ):
                return
            time.sleep(0.2)
        pytest.fail("Continuous service did not publish " + name)

    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        try:
            await_symbol("indexed")
            (git_project / "logic.py").write_text("def continuous_edit(): pass\n", encoding="utf-8")
            await_symbol("continuous_edit")
            assert not service.search_symbols(str(git_project), "indexed", refresh_index=False).hits
        finally:
            child.terminate()
            child.wait(timeout=30)
    assert not status(service).active


# A changed-file batch must never enumerate the entire Git inventory.
def test_catalog_path_delta(service, git_project, binary, monkeypatch):
    from dev_mcp.background import catalog_projects, changed_projects, dispatch_catalog

    roots = [git_project.parent]
    initial = catalog_projects(service, roots)
    assert dispatch_catalog(service, binary, initial)
    projects = {Path(item["Root"]): item for item in initial}
    path = git_project / "logic.py"
    path.write_text("def delta_only(): pass\n", encoding="utf-8")

    # Reject any workspace rediscovery or policy parsing for a normal edit.
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected workspace discovery or YAML reload")

    monkeypatch.setattr("dev_mcp.background.catalog_projects", unexpected)
    monkeypatch.setattr("dev_mcp.background.load_project", unexpected)
    pending = changed_projects(service, roots, projects, {(2, str(path))})
    assert pending[0]["Paths"] == ["logic.py"]
    assert dispatch_catalog(service, binary, pending)
    assert service.search_code(str(git_project), "delta_only", refresh_index=False).hits
    assert not service.search_code(str(git_project), "indexed", refresh_index=False).hits


# Cache identical parser inputs across projects without sharing their symbol rows.
def test_analysis_cache_cross_project(service, git_project, binary, monkeypatch):
    from dev_mcp import worker

    peer = git_project.parent / "peer"
    peer.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=peer, check=True)
    (peer / "logic.py").write_bytes((git_project / "logic.py").read_bytes())
    assert catalog_once(service, binary, [git_project.parent])
    original = worker.analyze
    calls = []

    # Count actual parser calls rather than relying on elapsed time.
    def counted(language, path, text, js_worker=None):
        calls.append(path)
        return original(language, path, text, js_worker)

    monkeypatch.setattr(worker, "analyze", counted)
    drain(service.index, "python", once=True)
    assert calls.count("logic.py") == 1
    assert service.search_symbols(str(peer), "indexed", refresh_index=False).hits
    assert service.search_symbols(str(git_project), "indexed", refresh_index=False).hits


# Keep FTS records for unchanged chunks when a single chunk changes.
def test_catalog_preserves_chunks(service, git_project, binary):
    path = git_project / "logic.py"
    path.write_text("def first(): pass\n" + "# stable\n" * 85, encoding="utf-8")
    assert catalog_once(service, binary, [git_project.parent])
    with service.index.connect(write=True) as db:
        db.execute("CREATE TABLE chunk_audit(action TEXT,line INTEGER)")
        db.execute(
            "CREATE TRIGGER audit_chunk_update AFTER UPDATE ON chunks "
            "BEGIN INSERT INTO chunk_audit VALUES('update',new.line); END"
        )
        db.execute(
            "CREATE TRIGGER audit_chunk_delete AFTER DELETE ON chunks "
            "BEGIN INSERT INTO chunk_audit VALUES('delete',old.line); END"
        )
    path.write_text("def other(): pass\n" + "# stable\n" * 85, encoding="utf-8")
    assert catalog_once(service, binary, [git_project.parent])
    with service.index.connect() as db:
        assert [tuple(row) for row in db.execute("SELECT * FROM chunk_audit")] == [("update", 1)]


# Verify that Git's full inventory is not executed for a new or modified source file.
def test_git_delta_without_inventory(service, git_project, binary, tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("POSIX Git invocation guard")
    from dev_mcp.background import catalog_projects, dispatch_catalog

    items = catalog_projects(service, [git_project.parent])
    assert dispatch_catalog(service, binary, items)
    real_git = shutil.which("git")
    shim = tmp_path / "git-shim"
    shim.mkdir()
    executable = shim / "git"
    executable.write_text(
        '#!/bin/sh\ncase " $* " in *" ls-files "*) exit 99;; esac\n'
        + f'exec {shlex.quote(real_git)} "$@"\n',
        encoding="utf-8",
    )
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ["PATH"])
    (git_project / "logic.py").write_text("def changed_delta(): pass\n", encoding="utf-8")
    (git_project / "new.py").write_text("def new_delta(): pass\n", encoding="utf-8")
    (git_project / "ignored.py").write_text("def ignored_delta(): pass\n", encoding="utf-8")
    assert dispatch_catalog(
        service, binary, [{**items[0], "Paths": ["logic.py", "new.py", "ignored.py"]}]
    )
    assert service.search_code(str(git_project), "changed_delta", refresh_index=False).hits
    assert service.search_code(str(git_project), "new_delta", refresh_index=False).hits
    assert not service.search_code(str(git_project), "ignored_delta", refresh_index=False).hits


# Force a second-batch failure and prove the first batch remains committed and reusable.
def test_catalog_resumes_committed_batches(service, git_project, binary):
    for index in range(132):
        (git_project / f"source_{index}.py").write_text(
            f"def function_{index}(): pass\n", encoding="utf-8"
        )
    with service.index.connect(write=True) as db:
        db.execute(
            "CREATE TRIGGER interrupt_catalog BEFORE INSERT ON files "
            "WHEN (SELECT count(*) FROM files)>=128 "
            "BEGIN SELECT RAISE(ABORT,'interrupted batch'); END"
        )
    assert not catalog_once(service, binary, [git_project])
    with service.index.connect(write=True) as db:
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] == 128
        assert not db.execute("SELECT complete FROM indexed_projects").fetchone()[0]
        db.execute("DROP TRIGGER interrupt_catalog")
    assert catalog_once(service, binary, [git_project])
    with service.index.connect() as db:
        assert db.execute("SELECT count(*) FROM files").fetchone()[0] >= 132
        assert db.execute("SELECT complete FROM indexed_projects").fetchone()[0]


# Verify repeated catalog requests keep the same Go process alive.
def test_persistent_catalog_session(service, git_project, binary):
    from dev_mcp.background import CatalogSession, catalog_projects, dispatch_catalog

    projects = catalog_projects(service, [git_project])
    session = CatalogSession(service, binary)
    try:
        assert dispatch_catalog(service, binary, projects, session)
        pid = session.process.pid
        (git_project / "logic.py").write_text("def persistent_delta(): pass\n", encoding="utf-8")
        assert dispatch_catalog(
            service, binary, [{**projects[0], "Paths": ["logic.py"]}], session
        )
        assert session.process.pid == pid
        assert service.search_code(str(git_project), "persistent_delta", refresh_index=False).hits
    finally:
        session.close()


# Discover repositories introduced after startup using only the notified subtree.
def test_new_repository_notification(service, git_project, binary, monkeypatch):
    from dev_mcp import background

    roots = [git_project.parent]
    projects = {
        Path(item["Root"]): item for item in background.catalog_projects(service, roots)
    }
    original = background.catalog_projects
    peer = git_project.parent / "new-repo"
    peer.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=peer, check=True)
    (peer / "logic.py").write_text("def new_repository(): pass\n", encoding="utf-8")

    # Reject a scan of the complete workspace during repository discovery.
    def scoped_discovery(service, roots=None):
        assert roots == [peer]
        return original(service, roots)

    monkeypatch.setattr(background, "catalog_projects", scoped_discovery)
    pending = background.changed_projects(service, roots, projects, {(1, str(peer / ".git"))})
    assert [item["Root"] for item in pending] == [str(peer)]
    assert background.dispatch_catalog(service, binary, pending)
    assert service.search_code(str(peer), "new_repository", refresh_index=False).hits
    assert background.changed_projects(service, roots, projects, set()) == []
