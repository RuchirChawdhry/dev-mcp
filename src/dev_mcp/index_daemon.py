"""Persistent workspace notification loop, independent of MCP transports."""

import logging
import os
from pathlib import Path
from threading import Event

from watchfiles import watch

from .discovery import inspect_project
from .index_watch import ProjectWatcher
from .indexing import clear_index, permitted, refresh

LOG = logging.getLogger(__name__)


# Discover Git repositories only inside explicitly configured workspace roots.
def git_roots(root: Path):
    for directory, dirs, files in os.walk(root, followlinks=False):
        base = Path(directory)
        if ".git" in dirs or ".git" in files:
            yield base
        dirs[:] = [
            name
            for name in dirs
            if permitted(name, [])
            and not (base / name).is_symlink()
            and not getattr(base / name, "is_junction", lambda: False)()
        ]


# Keep repository discovery and indexing alive until the supervisor stops the service.
def run_index_daemon(service, roots: list[Path], stop: Event | None = None):
    roots = list(dict.fromkeys(root.resolve(strict=True) for root in roots))
    if not roots or any(not root.is_dir() for root in roots):
        raise ValueError("Configure at least one existing workspace directory")
    watchers: dict[Path, ProjectWatcher] = {}

    # Register and index a newly discovered repository without trusting its tasks.
    def add(root: Path):
        if root in watchers:
            return
        try:
            project = inspect_project(root)
            if project.git is None or project.git.root != root:
                return
            service.registry.register(project)
            refresh(service.index, project)
            watchers[root] = ProjectWatcher(service.index, project)
        except (OSError, ValueError) as exc:
            LOG.warning("Cannot index %s: %s", root, exc)

    # Recover repositories introduced by a directory move or a new Git marker.
    def discover_at(path: Path):
        if path.is_dir() and not path.is_symlink():
            for root in git_roots(path):
                add(root)

    # Start with the existing workspaces; later discovery is notification-driven.
    for root in roots:
        discover_at(root)
    try:
        for changes in watch(
            *roots, stop_event=stop, debounce=300, watch_filter=None, raise_interrupt=False
        ):
            grouped: dict[Path, set] = {}
            for change, raw in changes:
                path = Path(raw)
                if change == 1 and path.is_dir() and path.name != ".git":
                    discover_at(path)
                if path.name == ".git" and path.exists():
                    add(path.parent)
                for root in (path, *path.parents):
                    if root in watchers:
                        grouped.setdefault(root, set()).add((change, raw))
                        break
            for root, watcher in list(watchers.items()):
                if not root.exists() or not (root / ".git").exists():
                    clear_index(service.index, watcher.project)
                    del watchers[root]
            for root, events in grouped.items():
                if root not in watchers:
                    continue
                try:
                    watchers[root].apply(events)
                except (OSError, ValueError) as exc:
                    LOG.warning("Reconciliation failed for %s: %s", root, exc)
                    try:
                        refresh(service.index, watchers[root].project)
                    except (OSError, ValueError) as recovery:
                        LOG.warning("Cannot recover %s: %s", root, recovery)
    finally:
        # Preserve committed batches even if the service is interrupted.
        pass
