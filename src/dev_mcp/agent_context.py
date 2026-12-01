"""Read project-scoped instructions, without evaluating imports or code."""

import hashlib
from pathlib import Path

from .agent_models import InstructionFile, Instructions
from .models import Project

MAX_INSTRUCTION_BYTES = 32 * 1024
MAX_INSTRUCTIONS = 24


def target_directory(project: Project, target: str | None) -> Path:
    path = (project.root / (target or ".")).resolve()
    if not path.is_relative_to(project.root):
        raise ValueError("Target must remain in the selected project")
    # A nonexistent target is treated as a prospective file.
    return path if path.is_dir() else path.parent


def read_instruction(project: Project, path: Path, kind: str) -> InstructionFile | None:
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        return None
    with path.open("rb") as stream:
        raw = stream.read(MAX_INSTRUCTION_BYTES + 1)
    truncated = len(raw) > MAX_INSTRUCTION_BYTES
    raw = raw[:MAX_INSTRUCTION_BYTES]
    return InstructionFile(path=path.relative_to(project.root).as_posix(),
        scope=path.parent.relative_to(project.root).as_posix(), kind=kind,
        text=raw.decode("utf-8-sig", errors="replace"), sha256=hashlib.sha256(raw).hexdigest(),
        truncated=truncated)


def instruction_files(project: Project, target: str | None = None) -> Instructions:
    result = Instructions(project_id=project.id, target=target)
    # Root-level instructions, AGENTS.override.md takes precedence over AGENTS.md.
    folder = target_directory(project, target)
    directories = [project.root, *reversed([p for p in (folder, *folder.parents)
                   if p != project.root and p.is_relative_to(project.root)])]
    for directory in directories:
        for names, kind in ((("AGENTS.override.md", "AGENTS.md"), "agents"), (("CLAUDE.md",), "claude")):
            for name in names:
                try:
                    item = read_instruction(project, directory / name, kind)
                except OSError:
                    result.warnings.append("Unreadable instruction file")
                    continue
                if item is not None:
                    if len(result.files) >= MAX_INSTRUCTIONS:
                        result.truncated = True
                        return result
                    result.files.append(item)
                    break
    result.truncated |= any(item.truncated for item in result.files)
    result.warnings.append("Applicable root-to-target files only; client-specific global rules and imports are not expanded.")
    return result
