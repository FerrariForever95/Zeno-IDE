"""
plugin_api.py — Plugin Architecture.

New tools/features are added by dropping a .py file into plugins/ that
defines a subclass of ZenoPlugin. The IDE discovers and loads plugins at
startup with no changes needed to core application code.

Minimal plugin example (plugins/hello_plugin.py):

    from core.plugin_api import ZenoPlugin

    class HelloPlugin(ZenoPlugin):
        name = "Hello Plugin"
        description = "Adds a demo panel"

        def build_panel(self, parent):
            import tkinter as tk
            frame = tk.Frame(parent)
            tk.Label(frame, text="Hello from a plugin!").pack(padx=20, pady=20)
            return frame
"""

import importlib.util
import inspect
from pathlib import Path

from core.logging_util import get_logger

log = get_logger("plugin_api")


class ZenoPlugin:
    """Base class every plugin must subclass."""

    name: str = "Unnamed Plugin"
    description: str = ""

    def __init__(self, context: dict):
        """context carries shared services: repo layout, config manager, etc."""
        self.context = context

    def build_panel(self, parent):
        """Return a Tkinter widget (Frame) to embed as a new tab/panel."""
        raise NotImplementedError

    def on_load(self):
        """Optional hook called once after discovery."""
        pass


class PluginManager:
    def __init__(self, plugins_dir: Path, context: dict):
        self.plugins_dir = Path(plugins_dir)
        self.context = context
        self.loaded_plugins: list[ZenoPlugin] = []

    def discover_and_load(self) -> list[ZenoPlugin]:
        self.loaded_plugins = []
        if not self.plugins_dir.exists():
            log.warning(f"Plugins directory not found: {self.plugins_dir}")
            return []

        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(py_file.stem, py_file)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                for _, obj in inspect.getmembers(module, inspect.isclass):
                    if issubclass(obj, ZenoPlugin) and obj is not ZenoPlugin:
                        instance = obj(self.context)
                        instance.on_load()
                        self.loaded_plugins.append(instance)
                        log.info(f"Loaded plugin '{instance.name}' from {py_file.name}")
            except Exception as e:
                log.error(f"Failed to load plugin {py_file.name}: {e}")

        return self.loaded_plugins
