"""
workspace_manager.py — Development Workspace.

Lets the user temporarily include/exclude files and folders from a build
WITHOUT touching the actual repository. State is stored per-repo in
.config/ide_workspace.json as a simple exclude-list; the build engine
consults this list and skips excluded paths when it stages/copies files
or passes --exclude style flags, while the files themselves remain
untouched on disk in the repo.
"""

import json
from pathlib import Path
from typing import Set

from core.paths import RepoLayout
from core.logging_util import get_logger

log = get_logger("workspace_manager")


class WorkspaceManager:
    def __init__(self, layout: RepoLayout):
        self.layout = layout
        self.state_file = layout.config_dir / "ide_workspace.json"
        self.excluded: Set[str] = set()  # relative paths (posix) from repo root
        self._load()

    def _load(self):
        if self.state_file.exists():
            try:
                data = json.loads(self.state_file.read_text())
                self.excluded = set(data.get("excluded", []))
                log.info(f"Loaded workspace state ({len(self.excluded)} excluded paths)")
            except (json.JSONDecodeError, OSError) as e:
                log.error(f"Failed to load workspace state: {e}")

    def save(self):
        try:
            self.layout.config_dir.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({"excluded": sorted(self.excluded)}, indent=2))
            log.info("Saved workspace state")
        except OSError as e:
            log.error(f"Failed to save workspace state: {e}")
            raise

    def _rel(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.layout.repo.resolve()).as_posix())
        except ValueError:
            return str(path.as_posix())

    def exclude(self, path: Path):
        rel = self._rel(path)
        self.excluded.add(rel)
        log.info(f"Excluded from build: {rel}")
        self.save()

    def include(self, path: Path):
        rel = self._rel(path)
        self.excluded.discard(rel)
        log.info(f"Included in build: {rel}")
        self.save()

    def is_excluded(self, path: Path) -> bool:
        rel = self._rel(path)
        return any(rel == e or rel.startswith(e + "/") for e in self.excluded)

    def toggle(self, path: Path):
        if self.is_excluded(path):
            self.include(path)
        else:
            self.exclude(path)

    def list_excluded(self) -> list:
        return sorted(self.excluded)
