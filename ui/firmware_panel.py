"""
firmware_panel.py — Firmware Management UI.

Shows saved firmware snapshots (FerrariForever95/CoreData/firmware/<name>/)
with their manifests, and provides the post-build "name this firmware"
dialog used by the main window after a successful build.
"""

import json
import shutil
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox

from core.firmware_manager import FirmwareManager
from core.logging_util import get_logger
from core.paths import IDE_THEMES, get_ide_theme

log = get_logger("firmware_panel")


def prompt_firmware_name(parent) -> str:
    """Shown after every successful build, per the Firmware Management spec."""
    return simpledialog.askstring(
        "Save Firmware",
        "Build succeeded. Enter a name for this firmware snapshot:",
        parent=parent,
    )


class FirmwarePanel(ttk.Frame):
    def __init__(self, parent, firmware_manager: FirmwareManager, on_flash_firmware=None):
        super().__init__(parent)
        self.fm = firmware_manager
        self.on_flash_firmware = on_flash_firmware

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        ttk.Label(top, text="Saved Firmware Snapshots", font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(top, text="Refresh", command=self.refresh).pack(side="right", padx=2)
        ttk.Button(top, text="Delete", command=self._delete_selected).pack(side="right", padx=2)
        ttk.Button(top, text="View Log", command=self._view_build_log).pack(side="right", padx=2)
        if self.on_flash_firmware:
            ttk.Button(top, text="Flash Selected", command=self._flash_selected).pack(side="right", padx=2)

        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 8))

        t = IDE_THEMES[get_ide_theme()]
        self.listbox = tk.Listbox(paned, bg=t["editor_bg"], fg=t["editor_fg"],
                                  selectbackground=t["select_bg"], selectforeground=t["select_fg"])
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        paned.add(self.listbox, weight=1)

        self.detail_text = tk.Text(paned, bg=t["console_bg"], fg=t["console_fg"], font=("Consolas", 10), wrap="word")
        paned.add(self.detail_text, weight=2)

        self.refresh()

    def refresh(self):
        self.listbox.delete(0, "end")
        for name in self.fm.list_saved_firmwares():
            self.listbox.insert("end", name)

    def _on_select(self, event=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        name = self.listbox.get(sel[0])
        manifest = self.fm.load_manifest(name)
        self.detail_text.delete("1.0", "end")
        if manifest:
            self.detail_text.insert("1.0", json.dumps(manifest, indent=2))
        else:
            self.detail_text.insert("1.0", "(no manifest.json found)")

    def _selected_name(self):
        sel = self.listbox.curselection()
        return self.listbox.get(sel[0]) if sel else None

    def _flash_selected(self):
        name = self._selected_name()
        if not name:
            messagebox.showinfo("Firmware", "Select a firmware snapshot first.")
            return
        if self.on_flash_firmware:
            self.on_flash_firmware(name)

    def _view_build_log(self):
        name = self._selected_name()
        if not name:
            return
        log_path = self.fm.layout.firmware_output_dir(name) / "build.log"
        self.detail_text.delete("1.0", "end")
        if log_path.exists():
            self.detail_text.insert("1.0", log_path.read_text(errors="replace"))
        else:
            self.detail_text.insert("1.0", "(no build.log found)")

    def _delete_selected(self):
        name = self._selected_name()
        if not name:
            return
        if not messagebox.askyesno("Delete Firmware", f"Permanently delete snapshot '{name}'?"):
            return
        dest = self.fm.layout.firmware_output_dir(name)
        try:
            shutil.rmtree(dest)
            self.detail_text.delete("1.0", "end")
            self.refresh()
        except OSError as e:
            messagebox.showerror("Delete Failed", str(e))
