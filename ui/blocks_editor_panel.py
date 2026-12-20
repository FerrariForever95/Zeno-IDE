"""
blocks_editor_panel.py — Top-level ZenBlocks Visual Logic Editor for Zeno OS IDE.

Sits between UI Studio (Level 1) and Python Scripter (Level 3) in the workflow:
  1. UI Studio  ->  2. Blocks Editor  ->  3. Python Scripter  ->  4. OSBuilder
"""

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Callable, Optional

from zenblocks.workspace import WorkspaceController
from zenblocks.palette import PaletteController
from zenblocks.component_factory import ComponentBlockFactory
from zenblocks.code_generator import CodeGenerator


class BlocksEditorPanel(ttk.Frame):
    """Top-level ZenBlocks workspace synced with UI Studio widgets."""

    def __init__(
        self,
        parent,
        on_sync_widgets: Optional[Callable[[], None]] = None,
        on_send_to_scripter: Optional[Callable[[], None]] = None,
        on_deploy_app: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.on_sync_widgets = on_sync_widgets
        self.on_send_to_scripter = on_send_to_scripter
        self.on_deploy_app = on_deploy_app

        self._build_ui()

    def _build_ui(self):
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        # Top toolbar
        bar = ttk.Frame(self, padding=(8, 6))
        bar.grid(row=0, column=0, sticky="ew")

        ttk.Label(
            bar,
            text="ZenBlocks Visual Logic",
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left", padx=(0, 12))

        ttk.Button(
            bar,
            text="Sync UI Components",
            command=self._handle_sync,
        ).pack(side="left", padx=2)

        ttk.Button(
            bar,
            text="Delete Selected",
            command=lambda: self.workspace.delete_selected(),
        ).pack(side="left", padx=2)

        ttk.Button(
            bar,
            text="Clear Blocks",
            command=self._handle_clear,
        ).pack(side="left", padx=2)

        if self.on_deploy_app is not None:
            ttk.Button(
                bar,
                text="Build & Deploy App...",
                style="Accent.TButton",
                command=self.on_deploy_app,
            ).pack(side="right", padx=2)

        if self.on_send_to_scripter is not None:
            ttk.Button(
                bar,
                text="Send to Scripter ▸",
                command=self.on_send_to_scripter,
            ).pack(side="right", padx=2)

        # Main workspace: Palette (left) | Block Canvas (center) | Live Python (right)
        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew")

        pal_frame = ttk.Frame(paned, width=300)
        ws_frame = ttk.Frame(paned)
        code_frame = ttk.Frame(paned, width=320)
        paned.add(pal_frame, weight=0)
        paned.add(ws_frame, weight=1)
        paned.add(code_frame, weight=0)

        code_frame.rowconfigure(1, weight=1)
        code_frame.columnconfigure(0, weight=1)
        ttk.Label(code_frame, text="Generated Python (Live)", font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w", padx=6, pady=(6, 2)
        )
        self.code_preview = tk.Text(
            code_frame,
            width=38,
            bg="#15171c",
            fg="#e6e9ef",
            insertbackground="#e6e9ef",
            font=("JetBrains Mono", 9),
            relief="flat",
            padx=8,
            pady=8,
        )
        self.code_preview.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))

        self.workspace = WorkspaceController(ws_frame, on_graph_changed=self._refresh_code_preview)
        self.palette = PaletteController(pal_frame, self.workspace)
        self._refresh_code_preview()

    def _refresh_code_preview(self):
        if not hasattr(self, "code_preview"):
            return
        code = self.get_generated_code() or "# Drag or click blocks from the left palette.\n# Double-click a block to edit its inputs."
        self.code_preview.configure(state="normal")
        self.code_preview.delete("1.0", "end")
        self.code_preview.insert("1.0", code)
        self.code_preview.configure(state="disabled")

    def _handle_sync(self):
        if self.on_sync_widgets:
            self.on_sync_widgets()

    def _handle_clear(self):
        if not self.workspace.graph.blocks:
            return
        if messagebox.askyesno("Clear Blocks", "Remove all blocks from the workspace?", parent=self):
            self.workspace.clear()

    def sync_widgets(self, widgets: list):
        """Register current screen's UI widgets in the ZenBlocks palette."""
        ComponentBlockFactory.register_all_widgets(widgets)
        if self.palette.active_category == "UI Components":
            self.palette.refresh_blocks()

    def get_generated_code(self) -> str:
        return CodeGenerator.generate(self.workspace.graph).strip()
