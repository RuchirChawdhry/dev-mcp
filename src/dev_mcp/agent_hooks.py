"""Review-only hook configuration and bounded post-compaction context injection."""

import json
import shutil
import sys
from pathlib import Path

from .agent_models import AgentClient, AgentDiagnostic, AgentDiagnostics, HookConfiguration

MAX_INPUT = 64 * 1024


# Keep hook configuration behavior consistent across callers.
def hook_configuration(client: AgentClient) -> HookConfiguration:
    if client not in {"codex", "claude"}:
        raise ValueError("Unsupported client")
    path = ".codex/hooks.json" if client == "codex" else ".claude/settings.json"
    return HookConfiguration(
        client=client,
        path=path,
        settings={
            "hooks": {
                "SessionStart": [
                    {
                        "matcher": "compact",
                        "hooks": [
                            {
                                "type": "command",
                                "command": f"dev-mcp agent hook {client}",
                                "timeout": 20,
                            }
                        ],
                    }
                ]
            }
        },
        instructions=[
            "Merge this snippet into existing project settings; do not overwrite other hooks.",
            "Install dev-mcp on the client PATH and review/trust the hook in the client.",
            "No configuration files are written by Dev MCP.",
        ],
    )


# Keep hook output behavior consistent across callers.
def hook_output(client: AgentClient, payload: dict, service) -> dict:
    if (
        not isinstance(payload, dict)
        or payload.get("hook_event_name") != "SessionStart"
        or payload.get("source") != "compact"
    ):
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
    return {
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context.text}
    }


# Keep run hook behavior consistent across callers.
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


# Keep integration diagnostics behavior consistent across callers.
def integration_diagnostics(project) -> AgentDiagnostics:
    result = AgentDiagnostics(project_id=project.id)

    # Append a bounded result using the shared representation.
    def add(name, status, detail):
        result.checks.append(AgentDiagnostic(name=name, status=status, detail=detail))

    for executable in ("dev-mcp", "codex", "claude", "task", "gh", "tea"):
        found = shutil.which(executable)
        add(
            executable,
            "ok" if found else "unknown",
            "Available on PATH" if found else "Not found on PATH",
        )
    for client in ("codex", "claude"):
        expected = hook_configuration(client)
        path = project.root / expected.path
        if not path.is_file() or path.resolve() != path:
            add(
                client + "_hook",
                "warning",
                "Project hook configuration absent or not a regular local file",
            )
            continue
        try:
            with path.open("rb") as stream:
                raw = stream.read(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT:
                raise ValueError
            data = json.loads(raw)
            groups = data.get("hooks", {}).get("SessionStart", [])
            configured = any(
                group.get("matcher") in {"compact", "^compact$"}
                and any(
                    handler.get("type") == "command"
                    and handler.get("command") == f"dev-mcp agent hook {client}"
                    for handler in group.get("hooks", [])
                )
                for group in groups
            )
            add(
                client + "_hook",
                "ok" if configured else "warning",
                "Expected hook declared; client approval and execution are not verified"
                if configured
                else "Expected Dev MCP compact hook not found",
            )
        except (ValueError, TypeError, AttributeError, OSError):
            add(client + "_hook", "warning", "Unable to inspect hook JSON")
    return result
