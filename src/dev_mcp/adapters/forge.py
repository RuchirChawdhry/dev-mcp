"""Small read-only facade over the user's authenticated gh and tea CLIs."""

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlsplit

from ..adapter_models import AdapterCapability
from ..config import load_project
from ..forge_models import (
    ActionRun,
    ActionRuns,
    ForgeTarget,
    Issue,
    Issues,
    IssueState,
    RunLimit,
    RunScope,
)
from ..models import Project

SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
HOST = re.compile(r"[A-Za-z0-9.-]+")
MAX_ACCOUNT_REPOS = 100


# Check slug before using the result.
def valid_slug(value: str) -> bool:
    return bool(SLUG.fullmatch(value)) and all(
        part not in {".", ".."} and not part.startswith("-") for part in value.split("/")
    )


# Keep target behavior consistent across callers.
def target(project: Project) -> ForgeTarget:
    if project.git is None:
        raise ValueError("Project has no Git repository")
    git = shutil.which("git")
    if not git:
        raise ValueError("Git is not installed")
    config = load_project(project.root)
    remote = config.forge_remote
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", remote) or remote.startswith("-"):
        raise ValueError("Invalid forge remote name")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        proc = subprocess.run(
            [git, "config", "--get", f"remote.{remote}.url"],
            cwd=project.git.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Unable to inspect Git remote") from None
    if proc.returncode:
        raise ValueError("Configured Git remote is missing")
    raw = proc.stdout.strip()
    if "://" in raw:
        try:
            parsed = urlsplit(raw)
            host, path = parsed.hostname, parsed.path.strip("/")
            if parsed.scheme not in {"http", "https", "ssh", "git"}:
                raise ValueError
        except ValueError:
            raise ValueError("Unsupported Git remote URL") from None
    else:
        match = re.fullmatch(r"(?:[^@\s]+@)?([A-Za-z0-9.-]+):([^\s]+)", raw)
        if not match:
            raise ValueError("Unsupported Git remote URL")
        host, path = match.groups()
        path = path.strip("/")
    path = path.removesuffix(".git")
    if not host or not HOST.fullmatch(host) or not valid_slug(path):
        raise ValueError("Remote must identify a forge host and owner/repository")
    host = host.lower()
    provider = config.forge_provider
    if provider is None:
        if host == "github.com":
            provider = "github"
        elif host in {"git.local", "gitea.com", "gitea.cn"}:
            provider = "gitea"
        else:
            raise ValueError("Unknown forge host; configure forge_provider in .dev-mcp.yml")
    return ForgeTarget(provider=provider, host=host, repository=path, remote=remote)


class ForgeAdapter:
    # Keep capability behavior consistent across callers.
    def capability(self, project: Project) -> AdapterCapability | None:
        try:
            forge = target(project)
        except ValueError:
            return None
        return AdapterCapability(
            name=forge.provider,
            operations=["recent_runs", "failing_runs", "list_issues"],
            evidence=[f"{forge.host}/{forge.repository}"],
        )


# Keep cli json behavior consistent across callers.
def cli_json(project: Project, forge: ForgeTarget, endpoint: str):
    name = "gh" if forge.provider == "github" else "tea"
    executable = shutil.which(name)
    if not executable:
        raise ValueError(f"{name} is not installed; install and authenticate it first")
    if name == "gh":
        args = [executable, "api", "--hostname", forge.host, "--method", "GET", endpoint]
    else:
        args = [executable, "api", "--remote", forge.remote, "--method", "GET", "/" + endpoint]
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GH_PROMPT_DISABLED="1", GH_PAGER="cat", GIT_TERMINAL_PROMPT="0", NO_COLOR="1")
    try:
        proc = subprocess.run(
            args,
            cwd=project.git.root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(f"{name} request failed or timed out") from None
    if proc.returncode:
        # Never echo CLI stderr or credentials/remote URLs.
        raise ValueError(
            f"{name} request failed (exit {proc.returncode}); check login, permissions and server API support"
        )
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise ValueError(f"{name} did not return valid JSON") from None


# Keep run rows behavior consistent across callers.
def run_rows(payload, repo: str | None) -> list[ActionRun]:
    if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
        raise ValueError("Unexpected workflow run response")
    result = []
    for row in payload["workflow_runs"]:
        repository = row.get("repository") or {}
        slug = repo or repository.get("full_name")
        if not isinstance(slug, str) or not valid_slug(slug):
            raise ValueError("Workflow run has no repository identity")
        status = str(row.get("status") or "unknown")
        conclusion = row.get("conclusion") or None
        if not conclusion and status in {
            "success",
            "failure",
            "cancelled",
            "skipped",
            "neutral",
            "timed_out",
        }:
            conclusion = status
            status = "completed"
        result.append(
            ActionRun(
                repository=slug,
                id=row["id"],
                workflow=str(row.get("name") or row.get("display_title") or row.get("path") or "")[
                    :200
                ],
                branch=row.get("head_branch"),
                status=status,
                conclusion=conclusion,
                created_at=row.get("created_at"),
                url=row.get("html_url"),
            )
        )
    return result


# Keep repo runs behavior consistent across callers.
def repo_runs(
    project: Project, forge: ForgeTarget, repo: str, limit: int, failed: bool
) -> list[ActionRun]:
    if not valid_slug(repo):
        raise ValueError("Invalid repository identity")
    page = "per_page" if forge.provider == "github" else "limit"
    endpoint = f"repos/{repo}/actions/runs?{page}={limit}" + ("&status=failure" if failed else "")
    return run_rows(cli_json(project, forge, endpoint), repo)


# Keep action runs behavior consistent across callers.
def action_runs(
    project: Project, scope: RunScope = "repo", limit: RunLimit = 5, failed: bool = False
) -> ActionRuns:
    if scope not in {"repo", "account"} or limit not in {1, 5}:
        raise ValueError("scope must be repo/account and limit must be 1 or 5")
    forge = target(project)
    result = ActionRuns(project_id=project.id, forge=forge, scope=scope, failed_only=failed)
    if scope == "repo":
        runs = repo_runs(project, forge, forge.repository, limit, failed)
        result.repositories_checked = 1
    elif forge.provider == "gitea":
        endpoint = f"user/actions/runs?limit={limit}" + ("&status=failure" if failed else "")
        runs = run_rows(cli_json(project, forge, endpoint), None)
    else:
        # GitHub has no single account-wide Actions listing. Query owned repos,
        # including private repositories visible to the current gh login.
        payload = cli_json(
            project, forge, "user/repos?affiliation=owner&sort=pushed&direction=desc&per_page=100"
        )
        if not isinstance(payload, list):
            raise ValueError("Unexpected account repository response")
        repos = list(
            dict.fromkeys(
                row["full_name"]
                for row in payload[:MAX_ACCOUNT_REPOS]
                if isinstance(row.get("full_name"), str) and valid_slug(row["full_name"])
            )
        )
        if len(payload) >= MAX_ACCOUNT_REPOS:
            result.truncated = True
            result.warnings.append(
                "Account scan capped at 100 recently pushed owned repositories; results may be incomplete."
            )
        runs = []
        result.repositories_checked = 0
        failed_count = 0
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [
                pool.submit(repo_runs, project, forge, repo, limit, failed) for repo in repos
            ]
            for future in as_completed(futures):
                try:
                    runs.extend(future.result())
                    result.repositories_checked += 1
                except ValueError:
                    failed_count += 1
        if failed_count:
            result.truncated = True
            result.warnings.append(
                f"{failed_count} repository run requests failed; results are partial."
            )
    if failed:
        runs = [row for row in runs if row.conclusion == "failure"]
    result.runs = sorted(runs, key=lambda row: (row.created_at or "", row.id), reverse=True)[:limit]
    return result


# List issues in a single reusable operation.
def list_issues(project: Project, state: IssueState = "open", limit: int = 10) -> Issues:
    if state not in {"open", "closed", "all"} or not 1 <= limit <= 20:
        raise ValueError("Invalid issue state or limit (1–20)")
    forge = target(project)
    result = Issues(project_id=project.id, forge=forge)
    if forge.provider == "github":
        # REST issues include PRs; fetch bounded pages and explicitly exclude them.
        for page in range(1, 4):
            rows = cli_json(
                project,
                forge,
                f"repos/{forge.repository}/issues?state={state}&sort=updated&direction=desc&per_page=100&page={page}",
            )
            if not isinstance(rows, list):
                raise ValueError("Unexpected issue response")
            for row in rows:
                if "pull_request" not in row:
                    result.issues.append(issue_row(row))
                    if len(result.issues) >= limit:
                        return result
            if len(rows) < 100:
                return result
        result.truncated = True
        result.warnings.append("Issue scan capped at three pages.")
    else:
        rows = cli_json(
            project,
            forge,
            f"repos/{forge.repository}/issues?state={state}&type=issues&limit={limit}",
        )
        if not isinstance(rows, list):
            raise ValueError("Unexpected issue response")
        result.issues = [issue_row(row) for row in rows if not row.get("pull_request")][:limit]
    return result


# Keep issue row behavior consistent across callers.
def issue_row(row) -> Issue:
    labels = [
        item.get("name", "") if isinstance(item, dict) else str(item)
        for item in row.get("labels", [])
    ]
    return Issue(
        number=row["number"],
        title=str(row.get("title", ""))[:300],
        state=str(row.get("state", "")),
        labels=labels[:15],
        updated_at=row.get("updated_at"),
        url=row.get("html_url"),
    )
