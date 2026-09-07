"""
toolchain_panel.py — Toolchain Manager + Diagnostics Mode UI.
"""

import os
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from core.toolchain_manager import ToolchainManager
from core.diagnostics import DiagnosticsEngine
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
        ttk.Button(top, text="Load ESP-IDF...", command=self._load_idf).pack(side="right", padx=4)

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

        self.diag_tree = ttk.Treeview(diag_frame, columns=("result", "message"), show="headings", height=10)
        self.diag_tree.heading("result", text="Result")
        self.diag_tree.heading("message", text="Details")
        self.diag_tree.column("result", width=80, anchor="center")
        self.diag_tree.column("message", width=500)
        self.diag_tree.grid(row=1, column=0, sticky="nsew", pady=(6, 0))

        self.diag_tree.tag_configure("pass", foreground="#4ec9b0")
        self.diag_tree.tag_configure("fail", foreground="#f14c4c")

        self.refresh_toolchain()
        self._auto_load_idf()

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

    def _load_idf(self):
        path = filedialog.askdirectory(title="Select ESP-IDF directory (IDF_PATH)")
        if not path:
            return
        try:
            self._apply_idf_env(path, silent=False)
            self.refresh_toolchain()
        except Exception as e:
            messagebox.showerror("Load Failed", str(e))
            log.error(f"IDF load failed: {e}")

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
        results = self.diagnostics.run_all()
        for r in results:
            tag = "pass" if r.passed else "fail"
            mark = "PASS" if r.passed else "FAIL"
            self.diag_tree.insert("", "end", values=(mark, f"{r.check_name}: {r.message}"), tags=(tag,))
