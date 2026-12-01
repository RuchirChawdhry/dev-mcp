import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from ruamel.yaml import YAML

from dev_mcp.service import DevelopmentService


# Keep trusted projects behavior consistent across callers.
@pytest.fixture
def trusted_projects(service, make_project):
    roots = [make_project("first"), make_project("second")]
    for root in roots:
        (root / "Taskfile.yml").write_text(
            "version: '3'\ntasks:\n  check: {cmds: ['echo check']}\n"
            "  slow: {cmds: ['sleep 30']}\n  bad: {cmds: ['exit 1']}\n"
            "  test: {cmds: ['pytest {{.CLI_ARGS}}']}\n"
            "  private: {internal: true, cmds: ['echo private']}\n",
            encoding="utf-8",
        )
    with service.configuration.open("w", encoding="utf-8") as stream:
        YAML().dump({"trusted_projects": [str(root) for root in roots]}, stream)
    return roots


# Keep fake task behavior consistent across callers.
@pytest.fixture
def fake_task(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("POSIX fake executable fixture")
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "task"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "assert sys.argv[1] == '--taskfile'\n"
        "name = sys.argv[3]\n"
        "if name == 'slow': time.sleep(30)\n"
        "if name == 'bad':\n"
        "    print('token=secretvalue', file=sys.stderr)\n"
        "    sys.exit(3)\n"
        "print(json.dumps({'cwd': os.getcwd(), 'argv': sys.argv[4:]}))\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder) + os.pathsep + os.environ["PATH"])
    return script


# Guard inspection and trust against regressions.
def test_inspection_and_trust(service, make_project):
    root = make_project("untrusted")
    assert service.inspect_task(str(root), "check").task.name == "check"
    with pytest.raises(ValueError, match="not trusted"):
        service.run_task(str(root), "check")


# Guard concurrent execution and history against regressions.
def test_concurrent_execution_and_history(service, trusted_projects, fake_task):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda root: service.run_task(str(root), "check"), trusted_projects)
        )
    for root, result in zip(trusted_projects, results, strict=True):
        assert result.state == "succeeded"
        assert json.loads(result.stdout)["cwd"] == str(root)
        history = DevelopmentService().task_results(str(root))
        assert [row.id for row in history] == [result.id]
    first = str(trusted_projects[0])
    with pytest.raises(ValueError, match="public"):
        service.run_task(first, "private")
    failed = service.run_task(first, "bad")
    assert failed.exit_code == 3 and failed.state == "failed"
    assert "secretvalue" not in failed.stderr
    assert "[redacted]" in failed.stderr


# Guard cancellation and timeout against regressions.
def test_cancellation_and_timeout(service, trusted_projects, fake_task):
    first, second = map(str, trusted_projects)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(service.run_task, first, "slow", 20)
        deadline = time.monotonic() + 5
        active = []
        while time.monotonic() < deadline:
            active = service.running_tasks(first)
            if active:
                break
            time.sleep(0.05)
        assert active
        assert not service.running_tasks(second)
        assert not DevelopmentService().cancel_task(second, active[0].id).requested
        assert DevelopmentService().cancel_task(first, active[0].id).requested
        assert future.result(timeout=10).state == "cancelled"
    assert not service.running_tasks(first)
    assert service.run_task(first, "slow", timeout=1).state == "timed_out"


