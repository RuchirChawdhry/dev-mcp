# Guard agent context baseline against regressions.
def test_agent_context_baseline(benchmark, service, make_project):
    root = make_project("agent-benchmark")
    (root / "AGENTS.md").write_text("Use native project tasks.\n" * 400, encoding="utf-8")
    result = benchmark.pedantic(
        service.agent_context, args=(str(root),), kwargs={"budget": 4000}, rounds=5, iterations=1
    )
    assert 0 < result.token_upper_bound <= 4000


# Guard agent restore baseline against regressions.
def test_agent_restore_baseline(benchmark, service, make_project):
    root = str(make_project("restore-benchmark"))
    service.agent_snapshot(
        root,
        "codex",
        "benchmark",
        "Complete project task",
        completed=["Initial work"],
        next_steps=["Verify"],
    )
    result = benchmark.pedantic(
        service.agent_restore, args=(root, "codex", "benchmark"), rounds=5, iterations=1
    )
    assert result.snapshot_found and result.context.token_upper_bound <= 4000
