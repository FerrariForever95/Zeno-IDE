#!/usr/bin/env python3
"""
main.py — Zeno OS IDE entry point.

Professional cross-platform IDE for Zeno OS, built on Python + Tkinter.
Wires together: project explorer, code editor, build/board configuration
manager, workspace manager, build engine, firmware manager, git
integration, toolchain manager, diagnostics, and the plugin architecture.

Run:
    python3 main.py
    ZENO_REPO=/path/to/OSBuild python3 main.py
"""

import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from core.native_dialogs import ask_directory

from core.paths import (
    RepoLayout,
    get_repo_path,
    set_repo_path,
    get_resource_root,
    get_ide_theme,
    set_ide_theme,
    IDE_THEMES,
    IDE_HOME,
    APP_NAME,
    APP_VERSION,
)
from core.app_project import ZenoAppProject
from core.config_manager import ConfigManager
from core.workspace_manager import WorkspaceManager
from core.build_engine import BuildEngine
from core.firmware_manager import FirmwareManager
from core.plugin_api import PluginManager
from core.logging_util import get_logger

from ui.project_explorer import ProjectExplorer
from ui.editor import EditorPanel
from ui.blocks_editor_panel import BlocksEditorPanel
from ui.ui_studio_panel import UIStudioPanel
from ui.python_scripter_panel import PythonScripterPanel
from ui.config_panel import ConfigPanel
from ui.console_panel import ConsolePanel
from ui.git_panel import GitPanel
from ui.toolchain_panel import ToolchainPanel
from ui.firmware_panel import FirmwarePanel, prompt_firmware_name

log = get_logger("main")

DARK_BG = "#16181d"
DARK_PANEL = "#1e2128"
DARK_SURFACE = "#262a33"
DARK_BORDER = "#323744"
DARK_FG = "#e6e9ef"
DARK_MUTED = "#9aa2b1"
ACCENT = "#3b82f6"
ACCENT_HOVER = "#2563eb"


