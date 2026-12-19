"""
image_viewer_dialog.py — Built-in Image Viewer for Zeno OS IDE.
"""

import io
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Callable, Optional

from core.native_dialogs import ask_save_file
from core.paths import IDE_THEMES, get_ide_theme
from ui.logo_editor_dialog import LogoEditorDialog

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


def is_image_filename(name: str) -> bool:
    return Path(str(name or "")).suffix.lower() in IMAGE_EXTS


class ImageViewerDialog(tk.Toplevel):
    """Modal image viewer dialog with metadata, Save Copy, and Edit in Logo Editor."""

    def __init__(
        self,
        parent,
        image_bytes: bytes,
        filename: str = "image.png",
        source_label: str = "",
        on_use_as_logo: Optional[Callable[[bytes, str], None]] = None,
    ):
        super().__init__(parent)
        self.withdraw()
        t = IDE_THEMES[get_ide_theme()]
        self.configure(bg=t["panel"])
        self.title(f"Image Viewer — {filename}")
        self.transient(parent.winfo_toplevel())

        self._raw_bytes = image_bytes
        self._filename = filename
        self._source_label = source_label or filename
        self._on_use_as_logo = on_use_as_logo
        self._tk_img = None

        try:
            from PIL import Image, ImageTk
            self._PIL_Image = Image
            self._PIL_Tk = ImageTk
            self._img = Image.open(io.BytesIO(image_bytes))
        except Exception as e:
            messagebox.showerror("Image Viewer", f"Could not open image '{filename}':\n{e}", parent=self)
            self.destroy()
            return

        self._build_ui(t)
        self.update_idletasks()
        w = max(420, self.winfo_reqwidth() + 12)
        h = max(320, self.winfo_reqheight() + 12)
        top = parent.winfo_toplevel()
        px = top.winfo_rootx() + max(20, (top.winfo_width() - w) // 2)
        py = top.winfo_rooty() + max(20, (top.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        self.focus_set()

    def _build_ui(self, t: dict):
        top = ttk.Frame(self, padding=(12, 10, 12, 4))
        top.pack(fill="x")
        iw, ih = self._img.size
        fmt = self._img.format or Path(self._filename).suffix.lstrip(".").upper() or "IMG"
        info = f"{self._source_label}   |   {iw}×{ih} px   |   {fmt}   |   {len(self._raw_bytes):,} B"
        ttk.Label(top, text=info, font=("Segoe UI", 9, "bold")).pack(anchor="w")

        box = ttk.Frame(self, padding=(12, 6))
        box.pack(fill="both", expand=True)

        max_w, max_h = 480, 360
        if iw <= 64 and ih <= 64:
            scale = min(4, max(1, min(max_w // max(1, iw), max_h // max(1, ih))))
            disp = self._img.resize((iw * scale, ih * scale), self._PIL_Image.NEAREST)
        else:
            disp = self._img.copy()
            disp.thumbnail((max_w, max_h), self._PIL_Image.LANCZOS)

        dw, dh = disp.size
        self._tk_img = self._PIL_Tk.PhotoImage(disp)
        canvas = tk.Canvas(
            box, width=max(dw + 16, 260), height=max(dh + 16, 180),
            bg=t["editor_bg"], highlightthickness=1, highlightbackground=t["border"],
        )
        canvas.pack(expand=True)
        canvas.create_image(max(dw + 16, 260) // 2, max(dh + 16, 180) // 2, image=self._tk_img, anchor="center")

        btns = ttk.Frame(self, padding=(12, 6, 12, 12))
        btns.pack(fill="x")
        ttk.Button(btns, text="Edit in Logo Editor (50×50)...", command=self._open_in_logo_editor).pack(side="left")
        ttk.Button(btns, text="Save Copy...", command=self._save_copy).pack(side="left", padx=6)
        ttk.Button(btns, text="Close", style="Accent.TButton", command=self.destroy).pack(side="right")

        self.bind("<Escape>", lambda *_: self.destroy())

    def _save_copy(self):
        ext = Path(self._filename).suffix or ".png"
        out = ask_save_file(
            parent=self,
            title="Save Image Copy",
            initialfile=self._filename,
            defaultextension=ext,
            filetypes=[("Image files", f"*{ext}"), ("All files", "*.*")],
        )
        if out:
            Path(out).write_bytes(self._raw_bytes)

    def _open_in_logo_editor(self):
        dlg = LogoEditorDialog(
            self,
            app_name=Path(self._filename).stem,
            initial_bmp=self._raw_bytes,
            initial_filename=self._filename,
        )
        self.wait_window(dlg)
        if dlg.result_bmp and self._on_use_as_logo:
            self._on_use_as_logo(dlg.result_bmp, dlg.result_filename)
            self.destroy()
