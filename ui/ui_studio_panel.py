"""
ui_studio_panel.py — Zeno UI Studio (Visual UI Designer + ZenBlocks).

Integrates:
  * 480x320 interactive UI Designer targeting Zeno OS's Graphics.py API
  * Live dark/light theme preview matching Graphics.THEMES
  * ZenBlocks visual block-coding workspace (zenblocks/) synced with UI widgets
  * MicroPython code generator producing Graphics.py-compatible Zeno OS apps
"""

import io
import json
import re
import textwrap
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Optional

from core.app_project import ZenoAppProject, parse_graphics_script, patch_graphics_script
from core.logging_util import get_logger
from core.native_dialogs import ask_open_file, ask_save_file
from core.paths import IDE_THEMES, get_ide_theme
from ui.editor import highlight_text_widget
from ui.logo_editor_dialog import LogoEditorDialog
from ui.app_deploy_dialog import AppDeployDialog
from ui.simulator_window import ZenoSimulatorWindow

log = get_logger("ui_studio")

SCREEN_W = 480
SCREEN_H = 320
TASKBAR_H = 35
GRID_SIZE = 10

_HOOK_IMPORTS_START = "# --- USER IMPORTS & HARDWARE SETUP START ---"
_HOOK_IMPORTS_END = "# --- USER IMPORTS & HARDWARE SETUP END ---"
_HOOK_LOGIC_START = "# --- USER LOGIC & CALLBACKS START ---"
_HOOK_LOGIC_END = "# --- USER LOGIC & CALLBACKS END ---"


def _extract_hook_block(code: str, start_marker: str, end_marker: str, default_body: str) -> str:
    if not code or start_marker not in code or end_marker not in code:
        return default_body
    s_idx = code.find(start_marker) + len(start_marker)
    e_idx = code.find(end_marker, s_idx)
    if e_idx == -1:
        return default_body
    body = code[s_idx:e_idx].strip("\r\n")
    return body if body.strip() else default_body


def _strip_hook_blocks(code: str) -> str:
    out = code or ""
    for s_m, e_m in ((_HOOK_IMPORTS_START, _HOOK_IMPORTS_END), (_HOOK_LOGIC_START, _HOOK_LOGIC_END)):
        if s_m in out and e_m in out:
            s_i = out.find(s_m) + len(s_m)
            e_i = out.find(e_m, s_i)
            if e_i != -1:
                out = out[:s_i] + "\n" + out[e_i:]
    return out.strip()


# Visual preview colours matching Graphics.py THEMES["dark"] and THEMES["light"]
PREVIEW_THEMES = {
    "dark": {
        "bg": "#000000",
        "surface": "#1c1c1e",
        "surface_alt": "#2c2c2e",
        "border": "#464648",
        "text": "#ffffff",
        "text_muted": "#96969b",
        "taskbar": "#323232",
        "accent": "#0a84ff",
        "success": "#30d158",
        "danger": "#ff453a",
    },
    "light": {
        "bg": "#f2f2f7",
        "surface": "#ffffff",
        "surface_alt": "#e5e5ea",
        "border": "#c6c6c8",
        "text": "#141414",
        "text_muted": "#6e6e73",
        "taskbar": "#d7d7dc",
        "accent": "#0a84ff",
        "success": "#30d158",
        "danger": "#ff453a",
    },
}

WIDGET_DEFAULTS = {
    "Button":      dict(w=120, h=36, label="Button",   color="", extra={"scale": 1, "radius": 8, "text_color": ""}),
    "Label":       dict(w=120, h=20, label="Label",    color="", extra={"scale": 1, "align": "left"}),
    "Toggle":      dict(w=54,  h=28, label="Toggle",   color="", extra={"value": False}),
    "Checkbox":    dict(w=120, h=24, label="Checkbox", color="", extra={"value": False, "size": 22}),
    "Slider":      dict(w=160, h=28, label="Slider",   color="", extra={"min_val": 0, "max_val": 100, "value": 50, "step": 1}),
    "ProgressBar": dict(w=160, h=20, label="Progress", color="", extra={"value": 60, "min_val": 0, "max_val": 100, "show_percent": True, "radius": 6}),
    "Card":        dict(w=200, h=120, label="Card",    color="", extra={"radius": 10, "border": ""}),
    "List":        dict(w=180, h=110, label="List",    color="", extra={"items": "Item 1, Item 2, Item 3", "item_h": 30}),
    "Dropdown":    dict(w=150, h=34, label="Dropdown", color="", extra={"options": "Option 1, Option 2, Option 3", "selected": 0}),
    "Tabs":        dict(w=240, h=36, label="Tabs",     color="", extra={"tabs": "Tab 1, Tab 2, Tab 3", "selected": 0}),
    "Chart":       dict(w=180, h=100, label="Chart",   color="", extra={"data": "20, 45, 30, 75, 60", "mode": "line", "min_val": 0, "max_val": 100}),
    "Divider":     dict(w=200, h=4,  label="Divider",  color="", extra={}),
    "Keyboard":    dict(w=464, h=140, label="Keyboard", color="", extra={"auto_show": True}),
}


def _parse_items(raw: str) -> list[str]:
    """Parse newline- or comma-separated widget items into a clean list."""
    text = str(raw or "")
    sep = "\n" if "\n" in text else ","
    items = [part.strip() for part in text.split(sep) if part.strip()]
    return items


def _parse_numbers(raw: str, default: Optional[list[float]] = None) -> list[float]:
    """Parse comma/newline-separated numeric values for charts."""
    out: list[float] = []
    for part in _parse_items(raw):
        try:
            v = float(part)
            out.append(int(v) if v.is_integer() else v)
        except ValueError:
            pass
    return out if out else list(default or [20, 45, 30, 75, 60])


_BASE_GEOM_SPECS = [
    ("attr", "name", "Name", "str", ""),
    ("attr", "x", "X", "int", 0),
    ("attr", "y", "Y", "int", 0),
    ("attr", "w", "Width", "int", 100),
    ("attr", "h", "Height", "int", 30),
]

_ACTION_SPECS = [
    ("attr", "action_type", "Action", "action", "None"),
    ("attr", "action_arg", "Arg/Msg", "str", ""),
]

WIDGET_PROP_SPECS = {
    "Button": [
        ("attr", "label", "Text", "str", "Button"),
        ("attr", "color", "Button Color", "color", ""),
        ("extra", "text_color", "Text Color", "color", ""),
        ("extra", "scale", "Text Scale", "int", 1),
        ("extra", "radius", "Corner Radius", "int", 8),
        *_ACTION_SPECS,
    ],
    "Label": [
        ("attr", "label", "Text", "str", "Label"),
        ("attr", "color", "Text Color", "color", ""),
        ("extra", "scale", "Text Scale", "int", 1),
        ("extra", "align", "Align", "choice:left,center,right", "left"),
    ],
    "Toggle": [
        ("extra", "value", "Initial ON", "bool", False),
        ("attr", "color", "On Color", "color", ""),
        *_ACTION_SPECS,
    ],
    "Checkbox": [
        ("attr", "label", "Label", "str", "Checkbox"),
        ("extra", "value", "Checked", "bool", False),
        ("extra", "size", "Box Size", "int", 22),
        ("attr", "color", "Accent Color", "color", ""),
        *_ACTION_SPECS,
    ],
    "Slider": [
        ("extra", "min_val", "Min Value", "int", 0),
        ("extra", "max_val", "Max Value", "int", 100),
        ("extra", "value", "Value", "int", 50),
        ("extra", "step", "Step", "int", 1),
        ("attr", "color", "Fill Color", "color", ""),
        *_ACTION_SPECS,
    ],
    "ProgressBar": [
        ("extra", "value", "Value", "int", 60),
        ("extra", "min_val", "Min Value", "int", 0),
        ("extra", "max_val", "Max Value", "int", 100),
        ("extra", "show_percent", "Show %", "bool", True),
        ("attr", "color", "Bar Color", "color", ""),
        ("extra", "radius", "Radius", "int", 6),
    ],
    "Card": [
        ("attr", "label", "Title", "str", "Card"),
        ("attr", "color", "Bg Color", "color", ""),
        ("extra", "border", "Border Color", "color", ""),
        ("extra", "radius", "Corner Radius", "int", 10),
    ],
    "List": [
        ("extra", "items", "Items", "list", "Item 1, Item 2, Item 3"),
        ("extra", "item_h", "Row Height", "int", 30),
        *_ACTION_SPECS,
    ],
    "Dropdown": [
        ("extra", "options", "Options", "list", "Option 1, Option 2, Option 3"),
        ("extra", "selected", "Default Index", "int", 0),
        *_ACTION_SPECS,
    ],
    "Tabs": [
        ("extra", "tabs", "Tabs", "list", "Tab 1, Tab 2, Tab 3"),
        ("extra", "selected", "Default Tab", "int", 0),
        *_ACTION_SPECS,
    ],
    "Chart": [
        ("extra", "data", "Data Points", "list", "20, 45, 30, 75, 60"),
        ("extra", "mode", "Mode", "choice:line,bar", "line"),
        ("extra", "min_val", "Min Value", "int", 0),
        ("extra", "max_val", "Max Value", "int", 100),
        ("attr", "color", "Line/Bar Color", "color", ""),
    ],
    "Divider": [
        ("attr", "color", "Line Color", "color", ""),
    ],
    "Keyboard": [
        ("extra", "auto_show", "Show on Start", "bool", True),
        *_ACTION_SPECS,
    ],
}


def _widget_prop_specs(wtype: str) -> list[tuple]:
    return _BASE_GEOM_SPECS + WIDGET_PROP_SPECS.get(wtype, [])


@dataclass
class StudioWidget:
    """In-memory representation of a Graphics.py widget on the 480x320 canvas."""
    type: str
    name: str
    x: int
    y: int
    w: int
    h: int
    label: str = ""
    color: str = ""  # hex "#rrggbb" or "" for theme default
    action_type: str = "None"  # None | Print | Callback | Blocks Function
    action_arg: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class StudioScreen:
    """A single screen in the Zeno OS application."""
    name: str
    title: str = ""
    theme: str = "dark"
    screen_bg: str = ""
    taskbar_bg: str = ""
    title_fg: str = ""
    taskbar_h: int = TASKBAR_H
    orientation: str = "Landscape (480x320)"
    exit_btn: bool = True
    widgets: list[StudioWidget] = field(default_factory=list)


@dataclass
class _StudioAppSession:
    """Isolated per-tab state for an open app in UI Studio."""
    session_id: str
    app_name: str = "MyZenoApp"
    app_author: str = "ZenoDev"
    app_version: str = "1.0.0"
    permissions: str = "display,touch"
    logo_filename: str = "logo.bmp"
    logo_bytes: Optional[bytes] = None
    screens: dict[str, StudioScreen] = field(
        default_factory=lambda: {"Screen1": StudioScreen(name="Screen1", title="Screen 1")}
    )
    current_screen_name: str = "Screen1"
    scripter_mode: bool = False
    script_code: str = ""
    undo_stack: list = field(default_factory=list)
    redo_stack: list = field(default_factory=list)
    counter_by_type: dict[str, int] = field(default_factory=dict)


def _hex_to_rgb_tuple(hex_color: str) -> Optional[tuple[int, int, int]]:
    if not hex_color or not hex_color.startswith("#") or len(hex_color) != 7:
        return None
    try:
        return (
            int(hex_color[1:3], 16),
            int(hex_color[3:5], 16),
            int(hex_color[5:7], 16),
        )
    except ValueError:
        return None


def _color_expr(hex_color: str) -> Optional[str]:
    rgb = _hex_to_rgb_tuple(hex_color)
    if rgb is None:
        return None
    return f"gfx.color565({rgb[0]}, {rgb[1]}, {rgb[2]})"


def _safe_ident(name: str, fallback: str = "widget") -> str:
    cleaned = "".join(c if (c.isalnum() or c == "_") else "_" for c in name.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}"
    return cleaned


