"""Regression tests for event-driven indexing and bounded source processing."""

import shutil
import subprocess
from threading import Event

import pytest

from dev_mcp import indexing
from dev_mcp.index_daemon import run_index_daemon
from dev_mcp.index_watch import ProjectWatcher


# Make repository-wide work fail immediately during a normal notification.
def test_edit_uses_only_changed_path(service, make_project, monkeypatch):
    root = make_project("events")
    target = root / "one.py"
    target.write_text("def before(): pass\n", encoding="utf-8")
    project = service.resolve(str(root))
    indexing.refresh(service.index, project)
    watcher = ProjectWatcher(service.index, project)

    # Reject an unexpected inventory or configuration reload.
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected full inventory or configuration reload")

    monkeypatch.setattr(indexing, "scan", unexpected)
    monkeypatch.setattr("dev_mcp.index_watch.load_project", unexpected)
    target.write_text("def after(): pass\n", encoding="utf-8")
    result = watcher.apply({(2, str(target))})
    assert result.updated == 1
    assert service.search_symbols(str(root), "after", refresh_index=False).hits
    target.unlink()
    assert watcher.apply({(3, str(target))}).deleted == 1


# Preserve identical chunks and definitions after a body-only edit.
def test_preserve_derived_rows(service, make_project):
    root = make_project("derived")
    source = root / "one.py"
    source.write_text("def f():\n    return 1\n" + "# padding\n" * 50, encoding="utf-8")
    project = service.resolve(str(root))
    indexing.refresh(service.index, project)

    # Read the row IDs to detect unnecessary replacement.
    def ids():
        with service.index.connect() as db:
            return [
                tuple(row)
                for row in db.execute(
                    "SELECT chunks.id,chunks.line FROM chunks JOIN files ON files.id=chunks.file_id "
                    "WHERE files.project_id=? AND files.path='one.py' ORDER BY chunks.line",
                    (project.id,),
                )
            ]

    before = ids()
    source.write_text("def f():\n    return 2\n" + "# padding\n" * 50, encoding="utf-8")
    ProjectWatcher(service.index, project).apply({(2, str(source))})
    assert ids() == before


# Reuse parser output across projects while preserving project-specific rows.
def test_cross_project_parse_cache(service, make_project, monkeypatch):
    a = make_project("cache-a")
    b = make_project("cache-b")
    for root in (a, b):
        (root / "module.py").write_text("def cached(): pass\n", encoding="utf-8")
    service.index_refresh(str(a))
    original = indexing.extract_symbols

    # The identical Python module must come from the persistent cache.
    def extract(text, path, language):
        if path == "module.py":
            pytest.fail("Identical source parsed twice")
        return original(text, path, language)

    monkeypatch.setattr(indexing, "extract_symbols", extract)
    service.index_refresh(str(b))
    assert service.search_symbols(str(b), "cached", refresh_index=False).hits


# Index beyond adapter caps and recover after a committed batch is interrupted.
def test_progressive_resume(service, make_project, monkeypatch):
    root = make_project("progressive")
    for i in range(4):
        (root / f"module_{i}.py").write_text(f"def fn_{i}(): pass\n", encoding="utf-8")
    monkeypatch.setattr(indexing, "MAX_FILES", 1)
    original = indexing.batches

    # Simulate an interruption after exactly one committed file batch.
    def interrupted(candidates):
        for candidate in candidates:
            yield [candidate]
            raise RuntimeError("interrupted")

    monkeypatch.setattr(indexing, "batches", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        service.index_refresh(str(root))
    assert service.index_stats(str(root), live=False).files == 1
    monkeypatch.setattr(indexing, "batches", original)
    result = service.index_refresh(str(root))
    assert result.stats.complete and result.stats.files >= 6
    assert result.unchanged == 1


# Keep Git ignores authoritative without running ls-files for ordinary additions.
@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_git_notification_membership(service, make_project, monkeypatch):
    root = make_project("git-events")
    subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
    (root / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    project = service.resolve(str(root))
    indexing.refresh(service.index, project)
    watcher = ProjectWatcher(service.index, project)

    # The incremental Git ignore check must not enumerate the repository.
    def unexpected(*args, **kwargs):
        pytest.fail("Git inventory unexpectedly invoked")

    monkeypatch.setattr(indexing, "git_paths", unexpected)
    allowed = root / "allowed.py"
    ignored = root / "ignored.py"
    allowed.write_text("def visible(): pass\n", encoding="utf-8")
    ignored.write_text("def invisible(): pass\n", encoding="utf-8")
    watcher.apply({(1, str(allowed)), (1, str(ignored))})
    assert service.search_symbols(str(root), "visible", refresh_index=False).hits
    assert not service.search_symbols(str(root), "invisible", refresh_index=False).hits


# Discover a new Git root from notifications without periodic workspace scans.
@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_workspace_daemon_discovers_new_repo(service, tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    root = workspace / "new"

    # Simulate a directory arriving after the initial workspace discovery.
    def notifications(*args, **kwargs):
        root.mkdir()
        subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
        (root / "one.py").write_text("def discovered(): pass\n", encoding="utf-8")
        yield {(1, str(root)), (1, str(root / ".git"))}

    monkeypatch.setattr("dev_mcp.index_daemon.watch", notifications)
    run_index_daemon(service, [workspace], Event())
    assert service.search_symbols(str(root), "discovered", refresh_index=False).hits
    assert any(project.root == root for project in service.list_projects())
