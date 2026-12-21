"""
blocks_editor_panel.py — Top-level ScratchPy-powered Blocks Editor for Zeno OS IDE.

Embeds ZDStudios/scratchpy-studio (pure Python + Tkinter, MIT) directly inside
Zeno OS IDE with Zeno OS Graphics.py and UI Studio component blocks.
"""

import json
import sys
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from typing import Callable, Optional

import third_party.scratchpy.scratchpy_studio as sp


def _register_zeno_blocks():
    """Register Zeno OS Graphics.py and UI Studio categories/blocks in ScratchPy."""
    sp.CATS["zeno_gfx"] = {"name": "Zeno GFX", "color": "#7E57C2", "dark": "#5E35B1"}
    sp.CATS["zeno_ui"] = {"name": "Screen / UI", "color": "#0288D1", "dark": "#0277BD"}
    sp.CATS["hardware"] = {"name": "Hardware", "color": "#00897B", "dark": "#00695C"}
    sp.CATS["events"].update({"color": "#E6A100", "dark": "#C68400"})
    sp.CATS["control"].update({"color": "#F57C00", "dark": "#E65100"})
    sp.CATS["operators"].update({"color": "#43A047", "dark": "#2E7D32"})
    sp.CATS["text"].update({"color": "#D81B60", "dark": "#AD1457"})
    sp.CATS["variables"].update({"color": "#EF6C00", "dark": "#D84315"})
    sp.CATS["lists"].update({"color": "#E64A19", "dark": "#BF360C"})
    sp.CATS["functions"].update({"name": "Functions", "color": "#8E24AA", "dark": "#6A1B9A"})

    for i, c in enumerate(("zeno_gfx", "zeno_ui", "hardware")):
        if c not in sp.CAT_ORDER:
            sp.CAT_ORDER.insert(i, c)
        sp.PALETTE.setdefault(c, [])

    if "zeno_clear" in sp.SPECS:
        return

    gfx_imp = ("import Graphics as gfx",)
    color_map = {
        "color": {
            "blue": "gfx.ACCENT_BLUE",
            "green": "gfx.ACCENT_GREEN",
            "red": "gfx.ACCENT_RED",
            "white": "gfx.WHITE",
            "black": "gfx.BLACK",
            "orange": "gfx.ACCENT_ORANGE",
            "yellow": "gfx.ACCENT_YELLOW",
            "purple": "gfx.ACCENT_PURPLE",
        }
    }
    cols = "blue|green|red|white|black|orange|yellow|purple"
    cols_white = "white|blue|green|red|black|orange|yellow|purple"
    cols_green = "green|blue|red|white|black|orange|yellow|purple"

    sp.B("zeno_clear", "zeno_gfx", "stack", "clear screen",
         code="gfx.clear()", imports=gfx_imp,
         tip="Clear the LCD screen to the active theme background.")
    sp.B("zeno_fill_rect", "zeno_gfx", "stack",
         f"fill rect %n(x,10) %n(y,40) %n(w,100) %n(h,50) %d(color,{cols})",
         code="gfx.fill_rect({x}, {y}, {w}, {h}, {color})", imports=gfx_imp, maps=color_map)
    sp.B("zeno_draw_rect", "zeno_gfx", "stack",
         f"rect %n(x,10) %n(y,40) %n(w,100) %n(h,50) %d(color,{cols_white})",
         code="gfx.draw_rect({x}, {y}, {w}, {h}, {color})", imports=gfx_imp, maps=color_map)
    sp.B("zeno_round_rect", "zeno_gfx", "stack",
         f"rrect %n(x,10) %n(y,40) %n(w,90) %n(h,40) %n(r,8) %d(color,{cols})",
         code="gfx.draw_rounded_rect({x}, {y}, {w}, {h}, {r}, {color}, True)", imports=gfx_imp, maps=color_map)
    sp.B("zeno_fill_circle", "zeno_gfx", "stack",
         f"circle %n(x,100) %n(y,100) r %n(r,20) %d(color,{cols_green})",
         code="gfx.fill_circle({x}, {y}, {r}, {color})", imports=gfx_imp, maps=color_map)
    sp.B("zeno_draw_text", "zeno_gfx", "stack",
         f"text %s(text,Hello) at %n(x,20) %n(y,50) %d(color,{cols_white})",
         code="gfx.draw_text({x}, {y}, {text}, {color})", imports=gfx_imp, maps=color_map)
    sp.B("zeno_draw_line", "zeno_gfx", "stack",
         f"line %n(x0,0) %n(y0,0) to %n(x1,100) %n(y1,100) %d(color,{cols_white})",
         code="gfx.draw_line({x0}, {y0}, {x1}, {y1}, {color})", imports=gfx_imp, maps=color_map)
    sp.B("zeno_sleep_ms", "control", "stack",
         "wait %n(ms,100) ms",
         code="time.sleep_ms(int({ms}))", imports=("import time",))
    sp.B("zeno_while_running", "control", "c",
         "while app running",
         code="while running:\n    active_screen.poll()\n    {BODY0}\n    time.sleep_ms(20)",
         imports=("import time",),
         tip="Loop while app is running and poll UI widgets each frame.")
    sp.B("zeno_color565", "zeno_gfx", "reporter",
         "rgb(%n(r,255), %n(g,0), %n(b,0))",
         code="gfx.color565(int({r}), int({g}), int({b}))", imports=gfx_imp)
    sp.B("zeno_get_touch", "events", "reporter",
         "touch (x, y)",
         code="gfx.get_touch()", imports=gfx_imp,
         tip="Returns calibrated (x, y) touch tuple or None.")

    if "zeno_main_loop" not in sp.SPECS:
        sp.B("zeno_main_loop", "events", "hat",
             "main",
             code="def main():\n    {BODY0}",
             tip="Entry point: runs after building screens. Snap blocks or 'while app running' underneath.")
    if "zeno_switch_screen" not in sp.SPECS:
        sp.B("zeno_switch_screen", "zeno_ui", "stack",
             "switch screen %s(name,Screen1)",
             code="switch_screen({name})",
             tip="Switch to another UI Studio screen.")
    if "zeno_global_var" not in sp.SPECS:
        sp.B("zeno_global_var", "variables", "stack",
             "global %r(var,my_var) = %r(val,0)",
             code="{var} = {val}",
             tip="Define or reset a global variable.")
    if "zeno_param_set" not in sp.SPECS:
        sp.B("zeno_param_set", "variables", "stack",
             "set var/param %r(name,x) = %a(val,0)",
             code="{name} = {val}",
             tip="Set any variable or function parameter to a value.")
    if "zeno_param_get" not in sp.SPECS:
        sp.B("zeno_param_get", "variables", "reporter",
             "get %r(name,x)",
             code="{name}",
             tip="Read any function parameter or variable by name.")
    if "zeno_def_fn" not in sp.SPECS:
        sp.B("zeno_def_fn", "functions", "hat",
             "define %r(name,my_func) ()",
             code="def {name}():\n    {BODY0}",
             tip="Define a reusable Python function (snap blocks underneath).")
    if "zeno_def_fn_params" not in sp.SPECS:
        sp.B("zeno_def_fn_params", "functions", "hat",
             "define %r(name,my_func) (%r(params,a, b))",
             code="def {name}({params}):\n    {BODY0}",
             tip="Define a Python function with parameters (snap blocks underneath).")
    if "zeno_call_fn" not in sp.SPECS:
        sp.B("zeno_call_fn", "functions", "stack",
             "call %r(fn,my_func) ()",
             code="{fn}()",
             tip="Call a function by name.")
    if "zeno_call_fn_args" not in sp.SPECS:
        sp.B("zeno_call_fn_args", "functions", "stack",
             "call %r(fn,my_func) (%r(args,1, 2))",
             code="{fn}({args})",
             tip="Call a function with parameters/arguments.")

    if "zeno_hw_rgb_set" not in sp.SPECS:
        rgb_imps = ("from machine import Pin", "import neopixel", "import time")
        rgb_helper = (
            "_rgb_np = neopixel.NeoPixel(Pin(48, Pin.OUT), 1)\n"
            "_last_rgb = None\n"
            "_last_rgb_ms = 0\n\n"
            "def _rgb_clamp_u8(v):\n"
            "    v = int(round(float(v)))\n"
            "    return 0 if v < 0 else (255 if v > 255 else v)\n\n"
            "def _rgb_pct_u8(pct):\n"
            "    try:\n"
            "        p = float(pct)\n"
            "    except Exception:\n"
            "        p = 0.0\n"
            "    p = 0.0 if p < 0.0 else (100.0 if p > 100.0 else p)\n"
            "    return int(round((p / 100.0) * 255))\n\n"
            "def _rgb_led_write(r, g, b, pct=False, force=False):\n"
            "    global _last_rgb, _last_rgb_ms\n"
            "    rgb = (_rgb_pct_u8(r), _rgb_pct_u8(g), _rgb_pct_u8(b)) if pct else (_rgb_clamp_u8(r), _rgb_clamp_u8(g), _rgb_clamp_u8(b))\n"
            "    now = time.ticks_ms()\n"
            "    if not force and rgb == _last_rgb:\n"
            "        return\n"
            "    if not force and time.ticks_diff(now, _last_rgb_ms) < 40:\n"
            "        return\n"
            "    _rgb_np[0] = rgb\n"
            "    _rgb_np.write()\n"
            "    _last_rgb = rgb\n"
            "    _last_rgb_ms = now\n\n"
            "def _rgb_led_off():\n"
            "    _rgb_np[0] = (0, 0, 0)\n"
            "    try:\n"
            "        _rgb_np.write()\n"
            "    except Exception:\n"
            "        pass"
        )
        sp.B("zeno_hw_rgb_set", "hardware", "stack",
             "RGB LED R %n(r,255) G %n(g,0) B %n(b,0)",
             code="_rgb_led_write({r}, {g}, {b}, pct=False)",
             imports=rgb_imps, helpers=(rgb_helper,),
             tip="Set onboard RGB LED using 0-255 values.")
        sp.B("zeno_hw_rgb_pct", "hardware", "stack",
             "RGB LED % R %n(r,0) G %n(g,0) B %n(b,0)",
             code="_rgb_led_write({r}, {g}, {b}, pct=True)",
             imports=rgb_imps, helpers=(rgb_helper,),
             tip="Set onboard RGB LED using 0-100% slider values (40ms rate-limited).")
        sp.B("zeno_hw_rgb_off", "hardware", "stack",
             "RGB LED off",
             code="_rgb_led_off()",
             imports=rgb_imps, helpers=(rgb_helper,),
             tip="Turn off the onboard RGB LED.")