# Guard focused tests and reports against regressions.
def test_focused_tests_and_reports(service, trusted_projects, fake_task):
    root = trusted_projects[0]
    (root / ".dev-mcp.yml").write_text(
        "test_runner: pytest\ntest_reports: [report.json, junit.xml]\n", encoding="utf-8"
    )
    source = root / "test_example.py"
    source.write_text("def test_example(): pass\n", encoding="utf-8")
    inventory = service.discover_test_runners(str(root))
    assert inventory.runners[0].name == "pytest"
    assert service.inspect_task(str(root), "test").accepts_cli_args
    result = service.run_tests(str(root), files=[source.name], match="example")
    assert json.loads(result.stdout)["argv"] == ["--", source.name, "-k", "example"]
    with pytest.raises(ValueError, match="workspace-relative"):
        service.run_tests(str(root), files=["../missing.py"])
    ctrf = root / "report.json"
    ctrf.write_text(
        json.dumps(
            {
                "results": {
                    "tests": [
                        {"name": "good", "status": "passed"},
                        {
                            "name": "bad",
                            "status": "failed",
                            "filePath": source.name,
                            "line": 1,
                            "message": "oops",
                        },
                        {"name": "skip", "status": "skipped"},
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    junit = root / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase name="pass"/><testcase name="bad" file="test_example.py">'
        '<error message="bad">trace</error></testcase><testcase name="skip"><skipped/></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    now = time.time()
    os.utime(source, (now - 10, now - 10))
    os.utime(ctrf, (now + 5, now + 5))
    os.utime(junit, (now + 5, now + 5))
    results = service.test_results(str(root))
    assert len(results.reports) == 2
    assert all((r.total, r.passed, r.failed, r.skipped) == (3, 1, 1, 1) for r in results.reports)
    assert all(r.freshness == "fresh" for r in results.reports)
    assert all(r.failures[0].file == source.name for r in results.reports)
    os.utime(source, (now + 10, now + 10))
    results = service.test_results(str(root))
    assert all(r.freshness == "stale" and source.name in r.newer_sources for r in results.reports)
    assert "freshness=stale" in service.context_summary(str(root)).summary


# Guard real go task against regressions.
@pytest.mark.skipif(not shutil.which("task"), reason="Go Task unavailable")
def test_real_go_task(service, trusted_projects):
    root = trusted_projects[0]
    result = service.run_task(str(root), "check")
    assert result.state == "succeeded", result.stderr
    assert "check" in result.stdout
    failed = service.run_task(str(root), "bad")
    assert failed.state == "failed"


# Guard cli results against regressions.
def test_cli_results(service, trusted_projects, fake_task):
    root = trusted_projects[0]
    result = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "tasks", "run", str(root), "check", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["state"] == "succeeded"


# Guard execution baseline against regressions.
def test_execution_baseline(benchmark, service, trusted_projects, fake_task):
    root = str(trusted_projects[0])
    result = benchmark.pedantic(service.run_task, args=(root, "check"), rounds=5, iterations=1)
    assert result.state == "succeeded"


# Guard direct spawn baseline against regressions.
def test_direct_spawn_baseline(benchmark, trusted_projects, fake_task):
    root = trusted_projects[0]
    command = [str(fake_task), "--taskfile", str(root / "Taskfile.yml"), "check"]

    # Keep spawn behavior consistent across callers.
    def spawn():
        return subprocess.run(command, cwd=root, capture_output=True, check=True)

    result = benchmark.pedantic(spawn, rounds=5, iterations=1)
    assert result.returncode == 0


# Guard run tasks batch against regressions.
def test_run_tasks_batch(service, trusted_projects, fake_task, make_project):
    root = str(trusted_projects[0])
    with pytest.raises(ValueError, match="public"):
        service.run_tasks(root, ["check", "private"])
    assert not service.task_results(root)
    with pytest.raises(ValueError, match="not trusted"):
        service.run_tasks(str(make_project("untrusted-batch")), ["check"])
    with pytest.raises(ValueError, match="1–10"):
        service.run_tasks(root, [])
    with pytest.raises(ValueError, match="single task"):
        service.run_tasks(root, ["check", "test"], args=["example"])
    batch = service.run_tasks(root, ["check", "bad", "check"])
    assert not batch.ok
    assert [row.task for row in batch.results] == ["check", "bad"]
    assert batch.skipped == ["check"]
    assert len(service.task_results(root)) == 2
    cli = subprocess.run(
        [sys.executable, "-m", "dev_mcp", "tasks", "run-many", root, "check", "test", "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert cli.returncode == 0, cli.stdout + cli.stderr
    assert [row["task"] for row in json.loads(cli.stdout)["results"]] == ["check", "test"]
