import json
import shutil
import subprocess

import pytest

from dev_mcp.adapters import forge


# Keep forge project behavior consistent across callers.
@pytest.fixture
def forge_project(make_project):
    # Keep create behavior consistent across callers.
    def create(name, remote):
        root = make_project(name)
        subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", str(root), "remote", "add", "origin", remote],
            check=True,
            capture_output=True,
        )
        return root

    return create


# Keep run row behavior consistent across callers.
def run_row(id, repo="owner/project", status="completed", conclusion="success"):
    return {
        "id": id,
        "repository": {"full_name": repo},
        "name": "CI",
        "head_branch": "main",
        "status": status,
        "conclusion": conclusion,
        "created_at": f"2026-11-{id:02d}T00:00:00Z",
        "html_url": f"https://example.test/runs/{id}",
    }


# Keep fake cli behavior consistent across callers.
def fake_cli(monkeypatch, respond):
    original_run = subprocess.run
    original_which = shutil.which
    calls = []

    # Keep which behavior consistent across callers.
    def which(name):
        return name if name in {"gh", "tea"} else original_which(name)

    # Isolate execution from surrounding orchestration.
    def run(args, **kwargs):
        if args[0] not in {"gh", "tea"}:
            return original_run(args, **kwargs)
        assert args[1] == "api"
        assert args[args.index("--method") + 1] == "GET"
        assert kwargs["timeout"] == 12
        assert kwargs["stdin"] == subprocess.DEVNULL
        calls.append((args, kwargs["cwd"]))
        payload = respond(args[0], args[-1])
        if isinstance(payload, subprocess.CompletedProcess):
            return payload
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(forge.shutil, "which", which)
    monkeypatch.setattr(forge.subprocess, "run", run)
    return calls


# Guard github repo runs and issues against regressions.
def test_github_repo_runs_and_issues(service, forge_project, monkeypatch):
    root = forge_project("github", "git@github.com:owner/project.git")

    # Keep respond behavior consistent across callers.
    def respond(name, endpoint):
        assert name == "gh"
        if "/issues?" in endpoint:
            return [
                {"number": 10, "title": "PR", "pull_request": {}},
                {"number": 9, "title": "Issue", "state": "open", "labels": [{"name": "bug"}]},
            ]
        if "status=failure" in endpoint:
            return {"workflow_runs": [run_row(4, conclusion="failure")]}
        return {"workflow_runs": [run_row(2), run_row(3)]}

    calls = fake_cli(monkeypatch, respond)
    recent = service.recent_runs(str(root), limit=1)
    assert recent.forge.provider == "github"
    assert [row.id for row in recent.runs] == [3]
    assert service.failing_runs(str(root)).runs[0].conclusion == "failure"
    issues = service.list_issues(str(root))
    assert [issue.number for issue in issues.issues] == [9]
    assert issues.issues[0].labels == ["bug"]
    assert all(
        args[args.index("--hostname") + 1] == "github.com" and cwd == root for args, cwd in calls
    )


# Guard gitea repo and account against regressions.
def test_gitea_repo_and_account(service, forge_project, monkeypatch):
    root = forge_project("gitea", "http://git.local/owner/project.git")

    # Keep respond behavior consistent across callers.
    def respond(name, endpoint):
        assert name == "tea"
        if "/issues?" in endpoint:
            assert "type=issues" in endpoint
            return [{"number": 2, "title": "Fix", "state": "open"}]
        if "/user/actions/runs" in endpoint:
            return {"workflow_runs": [run_row(7, "owner/another", "failure", None)]}
        return {"workflow_runs": [run_row(6, status="success", conclusion=None)]}

    calls = fake_cli(monkeypatch, respond)
    assert service.recent_runs(str(root)).runs[0].conclusion == "success"
    result = service.failing_runs(str(root), scope="account", limit=1)
    assert result.runs[0].repository == "owner/another"
    assert result.runs[0].conclusion == "failure"
    assert service.list_issues(str(root)).issues[0].number == 2
    assert all(args[args.index("--remote") + 1] == "origin" and cwd == root for args, cwd in calls)


# Guard account aggregation and partial results against regressions.
def test_account_aggregation_and_partial_results(service, forge_project, monkeypatch):
    root = forge_project("account", "https://github.com/owner/project.git")

    # Keep respond behavior consistent across callers.
    def respond(name, endpoint):
        if endpoint.startswith("user/repos?"):
            assert "affiliation=owner" in endpoint
            return [
                {"full_name": "owner/old"},
                {"full_name": "owner/new"},
                {"full_name": "owner/fail"},
            ]
        if "owner/fail" in endpoint:
            return subprocess.CompletedProcess([], 1, stdout="", stderr="token=do-not-print")
        if "owner/new" in endpoint:
            return {"workflow_runs": [run_row(9, "owner/new"), run_row(5, "owner/new")]}
        return {"workflow_runs": [run_row(6, "owner/old")]}

    calls = fake_cli(monkeypatch, respond)
    result = service.recent_runs(str(root), scope="account")
    assert [row.id for row in result.runs] == [9, 6, 5]
    assert result.repositories_checked == 2
    assert result.truncated and result.warnings
    assert "do-not-print" not in result.model_dump_json()
    assert len(calls) == 4


# Guard unknown host and missing cli against regressions.
def test_unknown_host_and_missing_cli(service, forge_project, monkeypatch):
    root = forge_project("custom", "ssh://git@forge.example:2222/owner/project.git")
    with pytest.raises(ValueError, match="Unknown forge"):
        service.recent_runs(str(root))
    (root / ".dev-mcp.yml").write_text("forge_provider: gitea\n", encoding="utf-8")
    original_which = shutil.which
    monkeypatch.setattr(
        forge.shutil, "which", lambda name: None if name == "tea" else original_which(name)
    )
    with pytest.raises(ValueError, match="tea is not installed"):
        service.recent_runs(str(root))


# Guard errors do not expose credentials against regressions.
def test_errors_do_not_expose_credentials(service, forge_project, monkeypatch):
    root = forge_project("redaction", "https://user:secret-token@github.com/owner/project.git")
    fake_cli(
        monkeypatch, lambda *_: subprocess.CompletedProcess([], 1, stdout="", stderr="secret-token")
    )
    with pytest.raises(ValueError) as error:
        service.recent_runs(str(root))
    assert "secret-token" not in str(error.value)
    assert "check login" in str(error.value)
