"""
diagnostics.py — Diagnostics Mode.

Runs a battery of environment checks (mirroring builder1.sh's env_verify /
repair routines) and reports pass/fail/repairable per check, with an
optional auto-repair action.
"""

import os
from dataclasses import dataclass
from typing import Callable, Optional
from pathlib import Path

from core.paths import RepoLayout
from core.toolchain_manager import ToolchainManager
from core.logging_util import get_logger

log = get_logger("diagnostics")


@dataclass
class DiagnosticResult:
    check_name: str
    passed: bool
    message: str
    repair_available: bool = False
    repair_fn: Optional[Callable[[], str]] = None


class DiagnosticsEngine:
    def __init__(self, layout: RepoLayout):
        self.layout = layout
        self.toolchain = ToolchainManager()

    def run_all(self) -> list[DiagnosticResult]:
        checks = [
            self._check_repo_layout,
            self._check_board_dir,
            self._check_git_present,
            self._check_make_present,
            self._check_idf_loaded,
            self._check_idf_py_on_path,
            self._check_build_dir_writable,
            self._check_partition_table,
        ]
        results = []
        for check in checks:
            try:
                results.append(check())
            except Exception as e:
                log.error(f"Diagnostic check {check.__name__} raised: {e}")
                results.append(DiagnosticResult(check.__name__, False, f"Check crashed: {e}"))
        return results

    def _check_repo_layout(self) -> DiagnosticResult:
        ok = self.layout.is_valid()
        return DiagnosticResult(
            "Repository layout",
            ok,
            f"ports/esp32 {'found' if ok else 'NOT FOUND'} at {self.layout.port_dir}",
        )

    def _check_board_dir(self) -> DiagnosticResult:
        ok = self.layout.board_dir.is_dir()
        return DiagnosticResult(
            "Board directory",
            ok,
            f"Board dir {'found' if ok else 'missing'}: {self.layout.board_dir}",
        )

    def _check_git_present(self) -> DiagnosticResult:
        status = self.toolchain.check_git()
        return DiagnosticResult("Git availability", status.found, status.notes or status.version)

    def _check_make_present(self) -> DiagnosticResult:
        status = self.toolchain.check_make()
        return DiagnosticResult("Make availability", status.found, status.notes or status.path)

    def _repair_load_idf(self) -> str:
        idf_path = self.toolchain.find_likely_idf_path()
        if not idf_path:
            raise RuntimeError("No ESP-IDF installation found (expected export.sh in ~/esp or ~/.espressif).")
        env = self.toolchain.load_idf_env(idf_path)
        return f"Loaded ESP-IDF from {idf_path} ({len(env)} vars)"

    def _check_idf_loaded(self) -> DiagnosticResult:
        status = self.toolchain.check_idf()
        return DiagnosticResult(
            "ESP-IDF loaded", status.found,
            status.notes or f"v{status.version} at {status.path}",
            repair_available=not status.found,
            repair_fn=None if status.found else self._repair_load_idf,
        )

    def _check_idf_py_on_path(self) -> DiagnosticResult:
        """
        Catches exactly the 'says loaded but idf.py not found' bug: IDF_PATH
        being set is not the same as idf.py being reachable by the build
        subprocess's PATH. This checks the actual PATH idf.py would use.
        """
        import shutil
        found = shutil.which("idf.py") is not None
        return DiagnosticResult(
            "idf.py reachable on PATH", found,
            "idf.py found on current PATH" if found else
            "idf.py NOT on PATH — load ESP-IDF via Toolchain tab, or check "
            "that export.sh ran successfully and IDF_PATH/export.sh exists",
            repair_available=not found,
            repair_fn=None if found else self._repair_load_idf,
        )

    def _check_build_dir_writable(self) -> DiagnosticResult:
        parent = self.layout.port_dir
        writable = parent.exists() and os.access(parent, os.W_OK) if parent.exists() else False
        return DiagnosticResult(
            "Build directory writable", writable,
            "OK" if writable else f"Cannot write to {parent}",
        )

    def _check_partition_table(self) -> DiagnosticResult:
        ok = self.layout.partition_4mib.exists() or self.layout.partition_8mib_ota.exists()
        return DiagnosticResult(
            "Partition table present", ok,
            "OK" if ok else "No known partition CSV found",
        )