def _safe_ident(name: str, fallback: str = "widget") -> str:
    cleaned = "".join(c if (c.isalnum() or c == "_") else "_" for c in (name or "").strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback}_{cleaned}" if cleaned else fallback
    return cleaned


class _BlocksConsoleStub:
    def __init__(self, panel):
        self._panel = panel

    def write(self, _kind: str, text: str):
        self._panel.status(text.strip())


class BlocksEditorPanel(ttk.Frame):
    """ScratchPy Studio-backed visual block editor synced with Zeno OS IDE."""

    def __init__(
        self,
        parent,
        on_sync_widgets: Optional[Callable[[], None]] = None,
        on_send_to_scripter: Optional[Callable[[], None]] = None,
        on_deploy_app: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.on_sync_widgets = on_sync_widgets
        self.on_send_to_scripter = on_send_to_scripter
        self.on_deploy_app = on_deploy_app

        _register_zeno_blocks()

        self.project = sp.Project()
        self.project.variables = []
        self.project.var_init = {}
        self.project.lists = []
        self.renderer = sp.Renderer(self.project)
        self.anim = sp.Animator(self)
        self.undo_stack: list[str] = []
        self.console = _BlocksConsoleStub(self)
        self._preview_job: Optional[str] = None
        self._zeno_ui_spec_ids: list[str] = []

        self._build_ui()

    def _build_ui(self):
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        # Top toolbar
        bar = ttk.Frame(self, padding=(8, 6))
        bar.grid(row=0, column=0, sticky="ew")

        ttk.Label(
            bar,
            text="Blocks Editor (ScratchPy)",
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left", padx=(0, 10))

        ttk.Button(bar, text="Sync UI Components", command=self._handle_sync).pack(side="left", padx=2)
        ttk.Button(bar, text="Undo", command=self.undo).pack(side="left", padx=2)
        ttk.Button(bar, text="Clean Up", command=lambda: self.workspace.cleanup()).pack(side="left", padx=2)
        ttk.Button(bar, text="−", width=3, command=lambda: self._zoom(-0.1)).pack(side="left", padx=(6, 1))
        ttk.Button(bar, text="+", width=3, command=lambda: self._zoom(0.1)).pack(side="left", padx=(1, 4))
        ttk.Button(bar, text="Clear Blocks", command=self._handle_clear).pack(side="left", padx=2)

        self._status_var = tk.StringVar(value="Ready.")
        ttk.Label(bar, textvariable=self._status_var, style="Muted.TLabel").pack(side="left", padx=10)

        if self.on_deploy_app is not None:
            ttk.Button(
                bar,
                text="Build & Deploy App...",
                style="Accent.TButton",
                command=self.on_deploy_app,
            ).pack(side="right", padx=2)

        if self.on_send_to_scripter is not None:
            ttk.Button(
                bar,
                text="Send to Scripter ▸",
                command=self.on_send_to_scripter,
            ).pack(side="right", padx=2)

        # Main PanedWindow: Categories+Palette (left) | Workspace (center) | Live Python (right)
        paned = ttk.Panedwindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew")
        self._paned = paned
        self._sashes_done = False

        left = tk.Frame(paned, bg=sp.UI["panel"], width=470)
        left_nav = ttk.Panedwindow(left, orient="vertical", width=164)
        left_nav.pack(side="left", fill="y")

        cat_wrap = tk.Frame(left_nav, bg=sp.UI["panel"])
        cat_wrap.rowconfigure(0, weight=1)
        cat_wrap.columnconfigure(0, weight=1)
        self.categories = sp.CategoryStrip(cat_wrap, self)
        self.categories.grid(row=0, column=0, sticky="nsew")
        cat_sb = ttk.Scrollbar(cat_wrap, orient="vertical", command=self.categories.yview)
        cat_sb.grid(row=0, column=1, sticky="ns")
        self.categories.configure(yscrollcommand=cat_sb.set)
        self.categories.bind("<Configure>", lambda _e: self.categories.configure(
            scrollregion=(0, 0, 140, len(sp.CAT_ORDER) * sp.CategoryStrip.ITEM_H + 12)
        ), add="+")
        self.categories.bind("<Button-4>", lambda _e: self.categories.yview_scroll(-2, "units"))
        self.categories.bind("<Button-5>", lambda _e: self.categories.yview_scroll(2, "units"))
        left_nav.add(cat_wrap, weight=3)

        # MIT App Inventor-style Screen & Components tree under categories
        comp_box = ttk.Frame(left_nav, padding=(2, 4))
        comp_box.rowconfigure(1, weight=1)
        comp_box.columnconfigure(0, weight=1)
        ttk.Label(comp_box, text="Screen & UI", font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", padx=2)
        self._comp_tree = ttk.Treeview(comp_box, show="tree", height=8, selectmode="browse")
        self._comp_tree.grid(row=1, column=0, sticky="nsew")
        comp_sb = ttk.Scrollbar(comp_box, orient="vertical", command=self._comp_tree.yview)
        comp_sb.grid(row=1, column=1, sticky="ns")
        self._comp_tree.configure(yscrollcommand=comp_sb.set)
        self._comp_tree_map: dict[str, str] = {}
        self._selected_component: Optional[str] = None
        self._comp_tree.bind("<<TreeviewSelect>>", self._on_comp_tree_select)
        left_nav.add(comp_box, weight=2)

        self.palette = sp.PaletteView(left, self)
        self.palette.pack(side="left", fill="both", expand=True)
        paned.add(left, weight=0)

        center = tk.Frame(paned, bg=sp.UI["panel"])
        self.workspace = sp.WorkspaceView(center, self)
        self.workspace.pack(fill="both", expand=True)
        self.workspace.set_file(self.project.files[0])
        paned.add(center, weight=3)

        right = ttk.Frame(paned, width=350)
        self.code_pane = sp.CodePane(right, self)
        self.code_pane.pack(fill="both", expand=True)
        paned.add(right, weight=1)

        self.bind("<Map>", lambda _e: self.after(60, self._init_sashes))
        self.after(120, self._init_sashes)

        self._install_separate_category_lists()
        self.palette.category = "zeno_gfx"
        self.categories.selected = "zeno_gfx"
        self.palette.rebuild()
        self._update_preview()

    def _install_separate_category_lists(self):
        """Show only the selected category or Screen/UI component in the palette."""
        pal = self.palette
        orig_spec_ids = pal.spec_ids
        orig_cat_items = pal.category_items

        def category_items_clean(cat: str):
            items = orig_cat_items(cat)
            if cat == "functions":
                items = [it for it in items if not (it[0] == "button" and it[1][0] == "Make a Block")]
            return items

        def spec_ids_separate():
            if pal.query():
                return orig_spec_ids()
            comp = getattr(self, "_selected_component", None)
            if comp == "__screen__":
                return [("block", bid) for bid in ("zeno_main_loop", "zeno_switch_screen", "zeno_clear") if bid in sp.SPECS]
            if comp:
                prefix = f"zeno_ui::{comp}::"
                return [("block", bid) for bid in sp.PALETTE.get("zeno_ui", []) if bid.startswith(prefix) and bid in sp.SPECS]
            cat = pal.category if pal.category in sp.CATS else sp.CAT_ORDER[0]
            return category_items_clean(cat)

        def show_category_separate(cat: str, animate: bool = True):
            self._selected_component = None
            if hasattr(self, "_comp_tree"):
                self._comp_tree.selection_remove(*self._comp_tree.selection())
            pal.category = cat
            pal.rebuild()
            try:
                pal.canvas.yview_moveto(0.0)
            except Exception:
                pass

        pal.category_items = category_items_clean
        pal.spec_ids = spec_ids_separate
        pal.show_category = show_category_separate

    def _on_comp_tree_select(self, _event=None):
        sel = self._comp_tree.selection()
        if not sel:
            return
        target = self._comp_tree_map.get(sel[0])
        if target:
            self._selected_component = target
            self.palette.rebuild()
            try:
                self.palette.canvas.yview_moveto(0.0)
            except Exception:
                pass

    def _init_sashes(self):
        if getattr(self, "_sashes_done", False):
            return
        try:
            self.update_idletasks()
            w = self._paned.winfo_width()
            if w < 500:
                return
            left_w = min(490, max(420, int(w * 0.33)))
            right_w = min(380, max(300, int(w * 0.25)))
            self._paned.sashpos(0, left_w)
            self._paned.sashpos(1, w - right_w)
            self._sashes_done = True
        except Exception:
            pass

    # ── Host interface expected by ScratchPy widgets ───────────────────────
    def ui(self, fn):
        self.after(0, fn)

    def animations_on(self) -> bool:
        return True

    def interpreter(self) -> str:
        return sys.executable

    def status(self, msg: str):
        self._status_var.set(msg)

    def over_palette(self, xr: int, yr: int = 0) -> bool:
        try:
            px = self.palette.winfo_rootx()
            pw = self.palette.winfo_width()
            return px <= xr <= px + pw
        except Exception:
            return False

    def push_undo(self):
        try:
            self.undo_stack.append(self.project.snapshot())
        except Exception:
            return
        if len(self.undo_stack) > 60:
            self.undo_stack.pop(0)

    def undo(self):
        if not self.undo_stack:
            self.status("Nothing left to undo.")
            return
        snap = self.undo_stack.pop()
        try:
            data = json.loads(snap)
        except Exception:
            return
        self.project = sp.Project.from_json(data)
        self.renderer.project = self.project
        self.workspace.set_file(self.project.files[0])
        self.palette.rebuild()
        self._update_preview()
        self.status("Undone.")

    def on_change(self):
        self.project.dirty = True
        if self._preview_job:
            try:
                self.after_cancel(self._preview_job)
            except Exception:
                pass
        self._preview_job = self.after(120, self._update_preview)

    def _update_preview(self):
        self._preview_job = None
        code = self.get_generated_code()
        self.code_pane.show(code or "# Drag blocks from the palette onto the workspace.")

    def export_current(self):
        if self.on_send_to_scripter:
            self.on_send_to_scripter()

    def open_folder(self):
        self.status("Use Python Scripter to save/browse files.")

    def _zoom(self, delta: float):
        self.renderer.set_scale(self.renderer.scale + delta)
        self.workspace.set_file(self.project.files[0])
        self.palette.rebuild()

    def make_variable(self, then: Optional[Callable[[str], None]] = None):
        name = simpledialog.askstring("New Variable", "Variable name:", parent=self)
        if not name:
            return
        ident = _safe_ident(name, "var")
        init_val = simpledialog.askstring(
            "Initial Value",
            f"Initial value for '{ident}' (e.g. 0, \"text\", True):",
            initialvalue=self.project.var_init.get(ident, "0"),
            parent=self,
        )
        if init_val is None:
            init_val = "0"
        init_val = init_val.strip() or "0"
        self.push_undo()
        if ident not in self.project.variables:
            self.project.variables.append(ident)
        self.project.var_init[ident] = init_val
        sp.ensure_var_spec(ident)
        self.on_change()
        self.palette.rebuild()
        if then:
            then(ident)

    def make_list(self, then: Optional[Callable[[str], None]] = None):
        name = simpledialog.askstring("New List", "List name:", parent=self)
        if not name:
            return
        ident = _safe_ident(name, "items")
        if ident not in self.project.lists:
            self.push_undo()
            self.project.lists.append(ident)
            sp.ensure_list_spec(ident)
            self.on_change()
        self.palette.rebuild()
        if then:
            then(ident)

    def make_function(self):
        dlg = sp.FunctionDialog(self.winfo_toplevel(), self)
        self.wait_window(dlg.top)
        result = dlg.result
        if not result:
            return
        self.push_undo()
        existing = self.project.function_by_name(result["name"])
        if existing:
            existing.update(result)
        else:
            self.project.functions.append(result)
        sp.ensure_func_specs(result)
        spec = sp.SPECS.get("func::%s::def" % result["name"])
        if spec is not None:
            blk = sp.Block(spec)
            blk.x, blk.y = 80.0, 80.0
            self.project.files[0].scripts.append(blk)
        self.workspace.set_file(self.project.files[0])
        self.palette.rebuild()
        self.on_change()

    def open_packages(self):
        messagebox.showinfo("Packages", "Use Python Scripter to manage device libraries.", parent=self)

    def open_sound(self):
        pass

    def web_tester(self):
        pass

    # ── Zeno OS IDE Actions ────────────────────────────────────────────────
    def _handle_sync(self):
        if self.on_sync_widgets:
            self.on_sync_widgets()

    def _handle_clear(self):
        f = self.project.files[0]
        if not f.scripts:
            return
        if messagebox.askyesno("Clear Blocks", "Remove all blocks from the workspace?", parent=self):
            self.push_undo()
            f.scripts.clear()
            self.workspace.set_file(f)
            self.on_change()

    def sync_widgets(self, widgets: list):
        """Register current screen's UI Studio widgets as blocks in Zeno UI."""
        for bid in self._zeno_ui_spec_ids:
            sp.unregister(bid)
        self._zeno_ui_spec_ids.clear()

        for w in widgets:
            wname = _safe_ident(getattr(w, "name", "widget"))
            wtype = getattr(w, "type", "Widget")

            if wtype == "Keyboard":
                for mname, lbl, code_tpl in (
                    ("open", f"{wname}.open()", f"{wname}.open()"),
                    ("close", f"{wname}.close()", f"{wname}.close()"),
                    ("clear_buffer", f"{wname}.clear_buffer()", f"{wname}.clear_buffer()"),
                ):
                    bid = f"zeno_ui::{wname}::{mname}"
                    sp.B(bid, "zeno_ui", "stack", lbl, code=code_tpl, dynamic=True)
                    self._zeno_ui_spec_ids.append(bid)
                bid_buf = f"zeno_ui::{wname}::get_buffer"
                sp.B(bid_buf, "zeno_ui", "reporter", f"{wname}.get_buffer()",
                     code=f"{wname}.get_buffer()", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_buf)
                continue

            if wtype in ("Button", "Toggle", "Checkbox", "Slider", "List", "Dropdown", "Tabs"):
                bid_ev = f"zeno_ui::{wname}::on_event"
                sp.B(bid_ev, "zeno_ui", "c", f"when {wname} event",
                     code=f"def on_{wname}_event(*args):\n    {{BODY0}}", dynamic=True,
                     tip=f"Runs automatically when {wname} is clicked or changed.")
                self._zeno_ui_spec_ids.append(bid_ev)

            bid_draw = f"zeno_ui::{wname}::draw"
            sp.B(bid_draw, "zeno_ui", "stack", f"{wname}.draw()",
                 code=f"{wname}.draw()", dynamic=True)
            self._zeno_ui_spec_ids.append(bid_draw)

            if wtype in ("Button", "Label"):
                bid_txt = f"zeno_ui::{wname}::set_text"
                sp.B(bid_txt, "zeno_ui", "stack", f"{wname} set text %s(text,Hello)",
                     code=f"{wname}.set_text({{text}})", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_txt)
            if wtype in ("Slider", "ProgressBar", "Toggle", "Checkbox"):
                bid_val = f"zeno_ui::{wname}::set_value"
                sp.B(bid_val, "zeno_ui", "stack", f"{wname} set value %n(value,50)",
                     code=f"{wname}.set_value({{value}})", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_val)
                bid_get = f"zeno_ui::{wname}::value"
                sp.B(bid_get, "zeno_ui", "reporter", f"{wname}.value",
                     code=f"{wname}.value", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_get)
            if wtype in ("Dropdown", "List", "Tabs"):
                bid_sel = f"zeno_ui::{wname}::selected"
                sp.B(bid_sel, "zeno_ui", "reporter", f"{wname}.selected",
                     code=f"{wname}.selected", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_sel)
            if wtype == "Chart":
                bid_pt = f"zeno_ui::{wname}::push"
                sp.B(bid_pt, "zeno_ui", "stack", f"{wname} push %n(val,50)",
                     code=f"{wname}.push({{val}})", dynamic=True)
                self._zeno_ui_spec_ids.append(bid_pt)

        if hasattr(self, "_comp_tree"):
            self._comp_tree.delete(*self._comp_tree.get_children())
            self._comp_tree_map.clear()
            scr_id = self._comp_tree.insert("", "end", text="📱 Screen1", open=True)
            self._comp_tree_map[scr_id] = "__screen__"
            for w in widgets:
                wn = _safe_ident(getattr(w, "name", "widget"))
                wt = getattr(w, "type", "Widget")
                cid = self._comp_tree.insert(scr_id, "end", text=f"[{wt[:3]}] {wn}")
                self._comp_tree_map[cid] = wn

        if hasattr(self, "palette"):
            self.palette.rebuild()

    def get_defined_functions(self) -> list[str]:
        """Return function names defined in the active Blocks Editor workspace."""
        f = self.project.files[0]
        names: list[str] = []
        for fn in self.project.functions:
            pyn = sp.ident(fn.get("name", ""), "")
            if pyn and pyn not in names:
                names.append(pyn)
        for script in f.scripts:
            if script.spec.id in ("zeno_def_fn", "zeno_def_fn_params"):
                fn_name = str(script.values.get("name", "my_func")).strip() or "my_func"
                if fn_name not in names:
                    names.append(fn_name)
            elif script.spec.id == "event_start" and script.next is not None:
                if "blocks_logic" not in names:
                    names.append("blocks_logic")
        return names

    def get_generated_code(self) -> str:
        import re
        f = self.project.files[0]
        if not f.scripts:
            return ""
        cg = sp.CodeGen(self.project, f)
        raw = cg.generate().strip()
        if raw.startswith('"""'):
            end = raw.find('"""', 3)
            if end != -1 and "generated by ScratchPy Studio" in raw[:end + 3]:
                raw = raw[end + 3:].lstrip("\r\n")

        # Never override UI Studio's main(); rename ScratchPy's green-flag main() -> blocks_logic()
        raw = re.sub(r'^def main\(\):', 'def blocks_logic():', raw, flags=re.MULTILINE)
        raw = re.sub(
            r'\n*if __name__ == ["\']__main__["\']:\s*\n\s*main\(\)\s*$',
            '',
            raw,
            flags=re.MULTILINE,
        ).strip()

        # Also emit top-level hat/C-blocks (zeno_def_fn, zeno_def_fn_params, zeno_main_loop, zeno_ui::*::on_event)
        # and top-level zeno_global_var definitions before any function
        extra_globals: list[str] = []
        extra_funcs: list[str] = []
        extra_imports: list[str] = []
        extra_helpers: list[str] = []
        for script in f.scripts:
            sid = script.spec.id
            if sid == "zeno_global_var":
                g_name = _safe_ident(str(script.values.get("var", "my_var")), "my_var")
                g_val = str(script.values.get("val", "0")).strip() or "0"
                extra_globals.append(f"{g_name} = {g_val}")
                continue
            if sid in ("zeno_def_fn", "zeno_def_fn_params", "zeno_main_loop"):
                fn_cg = sp.CodeGen(self.project, f)
                body_root = script.next if script.spec.shape == "hat" else (script.branches[0] if script.branches else None)
                body_lines = fn_cg.stack(body_root)
                if not body_lines:
                    body_lines = ["pass"]
                param_names: set[str] = set()
                if sid == "zeno_main_loop":
                    header = "def main():"
                elif sid == "zeno_def_fn_params":
                    fn_name = str(script.values.get("name", "my_func")).strip() or "my_func"
                    params = str(script.values.get("params", "")).strip()
                    param_names = {p.strip().split("=")[0].strip() for p in params.split(",") if p.strip()}
                    header = f"def {fn_name}({params}):"
                else:
                    fn_name = str(script.values.get("name", "my_func")).strip() or "my_func"
                    header = f"def {fn_name}():"
                g_used = [g for g in fn_cg.globals_used(body_root) if g not in param_names]
                if g_used and body_lines != ["pass"]:
                    body_lines.insert(0, "global " + ", ".join(g_used))
                for imp in fn_cg.imports:
                    if imp not in raw and imp not in extra_imports:
                        extra_imports.append(imp)
                for h in fn_cg.helpers:
                    if h not in raw and h not in extra_helpers:
                        extra_helpers.append(h)
                extra_funcs.append("\n".join([header] + [f"    {ln}" for ln in body_lines]))
            elif sid.startswith("zeno_ui::") and sid.endswith("::on_event"):
                fn_cg = sp.CodeGen(self.project, f)
                body_root = script.branches[0] if script.branches else None
                g_used = fn_cg.globals_used(body_root)
                lines = fn_cg.stack(script)
                if lines and g_used:
                    lines.insert(1, "    global " + ", ".join(g_used))
                for imp in fn_cg.imports:
                    if imp not in raw and imp not in extra_imports:
                        extra_imports.append(imp)
                for h in fn_cg.helpers:
                    if h not in raw and h not in extra_helpers:
                        extra_helpers.append(h)
                if lines:
                    extra_funcs.append("\n".join(lines))

        if not any(s.spec.id == "event_start" for s in f.scripts):
            raw = re.sub(
                r'def blocks_logic\(\):\s*\n\s*"""Everything under the green flag\."""\s*\n\s*pass\s*',
                '',
                raw,
            ).strip()

        if extra_funcs:
            raw = re.sub(
                r"\n*# \d+ scripts? in this tab (?:is|are) not connected to a hat\n# block, so (?:it was|they were) not included\.\s*",
                "\n",
                raw,
            ).strip()

        if extra_globals:
            raw = "\n".join(extra_globals) + ("\n\n" + raw if raw else "")
        if extra_helpers:
            raw = "\n\n".join(extra_helpers) + ("\n\n" + raw if raw else "")
        if extra_imports:
            raw = "\n".join(extra_imports) + ("\n\n" + raw if raw else "")
        if extra_funcs:
            raw = (raw + "\n\n" if raw else "") + "\n\n".join(extra_funcs)
        return raw.strip()
