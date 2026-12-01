import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from dev_mcp.config import load_global
from dev_mcp.discovery import find_root
from dev_mcp.service import DevelopmentService


# Guard discovery does not execute tasks against regressions.
def test_discovery_does_not_execute_tasks(service, make_project, monkeypatch):
    root = make_project("alpha")
    frontend = root / "frontend"
    frontend.mkdir()
    (frontend / "package.json").write_text('{"dependencies":{"svelte":"5"}}', encoding="utf-8")
    (root / ".copier-answers.yml").write_text(
        "_src_path: example/template\n_commit: v1\nenable_unused: false\n", encoding="utf-8"
    )

    # Keep forbidden behavior consistent across callers.
    def forbidden(*args, **kwargs):
        raise AssertionError("Static discovery executed a command")

    monkeypatch.setattr(subprocess, "run", forbidden)
    result = service.discover_projects(str(root))
    assert len(result.projects) == 1
    project = result.projects[0]
    assert project.stacks == ["fastapi", "javascript", "python", "svelte"]
    assert project.template_version == "v1"
    assert project.features == {"enable_unused": False}
    assert service.project_capabilities(str(root)).operations == {"check": "check"}
    assert {task.name for task in service.list_tasks(str(root)).tasks} == {"check", "private"}
    assert service.list_projects() == []


# Guard registry concurrent projects against regressions.
def test_registry_concurrent_projects(service, make_project):
    roots = [make_project(f"project-{i}") for i in range(8)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        projects = list(pool.map(lambda root: service.register_project(str(root)), roots))
        contexts = list(pool.map(lambda project: service.project_context(project.id), projects))
    assert [item.root for item in contexts] == roots
    assert len({item.id for item in contexts}) == len(roots)
    assert len(service.list_projects()) == len(roots)
    assert service.unregister_project(projects[0].id).removed
    assert len(service.list_projects()) == len(roots) - 1


# Guard duplicate names and live refresh against regressions.
def test_duplicate_names_and_live_refresh(service, make_project):
    first = make_project("duplicate", "first")
    second = make_project("duplicate", "second")
    a = service.register_project(str(first))
    b = service.register_project(str(second))
    assert a.id != b.id
    with pytest.raises(ValueError, match="Ambiguous"):
        service.project_context("duplicate")
    (first / ".dev-mcp.yml").write_text("name: renamed\n", encoding="utf-8")
    assert service.project_context(a.id).name == "renamed"
    assert service.project_context(str(second)).id == b.id


# Guard configuration roundtrip against regressions.
def test_configuration_roundtrip(service, tmp_path):
    path = service.configuration
    path.write_text(
        "# Preserve this comment\nschema_version: 1\nworkspaces: []\n", encoding="utf-8"
    )
    root = tmp_path / "workspace"
    root.mkdir()
    service.add_workspace(str(root))
    service.add_workspace(str(root))
    assert "# Preserve this comment" in path.read_text(encoding="utf-8")
    assert load_global(path).workspaces == [root]
    assert DevelopmentService().config.workspaces == [root]
    path.write_text("max_depth: -1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_global(path)


# Guard discovery limits and summary against regressions.
def test_discovery_limits_and_summary(service, make_project, tmp_path):
    root = make_project("alpha")
    make_project("beta")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "package.json").write_text("{}", encoding="utf-8")
    result = service.discover_projects(str(tmp_path), register=True)
    assert {item.name for item in result.projects} == {"alpha", "beta"}
    assert len(service.list_projects()) == 2
    assert service.project_structure(str(root), limit=1).truncated
    summary = service.context_summary(str(root))
    assert "external developer infrastructure" in summary.summary
    assert len(summary.summary) <= 2500


# Guard manifest mapping against regressions.
def test_manifest_mapping(service, make_project):
    root = make_project("alpha")
    (root / ".dev-mcp.yml").write_text(
        "tasks:\n  verify: check\n  invalid: private\n", encoding="utf-8"
    )
    result = service.project_capabilities(str(root))
    assert result.operations["verify"] == "check"
    assert "invalid" not in result.operations
    assert result.warnings


# Guard git worktrees against regressions.
@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_git_worktrees(service, tmp_path):
    # Keep git behavior consistent across callers.
    def git(*args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    root = tmp_path / "repo"
    root.mkdir()
    git("init", cwd=root)
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "--allow-empty",
        "-m",
        "initial",
        cwd=root,
    )
    worktree = tmp_path / "worktree"
    git("worktree", "add", "-b", "test-worktree", str(worktree), cwd=root)
    a = service.register_project(str(root))
    b = service.register_project(str(worktree))
    assert a.id != b.id
    assert a.git and not a.git.worktree
    assert b.git and b.git.worktree
    (worktree / "new.txt").write_text("new", encoding="utf-8")
    assert service.git_status(b.id).changes[0].path == "new.txt"
    assert service.git_status(a.id).total == 0
    assert find_root(worktree / "new.txt") == worktree


# Guard cli json against regressions.
def test_cli_json(service, make_project):
    root = make_project("cli")
    result = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "project", "context", str(root), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["name"] == "cli"
