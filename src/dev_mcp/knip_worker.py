"""Optional trusted-project dependency graph analysis using the owned Knip runtime."""

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from pydantic import Field

from .config import load_global, load_project, resolve_config_path
from .models import Model


class ProjectAnalysis(Model):
    project_id: str
    state: str
    detail: str = ""
    payload: dict = Field(default_factory=dict)


# Restrict potentially executable project configuration to explicitly trusted projects.
def trusted(service, project):
    config = load_global(service.configuration)
    return project.root in [
        resolve_config_path(path, service.configuration) for path in config.trusted_projects
    ]


# Schedule graph analysis only for opted-in trusted repositories with changed content.
def enqueue(service, projects):
    with service.index.connect(write=True) as db:
        for item in projects:
            project = service.resolve(item["Root"])
            if not trusted(service, project) or not load_project(project.root).index_knip:
                continue
            if not (project.root / "package.json").is_file():
                continue
            digest = hashlib.sha256()
            for row in db.execute(
                "SELECT path,digest FROM files WHERE project_id=? ORDER BY path", (project.id,)
            ):
                digest.update(json.dumps(list(row)).encode())
            db.execute(
                "INSERT INTO project_analysis(project_id,digest,state,updated_at) VALUES(?,?,'queued',?) "
                "ON CONFLICT(project_id) DO UPDATE SET digest=excluded.digest,state='queued',updated_at=excluded.updated_at,payload='{}',detail='' "
                "WHERE project_analysis.digest!=excluded.digest",
                (project.id, digest.hexdigest(), time.time()),
            )


# Use the installed Dev MCP Knip package, not arbitrary project node_modules executables.
def knip_command(js_worker):
    if not js_worker or not shutil.which("node"):
        raise FileNotFoundError("Install the Dev MCP JavaScript worker")
    package = Path(js_worker).parent / "node_modules" / "knip"
    manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    entry = manifest["bin"]
    if isinstance(entry, dict):
        entry = entry["knip"]
    executable = (package / entry).resolve()
    if not executable.is_relative_to(package.resolve()) or not executable.is_file():
        raise ValueError("Invalid owned Knip entrypoint")
    return [shutil.which("node"), str(executable)]


# Run Knip without installing or changing the target project's files.
def analyze(service, project, js_worker):
    if not trusted(service, project):
        raise ValueError("Knip requires an explicitly trusted project")
    command = knip_command(js_worker) + ["--reporter", "json", "--no-exit-code"]
    with tempfile.TemporaryFile() as output:
        process = subprocess.run(
            command,
            cwd=project.root,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )
        if process.returncode:
            raise ValueError(f"Knip exited {process.returncode}")
        output.seek(0)
        raw = output.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Knip output exceeds limit")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("Unexpected Knip output")
    return payload


# Process project-level jobs with the same digest guard used for file analysis.
def drain(service, js_worker, once=False):
    while True:
        with service.index.connect(write=True) as db:
            row = db.execute(
                "SELECT p.project_id,p.digest,i.root FROM project_analysis p JOIN indexed_projects i "
                "ON i.project_id=p.project_id WHERE p.state='queued' OR "
                "(p.state='running' AND p.updated_at<?) ORDER BY p.updated_at LIMIT 1",
                (time.time() - 180,),
            ).fetchone()
            if row:
                lease = time.time()
                db.execute(
                    "UPDATE project_analysis SET state='running',updated_at=? WHERE project_id=?",
                    (lease, row[0]),
                )
        if not row:
            if once:
                return
            time.sleep(3)
            continue
        state, detail, payload = "done", "", {}
        try:
            project = service.resolve(row["root"])
            if not load_project(project.root).index_knip:
                raise ValueError("Project no longer opts in to Knip")
            payload = analyze(service, project, js_worker)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            state, detail = "failed", type(exc).__name__
        with service.index.connect(write=True) as db:
            db.execute(
                "UPDATE project_analysis SET state=?,updated_at=?,payload=?,detail=? "
                "WHERE project_id=? AND digest=? AND state='running' AND updated_at=?",
                (state, time.time(), json.dumps(payload), detail, row[0], row[1], lease),
            )


# Expose saved graph analysis without rerunning or importing project code.
def report(service, selector):
    project = service.resolve(selector)
    with service.index.connect() as db:
        row = db.execute(
            "SELECT state,detail,payload FROM project_analysis WHERE project_id=?", (project.id,)
        ).fetchone()
    return ProjectAnalysis(
        project_id=project.id,
        state=row[0] if row else "missing",
        detail=row[1] if row else "",
        payload=json.loads(row[2]) if row else {},
    )
