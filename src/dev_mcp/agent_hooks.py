"""Review-only hook configuration and bounded post-compaction context injection."""

import json
import sys
from pathlib import Path

from .agent_models import AgentClient, HookConfiguration

MAX_INPUT = 64 * 1024


def hook_configuration(client: AgentClient) -> HookConfiguration:
    if client != "codex":
        raise ValueError("Unsupported client")
    return HookConfiguration(client=client, path=".codex/hooks.json",
        settings={"hooks": {"SessionStart": [{"matcher": "compact", "hooks": [
            {"type": "command", "command": "dev-mcp agent hook codex", "timeout": 20}
        ]}]}},
        instructions=["Merge this snippet into existing project settings; do not overwrite other hooks.",
                      "Install dev-mcp on the client PATH and review/trust the hook in the client.",
                      "No configuration files are written by Dev MCP."])


def hook_output(client: AgentClient, payload: dict, service) -> dict:
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "SessionStart" or payload.get("source") != "compact":
        return {}
    cwd = payload.get("cwd")
    session = payload.get("session_id")
    if not isinstance(cwd, str) or not cwd or not Path(cwd).is_absolute():
        raise ValueError("Hook requires an absolute cwd")
    if not isinstance(session, str) or not session:
        raise ValueError("Hook requires a session ID")
    # The event's cwd determines the project; no global last-project fallback.
    project = service.resolve(cwd)
    if not Path(cwd).resolve().is_relative_to(project.root):
        raise ValueError("Hook cwd is outside resolved project")
    target = Path(cwd).resolve().relative_to(project.root).as_posix()
    restored = service.agent_restore(str(project.root), client, session, budget=4000, target=None)
    if not restored.snapshot_found and target != ".":
        context = service.agent_context(str(project.root), target=target, budget=4000)
    else:
        context = restored.context
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context.text}}


def run_hook(client: AgentClient, service) -> None:
    # Ignore transcript_path and all conversation data. Fail open without exposing paths or secrets.
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("Hook input exceeds limit")
        output = hook_output(client, json.loads(raw), service)
    except Exception as exc:
        print(f"Dev MCP context hook skipped: {type(exc).__name__}", file=sys.stderr)
        output = {}
    print(json.dumps(output, ensure_ascii=True))
