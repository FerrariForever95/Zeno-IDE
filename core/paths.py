"""
paths.py — Central path/constants module for Zeno IDE.

Every other module imports repo/board layout from here instead of
hardcoding paths. Change REPO once (settings.json or env var) and
the whole IDE follows.
"""

import os
import sys
import json
from pathlib import Path

APP_NAME = "Zeno OS IDE"
APP_VERSION = "1.0.0"


def get_resource_root() -> Path:
    """Return the bundle root (sys._MEIPASS when frozen, repo root otherwise)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent

# ── IDE's own config/state, separate from the target repo ──────────────────
IDE_HOME = Path.home() / ".zeno_ide"
IDE_CONFIG_FILE = IDE_HOME / "ide_settings.json"
IDE_LOG_DIR = IDE_HOME / "logs"
IDE_WORKSPACE_STATE = IDE_HOME / "workspace_state.json"

DEFAULT_REPO = os.environ.get("ZENO_REPO", "/home/shanmukh/OSBuild")


def ensure_ide_home():
    IDE_HOME.mkdir(parents=True, exist_ok=True)
    IDE_LOG_DIR.mkdir(parents=True, exist_ok=True)


def load_ide_settings() -> dict:
    ensure_ide_home()
    if IDE_CONFIG_FILE.exists():
        try:
            with open(IDE_CONFIG_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_ide_settings(data: dict):
    ensure_ide_home()
    with open(IDE_CONFIG_FILE, "w") as f:
        json.dump(data, f, indent=2)


def get_repo_path() -> Path:
    """Resolve the active Zeno OS repo root (OSBuild/)."""
    settings = load_ide_settings()
    repo = settings.get("repo_path", DEFAULT_REPO)
    return Path(repo)


def set_repo_path(path: str):
    settings = load_ide_settings()
    settings["repo_path"] = str(path)
    save_ide_settings(settings)


def get_idf_path() -> str:
    """Return last-selected ESP-IDF path from IDE settings, if any."""
    return load_ide_settings().get("idf_path", "")


def set_idf_path(path: str):
    settings = load_ide_settings()
    settings["idf_path"] = str(path)
    save_ide_settings(settings)


IDE_THEMES = {
    "light": {
        "bg": "#f3f4f6",
        "panel": "#ffffff",
        "surface": "#e5e7eb",
        "surface_hover": "#d1d5db",
        "border": "#d1d5db",
        "border_hover": "#9ca3af",
        "fg": "#111827",
        "muted": "#6b7280",
        "nav_bg": "#e5e7eb",
        "nav_fg": "#111827",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "select_bg": "#bfdbfe",
        "select_fg": "#1e3a8a",
        "editor_bg": "#ffffff",
        "editor_fg": "#1f2937",
        "gutter_bg": "#f9fafb",
        "gutter_fg": "#9ca3af",
        "cursor": "#111827",
        "console_bg": "#f8fafc",
        "console_fg": "#0f172a",
    },
    "dark": {
        "bg": "#141416",
        "panel": "#1c1c1f",
        "surface": "#27272c",
        "surface_hover": "#323239",
        "border": "#2f2f37",
        "border_hover": "#464652",
        "fg": "#e4e4e7",
        "muted": "#8b8b96",
        "nav_bg": "#141416",
        "nav_fg": "#e4e4e7",
        "accent": "#3b82f6",
        "accent_hover": "#2563eb",
        "select_bg": "#264f78",
        "select_fg": "#ffffff",
        "editor_bg": "#18181b",
        "editor_fg": "#e4e4e7",
        "gutter_bg": "#18181b",
        "gutter_fg": "#52525b",
        "cursor": "#60a5fa",
        "console_bg": "#111113",
        "console_fg": "#d4d4d8",
    },
}


def get_ide_theme() -> str:
    mode = load_ide_settings().get("ide_theme", "dark")
    return mode if mode in IDE_THEMES else "dark"


def set_ide_theme(mode: str):
    if mode not in IDE_THEMES:
        raise ValueError(f"Unknown IDE theme: {mode}")
    settings = load_ide_settings()
    settings["ide_theme"] = mode
    save_ide_settings(settings)


class RepoLayout:
    """Derived paths for a given repo root, mirroring builder1.sh layout."""

    def __init__(self, repo_root: Path, board: str = "ESP32_GENERIC_S3"):
        self.repo = Path(repo_root)
        self.board = board
        self.port_dir = self.repo / "ports" / "esp32"
        self.build_dir = self.port_dir / f"build-{board}"
        self.board_dir = self.port_dir / "boards" / board
        self.mpconfigboard_h = self.board_dir / "mpconfigboard.h"
        self.mpconfig_h = self.repo / "py" / "mpconfig.h"
        self.makeversionhdr = self.repo / "py" / "makeversionhdr.py"
        self.partition_4mib = self.port_dir / "partitions-4MiBplus.csv"
        self.partition_8mib_ota = self.port_dir / "partitions-8MiBplus-ota.csv"

        self.fw_bootloader = self.build_dir / "bootloader" / "bootloader.bin"
        self.fw_partition = self.build_dir / "partition_table" / "partition-table.bin"
        self.fw_micropython = self.build_dir / "micropython.bin"
        self.build_sdkconfig = self.build_dir / "sdkconfig"

        self.logs_dir = self.repo / "logs"
        self.config_dir = self.repo / ".config"
        self.backups_dir = self.config_dir / "backups"

        # Firmware Management output root, exactly as required
        self.firmware_root = self.repo.parent / "FerrariForever95" / "CoreData" / "firmware"

    def is_valid(self) -> bool:
        return self.port_dir.is_dir()

    def firmware_output_dir(self, firmware_name: str) -> Path:
        return self.firmware_root / firmware_name

    def set_board(self, board: str):
        """Update the board and all derived paths."""
        self.board = board
        self.build_dir = self.port_dir / f"build-{board}"
        self.board_dir = self.port_dir / "boards" / board
        self.mpconfigboard_h = self.board_dir / "mpconfigboard.h"
        # Note: mpconfig_h, makeversionhdr, partition_* are board-independent
        self.fw_bootloader = self.build_dir / "bootloader" / "bootloader.bin"
        self.fw_partition = self.build_dir / "partition_table" / "partition-table.bin"
        self.fw_micropython = self.build_dir / "micropython.bin"
        self.build_sdkconfig = self.build_dir / "sdkconfig"
