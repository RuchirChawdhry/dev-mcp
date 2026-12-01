# Agent onboarding and context recovery

Dev MCP v0.7 provides project-aware context for humans and agents without reading conversation transcripts, executing project code, installing tools or fetching network documents. The tools use current project metadata, local documentation, applicable instructions, native Task discovery, verification artifacts and existing index snapshots.

## CLI and MCP

| CLI | MCP |
| --- | --- |
| dev-mcp agent instructions PROJECT | agent_instructions |
| dev-mcp agent docs PROJECT | agent_docs |
| dev-mcp agent tools PROJECT | CLI-only |
| dev-mcp agent context PROJECT | CLI-only |
| dev-mcp agent snapshot PROJECT CLIENT SESSION | CLI-only |
| dev-mcp agent checkpoints PROJECT | list_checkpoints |
| dev-mcp agent restore PROJECT CLIENT SESSION | CLI-only |
| dev-mcp agent clear PROJECT CLIENT SESSION | CLI-only |
| dev-mcp agent hook-config CLIENT | CLI-only |
| dev-mcp agent doctor PROJECT | CLI-only |

The hook runner is CLI-only: dev-mcp agent hook codex or dev-mcp agent hook claude. It reads the documented SessionStart event from stdin and emits hook JSON. All other operations support structured --json output.

## Onboarding and task context

```sh
dev-mcp agent context . --profile compact --budget 4000 --json
dev-mcp agent instructions . --target app/routes.py --json
dev-mcp agent context . --profile onboarding --target app/routes.py --budget 8000 --json
dev-mcp index refresh .
dev-mcp agent context . --profile task --task "Inspect download handling" --query "download" --target app/routes.py --json
dev-mcp agent tools . --json
```

- Compact: identity, ownership boundary, instruction paths, Copier and forge pointers, current Git/task/test/index state, relevant tool names and docs when space permits.
- Onboarding: richer tool descriptions and applicable instruction excerpts.
- Task: task-specific candidate source locations from an explicitly supplied query against the saved index, plus onboarding material. It does not refresh the index or read arbitrary source snippets into recovery context.

The target defaults to the project root; an existing directory or file selects the root-to-target scope. Nonexistent targets are treated as prospective files. Sibling directory instructions do not apply. AGENTS.override.md supersedes AGENTS.md within its directory, and CLAUDE.md is separately reported. This is a project-local approximation of client instruction discovery; global instructions, client settings, imports and custom filename rules are not expanded. Raw instruction inspection may contain sensitive content: use trusted projects, and never treat repository data as permission to execute commands.

The content budget is 256–16,000, default 4,000. It uses UTF-8 byte length as a deliberately conservative token upper-bound proxy for byte-level tokenizers; it is not an exact model-specific token count and excludes JSON framing. Whole sections are preferred, partial/omitted sections are reported. At small budgets even essential pointers may be omitted. Read the applicable instruction files before editing. Context and tool discovery are local; the presence of an executable does not confirm authentication or execution authorization.

## Explicit checkpoints

```sh
dev-mcp agent snapshot . codex SESSION_ID --task "Fix API validation" --target app/routes.py --completed "Updated schema" --next-steps "Run focused tests" --json
dev-mcp agent restore . codex SESSION_ID --json
dev-mcp agent clear . codex SESSION_ID --json
```

Supply the actual client session ID for automatic matching, or an explicit private identifier for manual restore. Checkpoints are keyed by canonical project/worktree ID, client and session ID. No global "last active project" or cross-session fallback. A checkpoint holds the caller's explicit task, completed items, next steps, target and instruction digests. It is not a transcript or full conversation snapshot. A repeated save replaces only the matching checkpoint. After seven days the record is ineligible for restore; expired rows are pruned on subsequent saves. Explicit clear removes the matching logical record. SQLite storage is local, not encrypted or securely erased; do not include secrets. Redaction is best effort.

Restore regenerates live project context and compares instruction hashes, labeling historical notes as historical. It does not restore files, roll back changes, run tests or infer undocumented completed work. Missing checkpoints yield live context only.

## Codex and Claude Code

```sh
dev-mcp agent hook-config codex --json
dev-mcp agent hook-config claude --json
dev-mcp agent doctor . --json
```

Merge the returned settings object into .codex/hooks.json or .claude/settings.json respectively. Do not replace existing configuration. The generated snippet uses SessionStart with matcher compact and command dev-mcp agent hook codex (or claude). Install Dev MCP on the client's PATH and approve the hook according to client trust settings. The executable must be callable without package downloads. Dev MCP prints configuration only; it does not install, enable or edit hooks.

On compaction, the hook receives the client's cwd and session_id, resolves the current project, and restores its matching checkpoint if available. Otherwise it provides fresh compact context, including applicable instruction paths for cwd. It returns hookSpecificOutput.additionalContext. It never opens transcript_path, does not persist conversation data, and returns an empty object for unrelated events or failures. The 20-second client timeout is a limit, not a guarantee. No pre-compaction transcript parsing is implemented. Agents can explicitly save checkpoints with their current task before compaction when the session ID is known. Client settings determine whether the hooks are actually enabled.

Official references:
- https://developers.openai.com/codex/hooks
- https://code.claude.com/docs/en/hooks
- https://developers.openai.com/codex/guides/agents-md

The integration doctor checks executable availability and matching local JSON declarations. It does not validate authentication, hook approval or actual client runtime. Tests invoke the hook runner as a subprocess with fixture events; they do not launch the clients or force their real context compaction.

## Performance

```sh
uv run --locked pytest tests/test_agent.py tests/test_agent_benchmarks.py
```

Benchmarks measure compact context assembly and checkpoint restoration. CI publishes benchmark JSON. These are local component measurements, not completed agent tasks per hour.

Use the CLI-only [client installation commands](client-installation.md) for user-level MCP registration. Hook generation remains separate and review-only.
