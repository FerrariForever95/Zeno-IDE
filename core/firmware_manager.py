"""
firmware_manager.py — Firmware Management.

After every successful build, the IDE prompts for a firmware name and this
module creates:

    FerrariForever95/CoreData/firmware/<firmware-name>/

containing the firmware binaries, build log, a JSON manifest, metadata
(git commit, SDK version, timestamps), and the active build configuration —
all copied, never symlinked, so each snapshot is self-contained.
"""

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core.paths import RepoLayout
from core.config_manager import BuildProfile
from core.logging_util import get_logger

log = get_logger("firmware_manager")


class FirmwareManager:
    def __init__(self, layout: RepoLayout):
        self.layout = layout

    def _git_commit(self) -> str:
        try:
            out = subprocess.run(
                ["git", "-C", str(self.layout.repo), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=5,
            )
            if out.returncode == 0:
                return out.stdout.strip()
        except Exception as e:
            log.warning(f"Could not read git commit: {e}")
        return "unknown"

    def _git_branch(self) -> str:
        try:
            out = subprocess.run(
                ["git", "-C", str(self.layout.repo), "branch", "--show-current"],
                capture_output=True, text=True, timeout=5,
            )
            if out.returncode == 0:
                return out.stdout.strip() or "detached"
        except Exception as e:
            log.warning(f"Could not read git branch: {e}")
        return "unknown"

    def _idf_version(self) -> str:
        version_file = None
        import os
        idf_path = os.environ.get("IDF_PATH")
        if idf_path:
            version_file = Path(idf_path) / "version.txt"
        if version_file and version_file.exists():
            return version_file.read_text().strip()
        return "not loaded"

    def save_firmware(
        self,
        firmware_name: str,
        profile: BuildProfile,
        build_log_text: str,
        build_duration: float,
    ) -> Path:
        """Create the firmware snapshot folder and populate it. Returns the folder path."""
        if not firmware_name or "/" in firmware_name or firmware_name.strip() == "":
            raise ValueError("Invalid firmware name")

        dest = self.layout.firmware_output_dir(firmware_name)
        dest.mkdir(parents=True, exist_ok=True)
        log.info(f"Saving firmware snapshot to {dest}")

        # ── Copy binaries ────────────────────────────────────────────────
        binaries = {
            "bootloader.bin": self.layout.fw_bootloader,
            "partition-table.bin": self.layout.fw_partition,
            "micropython.bin": self.layout.fw_micropython,
            "firmware-merged.bin": self.layout.build_dir / "firmware-merged.bin",
        }
        copied = {}
        for name, src in binaries.items():
            if src.exists():
                dst = dest / name
                shutil.copy2(src, dst)
                copied[name] = dst.stat().st_size
            else:
                log.warning(f"Expected firmware artifact missing: {src}")

        # ── Also copy merged image to OSBuild/firmware_releases/<name>/<name>.bin
        merged_src = self.layout.build_dir / "firmware-merged.bin"
        if merged_src.exists():
            rel_dir = self.layout.repo / "firmware_releases" / firmware_name
            rel_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(merged_src, rel_dir / f"{firmware_name}.bin")

        # ── Copy sdkconfig if present ────────────────────────────────────
        if self.layout.build_sdkconfig.exists():
            shutil.copy2(self.layout.build_sdkconfig, dest / "sdkconfig")

        # ── Write build log ──────────────────────────────────────────────
        (dest / "build.log").write_text(build_log_text)

        # ── Write build configuration (the active profile) ──────────────
        (dest / "build_config.json").write_text(json.dumps(profile.to_dict(), indent=2))

        # ── Metadata / manifest ───────────────────────────────────────────
        metadata = {
            "firmware_name": firmware_name,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "build_duration_seconds": round(build_duration, 2),
            "board": profile.board_config.get("target_board"),
            "profile_name": profile.name,
            "git_commit": self._git_commit(),
            "git_branch": self._git_branch(),
            "idf_version": self._idf_version(),
            "binaries": copied,
            "repo_path": str(self.layout.repo),
        }
        (dest / "manifest.json").write_text(json.dumps(metadata, indent=2))

        log.info(f"Firmware snapshot '{firmware_name}' saved ({len(copied)} binaries)")
        return dest

    def list_saved_firmwares(self) -> list:
        root = self.layout.firmware_root
        if not root.exists():
            return []
        return sorted([p.name for p in root.iterdir() if p.is_dir()])

    def load_manifest(self, firmware_name: str) -> Optional[dict]:
        manifest_path = self.layout.firmware_output_dir(firmware_name) / "manifest.json"
        if manifest_path.exists():
            return json.loads(manifest_path.read_text())
        return None
