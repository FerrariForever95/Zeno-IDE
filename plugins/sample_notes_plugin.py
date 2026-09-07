"""
sample_notes_plugin.py — Example plugin demonstrating the plugin API.

Adds a simple scratchpad "Notes" panel. Shows the minimal contract new
plugins need to satisfy: subclass ZenoPlugin, implement build_panel().
Remove or replace this file freely; it's purely illustrative.
"""

import tkinter as tk
from core.plugin_api import ZenoPlugin


class NotesPlugin(ZenoPlugin):
    name = "Notes"
    description = "Simple scratchpad for project notes (example plugin)"

    def build_panel(self, parent):
        frame = tk.Frame(parent, bg="#1e1e1e")
        label = tk.Label(
            frame, text="Scratchpad — not saved between sessions (example plugin)",
            bg="#1e1e1e", fg="#888888", font=("Segoe UI", 9), anchor="w",
        )
        label.pack(fill="x", padx=8, pady=(8, 4))

        text = tk.Text(
            frame, bg="#252526", fg="#d4d4d4", insertbackground="#ffffff",
            font=("Consolas", 11), wrap="word", relief="flat",
        )
        text.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        return frame
