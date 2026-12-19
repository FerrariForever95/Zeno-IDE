"""
logo_editor_dialog.py — Built-in Logo Editor for Zeno OS Apps (50x50 BMP).

Supports:
  * Open PNG/JPG/BMP/GIF or generate a default 50x50 icon
  * Interactive drag-to-crop + Apply Crop
  * Rotate 90° CW / CCW, Flip Horizontal / Vertical
  * Resize to 50x50 (Zeno OS icon size) or custom WxH
  * Pixel brush editing (1px / 3px) with color picker
  * Undo stack + live 50x50 actual-size preview
  * Export 24-bit BMP bytes for logo.bmp
"""

import io
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser, simpledialog
from typing import Optional

from core.app_builder import ICON_SIZE, generate_default_logo_bmp
from core.native_dialogs import ask_open_file, ask_save_file

PREVIEW_SIZE = 320


class LogoEditorDialog(tk.Toplevel):
    """Modal dialog returning 50x50 logo bytes via `.result_bmp` and `.result_filename`."""

    def __init__(
        self,
        parent,
        app_name: str = "App",
        initial_bmp: Optional[bytes] = None,
        initial_filename: str = "logo.bmp",
    ):
        super().__init__(parent)
        self.title("Logo Editor — Zeno OS App Icon (50×50 PNG / JPG / BMP)")
        self.geometry("700x520")
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())

        self.app_name = app_name
        self.result_bmp: Optional[bytes] = None
        self.result_filename: str = initial_filename or "logo.bmp"
        self._undo_stack = []
        self._redo_stack = []
        self._tk_preview = None
        self._tk_actual = None

        ext = Path(self.result_filename).suffix.lower()
        init_fmt = "PNG" if ext == ".png" else ("JPG" if ext in (".jpg", ".jpeg") else "BMP")
        self.format_var = tk.StringVar(value=init_fmt)

        try:
            from PIL import Image, ImageDraw, ImageTk
            self._PIL_Image = Image
            self._PIL_Draw = ImageDraw
            self._PIL_Tk = ImageTk
        except ImportError:
            messagebox.showerror("Missing Dependency", "Pillow (PIL) is required for the Logo Editor.", parent=self)
            self.destroy()
            return

        seed = initial_bmp or generate_default_logo_bmp(app_name)
        opened_seed = self._PIL_Image.open(io.BytesIO(seed))
        self.image = opened_seed.convert("RGBA" if init_fmt == "PNG" else "RGB")

        self.mode_var = tk.StringVar(value="crop")  # crop | draw
        self.brush_color = "#ffffff"
        self.brush_size_var = tk.IntVar(value=2)
        self._crop_rect = None  # (x0, y0, x1, y1) in image coords
        self._drag_start = None

        self._build_ui()
        self._render()
        self.bind("<Control-s>", lambda *_: self._confirm())
        self.bind("<Control-S>", lambda *_: self._confirm())
        self.bind("<Control-z>", lambda *_: self._undo())
        self.bind("<Control-Z>", lambda *_: self._undo())
        self.bind("<Control-y>", lambda *_: self._redo())
        self.bind("<Control-Y>", lambda *_: self._redo())
        self.bind("<Control-Shift-Z>", lambda *_: self._redo())
        self.bind("<Control-Shift-z>", lambda *_: self._redo())
        self.update_idletasks()
        self.wait_visibility()
        self.grab_set()

    def _build_ui(self):
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # Left tools
        tools = ttk.Frame(self, padding=8)
        tools.grid(row=0, column=0, sticky="ns")

        ttk.Button(tools, text="Open Image...", command=self._open_image).pack(fill="x", pady=2)
        ttk.Button(tools, text="Reset Default", command=self._reset_default).pack(fill="x", pady=2)
        ttk.Separator(tools, orient="horizontal").pack(fill="x", pady=6)

        ttk.Label(tools, text="Mode:", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ttk.Radiobutton(tools, text="Crop Selection", variable=self.mode_var, value="crop").pack(anchor="w", pady=1)
        ttk.Radiobutton(tools, text="Draw / Paint", variable=self.mode_var, value="draw").pack(anchor="w", pady=1)
        ttk.Button(tools, text="Apply Crop", command=self._apply_crop).pack(fill="x", pady=(4, 2))
        ttk.Button(tools, text="Brush Color...", command=self._pick_brush_color).pack(fill="x", pady=2)

        bs_row = ttk.Frame(tools)
        bs_row.pack(fill="x", pady=2)
        ttk.Label(bs_row, text="Brush px:").pack(side="left")
        ttk.Combobox(bs_row, textvariable=self.brush_size_var, values=[1, 2, 4, 6], width=4, state="readonly").pack(side="right")

        ttk.Separator(tools, orient="horizontal").pack(fill="x", pady=6)
        ttk.Button(tools, text="Rotate 90° CW", command=lambda: self._rotate(-90)).pack(fill="x", pady=2)
        ttk.Button(tools, text="Rotate 90° CCW", command=lambda: self._rotate(90)).pack(fill="x", pady=2)
        ttk.Button(tools, text="Flip Horiz", command=self._flip_h).pack(fill="x", pady=2)
        ttk.Button(tools, text="Flip Vert", command=self._flip_v).pack(fill="x", pady=2)

        ttk.Separator(tools, orient="horizontal").pack(fill="x", pady=6)
        ttk.Button(tools, text="Resize 50×50", command=lambda: self._resize(50, 50)).pack(fill="x", pady=2)
        ttk.Button(tools, text="Custom Resize...", command=self._custom_resize).pack(fill="x", pady=2)
        ur_row = ttk.Frame(tools)
        ur_row.pack(fill="x", pady=(6, 2))
        ttk.Button(ur_row, text="Undo", command=self._undo, width=7).pack(side="left", fill="x", expand=True, padx=(0, 2))
        ttk.Button(ur_row, text="Redo", command=self._redo, width=7).pack(side="left", fill="x", expand=True, padx=(2, 0))

        # Center canvas
        center = ttk.Frame(self, padding=8)
        center.grid(row=0, column=1, sticky="nsew")
        self.canvas = tk.Canvas(
            center, width=PREVIEW_SIZE, height=PREVIEW_SIZE,
            bg="#111318", highlightthickness=1, highlightbackground="#323744",
        )
        self.canvas.pack(expand=True)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        self.dim_label = ttk.Label(center, text="")
        self.dim_label.pack(pady=(6, 0))

        # Right actual-size preview + Save/Cancel
        right = ttk.Frame(self, padding=8)
        right.grid(row=0, column=2, sticky="ns")

        ttk.Label(right, text="Actual 50×50:", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))
        self.actual_canvas = tk.Canvas(
            right, width=54, height=54, bg="#111318",
            highlightthickness=1, highlightbackground="#323744",
        )
        self.actual_canvas.pack(pady=(0, 16))

        ttk.Label(right, text="Output Format:", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))
        fmt_cb = ttk.Combobox(
            right, textvariable=self.format_var,
            values=["BMP", "PNG", "JPG"], state="readonly", width=10,
        )
        fmt_cb.pack(fill="x", pady=(0, 10))
        fmt_cb.bind("<<ComboboxSelected>>", lambda *_: self._render())

        ttk.Button(right, text="Save Logo", style="Accent.TButton", command=self._confirm).pack(side="bottom", fill="x", pady=(4, 0))
        ttk.Button(right, text="Cancel", command=self.destroy).pack(side="bottom", fill="x", pady=4)
        ttk.Button(right, text="Export Logo...", command=self._export_file).pack(side="bottom", fill="x", pady=4)

    def _push_undo(self):
        self._undo_stack.append(self.image.copy())
        if len(self._undo_stack) > 25:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _undo(self):
        if self._undo_stack:
            self._redo_stack.append(self.image.copy())
            self.image = self._undo_stack.pop()
            self._crop_rect = None
            self._render()

    def _redo(self):
        if self._redo_stack:
            self._undo_stack.append(self.image.copy())
            self.image = self._redo_stack.pop()
            self._crop_rect = None
            self._render()

    def _open_image(self):
        path = ask_open_file(
            parent=self,
            title="Open Logo Image",
            filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.gif"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self._push_undo()
            opened = self._PIL_Image.open(path)
            ext = Path(path).suffix.lower()
            if ext == ".png":
                self.format_var.set("PNG")
                self.image = opened.convert("RGBA") if opened.mode in ("RGBA", "LA", "P") else opened.convert("RGB")
            elif ext in (".jpg", ".jpeg"):
                self.format_var.set("JPG")
                self.image = opened.convert("RGB")
            else:
                self.format_var.set("BMP")
                self.image = opened.convert("RGB")
            self._crop_rect = None
            self._render()
        except Exception as e:
            messagebox.showerror("Open Failed", str(e), parent=self)

    def _reset_default(self):
        self._push_undo()
        seed = generate_default_logo_bmp(self.app_name)
        self.image = self._PIL_Image.open(io.BytesIO(seed)).convert("RGB")
        self._crop_rect = None
        self._render()

    def _pick_brush_color(self):
        _, hex_col = colorchooser.askcolor(color=self.brush_color, parent=self)
        if hex_col:
            self.brush_color = hex_col
            self.mode_var.set("draw")

    def _rotate(self, angle: int):
        self._push_undo()
        self.image = self.image.rotate(angle, expand=True)
        self._crop_rect = None
        self._render()

    def _flip_h(self):
        self._push_undo()
        self.image = self.image.transpose(self._PIL_Image.FLIP_LEFT_RIGHT)
        self._render()

    def _flip_v(self):
        self._push_undo()
        self.image = self.image.transpose(self._PIL_Image.FLIP_TOP_BOTTOM)
        self._render()

    def _resize(self, w: int, h: int):
        self._push_undo()
        self.image = self.image.resize((max(1, w), max(1, h)), self._PIL_Image.LANCZOS)
        self._crop_rect = None
        self._render()

    def _custom_resize(self):
        w = simpledialog.askinteger("Resize Width", "Width (px):", initialvalue=self.image.width, minvalue=8, maxvalue=512, parent=self)
        if not w:
            return
        h = simpledialog.askinteger("Resize Height", "Height (px):", initialvalue=self.image.height, minvalue=8, maxvalue=512, parent=self)
        if not h:
            return
        self._resize(w, h)

    def _apply_crop(self):
        if not self._crop_rect:
            messagebox.showinfo("Crop", "Drag a rectangle on the image first.", parent=self)
            return
        x0, y0, x1, y1 = self._crop_rect
        x0, x1 = sorted((max(0, x0), min(self.image.width, x1)))
        y0, y1 = sorted((max(0, y0), min(self.image.height, y1)))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return
        self._push_undo()
        self.image = self.image.crop((x0, y0, x1, y1))
        self._crop_rect = None
        self._render()

    def _scale_factors(self):
        iw, ih = self.image.size
        scale = min(PREVIEW_SIZE / iw, PREVIEW_SIZE / ih)
        pw, ph = int(iw * scale), int(ih * scale)
        ox = (PREVIEW_SIZE - pw) // 2
        oy = (PREVIEW_SIZE - ph) // 2
        return scale, ox, oy, pw, ph

    def _to_img_coords(self, cx: int, cy: int) -> tuple[int, int]:
        scale, ox, oy, _, _ = self._scale_factors()
        ix = int((cx - ox) / scale)
        iy = int((cy - oy) / scale)
        return max(0, min(self.image.width - 1, ix)), max(0, min(self.image.height - 1, iy))

    def _on_press(self, event):
        ix, iy = self._to_img_coords(event.x, event.y)
        if self.mode_var.get() == "crop":
            self._drag_start = (ix, iy)
            self._crop_rect = (ix, iy, ix + 1, iy + 1)
            self._render()
        else:
            self._push_undo()
            self._paint_at(ix, iy)

    def _on_drag(self, event):
        ix, iy = self._to_img_coords(event.x, event.y)
        if self.mode_var.get() == "crop" and self._drag_start:
            self._crop_rect = (self._drag_start[0], self._drag_start[1], ix, iy)
            self._render()
        elif self.mode_var.get() == "draw":
            self._paint_at(ix, iy)

    def _on_release(self, event):
        self._drag_start = None

    def _paint_at(self, ix: int, iy: int):
        draw = self._PIL_Draw.Draw(self.image)
        r = max(0, self.brush_size_var.get() - 1)
        draw.rectangle([ix - r, iy - r, ix + r, iy + r], fill=self.brush_color)
        self._render()

    def _render(self):
        self.canvas.delete("all")
        scale, ox, oy, pw, ph = self._scale_factors()
        disp = self.image.resize((max(1, pw), max(1, ph)), self._PIL_Image.NEAREST)
        self._tk_preview = self._PIL_Tk.PhotoImage(disp)
        self.canvas.create_image(ox, oy, anchor="nw", image=self._tk_preview)

        if self._crop_rect:
            x0, y0, x1, y1 = self._crop_rect
            cx0, cy0 = ox + x0 * scale, oy + y0 * scale
            cx1, cy1 = ox + x1 * scale, oy + y1 * scale
            self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline="#ffaa00", width=2, dash=(4, 2))

        actual = self.image.resize(ICON_SIZE, self._PIL_Image.LANCZOS)
        self._tk_actual = self._PIL_Tk.PhotoImage(actual)
        self.actual_canvas.delete("all")
        self.actual_canvas.create_image(2, 2, anchor="nw", image=self._tk_actual)

        fmt = self.format_var.get() or "BMP"
        self.dim_label.configure(text=f"Current size: {self.image.width} × {self.image.height} px (exports as 50 × 50 {fmt})")

    def _logo_ext(self) -> str:
        fmt = (self.format_var.get() or "BMP").upper()
        if fmt == "PNG":
            return "png"
        if fmt in ("JPG", "JPEG"):
            return "jpg"
        return "bmp"

    def _to_logo_bytes(self) -> bytes:
        fmt = (self.format_var.get() or "BMP").upper()
        out_img = self.image.resize(ICON_SIZE, self._PIL_Image.LANCZOS)
        buf = io.BytesIO()
        if fmt == "PNG":
            if out_img.mode not in ("RGB", "RGBA"):
                out_img = out_img.convert("RGBA")
            out_img.save(buf, format="PNG")
        elif fmt in ("JPG", "JPEG"):
            out_img.convert("RGB").save(buf, format="JPEG", quality=92)
        else:
            out_img.convert("RGB").save(buf, format="BMP")
        return buf.getvalue()

    def _export_file(self):
        ext = self._logo_ext()
        fname = f"logo.{ext}"
        path = ask_save_file(
            parent=self, title=f"Export {fname}", initialfile=fname,
            defaultextension=f".{ext}",
            filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg *.jpeg"), ("BMP", "*.bmp")],
        )
        if not path:
            return
        with open(path, "wb") as f:
            f.write(self._to_logo_bytes())
        messagebox.showinfo("Exported", f"Saved 50×50 logo to:\n{path}", parent=self)

    def _confirm(self):
        self.result_bmp = self._to_logo_bytes()
        self.result_filename = f"logo.{self._logo_ext()}"
        self.destroy()
