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
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from core.paths import RepoLayout, get_repo_path, set_repo_path, APP_NAME, APP_VERSION
from core.config_manager import ConfigManager
from core.workspace_manager import WorkspaceManager
from core.build_engine import BuildEngine
from core.firmware_manager import FirmwareManager
from core.plugin_api import PluginManager
from core.logging_util import get_logger

from ui.project_explorer import ProjectExplorer
from ui.editor import EditorPanel
from ui.config_panel import ConfigPanel
from ui.console_panel import ConsolePanel
from ui.git_panel import GitPanel
from ui.toolchain_panel import ToolchainPanel
from ui.firmware_panel import FirmwarePanel, prompt_firmware_name

log = get_logger("main")

DARK_BG = "#1e1e1e"
DARK_PANEL = "#252526"
DARK_FG = "#d4d4d4"
ACCENT = "#0e639c"


class ZenoIDE(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1440x900")
        self.configure(bg=DARK_BG)

        self._apply_theme()

        repo_root = get_repo_path()
        self.layout = RepoLayout(repo_root)
        if not self.layout.is_valid():
            self._prompt_for_repo()

        self.config_manager = ConfigManager(self.layout)
        self.workspace_manager = WorkspaceManager(self.layout)
        self.build_engine = BuildEngine(self.layout)
        self.firmware_manager = FirmwareManager(self.layout)

        self._build_menu()
        self._build_layout()
        self._load_plugins()
        self._auto_load_idf()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _auto_load_idf(self):
        """
        Auto-detect and load ESP-IDF's environment at startup, so idf.py is
        actually on PATH for builds without a manual click. This is what was
        missing before: the toolchain panel could "detect" IDF_PATH but never
        pushed the resulting PATH/env into the build engine.
        """
        from core.toolchain_manager import ToolchainManager
        tm = ToolchainManager()
        idf_path = tm.find_likely_idf_path()
        if not idf_path:
            self.console_panel.build_tab.on_line(
                "[startup] No ESP-IDF installation auto-detected. "
                "Use Toolchain tab -> 'Load ESP-IDF...' and point it at "
                "the folder containing export.sh (e.g. ~/esp/esp-idf)."
            )
            return
        try:
            env = tm.load_idf_env(idf_path)
            self.build_engine.set_env_overrides(env)
            self.toolchain_panel.loaded_env = env
            idf_py_ok = "idf.py" in env.get("PATH", "")
            self.console_panel.build_tab.on_line(
                f"[startup] Auto-loaded ESP-IDF from {idf_path} "
                f"(idf.py on PATH: {idf_py_ok})"
            )
            log.info(f"Auto-loaded ESP-IDF from {idf_path}")
            self.toolchain_panel.refresh_toolchain()
        except Exception as e:
            self.console_panel.build_tab.on_line(f"[startup] Failed to auto-load ESP-IDF: {e}")
            log.error(f"Auto-load ESP-IDF failed: {e}")

    # ── Theming ──────────────────────────────────────────────────────────
    def _apply_theme(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=DARK_PANEL, foreground=DARK_FG, fieldbackground=DARK_PANEL)
        style.configure("TFrame", background=DARK_PANEL)
        style.configure("TLabel", background=DARK_PANEL, foreground=DARK_FG)
        style.configure("TButton", background="#3c3c3c", foreground=DARK_FG, padding=4)
        style.map("TButton", background=[("active", ACCENT)])
        style.configure("TNotebook", background=DARK_BG, borderwidth=0)
        style.configure("TNotebook.Tab", background="#2d2d2d", foreground=DARK_FG, padding=(10, 4))
        style.map("TNotebook.Tab", background=[("selected", DARK_PANEL)])
        style.configure("Treeview", background="#1e1e1e", foreground=DARK_FG,
                         fieldbackground="#1e1e1e", borderwidth=0)
        style.configure("Treeview.Heading", background="#2d2d2d", foreground=DARK_FG)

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
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="New File", command=lambda: self.editor_panel.new_file())
        file_menu.add_command(label="Save", command=lambda: self.editor_panel.save_active())
        file_menu.add_command(label="Save As...", command=lambda: self.editor_panel.save_active(save_as=True))
        file_menu.add_separator()
        file_menu.add_command(label="Change Repository...", command=self._change_repo)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Find/Replace", command=lambda: self.editor_panel.open_find_replace())
        menubar.add_cascade(label="Edit", menu=edit_menu)

        build_menu = tk.Menu(menubar, tearoff=0)
        build_menu.add_command(label="Build (Incremental)", command=lambda: self._run_build(clean=False))
        build_menu.add_command(label="Clean Build", command=lambda: self._run_build(clean=True))
        build_menu.add_command(label="Cancel Build", command=lambda: self.build_engine.cancel())
        menubar.add_cascade(label="Build", menu=build_menu)

        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(label="Split Editor", command=lambda: self.editor_panel.toggle_split())
        menubar.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="About", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

    def _change_repo(self):
        path = filedialog.askdirectory(title="Select Zeno OS repo root (OSBuild)")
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

    # ── Main layout ──────────────────────────────────────────────────────
    def _build_layout(self):
        main_paned = ttk.Panedwindow(self, orient="horizontal")
        main_paned.pack(fill="both", expand=True)

        # Left: Project Explorer
        left_frame = ttk.Frame(main_paned, width=280)
        main_paned.add(left_frame, weight=1)
        self.project_explorer = ProjectExplorer(
            left_frame, self.layout.repo, self.workspace_manager, self._open_file_in_editor
        )
        self.project_explorer.pack(fill="both", expand=True)

        # Center: Editor + Console (vertical split)
        center_paned = ttk.Panedwindow(main_paned, orient="vertical")
        main_paned.add(center_paned, weight=4)

        self.editor_panel = EditorPanel(center_paned)
        center_paned.add(self.editor_panel, weight=3)

        self.console_panel = ConsolePanel(center_paned, cwd=str(self.layout.port_dir))
        center_paned.add(self.console_panel, weight=1)

        # Right: Tabbed tool panels (Build Config, Git, Toolchain, Firmware, Plugins)
        right_frame = ttk.Frame(main_paned, width=420)
        main_paned.add(right_frame, weight=2)

        self.right_notebook = ttk.Notebook(right_frame)
        self.right_notebook.pack(fill="both", expand=True)

        self.config_panel = ConfigPanel(self.right_notebook, self.config_manager)
        self.right_notebook.add(self.config_panel, text="Build Config")

        self.git_panel = GitPanel(self.right_notebook, self.layout.repo)
        self.right_notebook.add(self.git_panel, text="Git")

        self.toolchain_panel = ToolchainPanel(self.right_notebook, self.layout, build_engine=self.build_engine)
        self.right_notebook.add(self.toolchain_panel, text="Toolchain")

        self.firmware_panel = FirmwarePanel(self.right_notebook, self.firmware_manager)
        self.right_notebook.add(self.firmware_panel, text="Firmware")

        self._plugin_tab_holder = self.right_notebook

        # Status bar
        self.status_bar = ttk.Label(
            self, text=f"Repo: {self.layout.repo}   |   Board: {self.layout.board}",
            anchor="w", padding=4,
        )
        self.status_bar.pack(fill="x", side="bottom")

    def _open_file_in_editor(self, path: Path):
        self.editor_panel.open_file(path)

    # ── Plugins ──────────────────────────────────────────────────────────
    def _load_plugins(self):
        plugins_dir = Path(__file__).parent / "plugins"
        context = {
            "layout": self.layout,
            "config_manager": self.config_manager,
            "workspace_manager": self.workspace_manager,
            "build_engine": self.build_engine,
            "firmware_manager": self.firmware_manager,
        }
        pm = PluginManager(plugins_dir, context)
        plugins = pm.discover_and_load()
        for plugin in plugins:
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
        self.status_bar.configure(text=f"Building profile '{profile_name}'...")

        def on_line(line: str):
            self._build_log_lines.append(line)
            self.after(0, lambda: self.console_panel.build_tab.on_line(line))

        def on_done(rc: int, duration: float):
            self.after(0, lambda: self._on_build_done(rc, duration, profile))

        self.build_engine.run_build(profile, clean, on_line, on_done)

    def _on_build_done(self, rc: int, duration: float, profile):
        log_text = "\n".join(self._build_log_lines)
        if rc == 0:
            self.status_bar.configure(text=f"Build succeeded in {duration:.1f}s")
            name = prompt_firmware_name(self)
            if name:
                try:
                    dest = self.firmware_manager.save_firmware(name, profile, log_text, duration)
                    self.firmware_panel.refresh()
                    messagebox.showinfo("Firmware Saved", f"Saved to:\n{dest}")
                except Exception as e:
                    messagebox.showerror("Firmware Save Failed", str(e))
                    log.error(f"Firmware save failed: {e}")
        else:
            self.status_bar.configure(text=f"Build FAILED (exit {rc}) after {duration:.1f}s")
            messagebox.showerror("Build Failed", f"Build exited with code {rc}.\nSee Build Output console for details.")

    def _on_close(self):
        if self.build_engine.is_running():
            if not messagebox.askyesno("Exit", "A build is running. Exit anyway?"):
                return
            self.build_engine.cancel()
        self.destroy()


def main():
    app = ZenoIDE()
    app.mainloop()


if __name__ == "__main__":
    main()
