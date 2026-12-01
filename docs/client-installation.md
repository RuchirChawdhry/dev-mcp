# Client installation (CLI only)

Dev MCP is an agent-first CLI utility with a curated MCP interface. Install the CLI once with uv; client registration is separate from package installation. These commands do not require a running MCP server, modify project trust or install agent clients.

```sh
dev-mcp install codex --dry-run --json
dev-mcp install codex --json
dev-mcp install claude --json
dev-mcp client status codex --json
dev-mcp client verify codex --json
dev-mcp uninstall codex --json
```

## Supported destinations

- Codex: user config.toml in CODEX_HOME or ~/.codex. The installer merges the dev-mcp server entry and its env_vars list using a TOML round-trip parser.
- Claude Code: user-level ~/.claude.json (or .claude.json under CLAUDE_CONFIG_DIR when set). The installer adds or repairs only the dev-mcp entry in mcpServers. Existing unrelated JSON data is preserved semantically, not byte-for-byte formatting.
- Both: use --config-file PATH to explicitly select the user configuration file. No project-specific registration, VS Code harness configuration, hook installation, remote server, authentication, service installation or trust modification is attempted.

The installer uses the currently invoked dev-mcp entry point or the installed executable on PATH, preserving the stable uv tool shim path. It sets args to ["serve"] and merges names of required environment variables. Codex uses env_vars; Claude Code uses environment references in env. Neither copies current environment values, session addresses or credentials into configuration. Existing custom env settings and other servers are preserved. Standard Linux user-bus recovery remains a fallback. Review custom session addresses in the launching shell.

Stop the agent client before writing its configuration; restart after installation. Reads are bounded, duplicate/invalid config and symlinks are rejected, existing unrelated settings are preserved, and writes are atomic with a pre-write change check. The installer refuses a conflicting non-Dev-MCP server with the same name; review it manually rather than overwriting it. Managed client policy, project-specific overrides, disabled servers and authentication are not changed. Uninstall removes the recognized user registration only, not the CLI, registry, projects, hooks or cache. A successful dry run does not modify files.

## Results

Installation returns JSON with client, config_path, state, configured, changed, client_available, executable, forwarding names and warnings. Status inspects configuration only; it does not prove that the native client is running or connected. The verify command launches the registered executable via a local stdio transport, discovers tools and calls doctor; it forwards the standard allowlist available in the verifying process, not arbitrary custom environment settings. It does not launch Codex or Claude Code or prove that their actual sessions connected. Run /mcp in the real client to check that. No model call is needed for the local probe.

Configuration errors exit nonzero. Verify exits nonzero on failed connection or unsuccessful doctor. All operations support --json. Close clients before edits to avoid races with their own configuration writes.

## References

- https://developers.openai.com/codex/config-reference
- https://code.claude.com/docs/en/mcp
