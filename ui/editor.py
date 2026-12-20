"""
editor.py — Integrated Code Editor.

Provides:
  * Tabs (multiple open files)
  * Basic syntax highlighting (Python, C/C++, Makefile, JSON — regex based,
    good enough for a first-class feel without a heavyweight parser dep)
  * Line numbers
  * Search & replace (in-buffer)
  * Split view (vertical split of the editor tab area)

This is intentionally dependency-free (stdlib tkinter only) so the whole
IDE runs with just `python3` + tk installed.
"""

import re
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

from core.logging_util import get_logger
from core.native_dialogs import ask_save_file
from core.paths import IDE_THEMES, get_ide_theme

log = get_logger("editor")

# ── Syntax highlighting rule sets ───────────────────────────────────────────
LANG_RULES = {
    ".py": [
        (r"\b(def|class|import|from|return|if|elif|else|for|while|try|except|"
         r"finally|with|as|pass|break|continue|lambda|yield|global|nonlocal|"
         r"raise|assert|in|is|not|and|or|None|True|False|async|await)\b", "keyword"),
        (r"#.*$", "comment"),
        (r"(\"\"\".*?\"\"\"|'''.*?''')", "string"),
        (r"(\".*?\"|'.*?')", "string"),
        (r"\b\d+\.?\d*\b", "number"),
        (r"\bdef\s+(\w+)", "function"),
    ],
    ".c": [
        (r"\b(int|char|float|double|void|struct|typedef|const|static|return|"
         r"if|else|for|while|switch|case|break|continue|sizeof|include|define|"
         r"unsigned|signed|long|short|enum|union|volatile)\b", "keyword"),
        (r"//.*$", "comment"),
        (r"/\*.*?\*/", "comment"),
        (r"(\".*?\"|'.*?')", "string"),
        (r"\b\d+\.?\d*[fFuUlL]?\b", "number"),
        (r"#\s*\w+", "preprocessor"),
    ],
    ".h": [],  # filled below (same as .c)
    ".cpp": [],
    ".hpp": [],
    "makefile": [
        (r"^\s*(ifeq|ifneq|ifdef|ifndef|else|endif|include|export)\b", "keyword"),
        (r"#.*$", "comment"),
        (r"\$\([^)]*\)", "variable"),
        (r"^[^\s:=]+(?=\s*:)", "target"),
    ],
    ".json": [
        (r"\"(.*?)\"\s*:", "key"),
        (r":\s*\"(.*?)\"", "string"),
        (r"\b(true|false|null)\b", "keyword"),
        (r"\b\d+\.?\d*\b", "number"),
    ],
}
LANG_RULES[".h"] = LANG_RULES[".c"]
LANG_RULES[".cpp"] = LANG_RULES[".c"]
LANG_RULES[".hpp"] = LANG_RULES[".c"]

TAG_COLORS_DARK = {
    "keyword": "#569cd6",
    "comment": "#6a9955",
    "string": "#ce9178",
    "number": "#b5cea8",
    "function": "#dcdcaa",
    "preprocessor": "#c586c0",
    "variable": "#9cdcfe",
    "target": "#4ec9b0",
    "key": "#9cdcfe",
}

TAG_COLORS_LIGHT = {
    "keyword": "#0000ff",
    "comment": "#008000",
    "string": "#a31515",
    "number": "#098658",
    "function": "#795e26",
    "preprocessor": "#af00db",
    "variable": "#001080",
    "target": "#267f99",
    "key": "#0451a5",
}

TAG_COLORS = TAG_COLORS_DARK


def highlight_text_widget(text_widget: tk.Text, lang_key: str = ".py"):
    """Apply LANG_RULES syntax highlighting for `lang_key` onto any tk.Text widget."""
    rules = LANG_RULES.get(lang_key, [])
    if not rules:
        return
    palette = TAG_COLORS_LIGHT if get_ide_theme() == "light" else TAG_COLORS_DARK
    for tag, color in palette.items():
        text_widget.tag_configure(tag, foreground=color)
        text_widget.tag_remove(tag, "1.0", "end")

    content = text_widget.get("1.0", "end-1c")
    for pattern, tag in rules:
        try:
            for m in re.finditer(pattern, content, re.MULTILINE):
                text_widget.tag_add(tag, f"1.0+{m.start()}c", f"1.0+{m.end()}c")
        except re.error:
            continue