class ZenoIDE(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1440x900")
        self._ide_theme = get_ide_theme()
        t = IDE_THEMES[self._ide_theme]
        self.configure(bg=t["bg"])

        self._apply_theme(self._ide_theme)

        repo_root = get_repo_path()
        self.layout = RepoLayout(repo_root)

        self.config_manager = ConfigManager(self.layout)
        active_board = self.config_manager.get_active_profile().board_config.get("target_board")
        if active_board:
            self.layout.set_board(active_board)
        self.workspace_manager = WorkspaceManager(self.layout)
        self.build_engine = BuildEngine(self.layout)
        self.firmware_manager = FirmwareManager(self.layout)

        self._build_menu()
        self._build_layout()
        self._bind_shortcuts()
        self._load_plugins()
        self.after(800, self._auto_load_idf)
        self.after(150, self.ui_studio_panel.show_startup_dialog)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _auto_load_idf(self):
        """Auto-detect and load ESP-IDF in the background so startup is non-blocking."""
        from core.toolchain_manager import ToolchainManager
        tm = ToolchainManager()
        idf_path = tm.find_likely_idf_path()
        if not idf_path:
            self.console_panel.build_tab.on_line(
                "[startup] No ESP-IDF installation auto-detected. "
                "Use Toolbar / Toolchain -> 'Open ESP32 Toolchain...' to select export.sh."
            )
            return

        self.console_panel.build_tab.on_line(f"[startup] Loading ESP-IDF from {idf_path} ...")

        def worker():
            try:
                env = tm.load_idf_env(idf_path)
                def apply():
                    self.build_engine.set_env_overrides(env)
                    self.toolchain_panel.loaded_env = env
                    import shutil
                    idf_py_ok = shutil.which("idf.py") is not None
                    self.console_panel.build_tab.on_line(
                        f"[startup] Auto-loaded ESP-IDF from {idf_path} "
                        f"(idf.py on PATH: {idf_py_ok})"
                    )
                    log.info(f"Auto-loaded ESP-IDF from {idf_path}")
                    self.toolchain_panel.refresh_toolchain()
                self.after(0, apply)
            except Exception as e:
                err = str(e)
                log.error(f"Auto-load ESP-IDF failed: {err}")
                self.after(0, lambda msg=err: self.console_panel.build_tab.on_line(
                    f"[startup] Failed to auto-load ESP-IDF: {msg}"
                ))

        threading.Thread(target=worker, daemon=True).start()

    # ── Theming ──────────────────────────────────────────────────────────
    def _apply_theme(self, mode: str = None):
        if mode is None:
            mode = self._ide_theme
        t = IDE_THEMES[mode]
        self.configure(bg=t["bg"])
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.option_add("*Font", ("Segoe UI", 9))
        style.configure(".", background=t["panel"], foreground=t["fg"],
                        fieldbackground=t["surface"], bordercolor=t["border"],
                        troughcolor=t["bg"])
        style.configure("TFrame", background=t["panel"])
        style.configure("TLabel", background=t["panel"], foreground=t["fg"])
        style.configure("Muted.TLabel", background=t["panel"], foreground=t["muted"])
        style.configure("TButton", background=t["panel"], foreground=t["fg"],
                        borderwidth=0, relief="flat", padding=(8, 4))
        style.map("TButton",
                  background=[("active", t["panel"]), ("pressed", t["panel"])],
                  foreground=[("active", t["fg"]), ("pressed", t["fg"]), ("disabled", t["muted"])])
        style.configure("Accent.TButton", background=t["panel"], foreground="#ffffff",
                        borderwidth=0, relief="flat", padding=(10, 4))
        style.map("Accent.TButton",
                  background=[("active", t["panel"]), ("pressed", t["panel"])],
                  foreground=[("active", "#ffffff"), ("pressed", "#ffffff"), ("disabled", t["muted"])])
        self._install_rounded_buttons(style, mode, t)
        style.configure("TCheckbutton", background=t["panel"], foreground=t["fg"])
        style.map("TCheckbutton", background=[("active", t["panel"])])
        style.configure("TRadiobutton", background=t["panel"], foreground=t["fg"])
        style.map("TRadiobutton", background=[("active", t["panel"])])
        style.configure("TEntry", fieldbackground=t["editor_bg"], foreground=t["fg"],
                        insertcolor=t["cursor"], bordercolor=t["border"],
                        lightcolor=t["border"], darkcolor=t["border"],
                        borderwidth=1, padding=4)
        style.map("TEntry",
                  bordercolor=[("focus", t["accent"])],
                  lightcolor=[("focus", t["accent"])],
                  darkcolor=[("focus", t["accent"])])
        style.configure("TCombobox", fieldbackground=t["editor_bg"], background=t["surface"],
                        foreground=t["fg"], arrowcolor=t["muted"], bordercolor=t["border"],
                        lightcolor=t["border"], darkcolor=t["border"], padding=4)
        style.map("TCombobox",
                  fieldbackground=[("readonly", t["editor_bg"])],
                  bordercolor=[("focus", t["accent"])],
                  arrowcolor=[("active", t["fg"])],
                  selectbackground=[("readonly", t["select_bg"])])
        style.configure("TNotebook", background=t["bg"], borderwidth=0, tabmargins=(2, 2, 0, 0))
        style.configure("TNotebook.Tab", background=t["surface"], foreground=t["muted"],
                        padding=(12, 6), borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", t["panel"]), ("active", t["surface_hover"])],
                  foreground=[("selected", t["fg"]), ("active", t["fg"])])
        style.configure("Treeview", background=t["editor_bg"], foreground=t["editor_fg"],
                        fieldbackground=t["editor_bg"], borderwidth=0, rowheight=24)
        style.map("Treeview", background=[("selected", t["select_bg"])],
                  foreground=[("selected", t["select_fg"])])
        style.configure("Treeview.Heading", background=t["surface"], foreground=t["muted"],
                        relief="flat", borderwidth=0, font=("Segoe UI", 8, "bold"))
        style.configure("TSeparator", background=t["border"])
        style.configure("TPanedwindow", background=t["border"])
        style.configure("TScrollbar", background=t["surface"], troughcolor=t["editor_bg"],
                        borderwidth=0, arrowcolor=t["muted"])
        style.map("TScrollbar", background=[("active", t["surface_hover"])])
        style.configure("TLabelFrame", background=t["panel"], foreground=t["fg"], bordercolor=t["border"])
        style.configure("TLabelFrame.Label", background=t["panel"], foreground=t["muted"])

    def _install_rounded_buttons(self, style: ttk.Style, mode: str, t: dict):
        """Render 9-slice rounded-rectangle elements for all ttk.Button widgets."""
        try:
            from PIL import Image, ImageDraw, ImageTk
        except ImportError:
            return

        if not hasattr(self, "_rounded_btn_imgs"):
            self._rounded_btn_imgs = {}

        def make_pill(fill_hex: str, border_hex: str, radius: int = 6):
            scale = 2
            w, h = 28 * scale, 24 * scale
            r = radius * scale
            img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle(
                [0, 0, w - 1, h - 1],
                radius=r,
                fill=fill_hex,
                outline=border_hex,
                width=scale if border_hex else 0,
            )
            img = img.resize((28, 24), Image.LANCZOS)
            return ImageTk.PhotoImage(img)

        btn_el = f"RoundedBtn.{mode}"
        acc_el = f"RoundedAccent.{mode}"

        if btn_el not in style.element_names():
            imgs = [
                make_pill(t["surface"], t["border"]),
                make_pill(t["surface_hover"], t.get("border_hover", t["border"])),
                make_pill(t["border"], t["accent"]),
                make_pill(t["bg"], t["border"]),
            ]
            self._rounded_btn_imgs[btn_el] = imgs
            style.element_create(
                btn_el, "image", imgs[0],
                ("pressed", imgs[2]),
                ("active", imgs[1]),
                ("disabled", imgs[3]),
                border=7, sticky="nswe",
            )

        if acc_el not in style.element_names():
            imgs = [
                make_pill(t["accent"], t["accent"]),
                make_pill(t["accent_hover"], t["accent_hover"]),
                make_pill(t["accent_hover"], t["accent_hover"]),
                make_pill(t["surface"], t["border"]),
            ]
            self._rounded_btn_imgs[acc_el] = imgs
            style.element_create(
                acc_el, "image", imgs[0],
                ("pressed", imgs[2]),
                ("active", imgs[1]),
                ("disabled", imgs[3]),
                border=7, sticky="nswe",
            )

        style.layout("TButton", [
            (btn_el, {"sticky": "nswe"}),
            ("Button.padding", {
                "sticky": "nswe",
                "children": [
                    ("Button.label", {"sticky": "nswe"})
                ],
            }),
        ])
        style.layout("Accent.TButton", [
            (acc_el, {"sticky": "nswe"}),
            ("Button.padding", {
                "sticky": "nswe",
                "children": [
                    ("Button.label", {"sticky": "nswe"})
                ],
            }),
        ])

    def _toggle_ide_theme(self):
        new_mode = "dark" if self._ide_theme == "light" else "light"
        self._ide_theme = new_mode
        set_ide_theme(new_mode)
        self._apply_theme(new_mode)
        t = IDE_THEMES[new_mode]

        # Update top nav bar
        self._nav_bar.configure(bg=t["nav_bg"])
        self._brand_lbl.configure(bg=t["nav_bg"], fg=t["accent"])
        self._hint_lbl.configure(bg=t["nav_bg"], fg=t["muted"])
        self._top_status_lbl.configure(bg=t["nav_bg"], fg=t["muted"])
        self._theme_btn.configure(text="☀ Light" if new_mode == "light" else "🌙 Dark")

        # Update non-ttk tk.Text / tk.Listbox widgets recursively (except design/block canvases)
        self._recolor_tk_widgets(self, t)
        # Re-highlight open editor tabs & UI Studio code preview
        for ed in (self.editor_panel, self.python_scripter_panel.editor):
            for tab in ed._tabs:
                tab.linenumbers.configure(bg=t["gutter_bg"], fg=t["gutter_fg"])
                tab.text.configure(bg=t["editor_bg"], fg=t["editor_fg"], insertbackground=t["cursor"])
                tab._highlight()
        self.ui_studio_panel._refresh_code_preview()
        self.ui_studio_panel._refresh_elements_overview()
        self.ui_studio_panel._render_app_tabs()

    def _recolor_tk_widgets(self, widget, t: dict):
        if widget in (self.ui_studio_panel.canvas,):
            return
        for child in widget.winfo_children():
            if isinstance(child, tk.Menu):
                child.configure(bg=t["panel"], fg=t["fg"],
                                activebackground=t["accent"], activeforeground="#ffffff")
            elif isinstance(child, tk.Text):
                child.configure(bg=t["console_bg"], fg=t["console_fg"], insertbackground=t["cursor"])
            elif isinstance(child, tk.Listbox):
                child.configure(bg=t["editor_bg"], fg=t["editor_fg"],
                                selectbackground=t["select_bg"], selectforeground=t["select_fg"])
            elif isinstance(child, tk.Canvas) and int(child.cget("width") or 0) <= 64:
                child.configure(bg=t["editor_bg"], highlightbackground=t["border"])
            self._recolor_tk_widgets(child, t)

    def _prompt_for_repo(self):
        messagebox.showwarning(
            "Repository Not Found",
            f"Zeno OS repo not found at:\n{self.layout.repo}\n\n"
            "Select the OSBuild repository root.",
        )
        path = filedialog.askdirectory(title="Select Zeno OS repo root (OSBuild)")
        if path:
            set_repo_path(path)
            self.layout = RepoLayout(Path(path))

    # ── Menu bar ─────────────────────────────────────────────────────────
    def _build_menu(self):
        t = IDE_THEMES[self._ide_theme]
        menu_cfg = dict(
            tearoff=0, bg=t["panel"], fg=t["fg"],
            activebackground=t["accent"], activeforeground="#ffffff",
            borderwidth=0,
        )
        menubar = tk.Menu(self, bg=t["panel"], fg=t["fg"], activebackground=t["accent"],
                          activeforeground="#ffffff", borderwidth=0)

        file_menu = tk.Menu(menubar, **menu_cfg)
        file_menu.add_command(label="New File", accelerator="Ctrl+N", command=lambda: self._active_editor().new_file())
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=lambda: self._save_active(save_as=False))
        file_menu.add_command(label="Save As...", accelerator="Ctrl+Shift+S", command=lambda: self._save_active(save_as=True))
        file_menu.add_separator()
        file_menu.add_command(label="Change Repository...", command=self._change_repo)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, **menu_cfg)
        edit_menu.add_command(label="Find/Replace", command=lambda: self.editor_panel.open_find_replace())
        menubar.add_cascade(label="Edit", menu=edit_menu)

        build_menu = tk.Menu(menubar, **menu_cfg)
        build_menu.add_command(label="Build (Incremental)", accelerator="F5", command=lambda: self._run_build(clean=False))
        build_menu.add_command(label="Clean Build", command=lambda: self._run_build(clean=True))
        build_menu.add_command(label="Cancel Build", command=lambda: self.build_engine.cancel())
        build_menu.add_separator()
        build_menu.add_command(label="Open Existing ESP32 Toolchain...", command=self._open_toolchain)
        menubar.add_cascade(label="Build", menu=build_menu)

        board_menu = tk.Menu(menubar, **menu_cfg)
        board_menu.add_command(label="Simulate", command=self._board_simulate)
        board_menu.add_command(label="Run on Device", accelerator="F5", command=lambda: self.python_scripter_panel._run_active_on_device())
        board_menu.add_separator()
        board_menu.add_command(label="Interrupt (Ctrl+C)", command=lambda: self.python_scripter_panel._send_interrupt())
        board_menu.add_command(label="Hard Reset", command=lambda: self.python_scripter_panel._hard_reset())
        menubar.add_cascade(label="Board", menu=board_menu)

        app_menu = tk.Menu(menubar, **menu_cfg)
        app_menu.add_command(label="New App", accelerator="Ctrl+N", command=lambda: (self._select_level("studio"), self.ui_studio_panel.new_app(ask_confirm=False)))
        app_menu.add_command(label="Open App from Computer...", command=lambda: self.python_scripter_panel._open_app_in_ui_editor())
        app_menu.add_command(label="View in UI Editor", command=lambda: self.python_scripter_panel._sync_script_to_studio())
        app_menu.add_separator()
        app_menu.add_command(label="Save .zui", command=lambda: self.ui_studio_panel._save_design())
        app_menu.add_command(label="Load .zui", command=lambda: self.ui_studio_panel._load_design())
        app_menu.add_command(label="Save .py...", command=lambda: self.ui_studio_panel._save_to_repo())
        app_menu.add_command(label="Save App to Computer...", command=self._app_save_to_computer)
        app_menu.add_separator()
        app_menu.add_command(label="Deploy to Device...", command=lambda: self.ui_studio_panel._open_app_deploy())
        menubar.add_cascade(label="App", menu=app_menu)

        view_menu = tk.Menu(menubar, **menu_cfg)
        view_menu.add_command(label="1. UI Studio", accelerator="Ctrl+1", command=lambda: self._select_level("studio"))
        view_menu.add_command(label="2. Blocks Editor", accelerator="Ctrl+2", command=lambda: self._select_level("blocks"))
        view_menu.add_command(label="3. Python Scripter", accelerator="Ctrl+3", command=lambda: self._select_level("scripter"))
        view_menu.add_command(label="4. OSBuilder", accelerator="Ctrl+4", command=lambda: self._select_level("osbuilder"))
        view_menu.add_separator()
        view_menu.add_command(label="Toggle IDE Theme (Light / Dark)", command=self._toggle_ide_theme)
        view_menu.add_command(label="Toggle OSBuilder Tools Panel", command=lambda: self._toggle_right_panel())
        view_menu.add_command(label="Split Editor (OSBuilder)", command=lambda: self.editor_panel.toggle_split())
        menubar.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(menubar, **menu_cfg)
        help_menu.add_command(label="About", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

    def _change_repo(self):
        path = ask_directory(parent=self, title="Select Zeno OS repo root (OSBuild)")
        if path:
            set_repo_path(path)
            messagebox.showinfo("Repository Changed", "Restart the IDE to apply the new repository path.")

    def _show_about(self):
        messagebox.showinfo(
            "About",
            f"{APP_NAME} v{APP_VERSION}\n\n"
            "A professional, modular IDE for Zeno OS development.\n"
            "Built with Python + Tkinter.",
        )

    # ── Main 3-Level Layout (Clean Top Nav + Stacked Workspaces) ─────────
    def _build_layout(self):
        t = IDE_THEMES[self._ide_theme]
        # Sleek top navigation bar
        self._nav_bar = tk.Frame(self, bg=t["nav_bg"], height=42)
        self._nav_bar.pack(fill="x", side="top")
        self._nav_bar.pack_propagate(False)

        self._brand_lbl = tk.Label(
            self._nav_bar, text="  ZENO OS IDE  ", bg=t["nav_bg"], fg=t["accent"],
            font=("Segoe UI", 10, "bold"),
        )
        self._brand_lbl.pack(side="left", padx=(6, 12))

        self._nav_buttons: dict[str, ttk.Button] = {}
        for key, label in [
            ("studio", "1. UI Studio"),
            ("blocks", "2. Blocks Editor"),
            ("scripter", "3. Python Scripter"),
            ("osbuilder", "4. OSBuilder"),
        ]:
            btn = ttk.Button(self._nav_bar, text=label, command=lambda k=key: self._select_level(k))
            btn.pack(side="left", padx=3, pady=6)
            self._nav_buttons[key] = btn

        self._theme_btn = ttk.Button(
            self._nav_bar,
            text="☀ Light" if self._ide_theme == "light" else "🌙 Dark",
            command=self._toggle_ide_theme,
        )
        self._theme_btn.pack(side="right", padx=(4, 10), pady=6)

        # Global Top Progress Bar & Status Indicator
        self._top_progress = ttk.Progressbar(
            self._nav_bar, mode="indeterminate", length=130
        )
        self._top_status_lbl = tk.Label(
            self._nav_bar, text="Ready", bg=t["nav_bg"], fg=t["muted"],
            font=("Segoe UI", 8),
        )
        self._top_status_lbl.pack(side="right", padx=(4, 6))

        self._hint_lbl = tk.Label(
            self._nav_bar, text="Ctrl+1 / 2 / 3 / 4", bg=t["nav_bg"], fg=t["muted"],
            font=("Segoe UI", 8),
        )
        self._hint_lbl.pack(side="right", padx=8)

        # Stacked content area (no nested notebook borders, zero layout jitter)
        self._content_frame = ttk.Frame(self)
        self._content_frame.pack(fill="both", expand=True)
        self._content_frame.rowconfigure(0, weight=1)
        self._content_frame.columnconfigure(0, weight=1)

        # Shared Zeno OS App Project (synced across UI Studio, Blocks, Python Scripter)
        self.app_project = ZenoAppProject()

        # Level 1 (Default): UI Studio
        self.ui_studio_panel = UIStudioPanel(
            self._content_frame,
            repo_root=self.layout.repo,
            on_send_to_editor=self._send_studio_code_to_scripter,
            on_repo_changed=lambda: self.project_explorer.refresh() if hasattr(self, "project_explorer") else None,
            device_provider=lambda: getattr(self, "python_scripter_panel", None) and self.python_scripter_panel.device,
            blocks_provider=lambda: getattr(self, "blocks_editor_panel", None),
            app_project=self.app_project,
            on_open_project_file=self._open_app_project_file_in_scripter,
            on_save_scripter_changes=lambda code: self.python_scripter_panel.save_patched_script_from_studio(code),
            apps_provider=lambda: self.python_scripter_panel.get_available_apps() if hasattr(self, "python_scripter_panel") else [],
            on_switch_app=lambda dkey: self.python_scripter_panel.switch_to_app(dkey),
        )
        self.ui_studio_panel.grid(row=0, column=0, sticky="nsew")

        # Level 2: Blocks Editor (ZenBlocks)
        self.blocks_editor_panel = BlocksEditorPanel(
            self._content_frame,
            on_sync_widgets=lambda: self.blocks_editor_panel.sync_widgets(self.ui_studio_panel.widgets),
            on_send_to_scripter=lambda: self.ui_studio_panel._send_to_editor(),
            on_deploy_app=lambda: self.ui_studio_panel._open_app_deploy(),
        )
        self.blocks_editor_panel.grid(row=0, column=0, sticky="nsew")

        # Level 3: Python Scripter (Thonny-style MicroPython IDE)
        self.python_scripter_panel = PythonScripterPanel(
            self._content_frame,
            on_busy=self.set_busy,
            app_project=self.app_project,
            on_sync_to_studio=self._sync_scripter_to_studio,
        )
        self.python_scripter_panel.grid(row=0, column=0, sticky="nsew")

        # Level 4: OSBuilder (Original OSBuild firmware workspace)
        self.osbuilder_frame = ttk.Frame(self._content_frame)
        self.osbuilder_frame.grid(row=0, column=0, sticky="nsew")

        self._level_frames = {
            "studio": self.ui_studio_panel,
            "blocks": self.blocks_editor_panel,
            "scripter": self.python_scripter_panel,
            "osbuilder": self.osbuilder_frame,
        }
        self._active_level = "studio"

        # OSBuilder quick-action toolbar
        toolbar = ttk.Frame(self.osbuilder_frame, padding=(6, 4))
        toolbar.pack(fill="x", side="top")
        ttk.Button(toolbar, text="Build", command=lambda: self._run_build(clean=False)).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Clean Build", command=lambda: self._run_build(clean=True)).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Stop", command=lambda: self.build_engine.cancel()).pack(side="left", padx=2)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=6)
        ttk.Button(toolbar, text="Flash", command=self._focus_flash_tab).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Serial Monitor", command=self._focus_serial_tab).pack(side="left", padx=2)
        ttk.Button(toolbar, text="ESP32 Toolchain...", command=self._open_toolchain).pack(side="left", padx=2)

        self._toggle_right_btn = ttk.Button(toolbar, text="Tools Panel ▸", command=self._toggle_right_panel)
        self._toggle_right_btn.pack(side="right", padx=4)

        self._toolbar_board_lbl = ttk.Label(toolbar, text=f"Board: {self.layout.board}")
        self._toolbar_board_lbl.pack(side="right", padx=6)

        self._osbuilder_paned = ttk.Panedwindow(self.osbuilder_frame, orient="horizontal")
        self._osbuilder_paned.pack(fill="both", expand=True)

        # Left: OSBuild Project Explorer
        left_frame = ttk.Frame(self._osbuilder_paned, width=280)
        self._osbuilder_paned.add(left_frame, weight=1)
        self.project_explorer = ProjectExplorer(
            left_frame, self.layout.repo, self.workspace_manager, self._open_file_in_editor,
            on_path_changed=self._on_explorer_path_changed,
        )
        self.project_explorer.pack(fill="both", expand=True)

        # Center: OSBuild Code Editor + Console (vertical split)
        self._center_paned = ttk.Panedwindow(self._osbuilder_paned, orient="vertical")
        self._osbuilder_paned.add(self._center_paned, weight=4)

        self.editor_panel = EditorPanel(self._center_paned)
        self._center_paned.add(self.editor_panel, weight=3)

        console_cwd = str(self.layout.port_dir) if self.layout.port_dir.is_dir() else str(Path.home())
        self.console_panel = ConsolePanel(self._center_paned, cwd=console_cwd, firmware_manager=self.firmware_manager, layout=self.layout)
        self._center_paned.add(self.console_panel, weight=1)
        self._osbuilder_sash_done = False

        # Right: Tabbed tool panels (hidden by default; opened on user request)
        self._right_frame = ttk.Frame(self._osbuilder_paned, width=420)
        self._right_panel_visible = False

        self.right_notebook = ttk.Notebook(self._right_frame)
        self.right_notebook.pack(fill="both", expand=True)

        self.config_panel = ConfigPanel(self.right_notebook, self.config_manager, self.layout)
        self.right_notebook.add(self.config_panel, text="Build Config")
        # Set up callback to update status bar when board changes
        self.config_panel.set_status_update_callback(self._update_status_bar)

        self.git_panel = GitPanel(self.right_notebook, self.layout.repo)
        self.right_notebook.add(self.git_panel, text="Git")

        self.toolchain_panel = ToolchainPanel(self.right_notebook, self.layout, build_engine=self.build_engine)
        self.right_notebook.add(self.toolchain_panel, text="Toolchain")

        self.firmware_panel = FirmwarePanel(
            self.right_notebook, self.firmware_manager, on_flash_firmware=self._flash_named_firmware
        )
        self.right_notebook.add(self.firmware_panel, text="Firmware")

        self._plugin_tab_holder = self.right_notebook

        # Default to Level 1: UI Studio on startup
        self._select_level("studio")

        # Status bar
        self.status_bar = ttk.Label(
            self, text=f"Repo: {self.layout.repo}   |   Board: {self.layout.board}",
            anchor="w", padding=4,
        )
        self.status_bar.pack(fill="x", side="bottom")

    def set_busy(self, busy: bool, text: str = ""):
        """Show/hide the top progress bar and status text for any background process."""
        if busy:
            self._top_status_lbl.configure(text=text or "Working...")
            if not self._top_progress.winfo_ismapped():
                self._top_progress.pack(side="right", padx=(6, 4), pady=10, before=self._top_status_lbl)
            self._top_progress.start(12)
        else:
            self._top_progress.stop()
            if self._top_progress.winfo_ismapped():
                self._top_progress.pack_forget()
            self._top_status_lbl.configure(text=text or "Ready")

    def _select_level(self, key: str):
        frame = self._level_frames.get(key)
        if not frame:
            return
        prev = getattr(self, "_active_level", None)
        if prev == "studio" and key != "studio":
            self.ui_studio_panel.commit_pending_edits()
        elif prev == "blocks" and key != "blocks":
            try:
                self.blocks_editor_panel.workspace.close_editor()
                self.blocks_editor_panel._update_preview()
            except Exception:
                pass
            self.ui_studio_panel._sync_to_project()

        self._active_level = key
        frame.tkraise()
        for k, btn in self._nav_buttons.items():
            btn.configure(style="Accent.TButton" if k == key else "TButton")
        if key == "studio":
            self.ui_studio_panel._refresh_code_preview()
            self.ui_studio_panel._populate_inspector()
        elif key == "blocks":
            self.blocks_editor_panel.sync_widgets(self.ui_studio_panel.widgets)
        elif key == "scripter":
            self.python_scripter_panel._refresh_ports()
        elif key == "osbuilder":
            self.console_panel.refresh_ports()
            if not self._osbuilder_sash_done:
                self.after(50, self._set_default_sashes)

    def _set_default_sashes(self):
        try:
            self.update_idletasks()
            ph = self._center_paned.winfo_height()
            if ph > 200:
                self._center_paned.sashpos(0, int(ph * 0.65))
                self._osbuilder_sash_done = True
        except Exception:
            pass

    def _active_editor(self) -> EditorPanel:
        if self._active_level == "scripter":
            return self.python_scripter_panel.editor
        return self.editor_panel

    def _save_active(self, save_as: bool = False):
        if self._active_level in ("studio", "blocks"):
            if getattr(self.ui_studio_panel, "_scripter_mode", False):
                self.ui_studio_panel._save_to_repo()
            else:
                self.ui_studio_panel._save_zui()
        elif self._active_level == "scripter":
            self.python_scripter_panel.save_active(save_as=save_as)
        else:
            self.editor_panel.save_active(save_as=save_as)

    def _new_active(self):
        if self._active_level == "studio":
            if hasattr(self, "python_scripter_panel"):
                self.python_scripter_panel._loaded_app_dir = None
            self.ui_studio_panel.new_app()
        elif self._active_level == "scripter":
            self.python_scripter_panel._new_script()
        else:
            self._active_editor().new_file()

    def _bind_shortcuts(self):
        self.bind("<Control-s>", lambda e: self._save_active(save_as=False))
        self.bind("<Control-S>", lambda e: self._save_active(save_as=True))
        self.bind("<Control-f>", lambda e: self._active_editor().open_find_replace())
        self.bind("<Control-n>", lambda e: self._new_active())
        self.bind("<F5>", lambda e: self._run_f5())

        # Quick level switching: Ctrl+1/2/3/4 and Alt+1/2/3/4
        self.bind_all("<Control-Key-1>", lambda e: self._select_level("studio"))
        self.bind_all("<Control-Key-2>", lambda e: self._select_level("blocks"))
        self.bind_all("<Control-Key-3>", lambda e: self._select_level("scripter"))
        self.bind_all("<Control-Key-4>", lambda e: self._select_level("osbuilder"))
        self.bind_all("<Alt-Key-1>", lambda e: self._select_level("studio"))
        self.bind_all("<Alt-Key-2>", lambda e: self._select_level("blocks"))
        self.bind_all("<Alt-Key-3>", lambda e: self._select_level("scripter"))
        self.bind_all("<Alt-Key-4>", lambda e: self._select_level("osbuilder"))

    def _toggle_right_panel(self, show: bool = None):
        if show is None:
            show = not self._right_panel_visible
        if show and not self._right_panel_visible:
            self._osbuilder_paned.add(self._right_frame, weight=2)
            self._right_panel_visible = True
            self._toggle_right_btn.configure(text="Tools Panel ▾")
        elif not show and self._right_panel_visible:
            self._osbuilder_paned.forget(self._right_frame)
            self._right_panel_visible = False
            self._toggle_right_btn.configure(text="Tools Panel ▸")

    def _run_f5(self):
        if self._active_level in ("studio", "blocks"):
            self.ui_studio_panel._send_to_editor()
        elif self._active_level == "scripter":
            self.python_scripter_panel._run_active_on_device()
        else:
            self._run_build(clean=False)

    def _open_toolchain(self):
        self._select_level("osbuilder")
        self._toggle_right_panel(show=True)
        self.right_notebook.select(self.toolchain_panel)
        self.toolchain_panel.open_existing_toolchain()

    def _focus_flash_tab(self):
        self._select_level("osbuilder")
        self.console_panel.nb.select(self.console_panel.flash_tab)

    def _focus_serial_tab(self):
        self._select_level("osbuilder")
        self.console_panel.nb.select(self.console_panel.serial_tab)

    def _flash_named_firmware(self, name: str):
        self._select_level("osbuilder")
        self.console_panel.flash_tab.select_firmware(name)
        self.console_panel.nb.select(self.console_panel.flash_tab)

    def _on_explorer_path_changed(self, old_path: Path, new_path: Path = None):
        self.editor_panel.handle_path_changed(old_path, new_path)

    def _open_file_in_editor(self, path: Path):
        self.editor_panel.open_file(path)

    def _send_studio_code_to_scripter(self, title: str, code: str):
        self.python_scripter_panel.open_generated_code(title, code)
        self._select_level("scripter")

    def _open_app_project_file_in_scripter(self, kind: str):
        self.python_scripter_panel.open_project_file(kind)
        self._select_level("scripter")

    def _sync_scripter_to_studio(self):
        self._select_level("studio")
        self.update_idletasks()
        self.ui_studio_panel.sync_from_project_script()
        self.after(30, self.ui_studio_panel._on_orientation_change)

    def _board_simulate(self):
        if self._active_level == "scripter":
            self.python_scripter_panel._run_simulator()
        else:
            self.ui_studio_panel._run_simulator()

    def _app_save_to_computer(self):
        if self._active_level == "scripter":
            self.python_scripter_panel._save_app_to_computer()
        else:
            self.ui_studio_panel._save_app_to_computer()

    # ── Plugins ──────────────────────────────────────────────────────────
    def _load_plugins(self):
        context = {
            "layout": self.layout,
            "config_manager": self.config_manager,
            "workspace_manager": self.workspace_manager,
            "build_engine": self.build_engine,
            "firmware_manager": self.firmware_manager,
        }
        plugin_dirs = [get_resource_root() / "plugins", IDE_HOME / "plugins"]
        seen_names = set()
        for pdir in plugin_dirs:
            if not pdir.exists():
                continue
            pm = PluginManager(pdir, context)
            for plugin in pm.discover_and_load():
                if plugin.name in seen_names:
                    continue
                seen_names.add(plugin.name)
                try:
                    panel = plugin.build_panel(self.right_notebook)
                    self.right_notebook.add(panel, text=plugin.name)
                except Exception as e:
                    log.error(f"Plugin '{plugin.name}' failed to build panel: {e}")

    # ── Build orchestration ──────────────────────────────────────────────
    def _run_build(self, clean: bool):
        if self.build_engine.is_running():
            messagebox.showwarning("Build", "A build is already running.")
            return

        profile_name = self.config_panel.get_active_profile_name()
        self.config_panel._commit_pending()
        profile = self.config_manager.profiles[profile_name]

        self.console_panel.build_tab.output.clear()
        self._build_log_lines = []
        self.right_notebook.select(self.config_panel)  # keep config visible
        self.set_busy(True, f"Building '{profile_name}'...")
        self.status_bar.configure(text=f"Building profile '{profile_name}'...")

        def on_line(line: str):
            self._build_log_lines.append(line)
            self.after(0, lambda: self.console_panel.build_tab.on_line(line))

        def on_done(rc: int, duration: float):
            self.after(0, lambda: self._on_build_done(rc, duration, profile))

        def on_progress(done: int, total: int, _detail: str):
            pct = min(99, int(done * 100 / max(1, total)))
            self.after(
                0,
                lambda d=done, t=total, p=pct: self._top_status_lbl.configure(
                    text=f"Building [{d}/{t}] ({p}%)"
                ),
            )

        self.build_engine.run_build(profile, clean, on_line, on_done, on_progress=on_progress)

    def _on_build_done(self, rc: int, duration: float, profile):
        self.set_busy(False, "Build succeeded" if rc == 0 else "Build failed")
        log_text = "\n".join(self._build_log_lines)
        if rc == 0:
            self.status_bar.configure(text=f"Build succeeded in {duration:.1f}s")
            name = prompt_firmware_name(self)
            if name:
                try:
                    dest = self.firmware_manager.save_firmware(name, profile, log_text, duration)
                    self.firmware_panel.refresh()
                    self.console_panel.flash_tab._refresh_firmware_list()
                    messagebox.showinfo("Firmware Saved", f"Saved to:\n{dest}")
                except Exception as e:
                    messagebox.showerror("Firmware Save Failed", str(e))
                    log.error(f"Firmware save failed: {e}")
        else:
            self.status_bar.configure(text=f"Build FAILED (exit {rc}) after {duration:.1f}s")
            messagebox.showerror("Build Failed", f"Build exited with code {rc}.\nSee Build Output console for details.")

    def _update_status_bar(self):
        """Update the status bar with current repo and board information."""
        self.status_bar.configure(text=f"Repo: {self.layout.repo}   |   Board: {self.layout.board}")
        if hasattr(self, "_toolbar_board_lbl"):
            self._toolbar_board_lbl.configure(text=f"Board: {self.layout.board}")

    def _on_close(self):
        if self.build_engine.is_running():
            if not messagebox.askyesno("Exit", "A build is running. Exit anyway?"):
                return
            self.build_engine.cancel()
        if self.editor_panel.has_unsaved_changes() or self.python_scripter_panel.editor.has_unsaved_changes():
            if not messagebox.askyesno("Unsaved Changes", "You have unsaved editor tabs. Exit anyway?"):
                return
        self.python_scripter_panel.device.disconnect()
        self.python_scripter_panel.device_terminal_tab.device.disconnect()
        self.console_panel.serial_tab.device.disconnect()
        self.console_panel.device_terminal_tab.device.disconnect()
        self.destroy()


def main():
    app = ZenoIDE()
    app.mainloop()


if __name__ == "__main__":
    main()
