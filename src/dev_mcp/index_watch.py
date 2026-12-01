"""Foreground, bounded filesystem notification watcher."""

import threading
from pathlib import Path

from watchfiles import watch

from .config import load_project
from .index_models import WatchResult
from .index_store import IndexStore
from .indexing import language_for, permitted, refresh
from .models import Project


# Keep watch index behavior consistent across callers.
def watch_index(store: IndexStore, project: Project, seconds: int = 30) -> WatchResult:
    if not 1 <= seconds <= 300:
        raise ValueError("seconds must be 1–300")
    first = refresh(store, project)
    result = WatchResult(project_id=project.id, refreshes=1, events=0, stats=first.stats)
    stop = threading.Event()
    timer = threading.Timer(seconds, stop.set)
    timer.daemon = True
    timer.start()

    # Keep relevant behavior consistent across callers.
    def relevant(change, path):
        candidate = Path(path)
        try:
            relative = candidate.relative_to(project.root).as_posix()
        except ValueError:
            return False
        if candidate.name in {".gitignore", ".dev-mcp.yml"}:
            return ".git" not in Path(relative).parts
        return permitted(relative, load_project(project.root).index_exclude) and (
            language_for(candidate) is not None or not candidate.suffix
        )

    try:
        for changes in watch(
            project.root,
            stop_event=stop,
            debounce=300,
            rust_timeout=500,
            raise_interrupt=False,
            watch_filter=relevant,
        ):
            result.events += len(changes)
            result.stats = refresh(store, project).stats
            result.refreshes += 1
    finally:
        timer.cancel()
    result.stats = refresh(store, project).stats
    result.refreshes += 1
    return result
