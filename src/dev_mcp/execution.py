"""Controlled execution of explicit, statically discovered Go Task commands."""

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import uuid

from .execution_store import ExecutionStore
from .models import ExecutionResult, Project
from .session_env import session_environment
from .taskfiles import inspect_task, list_tasks

MAX_OUTPUT = 32_768
MAX_LOG_BYTES = 16 * 1024 * 1024


# Read tail in a single reusable operation.
def read_tail(stream) -> tuple[str, bool]:
    size = stream.seek(0, os.SEEK_END)
    stream.seek(max(0, size - MAX_OUTPUT))
    return stream.read().decode("utf-8", errors="replace"), size > MAX_OUTPUT


# Keep terminate behavior consistent across callers.
def terminate(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
            timeout=10,
        )
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        # Descendants can outlive the group leader.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


# Validate task in a single reusable operation.
def validate_task(project: Project, name: str) -> tuple[str, str]:
    inventory = list_tasks(project)
    detail = inspect_task(project, name)
    task = detail.task
    if (
        task.internal
        or task.name.startswith("-")
        or "=" in task.name
        or any(ch.isspace() for ch in task.name)
    ):
        raise ValueError("Only public, literal Task names may be executed")
    if not inventory.source:
        raise ValueError("No Taskfile found")
    source = (project.root / inventory.source).resolve()
    if not source.is_relative_to(project.root):
        raise ValueError("Taskfile escapes the project root")
    return task.name, str(source)


# Keep runner environment behavior consistent across callers.
def runner_environment() -> dict[str, str]:
    # Do not accidentally use Dev MCP's active Python environment for the project.
    env = session_environment(dict(os.environ))
    for name in ("VIRTUAL_ENV", "UV_PROJECT", "UV_PROJECT_ENVIRONMENT", "UV_NO_SYNC", "PYTHONPATH"):
        env.pop(name, None)
    return env


# Keep execute behavior consistent across callers.
def execute(
    project: Project,
    name: str,
    timeout: int = 300,
    args: list[str] | None = None,
    store: ExecutionStore | None = None,
) -> ExecutionResult:
    if not 1 <= timeout <= 1800:
        raise ValueError("timeout must be 1–1800 seconds")
    task, taskfile = validate_task(project, name)
    runner = shutil.which("task")
    if runner is None:
        raise ValueError("Go Task is not installed")
    result = ExecutionResult(
        id=uuid.uuid4().hex,
        project_id=project.id,
        task=task,
        state="running",
        started_at=time.time(),
        timeout_seconds=timeout,
    )
    args = args or []
    if len(args) > 50 or any(len(arg) > 2000 or "\x00" in arg or "\n" in arg for arg in args):
        raise ValueError("Task arguments exceed limits")
    command = [runner, "--taskfile", taskfile, task]
    if args:
        command.extend(["--", *args])
    if store is not None:
        store.save(result)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(
                command,
                cwd=project.root,
                env=runner_environment(),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            )
            try:
                deadline = time.monotonic() + timeout
                while True:
                    result.exit_code = process.poll()
                    if result.exit_code is not None:
                        result.state = "succeeded" if result.exit_code == 0 else "failed"
                        break
                    if store is not None and store.cancelled(result.id):
                        terminate(process)
                        result.state = "cancelled"
                        result.cancel_requested = True
                        result.exit_code = process.returncode
                        break
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command, timeout)
                    if (
                        os.fstat(out.fileno()).st_size + os.fstat(err.fileno()).st_size
                        > MAX_LOG_BYTES
                    ):
                        terminate(process)
                        result.state = "failed"
                        result.detail = "Process exceeded output budget"
                        result.exit_code = process.returncode
                        break
                    try:
                        process.wait(timeout=min(0.25, max(0.01, deadline - time.monotonic())))
                    except subprocess.TimeoutExpired:
                        continue
            except subprocess.TimeoutExpired:
                terminate(process)
                result.state = "timed_out"
                result.exit_code = process.returncode
            except BaseException:
                terminate(process)
                raise
        except OSError as exc:
            result.state = "failed"
            result.detail = str(exc)
        result.stdout, a = read_tail(out)
        result.stderr, b = read_tail(err)
        result.output_truncated = a or b
    result.finished_at = time.time()
    result.duration_seconds = round(result.finished_at - result.started_at, 3)
    result.stdout = redact(result.stdout)
    result.stderr = redact(result.stderr)
    if store is not None:
        store.save(result)
    return result


# Best-effort redaction; output must still be treated as potentially sensitive.
def redact(text: str) -> str:
    """Best-effort redaction; output must still be treated as potentially sensitive."""
    text = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[redacted]", text)
    return re.sub(
        r"(?i)((?:token|password|secret|api[_-]?key)\s*[:=]\s*)[^\s,;]+", r"\1[redacted]", text
    )
