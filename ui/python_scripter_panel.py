"""
python_scripter_panel.py — Level 2: Python Scripter (Thonny-style MicroPython IDE).

Provides:
  * Serial connection to MicroPython / Zeno OS devices
  * Recursive Device File Explorer with live search/filter
  * Open device files directly in the integrated Python editor
  * Save to device, Upload files from computer, Download file to computer
  * "Download All from Device..." full-device backup to a local folder
  * Run active script on device + interactive REPL console
"""

import io
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
from typing import Callable, Optional

from core.app_project import ZenoAppProject
from core.device_manager import MicroPythonDevice, DeviceEntry, DeviceError
from core.logging_util import get_logger
from core.native_dialogs import ask_open_file, ask_open_files, ask_save_file, ask_directory
from core.paths import IDE_THEMES, get_ide_theme, get_repo_path
from ui.editor import EditorPanel
from ui.console_panel import ScrollingText, DeviceTerminalTab, list_serial_ports
from ui.app_deploy_dialog import AppDeployDialog
from ui.image_viewer_dialog import ImageViewerDialog, is_image_filename
from ui.logo_editor_dialog import LogoEditorDialog
from ui.simulator_window import ZenoSimulatorWindow

log = get_logger("python_scripter")


class PythonScripterPanel(ttk.Frame):
    """Dedicated MicroPython scripting & device file-management workspace."""

    def __init__(
        self,
        parent,
        on_busy=None,
        app_project: Optional[ZenoAppProject] = None,
        on_sync_to_studio: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.on_busy = on_busy
        self.app_project = app_project or ZenoAppProject()
        self.on_sync_to_studio = on_sync_to_studio
        self.device = MicroPythonDevice()
        self._device_entries: list[DeviceEntry] = []
        self._tree_paths: dict[str, DeviceEntry] = {}
        self._remote_by_tab: dict[object, str] = {}
        self._project_tab_kind: dict[object, str] = {}
        self._app_tree_kind: dict[str, str] = {}
        self._app_logo_tk = None
        self._busy = False
        self._rx_queue: queue.Queue[str] = queue.Queue()
        self._ui_queue: queue.Queue[callable] = queue.Queue()

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        self._build_toolbar()
        self._build_body()
        self.app_project.add_listener(self._on_project_changed)
        self._refresh_app_project_tree()
        self.after(30, self._poll_queues)

    # ── Top Toolbar (Clean 2-row layout) ──────────────────────────────────
    def _build_toolbar(self):
        container = ttk.Frame(self, padding=(6, 4))
        container.grid(row=0, column=0, sticky="ew")

        # Row 1: Device connection & Execution
        row1 = ttk.Frame(container)
        row1.pack(fill="x", pady=(0, 3))

        ttk.Label(row1, text="Port:").pack(side="left")
        _ports = list_serial_ports()
        self.port_var = tk.StringVar(value=_ports[0] if _ports else "")
        self.port_combo = ttk.Combobox(
            row1, textvariable=self.port_var, values=_ports, width=15,
            postcommand=self._refresh_ports,
        )
        self.port_combo.pack(side="left", padx=4)
        ttk.Button(row1, text="⟳", width=3, command=self._refresh_ports).pack(side="left", padx=(0, 6))

        ttk.Label(row1, text="Baud:").pack(side="left")
        self.baud_var = tk.StringVar(value="115200")
        ttk.Combobox(
            row1, textvariable=self.baud_var,
            values=["9600", "57600", "115200", "460800", "921600"],
            width=8, state="readonly",
        ).pack(side="left", padx=4)

        self.connect_btn = ttk.Button(row1, text="Connect", style="Accent.TButton", command=self._toggle_connect)
        self.connect_btn.pack(side="left", padx=6)

        self.interrupt_on_connect_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row1,
            text="Ctrl+C on Connect",
            variable=self.interrupt_on_connect_var,
        ).pack(side="left", padx=(0, 4))

        ttk.Separator(row1, orient="vertical").pack(side="left", fill="y", padx=6)

        ttk.Button(row1, text="▶ Run on Device (F5)", command=self._run_active_on_device).pack(side="left", padx=2)

        self.status_lbl = ttk.Label(row1, text="● Disconnected", foreground="#f14c4c")
        self.status_lbl.pack(side="right", padx=6)

        # Row 2: Script files (left) & UI Studio / App Bundle actions (right)
        row2 = ttk.Frame(container)
        row2.pack(fill="x", pady=(2, 0))

        ttk.Button(row2, text="New Script", command=lambda: self.editor.new_file()).pack(side="left", padx=(0, 3))
        ttk.Button(row2, text="Open...", command=self._open_local_file).pack(side="left", padx=3)
        ttk.Button(row2, text="Save (Ctrl+S)", command=lambda: self.save_active()).pack(side="left", padx=3)

        ttk.Button(row2, text="Build & Deploy App...", style="Accent.TButton", command=self._open_app_builder).pack(side="right", padx=(4, 0))
        ttk.Separator(row2, orient="vertical").pack(side="right", fill="y", padx=6)
        ttk.Button(row2, text="Open App from Computer...", command=self._open_app_in_ui_editor).pack(side="right", padx=3)
        ttk.Button(row2, text="View in UI Editor", command=self._sync_script_to_studio).pack(side="right", padx=3)

    # ── Body: App Project + Device Explorer (Left) | Editor + REPL (Right) ─
    def _build_body(self):
        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew")

        # Left: 2-tab Explorer (App Project | Device Files)
        left_nb = ttk.Notebook(paned, width=290)
        paned.add(left_nb, weight=1)
        self._left_nb = left_nb

        # Tab 1: Active Zeno App Project
        app_tab = ttk.Frame(left_nb, padding=4)
        app_tab.rowconfigure(0, weight=1)
        app_tab.columnconfigure(0, weight=1)

        self._app_tree = ttk.Treeview(app_tab, show="tree", height=10)
        self._app_tree.grid(row=0, column=0, sticky="nsew")
        self._app_tree.bind("<Double-1>", self._on_app_tree_double_click)

        app_info = ttk.LabelFrame(app_tab, text="App Bundle", padding=6)
        app_info.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        app_info.columnconfigure(1, weight=1)

        self._app_logo_canvas = tk.Canvas(
            app_info, width=54, height=54, bg="#18181b",
            highlightthickness=1, highlightbackground="#2f2f37",
        )
        self._app_logo_canvas.grid(row=0, column=0, rowspan=2, padx=(0, 8))
        self._app_logo_canvas.bind("<Double-1>", lambda *_: self._open_logo_editor())

        self._app_meta_lbl = ttk.Label(app_info, text="MyZenoApp", font=("Segoe UI", 9, "bold"))
        self._app_meta_lbl.grid(row=0, column=1, sticky="w")
        self._app_perm_lbl = ttk.Label(app_info, text="logo.bmp | display,touch", style="Muted.TLabel")
        self._app_perm_lbl.grid(row=1, column=1, sticky="w")

        ttk.Button(
            app_info, text="Sync Script → UI Studio",
            style="Accent.TButton", command=self._sync_script_to_studio,
        ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        # Tab 2: Thonny-style Stacked Files (This Computer + Zeno OS Device)
        files_paned = ttk.Panedwindow(left_nb, orient="vertical")
        left_nb.add(app_tab, text="App Project")
        left_nb.add(files_paned, text="Files")
        left_nb.select(files_paned)

        # Top: This Computer
        comp_box = ttk.Frame(files_paned)
        files_paned.add(comp_box, weight=1)
        comp_box.rowconfigure(2, weight=1)
        comp_box.columnconfigure(0, weight=1)

        comp_hdr = ttk.Frame(comp_box)
        comp_hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 2))
        ttk.Label(comp_hdr, text="THIS COMPUTER", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Button(comp_hdr, text="...", width=3, command=self._browse_local_dir).pack(side="right", padx=1)
        ttk.Button(comp_hdr, text="↑", width=3, command=self._local_up).pack(side="right", padx=1)
        ttk.Button(comp_hdr, text="⌂", width=3, command=self._local_home).pack(side="right", padx=1)

        self._local_dir_var = tk.StringVar(value=str(Path.home()))
        self._local_dir_lbl = ttk.Label(
            comp_box, textvariable=self._local_dir_var, style="Muted.TLabel"
        )
        self._local_dir_lbl.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 3))

        self.local_tree = ttk.Treeview(comp_box, show="tree", height=7)
        self.local_tree.grid(row=2, column=0, sticky="nsew", padx=(6, 0), pady=(0, 4))
        lvsb = ttk.Scrollbar(comp_box, orient="vertical", command=self.local_tree.yview)
        lvsb.grid(row=2, column=1, sticky="ns", pady=(0, 4))
        self.local_tree.configure(yscrollcommand=lvsb.set)
        self._local_tree_paths: dict[str, Path] = {}
        self.local_tree.bind("<Double-1>", self._on_local_double_click)
        self.local_tree.bind("<Button-3>", self._on_local_right_click)
        self.local_tree.bind("<Motion>", lambda e: self._on_tree_hover(e, is_device=False))
        self.local_tree.bind("<Leave>", lambda _e: self._hide_hover_preview())
        self._refresh_local_tree()

        # Bottom: Zeno OS Device
        left = ttk.Frame(files_paned)
        files_paned.add(left, weight=1)
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)

        hdr = ttk.Frame(left)
        hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 2))
        ttk.Label(hdr, text="ZENO OS DEVICE", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Button(hdr, text="⟳", width=3, command=self.refresh_device_files).pack(side="right", padx=1)

        search_row = ttk.Frame(left)
        search_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="Search:").grid(row=0, column=0, padx=(0, 4))
        self.search_var = tk.StringVar()
        self._search_after_id = None
        self.search_var.trace_add("write", lambda *_: self._schedule_device_tree_render())
        ttk.Entry(search_row, textvariable=self.search_var).grid(row=0, column=1, sticky="ew")

        self.device_tree = ttk.Treeview(left, columns=("size",), show="tree headings")
        self.device_tree.heading("#0", text="Name")
        self.device_tree.heading("size", text="Size")
        self.device_tree.column("#0", width=200)
        self.device_tree.column("size", width=65, anchor="e")
        self.device_tree.grid(row=2, column=0, sticky="nsew", padx=(6, 0), pady=(0, 6))

        vsb = ttk.Scrollbar(left, orient="vertical", command=self.device_tree.yview)
        vsb.grid(row=2, column=1, sticky="ns", pady=(0, 6))
        self.device_tree.configure(yscrollcommand=vsb.set)
        self.device_tree.bind("<Motion>", lambda e: self._on_tree_hover(e, is_device=True))
        self.device_tree.bind("<Leave>", lambda _e: self._hide_hover_preview())

        self.device_tree.bind("<Double-1>", self._on_device_double_click)
        self.device_tree.bind("<Button-3>", self._on_device_right_click)

        # Right: Editor + Device REPL/Output
        right_paned = ttk.Panedwindow(paned, orient="vertical")
        paned.add(right_paned, weight=4)

        self.editor = EditorPanel(right_paned)
        right_paned.add(self.editor, weight=3)

        self.bottom_nb = ttk.Notebook(right_paned)
        right_paned.add(self.bottom_nb, weight=1)

        repl_frame = ttk.Frame(self.bottom_nb)
        repl_frame.rowconfigure(1, weight=1)
        repl_frame.columnconfigure(0, weight=1)

        repl_hdr = ttk.Frame(repl_frame)
        repl_hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=4, pady=2)
        ttk.Label(repl_hdr, text="MICROPYTHON REPL / OUTPUT", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Button(repl_hdr, text="Clear", command=lambda: self.console.clear()).pack(side="right")

        self.console = ScrollingText(repl_frame)
        self.console.grid(row=1, column=0, sticky="nsew", padx=(4, 0))
        csb = ttk.Scrollbar(repl_frame, command=self.console.yview)
        csb.grid(row=1, column=1, sticky="ns")
        self.console.configure(yscrollcommand=csb.set)

        repl_in = ttk.Frame(repl_frame)
        repl_in.grid(row=2, column=0, columnspan=2, sticky="ew", padx=4, pady=4)
        repl_in.columnconfigure(1, weight=1)
        ttk.Label(repl_in, text=">>>", font=("Consolas", 10, "bold")).grid(row=0, column=0, padx=(0, 4))
        self.repl_entry = ttk.Entry(repl_in, font=("Consolas", 10))
        self.repl_entry.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        self.repl_entry.bind("<Return>", self._send_repl_line)
        ttk.Button(repl_in, text="Exec", command=self._send_repl_line).grid(row=0, column=2)

        self.device_terminal_tab = DeviceTerminalTab(
            self.bottom_nb,
            port_provider=lambda: self.port_var.get(),
            on_before_connect=self._prepare_for_device_terminal,
        )
        self.bottom_nb.add(repl_frame, text="MicroPython REPL")
        self.bottom_nb.add(self.device_terminal_tab, text="Device Terminal")
        self.bottom_nb.bind("<<NotebookTabChanged>>", self._on_bottom_tab_changed)

    def _prepare_for_device_terminal(self, port: str) -> bool:
        if self._busy:
            self.console.append("[scripter] Wait for current file operation to finish before opening Device Terminal.", "WARNING")
            return False
        if self.device.is_connected() and self.device.port == port:
            self.device.disconnect()
            self.connect_btn.configure(text="Connect")
            self.status_lbl.configure(text="● Disconnected", foreground="#f14c4c")
        return True

    def _on_bottom_tab_changed(self, event=None):
        if self.bottom_nb.select() == str(self.device_terminal_tab):
            if self._busy:
                self.bottom_nb.select(0)
                return
            self._was_on_device_term = True
            self.device_terminal_tab.on_activated()
        else:
            was_dev = getattr(self, "_was_on_device_term", False)
            self._was_on_device_term = False
            self.device_terminal_tab.on_deactivated()
            if was_dev and self.device.is_connected():
                self.after(450, lambda: self.device.is_connected() and self.refresh_device_files(show_popup=False))

    # ── Public helper for UI Studio handoff & App Project sync ────────────
    def open_generated_code(self, title: str, code: str):
        self.app_project.script_code = code
        self.open_project_file("script", content_override=code)

    def _on_project_changed(self, source: str):
        if source == "new_app":
            self._loaded_app_dir = None
            self._synced_tab = None
            self._project_tab_kind.clear()
        self._refresh_app_project_tree()
        if source == "studio":
            # If script/metadata tab is open and clean, keep its content fresh
            for tab, kind in list(self._project_tab_kind.items()):
                if tab not in self.editor._tabs or tab.is_dirty():
                    continue
                new_text = (
                    self.app_project.script_code
                    if kind == "script"
                    else self.app_project.get_metadata_text()
                )
                if tab.text.get("1.0", "end-1c") != new_text:
                    tab.text.delete("1.0", "end")
                    tab.text.insert("1.0", new_text)
                    tab.text.edit_modified(False)
                    tab._set_dirty(False)
                    tab._highlight()

    def _refresh_app_project_tree(self):
        if not hasattr(self, "_app_tree"):
            return
        self._app_tree.delete(*self._app_tree.get_children())
        self._app_tree_kind.clear()
        p = self.app_project
        root_id = self._app_tree.insert("", "end", text=f"📦 {p.app_name}/", open=True)
        py_id = self._app_tree.insert(root_id, "end", text=f"🐍 {p.script_filename}")
        meta_id = self._app_tree.insert(root_id, "end", text="📄 metadata.txt")
        logo_id = self._app_tree.insert(root_id, "end", text=f"🖼 {p.logo_filename}")
        self._app_tree_kind[py_id] = "script"
        self._app_tree_kind[meta_id] = "metadata"
        self._app_tree_kind[logo_id] = "logo"

        if hasattr(self, "_app_meta_lbl"):
            self._app_meta_lbl.configure(text=p.app_name)
        if hasattr(self, "_app_perm_lbl"):
            self._app_perm_lbl.configure(text=f"{p.logo_filename} | {p.permissions}")
        if hasattr(self, "_app_logo_canvas") and p.logo_bytes:
            try:
                from PIL import Image, ImageTk
                img = Image.open(io.BytesIO(p.logo_bytes)).convert("RGBA").resize((50, 50), Image.NEAREST)
                self._app_logo_tk = ImageTk.PhotoImage(img)
                self._app_logo_canvas.delete("all")
                self._app_logo_canvas.create_image(2, 2, anchor="nw", image=self._app_logo_tk)
            except Exception:
                pass

    def _on_app_tree_double_click(self, event=None):
        sel = self._app_tree.selection()
        if not sel:
            return
        kind = self._app_tree_kind.get(sel[0])
        if kind:
            self.open_project_file(kind)

    def open_project_file(self, kind: str, content_override: Optional[str] = None):
        """Open <AppName>.py, metadata.txt, or Logo Editor from the shared App Project."""
        if kind == "logo":
            self._open_logo_editor()
            return

        title = self.app_project.script_filename if kind == "script" else "metadata.txt"
        content = (
            content_override
            if content_override is not None
            else (self.app_project.script_code if kind == "script" else self.app_project.get_metadata_text())
        )
        loaded_dir = getattr(self, "_loaded_app_dir", None)
        for tab in list(self.editor._tabs):
            rpath = self._remote_by_tab.get(tab, "")
            fpath = Path(tab.file_path) if tab.file_path else None
            ctitle = getattr(tab, "_custom_title", None) or ""
            tkind = self._project_tab_kind.get(tab)

            same_remote = bool(rpath and rpath.rsplit("/", 1)[-1] == title and (not loaded_dir or rpath.startswith(loaded_dir.rstrip("/") + "/")))
            same_local = bool(fpath and fpath.name == title and (not loaded_dir or str(fpath.parent) == loaded_dir))
            same_custom = bool(ctitle in (title, f"[dev] {title}"))
            same_kind = bool(tkind == kind and (ctitle == title or (fpath and fpath.name == title) or (rpath and rpath.rsplit("/", 1)[-1] == title)))

            if same_remote or same_local or same_custom or same_kind:
                self.editor.notebook_left.select(tab)
                self._project_tab_kind[tab] = kind
                if kind == "script":
                    self._synced_tab = tab
                if content_override is not None:
                    tab.text.delete("1.0", "end")
                    tab.text.insert("1.0", content)
                    tab.text.edit_modified(False)
                    tab._set_dirty(False)
                    tab._highlight()
                self.console.append(f"[scripter] '{title}' is already opened — switched to existing tab.", "INFO")
                return

        self.editor.open_generated_code(title, content)
        tab = self.editor._get_active_tab()
        if tab is not None:
            self._project_tab_kind[tab] = kind
            if kind == "script":
                self._synced_tab = tab

    def _sync_script_to_studio(self):
        """Push edited <AppName>.py & metadata.txt from Python Scripter back to UI Studio."""
        for tab, kind in list(self._project_tab_kind.items()):
            if tab not in self.editor._tabs:
                continue
            txt = tab.text.get("1.0", "end-1c")
            if kind == "script":
                self.app_project.script_code = txt
            elif kind == "metadata":
                self.app_project.parse_metadata_text(txt, source="scripter")
        # Also if active tab isn't tagged yet but is a .py tab, sync its text
        active = self.editor._get_active_tab()
        self._synced_tab = active
        if active is not None:
            code_txt = active.text.get("1.0", "end-1c")
            dev_path = self._remote_by_tab.get(active)
            cache = getattr(self, "_app_bundle_cache", {})
            if dev_path and "/" in dev_path and self.device.is_connected():
                dev_dir = dev_path.rsplit("/", 1)[0] or "/"
                if dev_dir != "/" and (
                    getattr(self, "_loaded_app_dir", None) != dev_dir
                    or self.app_project.app_name == "MyZenoApp"
                ):
                    if dev_dir in cache:
                        self.switch_to_app(dev_dir, code_override=code_txt)
                        return
                    if messagebox.askyesno(
                        "Confirm App Directory",
                        f"Load metadata.txt & logo from directory:\n{dev_dir}?\n\n"
                        "Choose 'No' to select another folder.",
                        parent=self,
                    ):
                        self._open_device_app_folder(dev_dir, code_override=code_txt, py_path_override=dev_path)
                        return
                    chosen = ask_directory(parent=self, title="Select App Directory")
                    if chosen:
                        self._open_local_app_folder(Path(chosen))
                        return
            elif active.file_path:
                local_dir = active.file_path.parent
                local_key = str(local_dir)
                is_py_tab = active.file_path.suffix.lower() == ".py"
                if getattr(self, "_loaded_app_dir", None) != local_key or self.app_project.app_name == "MyZenoApp":
                    if local_key in cache and is_py_tab:
                        self.switch_to_app(local_key, code_override=code_txt)
                        return
                    if messagebox.askyesno(
                        "Confirm App Directory",
                        f"Load metadata.txt & logo from directory:\n{local_dir}?\n\n"
                        "Choose 'No' to select another folder.",
                        parent=self,
                    ):
                        if not is_py_tab:
                            self._open_local_app_folder(local_dir)
                            return
                        self._load_local_folder_meta_and_logo(local_dir)
                        self._loaded_app_dir = local_key
                        self._project_tab_kind[active] = "script"
                        self._synced_tab = active
                        self.app_project.script_code = code_txt
                        self._cache_current_app(local_key, is_device=False, py_path=str(active.file_path))
                    else:
                        chosen = ask_directory(parent=self, title="Select App Directory", initialdir=local_key)
                        if chosen:
                            self._open_local_app_folder(Path(chosen))
                            return
            if active not in self._project_tab_kind and (
                not active.file_path or active.file_path.suffix.lower() == ".py"
            ):
                self.app_project.script_code = code_txt
                self._project_tab_kind[active] = "script"
                self._synced_tab = active
        self.app_project.notify("scripter_open")
        if self.on_sync_to_studio:
            self.on_sync_to_studio()
        self.console.append("[scripter] Synced script & metadata to UI Studio.", "INFO")

    def _cache_current_app(self, dir_key: str, is_device: bool, py_path: str = ""):
        if not hasattr(self, "_app_bundle_cache"):
            self._app_bundle_cache = {}
        self._app_bundle_cache[dir_key] = {
            "app_name": self.app_project.app_name,
            "author": self.app_project.author,
            "version": self.app_project.version,
            "permissions": self.app_project.permissions,
            "logo_filename": self.app_project.logo_filename,
            "logo_bytes": self.app_project.logo_bytes,
            "script_code": self.app_project.script_code,
            "py_path": py_path,
            "is_device": is_device,
        }

    def get_available_apps(self) -> list[tuple[str, str]]:
        """Return [(display_label, dir_key), ...] grouped with a separator and ● on the active app."""
        cache = getattr(self, "_app_bundle_cache", {})
        active_dir = getattr(self, "_loaded_app_dir", None)
        dev_items: list[tuple[str, str]] = []
        local_items: list[tuple[str, str]] = []
        seen_dirs: set[str] = set()

        for dkey, info in cache.items():
            name = info.get("app_name", dkey)
            is_act = (dkey == active_dir)
            prefix = "● " if is_act else "   "
            if info.get("is_device"):
                dev_items.append((f"{prefix}{name} (device)", dkey))
            else:
                local_items.append((f"{prefix}{name} (local)", dkey))
            seen_dirs.add(dkey)

        for ent in getattr(self, "_device_entries", []):
            if ent.is_dir and ent.path.startswith("/SYSTEM32/APPS/"):
                rest = ent.path[len("/SYSTEM32/APPS/"):]
                if rest and "/" not in rest and ent.path not in seen_dirs:
                    is_act = (ent.path == active_dir)
                    prefix = "● " if is_act else "   "
                    dev_items.append((f"{prefix}{ent.name} (device)", ent.path))
                    seen_dirs.add(ent.path)

        out: list[tuple[str, str]] = []
        out.extend(dev_items)
        if dev_items and local_items:
            out.append(("────────────────", "__sep__"))
        out.extend(local_items)
        if not out:
            cur = self.app_project.app_name or "MyZenoApp"
            out.append((f"● {cur}", "__current__"))
        return out

    def switch_to_app(self, dir_key: str, code_override: Optional[str] = None):
        """Switch the active app in Python Scripter & UI Studio to `dir_key`."""
        cache = getattr(self, "_app_bundle_cache", {})
        if dir_key in cache:
            info = cache[dir_key]
            self._loaded_app_dir = dir_key
            self.app_project.app_name = info["app_name"]
            self.app_project.author = info.get("author", "ZenoDev")
            self.app_project.version = info.get("version", "1.0.0")
            self.app_project.permissions = info.get("permissions", "display,touch")
            self.app_project.logo_filename = info["logo_filename"]
            self.app_project.logo_bytes = info["logo_bytes"]
            self.app_project.script_code = code_override if code_override is not None else info["script_code"]

            py_path = info.get("py_path", "")
            if info.get("is_device") and py_path:
                for t_obj, rpath in list(self._remote_by_tab.items()):
                    if rpath == py_path and t_obj in self.editor._tabs:
                        self.editor.notebook_left.select(t_obj)
                        self._project_tab_kind[t_obj] = "script"
                        self._synced_tab = t_obj
                        if not t_obj.is_dirty() and info.get("script_code"):
                            t_obj.text.delete("1.0", "end")
                            t_obj.text.insert("1.0", info["script_code"])
                            t_obj._dirty = False
                            self.editor._on_tab_modified(t_obj)
                        break
            elif py_path and Path(py_path).is_file():
                self.editor.open_file(Path(py_path))
                self._synced_tab = self.editor._get_active_tab()
                if self._synced_tab is not None:
                    self._project_tab_kind[self._synced_tab] = "script"

            self.app_project.notify("scripter_open")
            self._refresh_app_project_tree()
            if self.on_sync_to_studio:
                self.on_sync_to_studio()
            return

        if dir_key.startswith("/") and self.device.is_connected():
            self._open_device_app_folder(dir_key)
        elif Path(dir_key).is_dir():
            self._open_local_app_folder(Path(dir_key))

    def _open_app_in_ui_editor(self):
        """Confirm the current file's folder (or ask for a folder) and load the app into UI Studio."""
        active = self.editor._get_active_tab()
        dev_path = self._remote_by_tab.get(active) if active is not None else None
        if dev_path and "/" in dev_path and self.device.is_connected():
            dev_dir = dev_path.rsplit("/", 1)[0] or "/"
            if dev_dir != "/" and messagebox.askyesno(
                "Open App in UI Editor",
                f"Open app from folder:\n{dev_dir}?",
                parent=self,
            ):
                self._open_device_app_folder(dev_dir)
                return

        if active is not None and active.file_path:
            local_dir = Path(active.file_path).parent
            if messagebox.askyesno(
                "Open App in UI Editor",
                f"Open app from folder:\n{local_dir}?",
                parent=self,
            ):
                self._open_local_app_folder(local_dir)
                return

        initial = self._local_dir_var.get() if hasattr(self, "_local_dir_var") else str(Path.home())
        chosen = ask_directory(
            parent=self,
            title="Select Zeno OS App Folder",
            initialdir=initial,
        )
        if chosen:
            self._open_local_app_folder(Path(chosen))

    def _save_app_to_computer(self):
        """Save an entire copy of the active app (<AppName>.py, metadata.txt, logo) to a computer directory."""
        active = self.editor._get_active_tab()
        if active is not None:
            kind = self._project_tab_kind.get(active)
            if kind == "metadata":
                self.app_project.parse_metadata_text(active.text.get("1.0", "end-1c"), source="scripter")
            else:
                self.app_project.script_code = active.text.get("1.0", "end-1c")

        app_name = "".join(c if (c.isalnum() or c == "_") else "_" for c in (self.app_project.app_name or "MyZenoApp").strip()) or "MyZenoApp"
        initial = self._local_dir_var.get() if hasattr(self, "_local_dir_var") else str(Path.home())
        dest_root = ask_directory(
            parent=self,
            title="Select Destination Folder for App Copy",
            initialdir=initial,
        )
        if not dest_root:
            return
        app_dir = Path(dest_root) / app_name
        try:
            app_dir.mkdir(parents=True, exist_ok=True)
            (app_dir / f"{app_name}.py").write_text(self.app_project.script_code or "", encoding="utf-8")
            (app_dir / "metadata.txt").write_text(self.app_project.get_metadata_text(), encoding="utf-8")
            logo_fn = self.app_project.logo_filename or "logo.bmp"
            if self.app_project.logo_bytes:
                (app_dir / logo_fn).write_bytes(self.app_project.logo_bytes)
            self._refresh_local_tree()
            self.console.append(f"[scripter] Saved complete app '{app_name}' to {app_dir}", "INFO")
            messagebox.showinfo("Saved App", f"Saved complete app '{app_name}' to:\n{app_dir}", parent=self)
        except Exception as e:
            messagebox.showerror("Save App Failed", str(e), parent=self)

    def _load_local_folder_meta_and_logo(self, folder: Path):
        self.app_project.app_name = folder.name
        self.app_project.logo_filename = "logo.bmp"
        self.app_project.logo_bytes = None

        meta_path = folder / "metadata.txt"
        if meta_path.is_file():
            try:
                self.app_project.parse_metadata_text(meta_path.read_text(errors="replace"), source="scripter_open")
            except Exception:
                pass

        logo_candidates = [folder / self.app_project.logo_filename]
        for fallback in ("logo.bmp", "logo.png", "logo.jpg", "logo.jpeg"):
            cand = folder / fallback
            if cand not in logo_candidates:
                logo_candidates.append(cand)
        for p in sorted(folder.iterdir()):
            if p.is_file() and is_image_filename(p.name) and p not in logo_candidates:
                logo_candidates.append(p)
        for lp in logo_candidates:
            if lp.is_file():
                try:
                    self.app_project.logo_bytes = lp.read_bytes()
                    self.app_project.logo_filename = lp.name
                    break
                except Exception:
                    pass
        if self.app_project.logo_bytes is None:
            from core.app_builder import generate_default_logo_bmp
            self.app_project.logo_bytes = generate_default_logo_bmp(self.app_project.app_name)

    def _open_local_app_folder(self, folder: Path):
        if not folder.is_dir():
            return
        self._loaded_app_dir = str(folder)
        self._load_local_folder_meta_and_logo(folder)

        py_candidates = [
            folder / f"{self.app_project.app_name}.py",
            folder / f"{folder.name}.py",
        ]
        py_path = next((p for p in py_candidates if p.is_file()), None)
        if py_path is None:
            py_files = sorted(folder.glob("*.py"))
            py_path = py_files[0] if py_files else None
        if py_path is None:
            messagebox.showwarning("Open App", f"No .py file found in '{folder}'.", parent=self)
            return

        meta_file = folder / "metadata.txt"
        if meta_file.is_file():
            self.editor.open_file(meta_file)
            mtab = self.editor._get_active_tab()
            if mtab is not None:
                self._project_tab_kind[mtab] = "metadata"

        self.editor.open_file(py_path)
        self._synced_tab = self.editor._get_active_tab()
        if self._synced_tab is not None:
            self._project_tab_kind[self._synced_tab] = "script"
        self.app_project.script_code = py_path.read_text(errors="replace")
        self._cache_current_app(str(folder), is_device=False, py_path=str(py_path))
        self.app_project.notify("scripter_open")
        self._refresh_app_project_tree()
        if self.on_sync_to_studio:
            self.on_sync_to_studio()
        self.console.append(
            f"[scripter] Opened app '{self.app_project.app_name}' from {folder} in UI Studio.",
            "INFO",
        )

    def _open_device_app_folder(self, remote_dir: str, code_override: Optional[str] = None, py_path_override: Optional[str] = None):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        remote_dir = remote_dir.rstrip("/") or "/"
        folder_name = remote_dir.rsplit("/", 1)[-1] or "App"

        def fetch():
            entries = self.device.walk_files(remote_dir)
            by_name = {e.name: e for e in entries if not e.is_dir}
            by_lower = {e.name.lower(): e for e in entries if not e.is_dir}
            meta_txt = ""
            if "metadata.txt" in by_lower:
                meta_txt = self.device.read_file(by_lower["metadata.txt"].path).decode("utf-8", errors="replace")

            logo_name = "logo.bmp"
            for line in meta_txt.splitlines():
                if "=" in line and line.split("=", 1)[0].strip().lower() == "logo":
                    logo_name = Path(line.split("=", 1)[1].strip()).name or "logo.bmp"
            logo_bytes = None
            for cand in (logo_name, "logo.bmp", "logo.png", "logo.jpg", "logo.jpeg"):
                ent = by_name.get(cand) or by_lower.get(cand.lower())
                if ent is not None:
                    logo_bytes = self.device.read_file(ent.path)
                    logo_name = ent.name
                    break
            if logo_bytes is None:
                img_ent = next((e for e in entries if not e.is_dir and is_image_filename(e.name)), None)
                if img_ent is not None:
                    logo_bytes = self.device.read_file(img_ent.path)
                    logo_name = img_ent.name

            app_name = folder_name
            for line in meta_txt.splitlines():
                if "=" in line and line.split("=", 1)[0].strip().lower() == "name":
                    app_name = line.split("=", 1)[1].strip() or folder_name

            if code_override is not None and py_path_override:
                py_path = py_path_override
                py_name = py_path_override.rsplit("/", 1)[-1]
                py_text = code_override
            else:
                py_entry = None
                for cand in (f"{app_name}.py", f"{folder_name}.py"):
                    if cand in by_name:
                        py_entry = by_name[cand]
                        break
                if py_entry is None:
                    py_entry = next((e for e in entries if not e.is_dir and e.name.endswith(".py")), None)
                if py_entry is None:
                    raise RuntimeError(f"No .py file found in {remote_dir}")
                py_path = py_entry.path
                py_name = py_entry.name
                py_text = self.device.read_file(py_entry.path).decode("utf-8", errors="replace")

            return {
                "folder_name": folder_name,
                "meta_txt": meta_txt,
                "logo_name": logo_name,
                "logo_bytes": logo_bytes,
                "py_path": py_path,
                "py_name": py_name,
                "py_text": py_text,
            }

        def show(res: dict):
            self._loaded_app_dir = remote_dir
            self.app_project.app_name = res["folder_name"]
            self.app_project.logo_filename = res["logo_name"]
            if res["logo_bytes"]:
                self.app_project.logo_bytes = res["logo_bytes"]
            else:
                from core.app_builder import generate_default_logo_bmp
                self.app_project.logo_bytes = generate_default_logo_bmp(self.app_project.app_name)
            if res["meta_txt"]:
                self.app_project.parse_metadata_text(res["meta_txt"], source="scripter_open")
            self.app_project.script_code = res["py_text"]

            if res["meta_txt"]:
                meta_rpath = f"{remote_dir}/metadata.txt"
                meta_tab = next(
                    (t_obj for t_obj, rp in list(self._remote_by_tab.items()) if rp == meta_rpath and t_obj in self.editor._tabs),
                    None,
                )
                if meta_tab is None:
                    self.editor.open_generated_code("[dev] metadata.txt", res["meta_txt"])
                    meta_tab = self.editor._get_active_tab()
                if meta_tab is not None:
                    meta_tab._dirty = False
                    self.editor._on_tab_modified(meta_tab)
                    self._remote_by_tab[meta_tab] = meta_rpath
                    self._project_tab_kind[meta_tab] = "metadata"

            existing_tab = None
            for t_obj, rpath in list(self._remote_by_tab.items()):
                if rpath == res["py_path"] and t_obj in self.editor._tabs:
                    existing_tab = t_obj
                    break
            if existing_tab is not None:
                self.editor.notebook_left.select(existing_tab)
                tab = existing_tab
            else:
                self.editor.open_generated_code(f"[dev] {res['py_name']}", res["py_text"])
                tab = self.editor._get_active_tab()
            if tab is not None:
                tab._dirty = False
                self.editor._on_tab_modified(tab)
                self._remote_by_tab[tab] = res["py_path"]
                self._project_tab_kind[tab] = "script"
                self._synced_tab = tab

            self._cache_current_app(remote_dir, is_device=True, py_path=res["py_path"])
            self.app_project.notify("scripter_open")
            self._refresh_app_project_tree()
            if self.on_sync_to_studio:
                self.on_sync_to_studio()
            self.console.append(
                f"[scripter] Opened device app '{self.app_project.app_name}' from {remote_dir} in UI Studio.",
                "INFO",
            )

        self._run_device_task(f"Open App {folder_name}", fetch, on_success=show)

    def save_patched_script_from_studio(self, new_code: str):
        """Apply UI Studio edits back to the synced Python Scripter tab and save it."""
        tab = getattr(self, "_synced_tab", None)
        if tab is None or tab not in self.editor._tabs:
            tab = self.editor._get_active_tab()
        if tab is None:
            messagebox.showinfo("Save Changes", "No open script tab to save changes to.", parent=self)
            return
        self.editor.notebook_left.select(tab)
        cur = tab.text.get("1.0", "end-1c")
        if cur != new_code:
            tab.text.delete("1.0", "end")
            tab.text.insert("1.0", new_code)
            tab._dirty = True
            self.editor._on_tab_modified(tab)
        self.save_active(save_as=False)

    # ── Serial Connection & Async Runner ──────────────────────────────────
    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if not ports:
            self.port_var.set("")
        elif self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def _poll_queues(self):
        """Drain background serial RX and UI callbacks safely on the Tkinter main thread."""
        if not self.winfo_exists():
            return
        chunks = []
        total_chars = 0
        while total_chars < 8192:
            try:
                chunk = self._rx_queue.get_nowait()
                chunks.append(chunk)
                total_chars += len(chunk)
            except queue.Empty:
                break
        if chunks:
            self._append_repl_raw("".join(chunks))

        for _ in range(32):
            try:
                cb = self._ui_queue.get_nowait()
                cb()
            except queue.Empty:
                break
            except Exception as e:
                log.error(f"UI queue callback error: {e}")

        self.after(30, self._poll_queues)

    def _append_repl_raw(self, text: str):
        """Append raw streamed serial text to the REPL console without extra newlines."""
        clean = text.replace("\r\n", "\n").replace("\r", "")
        self.console.configure(state="normal")
        self.console.insert("end", clean)
        self.console.see("end")
        self.console.configure(state="disabled")

    def _toggle_connect(self):
        if self.device.is_connected():
            self.device.disconnect()
            self._has_listed_once = False
            self.connect_btn.configure(text="Connect")
            self.status_lbl.configure(text="● Disconnected", foreground="#f14c4c")
            self.console.append("[scripter] Disconnected.")
            return

        port = self.port_var.get().strip()
        baud = int(self.baud_var.get() or 115200)
        if hasattr(self, "device_terminal_tab") and self.device_terminal_tab.device.is_connected():
            if self.device_terminal_tab.device.port == port:
                self.device_terminal_tab._disconnect()
        self.connect_btn.configure(state="disabled", text="Connecting...")
        self.status_lbl.configure(text=f"Connecting {port}...", foreground="#e5c07b")
        if self.on_busy:
            self.on_busy(True, f"Connecting {port}...")

        do_interrupt = bool(self.interrupt_on_connect_var.get())

        def worker():
            try:
                self.device.connect(port, baud, interrupt_on_connect=do_interrupt)
                self.device.start_stream(self._rx_queue.put)
                if do_interrupt:
                    self.device.send_raw_bytes(b"\r\n")

                def on_ok():
                    if self.on_busy:
                        self.on_busy(False, "")
                    self.connect_btn.configure(state="normal", text="Disconnect")
                    self.status_lbl.configure(text=f"● Connected: {port}", foreground="#4ec9b0")
                    mode_msg = "(sent Ctrl+C)" if do_interrupt else "(listening only)"
                    self.console.append(f"[scripter] Connected to {port} @ {baud} {mode_msg}", "INFO")
                    if do_interrupt:
                        self.after(250, self.refresh_device_files)

                self._ui_queue.put(on_ok)
            except Exception as e:
                err = str(e)
                def on_err():
                    if self.on_busy:
                        self.on_busy(False, "")
                    self.connect_btn.configure(state="normal", text="Connect")
                    self.status_lbl.configure(text="● Disconnected", foreground="#f14c4c")
                    self.console.append(f"[scripter] {err}", "ERROR")
                    messagebox.showerror("Connection Failed", err)
                self._ui_queue.put(on_err)

        threading.Thread(target=worker, daemon=True).start()

    def _run_device_task(self, label: str, fn, on_success=None, show_popup: bool = True):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        if self._busy:
            if show_popup:
                messagebox.showinfo("Device", "Another device operation is in progress.")
            return
        self._busy = True
        self.status_lbl.configure(text=f"Busy: {label}...", foreground="#e5c07b")
        if hasattr(self, "bottom_nb"):
            try:
                self.bottom_nb.tab(1, state="disabled")
            except tk.TclError:
                pass
        if self.on_busy:
            self.on_busy(True, f"{label}...")

        popup = None
        pbar = None
        if show_popup:
            # Modal progress popup on first listing / explicit interactive ops
            popup = tk.Toplevel(self)
            popup.title("Device Operation")
            popup.resizable(False, False)
            popup.transient(self.winfo_toplevel())
            popup.protocol("WM_DELETE_WINDOW", lambda: None)

            pf = ttk.Frame(popup, padding=(18, 14))
            pf.pack(fill="both", expand=True)
            ttk.Label(pf, text=f"{label}...", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 8))
            pbar = ttk.Progressbar(pf, mode="indeterminate", length=300)
            pbar.pack(fill="x", pady=(0, 6))
            pbar.start(12)
            ttk.Label(pf, text="Please wait for the device to respond.", style="Muted.TLabel").pack(anchor="w")

            popup.update_idletasks()
            root = self.winfo_toplevel()
            px = root.winfo_rootx() + max(0, (root.winfo_width() - popup.winfo_reqwidth()) // 2)
            py = root.winfo_rooty() + max(0, (root.winfo_height() - popup.winfo_reqheight()) // 2)
            popup.geometry(f"+{px}+{py}")
            popup.grab_set()

        cancelled = [False]

        def finish_ui():
            self._busy = False
            if popup is not None:
                try:
                    if pbar is not None:
                        pbar.stop()
                    popup.grab_release()
                    popup.destroy()
                except tk.TclError:
                    pass
            if hasattr(self, "bottom_nb"):
                try:
                    self.bottom_nb.tab(1, state="normal")
                except tk.TclError:
                    pass
            if self.on_busy:
                self.on_busy(False, "")
            if self.device.is_connected():
                self.status_lbl.configure(text=f"● Connected: {self.device.port}", foreground="#4ec9b0")

        if popup is not None:
            def _dismiss():
                cancelled[0] = True
                finish_ui()
            popup.protocol("WM_DELETE_WINDOW", _dismiss)

        def worker():
            try:
                res = fn()
                def done():
                    if cancelled[0]:
                        return
                    finish_ui()
                    if on_success:
                        on_success(res)
                self._ui_queue.put(done)
            except Exception as e:
                err = str(e)
                log.error(f"Device task '{label}' failed: {err}")
                def fail():
                    if cancelled[0]:
                        return
                    finish_ui()
                    self.console.append(f"[{label}] {err}", "ERROR")
                    messagebox.showerror(label, err)
                self._ui_queue.put(fail)

        threading.Thread(target=worker, daemon=True).start()

    # ── Device File Browsing & Search ─────────────────────────────────────
    def refresh_device_files(self, show_popup: Optional[bool] = None):
        if show_popup is None:
            show_popup = not getattr(self, "_has_listed_once", False)
        self._run_device_task(
            "Listing device files",
            lambda: self.device.walk_files("/"),
            on_success=self._on_device_files_loaded,
            show_popup=show_popup,
        )

    def _on_device_files_loaded(self, entries: list[DeviceEntry]):
        self._has_listed_once = True
        self._device_entries = entries
        self._render_device_tree()

    def _schedule_device_tree_render(self):
        if getattr(self, "_search_after_id", None) is not None:
            self.after_cancel(self._search_after_id)
        self._search_after_id = self.after(180, self._render_device_tree)

    def _render_device_tree(self):
        self.device_tree.delete(*self.device_tree.get_children())
        self._tree_paths.clear()
        query = self.search_var.get().strip().lower()

        if query:
            matched = [e for e in self._device_entries if query in e.path.lower()]
            visible_dirs = set()
            for e in matched:
                parts = [p for p in e.path.strip("/").split("/") if p]
                for i in range(1, len(parts)):
                    visible_dirs.add("/" + "/".join(parts[:i]))
            entries = [
                e for e in self._device_entries
                if e in matched or (e.is_dir and e.path in visible_dirs)
            ]
        else:
            entries = list(self._device_entries)

        # Sort by depth, folders before files, then alphabetically
        entries.sort(key=lambda e: (e.path.count("/"), not e.is_dir, e.name.lower()))

        folder_iids: dict[str, str] = {"/": ""}
        for entry in entries:
            parent_path = entry.path.rsplit("/", 1)[0] or "/"
            parent_iid = folder_iids.get(parent_path, "")
            icon = "📁" if entry.is_dir else "📄"
            sz = "" if entry.is_dir else f"{entry.size} B"
            iid = self.device_tree.insert(
                parent_iid, "end",
                text=f"{icon} {entry.name}",
                values=(sz,),
                open=bool(query),
            )
            self._tree_paths[iid] = entry
            if entry.is_dir:
                folder_iids[entry.path] = iid

    def _selected_entry(self):
        sel = self.device_tree.selection()
        if not sel:
            return None
        return self._tree_paths.get(sel[0])

    def _on_device_double_click(self, event=None):
        entry = self._selected_entry()
        if entry and not entry.is_dir:
            self._open_device_file(entry.path)

    # ── This Computer (Thonny-style local file browser) ───────────────────
    def _refresh_local_tree(self):
        if not hasattr(self, "local_tree"):
            return
        self.local_tree.delete(*self.local_tree.get_children())
        self._local_tree_paths.clear()
        cur = Path(self._local_dir_var.get() or str(Path.home()))
        if not cur.is_dir():
            cur = Path.home()
            self._local_dir_var.set(str(cur))
        try:
            items = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            items = []
        for p in items:
            if p.name.startswith("."):
                continue
            icon = "📁" if p.is_dir() else "📄"
            iid = self.local_tree.insert("", "end", text=f"{icon} {p.name}")
            self._local_tree_paths[iid] = p

    def _local_up(self):
        cur = Path(self._local_dir_var.get() or str(Path.home()))
        parent = cur.parent
        if parent != cur:
            self._local_dir_var.set(str(parent))
            self._refresh_local_tree()

    def _local_home(self):
        self._local_dir_var.set(str(Path.home()))
        self._refresh_local_tree()

    def _browse_local_dir(self):
        d = ask_directory(parent=self, title="Select Local Folder", initialdir=self._local_dir_var.get())
        if d:
            self._local_dir_var.set(d)
            self._refresh_local_tree()

    def _on_local_double_click(self, event=None):
        sel = self.local_tree.selection()
        if not sel:
            return
        p = self._local_tree_paths.get(sel[0])
        if not p:
            return
        if p.is_dir():
            self._local_dir_var.set(str(p))
            self._refresh_local_tree()
        elif is_image_filename(p.name):
            self._open_local_image(p)
        else:
            self._open_local_in_editor(p)

    def _open_local_in_editor(self, p: Path):
        if self.editor.open_file(p) is False:
            self.console.append(f"[scripter] '{p.name}' is already opened (skipped).", "INFO")

    def _on_local_right_click(self, event):
        iid = self.local_tree.identify_row(event.y)
        if iid:
            self.local_tree.selection_set(iid)
        p = self._local_tree_paths.get(iid) if iid else None
        sel_dev = self._selected_entry()
        dev_dir = (
            sel_dev.path if (sel_dev and sel_dev.is_dir)
            else (sel_dev.path.rsplit("/", 1)[0] or "/" if sel_dev else "/")
        )
        menu = tk.Menu(self, tearoff=0)
        if p and p.is_file():
            menu.add_command(label="Open in Editor", command=lambda: self._open_local_in_editor(p))
            menu.add_command(
                label=f"Upload to {dev_dir}",
                command=lambda: self._upload_single_local_file(p, dev_dir),
            )
        elif p and p.is_dir():
            menu.add_command(
                label="Open Folder",
                command=lambda: (self._local_dir_var.set(str(p)), self._refresh_local_tree()),
            )
            menu.add_command(
                label="Open App in UI Editor",
                command=lambda: self._open_local_app_folder(p),
            )
        menu.add_separator()
        menu.add_command(label="New file...", command=self._new_local_file)
        menu.add_command(label="New directory...", command=self._new_local_dir)
        if p:
            menu.add_command(label="Delete", command=lambda: self._delete_local_path(p))
            menu.add_separator()
            menu.add_command(label="Properties", command=lambda: self._show_local_properties(p))
        menu.tk_popup(event.x_root, event.y_root)

    def _upload_single_local_file(self, local_path: Path, target_dir: str):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        remote_path = f"{target_dir.rstrip('/')}/{local_path.name}" if target_dir != "/" else f"/{local_path.name}"

        def work():
            self.device.write_file(remote_path, local_path.read_bytes())
            return remote_path

        def done(rp: str):
            self.console.append(f"[scripter] Uploaded {local_path.name} -> {rp}", "INFO")
            self.refresh_device_files()

        self._run_device_task(f"Upload {local_path.name}", work, on_success=done)

    def _new_local_file(self):
        name = simpledialog.askstring("New File", "File name:", parent=self)
        if not name:
            return
        p = Path(self._local_dir_var.get()) / name.strip()
        try:
            p.touch(exist_ok=False)
            self._refresh_local_tree()
            self.editor.open_file(p)
        except OSError as e:
            messagebox.showerror("New File Failed", str(e), parent=self)

    def _new_local_dir(self):
        name = simpledialog.askstring("New Directory", "Directory name:", parent=self)
        if not name:
            return
        p = Path(self._local_dir_var.get()) / name.strip()
        try:
            p.mkdir(parents=False, exist_ok=False)
            self._refresh_local_tree()
        except OSError as e:
            messagebox.showerror("New Directory Failed", str(e), parent=self)

    def _delete_local_path(self, p: Path):
        if not messagebox.askyesno("Delete", f"Delete {p.name} from computer?", parent=self):
            return
        try:
            if p.is_dir():
                import shutil
                shutil.rmtree(p)
            else:
                p.unlink()
            self._refresh_local_tree()
        except OSError as e:
            messagebox.showerror("Delete Failed", str(e), parent=self)

    def _show_local_properties(self, p: Path):
        try:
            st = p.stat()
            kind = "Directory" if p.is_dir() else "File"
            messagebox.showinfo(
                "Properties",
                f"Name: {p.name}\nPath: {p}\nType: {kind}\nSize: {st.st_size} B",
                parent=self,
            )
        except OSError as e:
            messagebox.showerror("Properties", str(e), parent=self)

    def _on_device_right_click(self, event):
        iid = self.device_tree.identify_row(event.y)
        if iid:
            self.device_tree.selection_set(iid)
        entry = self._selected_entry()
        local_dir = self._local_dir_var.get() or str(Path.home())
        target_dir = (
            entry.path if (entry and entry.is_dir)
            else (entry.path.rsplit("/", 1)[0] or "/" if entry else "/")
        )
        menu = tk.Menu(self, tearoff=0)
        if entry and not entry.is_dir:
            menu.add_command(label="Open in Editor", command=lambda: self._open_device_file(entry.path))
            menu.add_separator()
            menu.add_command(
                label=f"Download to {local_dir}",
                command=lambda: self._download_entry_to_dir(entry, Path(local_dir)),
            )
            menu.add_command(label="Download As...", command=lambda: self._download_entry(entry))
        elif entry and entry.is_dir:
            menu.add_command(
                label="Open App in UI Editor",
                command=lambda: self._open_device_app_folder(entry.path),
            )
            menu.add_separator()
        menu.add_command(label="New file...", command=lambda: self._new_device_file(target_dir))
        menu.add_command(label="New directory...", command=lambda: self._new_device_dir(target_dir))
        if entry:
            menu.add_command(label="Delete", command=lambda: self._delete_device_entry(entry))
            menu.add_separator()
            menu.add_command(label="Properties", command=lambda: self._show_device_properties(entry))
        else:
            menu.add_separator()
        menu.add_command(label=f"Upload Files to {target_dir}...", command=lambda: self._upload_files(target_dir))
        menu.add_command(label="Download All from Device...", command=self._download_all_from_device)
        menu.tk_popup(event.x_root, event.y_root)

    def _download_entry_to_dir(self, entry: DeviceEntry, dest_dir: Path):
        dest = dest_dir / entry.name

        def work():
            return self.device.read_file(entry.path)

        def done(data: bytes):
            dest.write_bytes(data)
            self.console.append(f"[scripter] Downloaded {entry.path} -> {dest}", "INFO")
            self._refresh_local_tree()

        self._run_device_task(f"Download {entry.name}", work, on_success=done)

    def _new_device_file(self, parent_dir: str):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        name = simpledialog.askstring("New Device File", f"File name in {parent_dir}:", parent=self)
        if not name:
            return
        name = name.strip().lstrip("/")
        remote_path = f"{parent_dir.rstrip('/')}/{name}" if parent_dir != "/" else f"/{name}"

        def work():
            self.device.write_file(remote_path, b"")
            return remote_path

        def done(rp: str):
            self.console.append(f"[scripter] Created {rp} on device", "INFO")
            self.refresh_device_files()
            self._open_device_file(rp)

        self._run_device_task(f"Create {remote_path}", work, on_success=done)

    def _new_device_dir(self, parent_dir: str):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        name = simpledialog.askstring("New Device Directory", f"Folder name in {parent_dir}:", parent=self)
        if not name:
            return
        name = name.strip().strip("/")
        remote_dir = f"{parent_dir.rstrip('/')}/{name}" if parent_dir != "/" else f"/{name}"

        def work():
            self.device.mkdirs(remote_dir)
            return remote_dir

        def done(rd: str):
            self.console.append(f"[scripter] Created directory {rd} on device", "INFO")
            self.refresh_device_files()

        self._run_device_task(f"Mkdir {remote_dir}", work, on_success=done)

    def _show_device_properties(self, entry: DeviceEntry):
        kind = "Directory" if entry.is_dir else "File"
        messagebox.showinfo(
            "Properties",
            f"Name: {entry.name}\nPath: {entry.path}\nType: {kind}\nSize: {entry.size} B",
            parent=self,
        )

    # ── Open / Save / Upload / Download / Backup All ──────────────────────
    def save_active(self, save_as: bool = False):
        """Ctrl+S handler: save only if modified, to bound target or ask where to save."""
        tab = self.editor._get_active_tab()
        if not tab:
            return
        if not save_as and (tab in self._remote_by_tab or tab.file_path):
            if not tab.is_dirty():
                name = tab.display_name()
                self.console.append(f"[scripter] No changes to save in '{name}'.")
                return
            if tab in self._remote_by_tab:
                self._save_active_to_device(prompt_path=False)
                return
            if tab.file_path:
                self.editor.save_active(save_as=False)
                return

        # Ask where to save: Zeno OS Device or This Computer
        choice = self._ask_save_target()
        if choice == "device":
            self._save_active_to_device(prompt_path=True)
        elif choice == "computer":
            self.editor.save_active(save_as=True)

    def _ask_save_target(self) -> str:
        win = tk.Toplevel(self)
        win.title("Save Where?")
        win.geometry("360x140")
        win.resizable(False, False)
        win.transient(self.winfo_toplevel())
        win.grab_set()

        res = [""]
        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm, text="Where would you like to save this file?",
            font=("Segoe UI", 10, "bold"),
        ).pack(pady=(0, 14))

        btns = ttk.Frame(frm)
        btns.pack(fill="x")

        def choose(val: str):
            res[0] = val
            win.destroy()

        ttk.Button(btns, text="Zeno OS Device", style="Accent.TButton",
                   command=lambda: choose("device")).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ttk.Button(btns, text="This Computer",
                   command=lambda: choose("computer")).pack(side="left", expand=True, fill="x", padx=4)
        ttk.Button(btns, text="Cancel",
                   command=lambda: choose("")).pack(side="left", padx=(4, 0))

        self.wait_window(win)
        return res[0]

    def _open_local_file(self):
        path = ask_open_file(
            parent=self,
            title="Open File",
            filetypes=[
                ("Python & Images", "*.py *.png *.jpg *.jpeg *.bmp *.gif"),
                ("Python files", "*.py"),
                ("Images", "*.png *.jpg *.jpeg *.bmp *.gif"),
                ("All files", "*.*"),
            ],
        )
        if path:
            p = Path(path)
            if is_image_filename(p.name):
                self._open_local_image(p)
            else:
                self._open_local_in_editor(p)

    def _apply_viewer_logo(self, bmp_bytes: bytes, filename: str):
        self.app_project.logo_bytes = bmp_bytes
        self.app_project.logo_filename = filename or "logo.bmp"
        self.app_project.notify("scripter")
        self._refresh_app_project_tree()

    def _open_local_image(self, path: Path):
        try:
            data = path.read_bytes()
        except Exception as e:
            messagebox.showerror("Open Image", f"Could not read '{path}':\n{e}", parent=self)
            return
        cache = getattr(self, "_image_cache", None)
        if cache is None:
            self._image_cache = {}
        self._image_cache[str(path)] = data
        ImageViewerDialog(
            self,
            image_bytes=data,
            filename=path.name,
            source_label=str(path),
            on_use_as_logo=self._apply_viewer_logo,
        )

    def _on_tree_hover(self, event, is_device: bool):
        tree = self.device_tree if is_device else self.local_tree
        iid = tree.identify_row(event.y)
        if not iid:
            self._hide_hover_preview()
            return
        if is_device:
            entry = self._tree_paths.get(iid)
            if not entry or entry.is_dir or not is_image_filename(entry.name):
                self._hide_hover_preview()
                return
            key = f"dev:{entry.path}"
            raw = getattr(self, "_image_cache", {}).get(entry.path)
            label = entry.name
        else:
            p = self._local_tree_paths.get(iid)
            if not p or p.is_dir() or not is_image_filename(p.name):
                self._hide_hover_preview()
                return
            key = f"loc:{p}"
            cache = getattr(self, "_image_cache", None)
            if cache is None:
                self._image_cache = {}
                cache = self._image_cache
            raw = cache.get(str(p))
            if raw is None:
                try:
                    if p.stat().st_size <= 2 * 1024 * 1024:
                        raw = p.read_bytes()
                        cache[str(p)] = raw
                except Exception:
                    raw = None
            label = p.name

        if getattr(self, "_hover_key", None) == key and getattr(self, "_hover_tip", None):
            try:
                self._hover_tip.geometry(f"+{event.x_root + 16}+{event.y_root + 12}")
            except Exception:
                pass
            return

        self._hide_hover_preview()
        self._hover_key = key
        t = IDE_THEMES[get_ide_theme()]
        tip = tk.Toplevel(self)
        tip.overrideredirect(True)
        tip.configure(bg=t["border"], padx=1, pady=1)
        inner = tk.Frame(tip, bg=t["panel"], padx=6, pady=6)
        inner.pack()
        if raw:
            try:
                import io
                from PIL import Image, ImageTk
                img = Image.open(io.BytesIO(raw))
                img.thumbnail((56, 56), Image.NEAREST if max(img.size) <= 64 else Image.LANCZOS)
                self._hover_tk = ImageTk.PhotoImage(img)
                tk.Label(inner, image=self._hover_tk, bg=t["panel"]).pack()
            except Exception:
                pass
        tk.Label(inner, text=label, bg=t["panel"], fg=t["fg"], font=("Segoe UI", 8)).pack(pady=(2, 0))
        tip.geometry(f"+{event.x_root + 16}+{event.y_root + 12}")
        self._hover_tip = tip

    def _hide_hover_preview(self):
        self._hover_key = None
        tip = getattr(self, "_hover_tip", None)
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass
            self._hover_tip = None

    def _open_device_file(self, remote_path: str):
        if is_image_filename(remote_path):
            def fetch_img():
                return self.device.read_file(remote_path)

            def show_img(data: bytes):
                if not hasattr(self, "_image_cache"):
                    self._image_cache = {}
                self._image_cache[remote_path] = data
                name = remote_path.rsplit("/", 1)[-1] or remote_path
                ImageViewerDialog(
                    self,
                    image_bytes=data,
                    filename=name,
                    source_label=remote_path,
                    on_use_as_logo=self._apply_viewer_logo,
                )
                self.console.append(f"[scripter] Opened image {remote_path} from device", "INFO")

            self._run_device_task(f"View {remote_path}", fetch_img, on_success=show_img)
            return

        # Reuse existing tab if this device file is already open
        for tab, rpath in list(self._remote_by_tab.items()):
            if rpath == remote_path and tab in self.editor._tabs:
                self.editor.notebook_left.select(tab)
                self.console.append(f"[scripter] '{remote_path}' is already opened (skipped).", "INFO")
                return

        def fetch():
            data = self.device.read_file(remote_path)
            return data.decode("utf-8", errors="replace")

        def show(text: str):
            name = remote_path.rsplit("/", 1)[-1] or remote_path
            self.editor.open_generated_code(f"[dev] {name}", text)
            tab = self.editor._get_active_tab()
            if tab is not None:
                tab._dirty = False
                self.editor._on_tab_modified(tab)
                self._remote_by_tab[tab] = remote_path
            self.console.append(f"[scripter] Opened {remote_path} from device", "INFO")

        self._run_device_task(f"Open {remote_path}", fetch, on_success=show)

    def _ask_device_save_path(self, default_path: str) -> str:
        """Device folder-browser dialog showing the same nested folders as Device Files."""
        win = tk.Toplevel(self)
        win.title("Save to Zeno OS Device")
        win.geometry("460x440")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)

        default_dir = default_path.rsplit("/", 1)[0] or "/"
        default_name = default_path.rsplit("/", 1)[-1] or "main.py"
        if default_name.startswith("[dev] "):
            default_name = default_name[6:]

        dir_var = tk.StringVar(value=default_dir)
        name_var = tk.StringVar(value=default_name)
        result = [""]

        # Top: current target folder + New Folder button
        top = ttk.Frame(win, padding=(10, 10, 10, 4))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Folder:").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Entry(top, textvariable=dir_var).grid(row=0, column=1, sticky="ew")

        def new_folder():
            sub = simpledialog.askstring("New Folder", "Folder name:", parent=win)
            if not sub:
                return
            base = dir_var.get().strip().rstrip("/")
            new_p = f"{base}/{sub.strip('/')}" if base else f"/{sub.strip('/')}"
            dir_var.set(new_p)
            iid = tree.insert(folder_iids.get(base or "/", root_iid), "end", text=f"📁 {sub.strip('/')}", open=True)
            path_by_iid[iid] = new_p
            folder_iids[new_p] = iid
            tree.selection_set(iid)

        ttk.Button(top, text="+ Folder", command=new_folder).grid(row=0, column=2, padx=(6, 0))

        # Middle: collapsible nested folder tree
        tree_frm = ttk.Frame(win, padding=(10, 4))
        tree_frm.grid(row=1, column=0, sticky="nsew")
        tree_frm.rowconfigure(0, weight=1)
        tree_frm.columnconfigure(0, weight=1)

        tree = ttk.Treeview(tree_frm, show="tree")
        tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tree_frm, orient="vertical", command=tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=sb.set)

        root_iid = tree.insert("", "end", text="📁 / (Device Root)", open=True)
        path_by_iid: dict[str, str] = {root_iid: "/"}
        folder_iids: dict[str, str] = {"/": root_iid}

        dirs = [e for e in self._device_entries if e.is_dir]
        dirs.sort(key=lambda e: (e.path.count("/"), e.name.lower()))
        for d in dirs:
            p_path = d.path.rsplit("/", 1)[0] or "/"
            p_iid = folder_iids.get(p_path, root_iid)
            iid = tree.insert(p_iid, "end", text=f"📁 {d.name}", open=False)
            path_by_iid[iid] = d.path
            folder_iids[d.path] = iid

        if default_dir in folder_iids:
            sel_iid = folder_iids[default_dir]
            tree.selection_set(sel_iid)
            tree.see(sel_iid)

        def on_tree_sel(event=None):
            sel = tree.selection()
            if sel and sel[0] in path_by_iid:
                dir_var.set(path_by_iid[sel[0]])

        tree.bind("<<TreeviewSelect>>", on_tree_sel)

        # Bottom: Filename + Save/Cancel
        bot = ttk.Frame(win, padding=(10, 6, 10, 10))
        bot.grid(row=2, column=0, sticky="ew")
        bot.columnconfigure(1, weight=1)
        ttk.Label(bot, text="File name:").grid(row=0, column=0, sticky="w", padx=(0, 6))
        name_ent = ttk.Entry(bot, textvariable=name_var)
        name_ent.grid(row=0, column=1, sticky="ew")
        name_ent.focus_set()

        btns = ttk.Frame(bot)
        btns.grid(row=1, column=0, columnspan=2, sticky="e", pady=(10, 0))

        def do_save():
            d = dir_var.get().strip().rstrip("/")
            n = name_var.get().strip().lstrip("/")
            if not n:
                messagebox.showwarning("Save", "Please enter a file name.", parent=win)
                return
            if d and d.rsplit("/", 1)[-1].endswith((".py", ".txt", ".json", ".bmp", ".png", ".jpg")):
                if not messagebox.askyesno(
                    "Confirm Folder",
                    f"The selected folder '{d}' ends with a file extension.\nSave '{n}' inside it anyway?",
                    parent=win,
                ):
                    return
            result[0] = f"{d}/{n}" if d else f"/{n}"
            win.destroy()

        name_ent.bind("<Return>", lambda *_: do_save())
        ttk.Button(btns, text="Cancel", command=win.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Save to Device", style="Accent.TButton", command=do_save).pack(side="right")

        self.wait_window(win)
        return result[0]

    def _save_active_to_device(self, prompt_path: bool = True):
        tab = self.editor._get_active_tab()
        if not tab:
            messagebox.showinfo("Save to Device", "No open script tab.")
            return
        existing_remote = self._remote_by_tab.get(tab)
        if existing_remote and not prompt_path:
            remote_path = existing_remote
        else:
            ct = tab.custom_title or "main.py"
            if ct.startswith("[dev] "):
                ct = ct[6:]
            default_remote = existing_remote or (
                f"/{Path(tab.file_path).name}" if tab.file_path else f"/{ct}"
            )
            remote_path = self._ask_device_save_path(default_remote)
            if not remote_path:
                return
        if not remote_path.startswith("/"):
            remote_path = "/" + remote_path
        content = tab.text.get("1.0", "end-1c").encode("utf-8")

        def upload():
            self.device.write_file(remote_path, content)
            return remote_path

        def done(rp: str):
            self._remote_by_tab[tab] = rp
            tab.custom_title = f"[dev] {rp.rsplit('/', 1)[-1]}"
            tab._dirty = False
            self.editor._on_tab_modified(tab)
            self.console.append(f"[scripter] Saved to device: {rp}", "INFO")
            self.refresh_device_files()

        self._run_device_task(f"Save {remote_path}", upload, on_success=done)

    def _upload_files(self, target_dir: str = None):
        if target_dir is None:
            target_dir = simpledialog.askstring(
                "Upload to Device", "Target directory on device:", initialvalue="/", parent=self
            )
            if not target_dir:
                return
        if not target_dir.startswith("/"):
            target_dir = "/" + target_dir

        files = ask_open_files(parent=self, title="Select File(s) to Upload")
        if not files:
            return

        def upload():
            count = 0
            for f in files:
                p = Path(f)
                remote = (target_dir.rstrip("/") + "/" + p.name) if target_dir != "/" else ("/" + p.name)
                self.device.write_file(remote, p.read_bytes())
                count += 1
            return count

        def done(count: int):
            self.console.append(f"[scripter] Uploaded {count} file(s) to {target_dir}", "INFO")
            self.refresh_device_files()

        self._run_device_task("Uploading files", upload, on_success=done)

    def _download_selected(self):
        entry = self._selected_entry()
        if not entry or entry.is_dir:
            messagebox.showinfo("Download", "Select a file from the Device Files list.")
            return
        self._download_entry(entry)

    def _download_entry(self, entry: DeviceEntry):
        dest = ask_save_file(
            parent=self,
            title=f"Save {entry.name} to Computer",
            initialfile=entry.name,
        )
        if not dest:
            return

        def fetch():
            data = self.device.read_file(entry.path)
            Path(dest).write_bytes(data)
            return len(data)

        def done(nbytes: int):
            self.console.append(f"[scripter] Downloaded {entry.path} ({nbytes} B) -> {dest}", "INFO")

        self._run_device_task(f"Download {entry.name}", fetch, on_success=done)

    def _download_all_from_device(self):
        dest_dir = ask_directory(parent=self, title="Select Folder to Save All Device Files")
        if not dest_dir:
            return

        def progress(idx: int, total: int, rpath: str):
            self.after(0, lambda: self.console.append(f"[backup {idx}/{total}] {rpath}"))

        def backup():
            return self.device.download_all(Path(dest_dir), root="/", on_progress=progress)

        def done(count: int):
            self.console.append(f"[scripter] Downloaded all {count} file(s) to {dest_dir}", "INFO")
            messagebox.showinfo("Download Complete", f"Saved {count} file(s) from device to:\n{dest_dir}")

        self._run_device_task("Download All", backup, on_success=done)

    def _delete_device_entry(self, entry: DeviceEntry):
        if not messagebox.askyesno("Delete from Device", f"Permanently delete '{entry.path}' from device?"):
            return
        self._run_device_task(
            f"Delete {entry.path}",
            lambda: self.device.delete_path(entry.path),
            on_success=lambda _: (
                self.console.append(f"[scripter] Deleted {entry.path}", "WARNING"),
                self.refresh_device_files(),
            ),
        )

    # ── Execution & REPL (Thonny-style live Shell) ────────────────────────
    def _run_simulator(self):
        tab = self.editor._get_active_tab()
        if tab is None:
            messagebox.showinfo("Simulate", "Open or write a Zeno OS Python script first.", parent=self)
            return
        code = tab.text.get("1.0", "end-1c")
        title = Path(tab.path).name if tab.path else "Script"
        gfx_dir = get_repo_path() / "ports" / "esp32" / "modules"
        ZenoSimulatorWindow(
            self,
            title=title,
            code=code,
            graphics_dir=gfx_dir if gfx_dir.is_dir() else None,
        )

    def _run_active_on_device(self):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        tab = self.editor._get_active_tab()
        if not tab:
            return
        code = tab.text.get("1.0", "end-1c")
        self.console.append("\n[scripter] Running script on device (Ctrl+C to stop)...", "INFO")
        threading.Thread(
            target=lambda: self._run_paste_bg(code),
            daemon=True,
        ).start()

    def _run_paste_bg(self, code: str):
        try:
            self.device.run_paste_mode(code)
        except Exception as e:
            err = str(e)
            self.after(0, lambda msg=err: self.console.append(f"[run error] {msg}", "ERROR"))

    def _send_repl_line(self, event=None):
        line = self.repl_entry.get()
        self.repl_entry.delete(0, "end")
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        try:
            self.device.send_repl_line(line)
        except Exception as e:
            self.console.append(f"[REPL error] {e}", "ERROR")

    def _open_logo_editor(self):
        dlg = LogoEditorDialog(
            self,
            app_name=self.app_project.app_name,
            initial_bmp=self.app_project.logo_bytes,
            initial_filename=self.app_project.logo_filename,
        )
        self.wait_window(dlg)
        if getattr(dlg, "result_bmp", None):
            self.app_project.logo_bytes = dlg.result_bmp
            self.app_project.logo_filename = getattr(dlg, "result_filename", "logo.bmp")
            self.app_project.notify("scripter")

    def _open_app_builder(self):
        tab = self.editor._get_active_tab()
        code = tab.text.get("1.0", "end-1c") if tab else self.app_project.script_code
        if not code.strip():
            messagebox.showinfo("Build App", "Open or write a Python app script first.")
            return
        default_name = (
            Path(tab.file_path).stem
            if (tab and tab.file_path)
            else self.app_project.app_name
        )
        AppDeployDialog(
            self,
            app_name=default_name,
            code=code,
            logo_bmp=self.app_project.logo_bytes,
            logo_filename=self.app_project.logo_filename,
            device=self.device,
            on_logo_updated=lambda b, fn="logo.bmp": (
                setattr(self.app_project, "logo_bytes", b),
                setattr(self.app_project, "logo_filename", fn),
                self.app_project.notify("scripter"),
            ),
        )

    def _send_interrupt(self):
        if not self.device.is_connected():
            return
        try:
            self.device.interrupt()
            self.console.append("[scripter] Sent KeyboardInterrupt (Ctrl+C).", "INFO")
        except Exception as e:
            self.console.append(f"[scripter] Interrupt failed: {e}", "ERROR")

    def _hard_reset(self):
        if not self.device.is_connected():
            return
        try:
            self.device.hard_reset()
            self.console.append("[scripter] Sent Hard Reset (machine.reset()). Reconnect once board boots.", "INFO")
            self.device.disconnect()
            self.connect_btn.configure(text="Connect")
            self.status_lbl.configure(text="● Disconnected (rebooting)", foreground="#e5c07b")
        except Exception as e:
            self.console.append(f"[scripter] Hard Reset failed: {e}", "ERROR")