class EditorTab(ttk.Frame):
    """A single open-file tab: line numbers + text widget + highlighting."""

    def __init__(self, parent, file_path: Path = None, on_modified=None, custom_title: str = None):
        super().__init__(parent)
        self.file_path = file_path
        self.custom_title = custom_title
        self.on_modified = on_modified
        self._dirty = False

        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        t = IDE_THEMES[get_ide_theme()]
        self.linenumbers = tk.Text(
            self, width=5, padx=4, takefocus=0, border=0,
            background=t["gutter_bg"], foreground=t["gutter_fg"], state="disabled",
            font=("Consolas", 11),
        )
        self.linenumbers.grid(row=0, column=0, sticky="ns")

        self.text = tk.Text(
            self, wrap="none", undo=True, background=t["editor_bg"],
            foreground=t["editor_fg"], insertbackground=t["cursor"],
            font=("Consolas", 11), border=0, padx=6,
        )
        self.text.grid(row=0, column=1, sticky="nsew")

        yscroll = ttk.Scrollbar(self, orient="vertical", command=self._on_scroll)
        yscroll.grid(row=0, column=2, sticky="ns")
        self.text.configure(yscrollcommand=yscroll.set)

        xscroll = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        xscroll.grid(row=1, column=1, sticky="ew")
        self.text.configure(xscrollcommand=xscroll.set)

        for tag, color in TAG_COLORS.items():
            self.text.tag_configure(tag, foreground=color)

        self.text.bind("<KeyRelease>", self._on_key_release)
        self.text.bind("<MouseWheel>", lambda e: self._sync_linenumbers())
        self.text.bind("<<Modified>>", self._on_modified_flag)
        self.text.bind("<Control-a>", self._select_all)
        self.text.bind("<Control-A>", self._select_all)
        self._hl_after_id = None

        if file_path and Path(file_path).exists():
            try:
                content = Path(file_path).read_text(errors="replace")
                self.text.insert("1.0", content)
                self.text.edit_modified(False)
                self._dirty = False
            except OSError as e:
                log.error(f"Failed to read {file_path}: {e}")

        self._update_linenumbers()
        self._highlight()

    def _select_all(self, event=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        self.text.mark_set("insert", "end-1c")
        return "break"

    def _on_scroll(self, *args):
        self.text.yview(*args)
        self.linenumbers.yview(*args)

    def _on_key_release(self, event=None):
        if event and event.keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R",
                                      "Alt_L", "Alt_R", "Up", "Down", "Left", "Right",
                                      "Home", "End", "Prior", "Next"):
            self._sync_linenumbers()
            return
        self._update_linenumbers()
        if self._hl_after_id is not None:
            self.after_cancel(self._hl_after_id)
        self._hl_after_id = self.after(120, self._highlight)

    def _on_modified_flag(self, event=None):
        if self.text.edit_modified():
            self._dirty = True
            if self.on_modified:
                self.on_modified(self)
            self.text.edit_modified(False)

    def _sync_linenumbers(self):
        self.linenumbers.yview_moveto(self.text.yview()[0])

    def _update_linenumbers(self):
        line_count = int(self.text.index("end-1c").split(".")[0])
        content = "\n".join(str(i) for i in range(1, line_count + 1))
        self.linenumbers.configure(state="normal")
        self.linenumbers.delete("1.0", "end")
        self.linenumbers.insert("1.0", content)
        self.linenumbers.configure(state="disabled")
        self._sync_linenumbers()

    def _lang_key(self) -> str:
        if not self.file_path:
            return ".py"
        name = Path(self.file_path).name.lower()
        if name == "makefile" or name.endswith(".mk"):
            return "makefile"
        return Path(self.file_path).suffix.lower() or ".py"

    def _highlight(self):
        self._hl_after_id = None
        if not self.winfo_exists():
            return
        highlight_text_widget(self.text, self._lang_key())

    def save(self, save_as: bool = False) -> bool:
        if not save_as and self.file_path and not self._dirty:
            log.info(f"No changes to save for {self.file_path}")
            return True
        path = self.file_path
        if save_as or not path:
            path = ask_save_file(
                parent=self,
                title="Save File",
                initialfile=self.custom_title or "script.py",
                defaultextension=".py",
                filetypes=[("Python files", "*.py"), ("All files", "*.*")],
            )
            if not path:
                return False
            self.file_path = Path(path)
            self.custom_title = None
        try:
            Path(self.file_path).write_text(self.text.get("1.0", "end-1c"))
            self._dirty = False
            log.info(f"Saved {self.file_path}")
            return True
        except OSError as e:
            messagebox.showerror("Save Failed", str(e))
            log.error(f"Failed to save {self.file_path}: {e}")
            return False

    def is_dirty(self) -> bool:
        return self._dirty

    def display_name(self) -> str:
        base = self.custom_title or (Path(self.file_path).name if self.file_path else "untitled")
        return f"● {base}" if self._dirty else base


