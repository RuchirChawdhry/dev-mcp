from pathlib import Path

import pytest

from dev_mcp.service import DevelopmentService


# Keep service behavior consistent across callers.
@pytest.fixture
def service(tmp_path: Path, monkeypatch) -> DevelopmentService:
    config = tmp_path / "config.yml"
    registry = tmp_path / "registry.sqlite3"
    monkeypatch.setenv("DEV_MCP_CONFIG", str(config))
    monkeypatch.setenv("DEV_MCP_REGISTRY", str(registry))
    return DevelopmentService()


# Keep make project behavior consistent across callers.
@pytest.fixture
def make_project(tmp_path):
    # Keep create behavior consistent across callers.
    def create(name: str, folder: str | None = None) -> Path:
        root = tmp_path / (folder or name)
        root.mkdir(parents=True)
        (root / "pyproject.toml").write_text(
            f'[project]\nname = "{name}"\ndependencies = ["fastapi"]\n', encoding="utf-8"
        )
        (root / "Taskfile.yml").write_text(
            "version: '3'\ntasks:\n  check:\n    desc: Check project\n"
            "    cmds: [exit 99]\n  private:\n    internal: true\n",
            encoding="utf-8",
        )
        return root.resolve()

    return create
