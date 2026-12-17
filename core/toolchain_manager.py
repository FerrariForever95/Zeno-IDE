"""
toolchain_manager.py — Toolchain Manager.

Detects and reports on ESP-IDF, MicroPython, Python environments, and
required dependencies. Provides load/activation helpers similar to
`. $IDF_PATH/export.sh` in builder1.sh, but surfaced as structured data
for the UI rather than sourcing shell scripts (which Python can't do
directly) — instead we compute the resulting env vars and store them for
use by the build engine's subprocess calls.
"""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from core.logging_util import get_logger

log = get_logger("toolchain_manager")


@dataclass
class ToolStatus:
    name: str
    found: bool
    version: str = ""
    path: str = ""
    notes: str = ""


class ToolchainManager:
    def __init__(self):
        self.idf_path_env = os.environ.get("IDF_PATH", "")

    def check_python(self) -> ToolStatus:
        return ToolStatus(
            name="Python",
            found=True,
            version=sys.version.split()[0],
            path=sys.executable,
        )

    def check_git(self) -> ToolStatus:
        path = shutil.which("git")
        if not path:
            return ToolStatus(name="Git", found=False, notes="git not found on PATH")
        try:
            out = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=5)
            return ToolStatus(name="Git", found=True, version=out.stdout.strip(), path=path)
        except Exception as e:
            return ToolStatus(name="Git", found=False, notes=str(e))

    def check_make(self) -> ToolStatus:
        path = shutil.which("make")
        if not path:
            return ToolStatus(name="Make", found=False, notes="make not found on PATH")
        return ToolStatus(name="Make", found=True, path=path)

    def check_idf(self) -> ToolStatus:
        if not self.idf_path_env:
            return ToolStatus(name="ESP-IDF", found=False, notes="IDF_PATH not set; not loaded")
        version_file = Path(self.idf_path_env) / "version.txt"
        version = version_file.read_text().strip() if version_file.exists() else "unknown"
        return ToolStatus(name="ESP-IDF", found=True, version=version, path=self.idf_path_env)

    def check_micropython_deps(self) -> list[ToolStatus]:
        deps = []
        for tool in ["xtensa-esp32s3-elf-gcc", "esptool.py", "mpy-cross"]:
            path = shutil.which(tool)
            deps.append(ToolStatus(name=tool, found=bool(path), path=path or ""))
        return deps

    def check_all(self) -> list[ToolStatus]:
        results = [self.check_python(), self.check_git(), self.check_make(), self.check_idf()]
        results.extend(self.check_micropython_deps())
        return results

    def discover_idf_installations(self) -> list[str]:
        """Scan common locations and saved IDE settings for existing ESP-IDF installations."""
        from core.paths import get_idf_path
        candidates: list[str] = []
        saved = get_idf_path()
        if saved:
            candidates.append(saved)
        env_idf = os.environ.get("IDF_PATH", "")
        if env_idf:
            candidates.append(env_idf)

        search_roots = [
            Path.home() / "esp",
            Path.home() / ".espressif",
            Path("/opt"),
            Path.home(),
        ]
        for root in search_roots:
            if not root.is_dir():
                continue
            if (root / "export.sh").exists():
                candidates.append(str(root))
            try:
                for child in sorted(root.iterdir()):
                    if child.is_dir() and "esp" in child.name.lower() and (child / "export.sh").exists():
                        candidates.append(str(child))
            except OSError:
                continue

        # Deduplicate preserving order
        seen = set()
        found = []
        for c in candidates:
            if not c:
                continue
            resolved = str(Path(c).expanduser())
            if resolved not in seen and (Path(resolved) / "export.sh").exists():
                seen.add(resolved)
                found.append(resolved)
        return found

    def find_likely_idf_path(self) -> str:
        """
        Best-effort auto-detection for common ESP-IDF install locations,
        so the IDE doesn't require a manual "Load ESP-IDF..." click every
        session. Checked in order; first match with export.sh wins.
        """
        found = self.discover_idf_installations()
        return found[0] if found else ""

    def load_idf_env(self, idf_path: str) -> dict:
        """
        Best-effort replacement for `. export.sh`: runs the export script in a
        subshell and captures the resulting environment so subsequent build
        subprocess calls can inherit it.
        """
        export_script = Path(idf_path) / "export.sh"
        if not export_script.exists():
            raise FileNotFoundError(f"export.sh not found under {idf_path}")

        cmd = f'source "{export_script}" > /dev/null 2>&1 && env'
        result = subprocess.run(
            ["bash", "-c", cmd], capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            raise RuntimeError(f"Failed to source export.sh: {result.stderr}")

        env = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                env[k] = v
        os.environ.update(env)
        self.idf_path_env = env.get("IDF_PATH", idf_path)
        log.info(f"Loaded ESP-IDF environment from {idf_path} ({len(env)} vars)")
        return env
