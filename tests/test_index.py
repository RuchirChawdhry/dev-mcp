import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from dev_mcp.service import DevelopmentService


# Guard index incremental updates deletes and force against regressions.
def test_index_incremental_updates_deletes_and_force(service, make_project):
    root = make_project("incremental")
    source = root / "download.py"
    source.write_text("def old_function():\n    return 'originaltoken'\n", encoding="utf-8")
    assert service.index_stats(str(root)).freshness == "missing"
    first = service.index_refresh(str(root))
    assert first.added >= 3
    assert first.stats.symbols == 1
    assert service.index_stats(str(root)).freshness == "fresh"
    again = service.index_refresh(str(root))
    assert again.unchanged == first.stats.files
    assert again.updated == again.added == again.deleted == 0
    previous = source.stat()
    source.write_text("def new_function():\n    return 'replacedtoken'\n", encoding="utf-8")
    os.utime(source, ns=(previous.st_atime_ns, previous.st_mtime_ns + 1_000_000_000))
    assert service.index_stats(str(root)).freshness == "stale"
    update = service.index_refresh(str(root))
    assert update.updated == 1
    assert not service.search_code(str(root), "originaltoken", refresh_index=False).hits
    assert service.search_code(str(root), "replacedtoken", refresh_index=False).hits
    assert not service.search_symbols(str(root), "old_function").hits
    assert service.search_symbols(str(root), "new_function").hits
    before = source.stat()
    source.write_text("def new_function():\n    return 'same_size_tok'\n", encoding="utf-8")
    assert source.stat().st_size == before.st_size
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    forced = service.index_refresh(str(root), force=True)
    assert forced.updated >= 1
    assert service.search_code(str(root), "same_size_tok", refresh_index=False).hits
    destination = root / "renamed.py"
    source.rename(destination)
    result = service.index_refresh(str(root))
    assert (result.added, result.deleted) == (1, 1)
    assert service.search_symbols(str(root), "new_function").hits[0].path == destination.name
    destination.unlink()
    assert service.index_refresh(str(root)).deleted == 1
    assert not service.search_code(str(root), "same_size_tok").hits
    assert service.index_clear(str(root)).freshness == "missing"
    assert not service.search_code(str(root), "same_size_tok", refresh_index=False).hits


# Guard ranked retrieval and scope against regressions.
def test_ranked_retrieval_and_scope(service, make_project):
    first = make_project("first-index")
    second = make_project("second-index")
    third = make_project("unregistered-index")
    for root, token in ((first, "alpha"), (second, "beta"), (third, "gamma")):
        (root / "logic.py").write_text(
            f"def common_identifier():\n    return '{token} transfer'\n", encoding="utf-8"
        )
    a = service.register_project(str(first))
    b = service.register_project(str(second))
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda root: service.index_refresh(str(root)), [first, second]))
    service.index_refresh(str(third))
    peer = DevelopmentService()
    result = peer.search_across_projects("common_identifier")
    assert {hit.project_id for hit in result.hits} == {a.id, b.id}
    assert result.warnings
    single = peer.search_code(a.id, "transfer")
    assert {hit.project_id for hit in single.hits} == {a.id}
    assert single.hits[0].line == 1
    assert "alpha" in single.hits[0].snippet
    service.unregister_project(b.id)
    assert {hit.project_id for hit in peer.search_across_projects("transfer").hits} == {a.id}
    with pytest.raises(ValueError):
        peer.search_code(a.id, "!!!")
    with pytest.raises(ValueError):
        peer.search_code(a.id, "transfer", limit=0)


