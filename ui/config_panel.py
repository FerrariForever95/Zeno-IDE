"""
config_panel.py — Visual Settings Editor for Build Configuration Manager
and Board Configuration Manager.
"""

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from core.config_manager import ConfigManager, BUILTIN_PROFILES, DEFAULT_BOARD_CONFIG
from core.logging_util import get_logger
from core.paths import IDE_THEMES, get_ide_theme

log = get_logger("config_panel")

PSRAM_MODES = ["none", "quad", "octal"]
OPT_LEVELS = ["-O0", "-O1", "-O2", "-Os", "-Og"]


class ConfigPanel(ttk.Frame):
    def __init__(self, parent, config_manager: ConfigManager, layout=None):
        super().__init__(parent)
        self.cm = config_manager
        self.layout = layout
        self._update_status_callback = None

        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        # ── Profile selector row ────────────────────────────────────────
        top = ttk.Frame(self)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        ttk.Label(top, text="Build Profile:", font=("Segoe UI", 10, "bold")).pack(side="left")

        self.profile_var = tk.StringVar(value=self.cm.active_profile_name)
        self.profile_combo = ttk.Combobox(
            top, textvariable=self.profile_var, values=list(self.cm.profiles.keys()),
            state="readonly", width=20,
        )
        self.profile_combo.pack(side="left", padx=8)
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_change)

        ttk.Button(top, text="New Profile", command=self._new_profile).pack(side="left", padx=4)
        ttk.Button(top, text="Delete Profile", command=self._delete_profile).pack(side="left", padx=4)
        ttk.Button(top, text="Save", command=self._save).pack(side="right", padx=4)

        # ── Notebook: Features / Board Config ───────────────────────────
        nb = ttk.Notebook(self)
        nb.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=8, pady=(0, 8))

        self.features_tab = ttk.Frame(nb)
        self.board_tab = ttk.Frame(nb)
        nb.add(self.features_tab, text="Modules & Features")
        nb.add(self.board_tab, text="Board Configuration")

        self._feature_vars = {}
        self._board_vars = {}

        self._render_active_profile()

    # ── Rendering ────────────────────────────────────────────────────────
    def _render_active_profile(self):
        for w in self.features_tab.winfo_children():
            w.destroy()
        for w in self.board_tab.winfo_children():
            w.destroy()
        self._feature_vars.clear()
        self._board_vars.clear()

        profile = self.cm.profiles[self.profile_var.get()]

        ttk.Label(self.features_tab, text="Enable/disable modules, drivers, apps, and "
                                           "compile-time features:", wraplength=500).pack(anchor="w", padx=10, pady=10)
        grid = ttk.Frame(self.features_tab)
        grid.pack(fill="both", expand=True, padx=10)
        for i, (feat, enabled) in enumerate(sorted(profile.features.items())):
            var = tk.BooleanVar(value=enabled)
            self._feature_vars[feat] = var
            ttk.Checkbutton(grid, text=feat.replace("_", " ").title(), variable=var).grid(
                row=i // 2, column=i % 2, sticky="w", padx=10, pady=4
            )

        # Board config form
        form = ttk.Frame(self.board_tab)
        form.pack(fill="both", expand=True, padx=10, pady=10)

        def add_row(r, label, widget):
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", padx=4, pady=6)
            widget.grid(row=r, column=1, sticky="ew", padx=4, pady=6)

        form.columnconfigure(1, weight=1)
        bc = profile.board_config

        self._board_vars["target_board"] = tk.StringVar(value=bc.get("target_board", ""))
        # Trace changes to target board to update layout immediately
        self._board_vars["target_board"].trace_add("write", self._on_target_board_change)
        # Get available boards from the ports/esp32/boards directory
        available_boards = []
        try:
            boards_dir = self.layout.port_dir / "boards"
            if boards_dir.is_dir():
                available_boards = [d.name for d in boards_dir.iterdir() if d.is_dir()]
                available_boards.sort()
        except Exception:
            # If we can't read the boards directory, fall back to an empty list
            pass
        target_board_combo = ttk.Combobox(
            form,
            textvariable=self._board_vars["target_board"],
            values=available_boards,
            state="normal"  # Allow editing for custom boards
        )
        target_board_combo.grid(row=0, column=1, sticky="ew", padx=4, pady=6)

        self._board_vars["flash_size_mb"] = tk.StringVar(value=str(bc.get("flash_size_mb", 16)))
        add_row(1, "Flash Size (MB):", ttk.Combobox(
            form, textvariable=self._board_vars["flash_size_mb"],
            values=["4", "8", "16", "32"], state="readonly"))

        self._board_vars["psram_mode"] = tk.StringVar(value=bc.get("psram_mode", "octal"))
        add_row(2, "PSRAM Mode:", ttk.Combobox(
            form, textvariable=self._board_vars["psram_mode"],
            values=PSRAM_MODES, state="readonly"))

        self._board_vars["partition_table"] = tk.StringVar(value=bc.get("partition_table", ""))
        pt_row = ttk.Frame(form)
        pt_row.grid(row=3, column=1, sticky="ew", padx=4, pady=6)
        ttk.Label(form, text="Partition Table:").grid(row=3, column=0, sticky="w", padx=4, pady=6)
        self._partition_combo = ttk.Combobox(
            pt_row, textvariable=self._board_vars["partition_table"],
            values=self._discover_partition_tables(bc.get("partition_table", "")),
            state="readonly",
            postcommand=self._refresh_partition_tables,
        )
        self._partition_combo.pack(side="left", fill="x", expand=True)
        ttk.Button(pt_row, text="↻", width=3, command=self._refresh_partition_tables).pack(side="left", padx=(4, 0))

        self._board_vars["optimization"] = tk.StringVar(value=bc.get("optimization", "-O2"))
        add_row(4, "Optimization:", ttk.Combobox(
            form, textvariable=self._board_vars["optimization"],
            values=OPT_LEVELS, state="readonly"))

        self._board_vars["compiler"] = tk.StringVar(value=bc.get("compiler", ""))
        add_row(5, "Compiler:", ttk.Entry(form, textvariable=self._board_vars["compiler"]))

        ttk.Label(form, text="sdkconfig overrides (key=value, one per line):").grid(
            row=6, column=0, columnspan=2, sticky="w", padx=4, pady=(12, 2))
        t = IDE_THEMES[get_ide_theme()]
        self.sdkconfig_text = tk.Text(
            form, height=6, font=("Consolas", 10),
            bg=t["editor_bg"], fg=t["editor_fg"], insertbackground=t["cursor"],
        )
        self.sdkconfig_text.grid(row=7, column=0, columnspan=2, sticky="ew", padx=4)
        overrides = bc.get("sdkconfig_overrides", {})
        self.sdkconfig_text.insert("1.0", "\n".join(f"{k}={v}" for k, v in overrides.items()))

    # ── Event handlers ───────────────────────────────────────────────────
    def _on_profile_change(self, event=None):
        self._commit_pending()  # persist edits to previous profile first
        self._render_active_profile()

    def _commit_pending(self):
        """Write whatever is in the form widgets back into the in-memory profile."""
        name = self.profile_var.get()
        if name not in self.cm.profiles or not self._board_vars:
            return
        profile = self.cm.profiles[name]
        for feat, var in self._feature_vars.items():
            profile.features[feat] = var.get()
        for key, var in self._board_vars.items():
            val = var.get()
            if key == "flash_size_mb":
                try:
                    val = int(val)
                except ValueError:
                    val = 16
            profile.board_config[key] = val

        overrides = {}
        for line in self.sdkconfig_text.get("1.0", "end").splitlines():
            line = line.strip()
            if "=" in line:
                k, _, v = line.partition("=")
                overrides[k.strip()] = v.strip()
        profile.board_config["sdkconfig_overrides"] = overrides

    def _discover_partition_tables(self, current: str = "") -> list[str]:
        """Scan port_dir (and board_dir) for all partition table .csv files."""
        found: list[str] = []
        seen: set[str] = set()
        search_dirs = []
        if self.layout:
            if getattr(self.layout, "port_dir", None):
                search_dirs.append(self.layout.port_dir)
            if getattr(self.layout, "board_dir", None):
                search_dirs.append(self.layout.board_dir)
        for d in search_dirs:
            try:
                if d.is_dir():
                    for p in sorted(d.glob("*.csv"), key=lambda x: x.name.lower()):
                        if p.name not in seen:
                            seen.add(p.name)
                            found.append(p.name)
            except Exception:
                pass
        if current and current not in seen:
            found.append(current)
        return found or ["partitions-4MiBplus.csv", "partitions-8MiBplus-ota.csv"]

    def _refresh_partition_tables(self):
        if hasattr(self, "_partition_combo"):
            cur = self._board_vars.get("partition_table", tk.StringVar()).get()
            self._partition_combo["values"] = self._discover_partition_tables(cur)

    def _on_target_board_change(self, *args):
        """Called when target board selection changes."""
        # Update layout with new board settings
        new_board = self._board_vars["target_board"].get()
        if new_board and self.layout:
            try:
                self.layout.set_board(new_board)
                self._refresh_partition_tables()
                # Update status bar in main window if accessible
                if self._update_status_callback:
                    self._update_status_callback()
            except Exception as e:
                # Log error but don't prevent UI from working
                from core.logging_util import get_logger
                log = get_logger("config_panel")
                log.warning(f"Failed to update layout for board '{new_board}': {e}")

    def set_status_update_callback(self, callback):
        """Set callback to update status bar in main window."""
        self._update_status_callback = callback

    def _new_profile(self):
        name = simpledialog.askstring("New Profile", "Profile name:")
        if not name:
            return
        try:
            self.cm.create_profile(name, base_on=self.profile_var.get())
            self.profile_combo["values"] = list(self.cm.profiles.keys())
            self.profile_var.set(name)
            self._render_active_profile()
        except ValueError as e:
            messagebox.showerror("Error", str(e))

    def _delete_profile(self):
        name = self.profile_var.get()
        if not messagebox.askyesno("Delete Profile", f"Delete profile '{name}'?"):
            return
        try:
            self.cm.delete_profile(name)
            self.profile_combo["values"] = list(self.cm.profiles.keys())
            self.profile_var.set(self.cm.active_profile_name)
            self._render_active_profile()
        except ValueError as e:
            messagebox.showerror("Error", str(e))

    def _save(self):
        self._commit_pending()
        self.cm.set_active_profile(self.profile_var.get())
        try:
            self.cm.save()
            messagebox.showinfo("Saved", f"Build profiles saved.\nActive profile: {self.profile_var.get()}")
        except OSError as e:
            messagebox.showerror("Save Failed", str(e))

    def get_active_profile_name(self) -> str:
        return self.profile_var.get()
