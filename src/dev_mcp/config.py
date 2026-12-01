import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from platformdirs import user_config_path, user_data_path
from ruamel.yaml import YAML

from .models import ConfigResult, GlobalConfig, ProjectConfig

PROJECT_CONFIG = ".dev-mcp.yml"


# Keep config path behavior consistent across callers.
def config_path() -> Path:
    override = os.environ.get("DEV_MCP_CONFIG")
    return (
        Path(override).expanduser().resolve()
        if override
        else user_config_path("dev-mcp") / "config.yml"
    )


# Read yaml in a single reusable operation.
def read_yaml(path: Path):
    yaml = YAML(typ="safe")
    yaml.allow_duplicate_keys = False
    with path.open(encoding="utf-8") as stream:
        data = yaml.load(stream)
    return {} if data is None else data


# Load global in a single reusable operation.
def load_global(path: Path | None = None) -> GlobalConfig:
    path = path or config_path()
    return GlobalConfig.model_validate(read_yaml(path)) if path.is_file() else GlobalConfig()


# Resolve config path in a single reusable operation.
def resolve_config_path(value: Path, path: Path) -> Path:
    value = value.expanduser()
    return (path.parent / value).resolve()


# Keep registry path behavior consistent across callers.
def registry_path(config: GlobalConfig, path: Path) -> Path:
    override = os.environ.get("DEV_MCP_REGISTRY")
    if override:
        return Path(override).expanduser().resolve()
    if config.registry_path:
        return resolve_config_path(config.registry_path, path)
    return user_data_path("dev-mcp") / "registry.sqlite3"


# Load project in a single reusable operation.
def load_project(root: Path) -> ProjectConfig:
    path = root / PROJECT_CONFIG
    return ProjectConfig.model_validate(read_yaml(path)) if path.is_file() else ProjectConfig()


# Round-trip a global configuration, preserving existing comments.
def add_workspace(workspace: Path, path: Path | None = None) -> ConfigResult:
    """Round-trip a global configuration, preserving existing comments."""
    path = path or config_path()
    workspace = workspace.expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Workspace must be a directory")
    yaml = YAML()
    yaml.allow_duplicate_keys = False
    if path.is_file():
        with path.open(encoding="utf-8") as stream:
            data = yaml.load(stream)
        if data is None:
            data = {}
    else:
        data = {"schema_version": 1, "workspaces": []}
    model = GlobalConfig.model_validate(data)
    if workspace not in [resolve_config_path(item, path) for item in model.workspaces]:
        data.setdefault("workspaces", []).append(str(workspace))
    validated = GlobalConfig.model_validate(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            yaml.dump(data, stream)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return ConfigResult(path=path, config=validated)
