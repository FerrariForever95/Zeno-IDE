"""
git_integration.py — Git Integration.

Thin, testable wrapper around the `git` CLI. Every method returns
structured data (never raw stdout dumped straight to UI) and raises
GitError with a clear message on failure so the UI can display it
gracefully instead of crashing.
"""

import subprocess
from pathlib import Path
from dataclasses import dataclass

from core.logging_util import get_logger

log = get_logger("git_integration")


class GitError(Exception):
    pass


@dataclass
class GitFileStatus:
    path: str
    status: str  # e.g. "M", "A", "D", "??"


class GitIntegration:
    def __init__(self, repo_root: Path):
        self.repo_root = Path(repo_root)

    def _run(self, args: list, timeout=15) -> str:
        try:
            result = subprocess.run(
                ["git", "-C", str(self.repo_root)] + args,
                capture_output=True, text=True, timeout=timeout,
            )
        except FileNotFoundError:
            raise GitError("git executable not found on PATH")
        except subprocess.TimeoutExpired:
            raise GitError(f"git {' '.join(args)} timed out")

        if result.returncode != 0:
            raise GitError(result.stderr.strip() or f"git {' '.join(args)} failed")
        return result.stdout

    def is_repo(self) -> bool:
        return (self.repo_root / ".git").exists()

    def status(self) -> list[GitFileStatus]:
        out = self._run(["status", "--porcelain"])
        entries = []
        for line in out.splitlines():
            if not line.strip():
                continue
            code = line[:2].strip()
            path = line[3:]
            entries.append(GitFileStatus(path=path, status=code or "??"))
        return entries

    def current_branch(self) -> str:
        return self._run(["branch", "--show-current"]).strip() or "(detached HEAD)"

    def branches(self) -> list[str]:
        out = self._run(["branch", "--format=%(refname:short)"])
        return [b.strip() for b in out.splitlines() if b.strip()]

    def diff(self, path: str = None) -> str:
        args = ["diff"]
        if path:
            args.append(path)
        return self._run(args)

    def commit(self, message: str, files: list = None):
        if not message.strip():
            raise GitError("Commit message cannot be empty")
        if files:
            self._run(["add"] + files)
        else:
            self._run(["add", "-A"])
        self._run(["commit", "-m", message])
        log.info(f"Committed: {message}")

    def pull(self) -> str:
        log.info("git pull")
        return self._run(["pull"], timeout=60)

    def push(self) -> str:
        log.info("git push")
        return self._run(["push"], timeout=60)

    def stash(self, message: str = "") -> str:
        args = ["stash", "push"]
        if message:
            args += ["-m", message]
        log.info("git stash push")
        return self._run(args)

    def stash_list(self) -> list:
        out = self._run(["stash", "list"])
        return [l for l in out.splitlines() if l.strip()]

    def stash_pop(self) -> str:
        log.info("git stash pop")
        return self._run(["stash", "pop"])

    def history(self, limit: int = 50) -> list:
        out = self._run([
            "log", f"-{limit}",
            "--pretty=format:%H|%an|%ad|%s", "--date=short",
        ])
        commits = []
        for line in out.splitlines():
            parts = line.split("|", 3)
            if len(parts) == 4:
                commits.append({
                    "hash": parts[0], "author": parts[1],
                    "date": parts[2], "message": parts[3],
                })
        return commits

    def checkout_branch(self, name: str, create: bool = False):
        args = ["checkout"]
        if create:
            args.append("-b")
        args.append(name)
        log.info(f"git checkout {'--branch ' if create else ''}{name}")
        self._run(args)
