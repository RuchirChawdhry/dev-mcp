"""Foreground, bounded filesystem notification watcher."""

import threading

from watchfiles import watch

from .index_models import WatchResult
from .index_store import IndexStore
from .indexing import refresh
from .models import Project


def watch_index(store: IndexStore, project: Project, seconds: int = 30) -> WatchResult:
    if not 1 <= seconds <= 300:
        raise ValueError("seconds must be 1–300")
    first = refresh(store, project)
    result = WatchResult(project_id=project.id, refreshes=1, events=0, stats=first.stats)
    stop = threading.Event()
    timer = threading.Timer(seconds, stop.set)
    timer.daemon = True
    timer.start()
    try:
        for changes in watch(project.root, stop_event=stop, debounce=300,
                             rust_timeout=500, raise_interrupt=False):
            result.events += len(changes)
            result.stats = refresh(store, project).stats
            result.refreshes += 1
    finally:
        timer.cancel()
    return result
