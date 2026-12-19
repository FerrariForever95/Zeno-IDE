"""
build_engine.py — Build Engine.

Wraps the underlying `make`/`idf.py` invocations (same commands builder1.sh
used) behind a clean, testable API. Runs builds in a background thread and
streams stdout/stderr lines to a callback so the UI's build console updates
live. Never blocks the Tkinter main loop.
"""

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core.paths import RepoLayout
from core.config_manager import BuildProfile
from core.logging_util import get_logger

log = get_logger("build_engine")

BUILD_JOBS = 12
_NINJA_PROGRESS_RE = re.compile(r"^\[(\d+)/(\d+)\]")

LineSink = Callable[[str], None]
DoneSink = Callable[[int, float], None]  # (return_code, duration_seconds)
ProgressSink = Callable[[int, int, str], None]  # (done, total, detail)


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
        Matches builder5.sh:
          CMAKE_BUILD_PARALLEL_LEVEL=12 make -j12 BOARD=<board>
        """
        board = profile.board_config.get("target_board", self.layout.board)
        cmd = ["make", f"-j{BUILD_JOBS}", f"BOARD={board}"]
        for feat, enabled in profile.features.items():
            var = f"ZENO_FEATURE_{feat.upper()}"
            cmd.append(f"{var}={'1' if enabled else '0'}")
        opt = profile.board_config.get("optimization")
        if opt:
            cmd.append(f"OPT={opt}")
        return cmd

    def _submodules_command(self, profile: BuildProfile) -> list:
        board = profile.board_config.get("target_board", self.layout.board)
        return ["make", f"-j{BUILD_JOBS}", f"BOARD={board}", "submodules"]

    def _check_and_repair_spiram_oct(self, profile: BuildProfile, on_line: LineSink):
        """Ensure sdkconfig.spiram_sx has OCT PSRAM enabled when psram_mode == 'octal'."""
        if profile.board_config.get("psram_mode", "octal") != "octal":
            return
        spiram_cfg = self.layout.port_dir / "boards" / "sdkconfig.spiram_sx"
        if not spiram_cfg.is_file():
            return
        try:
            text = spiram_cfg.read_text()
            oct_ok = "CONFIG_SPIRAM_MODE_OCT=y" in text
            quad_disabled = "\nCONFIG_SPIRAM_MODE_QUAD=y" not in f"\n{text}"
            if oct_ok and quad_disabled:
                return
            ts = time.strftime("%Y%m%d_%H%M%S")
            backup = spiram_cfg.with_name(f"{spiram_cfg.name}.backup_{ts}")
            shutil.copy2(spiram_cfg, backup)
            lines = text.splitlines()
            new_lines = []
            saw_oct = False
            for ln in lines:
                if "CONFIG_SPIRAM_MODE_OCT" in ln:
                    new_lines.append("CONFIG_SPIRAM_MODE_OCT=y")
                    saw_oct = True
                elif ln.strip() == "CONFIG_SPIRAM_MODE_QUAD=y":
                    new_lines.append("# CONFIG_SPIRAM_MODE_QUAD is not set")
                else:
                    new_lines.append(ln)
            if not saw_oct:
                new_lines.append("CONFIG_SPIRAM_MODE_OCT=y")
            spiram_cfg.write_text("\n".join(new_lines) + "\n")
            on_line(f"[build_engine] Repaired OCT PSRAM config in {spiram_cfg.name} (backup: {backup.name})")
        except OSError as e:
            on_line(f"[build_engine] WARNING: could not check/repair {spiram_cfg}: {e}")

    def _merge_firmware_bin(self, profile: BuildProfile, merged_env: dict, on_line: LineSink) -> bool:
        """Create firmware-merged.bin via esptool merge_bin (matches builder5.sh §09)."""
        boot = self.layout.fw_bootloader
        part = self.layout.fw_partition
        app = self.layout.fw_micropython
        merged = self.layout.build_dir / "firmware-merged.bin"
        if not (boot.exists() and part.exists() and app.exists()):
            on_line("[build_engine] Skipping merge_bin: bootloader/partition/micropython binary missing.")
            return False

        flash_mb = profile.board_config.get("flash_size_mb", 16)
        cmd = [
            sys.executable, "-m", "esptool",
            "--chip", "esp32s3",
            "merge_bin",
            "--flash_mode", "dio",
            "--flash_size", f"{flash_mb}MB",
            "--flash_freq", "80m",
            "-o", str(merged),
            "0x0", str(boot),
            "0x8000", str(part),
            "0x10000", str(app),
        ]
        on_line(f"[build_engine] Merging firmware image -> {merged.name} ({flash_mb}MB dio 80m)...")
        on_line(f"$ {' '.join(cmd)}")
        try:
            proc = subprocess.run(
                cmd, cwd=str(self.layout.port_dir),
                capture_output=True, text=True, env=merged_env,
            )
            for ln in (proc.stdout + proc.stderr).splitlines():
                if ln.strip():
                    on_line(ln)
            if proc.returncode == 0 and merged.exists():
                on_line(f"[build_engine] Merged image created: {merged}")
                return True
            on_line(f"[build_engine] WARNING: merge_bin failed (rc={proc.returncode})")
        except Exception as e:
            on_line(f"[build_engine] WARNING: merge_bin error: {e}")
        return False

    def run_build(
        self,
        profile: BuildProfile,
        clean: bool,
        on_line: LineSink,
        on_done: DoneSink,
        on_progress: Optional[ProgressSink] = None,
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
            merged_env["CMAKE_BUILD_PARALLEL_LEVEL"] = str(BUILD_JOBS)
            if self.env_overrides:
                on_line(f"[build_engine] Using loaded ESP-IDF environment "
                         f"({len(self.env_overrides)} vars, PATH includes idf.py toolchain)")
            else:
                on_line("[build_engine] WARNING: no ESP-IDF environment loaded — "
                         "builds will use the IDE's own PATH. Load ESP-IDF in the "
                         "Toolchain panel first if idf.py is required.")

            part_csv = profile.board_config.get("partition_table", "")
            if part_csv:
                on_line(f"[build_engine] Board={profile.board_config.get('target_board', self.layout.board)}  "
                        f"Jobs={BUILD_JOBS}  Partition={part_csv}")
            self._check_and_repair_spiram_oct(profile, on_line)

            def run_step(cmd: list) -> int:
                on_line(f"$ {' '.join(cmd)}")
                try:
                    self._proc = subprocess.Popen(
                        cmd, cwd=str(self.layout.port_dir),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, bufsize=1, env=merged_env,
                    )
                    for line in self._proc.stdout:
                        stripped = line.rstrip("\n")
                        on_line(stripped)
                        if on_progress is not None:
                            m = _NINJA_PROGRESS_RE.match(stripped)
                            if m:
                                on_progress(int(m.group(1)), int(m.group(2)), stripped)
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
                board_dir = self.layout.build_dir
                if board_dir.exists():
                    on_line(f"[build_engine] Removing {board_dir} ...")
                    log.info(f"Removing build directory {board_dir}")
                    try:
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

            if rc == 0 and not self._cancelled:
                self._merge_firmware_bin(profile, merged_env, on_line)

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
