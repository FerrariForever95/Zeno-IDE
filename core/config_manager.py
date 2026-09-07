"""
config_manager.py — Build Configuration Manager + Board Configuration Manager.

Handles:
  * Enabling/disabling modules, drivers, apps, compile-time features
  * Board configuration: flash size, PSRAM mode, partition table,
    sdkconfig options, optimization flags, compiler settings, target board
  * Multiple named build profiles (Development, Debug, Release, Minimal,
    Experimental, Custom)

All state is persisted as JSON under <repo>/.config/ so it never touches
repo source files directly — this is the "no manual source editing"
requirement.
"""

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from core.paths import RepoLayout
from core.logging_util import get_logger

log = get_logger("config_manager")

BUILTIN_PROFILES = ["Development", "Debug", "Release", "Minimal", "Experimental", "Custom"]

DEFAULT_FEATURE_FLAGS = {
    "wifi": True,
    "bluetooth": True,
    "usb": True,
    "spiram": True,
    "filesystem_littlefs": True,
    "ota_updates": False,
    "debug_symbols": False,
    "asserts": True,
}

DEFAULT_BOARD_CONFIG = {
    "target_board": "ESP32_GENERIC_S3",
    "flash_size_mb": 16,
    "psram_mode": "octal",       # none | quad | octal
    "partition_table": "partitions-8MiBplus-ota.csv",
    "optimization": "-O2",       # -O0 -O1 -O2 -Os -Og
    "compiler": "xtensa-esp32s3-elf-gcc",
    "sdkconfig_overrides": {},   # key -> value, merged onto base sdkconfig
}


@dataclass
class BuildProfile:
    name: str
    features: dict = field(default_factory=lambda: dict(DEFAULT_FEATURE_FLAGS))
    board_config: dict = field(default_factory=lambda: dict(DEFAULT_BOARD_CONFIG))
    excluded_paths: list = field(default_factory=list)  # workspace excludes
    notes: str = ""

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "BuildProfile":
        return BuildProfile(
            name=d.get("name", "Custom"),
            features={**DEFAULT_FEATURE_FLAGS, **d.get("features", {})},
            board_config={**DEFAULT_BOARD_CONFIG, **d.get("board_config", {})},
            excluded_paths=d.get("excluded_paths", []),
            notes=d.get("notes", ""),
        )


class ConfigManager:
    """Owns all build/board profiles for the active repo."""

    def __init__(self, layout: RepoLayout):
        self.layout = layout
        self.config_file = layout.config_dir / "ide_build_profiles.json"
        self.profiles: dict[str, BuildProfile] = {}
        self.active_profile_name: str = "Development"
        self._load_or_init()

    # ── persistence ──────────────────────────────────────────────────────
    def _load_or_init(self):
        if self.config_file.exists():
            try:
                data = json.loads(self.config_file.read_text())
                self.active_profile_name = data.get("active_profile", "Development")
                for name, pdata in data.get("profiles", {}).items():
                    self.profiles[name] = BuildProfile.from_dict(pdata)
                log.info(f"Loaded {len(self.profiles)} build profiles from {self.config_file}")
            except (json.JSONDecodeError, OSError) as e:
                log.error(f"Failed to load config: {e}; reinitializing defaults")
                self._init_defaults()
        else:
            self._init_defaults()

        for name in BUILTIN_PROFILES:
            if name not in self.profiles:
                self.profiles[name] = BuildProfile(name=name)

    def _init_defaults(self):
        for name in BUILTIN_PROFILES:
            self.profiles[name] = BuildProfile(name=name)
        # Reasonable defaults per named profile
        self.profiles["Debug"].features["debug_symbols"] = True
        self.profiles["Debug"].board_config["optimization"] = "-Og"
        self.profiles["Release"].features["debug_symbols"] = False
        self.profiles["Release"].features["asserts"] = False
        self.profiles["Release"].board_config["optimization"] = "-O2"
        self.profiles["Minimal"].features.update({
            "bluetooth": False, "ota_updates": False, "usb": False
        })
        self.profiles["Experimental"].features["ota_updates"] = True

    def save(self):
        try:
            self.layout.config_dir.mkdir(parents=True, exist_ok=True)
            data = {
                "active_profile": self.active_profile_name,
                "profiles": {n: p.to_dict() for n, p in self.profiles.items()},
            }
            self.config_file.write_text(json.dumps(data, indent=2))
            log.info(f"Saved build profiles to {self.config_file}")
        except OSError as e:
            log.error(f"Failed to save config: {e}")
            raise

    # ── profile operations ───────────────────────────────────────────────
    def get_active_profile(self) -> BuildProfile:
        return self.profiles[self.active_profile_name]

    def set_active_profile(self, name: str):
        if name not in self.profiles:
            raise ValueError(f"Unknown profile: {name}")
        self.active_profile_name = name
        log.info(f"Active build profile set to '{name}'")

    def create_profile(self, name: str, base_on: Optional[str] = None) -> BuildProfile:
        if name in self.profiles:
            raise ValueError(f"Profile '{name}' already exists")
        if base_on and base_on in self.profiles:
            base = self.profiles[base_on]
            new_profile = BuildProfile.from_dict(base.to_dict())
            new_profile.name = name
        else:
            new_profile = BuildProfile(name=name)
        self.profiles[name] = new_profile
        log.info(f"Created profile '{name}'" + (f" based on '{base_on}'" if base_on else ""))
        return new_profile

    def delete_profile(self, name: str):
        if name in BUILTIN_PROFILES:
            raise ValueError(f"Cannot delete built-in profile '{name}'")
        if name == self.active_profile_name:
            raise ValueError("Cannot delete the active profile")
        del self.profiles[name]
        log.info(f"Deleted profile '{name}'")

    def set_feature(self, profile_name: str, feature: str, enabled: bool):
        profile = self.profiles[profile_name]
        profile.features[feature] = enabled
        log.info(f"[{profile_name}] feature '{feature}' -> {enabled}")

    def set_board_option(self, profile_name: str, key: str, value):
        profile = self.profiles[profile_name]
        profile.board_config[key] = value
        log.info(f"[{profile_name}] board_config['{key}'] -> {value}")

    def set_sdkconfig_override(self, profile_name: str, key: str, value: str):
        profile = self.profiles[profile_name]
        profile.board_config.setdefault("sdkconfig_overrides", {})[key] = value
        log.info(f"[{profile_name}] sdkconfig override {key}={value}")
