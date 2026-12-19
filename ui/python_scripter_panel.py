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

import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path

from core.device_manager import MicroPythonDevice, DeviceEntry, DeviceError
from core.logging_util import get_logger
from core.native_dialogs import ask_open_file, ask_open_files, ask_save_file, ask_directory
from ui.editor import EditorPanel
from ui.console_panel import ScrollingText, DeviceTerminalTab, list_serial_ports
from ui.app_deploy_dialog import AppDeployDialog
from ui.logo_editor_dialog import LogoEditorDialog

log = get_logger("python_scripter")


class PythonScripterPanel(ttk.Frame):
    """Dedicated MicroPython scripting & device file-management workspace."""

    def __init__(self, parent, on_busy=None):
        super().__init__(parent)
        self.on_busy = on_busy
        self.device = MicroPythonDevice()
        self._device_entries: list[DeviceEntry] = []
        self._tree_paths: dict[str, DeviceEntry] = {}
        self._remote_by_tab: dict[object, str] = {}
        self._busy = False
        self._rx_queue: queue.Queue[str] = queue.Queue()
        self._ui_queue: queue.Queue[callable] = queue.Queue()

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        self._build_toolbar()
        self._build_body()
        self.after(30, self._poll_queues)

    # ── Top Toolbar (Clean 2-row layout) ──────────────────────────────────
    def _build_toolbar(self):
        container = ttk.Frame(self, padding=(6, 4))
        container.grid(row=0, column=0, sticky="ew")

        # Row 1: Device connection & Execution
        row1 = ttk.Frame(container)
        row1.pack(fill="x", pady=(0, 3))

        ttk.Label(row1, text="Port:").pack(side="left")
        self.port_var = tk.StringVar(value=list_serial_ports()[0])
        self.port_combo = ttk.Combobox(
            row1, textvariable=self.port_var, values=list_serial_ports(), width=15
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

        ttk.Separator(row1, orient="vertical").pack(side="left", fill="y", padx=6)

        ttk.Button(row1, text="▶ Run on Device (F5)", command=self._run_active_on_device).pack(side="left", padx=2)
        ttk.Button(row1, text="Interrupt (Ctrl+C)", command=self._send_interrupt).pack(side="left", padx=2)
        ttk.Button(row1, text="Hard Reset", command=self._hard_reset).pack(side="left", padx=2)

        self.status_lbl = ttk.Label(row1, text="● Disconnected", foreground="#f14c4c")
        self.status_lbl.pack(side="right", padx=6)

        # Row 2: Script files, Device transfer & App Packaging
        row2 = ttk.Frame(container)
        row2.pack(fill="x")

        ttk.Button(row2, text="New Script", command=lambda: self.editor.new_file()).pack(side="left", padx=2)
        ttk.Button(row2, text="Open...", command=self._open_local_file).pack(side="left", padx=2)
        ttk.Button(row2, text="Save (Ctrl+S)", command=lambda: self.save_active()).pack(side="left", padx=2)
        ttk.Button(row2, text="Save to Device...", command=lambda: self._save_active_to_device(prompt_path=True)).pack(side="left", padx=2)

        ttk.Separator(row2, orient="vertical").pack(side="left", fill="y", padx=6)

        ttk.Button(row2, text="Upload Files...", command=self._upload_files).pack(side="left", padx=2)
        ttk.Button(row2, text="Download All...", command=self._download_all_from_device).pack(side="left", padx=2)

        ttk.Button(row2, text="Build & Deploy App...", style="Accent.TButton", command=self._open_app_builder).pack(side="right", padx=2)
        ttk.Button(row2, text="Edit Logo (50×50)...", command=self._open_logo_editor).pack(side="right", padx=2)

    # ── Body: Device Explorer (Left) | Editor + REPL (Right) ──────────────
    def _build_body(self):
        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew")

        # Left: Device Files + Search
        left = ttk.Frame(paned, width=290)
        paned.add(left, weight=1)
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)

        hdr = ttk.Frame(left)
        hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 2))
        ttk.Label(hdr, text="DEVICE FILES", font=("Segoe UI", 9, "bold")).pack(side="left")
        ttk.Button(hdr, text="Refresh", command=self.refresh_device_files).pack(side="right", padx=2)
        ttk.Button(hdr, text="Download", command=self._download_selected).pack(side="right", padx=2)

        search_row = ttk.Frame(left)
        search_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="Search:").grid(row=0, column=0, padx=(0, 4))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._render_device_tree())
        ttk.Entry(search_row, textvariable=self.search_var).grid(row=0, column=1, sticky="ew")

        self.device_tree = ttk.Treeview(left, columns=("size",), show="tree headings")
        self.device_tree.heading("#0", text="Name")
        self.device_tree.heading("size", text="Size")
        self.device_tree.column("#0", width=210)
        self.device_tree.column("size", width=65, anchor="e")
        self.device_tree.grid(row=2, column=0, sticky="nsew", padx=(6, 0), pady=(0, 6))

        vsb = ttk.Scrollbar(left, orient="vertical", command=self.device_tree.yview)
        vsb.grid(row=2, column=1, sticky="ns", pady=(0, 6))
        self.device_tree.configure(yscrollcommand=vsb.set)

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
            self.bottom_nb, port_provider=lambda: self.port_var.get()
        )
        self.bottom_nb.add(repl_frame, text="MicroPython REPL")
        self.bottom_nb.add(self.device_terminal_tab, text="Device Terminal")
        self.bottom_nb.bind("<<NotebookTabChanged>>", self._on_bottom_tab_changed)

    def _on_bottom_tab_changed(self, event=None):
        if self.bottom_nb.select() == str(self.device_terminal_tab):
            self.device_terminal_tab.on_activated()

    # ── Public helper for UI Studio handoff ───────────────────────────────
    def open_generated_code(self, title: str, code: str):
        self.editor.open_generated_code(title, code)

    # ── Serial Connection & Async Runner ──────────────────────────────────
    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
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
            self.connect_btn.configure(text="Connect")
            self.status_lbl.configure(text="● Disconnected", foreground="#f14c4c")
            self.console.append("[scripter] Disconnected.")
            return

        port = self.port_var.get().strip()
        baud = int(self.baud_var.get() or 115200)
        self.connect_btn.configure(state="disabled", text="Connecting...")
        self.status_lbl.configure(text=f"Connecting {port}...", foreground="#e5c07b")
        if self.on_busy:
            self.on_busy(True, f"Connecting {port}...")

        def worker():
            try:
                self.device.connect(port, baud)
                self.device.start_stream(self._rx_queue.put)
                self.device.send_raw_bytes(b"\r\n")

                def on_ok():
                    if self.on_busy:
                        self.on_busy(False, "")
                    self.connect_btn.configure(state="normal", text="Disconnect")
                    self.status_lbl.configure(text=f"● Connected: {port}", foreground="#4ec9b0")
                    self.console.append(f"[scripter] Connected to {port} @ {baud} (sent Ctrl+C)", "INFO")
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

    def _run_device_task(self, label: str, fn, on_success=None):
        if not self.device.is_connected():
            messagebox.showwarning("Device", "Connect to a MicroPython device first.")
            return
        if self._busy:
            messagebox.showinfo("Device", "Another device operation is in progress.")
            return
        self._busy = True
        self.status_lbl.configure(text=f"Busy: {label}...", foreground="#e5c07b")
        if self.on_busy:
            self.on_busy(True, f"{label}...")

        def worker():
            try:
                res = fn()
                def done():
                    self._busy = False
                    if self.on_busy:
                        self.on_busy(False, "")
                    if self.device.is_connected():
                        self.status_lbl.configure(text=f"● Connected: {self.device.port}", foreground="#4ec9b0")
                    if on_success:
                        on_success(res)
                self._ui_queue.put(done)
            except Exception as e:
                err = str(e)
                log.error(f"Device task '{label}' failed: {err}")
                def fail():
                    self._busy = False
                    if self.on_busy:
                        self.on_busy(False, "")
                    if self.device.is_connected():
                        self.status_lbl.configure(text=f"● Connected: {self.device.port}", foreground="#4ec9b0")
                    self.console.append(f"[{label}] {err}", "ERROR")
                    messagebox.showerror(label, err)
                self._ui_queue.put(fail)

        threading.Thread(target=worker, daemon=True).start()

    # ── Device File Browsing & Search ─────────────────────────────────────
    def refresh_device_files(self):
        self._run_device_task(
            "Listing device files",
            lambda: self.device.walk_files("/"),
            on_success=self._on_device_files_loaded,
        )

    def _on_device_files_loaded(self, entries: list[DeviceEntry]):
        self._device_entries = entries
        self._render_device_tree()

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

    def _on_device_right_click(self, event):
        iid = self.device_tree.identify_row(event.y)
        if iid:
            self.device_tree.selection_set(iid)
        entry = self._selected_entry()
        menu = tk.Menu(self, tearoff=0)
        if entry and not entry.is_dir:
            menu.add_command(label="Open in Editor", command=lambda: self._open_device_file(entry.path))
            menu.add_command(label="Download to Computer...", command=lambda: self._download_entry(entry))
        if entry:
            menu.add_command(label="Delete from Device", command=lambda: self._delete_device_entry(entry))
            menu.add_separator()
        target_dir = entry.path if (entry and entry.is_dir) else (entry.path.rsplit("/", 1)[0] or "/" if entry else "/")
        menu.add_command(label=f"Upload Files to {target_dir}...", command=lambda: self._upload_files(target_dir))
        menu.add_command(label="Download All from Device...", command=self._download_all_from_device)
        menu.tk_popup(event.x_root, event.y_root)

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
            title="Open Python Script",
            filetypes=[("Python files", "*.py"), ("All files", "*.*")],
        )
        if path:
            self.editor.open_file(Path(path))

    def _open_device_file(self, remote_path: str):
        # Reuse existing tab if this device file is already open
        for tab, rpath in list(self._remote_by_tab.items()):
            if rpath == remote_path and tab in self.editor._tabs:
                self.editor.notebook_left.select(tab)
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
            default_remote = existing_remote or (
                f"/{Path(tab.file_path).name}" if tab.file_path else f"/{tab.custom_title or 'main.py'}"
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
        dlg = LogoEditorDialog(self, app_name="App")
        self.wait_window(dlg)

    def _open_app_builder(self):
        tab = self.editor._get_active_tab()
        if not tab:
            messagebox.showinfo("Build App", "Open or write a Python app script first.")
            return
        code = tab.text.get("1.0", "end-1c")
        default_name = Path(tab.file_path).stem if tab.file_path else "MyApp"
        AppDeployDialog(self, app_name=default_name, code=code, device=self.device)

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
