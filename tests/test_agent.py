import asyncio
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastmcp import Client

from dev_mcp.server import create_server
from dev_mcp.service import DevelopmentService


# Keep agent project behavior consistent across callers.
@pytest.fixture
def agent_project(make_project):
    root = make_project("agent-project")
    (root / "AGENTS.md").write_text("Read task list. https://example.org/docs\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    (root / "README.md").write_text("# Example\n", encoding="utf-8")
    (root / ".copier-answers.yml").write_text(
        "_src_path: gh:example/template\n_commit: v1.0.0\nenable_jobs: false\n", encoding="utf-8"
    )
    source = root / "app"
    source.mkdir()
    (source / "AGENTS.md").write_text("Ordinary instructions\n", encoding="utf-8")
    (source / "AGENTS.override.md").write_text("Use focused tests.\n", encoding="utf-8")
    (source / "logic.py").write_text("def restore_marker(): pass\n", encoding="utf-8")
    other = root / "other"
    other.mkdir()
    (other / "AGENTS.md").write_text("Unrelated instructions\n", encoding="utf-8")
    return root


# Guard nested instruction resolution and docs against regressions.
def test_nested_instruction_resolution_and_docs(service, agent_project):
    root = str(agent_project)
    result = service.agent_instructions(root, "app/logic.py")
    assert [row.path for row in result.files] == [
        "AGENTS.md",
        "CLAUDE.md",
        "app/AGENTS.override.md",
    ]
    assert result.files[-1].scope == "app"
    assert result.files[-1].sha256
    assert not any("Unrelated" in row.text for row in result.files)
    docs = service.agent_docs(root, "app/logic.py")
    assert {"README.md", "https://example.org/docs", "app/AGENTS.override.md"} <= {
        row.path for row in docs.references
    }
    with pytest.raises(ValueError, match="selected project"):
        service.agent_instructions(root, "../outside.py")


# Guard capabilities and budget against regressions.
def test_capabilities_and_budget(service, agent_project):
    root = str(agent_project)
    tools = service.agent_tools(root)
    assert {"CLI: dev-mcp copier answers", "list_api_endpoints", "search_code", "list_tasks"} <= {
        row.name for row in tools.tools
    }
    service.index_refresh(root)
    context = service.agent_context(
        root, "task", "app/logic.py", "Inspect restore_marker", "restore_marker", 4000
    )
    assert "app/logic.py:1" in context.text
    assert "Inspect restore_marker" in context.text
    assert "app/AGENTS.override.md" in context.text
    assert "copier.readthedocs.io" in context.text
    for budget in (256, 500, 1000, 4000):
        result = service.agent_context(root, "onboarding", "app/logic.py", budget=budget)
        assert len(result.text.encode("utf-8")) == result.token_upper_bound <= budget
        assert result.project_id == context.project_id
    with pytest.raises(ValueError, match="budget"):
        service.agent_context(root, budget=10)


# Guard snapshot restores fresh state and isolates sessions against regressions.
def test_snapshot_restores_fresh_state_and_isolates_sessions(service, agent_project, make_project):
    root = str(agent_project)
    other = str(make_project("other-project"))
    checkpoint = service.agent_snapshot(
        root,
        "codex",
        "session-1",
        "Fix restore",
        "app/logic.py",
        ["Implemented core"],
        ["Run checks"],
    )
    peer = DevelopmentService()
    assert peer.agent_restore(root, "codex", "session-1").snapshot_found
    assert not peer.agent_restore(root, "claude", "session-1").snapshot_found
    assert not peer.agent_restore(root, "codex", "session-2").snapshot_found
    assert not peer.agent_restore(other, "codex", "session-1").snapshot_found
    (agent_project / "app/AGENTS.override.md").write_text(
        "Changed instructions\n", encoding="utf-8"
    )
    restored = peer.agent_restore(root, "codex", "session-1")
    assert restored.saved_at == checkpoint.saved_at
    assert restored.changed_instructions == ["app/AGENTS.override.md"]
    assert "Historical checkpoint" in restored.context.text
    assert "Run checks" in restored.context.text
    assert "Instructions changed" in restored.context.text
    assert service.agent_clear_snapshot(root, "codex", "session-1").removed
    assert not peer.agent_restore(root, "codex", "session-1").snapshot_found


# Guard concurrent checkpoint isolation against regressions.
def test_concurrent_checkpoint_isolation(service, agent_project):
    root = str(agent_project)

    # Keep save behavior consistent across callers.
    def save(i):
        return service.agent_snapshot(root, "codex", f"parallel-{i}", f"Task {i}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        snapshots = list(pool.map(save, range(4)))
    for i, checkpoint in enumerate(snapshots):
        restored = service.agent_restore(root, "codex", checkpoint.session)
        assert restored.snapshot_found
        assert f"Task: Task {i}" in restored.context.text


# Guard expired checkpoint is not restored against regressions.
def test_expired_checkpoint_is_not_restored(service, agent_project):
    root = str(agent_project)
    service.agent_snapshot(root, "claude", "expired", "Old task")
    with service.registry.connect() as db:
        db.execute("UPDATE agent_snapshots SET saved_at=?", (time.time() - 8 * 86400,))
    assert not service.agent_restore(root, "claude", "expired").snapshot_found


# Guard hook config and real subprocess against regressions.
@pytest.mark.parametrize("client", ["codex", "claude"])
def test_hook_config_and_real_subprocess(service, agent_project, client):
    root = str(agent_project)
    config = service.agent_hook_config(client)
    assert config.path == (".codex/hooks.json" if client == "codex" else ".claude/settings.json")
    assert config.settings["hooks"]["SessionStart"][0]["matcher"] == "compact"
    assert not (agent_project / config.path).exists()
    path = agent_project / config.path
    path.parent.mkdir()
    path.write_text(json.dumps(config.settings), encoding="utf-8")
    checks = {row.name: row for row in service.agent_doctor(root).checks}
    assert checks[client + "_hook"].status == "ok"
    service.agent_snapshot(root, client, "session-hook", "Resume active task", "app/logic.py")
    event = {
        "hook_event_name": "SessionStart",
        "source": "compact",
        "cwd": root,
        "session_id": "session-hook",
        "transcript_path": "/must/not/read/transcript.jsonl",
    }

    # Route CLI operations through the shared service.
    def invoke(payload):
        result = subprocess.run(
            [sys.executable, "-m", "dev_mcp", "agent", "hook", client],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr + result.stdout
        return json.loads(result.stdout)

    response = invoke(event)
    output = response["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    assert "Resume active task" in output["additionalContext"]
    assert "app/AGENTS.override.md" in output["additionalContext"]
    assert len(output["additionalContext"].encode("utf-8")) <= 4000
    assert invoke({**event, "source": "startup"}) == {}
    assert invoke({**event, "cwd": "relative"}) == {}
    fresh = invoke({**event, "session_id": "different"})["hookSpecificOutput"]["additionalContext"]
    assert "Resume active task" not in fresh


# Guard agent cli mcp parity against regressions.
def test_agent_cli_mcp_parity(service, agent_project):
    root = str(agent_project)
    result = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "context", "summary", root, "--json"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    expected = json.loads(result.stdout)

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            actual = await client.call_tool("compact_context", {"project": root})
            assert expected["project_id"] in str(actual)
            assert "agent-project" in str(actual)

    asyncio.run(verify())


# Guard checkpoint inventory against regressions.
def test_checkpoint_inventory(service, agent_project, make_project):
    root = str(agent_project)
    other = str(make_project("other-checkpoints"))
    service.agent_snapshot(root, "codex", "first", "First task", completed=["Not in list"])
    service.agent_snapshot(root, "claude", "second", "Second task")
    service.agent_snapshot(root, "codex", "expired", "Old task")
    service.agent_snapshot(other, "codex", "outside", "Other project")
    with service.registry.connect() as db:
        db.execute(
            "UPDATE agent_snapshots SET saved_at=? WHERE session='expired'",
            (time.time() - 8 * 86400,),
        )
    result = service.list_checkpoints(root)
    assert [row.session for row in result.checkpoints] == ["second", "first"]
    assert "Not in list" not in result.model_dump_json()
    assert service.list_checkpoints(root, "codex").checkpoints[0].session == "first"
    assert service.list_checkpoints(root, limit=1).truncated
    with pytest.raises(ValueError, match="limit"):
        service.list_checkpoints(root, limit=51)
    cli = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "agent", "checkpoints", root, "--json"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(cli.stdout) == result.model_dump(mode="json")

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            response = await client.call_tool("list_checkpoints", {"project": root})
            assert not response.is_error
            assert response.structured_content == result.model_dump(mode="json")

    asyncio.run(verify())
