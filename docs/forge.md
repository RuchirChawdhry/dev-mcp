# Forge intelligence

The forge adapter deliberately exposes only three read-only tools. It shells out to already installed and authenticated `gh` or `tea`; it does not implement a forge client, manage credentials, execute arbitrary API calls supplied by agents, download logs, rerun workflows or modify issues.

| MCP tool | CLI |
| --- | --- |
| recent_runs(project, scope, limit) | dev-mcp forge runs |
| failing_runs(project, scope, limit) | dev-mcp forge failures |
| list_issues(project, state, limit) | dev-mcp forge issues |

From the project directory (or supply a registered project ID/name/path):

```sh
dev-mcp forge runs --limit 1 --json
dev-mcp forge runs --limit 5 --json
dev-mcp forge runs --scope account --limit 5 --json
dev-mcp forge failures --limit 1 --json
dev-mcp forge failures --scope account --limit 5 --json
dev-mcp forge issues --json
```

The run limit is 1 or 5, with default 5. Failures are runs whose conclusion is failure (not cancelled or timed out). Results are newest-first, with repository, run ID, workflow, branch, status, conclusion, creation time and URL. Issues default to open, 10 results, with a maximum of 20; pull requests are excluded. No issue bodies, logs or credentials are returned.

## Routing

The selected project's origin remote is inspected without contacting it. GitHub.com uses `gh`; git.local, gitea.com and gitea.cn use `tea`. Other hosts require an explicit project .dev-mcp.yml configuration:

```yaml
forge_provider: gitea
forge_remote: origin
```

The provider can also be github for GitHub Enterprise. gh uses the detected hostname; tea uses the selected Git remote to find the authenticated login. Authentication is managed entirely by the installed CLI. Run `gh auth login` or `tea login add` yourself before using this tool. tea must support `tea api --remote ... --method GET`, and the Gitea server must expose the Actions endpoints. Missing commands or unsupported endpoints return errors, not fabricated empty results. The adapter never prints raw subprocess stderr.

Account scope uses the authenticated account on the selected project's forge. For GitHub, it fetches up to 100 recently pushed owned repositories and queries their runs concurrently, merges and sorts the results. This is not all organization/collaborator repositories; if the cap is reached or a repository request fails, the result is marked partial. Gitea uses the server's native authenticated-user Actions endpoint. No direct HTTP client is used; all forge requests are fixed GET commands via subprocess. There is no live network access during ordinary project discovery.

## References

- [GitHub CLI API](https://cli.github.com/manual/gh_api)
- [Gitea tea CLI](https://gitea.cn/gitea/tea/src/branch/main/docs/CLI.md)
- [Gitea repository Actions API](https://docs.gitea.com/api/operations/get-workflow-runs/)
- [Gitea authenticated-user Actions API](https://docs.gitea.com/api/operations/get-user-workflow-runs/)

The tests exercise both command contracts using subprocess fixtures and local Git repositories, not authenticated live servers.