class UIStudioPanel(ttk.Frame):
    """Embeddable UI Studio combining Graphics.py visual designer and ZenBlocks."""

    def __init__(
        self,
        parent,
        repo_root: Path,
        on_send_to_editor: Optional[Callable[[str, str], None]] = None,
        on_repo_changed: Optional[Callable[[], None]] = None,
        device_provider: Optional[Callable[[], object]] = None,
        blocks_provider: Optional[Callable[[], object]] = None,
        app_project: Optional[ZenoAppProject] = None,
        on_open_project_file: Optional[Callable[[str], None]] = None,
        on_save_scripter_changes: Optional[Callable[[str], None]] = None,
        apps_provider: Optional[Callable[[], list[tuple[str, str]]]] = None,
        on_switch_app: Optional[Callable[[str], None]] = None,
    ):
        super().__init__(parent)
        self.repo_root = Path(repo_root)
        self.on_send_to_editor = on_send_to_editor
        self.on_repo_changed = on_repo_changed
        self.device_provider = device_provider
        self.blocks_provider = blocks_provider
        self.app_project = app_project or ZenoAppProject()
        self.on_open_project_file = on_open_project_file
        self.on_save_scripter_changes = on_save_scripter_changes
        self.apps_provider = apps_provider
        self.on_switch_app = on_switch_app
        self._app_switch_map: dict[str, str] = {}
        self.logo_bmp_bytes: Optional[bytes] = self.app_project.logo_bytes
        self.logo_filename: str = self.app_project.logo_filename
        self._proj_logo_tk = None
        self._syncing_project = False
        self._scripter_mode = False

        self.screens: dict[str, StudioScreen] = {
            "Screen1": StudioScreen(name="Screen1", title="Screen 1"),
        }
        self.current_screen_name: str = "Screen1"
        self.selected: Optional[StudioWidget] = None
        self._drag_state: Optional[dict] = None
        self._counter_by_type: dict[str, int] = {}
        self._undo_stack: list[list[dict]] = []
        self._redo_stack: list[list[dict]] = []
        self._tree_widget_map: dict[str, StudioWidget] = {}
        self._scale: float = 1.8
        self._last_generated_code: str = ""

        # App metadata & screen/taskbar customization
        self.app_name_var = tk.StringVar(value="MyZenoApp")
        self.app_author_var = tk.StringVar(value="ZenoDev")
        self.app_version_var = tk.StringVar(value="1.0.0")
        self.screen_var = tk.StringVar(value="Screen1")
        self.screen_title_var = tk.StringVar(value="Screen 1")
        self.theme_var = tk.StringVar(value="dark")
        self.screen_bg_var = tk.StringVar(value="")
        self.taskbar_bg_var = tk.StringVar(value="")
        self.title_fg_var = tk.StringVar(value="")
        self.taskbar_h_var = tk.StringVar(value=str(TASKBAR_H))
        self.orientation_var = tk.StringVar(value="Landscape (480x320)")
        self.exit_btn_var = tk.BooleanVar(value=True)
        self.snap_grid_var = tk.BooleanVar(value=True)

        self.rowconfigure(2, weight=1)
        self.columnconfigure(0, weight=1)

        self._sessions: dict[str, _StudioAppSession] = {}
        self._active_session_id: str = "app_1"
        self._session_seq: int = 1
        self._sessions[self._active_session_id] = _StudioAppSession(
            session_id=self._active_session_id,
            app_name="MyZenoApp",
            logo_filename=self.logo_filename,
            logo_bytes=self.logo_bmp_bytes,
            screens=self.screens,
            current_screen_name=self.current_screen_name,
        )

        self._build_app_tabs_bar()
        self._build_toolbar()
        self._build_notebook()
        self._populate_inspector()
        self._refresh_elements_tree()
        self._redraw_canvas()
        self._sync_to_project()
        self._render_app_tabs()
        if self.app_project is not None:
            self.app_project.add_listener(
                lambda src: self.refresh_from_project() if src not in ("studio", "studio_tab", "scripter_open") else None
            )

    @property
    def widgets(self) -> list[StudioWidget]:
        return self.screens[self.current_screen_name].widgets

    @widgets.setter
    def widgets(self, value: list[StudioWidget]):
        self.screens[self.current_screen_name].widgets = value

    # ── Open App Tabs Bar (One Tab per Open App) ──────────────────────────
    def _build_app_tabs_bar(self):
        self._app_tabs_bar = ttk.Frame(self)
        self._app_tabs_bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(4, 0))

    def _render_app_tabs(self):
        if not hasattr(self, "_app_tabs_bar"):
            return
        for ch in self._app_tabs_bar.winfo_children():
            ch.destroy()

        t = IDE_THEMES[get_ide_theme()]
        for sid, sess in self._sessions.items():
            is_act = (sid == self._active_session_id)
            bg = t["panel"] if is_act else t["surface"]
            fg = t["fg"] if is_act else t["muted"]
            border = t["accent"] if is_act else t["border"]

            tab_box = tk.Frame(
                self._app_tabs_bar, bg=bg, highlightthickness=1,
                highlightbackground=border, padx=6, pady=2,
            )
            tab_box.pack(side="left", padx=(0, 4))

            lbl_txt = f"● {sess.app_name}" if is_act else sess.app_name
            lbl = tk.Label(
                tab_box, text=lbl_txt, bg=bg, fg=fg,
                font=("Segoe UI", 8, "bold" if is_act else "normal"),
                cursor="hand2",
            )
            lbl.pack(side="left")
            lbl.bind("<Button-1>", lambda _e, s=sid: self._switch_app_session(s))
            tab_box.bind("<Button-1>", lambda _e, s=sid: self._switch_app_session(s))

            close_lbl = tk.Label(
                tab_box, text=" ×", bg=bg, fg=t["muted"],
                font=("Segoe UI", 8, "bold"), cursor="hand2",
            )
            close_lbl.pack(side="left")
            close_lbl.bind("<Button-1>", lambda _e, s=sid: self._close_app_session(s))

        ttk.Button(
            self._app_tabs_bar, text="+ New App",
            command=lambda: self.new_app(ask_confirm=False),
        ).pack(side="left", padx=(4, 0))

    def _save_current_session(self, sync_scripter_code: bool = True):
        sess = self._sessions.get(self._active_session_id)
        if not sess:
            return
        self._save_current_screen_meta()
        sess.app_name = self.app_name_var.get().strip() or "MyZenoApp"
        sess.app_author = self.app_author_var.get().strip() or "ZenoDev"
        sess.app_version = self.app_version_var.get().strip() or "1.0.0"
        sess.permissions = self.app_project.permissions
        sess.logo_filename = self.logo_filename or "logo.bmp"
        sess.logo_bytes = self.logo_bmp_bytes
        sess.screens = self.screens
        sess.current_screen_name = self.current_screen_name
        sess.scripter_mode = self._scripter_mode
        if sync_scripter_code:
            sess.script_code = (
                self.app_project.script_code if self._scripter_mode else self.generate_code()
            )
        sess.undo_stack = self._undo_stack
        sess.redo_stack = self._redo_stack
        sess.counter_by_type = self._counter_by_type

    def _switch_app_session(self, sid: str):
        if sid not in self._sessions or sid == self._active_session_id:
            return
        self.commit_pending_edits()
        self._load_app_session(sid)

    def _load_app_session(self, sid: str):
        sess = self._sessions.get(sid)
        if not sess:
            return
        self._active_session_id = sid
        self._syncing_project = True
        try:
            self._set_scripter_mode(sess.scripter_mode)
            self.app_name_var.set(sess.app_name)
            self.app_author_var.set(sess.app_author)
            self.app_version_var.set(sess.app_version)
            self.logo_filename = sess.logo_filename
            self.logo_bmp_bytes = sess.logo_bytes
            self.screens = sess.screens
            self.current_screen_name = (
                sess.current_screen_name
                if sess.current_screen_name in self.screens
                else next(iter(self.screens))
            )
            self._undo_stack = sess.undo_stack
            self._redo_stack = sess.redo_stack
            self._counter_by_type = sess.counter_by_type

            self.app_project.app_name = sess.app_name
            self.app_project.author = sess.app_author
            self.app_project.version = sess.app_version
            self.app_project.permissions = sess.permissions
            self.app_project.logo_filename = sess.logo_filename
            self.app_project.logo_bytes = sess.logo_bytes
            self.app_project.script_code = sess.script_code
            self.app_project.source_kind = "scripter" if sess.scripter_mode else "studio"

            self.screen_combo["values"] = list(self.screens.keys())
            self.screen_var.set(self.current_screen_name)
            self._load_screen_meta(self.screens[self.current_screen_name])
            self.selected = None
            self._populate_inspector()
            self._refresh_elements_tree()
            self._sync_blocks_palette()
            self._on_orientation_change()
            self._refresh_project_explorer()
            self._refresh_code_preview()
        finally:
            self._syncing_project = False
        self.app_project.notify("studio_tab")
        self._render_app_tabs()

    def _close_app_session(self, sid: str):
        if sid not in self._sessions:
            return
        if len(self._sessions) <= 1:
            self.new_app(ask_confirm=False, replace_current=True)
            return
        was_active = (sid == self._active_session_id)
        del self._sessions[sid]
        if was_active:
            next_sid = next(iter(self._sessions))
            self._load_app_session(next_sid)
        else:
            self._render_app_tabs()

    # ── Top Toolbar (Clean App & Project actions; Screen options live on right) ─
    def _build_toolbar(self):
        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", padx=8, pady=(4, 4))

        ttk.Label(bar, text="Apps:").pack(side="left", padx=(0, 3))
        self._app_switch_var = tk.StringVar()
        self._app_switch_cb = ttk.Combobox(
            bar, textvariable=self._app_switch_var, values=[],
            state="readonly", width=16, postcommand=self._refresh_app_switch_list,
        )
        self._app_switch_cb.pack(side="left", padx=(0, 6))
        self._app_switch_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_switch_app_selected())

        ttk.Label(bar, text="App:").pack(side="left", padx=(0, 4))
        app_ent = ttk.Entry(bar, textvariable=self.app_name_var, width=14)
        app_ent.pack(side="left", padx=2)
        app_ent.bind("<Return>", lambda *_: self._sync_to_project())
        app_ent.bind("<FocusOut>", lambda *_: self._sync_to_project())
        ttk.Button(bar, text="Logo...", command=self._open_logo_editor).pack(side="left", padx=(6, 2))

        ttk.Button(bar, text="Deploy to Device...", style="Accent.TButton", command=self._open_app_deploy).pack(side="right", padx=2)
        self._save_py_btn = ttk.Button(bar, text="Save .py...", command=self._save_to_repo)
        self._save_py_btn.pack(side="right", padx=2)

    def _refresh_app_switch_list(self):
        self._app_switch_map.clear()
        items = self.apps_provider() if self.apps_provider else []
        labels = []
        for lbl, dkey in items:
            self._app_switch_map[lbl] = dkey
            labels.append(lbl)
        self._app_switch_cb["values"] = labels

    def _on_switch_app_selected(self):
        lbl = self._app_switch_var.get()
        dkey = self._app_switch_map.get(lbl)
        if not dkey or dkey in ("__sep__", "__current__"):
            cur = _safe_ident(self.app_name_var.get() or "MyZenoApp", "MyZenoApp")
            self._app_switch_var.set(f"● {cur}")
            return
        if self.on_switch_app:
            self.on_switch_app(dkey)

    def _save_app_to_computer(self):
        """Export the complete app folder (<AppName>/<AppName>.py, metadata.txt, logo) to a chosen directory."""
        self._sync_to_project()
        app_name = _safe_ident(self.app_name_var.get() or self.app_project.app_name, "MyZenoApp")
        dest_root = ask_directory(
            parent=self,
            title="Select Destination Folder for App Copy",
            initialdir=str(Path.home()),
        )
        if not dest_root:
            return
        app_dir = Path(dest_root) / app_name
        try:
            app_dir.mkdir(parents=True, exist_ok=True)
            code = (
                self._patched_scripter_code()
                if (self._scripter_mode and self.app_project.script_code.strip())
                else self.generate_code()
            )
            (app_dir / f"{app_name}.py").write_text(code, encoding="utf-8")
            (app_dir / "metadata.txt").write_text(self.app_project.get_metadata_text(), encoding="utf-8")
            logo_fn = self.logo_filename or self.app_project.logo_filename or "logo.bmp"
            if self.logo_bmp_bytes:
                (app_dir / logo_fn).write_bytes(self.logo_bmp_bytes)
            messagebox.showinfo(
                "Saved App",
                f"Saved complete app '{app_name}' to:\n{app_dir}",
                parent=self,
            )
        except Exception as e:
            messagebox.showerror("Save App Failed", str(e), parent=self)

    def _set_scripter_mode(self, enabled: bool):
        self._scripter_mode = bool(enabled)
        self.app_project.source_kind = "scripter" if enabled else "studio"
        if hasattr(self, "nb") and hasattr(self, "code_tab"):
            if str(self.code_tab) not in self.nb.tabs():
                self.nb.add(self.code_tab, text="Generated Code (Graphics.py)")
            if enabled:
                self.nb.select(self.design_tab)
        if hasattr(self, "_save_py_btn"):
            self._save_py_btn.configure(
                text="Save Changes to Script" if enabled else "Save .py..."
            )

    def _has_external_script_edits(self) -> bool:
        existing = self.app_project.script_code or ""
        if not existing.strip():
            return False
        if not self._last_generated_code:
            return "# Auto-generated by Zeno OS IDE" not in existing
        return _strip_hook_blocks(existing) != _strip_hook_blocks(self._last_generated_code)

    def _patched_scripter_code(self) -> str:
        existing = self.app_project.script_code or ""
        if not existing.strip() or not self._has_external_script_edits():
            gen = self.generate_code()
            self._last_generated_code = gen
            return gen
        by_name = {
            w.name: {
                "type": w.type,
                "x": w.x,
                "y": w.y,
                "w": w.w,
                "h": w.h,
                "label": w.label,
                "color": w.color,
            }
            for scr in self.screens.values()
            for w in scr.widgets
        }
        return patch_graphics_script(existing, by_name)

    def _run_simulator(self):
        code = self._patched_scripter_code() if (self._scripter_mode and self.app_project.script_code.strip()) else self.generate_code()
        app_name = self.app_name_var.get().strip() or "MyZenoApp"
        gfx_dir = self.repo_root / "ports" / "esp32" / "modules"
        ZenoSimulatorWindow(
            self,
            title=app_name,
            code=code,
            graphics_dir=gfx_dir if gfx_dir.is_dir() else None,
        )

    # ── Main Notebook (Design / Generated Code) ───────────────────────────
    def _build_notebook(self):
        self.nb = ttk.Notebook(self)
        self.nb.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 4))

        self.design_tab = ttk.Frame(self.nb)
        self.code_tab = ttk.Frame(self.nb)

        self.nb.add(self.design_tab, text="UI Design (480×320)")
        self.nb.add(self.code_tab, text="Generated Code (Graphics.py)")
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._build_design_tab()
        self._build_code_tab()

    # ── Tab 1: Design Canvas ──────────────────────────────────────────────
    def _build_design_tab(self):
        self.design_tab.rowconfigure(0, weight=1)
        self.design_tab.columnconfigure(2, weight=1)

        # Far Left: App Project Explorer + App Info / Logo Card
        proj_col = ttk.Frame(self.design_tab, width=195)
        proj_col.grid(row=0, column=0, sticky="ns", padx=(4, 2), pady=4)
        proj_col.grid_propagate(False)
        proj_col.rowconfigure(0, weight=1)
        proj_col.columnconfigure(0, weight=1)

        proj_box = ttk.LabelFrame(proj_col, text="App Project", padding=4)
        proj_box.grid(row=0, column=0, sticky="nsew", pady=(0, 4))
        proj_box.rowconfigure(0, weight=1)
        proj_box.columnconfigure(0, weight=1)

        self._proj_tree = ttk.Treeview(proj_box, show="tree", height=10)
        self._proj_tree.grid(row=0, column=0, sticky="nsew")
        self._proj_tree.bind("<Double-1>", self._on_proj_tree_double_click)
        self._proj_item_kind: dict[str, tuple[str, str]] = {}

        info_box = ttk.LabelFrame(proj_col, text="App Info & Logo", padding=6)
        info_box.grid(row=1, column=0, sticky="ew")
        info_box.columnconfigure(1, weight=1)

        self._proj_logo_canvas = tk.Canvas(
            info_box, width=54, height=54, bg="#18181b",
            highlightthickness=1, highlightbackground="#2f2f37",
        )
        self._proj_logo_canvas.grid(row=0, column=0, rowspan=3, padx=(0, 8), pady=(0, 4))
        self._proj_logo_canvas.bind("<Double-1>", lambda *_: self._open_logo_editor())

        self._info_app_lbl = ttk.Label(info_box, text="MyZenoApp", font=("Segoe UI", 9, "bold"))
        self._info_app_lbl.grid(row=0, column=1, sticky="w")
        self._info_meta_lbl = ttk.Label(info_box, text="logo.bmp", style="Muted.TLabel")
        self._info_meta_lbl.grid(row=1, column=1, sticky="w")
        self._info_counts_lbl = ttk.Label(info_box, text="1 scr | 0 wgt", style="Muted.TLabel")
        self._info_counts_lbl.grid(row=2, column=1, sticky="w")

        btn_row = ttk.Frame(info_box)
        btn_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)
        ttk.Button(btn_row, text="Edit Script ▸", command=lambda: self._open_proj_item("script", "")).grid(
            row=0, column=0, sticky="ew", padx=(0, 2)
        )
        ttk.Button(btn_row, text="Sync ◂ Script", command=self.sync_from_project_script).grid(
            row=0, column=1, sticky="ew", padx=(2, 0)
        )

        # Left: Categorized Widget Palette + Edit Actions
        pal = ttk.LabelFrame(self.design_tab, text="Widgets", padding=6)
        pal.grid(row=0, column=1, sticky="ns", padx=(2, 2), pady=4)

        ttk.Label(pal, text="Controls", style="Muted.TLabel").pack(anchor="w", padx=2, pady=(0, 2))
        cgrid = ttk.Frame(pal)
        cgrid.pack(fill="x")
        for idx, wtype in enumerate(["Button", "Label", "Toggle", "Checkbox", "Slider", "ProgressBar", "Keyboard"]):
            ttk.Button(
                cgrid, text=wtype, width=10,
                command=lambda wt=wtype: self._add_widget(wt),
            ).grid(row=idx // 2, column=idx % 2, sticky="ew", padx=2, pady=2)

        ttk.Label(pal, text="Containers & Data", style="Muted.TLabel").pack(anchor="w", padx=2, pady=(8, 2))
        dgrid = ttk.Frame(pal)
        dgrid.pack(fill="x")
        for idx, wtype in enumerate(["Card", "List", "Dropdown", "Tabs", "Chart", "Divider"]):
            ttk.Button(
                dgrid, text=wtype, width=10,
                command=lambda wt=wtype: self._add_widget(wt),
            ).grid(row=idx // 2, column=idx % 2, sticky="ew", padx=2, pady=2)

        ttk.Separator(pal, orient="horizontal").pack(fill="x", padx=2, pady=8)

        ttk.Label(pal, text="Actions", style="Muted.TLabel").pack(anchor="w", padx=2, pady=(0, 2))
        agrid = ttk.Frame(pal)
        agrid.pack(fill="x")
        actions = [
            ("Duplicate", self._duplicate_selected),
            ("Delete", self._delete_selected),
            ("Undo", self._undo),
            ("Redo", self._redo),
            ("Center H", lambda: self._center_selected(horiz=True)),
            ("Center V", lambda: self._center_selected(vert=True)),
        ]
        for idx, (lbl, cmd) in enumerate(actions):
            ttk.Button(agrid, text=lbl, width=10, command=cmd).grid(
                row=idx // 2, column=idx % 2, sticky="ew", padx=2, pady=2
            )
        ttk.Button(pal, text="Clear Screen", command=self._clear_all).pack(fill="x", padx=2, pady=(8, 2))

        # Center: Stable 480x320 Canvas holder (debounced resize, zero jitter)
        self._resize_after_id = None
        self._canvas_holder = ttk.Frame(self.design_tab)
        self._canvas_holder.grid(row=0, column=2, sticky="nsew", padx=4, pady=4)
        self._canvas_holder.rowconfigure(0, weight=1)
        self._canvas_holder.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            self._canvas_holder, width=int(SCREEN_W * self._scale), height=int(SCREEN_H * self._scale),
            bg="#000000", highlightthickness=1, highlightbackground="#323744",
        )
        self.canvas.place(relx=0.5, rely=0.5, anchor="center")
        self._canvas_holder.bind("<Configure>", self._schedule_holder_resize)

        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double_click)
        self.canvas.bind("<Delete>", lambda *_: self._delete_selected())
        self.canvas.bind("<Control-z>", lambda *_: self._undo())
        self.canvas.bind("<Control-y>", lambda *_: self._redo())
        self.canvas.bind("<Control-d>", lambda *_: self._duplicate_selected())
        self.canvas.bind("<Left>", lambda *_: self._nudge(-1, 0))
        self.canvas.bind("<Right>", lambda *_: self._nudge(1, 0))
        self.canvas.bind("<Up>", lambda *_: self._nudge(0, -1))
        self.canvas.bind("<Down>", lambda *_: self._nudge(0, 1))
        self.canvas.bind("<Shift-Left>", lambda *_: self._nudge(-10, 0))
        self.canvas.bind("<Shift-Right>", lambda *_: self._nudge(10, 0))
        self.canvas.bind("<Shift-Up>", lambda *_: self._nudge(0, -10))
        self.canvas.bind("<Shift-Down>", lambda *_: self._nudge(0, 10))

        # Right: Screen Options (top) + UI Elements Tree (middle) + 2-tab Inspector (bottom)
        right_side = ttk.Frame(self.design_tab)
        right_side.grid(row=0, column=3, sticky="ns", padx=(2, 4), pady=4)
        right_side.rowconfigure(1, weight=1)
        right_side.rowconfigure(2, weight=1)
        right_side.columnconfigure(0, weight=1)

        scr_box = ttk.LabelFrame(right_side, text="Screen Options", padding=6)
        scr_box.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        scr_box.columnconfigure(0, weight=1)

        scr_row1 = ttk.Frame(scr_box)
        scr_row1.grid(row=0, column=0, sticky="ew")
        self.screen_combo = ttk.Combobox(
            scr_row1, textvariable=self.screen_var,
            values=list(self.screens.keys()), state="readonly", width=13,
        )
        self.screen_combo.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.screen_combo.bind("<<ComboboxSelected>>", self._on_screen_selected)
        ttk.Button(scr_row1, text="+", width=3, command=self._new_screen).pack(side="left", padx=1)
        ttk.Button(scr_row1, text="−", width=3, command=self._delete_screen).pack(side="left", padx=1)

        scr_row2 = ttk.Frame(scr_box)
        scr_row2.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Checkbutton(
            scr_row2, text="Snap 10px", variable=self.snap_grid_var,
            command=self._redraw_canvas,
        ).pack(side="left")
        ttk.Button(
            scr_row2, text="App Bg...",
            command=lambda: self._pick_screen_color(self.screen_bg_var, "#000000"),
        ).pack(side="right")

        tree_box = ttk.LabelFrame(right_side, text="UI Elements Overview")
        tree_box.grid(row=1, column=0, sticky="nsew", pady=(0, 4))
        tree_box.rowconfigure(0, weight=1)
        tree_box.columnconfigure(0, weight=1)

        elem_nb = ttk.Notebook(tree_box)
        elem_nb.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)

        # Tab 1 (default): Per-element property overview cards
        ov_tab = ttk.Frame(elem_nb)
        ov_tab.rowconfigure(0, weight=1)
        ov_tab.columnconfigure(0, weight=1)
        elem_nb.add(ov_tab, text="Overview")

        self._ov_canvas = tk.Canvas(ov_tab, highlightthickness=0, borderwidth=0, height=175)
        self._ov_canvas.grid(row=0, column=0, sticky="nsew")
        ov_sb = ttk.Scrollbar(ov_tab, orient="vertical", command=self._ov_canvas.yview)
        ov_sb.grid(row=0, column=1, sticky="ns")
        self._ov_canvas.configure(yscrollcommand=ov_sb.set)

        self._ov_inner = ttk.Frame(self._ov_canvas, padding=4)
        self._ov_win = self._ov_canvas.create_window((0, 0), window=self._ov_inner, anchor="nw")
        self._ov_inner.bind(
            "<Configure>",
            lambda e: self._ov_canvas.configure(scrollregion=self._ov_canvas.bbox("all")),
        )
        self._ov_canvas.bind(
            "<Configure>",
            lambda e: self._ov_canvas.itemconfigure(self._ov_win, width=e.width),
        )

        # Tab 2: Compact Treeview
        tr_tab = ttk.Frame(elem_nb)
        tr_tab.rowconfigure(0, weight=1)
        tr_tab.columnconfigure(0, weight=1)
        elem_nb.add(tr_tab, text="Tree")

        self.elements_tree = ttk.Treeview(tr_tab, show="tree", height=8)
        self.elements_tree.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        etsb = ttk.Scrollbar(tr_tab, orient="vertical", command=self.elements_tree.yview)
        etsb.grid(row=0, column=1, sticky="ns", pady=4)
        self.elements_tree.configure(yscrollcommand=etsb.set)
        self.elements_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.elements_tree.bind("<Double-Button-1>", self._on_tree_double_click)

        insp_nb = ttk.Notebook(right_side)
        insp_nb.grid(row=2, column=0, sticky="nsew")

        insp = ttk.Frame(insp_nb, padding=4)
        screen_tab = ttk.Frame(insp_nb, padding=4)
        insp_nb.add(insp, text="Widget")
        insp_nb.add(screen_tab, text="Screen & Taskbar")
        insp.rowconfigure(0, weight=1)
        insp.columnconfigure(0, weight=1)
        screen_tab.columnconfigure(1, weight=1)

        self._insp_bindings: dict = {}
        self._insp_canvas = tk.Canvas(
            insp, highlightthickness=0, borderwidth=0,
            bg=IDE_THEMES[get_ide_theme()]["panel"],
        )
        self._insp_canvas.grid(row=0, column=0, sticky="nsew")
        insp_sb = ttk.Scrollbar(insp, orient="vertical", command=self._insp_canvas.yview)
        insp_sb.grid(row=0, column=1, sticky="ns")
        self._insp_canvas.configure(yscrollcommand=insp_sb.set)

        self._insp_form_frame = ttk.Frame(self._insp_canvas)
        self._insp_form_frame.columnconfigure(1, weight=1)
        self._insp_win = self._insp_canvas.create_window((0, 0), window=self._insp_form_frame, anchor="nw")
        self._insp_form_frame.bind(
            "<Configure>",
            lambda e: self._insp_canvas.configure(scrollregion=self._insp_canvas.bbox("all")),
        )
        self._insp_canvas.bind(
            "<Configure>",
            lambda e: self._insp_canvas.itemconfigure(self._insp_win, width=e.width),
        )

        ttk.Button(insp, text="Apply", command=self._apply_properties).grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 4)
        )

        # Screen & Taskbar customization tab
        self._build_screen_inspector(screen_tab)

    def _build_screen_inspector(self, parent):
        def add_color_row(row_idx: int, label: str, var: tk.StringVar, default_hex: str):
            ttk.Label(parent, text=label).grid(row=row_idx, column=0, sticky="w", padx=6, pady=4)
            box = ttk.Frame(parent)
            box.grid(row=row_idx, column=1, sticky="ew", padx=6, pady=4)
            ent = ttk.Entry(box, textvariable=var, width=8)
            ent.pack(side="left", fill="x", expand=True)
            ent.bind("<Return>", lambda *_: self._redraw_canvas())
            ent.bind("<FocusOut>", lambda *_: self._redraw_canvas())
            ttk.Button(
                box, text="Pick", width=4,
                command=lambda v=var, dh=default_hex: self._pick_screen_color(v, dh),
            ).pack(side="left", padx=(2, 0))
            ttk.Button(
                box, text="Auto", width=4,
                command=lambda v=var: (v.set(""), self._redraw_canvas()),
            ).pack(side="left", padx=(2, 0))

        add_color_row(0, "App Bg:", self.screen_bg_var, "#000000")
        add_color_row(1, "Taskbar Bg:", self.taskbar_bg_var, "#323232")
        add_color_row(2, "Title Color:", self.title_fg_var, "#ffffff")

        ttk.Label(parent, text="Taskbar H:").grid(row=3, column=0, sticky="w", padx=6, pady=4)
        th_ent = ttk.Entry(parent, textvariable=self.taskbar_h_var, width=10)
        th_ent.grid(row=3, column=1, sticky="ew", padx=6, pady=4)
        th_ent.bind("<Return>", lambda *_: self._redraw_canvas())
        th_ent.bind("<FocusOut>", lambda *_: self._redraw_canvas())

        ttk.Label(parent, text="Screen Title:").grid(row=4, column=0, sticky="w", padx=6, pady=4)
        t_ent = ttk.Entry(parent, textvariable=self.screen_title_var, width=16)
        t_ent.grid(row=4, column=1, sticky="ew", padx=6, pady=4)
        t_ent.bind("<Return>", lambda *_: self._redraw_canvas())
        t_ent.bind("<FocusOut>", lambda *_: self._redraw_canvas())

        ttk.Label(parent, text="Theme:").grid(row=5, column=0, sticky="w", padx=6, pady=4)
        th_cb = ttk.Combobox(parent, textvariable=self.theme_var, values=["dark", "light"], state="readonly", width=12)
        th_cb.grid(row=5, column=1, sticky="ew", padx=6, pady=4)
        th_cb.bind("<<ComboboxSelected>>", lambda *_: self._redraw_canvas())

        ttk.Label(parent, text="Orientation:").grid(row=6, column=0, sticky="w", padx=6, pady=4)
        or_cb = ttk.Combobox(parent, textvariable=self.orientation_var, values=["Landscape (480x320)", "Portrait (320x480)"], state="readonly", width=16)
        or_cb.grid(row=6, column=1, sticky="ew", padx=6, pady=4)
        or_cb.bind("<<ComboboxSelected>>", lambda *_: self._on_orientation_change())

        ttk.Checkbutton(parent, text="Show Exit (X) Button", variable=self.exit_btn_var, command=self._redraw_canvas).grid(
            row=7, column=0, columnspan=2, sticky="w", padx=6, pady=3
        )

        ttk.Label(parent, text="Author:").grid(row=8, column=0, sticky="w", padx=6, pady=4)
        ttk.Entry(parent, textvariable=self.app_author_var, width=16).grid(row=8, column=1, sticky="ew", padx=6, pady=4)

        ttk.Label(parent, text="Version:").grid(row=9, column=0, sticky="w", padx=6, pady=4)
        ttk.Entry(parent, textvariable=self.app_version_var, width=16).grid(row=9, column=1, sticky="ew", padx=6, pady=4)

        ttk.Button(parent, text="Apply Screen", command=self._redraw_canvas).grid(
            row=10, column=0, columnspan=2, sticky="ew", padx=6, pady=8
        )

    def _pick_screen_color(self, var: tk.StringVar, default_hex: str):
        _, hex_col = colorchooser.askcolor(color=var.get() or default_hex, parent=self)
        if hex_col:
            var.set(hex_col)
            self._redraw_canvas()

    def _taskbar_height(self) -> int:
        try:
            return max(20, min(60, int(self.taskbar_h_var.get())))
        except ValueError:
            return TASKBAR_H

    # ── Tab 2: Generated Code Preview ─────────────────────────────────────
    def _build_code_tab(self):
        self.code_tab.rowconfigure(1, weight=1)
        self.code_tab.columnconfigure(0, weight=1)

        top = ttk.Frame(self.code_tab)
        top.grid(row=0, column=0, sticky="ew", padx=6, pady=4)
        ttk.Label(
            top,
            text="Live preview of generated MicroPython code (Graphics.py + zeno.ui)",
        ).pack(side="left")
        ttk.Button(top, text="Refresh", command=self._refresh_code_preview).pack(side="right", padx=2)

        t = IDE_THEMES[get_ide_theme()]
        self.code_preview = tk.Text(
            self.code_tab, bg=t["editor_bg"], fg=t["editor_fg"],
            insertbackground=t["cursor"], font=("Consolas", 10), wrap="none",
        )
        self.code_preview.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.code_preview.bind("<Control-a>", lambda e: (self.code_preview.tag_add("sel", "1.0", "end-1c"), "break")[1])
        self.code_preview.bind("<Control-A>", lambda e: (self.code_preview.tag_add("sel", "1.0", "end-1c"), "break")[1])
        sb = ttk.Scrollbar(self.code_tab, command=self.code_preview.yview)
        sb.grid(row=1, column=1, sticky="ns")
        self.code_preview.configure(yscrollcommand=sb.set)

    # ── Widget Management & Undo/Redo ─────────────────────────────────────
    def _screen_dims(self) -> tuple[int, int]:
        if "Portrait" in self.orientation_var.get():
            return 320, 480
        return SCREEN_W, SCREEN_H

    def _schedule_holder_resize(self, event=None):
        if self._resize_after_id is not None:
            self.after_cancel(self._resize_after_id)
        self._resize_after_id = self.after(120, self._on_holder_resize)

    def _on_holder_resize(self, event=None):
        self._resize_after_id = None
        if not self.winfo_exists():
            return
        w = self._canvas_holder.winfo_width()
        h = self._canvas_holder.winfo_height()
        if w < 120 or h < 120:
            return
        sw, sh = self._screen_dims()
        avail_w = max(200, w - 20)
        avail_h = max(160, h - 20)
        new_scale = round(max(1.0, min(avail_w / sw, avail_h / sh)), 2)
        if abs(new_scale - self._scale) > 0.05:
            self._scale = new_scale
            self.canvas.configure(width=int(sw * self._scale), height=int(sh * self._scale))
            self._redraw_canvas()

    def _on_orientation_change(self):
        sw, sh = self._screen_dims()
        w = self._canvas_holder.winfo_width()
        h = self._canvas_holder.winfo_height()
        if w > 100 and h > 100:
            self._scale = max(1.0, min((w - 16) / sw, (h - 16) / sh))
        self.canvas.configure(width=int(sw * self._scale), height=int(sh * self._scale))
        self._redraw_canvas()

    def _snapshot(self) -> list[dict]:
        return [asdict(w) for w in self.widgets]

    def _push_undo(self):
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore_snapshot(self, snap: list[dict]):
        self.widgets = [StudioWidget(**d) for d in snap]
        self.selected = self.widgets[-1] if self.widgets else None
        self._populate_inspector()
        self._sync_blocks_palette()
        self._redraw_canvas()

    def _undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(self._snapshot())
        self._restore_snapshot(self._undo_stack.pop())

    def _redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(self._snapshot())
        self._restore_snapshot(self._redo_stack.pop())

    def _duplicate_selected(self):
        if not self.selected:
            return
        self._push_undo()
        sw, sh = self._screen_dims()
        orig = self.selected
        idx = self._counter_by_type.get(orig.type, 0) + 1
        self._counter_by_type[orig.type] = idx
        dup = StudioWidget(
            type=orig.type,
            name=f"{orig.type.lower()}_{idx}",
            x=min(sw - orig.w, orig.x + 10),
            y=min(sh - orig.h, orig.y + 10),
            w=orig.w,
            h=orig.h,
            label=orig.label,
            color=orig.color,
            action_type=orig.action_type,
            action_arg=orig.action_arg,
            extra=dict(orig.extra),
        )
        self.widgets.append(dup)
        self._select_widget(dup)
        self._sync_blocks_palette()
        self._redraw_canvas()

    def _center_selected(self, horiz: bool = False, vert: bool = False):
        if not self.selected:
            return
        self._push_undo()
        sw, sh = self._screen_dims()
        if horiz:
            self.selected.x = max(0, (sw - self.selected.w) // 2)
        if vert:
            self.selected.y = max(TASKBAR_H, TASKBAR_H + (sh - TASKBAR_H - self.selected.h) // 2)
        self._populate_inspector()
        self._redraw_canvas()

    def _nudge(self, dx: int, dy: int):
        if not self.selected:
            return
        sw, sh = self._screen_dims()
        self.selected.x = max(0, min(sw - self.selected.w, self.selected.x + dx))
        self.selected.y = max(0, min(sh - self.selected.h, self.selected.y + dy))
        self._populate_inspector()
        self._redraw_canvas()

    def _add_widget(self, wtype: str):
        self._push_undo()
        sw, sh = self._screen_dims()
        spec = WIDGET_DEFAULTS[wtype]
        idx = self._counter_by_type.get(wtype, 0) + 1
        self._counter_by_type[wtype] = idx

        offset = ((len(self.widgets) * 14) % 120)
        x = 20 + offset
        y = TASKBAR_H + 15 + (offset // 2)
        if self.snap_grid_var.get():
            x = (x // GRID_SIZE) * GRID_SIZE
            y = (y // GRID_SIZE) * GRID_SIZE

        name = f"{wtype.lower()}_{idx}"
        label = spec["label"] if wtype not in ("Button", "Label", "Checkbox") else f"{spec['label']} {idx}"
        if wtype == "Keyboard":
            x = 8
            w_dim = max(120, sw - 16)
            h_dim = min(spec["h"], max(80, sh - 60))
            y = max(TASKBAR_H + 4, sh - h_dim - 8)
            w = StudioWidget(
                type=wtype,
                name=name,
                x=x,
                y=y,
                w=w_dim,
                h=h_dim,
                label=label,
                color=spec["color"],
                extra=dict(spec["extra"]),
            )
        else:
            w = StudioWidget(
                type=wtype,
                name=name,
                x=min(x, sw - spec["w"]),
                y=min(y, sh - spec["h"]),
                w=spec["w"],
                h=spec["h"],
                label=label,
                color=spec["color"],
                extra=dict(spec["extra"]),
            )
        self.widgets.append(w)
        self._select_widget(w)
        self._sync_blocks_palette()
        self._redraw_canvas()

    def _delete_selected(self):
        if not self.selected:
            return
        self._push_undo()
        if self.selected in self.widgets:
            self.widgets.remove(self.selected)
        self.selected = self.widgets[-1] if self.widgets else None
        self._populate_inspector()
        self._refresh_elements_tree()
        self._sync_blocks_palette()
        self._redraw_canvas()

    def _clear_all(self):
        if self.widgets and not messagebox.askyesno("Clear UI Studio", "Remove all widgets on this screen?"):
            return
        if self.widgets:
            self._push_undo()
        self.widgets.clear()
        self.selected = None
        self._counter_by_type.clear()
        self.block_workspace.clear()
        self._populate_inspector()
        self._refresh_elements_tree()
        self._redraw_canvas()
        self._refresh_code_preview()

    def new_app(self, ask_confirm: bool = False, replace_current: bool = False):
        """Open a fresh default Zeno OS application tab in UI Studio (Ctrl+N)."""
        from core.app_builder import DEFAULT_PERMISSIONS, generate_default_logo_bmp
        if not replace_current:
            self._save_current_session()
            self._session_seq += 1
            sid = f"app_{self._session_seq}"
            existing_names = {s.app_name for s in self._sessions.values()}
            base_name = "MyZenoApp"
            app_name = base_name
            n = 2
            while app_name in existing_names:
                app_name = f"{base_name}_{n}"
                n += 1
            self._sessions[sid] = _StudioAppSession(
                session_id=sid,
                app_name=app_name,
                permissions=DEFAULT_PERMISSIONS,
                logo_filename="logo.bmp",
                logo_bytes=generate_default_logo_bmp(app_name),
            )
            self._load_app_session(sid)
            self.app_project.notify("new_app")
            return

        has_content = bool(
            len(self.screens) > 1
            or any(s.widgets for s in self.screens.values())
            or self._scripter_mode
        )
        if ask_confirm and has_content:
            if not messagebox.askyesno(
                "New Application",
                "Start a new default application in UI Studio?\n\nUnsaved UI changes will be replaced.",
                parent=self,
            ):
                return

        self._set_scripter_mode(False)
        self._syncing_project = True
        try:
            self.app_name_var.set("MyZenoApp")
            self.app_author_var.set("ZenoDev")
            self.app_version_var.set("1.0.0")
            self.logo_filename = "logo.bmp"
            self.logo_bmp_bytes = generate_default_logo_bmp("MyZenoApp")
            self.app_project.app_name = "MyZenoApp"
            self.app_project.author = "ZenoDev"
            self.app_project.version = "1.0.0"
            self.app_project.permissions = DEFAULT_PERMISSIONS
            self.app_project.logo_filename = "logo.bmp"
            self.app_project.logo_bytes = self.logo_bmp_bytes

            self.screens = {"Screen1": StudioScreen(name="Screen1", title="Screen 1")}
            self.current_screen_name = "Screen1"
            self.screen_var.set("Screen1")
            self.screen_combo["values"] = ["Screen1"]
            self._load_screen_meta(self.screens["Screen1"])
            self.selected = None
            self._counter_by_type.clear()
            self._undo_stack.clear()
            self._redo_stack.clear()
            if hasattr(self, "_app_switch_var"):
                self._app_switch_var.set("")
            self._populate_inspector()
            self._refresh_elements_tree()
            self._sync_blocks_palette()
            self._on_orientation_change()
            self._refresh_project_explorer()
            self._refresh_code_preview()
        finally:
            self._syncing_project = False
        self._save_current_session()
        self._render_app_tabs()
        self._save_current_session()
        self._render_app_tabs()
        self.app_project.notify("new_app")
        self._sync_to_project()

    # ── Screen Management & Startup Greeting ──────────────────────────────
    def show_startup_dialog(self):
        """Greet the user on IDE launch to name the app and start with Screen1."""
        win = tk.Toplevel(self)
        win.title("Welcome to Zeno UI Studio")
        win.geometry("400x210")
        win.resizable(False, False)
        win.transient(self.winfo_toplevel())
        win.grab_set()

        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)

        ttk.Label(
            frm,
            text="Start by opening a new screen for your Zeno OS app:",
            font=("Segoe UI", 10, "bold"),
            wraplength=360,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))

        app_var = tk.StringVar(value=self.app_name_var.get() or "MyZenoApp")
        scr_var = tk.StringVar(value="Screen1")

        ttk.Label(frm, text="Application Name:").grid(row=1, column=0, sticky="w", pady=5)
        app_ent = ttk.Entry(frm, textvariable=app_var, width=26)
        app_ent.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=5)
        app_ent.focus_set()
        app_ent.select_range(0, "end")

        ttk.Label(frm, text="Main Screen:").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(frm, textvariable=scr_var, width=26).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=5)

        def start():
            app_name = _safe_ident(app_var.get(), "MyZenoApp")
            scr_name = _safe_ident(scr_var.get(), "Screen1")
            self.app_name_var.set(app_name)
            if scr_name != self.current_screen_name:
                old = self.screens.pop(self.current_screen_name)
                old.name = scr_name
                old.title = scr_name
                self.screens[scr_name] = old
                self.current_screen_name = scr_name
                self.screen_combo["values"] = list(self.screens.keys())
                self.screen_var.set(scr_name)
                self.screen_title_var.set(scr_name)
            self._refresh_elements_tree()
            self._redraw_canvas()
            win.destroy()

        app_ent.bind("<Return>", lambda *_: start())

        btns = ttk.Frame(frm)
        btns.grid(row=3, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Skip", command=win.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Open Screen", command=start).pack(side="right")

    def _save_current_screen_meta(self):
        scr = self.screens[self.current_screen_name]
        scr.title = self.screen_title_var.get()
        scr.theme = self.theme_var.get()
        scr.screen_bg = self.screen_bg_var.get()
        scr.taskbar_bg = self.taskbar_bg_var.get()
        scr.title_fg = self.title_fg_var.get()
        scr.taskbar_h = self._taskbar_height()
        scr.orientation = self.orientation_var.get()
        scr.exit_btn = self.exit_btn_var.get()

    def _load_screen_meta(self, scr: StudioScreen):
        self.screen_title_var.set(scr.title or scr.name)
        self.theme_var.set(scr.theme)
        self.screen_bg_var.set(scr.screen_bg)
        self.taskbar_bg_var.set(scr.taskbar_bg)
        self.title_fg_var.set(scr.title_fg)
        self.taskbar_h_var.set(str(scr.taskbar_h))
        self.orientation_var.set(scr.orientation)
        self.exit_btn_var.set(scr.exit_btn)

    def _on_screen_selected(self, event=None):
        target = self.screen_var.get()
        if target in self.screens and target != self.current_screen_name:
            self._switch_screen(target)

    def _switch_screen(self, name: str):
        self._save_current_screen_meta()
        self.current_screen_name = name
        self.screen_var.set(name)
        self._load_screen_meta(self.screens[name])
        self.selected = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._populate_inspector()
        self._refresh_elements_tree()
        self._sync_blocks_palette()
        self._on_orientation_change()

    def _new_screen(self):
        from tkinter import simpledialog
        n = len(self.screens) + 1
        default_name = f"Screen{n}"
        while default_name in self.screens:
            n += 1
            default_name = f"Screen{n}"
        name = simpledialog.askstring("New Screen", "Screen name:", initialvalue=default_name, parent=self)
        if not name:
            return
        name = _safe_ident(name, default_name)
        if name in self.screens:
            messagebox.showwarning("New Screen", f"Screen '{name}' already exists.")
            return
        self.screens[name] = StudioScreen(name=name, title=name)
        self.screen_combo["values"] = list(self.screens.keys())
        self._switch_screen(name)

    def _delete_screen(self):
        if len(self.screens) <= 1:
            messagebox.showinfo("Delete Screen", "At least one main screen must remain.")
            return
        name = self.current_screen_name
        if not messagebox.askyesno("Delete Screen", f"Delete screen '{name}' and all its components?"):
            return
        del self.screens[name]
        self.screen_combo["values"] = list(self.screens.keys())
        next_name = next(iter(self.screens))
        self.current_screen_name = next_name
        self.screen_var.set(next_name)
        self._load_screen_meta(self.screens[next_name])
        self.selected = None
        self._populate_inspector()
        self._refresh_elements_tree()
        self._sync_blocks_palette()
        self._on_orientation_change()

    # ── App Project Explorer & Bidirectional Sync ─────────────────────────
    def _refresh_project_explorer(self):
        if not hasattr(self, "_proj_tree"):
            return
        app_name = _safe_ident(self.app_name_var.get() or "MyZenoApp", "MyZenoApp")
        logo_fn = self.logo_filename or "logo.bmp"
        self._proj_tree.delete(*self._proj_tree.get_children())
        self._proj_item_kind.clear()
        t_ide = IDE_THEMES[get_ide_theme()]
        self._proj_tree.tag_configure("active_app", foreground=t_ide["accent"], font=("Segoe UI", 9, "bold"))
        self._proj_tree.tag_configure("sep_row", foreground=t_ide["muted"])

        root_id = self._proj_tree.insert("", "end", text=f"● 📦 {app_name}/", open=True, tags=("active_app",))
        py_id = self._proj_tree.insert(root_id, "end", text=f"🐍 {app_name}.py")
        meta_id = self._proj_tree.insert(root_id, "end", text="📄 metadata.txt")
        logo_id = self._proj_tree.insert(root_id, "end", text=f"🖼 {logo_fn}")
        scr_dir = self._proj_tree.insert(root_id, "end", text="📱 screens/", open=True)
        self._proj_item_kind[py_id] = ("script", f"{app_name}.py")
        self._proj_item_kind[meta_id] = ("metadata", "metadata.txt")
        self._proj_item_kind[logo_id] = ("logo", logo_fn)
        for sname in self.screens:
            sid = self._proj_tree.insert(scr_dir, "end", text=f"  {sname}")
            self._proj_item_kind[sid] = ("screen", sname)

        # List other opened/device apps below a separator for quick switching
        if self.apps_provider:
            others = [
                (lbl, dkey) for lbl, dkey in self.apps_provider()
                if dkey not in ("__sep__", "__current__") and not lbl.startswith("● ")
            ]
            if others:
                self._proj_tree.insert("", "end", text="────────────────", tags=("sep_row",))
                other_root = self._proj_tree.insert("", "end", text="📂 Switch App", open=True, tags=("sep_row",))
                for lbl, dkey in others:
                    oid = self._proj_tree.insert(other_root, "end", text=lbl.strip())
                    self._proj_item_kind[oid] = ("switch_app", dkey)

        # Update App Info & Logo thumbnail
        if hasattr(self, "_app_switch_var"):
            self._app_switch_var.set(f"● {app_name}")
        if hasattr(self, "_info_app_lbl"):
            self._info_app_lbl.configure(text=app_name)
        if hasattr(self, "_info_meta_lbl"):
            self._info_meta_lbl.configure(text=f"{logo_fn} | {self.app_project.permissions}")
        if hasattr(self, "_info_counts_lbl"):
            total_w = sum(len(s.widgets) for s in self.screens.values())
            self._info_counts_lbl.configure(text=f"{len(self.screens)} scr | {total_w} wgt")
        if hasattr(self, "_proj_logo_canvas") and self.logo_bmp_bytes:
            try:
                from PIL import Image, ImageTk
                img = Image.open(io.BytesIO(self.logo_bmp_bytes)).convert("RGBA").resize((50, 50), Image.NEAREST)
                self._proj_logo_tk = ImageTk.PhotoImage(img)
                self._proj_logo_canvas.delete("all")
                self._proj_logo_canvas.create_image(2, 2, anchor="nw", image=self._proj_logo_tk)
            except Exception:
                pass

    def _on_proj_tree_double_click(self, event=None):
        sel = self._proj_tree.selection()
        if not sel:
            return
        kind, arg = self._proj_item_kind.get(sel[0], ("", ""))
        if kind:
            self._open_proj_item(kind, arg)

    def _open_proj_item(self, kind: str, arg: str):
        if kind == "logo":
            self._open_logo_editor()
        elif kind == "switch_app" and arg and self.on_switch_app:
            self.on_switch_app(arg)
        elif kind == "screen" and arg in self.screens:
            self._switch_screen(arg)
        elif kind in ("script", "metadata"):
            self._sync_to_project()
            if self.on_open_project_file:
                self.on_open_project_file(kind)

    def _sync_to_project(self):
        if getattr(self, "_syncing_project", False):
            return
        self._syncing_project = True
        try:
            self.app_project.app_name = self.app_name_var.get().strip() or "MyZenoApp"
            self.app_project.author = self.app_author_var.get().strip() or "ZenoDev"
            self.app_project.version = self.app_version_var.get().strip() or "1.0.0"
            if self.logo_bmp_bytes:
                self.app_project.logo_bytes = self.logo_bmp_bytes
            self.app_project.logo_filename = self.logo_filename or "logo.bmp"
            if not self._scripter_mode and not self._has_external_script_edits():
                gen = self.generate_code()
                self._last_generated_code = gen
                self.app_project.script_code = gen
            elif not self.app_project.script_code.strip():
                gen = self.generate_code()
                self._last_generated_code = gen
                self.app_project.script_code = gen
            self.app_project.notify("studio")
            self._refresh_project_explorer()
            self._refresh_code_preview()
            if hasattr(self, "_sessions") and self._active_session_id in self._sessions:
                self._sessions[self._active_session_id].app_name = self.app_project.app_name
                self._render_app_tabs()
        finally:
            self._syncing_project = False

    def refresh_from_project(self):
        """Pull metadata/logo updates made in Python Scripter into UI Studio."""
        if getattr(self, "_syncing_project", False):
            return
        self._syncing_project = True
        try:
            self.app_name_var.set(self.app_project.app_name)
            self.app_author_var.set(self.app_project.author)
            self.app_version_var.set(self.app_project.version)
            self.logo_bmp_bytes = self.app_project.logo_bytes
            self.logo_filename = self.app_project.logo_filename
            self._refresh_project_explorer()
            self._refresh_code_preview()
        finally:
            self._syncing_project = False

    def sync_from_project_script(self):
        """Parse the active <AppName>.py from app_project back into UI Studio screens/widgets."""
        code = self.app_project.script_code
        if not code.strip():
            messagebox.showinfo("Sync from Script", "No script code in the active project yet.", parent=self)
            return
        parsed = parse_graphics_script(code)
        if not parsed:
            messagebox.showwarning(
                "Sync from Script",
                "Could not parse Graphics.py widgets from the script (check Python syntax).",
                parent=self,
            )
            return
        target_name = self.app_project.app_name or parsed.get("app_name") or "App"
        active_sess = self._sessions.get(self._active_session_id)
        existing_sid = next(
            (sid for sid, s in self._sessions.items() if s.app_name == target_name and s.scripter_mode),
            None,
        )
        if existing_sid and existing_sid != self._active_session_id:
            self._save_current_session(sync_scripter_code=False)
            self._active_session_id = existing_sid
        elif not existing_sid and (
            len(self.screens) > 1
            or any(s.widgets for s in self.screens.values())
            or (self._scripter_mode and active_sess and active_sess.app_name != target_name)
        ):
            self._save_current_session(sync_scripter_code=False)
            self._session_seq += 1
            sid = f"app_{self._session_seq}"
            self._sessions[sid] = _StudioAppSession(session_id=sid, app_name=target_name, scripter_mode=True)
            self._active_session_id = sid
        elif active_sess is not None:
            active_sess.app_name = target_name
            active_sess.scripter_mode = True

        self._syncing_project = True
        try:
            self._set_scripter_mode(True)
            self.logo_bmp_bytes = self.app_project.logo_bytes
            self.logo_filename = self.app_project.logo_filename
            if self.app_project.app_name and self.app_project.app_name != "MyZenoApp":
                self.app_name_var.set(self.app_project.app_name)
            elif parsed.get("app_name"):
                self.app_name_var.set(parsed["app_name"])
            if self.app_project.author and self.app_project.author != "ZenoDev":
                self.app_author_var.set(self.app_project.author)
            elif parsed.get("app_author"):
                self.app_author_var.set(parsed["app_author"])
            if self.app_project.version and self.app_project.version != "1.0.0":
                self.app_version_var.set(self.app_project.version)
            elif parsed.get("app_version"):
                self.app_version_var.set(parsed["app_version"])
            self.screens = {}
            self._undo_stack = []
            self._redo_stack = []
            self._counter_by_type = {}
            for sdata in parsed["screens"]:
                widgets = [StudioWidget(**wd) for wd in sdata.get("widgets", [])]
                sname = sdata["name"]
                self.screens[sname] = StudioScreen(
                    name=sname,
                    title=sdata.get("title", sname),
                    theme=sdata.get("theme", "dark"),
                    screen_bg=sdata.get("screen_bg", ""),
                    taskbar_bg=sdata.get("taskbar_bg", ""),
                    title_fg=sdata.get("title_fg", ""),
                    taskbar_h=int(sdata.get("taskbar_h", TASKBAR_H)),
                    orientation=sdata.get("orientation", "Landscape (480x320)"),
                    exit_btn=bool(sdata.get("exit_btn", True)),
                    widgets=widgets,
                )
            first = next(iter(self.screens))
            self.screen_combo["values"] = list(self.screens.keys())
            self.current_screen_name = first
            self.screen_var.set(first)
            self._load_screen_meta(self.screens[first])
            self.selected = None
            self._populate_inspector()
            self._refresh_elements_tree()
            self._sync_blocks_palette()
            self._on_orientation_change()
            self._refresh_project_explorer()
            self._refresh_code_preview()
        finally:
            self._syncing_project = False
        self._save_current_session()
        self._render_app_tabs()

    # ── UI Elements Tree ──────────────────────────────────────────────────
    def _refresh_elements_tree(self):
        if not hasattr(self, "elements_tree"):
            return
        self.elements_tree.delete(*self.elements_tree.get_children())
        self._tree_widget_map.clear()
        root_id = self.elements_tree.insert("", "end", text=f"📱 {self.current_screen_name}", open=True)
        selected_iid = None
        for w in self.widgets:
            iid = self.elements_tree.insert(
                root_id, "end",
                text=f"[{w.type}] {w.name} ({w.x},{w.y})",
            )
            self._tree_widget_map[iid] = w
            if w is self.selected:
                selected_iid = iid
        if selected_iid:
            self.elements_tree.selection_set(selected_iid)
        self._refresh_elements_overview()
        self._sync_to_project()

    @staticmethod
    def _widget_overview_summary(w: StudioWidget) -> str:
        ex = w.extra or {}
        parts = [f"({w.x}, {w.y}) {w.w}×{w.h}"]
        if w.type in ("Button", "Label", "Checkbox") and w.label:
            parts.append(f"text={w.label!r}")
        elif w.type == "Toggle":
            parts.append(f"on={bool(ex.get('value', False))}")
        elif w.type in ("Slider", "ProgressBar"):
            parts.append(f"val={ex.get('value', 50)} [{ex.get('min_val', 0)}..{ex.get('max_val', 100)}]")
        elif w.type == "List":
            parts.append(f"{len(_parse_items(ex.get('items', '')))} items")
        elif w.type == "Dropdown":
            parts.append(f"{len(_parse_items(ex.get('options', '')))} opts")
        elif w.type == "Tabs":
            parts.append(f"{len(_parse_items(ex.get('tabs', '')))} tabs")
        elif w.type == "Chart":
            parts.append(f"{ex.get('mode', 'line')} ({len(_parse_numbers(ex.get('data', '')))} pts)")
        elif w.type == "Keyboard":
            parts.append(f"auto_show={bool(ex.get('auto_show', True))}")
        if w.color:
            parts.append(f"color={w.color}")
        if w.action_type and w.action_type != "None":
            arg = f"({w.action_arg})" if w.action_arg else ""
            parts.append(f"action={w.action_type}{arg}")
        return " | ".join(parts)

    def _refresh_elements_overview(self):
        if not hasattr(self, "_ov_inner"):
            return
        t = IDE_THEMES[get_ide_theme()]
        self._ov_canvas.configure(bg=t["panel"])
        if hasattr(self, "_insp_canvas"):
            self._insp_canvas.configure(bg=t["panel"])
        for ch in self._ov_inner.winfo_children():
            ch.destroy()
        if not self.widgets:
            ttk.Label(
                self._ov_inner,
                text="No widgets placed yet.\nClick a widget on the left to add.",
                style="Muted.TLabel",
                justify="center",
            ).pack(fill="x", padx=6, pady=18)
            return

        for w in self.widgets:
            is_sel = w is self.selected
            card_bg = t["select_bg"] if is_sel else t["surface"]
            card_border = t["accent"] if is_sel else t["border"]
            title_fg = t["select_fg"] if is_sel else t["fg"]
            prop_fg = t["select_fg"] if is_sel else t["muted"]
            edit_fg = t["select_fg"] if is_sel else t["accent"]

            card = tk.Frame(
                self._ov_inner,
                bg=card_bg,
                highlightthickness=1,
                highlightbackground=card_border,
                padx=6,
                pady=4,
            )
            card.pack(fill="x", pady=2, padx=2)

            top = tk.Frame(card, bg=card_bg)
            top.pack(fill="x")
            title_lbl = tk.Label(
                top,
                text=f"[{w.type}] {w.name}",
                bg=card_bg,
                fg=title_fg,
                font=("Segoe UI", 8, "bold"),
                anchor="w",
            )
            title_lbl.pack(side="left", fill="x", expand=True)

            del_btn = tk.Label(
                top, text="✕", bg=card_bg, fg=prop_fg,
                font=("Segoe UI", 8, "bold"), cursor="hand2", padx=4,
            )
            del_btn.pack(side="right")
            del_btn.bind("<Button-1>", lambda _e, ww=w: self._delete_widget_item(ww))

            edit_btn = tk.Label(
                top, text="Edit", bg=card_bg, fg=edit_fg,
                font=("Segoe UI", 8, "underline"), cursor="hand2", padx=4,
            )
            edit_btn.pack(side="right")
            edit_btn.bind("<Button-1>", lambda _e, ww=w: (self._select_widget(ww), self._redraw_canvas(), self._open_widget_popup(ww)))

            prop_lbl = tk.Label(
                card,
                text=self._widget_overview_summary(w),
                bg=card_bg,
                fg=prop_fg,
                font=("Segoe UI", 8),
                anchor="w",
                justify="left",
                wraplength=260,
            )
            prop_lbl.pack(fill="x", pady=(1, 0))

            for wg in (card, top, title_lbl, prop_lbl):
                wg.bind("<Button-1>", lambda _e, ww=w: (self._select_widget(ww), self._redraw_canvas()))
                wg.bind("<Double-Button-1>", lambda _e, ww=w: (self._select_widget(ww), self._redraw_canvas(), self._open_widget_popup(ww)))

    def _delete_widget_item(self, w: StudioWidget):
        if w in self.widgets:
            self._push_undo()
            self.widgets.remove(w)
            if self.selected is w:
                self.selected = self.widgets[-1] if self.widgets else None
            self._populate_inspector()
            self._refresh_elements_tree()
            self._sync_blocks_palette()
            self._redraw_canvas()

    def _on_tree_select(self, event=None):
        sel = self.elements_tree.selection()
        if not sel:
            return
        w = self._tree_widget_map.get(sel[0])
        if w is not None and w is not self.selected:
            self.selected = w
            self._populate_inspector()
            self._redraw_canvas()

    def _on_tree_double_click(self, event=None):
        sel = self.elements_tree.selection()
        if not sel:
            return
        w = self._tree_widget_map.get(sel[0])
        if w is not None:
            self._select_widget(w)
            self._redraw_canvas()
            self._open_widget_popup(w)

    def _select_widget(self, w: Optional[StudioWidget]):
        self.selected = w
        self._populate_inspector()
        self._refresh_elements_tree()

    def _populate_inspector(self):
        self._insp_bindings = self._build_prop_form(
            self._insp_form_frame, self.selected, on_change=self._apply_properties
        )

    def _build_prop_form(
        self,
        parent: ttk.Frame,
        w: Optional[StudioWidget],
        on_change: Optional[Callable[[], None]] = None,
    ) -> dict:
        """Build a widget-specific property form (no generic one-size-fits-all fields)."""
        for child in parent.winfo_children():
            child.destroy()

        bindings: dict[tuple[str, str], tuple[tk.Variable, str]] = {}
        if w is None:
            ttk.Label(parent, text="Select a widget on the canvas\n(or double-tap to edit).").grid(
                row=0, column=0, columnspan=2, sticky="w", padx=6, pady=12
            )
            return bindings

        specs = _widget_prop_specs(w.type)
        for r, (source, key, label, ftype, default) in enumerate(specs):
            val = getattr(w, key, default) if source == "attr" else w.extra.get(key, default)

            if ftype == "bool":
                var = tk.BooleanVar(value=bool(val))
                bindings[(source, key)] = (var, ftype)
                ttk.Checkbutton(
                    parent, text=label, variable=var,
                    command=on_change if on_change else None,
                ).grid(row=r, column=0, columnspan=2, sticky="w", padx=6, pady=3)
                continue

            ttk.Label(parent, text=f"{label}:").grid(row=r, column=0, sticky="w", padx=6, pady=3)

            if ftype == "action":
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                cb = ttk.Combobox(
                    parent, textvariable=var,
                    values=["None", "Print", "Callback", "Blocks Function"], state="readonly", width=16,
                )
                cb.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                if on_change:
                    cb.bind("<<ComboboxSelected>>", lambda *_: on_change())
            elif ftype.startswith("choice:"):
                choices = ftype.split(":", 1)[1].split(",")
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                cb = ttk.Combobox(parent, textvariable=var, values=choices, state="readonly", width=14)
                cb.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                if on_change:
                    cb.bind("<<ComboboxSelected>>", lambda *_: on_change())
            elif ftype == "list":
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                box = ttk.Frame(parent)
                box.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                ent = ttk.Entry(box, textvariable=var, width=11)
                ent.pack(side="left", fill="x", expand=True)
                if on_change:
                    ent.bind("<Return>", lambda *_: on_change())
                    ent.bind("<FocusOut>", lambda *_: on_change())
                ttk.Button(
                    box, text="Edit...", width=6,
                    command=lambda lbl=label, v=var, cb=on_change, p=parent: self._edit_multiline_extra(lbl, v, cb, p),
                ).pack(side="left", padx=(2, 0))
            elif ftype == "color":
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                box = ttk.Frame(parent)
                box.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                ent = ttk.Entry(box, textvariable=var, width=7)
                ent.pack(side="left", fill="x", expand=True)
                if on_change:
                    ent.bind("<Return>", lambda *_: on_change())
                    ent.bind("<FocusOut>", lambda *_: on_change())
                ttk.Button(
                    box, text="Pick", width=4,
                    command=lambda v=var, cb=on_change, p=parent: self._pick_extra_color(v, cb, p),
                ).pack(side="left", padx=(2, 0))
                ttk.Button(
                    box, text="Auto", width=4,
                    command=lambda v=var, cb=on_change: (v.set(""), cb() if cb else None),
                ).pack(side="left", padx=(2, 0))
            elif key == "action_arg":
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                def _fn_list():
                    bp = self.blocks_provider() if self.blocks_provider else None
                    return bp.get_defined_functions() if bp and hasattr(bp, "get_defined_functions") else []
                cb = ttk.Combobox(parent, textvariable=var, values=_fn_list(), width=15,
                                  postcommand=lambda c=None: None)
                cb.configure(postcommand=lambda c=cb, fn=_fn_list: c.configure(values=fn()))
                cb.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                if on_change:
                    cb.bind("<<ComboboxSelected>>", lambda *_: on_change())
                    cb.bind("<Return>", lambda *_: on_change())
                    cb.bind("<FocusOut>", lambda *_: on_change())
            else:
                var = tk.StringVar(value=str(val))
                bindings[(source, key)] = (var, ftype)
                ent = ttk.Entry(parent, textvariable=var, width=16)
                ent.grid(row=r, column=1, sticky="ew", padx=6, pady=3)
                if on_change:
                    ent.bind("<Return>", lambda *_: on_change())
                    ent.bind("<FocusOut>", lambda *_: on_change())

        return bindings

    def _pick_extra_color(self, var: tk.StringVar, on_change=None, parent_widget=None):
        _, hex_col = colorchooser.askcolor(
            color=var.get() or "#0a84ff",
            parent=parent_widget or self,
        )
        if hex_col:
            var.set(hex_col)
            if on_change:
                on_change()

    def _edit_multiline_extra(self, label: str, var: tk.StringVar, on_change=None, parent_widget=None):
        dlg = tk.Toplevel(parent_widget or self)
        dlg.title(f"Edit {label}")
        dlg.geometry("340x320")
        dlg.transient((parent_widget or self).winfo_toplevel())
        dlg.grab_set()

        ttk.Label(dlg, text=f"Enter one item per line for {label}:", padding=(10, 8, 10, 4)).pack(anchor="w")
        txt = tk.Text(dlg, font=("Consolas", 10), wrap="word")
        txt.pack(fill="both", expand=True, padx=10, pady=4)
        items = _parse_items(var.get())
        txt.insert("1.0", "\n".join(items))
        txt.focus_set()

        btns = ttk.Frame(dlg, padding=(10, 6, 10, 10))
        btns.pack(fill="x")

        def save_and_close():
            lines = [ln.strip() for ln in txt.get("1.0", "end-1c").splitlines() if ln.strip()]
            var.set(", ".join(lines))
            dlg.destroy()
            if on_change:
                on_change()

        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="OK", style="Accent.TButton", command=save_and_close).pack(side="right")

    def _apply_prop_bindings(self, w: StudioWidget, bindings: dict):
        sw, sh = self._screen_dims()
        for (source, key), (var, ftype) in bindings.items():
            raw = var.get()
            if source == "attr":
                if key == "name":
                    w.name = _safe_ident(str(raw), w.type.lower())
                elif key in ("x", "y", "w", "h"):
                    try:
                        val = int(float(str(raw).strip()))
                        if key == "x":
                            w.x = max(0, min(sw - 10, val))
                        elif key == "y":
                            w.y = max(0, min(sh - 10, val))
                        elif key == "w":
                            w.w = max(10, min(sw, val))
                        elif key == "h":
                            w.h = max(4, min(sh, val))
                    except ValueError:
                        pass
                elif key == "action_type":
                    w.action_type = str(raw).strip() or "None"
                else:
                    setattr(w, key, str(raw).strip() if key == "color" else str(raw))
            else:
                if ftype == "bool":
                    w.extra[key] = bool(raw)
                elif ftype == "int":
                    try:
                        w.extra[key] = int(float(str(raw).strip()))
                    except ValueError:
                        pass
                else:
                    w.extra[key] = str(raw).strip()

    def _apply_properties(self):
        w = self.selected
        if not w or not self._insp_bindings:
            return
        self._apply_prop_bindings(w, self._insp_bindings)
        self._refresh_elements_tree()
        self._sync_blocks_palette()
        self._redraw_canvas()

    def _open_widget_popup(self, w: StudioWidget):
        """Open a modal popup showing the widget's current tailored properties."""
        t = IDE_THEMES[get_ide_theme()]
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.configure(bg=t["panel"])
        dlg.title(f"{w.type} Properties — {w.name}")
        dlg.transient(self.winfo_toplevel())

        header = ttk.Frame(dlg, padding=(12, 10, 12, 4))
        header.pack(fill="x", side="top")
        ttk.Label(
            header, text=f"{w.type}: {w.name}",
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left")

        btns = ttk.Frame(dlg, padding=(12, 8, 12, 12))
        btns.pack(fill="x", side="bottom")

        body = ttk.Frame(dlg, padding=(10, 6))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        popup_bindings = self._build_prop_form(body, w, on_change=None)

        def apply_only():
            self._apply_prop_bindings(w, popup_bindings)
            self._populate_inspector()
            self._refresh_elements_tree()
            self._sync_blocks_palette()
            self._redraw_canvas()

        def ok_close():
            apply_only()
            dlg.destroy()

        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="Apply", command=apply_only).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="OK", style="Accent.TButton", command=ok_close).pack(side="right")
        dlg.bind("<Return>", lambda *_: ok_close())
        dlg.bind("<Escape>", lambda *_: dlg.destroy())

        dlg.update_idletasks()
        req_w = max(380, dlg.winfo_reqwidth() + 16)
        req_h = dlg.winfo_reqheight() + 12
        top_win = self.winfo_toplevel()
        px = top_win.winfo_rootx() + max(20, (top_win.winfo_width() - req_w) // 2)
        py = top_win.winfo_rooty() + max(20, (top_win.winfo_height() - req_h) // 2)
        dlg.minsize(req_w, req_h)
        dlg.geometry(f"{req_w}x{req_h}+{px}+{py}")
        dlg.deiconify()
        dlg.wait_visibility()
        dlg.grab_set()
        dlg.focus_set()

    def _on_canvas_double_click(self, event):
        lx = int(round(event.x / self._scale))
        ly = int(round(event.y / self._scale))
        w, _mode = self._hit_test(lx, ly)
        self._drag_state = None
        if w is not None:
            self._select_widget(w)
            self._redraw_canvas()
            self._open_widget_popup(w)

    def _sync_blocks_palette(self):
        bp = self.blocks_provider() if self.blocks_provider else None
        if bp is not None:
            bp.sync_widgets(self.widgets)

    # ── Canvas Rendering & Drag/Resize ────────────────────────────────────
    def _s(self, val: float) -> float:
        return val * self._scale

    def _redraw_canvas(self):
        c = self.canvas
        c.delete("all")
        sw, sh = self._screen_dims()
        s = self._scale
        t = PREVIEW_THEMES.get(self.theme_var.get(), PREVIEW_THEMES["dark"])
        bg_col = self.screen_bg_var.get().strip() if _hex_to_rgb_tuple(self.screen_bg_var.get().strip()) else t["bg"]
        tb_col = self.taskbar_bg_var.get().strip() if _hex_to_rgb_tuple(self.taskbar_bg_var.get().strip()) else t["taskbar"]
        tt_col = self.title_fg_var.get().strip() if _hex_to_rgb_tuple(self.title_fg_var.get().strip()) else t["text"]
        tb_h = self._taskbar_height()
        c.configure(bg=bg_col)

        # Optional 10px alignment grid
        if self.snap_grid_var.get():
            grid_col = "#1c1c1e" if self.theme_var.get() == "dark" else "#e2e2e7"
            for gx in range(GRID_SIZE, sw, GRID_SIZE):
                c.create_line(gx * s, tb_h * s, gx * s, sh * s, fill=grid_col)
            for gy in range(tb_h + GRID_SIZE, sh, GRID_SIZE):
                c.create_line(0, gy * s, sw * s, gy * s, fill=grid_col)

        # UIWindow taskbar
        c.create_rectangle(0, 0, sw * s, tb_h * s, fill=tb_col, outline="")
        title = self.screen_title_var.get().strip() or self.app_name_var.get().strip() or "App"
        font_sz = max(9, int(9 * s))
        c.create_text((sw * s) / 2, (tb_h * s) / 2, text=title, fill=tt_col, font=("Consolas", font_sz, "bold"))
        if self.exit_btn_var.get():
            sz = max(16, tb_h - 5)
            ex = sw - sz - 2
            ey = (tb_h - sz) // 2
            c.create_rectangle(ex * s, ey * s, (ex + sz) * s, (ey + sz) * s, fill=t["danger"], outline="")
            c.create_text((ex + sz / 2) * s, (ey + sz / 2) * s, text="X", fill="#ffffff", font=("Consolas", font_sz, "bold"))

        # Widgets
        for w in self.widgets:
            self._draw_widget(w, t)

    def _draw_rounded_rect(self, x1: float, y1: float, x2: float, y2: float, r: float,
                           fill: str = "", outline: str = "", width: int = 1):
        c = self.canvas
        r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
        if r <= 0.5:
            c.create_rectangle(x1, y1, x2, y2, fill=fill, outline=outline, width=width)
            return
        pts = [
            x1 + r, y1, x1 + r, y1,
            x2 - r, y1, x2 - r, y1,
            x2, y1,
            x2, y1 + r, x2, y1 + r,
            x2, y2 - r, x2, y2 - r,
            x2, y2,
            x2 - r, y2, x2 - r, y2,
            x1 + r, y2, x1 + r, y2,
            x1, y2,
            x1, y2 - r, x1, y2 - r,
            x1, y1 + r, x1, y1 + r,
            x1, y1,
        ]
        c.create_polygon(pts, smooth=True, fill=fill, outline=outline, width=width)

    def _draw_widget(self, w: StudioWidget, t: dict):
        c = self.canvas
        s = self._scale
        x, y, ww, hh = w.x * s, w.y * s, w.w * s, w.h * s
        col = w.color if _hex_to_rgb_tuple(w.color) else None
        fs = max(8, int(8 * s))
        ex = w.extra or {}

        if w.type == "Button":
            fill = col or t["accent"]
            tcol = ex.get("text_color", "")
            fg = tcol if _hex_to_rgb_tuple(tcol) else "#ffffff"
            sc = max(1, int(ex.get("scale", 1) or 1))
            rad = max(0, int(ex.get("radius", 8) if ex.get("radius", 8) != "" else 8)) * s
            self._draw_rounded_rect(x, y, x + ww, y + hh, rad, fill=fill, outline=t["border"])
            c.create_text(x + ww / 2, y + hh / 2, text=w.label, fill=fg, font=("Consolas", fs * sc, "bold"))
        elif w.type == "Label":
            sc = max(1, int(ex.get("scale", 1) or 1))
            align = ex.get("align", "left")
            if align == "center":
                tx, anc = x + ww / 2, "center"
            elif align == "right":
                tx, anc = x + ww - 2 * s, "e"
            else:
                tx, anc = x + 2 * s, "w"
            c.create_text(tx, y + hh / 2, text=w.label, fill=col or t["text"], anchor=anc, font=("Consolas", fs * sc))
        elif w.type == "Toggle":
            val = bool(ex.get("value", False))
            fill = (col or t["success"]) if val else t["surface_alt"]
            self._draw_rounded_rect(x, y, x + ww, y + hh, min(ww, hh) / 2.0, fill=fill, outline=t["border"])
            r = min(ww, hh) / 2 - 2 * s
            kx = (x + ww - 4 * s - r) if val else (x + 4 * s + r)
            c.create_oval(kx - r, y + hh / 2 - r, kx + r, y + hh / 2 + r, fill="#ffffff", outline="")
        elif w.type == "Checkbox":
            val = bool(ex.get("value", False))
            bs = min(int(ex.get("size", 22) or 22) * s, hh)
            box_fill = (col or t["accent"]) if val else t["surface"]
            self._draw_rounded_rect(x, y, x + bs, y + bs, max(3 * s, bs / 5.0), fill=box_fill, outline=col or t["border"])
            if val:
                c.create_line(x + bs * 0.25, y + bs * 0.5, x + bs * 0.42, y + bs * 0.75,
                              x + bs * 0.78, y + bs * 0.25, fill="#ffffff", width=max(2, int(2 * s)))
            c.create_text(x + bs + 8 * s, y + hh / 2, text=w.label, fill=t["text"], anchor="w", font=("Consolas", fs))
        elif w.type == "Slider":
            mn = float(ex.get("min_val", 0))
            mx = float(ex.get("max_val", 100))
            if mx <= mn:
                mx = mn + 1
            val = max(mn, min(mx, float(ex.get("value", 50))))
            ratio = (val - mn) / (mx - mn)
            if ww >= hh:
                c.create_rectangle(x, y + hh / 3, x + ww, y + 2 * hh / 3, fill=t["surface_alt"], outline="")
                c.create_rectangle(x, y + hh / 3, x + ww * ratio, y + 2 * hh / 3, fill=col or t["accent"], outline="")
                kr = 8 * s
                kx = x + ww * ratio
                c.create_oval(kx - kr, y + hh / 2 - kr, kx + kr, y + hh / 2 + kr, fill="#ffffff", outline=t["border"])
            else:
                c.create_rectangle(x + ww / 3, y, x + 2 * ww / 3, y + hh, fill=t["surface_alt"], outline="")
                fh = hh * ratio
                c.create_rectangle(x + ww / 3, y + hh - fh, x + 2 * ww / 3, y + hh, fill=col or t["accent"], outline="")
                kr = 8 * s
                ky = y + hh - fh
                c.create_oval(x + ww / 2 - kr, ky - kr, x + ww / 2 + kr, ky + kr, fill="#ffffff", outline=t["border"])
        elif w.type == "ProgressBar":
            mn = float(ex.get("min_val", 0))
            mx = float(ex.get("max_val", 100))
            if mx <= mn:
                mx = mn + 1
            val = max(mn, min(mx, float(ex.get("value", 60))))
            ratio = (val - mn) / (mx - mn)
            rad = max(0, int(ex.get("radius", 6) if ex.get("radius", 6) != "" else 6)) * s
            self._draw_rounded_rect(x, y, x + ww, y + hh, rad, fill=t["surface_alt"], outline=t["border"])
            if ratio > 0:
                self._draw_rounded_rect(x, y, x + ww * ratio, y + hh, min(rad, (ww * ratio) / 2.0), fill=col or t["success"], outline="")
            if ex.get("show_percent", True):
                c.create_text(x + ww / 2, y + hh / 2, text=f"{int(round(ratio * 100))}%",
                              fill=t["text"], font=("Consolas", max(7, fs - 1)))
        elif w.type == "Card":
            bcol = ex.get("border", "")
            outline = bcol if _hex_to_rgb_tuple(bcol) else t["border"]
            rad = max(0, int(ex.get("radius", 10) if ex.get("radius", 10) != "" else 10)) * s
            self._draw_rounded_rect(x, y, x + ww, y + hh, rad, fill=col or t["surface"], outline=outline)
            c.create_text(x + 8 * s, y + 10 * s, text=w.label or "Card", fill=t["text"], anchor="w", font=("Consolas", fs, "bold"))
            c.create_line(x + 6 * s, y + 22 * s, x + ww - 6 * s, y + 22 * s, fill=outline)
        elif w.type == "List":
            items = _parse_items(ex.get("items", "Item 1, Item 2, Item 3")) or ["(empty)"]
            item_h = max(12, int(ex.get("item_h", 30) or 30))
            c.create_rectangle(x, y, x + ww, y + hh, fill=t["surface"], outline=t["border"])
            for i, item in enumerate(items):
                iy = y + (4 + i * item_h) * s
                if iy + 12 * s < y + hh:
                    c.create_text(x + 8 * s, iy + (item_h * s) / 2 - 2 * s, text=item, fill=t["text"], anchor="w", font=("Consolas", fs))
        elif w.type == "Dropdown":
            opts = _parse_items(ex.get("options", "Option 1, Option 2, Option 3")) or ["Option 1"]
            sel_idx = max(0, min(len(opts) - 1, int(ex.get("selected", 0) or 0)))
            self._draw_rounded_rect(x, y, x + ww, y + hh, 6 * s, fill=t["surface_alt"], outline=t["border"])
            c.create_text(x + 10 * s, y + hh / 2, text=opts[sel_idx], fill=t["text"], anchor="w", font=("Consolas", fs))
            c.create_text(x + ww - 14 * s, y + hh / 2, text="▼", fill=t["text"], font=("Consolas", max(7, fs - 1)))
        elif w.type == "Tabs":
            tabs = _parse_items(ex.get("tabs", "Tab 1, Tab 2, Tab 3")) or ["Tab 1", "Tab 2"]
            sel_idx = max(0, min(len(tabs) - 1, int(ex.get("selected", 0) or 0)))
            self._draw_rounded_rect(x, y, x + ww, y + hh, 6 * s, fill=t["surface"], outline=t["border"])
            tw = ww / max(1, len(tabs))
            self._draw_rounded_rect(x + sel_idx * tw + 2 * s, y + 2 * s,
                                    x + (sel_idx + 1) * tw - 2 * s, y + hh - 2 * s,
                                    5 * s, fill=col or t["accent"], outline="")
            for i, name in enumerate(tabs):
                c.create_text(x + i * tw + tw / 2, y + hh / 2, text=name,
                              fill="#ffffff" if i == sel_idx else t["text_muted"], font=("Consolas", max(7, fs - 1)))
        elif w.type == "Chart":
            c.create_rectangle(x, y, x + ww, y + hh, fill=t["surface"], outline=t["border"])
            data = _parse_numbers(ex.get("data", "20, 45, 30, 75, 60"))
            mn = float(ex.get("min_val", 0))
            mx = float(ex.get("max_val", 100))
            if mx <= mn:
                mx = mn + 1
            mode = ex.get("mode", "line")
            n = len(data)
            if mode == "bar" and n > 0:
                bw = max(3 * s, (ww - 8 * s) / n)
                for i, v in enumerate(data):
                    r = max(0.0, min(1.0, (v - mn) / (mx - mn)))
                    bh = max(1, (hh - 8 * s) * r)
                    bx = x + 4 * s + i * bw
                    c.create_rectangle(bx, y + hh - 4 * s - bh, bx + max(2, bw - 2 * s), y + hh - 4 * s,
                                       fill=col or t["accent"], outline="")
            elif n >= 2:
                pts = []
                for i, v in enumerate(data):
                    r = max(0.0, min(1.0, (v - mn) / (mx - mn)))
                    px = x + 6 * s + i * (ww - 12 * s) / (n - 1)
                    py = y + hh - 6 * s - r * (hh - 12 * s)
                    pts.extend([px, py])
                c.create_line(*pts, fill=col or t["accent"], width=max(2, int(2 * s)))
        elif w.type == "Divider":
            c.create_line(x, y + hh / 2, x + ww, y + hh / 2, fill=col or t["border"], width=max(2, int(2 * s)))
        elif w.type == "Keyboard":
            is_dark = self.theme_var.get() == "dark"
            kb_bg = "#101418" if is_dark else "#d0d4dc"
            kb_key = "#30343c" if is_dark else "#ffffff"
            kb_act = "#40444c" if is_dark else "#acb2be"
            kb_fg = "#ffffff" if is_dark else "#141414"
            c.create_rectangle(x, y, x + ww, y + hh, fill=kb_bg, outline=t["border"])
            rows = [
                list("qwertyuiop"),
                list("asdfghjkl"),
                ["Aa"] + list("zxcvbnm") + ["DEL"],
                ["123", "SPACE", "OK"],
            ]
            row_h = max(10 * s, (hh - 10 * s) / len(rows))
            for ri, row in enumerate(rows):
                ry = y + 4 * s + ri * row_h
                weights = [
                    2.6 if k == "SPACE" else (1.5 if k in ("Aa", "DEL", "123", "OK") else 1.0)
                    for k in row
                ]
                tot_w = sum(weights)
                cx_k = x + 4 * s
                usable_w = max(20 * s, ww - 8 * s)
                for k_lbl, kw_ratio in zip(row, weights):
                    kw = usable_w * (kw_ratio / tot_w) - 2 * s
                    fill_k = t["accent"] if k_lbl == "OK" else (kb_act if k_lbl in ("Aa", "DEL", "123", "SPACE") else kb_key)
                    fg_k = "#ffffff" if k_lbl == "OK" else kb_fg
                    c.create_rectangle(cx_k, ry + s, cx_k + max(4, kw), ry + row_h - 2 * s,
                                       fill=fill_k, outline=kb_bg)
                    if kw > 10 * s:
                        c.create_text(cx_k + kw / 2, ry + row_h / 2, text=k_lbl,
                                      fill=fg_k, font=("Segoe UI", max(6, int(7 * s))))
                    cx_k += kw + 2 * s

        if w is self.selected:
            c.create_rectangle(x - 2, y - 2, x + ww + 2, y + hh + 2, outline="#ffaa00", dash=(3, 2))
            hs = max(6, int(5 * s))
            c.create_rectangle(x + ww - hs, y + hh - hs, x + ww + 2, y + hh + 2, fill="#ffaa00", outline="")

    def _hit_test(self, px: int, py: int) -> tuple[Optional[StudioWidget], str]:
        for w in reversed(self.widgets):
            if w.x + w.w - 8 <= px <= w.x + w.w + 4 and w.y + w.h - 8 <= py <= w.y + w.h + 4:
                return w, "resize"
            if w.x <= px <= w.x + w.w and w.y <= py <= w.y + w.h:
                return w, "move"
        return None, ""

    def _on_canvas_press(self, event):
        self.canvas.focus_set()
        lx = int(round(event.x / self._scale))
        ly = int(round(event.y / self._scale))
        w, mode = self._hit_test(lx, ly)
        self._select_widget(w)
        if w:
            self._drag_state = {
                "widget": w, "mode": mode,
                "start_x": lx, "start_y": ly,
                "orig_x": w.x, "orig_y": w.y,
                "orig_w": w.w, "orig_h": w.h,
            }
        else:
            self._drag_state = None
        self._redraw_canvas()

    def _on_canvas_drag(self, event):
        if not self._drag_state:
            return
        st = self._drag_state
        w = st["widget"]
        lx = int(round(event.x / self._scale))
        ly = int(round(event.y / self._scale))
        dx = lx - st["start_x"]
        dy = ly - st["start_y"]
        snap = GRID_SIZE if self.snap_grid_var.get() else 1

        prev_geom = (w.x, w.y, w.w, w.h)
        if st["mode"] == "move":
            sw, sh = self._screen_dims()
            nx = max(0, min(sw - w.w, st["orig_x"] + dx))
            ny = max(0, min(sh - w.h, st["orig_y"] + dy))
            w.x = (nx // snap) * snap
            w.y = (ny // snap) * snap
        elif st["mode"] == "resize":
            sw, sh = self._screen_dims()
            nw = max(16, min(sw - w.x, st["orig_w"] + dx))
            nh = max(4 if w.type == "Divider" else 14, min(sh - w.y, st["orig_h"] + dy))
            w.w = (nw // snap) * snap
            w.h = (nh // snap) * snap

        if (w.x, w.y, w.w, w.h) != prev_geom:
            self._redraw_canvas()

    def _on_canvas_release(self, event):
        if self._drag_state is not None:
            self._populate_inspector()
            self._refresh_elements_tree()
        self._drag_state = None

    # ── Code Generation (Graphics.py Multi-Screen API) ────────────────────
    def generate_code(self) -> str:
        self._save_current_screen_meta()
        app_name = self.app_name_var.get().strip() or "MyZenoApp"
        author = self.app_author_var.get().strip() or "ZenoDev"
        version = self.app_version_var.get().strip() or "1.0.0"
        first_screen = next(iter(self.screens))

        existing_src = getattr(self.app_project, "script_code", "") or ""
        user_imports = _extract_hook_block(
            existing_src,
            _HOOK_IMPORTS_START,
            _HOOK_IMPORTS_END,
            "# Add custom imports or hardware setup (e.g. machine, Pin, PWM, NeoPixel) here",
        )
        user_logic = _extract_hook_block(
            existing_src,
            _HOOK_LOGIC_START,
            _HOOK_LOGIC_END,
            "# Add custom callbacks & helper functions here (preserved on UI re-sync)",
        )

        bp = self.blocks_provider() if self.blocks_provider else None
        block_code = bp.get_generated_code() if bp is not None else ""
        main_body_lines: list[str] = []
        if block_code:
            # Extract ONLY def main():'s own indented block (never swallow following top-level defs)
            bc_lines = block_code.splitlines()
            out_bc: list[str] = []
            i = 0
            while i < len(bc_lines):
                if bc_lines[i].strip() == "def main():":
                    i += 1
                    while i < len(bc_lines):
                        ln = bc_lines[i]
                        if ln == "" or ln.startswith("    ") or ln.startswith("\t"):
                            stripped = ln[4:] if ln.startswith("    ") else ln.lstrip()
                            if stripped and stripped != "pass":
                                main_body_lines.append(stripped)
                            elif stripped == "" and main_body_lines and main_body_lines[-1] != "":
                                main_body_lines.append("")
                            i += 1
                        else:
                            break
                else:
                    out_bc.append(bc_lines[i])
                    i += 1
            while main_body_lines and main_body_lines[-1] == "":
                main_body_lines.pop()
            block_code = "\n".join(out_bc).strip()

        lines = [
            "# Auto-generated by Zeno OS IDE — UI Studio",
            f"# App: {app_name} (v{version}) by {author}",
            "",
            "import sys",
            "import time",
            "import zeno",
            "",
            'if "/bin/Graphics" not in sys.path:',
            '    sys.path.append("/bin/Graphics")',
            "",
            "import Graphics as gfx",
            "",
            'lcd = getattr(zeno, "ui", None)',
            "if lcd is None:",
            "    import lcd as lcd",
            "    zeno.ui = lcd",
            "",
            "gfx.bind_lcd(lcd)",
            "",
            _HOOK_IMPORTS_START,
            user_imports,
            _HOOK_IMPORTS_END,
            "",
            f"APP_NAME    = {app_name!r}",
            f"APP_AUTHOR  = {author!r}",
            f"APP_VERSION = {version!r}",
            "",
            "running = True",
            "screens = {}",
            "active_screen = None",
            "",
            "",
            "def close():",
            "    global running",
            *(["    _rgb_led_off()"] if "_rgb_led_off" in block_code else []),
            "    running = False",
            "",
            "",
            "def switch_screen(name):",
            "    global active_screen",
            "    if name in screens:",
            "        active_screen = screens[name]",
            "        active_screen.start(animate=False)",
            "",
        ]

        all_w_vars = []
        for scr in self.screens.values():
            for w in scr.widgets:
                vn = _safe_ident(w.name)
                if vn not in all_w_vars:
                    all_w_vars.append(vn)
        if all_w_vars:
            for vn in all_w_vars:
                lines.append(f"{vn} = None")
            lines.append("")

        if block_code:
            lines.append("# --- ZenBlocks Logic ---")
            lines.append(block_code)
            lines.append("")

        # Generate callbacks across all screens
        handlers: dict[tuple[str, str], str] = {}
        for sname, scr in self.screens.items():
            for w in scr.widgets:
                ev_fn = f"on_{_safe_ident(w.name)}_event"
                if w.action_type == "None":
                    if f"def {ev_fn}(" in block_code:
                        handlers[(sname, w.name)] = ev_fn
                    continue
                fn_name = f"on_{_safe_ident(sname)}_{_safe_ident(w.name)}"
                handlers[(sname, w.name)] = fn_name
                arg_sig = "*args" if w.type in ("Toggle", "Checkbox", "Slider", "List", "Dropdown", "Tabs") else ""
                lines.append(f"def {fn_name}({arg_sig}):")
                if w.action_type == "Print":
                    msg = w.action_arg or f"{sname}.{w.name} triggered"
                    lines.append(f"    print({msg!r})")
                elif w.action_type == "Callback" and w.action_arg.strip():
                    lines.append(f"    {w.action_arg.strip()}")
                elif w.action_type == "Blocks Function" and w.action_arg.strip():
                    fn_call = w.action_arg.strip()
                    lines.append(f"    {fn_call}" if "(" in fn_call else f"    {fn_call}()")
                else:
                    lines.append("    pass")
                lines.append("")

        lines.append(_HOOK_LOGIC_START)
        lines.append(user_logic)
        lines.append(_HOOK_LOGIC_END)
        lines.append("")

        # Build each screen
        for sname, scr in self.screens.items():
            fn_build = f"build_{_safe_ident(sname)}"
            title = scr.title or sname
            lines.append(f"def {fn_build}():")
            scr_vars = [_safe_ident(w.name) for w in scr.widgets]
            if scr_vars:
                lines.append(f"    global {', '.join(dict.fromkeys(scr_vars))}")
            lines.append(f"    gfx.set_mode({scr.theme!r}, redraw=False, persist=False)")
            if "Portrait" in scr.orientation:
                lines.append("    gfx.set_rotation(0, redraw=False)")
            win_args = [
                "        lcd,",
                f"        title={title!r},",
                "        on_exit=close,",
            ]
            bg_expr = _color_expr(scr.screen_bg.strip())
            win_args.append(f"        background={bg_expr or 'gfx.BLACK'},")
            tb_expr = _color_expr(scr.taskbar_bg.strip())
            if tb_expr:
                win_args.append(f"        taskbar_color={tb_expr},")
            tt_expr = _color_expr(scr.title_fg.strip())
            if tt_expr:
                win_args.append(f"        title_color={tt_expr},")
            if scr.taskbar_h != TASKBAR_H:
                win_args.append(f"        taskbar_height={scr.taskbar_h},")
            win_args.append(f"        exit_button={scr.exit_btn},")

            lines.append("    scr = gfx.UIWindow(")
            lines.extend(win_args)
            lines.append("    )")

            for w in scr.widgets:
                vname = _safe_ident(w.name)
                ce = _color_expr(w.color)
                h = handlers.get((sname, w.name), "None")
                ex = w.extra or {}

                if w.type == "Button":
                    opts = [f", color={ce}"] if ce else []
                    tce = _color_expr(str(ex.get("text_color", "")))
                    if tce:
                        opts.append(f", text_color={tce}")
                    rad = int(ex.get("radius", 8) or 8)
                    if rad != 8:
                        opts.append(f", radius={rad}")
                    sc = int(ex.get("scale", 1) or 1)
                    if sc != 1:
                        opts.append(f", scale={sc}")
                    lines.append(f"    {vname} = gfx.UIButton(lcd, {w.x}, {w.y}, {w.w}, {w.h}, {w.label!r}, action={h}{''.join(opts)})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Label":
                    opts = [f", color={ce}"] if ce else []
                    sc = int(ex.get("scale", 1) or 1)
                    if sc != 1:
                        opts.append(f", scale={sc}")
                    al = ex.get("align", "left")
                    if al and al != "left":
                        opts.append(f", align={al!r}")
                    lines.append(f"    {vname} = gfx.UILabel(lcd, {w.x}, {w.y}, {w.label!r}{''.join(opts)})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Toggle":
                    opts = [f", value={bool(ex.get('value', False))}"] if ex.get("value") else []
                    if ce:
                        opts.append(f", on_color={ce}")
                    lines.append(f"    {vname} = gfx.UIToggle(lcd, {w.x}, {w.y}, {w.w}, {w.h}, onchange={h}{''.join(opts)})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Checkbox":
                    opts = [f", value={bool(ex.get('value', False))}"] if ex.get("value") else []
                    sz = int(ex.get("size", 22) or 22)
                    if sz != 22:
                        opts.append(f", size={sz}")
                    if ce:
                        opts.append(f", color={ce}")
                    lines.append(f"    {vname} = gfx.UICheckbox(lcd, {w.x}, {w.y}, {w.label!r}, onchange={h}{''.join(opts)})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Slider":
                    mn = int(ex.get("min_val", 0))
                    mx = int(ex.get("max_val", 100))
                    val = int(ex.get("value", 50))
                    step = int(ex.get("step", 1) or 1)
                    c_arg = f", color={ce}" if ce else ""
                    s_arg = f", step={step}" if step != 1 else ""
                    lines.append(f"    {vname} = gfx.UISlider(lcd, {w.x}, {w.y}, {w.w}, {w.h}, min_val={mn}, max_val={mx}, value={val}, onchange={h}{c_arg}{s_arg})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "ProgressBar":
                    mn = int(ex.get("min_val", 0))
                    mx = int(ex.get("max_val", 100))
                    val = int(ex.get("value", 60))
                    sp = bool(ex.get("show_percent", True))
                    rad = int(ex.get("radius", 6) or 6)
                    c_arg = f", color={ce}" if ce else ""
                    r_arg = f", radius={rad}" if rad != 6 else ""
                    lines.append(f"    {vname} = gfx.UIProgressBar(lcd, {w.x}, {w.y}, {w.w}, {w.h}, value={val}, min_val={mn}, max_val={mx}, show_percent={sp}{c_arg}{r_arg})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Card":
                    opts = [f", bg={ce}"] if ce else []
                    bce = _color_expr(str(ex.get("border", "")))
                    if bce:
                        opts.append(f", border={bce}")
                    rad = int(ex.get("radius", 10) or 10)
                    if rad != 10:
                        opts.append(f", radius={rad}")
                    lines.append(f"    {vname} = gfx.UICard(lcd, {w.x}, {w.y}, {w.w}, {w.h}, title={w.label!r}{''.join(opts)})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "List":
                    items = _parse_items(ex.get("items", "Item 1, Item 2, Item 3")) or ["Item 1"]
                    item_h = max(12, int(ex.get("item_h", 30) or 30))
                    ih_arg = f", item_h={item_h}" if item_h != 30 else ""
                    lines.append(f"    {vname} = gfx.UIList(lcd, {w.x}, {w.y}, {w.w}, {w.h}, items={items!r}, onselect={h}{ih_arg})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Dropdown":
                    opts = _parse_items(ex.get("options", "Option 1, Option 2, Option 3")) or ["Option 1"]
                    sel = max(0, min(len(opts) - 1, int(ex.get("selected", 0) or 0)))
                    s_arg = f", selected={sel}" if sel != 0 else ""
                    lines.append(f"    {vname} = gfx.UIDropdown(lcd, {w.x}, {w.y}, {w.w}, {w.h}, options={opts!r}{s_arg}, onchange={h})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Tabs":
                    tabs = _parse_items(ex.get("tabs", "Tab 1, Tab 2, Tab 3")) or ["Tab 1", "Tab 2"]
                    sel = max(0, min(len(tabs) - 1, int(ex.get("selected", 0) or 0)))
                    s_arg = f", selected={sel}" if sel != 0 else ""
                    lines.append(f"    {vname} = gfx.UITabs(lcd, {w.x}, {w.y}, {w.w}, {w.h}, tabs={tabs!r}{s_arg}, onchange={h})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Chart":
                    data = _parse_numbers(ex.get("data", "20, 45, 30, 75, 60"))
                    mn = int(ex.get("min_val", 0))
                    mx = int(ex.get("max_val", 100))
                    mode = ex.get("mode", "line")
                    c_arg = f", color={ce}" if ce else ""
                    lines.append(f"    {vname} = gfx.UIChart(lcd, {w.x}, {w.y}, {w.w}, {w.h}, data={data!r}, min_val={mn}, max_val={mx}, mode={mode!r}{c_arg})")
                    lines.append(f"    scr.add({vname})")
                elif w.type == "Divider":
                    col = ce or 'gfx.theme("border")'
                    lines.append(f"    # Divider '{w.name}' drawn via gfx.draw_hline({w.x}, {w.y + w.h // 2}, {w.w}, {col})")
                elif w.type == "Keyboard":
                    auto_show = bool(ex.get("auto_show", True))
                    lines.append(f"    {vname} = gfx.Keyboard(height={w.h}, ok_action={h}, lcd=lcd)")
                    if auto_show:
                        lines.append(f"    {vname}.render()")
                    lines.append(f"    _keyboards.append({vname})")
            lines.append("    return scr")
            lines.append("")

        has_keyboard = any(w.type == "Keyboard" for s in self.screens.values() for w in s.widgets)
        if has_keyboard:
            lines.insert(lines.index("screens = {}"), "_keyboards = []")

        lines.append("def main():")
        lines.append("    global active_screen")
        for sname in self.screens:
            lines.append(f"    screens[{sname!r}] = build_{_safe_ident(sname)}()")
        has_custom_while = any(ln.strip().startswith("while running:") for ln in main_body_lines)
        lines.extend([
            f"    active_screen = screens[{first_screen!r}]",
            "    active_screen.start(animate=False)",
            *[f"    {ln}" if ln else "" for ln in main_body_lines],
            "",
            *(
                []
                if has_custom_while
                else [
                    "    while running:",
                    "        active_screen.poll()",
                    *(["        for _kb in _keyboards:\n            _kb.check_touch()"] if has_keyboard else []),
                    "        time.sleep_ms(20)",
                    "",
                ]
            ),
            "    active_screen.close(animate=False)",
            "",
            "",
            "main()",
            "",
        ])
        return "\n".join(lines)

    def commit_pending_edits(self):
        """Flush any in-progress widget/screen/app edits before switching tabs or levels."""
        if getattr(self, "_syncing_project", False):
            return
        if self.selected is not None and getattr(self, "_insp_bindings", None):
            self._apply_properties()
        self._save_current_screen_meta()
        self._sync_to_project()
        self._save_current_session()

    def _on_tab_changed(self, event=None):
        self.commit_pending_edits()
        sel = self.nb.select()
        if sel == str(self.code_tab):
            self._refresh_code_preview()

    def _refresh_code_preview(self):
        code = self.generate_code()
        self.code_preview.delete("1.0", "end")
        self.code_preview.insert("1.0", code)
        highlight_text_widget(self.code_preview, ".py")

    def _open_logo_editor(self):
        dlg = LogoEditorDialog(
            self,
            app_name=self.app_name_var.get().strip() or "App",
            initial_bmp=self.logo_bmp_bytes,
            initial_filename=self.logo_filename,
        )
        self.wait_window(dlg)
        if getattr(dlg, "result_bmp", None):
            self.logo_bmp_bytes = dlg.result_bmp
            self.logo_filename = getattr(dlg, "result_filename", "logo.bmp")
            self._sync_to_project()

    def _open_app_deploy(self):
        code = (
            self.app_project.script_code
            if (self._scripter_mode and self._has_external_script_edits())
            else self.generate_code()
        )
        app_name = self.app_name_var.get().strip() or "MyZenoApp"
        dev = self.device_provider() if self.device_provider else None
        AppDeployDialog(
            self,
            app_name=app_name,
            code=code,
            logo_bmp=self.logo_bmp_bytes,
            logo_filename=self.logo_filename,
            device=dev,
            on_logo_updated=lambda b, fn="logo.bmp": (
                setattr(self, "logo_bmp_bytes", b),
                setattr(self, "logo_filename", fn),
                self._sync_to_project(),
            ),
        )

    def _send_to_editor(self):
        code = self.generate_code()
        app_name = _safe_ident(self.app_name_var.get(), "app")
        if self.on_send_to_editor:
            self.on_send_to_editor(f"{app_name}.py", code)

    def _save_design(self):
        self._save_current_screen_meta()
        app_name = _safe_ident(self.app_name_var.get(), "app")
        initial_dir = self.repo_root if self.repo_root.exists() else Path.home()
        path = ask_save_file(
            parent=self,
            title="Save UI Studio Design",
            initialdir=str(initial_dir),
            initialfile=f"{app_name}.zui.json",
            defaultextension=".zui.json",
            filetypes=[("Zeno UI Design", "*.zui.json"), ("JSON", "*.json")],
        )
        if not path:
            return
        screens_data = {}
        for sname, scr in self.screens.items():
            d = asdict(scr)
            screens_data[sname] = d
        payload = {
            "app_name": self.app_name_var.get(),
            "app_author": self.app_author_var.get(),
            "app_version": self.app_version_var.get(),
            "current_screen": self.current_screen_name,
            "screens": screens_data,
        }
        try:
            Path(path).write_text(json.dumps(payload, indent=2))
            messagebox.showinfo("Saved", f"Design saved to:\n{path}")
        except OSError as e:
            messagebox.showerror("Save Failed", str(e))

    def _load_design(self):
        initial_dir = self.repo_root if self.repo_root.exists() else Path.home()
        path = ask_open_file(
            parent=self,
            title="Load UI Studio Design",
            initialdir=str(initial_dir),
            filetypes=[("Zeno UI Design", "*.zui.json"), ("JSON", "*.json")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text())
            self._set_scripter_mode(False)
            self.app_name_var.set(data.get("app_name", "MyZenoApp"))
            self.app_author_var.set(data.get("app_author", "ZenoDev"))
            self.app_version_var.set(data.get("app_version", "1.0.0"))
            if "screens" in data and isinstance(data["screens"], dict) and data["screens"]:
                self.screens.clear()
                for sname, sdata in data["screens"].items():
                    widgets = [StudioWidget(**wd) for wd in sdata.get("widgets", [])]
                    self.screens[sname] = StudioScreen(
                        name=sdata.get("name", sname),
                        title=sdata.get("title", sname),
                        theme=sdata.get("theme", "dark"),
                        screen_bg=sdata.get("screen_bg", ""),
                        taskbar_bg=sdata.get("taskbar_bg", ""),
                        title_fg=sdata.get("title_fg", ""),
                        taskbar_h=int(sdata.get("taskbar_h", TASKBAR_H)),
                        orientation=sdata.get("orientation", "Landscape (480x320)"),
                        exit_btn=bool(sdata.get("exit_btn", True)),
                        widgets=widgets,
                    )
                cur = data.get("current_screen")
                if cur not in self.screens:
                    cur = next(iter(self.screens))
                self.screen_combo["values"] = list(self.screens.keys())
                self.current_screen_name = cur
                self.screen_var.set(cur)
                self._load_screen_meta(self.screens[cur])
                self.selected = None
                self._populate_inspector()
                self._refresh_elements_tree()
                self._sync_blocks_palette()
                self._on_orientation_change()
            else:
                self.screen_title_var.set(data.get("screen_title", "Screen 1"))
                self.theme_var.set(data.get("theme", "dark"))
                self.screen_bg_var.set(data.get("screen_bg", ""))
                self.taskbar_bg_var.set(data.get("taskbar_bg", ""))
                self.title_fg_var.set(data.get("title_fg", ""))
                self.taskbar_h_var.set(str(data.get("taskbar_h", TASKBAR_H)))
                self.orientation_var.set(data.get("orientation", "Landscape (480x320)"))
                self.exit_btn_var.set(bool(data.get("exit_btn", True)))
                self._on_orientation_change()
                self._restore_snapshot(data.get("widgets", []))
        except (OSError, json.JSONDecodeError, TypeError) as e:
            messagebox.showerror("Load Failed", str(e))

    def _save_to_repo(self):
        if self._scripter_mode:
            if self._has_external_script_edits():
                choice = messagebox.askyesnocancel(
                    "Script Has Manual Edits",
                    "This script was edited in Python Scripter outside the preserved "
                    "'# --- USER ... START/END ---' hook blocks.\n\n"
                    "• Yes = Patch widget positions/labels only (keeps your custom code)\n"
                    "• No = Overwrite with full UI Studio code (preserves hook blocks)\n"
                    "• Cancel = Keep Python Scripter script untouched",
                    parent=self,
                )
                if choice is None:
                    return
                if choice is False:
                    patched = self.generate_code()
                    self._last_generated_code = patched
                else:
                    patched = self._patched_scripter_code()
            else:
                patched = self._patched_scripter_code()
            self.app_project.script_code = patched
            if self.on_save_scripter_changes:
                self.on_save_scripter_changes(patched)
            return
        code = self.generate_code()
        app_name = _safe_ident(self.app_name_var.get(), "app")
        initial_dir = self.repo_root if self.repo_root.exists() else Path.home()
        path = ask_save_file(
            parent=self,
            title="Save Zeno UI App",
            initialdir=str(initial_dir),
            initialfile=f"{app_name}.py",
            defaultextension=".py",
            filetypes=[("Python files", "*.py"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            Path(path).write_text(code)
            log.info(f"Saved UI Studio app to {path}")
            if self.on_repo_changed:
                self.on_repo_changed()
            messagebox.showinfo("Saved", f"Saved app to:\n{path}")
        except OSError as e:
            messagebox.showerror("Save Failed", str(e))
