"""
project_explorer.py — Project Explorer.

Tree view of the repo filesystem with basic file management (open, new
file/folder, rename, delete) and right-click integration with the
Workspace Manager to include/exclude paths from builds without touching
the repo itself (greyed-out styling for excluded items).
"""

import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from pathlib import Path

from core.logging_util import get_logger

log = get_logger("project_explorer")

IGNORED_DIRS = {".git", "__pycache__", "node_modules", ".config"}


class ProjectExplorer(ttk.Frame):
    def __init__(self, parent, repo_root: Path, workspace_manager, on_open_file, on_path_changed=None):
        super().__init__(parent)
        self.repo_root = Path(repo_root)
        self.workspace_manager = workspace_manager
        self.on_open_file = on_open_file
        self.on_path_changed = on_path_changed

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="PROJECT EXPLORER", font=("Segoe UI", 9, "bold")).pack(side="left", padx=6, pady=4)
        ttk.Button(header, text="⟳", width=3, command=self.refresh).pack(side="right", padx=4)

        self.tree = ttk.Treeview(self, show="tree")
        self.tree.grid(row=1, column=0, sticky="nsew")
        vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        vsb.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=vsb.set)

        self.tree.tag_configure("excluded", foreground="#6a6a6a")
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<<TreeviewOpen>>", self._on_expand)

        self._path_by_item = {}
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        self._path_by_item.clear()
        if self.repo_root.exists():
            root_id = self.tree.insert("", "end", text=f"📁 {self.repo_root.name}", open=True)
            self._path_by_item[root_id] = self.repo_root
            self._populate(root_id, self.repo_root)
        else:
            self.tree.insert("", "end", text=f"⚠ Repo not found: {self.repo_root}")

    def _populate(self, parent_id, path: Path):
        try:
            entries = sorted(
                path.iterdir(),
                key=lambda p: (p.is_file(), p.name.lower()),
            )
        except OSError as e:
            log.warning(f"Cannot list {path}: {e}")
            return

        for entry in entries:
            if entry.name in IGNORED_DIRS:
                continue
            excluded = self.workspace_manager.is_excluded(entry)
            icon = "📁" if entry.is_dir() else "📄"
            tags = ("excluded",) if excluded else ()
            item_id = self.tree.insert(parent_id, "end", text=f"{icon} {entry.name}", tags=tags)
            self._path_by_item[item_id] = entry
            if entry.is_dir():
                self.tree.insert(item_id, "end", text="")  # lazy-load placeholder

    def _on_expand(self, event):
        item_id = self.tree.focus()
        path = self._path_by_item.get(item_id)
        if not path or not path.is_dir():
            return
        children = self.tree.get_children(item_id)
        if len(children) == 1 and self.tree.item(children[0], "text") == "":
            self.tree.delete(children[0])
            self._populate(item_id, path)

    def _on_double_click(self, event):
        item_id = self.tree.focus()
        path = self._path_by_item.get(item_id)
        if path and path.is_file():
            self.on_open_file(path)

    def _on_right_click(self, event):
        item_id = self.tree.identify_row(event.y)
        if not item_id:
            return
        self.tree.selection_set(item_id)
        path = self._path_by_item.get(item_id)
        if not path:
            return

        menu = tk.Menu(self, tearoff=0)
        if path.is_file():
            menu.add_command(label="Open", command=lambda: self.on_open_file(path))
        menu.add_command(label="New File Here" if path.is_dir() else "New File (sibling)",
                          command=lambda: self._new_file(path))
        menu.add_command(label="New Folder" if path.is_dir() else "New Folder (sibling)",
                          command=lambda: self._new_folder(path))
        menu.add_separator()
        excluded = self.workspace_manager.is_excluded(path)
        label = "Include in Build" if excluded else "Exclude from Build"
        menu.add_command(label=label, command=lambda: self._toggle_exclude(path))
        menu.add_separator()
        menu.add_command(label="Rename", command=lambda: self._rename(path))
        menu.add_command(label="Delete", command=lambda: self._delete(path))
        menu.tk_popup(event.x_root, event.y_root)

    def _new_file(self, path: Path):
        target_dir = path if path.is_dir() else path.parent
        name = simpledialog.askstring("New File", "File name:")
        if name:
            new_path = target_dir / name
            try:
                new_path.touch(exist_ok=False)
                log.info(f"Created file {new_path}")
                self.refresh()
            except OSError as e:
                messagebox.showerror("Error", str(e))

    def _new_folder(self, path: Path):
        target_dir = path if path.is_dir() else path.parent
        name = simpledialog.askstring("New Folder", "Folder name:")
        if name:
            new_path = target_dir / name
            try:
                new_path.mkdir(exist_ok=False)
                log.info(f"Created folder {new_path}")
                self.refresh()
            except OSError as e:
                messagebox.showerror("Error", str(e))

    def _toggle_exclude(self, path: Path):
        self.workspace_manager.toggle(path)
        self.refresh()

    def _rename(self, path: Path):
        new_name = simpledialog.askstring("Rename", "New name:", initialvalue=path.name)
        if new_name and new_name != path.name:
            new_path = path.parent / new_name
            try:
                path.rename(new_path)
                log.info(f"Renamed {path} -> {new_name}")
                if self.on_path_changed:
                    self.on_path_changed(path, new_path)
                self.refresh()
            except OSError as e:
                messagebox.showerror("Error", str(e))

    def _delete(self, path: Path):
        if not messagebox.askyesno("Delete", f"Permanently delete {path.name}?"):
            return
        try:
            if path.is_dir():
                import shutil
                shutil.rmtree(path)
            else:
                path.unlink()
            log.info(f"Deleted {path}")
            if self.on_path_changed:
                self.on_path_changed(path, None)
            self.refresh()
        except OSError as e:
            messagebox.showerror("Error", str(e))
