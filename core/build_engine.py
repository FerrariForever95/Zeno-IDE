"""
build_engine.py — Build Engine.

Wraps the underlying `make`/`idf.py` invocations (same commands builder1.sh
used) behind a clean, testable API. Runs builds in a background thread and
streams stdout/stderr lines to a callback so the UI's build console updates
live. Never blocks the Tkinter main loop.
"""

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core.paths import RepoLayout
from core.config_manager import BuildProfile
from core.logging_util import get_logger

log = get_logger("build_engine")

LineSink = Callable[[str], None]
DoneSink = Callable[[int, float], None]  # (return_code, duration_seconds)


class BuildResult:
    def __init__(self):
        self.return_code: Optional[int] = None
        self.duration: float = 0.0
        self.log_lines: list[str] = []
        self.success: bool = False


class BuildEngine:
    """Runs builds for the active repo/board/profile."""

    def __init__(self, layout: RepoLayout):
        self.layout = layout
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._cancelled = False
        # Extra environment variables (e.g. from a loaded ESP-IDF export.sh)
        # to merge on top of os.environ for every build subprocess.
        self.env_overrides: dict = {}

    def set_env_overrides(self, env: dict):
        """Called by the Toolchain panel after loading ESP-IDF so builds
        actually inherit idf.py / the toolchain PATH, instead of the loaded
        environment sitting unused in the UI layer."""
        self.env_overrides = dict(env) if env else {}
        log.info(f"Build environment overrides set ({len(self.env_overrides)} vars)")

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self):
        if self._proc and self.is_running():
            log.warning("Build cancelled by user")
            self._cancelled = True
            self._proc.terminate()

    def _build_command(self, profile: BuildProfile, clean: bool) -> list:
        """
        NOTE: this repo's Makefile has NO 'clean' target — confirmed against
        the original builder1.sh, whose build_clean() does NOT call
        'make clean'. It instead: (1) rm -rf's the build-<BOARD> directory,
        (2) runs 'make BOARD=<board> submodules', (3) runs plain
        'make BOARD=<board>'. Calling 'make ... clean' (as an earlier
        version of this method did) fails instantly with GNU make's
        "No rule to make target 'clean'" (rc=2) — that was the real bug,
        not a missing idf.py. See run_build() for the actual clean sequence.
        """
        board = profile.board_config.get("target_board", self.layout.board)
        cmd = ["make", f"BOARD={board}"]
        # Feature flags surfaced as make variables; real repo Makefiles would
        # need matching variable names — this stays generic/extensible.
        for feat, enabled in profile.features.items():
            var = f"ZENO_FEATURE_{feat.upper()}"
            cmd.append(f"{var}={'1' if enabled else '0'}")
        opt = profile.board_config.get("optimization")
        if opt:
            cmd.append(f"OPT={opt}")
        return cmd

    def _submodules_command(self, profile: BuildProfile) -> list:
        board = profile.board_config.get("target_board", self.layout.board)
        return ["make", f"BOARD={board}", "submodules"]

    def run_build(
        self,
        profile: BuildProfile,
        clean: bool,
        on_line: LineSink,
        on_done: DoneSink,
    ):
        """Kick off a build asynchronously. Safe to call from the UI thread."""
        if self.is_running():
            on_line("[build_engine] A build is already running.")
            return

        if not self.layout.is_valid():
            on_line(f"[build_engine] ERROR: repo not found at {self.layout.port_dir}")
            on_done(1, 0.0)
            return

        self._cancelled = False

        def worker():
            start = time.time()
            merged_env = os.environ.copy()
            merged_env.update(self.env_overrides)
            if self.env_overrides:
                on_line(f"[build_engine] Using loaded ESP-IDF environment "
                         f"({len(self.env_overrides)} vars, PATH includes idf.py toolchain)")
            else:
                on_line("[build_engine] WARNING: no ESP-IDF environment loaded — "
                         "builds will use the IDE's own PATH. Load ESP-IDF in the "
                         "Toolchain panel first if idf.py is required.")

            def run_step(cmd: list) -> int:
                on_line(f"$ {' '.join(cmd)}")
                try:
                    self._proc = subprocess.Popen(
                        cmd, cwd=str(self.layout.port_dir),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, bufsize=1, env=merged_env,
                    )
                    for line in self._proc.stdout:
                        on_line(line.rstrip("\n"))
                    self._proc.wait()
                    return self._proc.returncode
                except FileNotFoundError as e:
                    on_line(f"[build_engine] ERROR: 'make' itself was not found: {e}")
                    return 127
                except Exception as e:
                    on_line(f"[build_engine] ERROR: {e}")
                    return 1

            rc = 0
            if clean:
                # Matches build_clean() in builder1.sh exactly: this repo's
                # Makefile has no 'clean' target, so cleaning means removing
                # the build-<BOARD> directory directly, then re-running
                # submodules + the main build from scratch.
                board_dir = self.layout.build_dir
                if board_dir.exists():
                    on_line(f"[build_engine] Removing {board_dir} ...")
                    log.info(f"Removing build directory {board_dir}")
                    try:
                        import shutil
                        shutil.rmtree(board_dir)
                        on_line(f"[build_engine] Removed {board_dir}")
                    except OSError as e:
                        on_line(f"[build_engine] ERROR removing {board_dir}: {e}")
                        duration = time.time() - start
                        log.info(f"Build finished rc=1 duration={duration:.1f}s")
                        on_done(1, duration)
                        return
                else:
                    on_line(f"[build_engine] {board_dir} does not exist, skipping removal")

                if self._cancelled:
                    on_line("[build_engine] Build cancelled.")
                    on_done(130, time.time() - start)
                    return

                on_line("[build_engine] Running submodules step ...")
                rc = run_step(self._submodules_command(profile))
                if rc != 0:
                    on_line(f"[build_engine] submodules step failed (rc={rc}); aborting build.")
                    duration = time.time() - start
                    log.info(f"Build finished rc={rc} duration={duration:.1f}s")
                    on_done(rc, duration)
                    return

            if self._cancelled:
                on_line("[build_engine] Build cancelled.")
                on_done(130, time.time() - start)
                return

            on_line("[build_engine] Running main build ...")
            rc = run_step(self._build_command(profile, clean=False))

            duration = time.time() - start
            if self._cancelled:
                on_line("[build_engine] Build cancelled.")
                rc = rc or 130
            elif rc == 2 and duration < 0.5:
                on_line(
                    "[build_engine] NOTE: make exited instantly with code 2 — "
                    "GNU make's \"No rule to make target ...\" error. Check the "
                    "make error line just above for the exact missing target."
                )
            elif rc != 0 and duration < 0.5:
                on_line(
                    f"[build_engine] NOTE: make exited almost instantly (rc={rc}) — "
                    "check the make error line just above for the real cause."
                )
            log.info(f"Build finished rc={rc} duration={duration:.1f}s")
            on_done(rc, duration)

        self._thread = threading.Thread(target=worker, daemon=True)
        self._thread.start()

    def firmware_artifacts_exist(self) -> bool:
        return self.layout.fw_micropython.exists()
