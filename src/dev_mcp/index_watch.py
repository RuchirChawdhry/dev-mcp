"""Native filesystem notifications for bounded watches and persistent indexing."""

import threading
from pathlib import Path

from watchfiles import watch

from .config import load_project
from .index_models import WatchResult
from .index_store import IndexStore
from .indexing import language_for, permitted, refresh, refresh_paths
from .models import Project

POLICY_FILES = {".gitignore", ".dev-mcp.yml", ".git"}


# Ignore Git object churn but reconcile when the checkout or ignore policy changes.
def policy_event(relative: str) -> bool:
    parts = Path(relative).parts
    if ".git" in parts:
        tail = parts[parts.index(".git") + 1 :]
        return tail in {(), ("index",), ("HEAD",), ("info", "exclude"), ("config",)}
    return Path(relative).name in POLICY_FILES


# Keep configuration in memory and reload only on a policy event.
class ProjectWatcher:
    # Initialize the exclusion snapshot and project identity.
    def __init__(self, store: IndexStore, project: Project):
        self.store = store
        self.project = project
        self.excludes = load_project(project.root).index_exclude

    # Select source and directory events without reparsing YAML.
    def relevant(self, change, path: str) -> bool:
        try:
            relative = Path(path).relative_to(self.project.root).as_posix()
        except ValueError:
            return False
        if policy_event(relative):
            return True
        candidate = Path(relative)
        return permitted(relative, self.excludes) and (
            language_for(candidate) is not None
            or not candidate.suffix
            or Path(path).is_dir()
            or change == 3
        )

    # Reconcile policy changes; otherwise update just the notified paths.
    def apply(self, changes):
        paths = {
            Path(path).relative_to(self.project.root).as_posix()
            for change, path in changes
            if self.relevant(change, path)
        }
        if not paths:
            return None
        if any(policy_event(path) for path in paths):
            self.excludes = load_project(self.project.root).index_exclude
            return refresh(self.store, self.project)
        return refresh_paths(self.store, self.project, paths, self.excludes)


# Preserve the existing bounded CLI watcher and its final recovery reconciliation.
def watch_index(store: IndexStore, project: Project, seconds: int = 30) -> WatchResult:
    if not 1 <= seconds <= 300:
        raise ValueError("seconds must be 1–300")
    watcher = ProjectWatcher(store, project)
    first = refresh(store, project)
    result = WatchResult(project_id=project.id, refreshes=1, events=0, stats=first.stats)
    stop = threading.Event()
    timer = threading.Timer(seconds, stop.set)
    timer.daemon = True
    timer.start()

    try:
        for changes in watch(
            project.root,
            stop_event=stop,
            debounce=300,
            rust_timeout=500,
            raise_interrupt=False,
            watch_filter=watcher.relevant,
        ):
            result.events += len(changes)
            update = watcher.apply(changes)
            if update is not None:
                result.stats = update.stats
                result.refreshes += 1
    finally:
        timer.cancel()
    result.stats = refresh(store, project).stats
    result.refreshes += 1
    return result