# Guard symbols references and related tests against regressions.
def test_symbols_references_and_related_tests(service, make_project):
    root = make_project("symbols")
    (root / "engine.py").write_text(
        "type TransferId = int\n\nclass Engine:\n    async def download_file(self):\n"
        "        return 1\n\ndef download_file_extra():\n    return 2\n",
        encoding="utf-8",
    )
    (root / "Dashboard.svelte").write_text(
        "<script lang='ts'>\ninterface Transfer { id: number }\n"
        "export function renderProgress() {}\n</script>\n<h1>Downloads</h1>",
        encoding="utf-8",
    )
    (root / "Panel.tsx").write_text("export function Panel() { return null; }\n", encoding="utf-8")
    (root / "types.ts").write_text("export type JobId = string;\n", encoding="utf-8")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_engine.py").write_text(
        "def test_download():\n    assert download_file() == 1\n",
        encoding="utf-8",
    )
    (tests / "ui.spec.ts").write_text(
        "test('download UI', async () => {\n  download_file();\n});\n", encoding="utf-8"
    )
    service.index_refresh(str(root))
    hits = service.search_symbols(str(root), "download_file").hits
    assert hits[0].qualified_name == "Engine.download_file"
    assert hits[0].method == "ast" and hits[0].line == 4 and hits[0].end_line == 5
    assert {hit.name for hit in service.search_symbols(str(root), kind="component").hits} == {
        "Dashboard",
        "Panel",
    }
    assert {hit.name for hit in service.search_symbols(str(root), kind="type").hits} == {
        "TransferId",
        "JobId",
    }
    assert service.search_symbols(str(root), kind="interface").hits[0].name == "Transfer"
    assert {hit.name for hit in service.search_symbols(str(root), kind="test").hits} == {
        "test_download",
        "download UI",
    }
    refs = service.find_references(str(root), "download_file")
    assert len(refs.hits) == 3
    assert not any("download_file_extra" in hit.snippet for hit in refs.hits)
    related = service.find_related_tests(str(root), "download_file")
    assert {hit.test_name for hit in related.hits} == {"test_download", "download UI"}
    assert related.method == "lexical"
    assert service.find_references(str(root), "download_file", limit=1).truncated


# Guard git ignored excluded and symlink sources against regressions.
@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_git_ignored_excluded_and_symlink_sources(service, make_project, tmp_path):
    root = make_project("git-index")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    (root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (root / "ignored.py").write_text("ignoredtoken", encoding="utf-8")
    (root / "credentials.py").write_text("secretvaluetoken", encoding="utf-8")
    (root / "include.py").write_text("includedtoken", encoding="utf-8")
    (root / "omit.py").write_text("omittedtoken", encoding="utf-8")
    (root / ".dev-mcp.yml").write_text("index_exclude: [omit.py]\n", encoding="utf-8")
    outside = tmp_path / "external.py"
    outside.write_text("outsidetoken", encoding="utf-8")
    try:
        (root / "link.py").symlink_to(outside)
    except OSError:
        pass
    service.index_refresh(str(root))
    for word in ("ignoredtoken", "secretvaluetoken", "omittedtoken", "outsidetoken"):
        assert not service.search_code(str(root), word, refresh_index=False).hits
    assert service.search_code(str(root), "includedtoken").hits
    (root / ".dev-mcp.yml").write_text("index_exclude: [omit.py, include.py]\n", encoding="utf-8")
    assert not service.search_code(str(root), "includedtoken").hits


# Guard foreground watcher against regressions.
def test_foreground_watcher(service, make_project):
    root = make_project("watch-index")

    # Keep change behavior consistent across callers.
    def change():
        time.sleep(0.5)
        (root / "watched.py").write_text("def watched_event(): pass\n", encoding="utf-8")

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(change)
        result = service.index_watch(str(root), seconds=2)
        future.result(timeout=5)
    assert result.refreshes >= 2
    # A write during watcher startup may be caught by final reconciliation instead.
    assert result.stats.freshness == "fresh"
    assert service.search_symbols(str(root), "watched_event", refresh_index=False).hits


# Guard cli and mcp search against regressions.
def test_cli_and_mcp_search(service, make_project):
    import asyncio

    from fastmcp import Client

    from dev_mcp.server import create_server

    root = make_project("search-api")
    (root / "one.py").write_text("def api_marker(): pass\n", encoding="utf-8")
    cli = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "search", "symbols", str(root), "api_marker", "--json"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    expected = json.loads(cli.stdout)
    assert expected["hits"][0]["name"] == "api_marker"

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            result = await client.call_tool(
                "search_symbols", {"project": str(root), "query": "api_marker"}
            )
            assert "api_marker" in str(result)
            assert expected["hits"][0]["project_id"] in str(result)

    asyncio.run(verify())


# Guard watcher notification path against regressions.
def test_watcher_notification_path(service, make_project, monkeypatch):
    root = make_project("watch-notification")

    # Keep notify behavior consistent across callers.
    def notify(*args, **kwargs):
        path = root / "notified.py"
        path.write_text("def notified(): pass\n", encoding="utf-8")
        yield {(1, str(path))}

    monkeypatch.setattr("dev_mcp.index_watch.watch", notify)
    result = service.index_watch(str(root), seconds=2)
    assert result.events == 1
    assert result.refreshes == 3
    assert service.search_symbols(str(root), "notified", refresh_index=False).hits
