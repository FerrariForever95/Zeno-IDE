"""
toolchain_panel.py — Toolchain Manager + Diagnostics Mode UI.
"""

import os
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from core.toolchain_manager import ToolchainManager
from core.diagnostics import DiagnosticsEngine
from core.paths import set_idf_path
from core.logging_util import get_logger

log = get_logger("toolchain_panel")


class ToolchainPanel(ttk.Frame):
    def __init__(self, parent, layout, build_engine=None):
        super().__init__(parent)
        self.layout = layout
        self.toolchain = ToolchainManager()
        self.diagnostics = DiagnosticsEngine(layout)
        self.build_engine = build_engine  # so a loaded IDF env actually reaches builds
        self.loaded_env = None

        self.rowconfigure(2, weight=1)
        self.columnconfigure(0, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        ttk.Label(top, text="Toolchain & Environment", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(top, text="Refresh Checks", command=self.refresh_toolchain).pack(side="right", padx=4)
        ttk.Button(top, text="Open ESP32 Toolchain...", command=self.open_existing_toolchain).pack(side="right", padx=4)

        self.tool_tree = ttk.Treeview(self, columns=("status", "version", "path"), show="headings", height=8)
        self.tool_tree.heading("status", text="Status")
        self.tool_tree.heading("version", text="Version")
        self.tool_tree.heading("path", text="Path / Notes")
        self.tool_tree.column("status", width=80, anchor="center")
        self.tool_tree.column("version", width=120)
        self.tool_tree.column("path", width=400)
        self.tool_tree.grid(row=1, column=0, sticky="ew", padx=8)

        diag_frame = ttk.Frame(self)
        diag_frame.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        diag_frame.rowconfigure(1, weight=1)
        diag_frame.columnconfigure(0, weight=1)

        diag_top = ttk.Frame(diag_frame)
        diag_top.grid(row=0, column=0, sticky="ew")
        ttk.Label(diag_top, text="Diagnostics Mode", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(diag_top, text="Run Diagnostics", command=self.run_diagnostics).pack(side="right", padx=4)
        ttk.Button(diag_top, text="Repair Selected", command=self._repair_selected).pack(side="right", padx=4)

        self.diag_tree = ttk.Treeview(diag_frame, columns=("result", "message"), show="headings", height=10)
        self.diag_tree.heading("result", text="Result")
        self.diag_tree.heading("message", text="Details")
        self.diag_tree.column("result", width=80, anchor="center")
        self.diag_tree.column("message", width=500)
        self.diag_tree.grid(row=1, column=0, sticky="nsew", pady=(6, 0))

        self.diag_tree.tag_configure("pass", foreground="#4ec9b0")
        self.diag_tree.tag_configure("fail", foreground="#f14c4c")
        self._diag_results = []

        self.refresh_toolchain()

    def _auto_load_idf(self):
        """On startup, try to auto-load ESP-IDF from a common install path
        (e.g. ~/esp/esp-idf) so the user doesn't have to click 'Load ESP-IDF...'
        every session for idf.py to be found by builds."""
        candidate = self.toolchain.find_likely_idf_path()
        if not candidate:
            log.info("No ESP-IDF auto-detected; user must Load ESP-IDF manually.")
            return
        try:
            self._apply_idf_env(candidate, silent=True)
            log.info(f"Auto-loaded ESP-IDF from {candidate}")
        except Exception as e:
            log.warning(f"Auto-load of ESP-IDF from {candidate} failed: {e}")

    def refresh_toolchain(self):
        self.tool_tree.delete(*self.tool_tree.get_children())
        for status in self.toolchain.check_all():
            tag = "pass" if status.found else "fail"
            mark = "✔" if status.found else "✘"
            self.tool_tree.insert(
                "", "end",
                values=(mark, status.version or "—", status.path or status.notes),
                tags=(tag,),
            )
        self.tool_tree.tag_configure("pass", foreground="#4ec9b0")
        self.tool_tree.tag_configure("fail", foreground="#f14c4c")

    def open_existing_toolchain(self):
        """Open an existing ESP32 / ESP-IDF toolchain from discovered paths or browse."""
        discovered = self.toolchain.discover_idf_installations()
        win = tk.Toplevel(self)
        win.title("Open Existing ESP32 Toolchain")
        win.geometry("540x280")
        win.transient(self.winfo_toplevel())

        ttk.Label(
            win,
            text="Select a detected ESP-IDF installation (must contain export.sh) or browse:",
            wraplength=500,
        ).pack(anchor="w", padx=10, pady=(10, 6))

        lb = tk.Listbox(win, bg="#1e1e1e", fg="#d4d4d4", selectbackground="#094771", height=7)
        lb.pack(fill="both", expand=True, padx=10, pady=4)
        for p in discovered:
            lb.insert("end", p)
        if discovered:
            lb.selection_set(0)

        btns = ttk.Frame(win)
        btns.pack(fill="x", padx=10, pady=8)

        def activate(path: str):
            try:
                self._apply_idf_env(path, silent=False)
                set_idf_path(path)
                self.refresh_toolchain()
                win.destroy()
            except Exception as e:
                messagebox.showerror("Load Failed", str(e), parent=win)
                log.error(f"IDF load failed: {e}")

        def use_selected():
            sel = lb.curselection()
            if not sel:
                messagebox.showwarning("Select Toolchain", "Select a toolchain or click Browse...", parent=win)
                return
            activate(lb.get(sel[0]))

        def browse():
            path = filedialog.askdirectory(title="Select ESP-IDF directory (containing export.sh)", parent=win)
            if path:
                activate(path)

        ttk.Button(btns, text="Browse...", command=browse).pack(side="left")
        ttk.Button(btns, text="Cancel", command=win.destroy).pack(side="right", padx=(4, 0))
        ttk.Button(btns, text="Activate Selected", command=use_selected).pack(side="right")

    def _load_idf(self):
        self.open_existing_toolchain()

    def _apply_idf_env(self, path: str, silent: bool):
        """Load export.sh's environment and push it onto the build engine.
        Explicitly verifies idf.py is actually resolvable on the resulting
        PATH, since a 'loaded' status alone doesn't guarantee that — this
        is what previously let 'idf.py not found' slip through silently."""
        env = self.toolchain.load_idf_env(path)
        self.loaded_env = env

        idf_py_path = None
        for entry in env.get("PATH", "").split(os.pathsep):
            candidate = Path(entry) / "idf.py"
            if candidate.exists():
                idf_py_path = str(candidate)
                break

        if self.build_engine is not None:
            self.build_engine.set_env_overrides(env)

        if not idf_py_path:
            msg = (
                f"ESP-IDF environment loaded from:\n{path}\n\n"
                "WARNING: idf.py was NOT found on the resulting PATH. "
                "Builds that shell out to idf.py will still fail with "
                "'idf.py not found' even though the environment loaded. "
                "Check that this is a valid, fully-installed ESP-IDF checkout "
                "(run 'install.sh' inside it if you haven't)."
            )
            log.warning(f"idf.py not found on PATH after loading env from {path}")
            if not silent:
                messagebox.showwarning("ESP-IDF Loaded — idf.py missing", msg)
            return

        if self.build_engine is None:
            msg = (
                f"Loaded environment from:\n{path}\n\n"
                "Warning: no build engine reference was passed to this panel, "
                "so builds will NOT see idf.py. This should not happen — "
                "check main.py wiring."
            )
            if not silent:
                messagebox.showwarning("ESP-IDF Loaded (not connected to builds)", msg)
            return

        if not silent:
            messagebox.showinfo(
                "ESP-IDF Loaded",
                f"Loaded ESP-IDF environment from:\n{path}\n\n"
                f"idf.py found at: {idf_py_path}\n\n"
                "This environment will now be used for all builds.",
            )

    def run_diagnostics(self):
        self.diag_tree.delete(*self.diag_tree.get_children())
        self._diag_results = self.diagnostics.run_all()
        for idx, r in enumerate(self._diag_results):
            tag = "pass" if r.passed else "fail"
            mark = "PASS" if r.passed else "FAIL"
            self.diag_tree.insert("", "end", iid=str(idx), values=(mark, f"{r.check_name}: {r.message}"), tags=(tag,))

    def _repair_selected(self):
        sel = self.diag_tree.selection()
        if not sel:
            messagebox.showinfo("Diagnostics", "Select a failed diagnostic check first.")
            return
        idx = int(sel[0])
        if idx >= len(self._diag_results):
            return
        res = self._diag_results[idx]
        if not res.repair_available or not res.repair_fn:
            messagebox.showinfo("Diagnostics", "No automatic repair is available for this check.")
            return
        try:
            msg = res.repair_fn()
            if self.build_engine is not None:
                self.build_engine.set_env_overrides(dict(os.environ))
            self.refresh_toolchain()
            self.run_diagnostics()
            messagebox.showinfo("Repair Succeeded", msg)
        except Exception as e:
            messagebox.showerror("Repair Failed", str(e))