class EditorPanel(ttk.Frame):
    """Manages tabs, split view, and search/replace across the active tab."""

    def __init__(self, parent):
        super().__init__(parent)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew")
        ttk.Button(toolbar, text="Split View", command=self.toggle_split).pack(side="left", padx=2, pady=2)
        ttk.Button(toolbar, text="Find/Replace", command=self.open_find_replace).pack(side="left", padx=2, pady=2)

        self.paned = ttk.Panedwindow(self, orient="horizontal")
        self.paned.grid(row=1, column=0, sticky="nsew")

        self.notebook_left = ttk.Notebook(self.paned)
        self.paned.add(self.notebook_left, weight=1)
        self.notebook_right = None

        self._tabs = []  # list of EditorTab
        self._find_win = None

        # ── Tab closing: ttk.Notebook has no built-in close-X, so we add
        # middle-click-to-close and a right-click "Close Tab" menu on both
        # notebooks, plus a Ctrl+W keyboard shortcut for the active tab. ──
        self._wire_tab_closing(self.notebook_left)

    def _wire_tab_closing(self, notebook: ttk.Notebook):
        notebook.bind("<Button-2>", lambda e: self._close_tab_at_event(notebook, e))  # middle-click (Linux/X11)
        notebook.bind("<Button-3>", lambda e: self._show_tab_context_menu(notebook, e))  # right-click
        notebook.bind("<Control-w>", lambda e: self._close_active_tab(notebook))
        notebook.bind("<Control-W>", lambda e: self._close_active_tab(notebook))

    def _tab_index_at_event(self, notebook: ttk.Notebook, event):
        try:
            return notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return None

    def _close_tab_at_event(self, notebook: ttk.Notebook, event):
        idx = self._tab_index_at_event(notebook, event)
        if idx is not None:
            self._close_tab(notebook, idx)

    def _show_tab_context_menu(self, notebook: ttk.Notebook, event):
        idx = self._tab_index_at_event(notebook, event)
        if idx is None:
            return
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Close Tab", command=lambda: self._close_tab(notebook, idx))
        menu.add_command(label="Close Other Tabs", command=lambda: self._close_other_tabs(notebook, idx))
        menu.tk_popup(event.x_root, event.y_root)

    def _close_active_tab(self, notebook: ttk.Notebook):
        current = notebook.select()
        if current:
            self._close_tab(notebook, notebook.index(current))

    def _close_tab(self, notebook: ttk.Notebook, idx: int):
        tab_id = notebook.tabs()[idx]
        widget = notebook.nametowidget(tab_id)
        if isinstance(widget, EditorTab) and widget.is_dirty():
            name = widget.display_name().lstrip("● ")
            if not messagebox.askyesno("Unsaved Changes", f"'{name}' has unsaved changes. Close anyway?"):
                return
        notebook.forget(tab_id)
        if widget in self._tabs:
            self._tabs.remove(widget)
        widget.destroy()

    def _close_other_tabs(self, notebook: ttk.Notebook, keep_idx: int):
        keep_id = notebook.tabs()[keep_idx]
        for tab_id in list(notebook.tabs()):
            if tab_id != keep_id:
                widget = notebook.nametowidget(tab_id)
                if isinstance(widget, EditorTab) and widget.is_dirty():
                    continue  # skip unsaved ones rather than silently discard
                notebook.forget(tab_id)
                if widget in self._tabs:
                    self._tabs.remove(widget)
                widget.destroy()

    def open_file(self, path: Path):
        p = Path(path)
        binary_exts = {".bin", ".mpy", ".pyc", ".o", ".elf", ".png", ".jpg", ".jpeg", ".bmp", ".wav", ".zip", ".pdf", ".docx", ".pptx", ".xopp"}
        if p.suffix.lower() in binary_exts:
            messagebox.showinfo("Binary File", f"Cannot open binary file in text editor:\n{p.name}")
            return
        try:
            sample = p.read_bytes()[:1024]
            if b"\x00" in sample:
                messagebox.showinfo("Binary File", f"'{p.name}' appears to be a binary file.")
                return
        except OSError:
            pass

        try:
            rp = p.resolve()
        except OSError:
            rp = p
        for tab in self._tabs:
            if tab.file_path:
                try:
                    tp = Path(tab.file_path).resolve()
                except OSError:
                    tp = Path(tab.file_path)
                if tp == rp:
                    for nb in (self.notebook_left, self.notebook_right):
                        if nb and str(tab) in nb.tabs():
                            nb.select(tab)
                            return False
        target_nb = self._active_notebook()
        tab = EditorTab(target_nb, file_path=p, on_modified=self._on_tab_modified)
        target_nb.add(tab, text=tab.display_name())
        target_nb.select(tab)
        self._tabs.append(tab)
        return True

    def has_unsaved_changes(self) -> bool:
        return any(tab.is_dirty() for tab in self._tabs)

    def handle_path_changed(self, old_path: Path, new_path: Path = None):
        """Update or close tabs when a file is renamed or deleted in ProjectExplorer."""
        old_p = Path(old_path)
        for tab in list(self._tabs):
            if not tab.file_path:
                continue
            tp = Path(tab.file_path)
            if tp == old_p:
                if new_path is not None:
                    tab.file_path = Path(new_path)
                    self._on_tab_modified(tab)
                else:
                    for nb in (self.notebook_left, self.notebook_right):
                        if nb and str(tab) in nb.tabs():
                            nb.forget(tab)
                    self._tabs.remove(tab)
                    tab.destroy()

    def new_file(self):
        tab = EditorTab(self.notebook_left, file_path=None, on_modified=self._on_tab_modified)
        self.notebook_left.add(tab, text="untitled")
        self.notebook_left.select(tab)
        self._tabs.append(tab)

    def open_generated_code(self, title: str, content: str):
        """Open generated code (e.g. from UI Studio or device) in a new editor tab."""
        tab = EditorTab(self.notebook_left, file_path=None, on_modified=self._on_tab_modified, custom_title=title)
        tab.text.insert("1.0", content)
        tab.text.edit_modified(False)
        tab._update_linenumbers()
        tab._highlight()
        tab._dirty = True
        self.notebook_left.add(tab, text=tab.display_name())
        self.notebook_left.select(tab)
        self._tabs.append(tab)

    def _on_tab_modified(self, tab: EditorTab):
        for nb in (self.notebook_left, self.notebook_right):
            if nb is None:
                continue
            for tab_id in nb.tabs():
                if nb.nametowidget(tab_id) is tab:
                    nb.tab(tab_id, text=tab.display_name())

    def save_active(self, save_as=False):
        nb = self._active_notebook()
        current = nb.select()
        if current:
            widget = nb.nametowidget(current)
            widget.save(save_as=save_as)
            self._on_tab_modified(widget)

    def _active_notebook(self):
        # A simple heuristic: whichever notebook currently has focus, else left
        focused = self.focus_get()
        if self.notebook_right and focused and str(focused).startswith(str(self.notebook_right)):
            return self.notebook_right
        return self.notebook_left

    def toggle_split(self):
        if self.notebook_right is None:
            self.notebook_right = ttk.Notebook(self.paned)
            self.paned.add(self.notebook_right, weight=1)
            self._wire_tab_closing(self.notebook_right)
            tab = EditorTab(self.notebook_right, file_path=None, on_modified=self._on_tab_modified)
            self.notebook_right.add(tab, text="untitled")
            self._tabs.append(tab)
        else:
            for tab_id in list(self.notebook_right.tabs()):
                widget = self.notebook_right.nametowidget(tab_id)
                if isinstance(widget, EditorTab) and widget.is_dirty():
                    name = widget.display_name().lstrip("● ")
                    if not messagebox.askyesno("Unsaved Changes", f"'{name}' in split pane has unsaved changes. Close split?"):
                        return
            for tab_id in list(self.notebook_right.tabs()):
                widget = self.notebook_right.nametowidget(tab_id)
                if widget in self._tabs:
                    self._tabs.remove(widget)
                widget.destroy()
            self.paned.forget(self.notebook_right)
            self.notebook_right = None

    def open_find_replace(self):
        if self._find_win and self._find_win.winfo_exists():
            self._find_win.lift()
            return
        win = tk.Toplevel(self)
        win.title("Find & Replace")
        win.geometry("360x140")
        self._find_win = win

        ttk.Label(win, text="Find:").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        find_var = tk.StringVar()
        ttk.Entry(win, textvariable=find_var, width=30).grid(row=0, column=1, padx=6, pady=6)

        ttk.Label(win, text="Replace:").grid(row=1, column=0, padx=6, pady=6, sticky="w")
        replace_var = tk.StringVar()
        ttk.Entry(win, textvariable=replace_var, width=30).grid(row=1, column=1, padx=6, pady=6)

        def do_find():
            self._find_in_active(find_var.get())

        def do_replace_all():
            self._replace_all_in_active(find_var.get(), replace_var.get())

        btns = ttk.Frame(win)
        btns.grid(row=2, column=0, columnspan=2, pady=8)
        ttk.Button(btns, text="Find Next", command=do_find).pack(side="left", padx=4)
        ttk.Button(btns, text="Replace All", command=do_replace_all).pack(side="left", padx=4)

    def _get_active_tab(self) -> EditorTab:
        nb = self._active_notebook()
        current = nb.select()
        return nb.nametowidget(current) if current else None

    def _find_in_active(self, needle: str):
        tab = self._get_active_tab()
        if not tab or not needle:
            return
        text = tab.text
        text.tag_remove("search_hl", "1.0", "end")
        start = text.index(tk.INSERT)
        pos = text.search(needle, start, stopindex="end")
        if not pos:
            pos = text.search(needle, "1.0", stopindex="end")
        if pos:
            end = f"{pos}+{len(needle)}c"
            text.tag_add("search_hl", pos, end)
            text.tag_configure("search_hl", background="#515c6a")
            text.mark_set(tk.INSERT, end)
            text.see(pos)

    def _replace_all_in_active(self, needle: str, replacement: str):
        tab = self._get_active_tab()
        if not tab or not needle:
            return
        content = tab.text.get("1.0", "end-1c")
        new_content = content.replace(needle, replacement)
        tab.text.delete("1.0", "end")
        tab.text.insert("1.0", new_content)
        tab._highlight()
        tab._update_linenumbers()
