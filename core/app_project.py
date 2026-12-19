"""
app_project.py — Shared Zeno OS App Project & Bidirectional Script/UI Sync.

Holds the active Zeno OS application bundle in memory:
    <AppName>/
        <AppName>.py
        metadata.txt    (name=..., logo=..., permissions=...)
        logo.<ext>      (50x50 bmp / png / jpg)

Allows editing <AppName>.py and metadata.txt in Python Scripter while keeping
UI Studio's Project Explorer, Logo preview, Metadata, and Visual Canvas in sync.
"""

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from core.app_builder import (
    DEFAULT_PERMISSIONS,
    build_metadata_txt,
    generate_default_logo_bmp,
)


def _eval_color_node(node: Optional[ast.AST], env: Optional[dict] = None) -> str:
    """Best-effort convert a Graphics color AST node (gfx.color565(r,g,b), variable, or constant) to '#rrggbb'."""
    if node is None:
        return ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("#"):
        return node.value
    if isinstance(node, ast.Name):
        if env and f"__col_{node.id}" in env:
            return env[f"__col_{node.id}"]
        return ""
    if isinstance(node, ast.Call):
        func = node.func
        attr = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if attr == "color565" and len(node.args) >= 3:
            try:
                r = int(_eval_num(node.args[0], env or {}, ast.literal_eval(node.args[0]) if isinstance(node.args[0], ast.Constant) else 0))
                g = int(_eval_num(node.args[1], env or {}, ast.literal_eval(node.args[1]) if isinstance(node.args[1], ast.Constant) else 0))
                b = int(_eval_num(node.args[2], env or {}, ast.literal_eval(node.args[2]) if isinstance(node.args[2], ast.Constant) else 0))
                return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"
            except Exception:
                return ""
        if attr == "theme" and node.args:
            tkey = _lit(node.args[0], "")
            theme_cols = {
                "bg": "#000000",
                "surface": "#1c1c1e",
                "surface_alt": "#2c2c2e",
                "border": "#464648",
                "text": "#ffffff",
                "text_muted": "#96969b",
                "accent": "#0a84ff",
                "success": "#30d158",
                "danger": "#ff453a",
                "warning": "#ff9f0a",
            }
            return theme_cols.get(str(tkey), "")
    if isinstance(node, ast.Attribute):
        named = {
            "BLACK": "#000000",
            "WHITE": "#ffffff",
            "GRAY": "#808080",
            "LIGHT_GRAY": "#c8c8c8",
            "DARK_GRAY": "#3c3c3c",
            "RED": "#ff3b30",
            "GREEN": "#34c759",
            "BLUE": "#007aff",
            "YELLOW": "#ffcc00",
            "ORANGE": "#ff9500",
            "CYAN": "#00ffff",
            "MAGENTA": "#ff00ff",
            "PURPLE": "#af52de",
            "PINK": "#ffc0cb",
            "BROWN": "#a52a2a",
            "ACCENT_BLUE": "#0a84ff",
            "ACCENT_GREEN": "#30d158",
            "ACCENT_RED": "#ff453a",
            "ACCENT_ORANGE": "#ff9f0a",
            "ACCENT_YELLOW": "#ffd60a",
            "ACCENT_PURPLE": "#bf5af2",
        }
        return named.get(node.attr, "")
    return ""


def _eval_str(node: Optional[ast.AST], env: dict, default: str = "") -> str:
    if node is None:
        return default
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and f"__str_{node.id}" in env:
        return env[f"__str_{node.id}"]
    return default


def _lit(node: Optional[ast.AST], default=None):
    if node is None:
        return default
    try:
        return ast.literal_eval(node)
    except Exception:
        return default


def _eval_num(node: Optional[ast.AST], env: dict, default=None):
    """Safely evaluate numeric/coordinate expressions using known constants (e.g. PAD_X + 82, gfx.HEIGHT - 38)."""
    if node is None:
        return default
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name):
        return env.get(node.id, default)
    if isinstance(node, ast.Attribute):
        if node.attr in ("WIDTH", "HEIGHT"):
            return env.get(node.attr, default)
        return env.get(f"{getattr(node.value, 'id', '')}.{node.attr}", default)
    if isinstance(node, ast.UnaryOp):
        v = _eval_num(node.operand, env, None)
        if v is None:
            return default
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return +v
    if isinstance(node, ast.BinOp):
        l = _eval_num(node.left, env, None)
        r = _eval_num(node.right, env, None)
        if l is None or r is None:
            return default
        try:
            if isinstance(node.op, ast.Add):
                return l + r
            if isinstance(node.op, ast.Sub):
                return l - r
            if isinstance(node.op, ast.Mult):
                return l * r
            if isinstance(node.op, ast.Div):
                return l / r if r != 0 else default
            if isinstance(node.op, ast.FloorDiv):
                return l // r if r != 0 else default
            if isinstance(node.op, ast.Mod):
                return l % r if r != 0 else default
        except Exception:
            return default
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = node.func.id
        vals = [_eval_num(a, env, None) for a in node.args]
        if any(v is None for v in vals) or not vals:
            return default
        if fn == "min":
            return min(vals)
        if fn == "max":
            return max(vals)
        if fn == "int":
            return int(vals[0])
        if fn == "abs":
            return abs(vals[0])
    return default


def _update_env_from_assign(node: ast.Assign, env: dict):
    """Record scalar numeric, string, color, and list assignments."""
    if len(node.targets) != 1:
        return
    tgt = node.targets[0]
    if isinstance(tgt, ast.Name):
        v = _eval_num(node.value, env, None)
        if v is not None:
            env[tgt.id] = v
            return
        col = _eval_color_node(node.value, env)
        if col:
            env[f"__col_{tgt.id}"] = col
            return
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            env[f"__str_{tgt.id}"] = node.value.value
            return
        if isinstance(node.value, (ast.List, ast.Tuple)):
            items = []
            for el in node.value.elts:
                c = _eval_color_node(el, env)
                if c:
                    items.append(("color", c))
                else:
                    nv = _eval_num(el, env, None)
                    if nv is not None:
                        items.append(("num", nv))
                    elif isinstance(el, ast.Constant):
                        items.append(("lit", el.value))
            if items:
                env[f"__list_{tgt.id}"] = items
    elif isinstance(tgt, (ast.Tuple, ast.List)) and isinstance(node.value, (ast.Tuple, ast.List)):
        if len(tgt.elts) == len(node.value.elts):
            for t_el, v_el in zip(tgt.elts, node.value.elts):
                if isinstance(t_el, ast.Name):
                    v = _eval_num(v_el, env, None)
                    if v is not None:
                        env[t_el.id] = v


def _update_env_from_augassign(node: ast.AugAssign, env: dict):
    if not isinstance(node.target, ast.Name):
        return
    name = node.target.id
    cur = env.get(name)
    rhs = _eval_num(node.value, env, None)
    if cur is None or rhs is None:
        return
    if isinstance(node.op, ast.Add):
        env[name] = cur + rhs
    elif isinstance(node.op, ast.Sub):
        env[name] = cur - rhs


def parse_graphics_script(code: str) -> Optional[dict]:
    """
    Parse a Graphics.py MicroPython script into screen + widget dicts
    so edits made in Python Scripter can sync back into UI Studio.
    Returns None if syntax is invalid or no UIWindow/widgets are found.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None

    app_name = None
    app_author = None
    app_version = None
    screens: list[dict] = []

    _WIDGET_CLASS_MAP = {
        "UIButton": "Button",
        "UILabel": "Label",
        "UIText": "Label",
        "UIToggle": "Toggle",
        "UISwitch": "Toggle",
        "UICheckbox": "Checkbox",
        "UISlider": "Slider",
        "UIProgressBar": "ProgressBar",
        "UICard": "Card",
        "UIList": "List",
        "UIDropdown": "Dropdown",
        "UITabs": "Tabs",
        "UITabBar": "Tabs",
        "UIChart": "Chart",
    }

    base_env: dict = {"WIDTH": 480, "HEIGHT": 320}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            _update_env_from_assign(node, base_env)
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                tname = node.targets[0].id
                val = _lit(node.value)
                if tname == "APP_NAME" and isinstance(val, str):
                    app_name = val
                elif tname == "APP_AUTHOR" and isinstance(val, str):
                    app_author = val
                elif tname == "APP_VERSION" and isinstance(val, str):
                    app_version = val

    def extract_screen_from_stmts(stmts: list[ast.stmt], default_name: str, env: Optional[dict] = None) -> Optional[dict]:
        local_env = dict(env or base_env)
        scr_meta = {
            "name": default_name,
            "title": default_name,
            "theme": "dark",
            "screen_bg": "",
            "taskbar_bg": "",
            "title_fg": "",
            "taskbar_h": 35,
            "orientation": "Landscape (480x320)",
            "exit_btn": True,
            "widgets": [],
        }
        found_window = False

        def iter_stmts(block: list[ast.stmt]):
            for s in block:
                if isinstance(s, ast.For) and isinstance(s.target, ast.Name):
                    seq = None
                    if isinstance(s.iter, ast.Name):
                        seq = local_env.get(f"__list_{s.iter.id}")
                    elif isinstance(s.iter, (ast.List, ast.Tuple)):
                        seq = []
                        for el in s.iter.elts:
                            c = _eval_color_node(el, local_env)
                            if c:
                                seq.append(("color", c))
                            else:
                                nv = _eval_num(el, local_env, None)
                                if nv is not None:
                                    seq.append(("num", nv))
                    if seq:
                        var = s.target.id
                        for kind, val in seq:
                            if kind == "color":
                                local_env[f"__col_{var}"] = val
                            elif kind == "num":
                                local_env[var] = val
                            yield from iter_stmts(s.body)
                        continue
                yield s
                if isinstance(s, ast.Try):
                    yield from iter_stmts(s.body)
                elif isinstance(s, (ast.If, ast.With)):
                    yield from iter_stmts(s.body)

        used_names: set[str] = set()
        for st in iter_stmts(stmts):
            if isinstance(st, ast.AugAssign):
                _update_env_from_augassign(st, local_env)
                continue
            # gfx.set_mode("light", ...) or widget.destroy() / widget.hide()
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
                call = st.value
                attr = call.func.attr if isinstance(call.func, ast.Attribute) else ""
                if attr == "set_mode" and call.args:
                    m = _lit(call.args[0])
                    if m in ("dark", "light"):
                        scr_meta["theme"] = m
                elif attr == "set_rotation" and call.args:
                    rot = _lit(call.args[0])
                    if rot in (0, 2):
                        scr_meta["orientation"] = "Portrait (320x480)"
                        local_env["WIDTH"], local_env["HEIGHT"] = 320, 480
                elif attr in ("destroy", "hide") and isinstance(call.func.value, ast.Name):
                    target_name = call.func.value.id
                    scr_meta["widgets"] = [w for w in scr_meta["widgets"] if w.get("name") != target_name]

            if not isinstance(st, ast.Assign):
                continue
            _update_env_from_assign(st, local_env)
            if not isinstance(st.value, ast.Call):
                continue
            call = st.value
            cls_name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            kw = {k.arg: k.value for k in call.keywords if k.arg}

            if cls_name == "UIWindow":
                found_window = True
                if "title" in kw:
                    t = _eval_str(kw["title"], local_env, "")
                    if t:
                        scr_meta["title"] = t
                if "background" in kw:
                    bg = _eval_color_node(kw["background"], local_env)
                    if bg:
                        scr_meta["screen_bg"] = "" if bg == "#000000" else bg
                if "taskbar_color" in kw:
                    scr_meta["taskbar_bg"] = _eval_color_node(kw["taskbar_color"], local_env)
                if "title_color" in kw:
                    scr_meta["title_fg"] = _eval_color_node(kw["title_color"], local_env)
                if "taskbar_height" in kw:
                    th = _eval_num(kw["taskbar_height"], local_env, None)
                    if isinstance(th, (int, float)):
                        scr_meta["taskbar_h"] = int(th)
                if "exit_button" in kw:
                    eb = _lit(kw["exit_button"])
                    if isinstance(eb, bool):
                        scr_meta["exit_btn"] = eb
                continue

            if cls_name in ("VirtualKeyboard", "Keyboard", "VitualKeyboard"):
                vname = st.targets[0].id if (len(st.targets) == 1 and isinstance(st.targets[0], ast.Name)) else "keyboard_1"
                kb_h = int(_lit(kw.get("height") or (call.args[0] if call.args else None), 140) or 140)
                sw, sh = (320, 480) if scr_meta["orientation"].startswith("Portrait") else (480, 320)
                kb_h = min(kb_h, max(80, sh - 60))
                scr_meta["widgets"].append({
                    "type": "Keyboard",
                    "name": vname,
                    "x": 8,
                    "y": max(35, sh - kb_h - 8),
                    "w": sw - 16,
                    "h": kb_h,
                    "label": "Keyboard",
                    "color": "",
                    "extra": {"auto_show": True},
                })
                continue

            wtype = _WIDGET_CLASS_MAP.get(cls_name)
            if not wtype:
                continue

            vname = st.targets[0].id if (len(st.targets) == 1 and isinstance(st.targets[0], ast.Name)) else f"{wtype.lower()}_1"
            if vname in used_names:
                n = 2
                while f"{vname}_{n}" in used_names:
                    n += 1
                vname = f"{vname}_{n}"
            used_names.add(vname)
            args = call.args
            x = int(_eval_num(args[1], local_env, 20) if len(args) > 1 else 20)
            y = int(_eval_num(args[2], local_env, 50) if len(args) > 2 else 50)
            w = 120
            h = 30
            label = ""
            color = ""
            extra: dict = {}

            if wtype == "Label":
                txt = _lit(args[3], "Label") if len(args) > 3 else _lit(kw.get("text"), "Label")
                label = str(txt)
                color = _eval_color_node(kw["color"]) if "color" in kw else ""
                if "scale" in kw:
                    extra["scale"] = int(_lit(kw["scale"], 1) or 1)
                if "align" in kw:
                    extra["align"] = str(_lit(kw["align"], "left") or "left")
            elif wtype == "Checkbox":
                txt = _lit(args[3], "Checkbox") if len(args) > 3 else _lit(kw.get("label"), "Checkbox")
                label = str(txt)
                color = _eval_color_node(kw["color"]) if "color" in kw else ""
                if "value" in kw:
                    extra["value"] = bool(_lit(kw["value"], False))
                if "size" in kw:
                    extra["size"] = int(_lit(kw["size"], 22) or 22)
            else:
                w = int(_eval_num(args[3], local_env, 120) if len(args) > 3 else 120)
                h = int(_eval_num(args[4], local_env, 30) if len(args) > 4 else 30)
                if wtype == "Button":
                    txt = _lit(args[5], "Button") if len(args) > 5 else _lit(kw.get("text"), "Button")
                    label = str(txt if txt is not None else "")
                    color = _eval_color_node(kw["color"], local_env) if "color" in kw else ""
                    if "text_color" in kw:
                        extra["text_color"] = _eval_color_node(kw["text_color"], local_env)
                    if "radius" in kw:
                        extra["radius"] = int(_lit(kw["radius"], 8) or 8)
                    if "scale" in kw:
                        extra["scale"] = int(_lit(kw["scale"], 1) or 1)
                elif wtype == "Toggle":
                    color = _eval_color_node(kw["on_color"]) if "on_color" in kw else ""
                    if "value" in kw:
                        extra["value"] = bool(_lit(kw["value"], False))
                elif wtype == "Slider":
                    color = _eval_color_node(kw["color"]) if "color" in kw else ""
                    for k_name, dval in (("min_val", 0), ("max_val", 100), ("value", 50), ("step", 1)):
                        if k_name in kw:
                            extra[k_name] = int(_lit(kw[k_name], dval) or dval)
                elif wtype == "ProgressBar":
                    color = _eval_color_node(kw["color"]) if "color" in kw else ""
                    for k_name, dval in (("value", 60), ("min_val", 0), ("max_val", 100), ("radius", 6)):
                        if k_name in kw:
                            extra[k_name] = int(_lit(kw[k_name], dval) or dval)
                    if "show_percent" in kw:
                        extra["show_percent"] = bool(_lit(kw["show_percent"], True))
                elif wtype == "Card":
                    label = _eval_str(kw.get("title"), local_env, "")
                    color = _eval_color_node(kw["bg"], local_env) if "bg" in kw else ""
                    if "border" in kw:
                        extra["border"] = _eval_color_node(kw["border"], local_env)
                    if "radius" in kw:
                        extra["radius"] = int(_lit(kw["radius"], 10) or 10)
                elif wtype == "List":
                    items = _lit(kw.get("items"), ["Item 1", "Item 2", "Item 3"])
                    if isinstance(items, list):
                        extra["items"] = ", ".join(str(i) for i in items)
                    if "item_h" in kw:
                        extra["item_h"] = int(_lit(kw["item_h"], 30) or 30)
                elif wtype == "Dropdown":
                    opts = _lit(kw.get("options"), ["Option 1", "Option 2", "Option 3"])
                    if isinstance(opts, list):
                        extra["options"] = ", ".join(str(i) for i in opts)
                    if "selected" in kw:
                        extra["selected"] = int(_lit(kw["selected"], 0) or 0)
                elif wtype == "Tabs":
                    tabs = _lit(kw.get("tabs"), ["Tab 1", "Tab 2", "Tab 3"])
                    if isinstance(tabs, list):
                        extra["tabs"] = ", ".join(str(i) for i in tabs)
                    if "selected" in kw:
                        extra["selected"] = int(_lit(kw["selected"], 0) or 0)
                elif wtype == "Chart":
                    color = _eval_color_node(kw["color"]) if "color" in kw else ""
                    data = _lit(kw.get("data"), [20, 45, 30, 75, 60])
                    if isinstance(data, list):
                        extra["data"] = ", ".join(str(i) for i in data)
                    if "mode" in kw:
                        extra["mode"] = str(_lit(kw["mode"], "line") or "line")
                    for k_name, dval in (("min_val", 0), ("max_val", 100)):
                        if k_name in kw:
                            extra[k_name] = int(_lit(kw[k_name], dval) or dval)

            scr_meta["widgets"].append({
                "type": wtype,
                "name": vname,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "label": label,
                "color": color,
                "extra": extra,
            })

        return scr_meta if (found_window or scr_meta["widgets"]) else None

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("build_"):
            sname = node.name[len("build_"):] or "Screen1"
            parsed = extract_screen_from_stmts(node.body, sname)
            if parsed:
                screens.append(parsed)

    if not screens:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                parsed = extract_screen_from_stmts(node.body, app_name or "Screen1")
                if parsed:
                    screens.append(parsed)
                    break

    if not screens:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                parsed = extract_screen_from_stmts(node.body, node.name or "Screen1")
                if parsed:
                    screens.append(parsed)

    if not screens:
        top_parsed = extract_screen_from_stmts(tree.body, app_name or "Screen1")
        if top_parsed:
            screens.append(top_parsed)

    if not screens:
        return None

    return {
        "app_name": app_name,
        "app_author": app_author,
        "app_version": app_version,
        "screens": screens,
    }


def patch_graphics_script(code: str, widgets_by_name: dict[str, dict]) -> str:
    """Update widget coordinates/sizes/labels in an existing Python script without overwriting custom logic."""
    if not code or not widgets_by_name:
        return code
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code

    lines = code.splitlines(keepends=True)
    # Build line-start byte/char offsets
    line_starts = [0]
    for ln in lines:
        line_starts.append(line_starts[-1] + len(ln))

    def to_offset(lineno: int, col: int) -> int:
        # ast col_offset is UTF-8 byte offset on the line
        raw_line = lines[lineno - 1].encode("utf-8")[:col]
        return line_starts[lineno - 1] + len(raw_line.decode("utf-8", errors="replace"))

    edits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        tgt = node.targets[0]
        if not isinstance(tgt, ast.Name) or tgt.id not in widgets_by_name:
            continue
        if not isinstance(node.value, ast.Call):
            continue
        wdata = widgets_by_name[tgt.id]
        call = node.value
        args = call.args
        wtype = wdata.get("type", "")
        if len(args) >= 3:
            edits.append((to_offset(args[1].lineno, args[1].col_offset), to_offset(args[1].end_lineno, args[1].end_col_offset), str(int(wdata["x"]))))
            edits.append((to_offset(args[2].lineno, args[2].col_offset), to_offset(args[2].end_lineno, args[2].end_col_offset), str(int(wdata["y"]))))
        if wtype not in ("Label", "Checkbox", "Keyboard") and len(args) >= 5:
            edits.append((to_offset(args[3].lineno, args[3].col_offset), to_offset(args[3].end_lineno, args[3].end_col_offset), str(int(wdata["w"]))))
            edits.append((to_offset(args[4].lineno, args[4].col_offset), to_offset(args[4].end_lineno, args[4].end_col_offset), str(int(wdata["h"]))))
        if wtype == "Button" and len(args) >= 6:
            edits.append((to_offset(args[5].lineno, args[5].col_offset), to_offset(args[5].end_lineno, args[5].end_col_offset), repr(str(wdata.get("label", "")))))
        elif wtype in ("Label", "Checkbox") and len(args) >= 4:
            edits.append((to_offset(args[3].lineno, args[3].col_offset), to_offset(args[3].end_lineno, args[3].end_col_offset), repr(str(wdata.get("label", "")))))
        for kw in call.keywords:
            if kw.arg == "text" and wtype in ("Button", "Label"):
                edits.append((to_offset(kw.value.lineno, kw.value.col_offset), to_offset(kw.value.end_lineno, kw.value.end_col_offset), repr(str(wdata.get("label", "")))))

    if not edits:
        return code
    # Apply from end to start
    edits.sort(key=lambda e: e[0], reverse=True)
    out = code
    for start, end, rep in edits:
        out = out[:start] + rep + out[end:]
    return out


@dataclass
class ZenoAppProject:
    """Shared in-memory Zeno OS App Project synced between UI Studio & Python Scripter."""
    app_name: str = "MyZenoApp"
    author: str = "ZenoDev"
    version: str = "1.0.0"
    permissions: str = DEFAULT_PERMISSIONS
    logo_bytes: Optional[bytes] = None
    logo_filename: str = "logo.bmp"
    script_code: str = ""
    source_kind: str = "studio"  # "studio" | "scripter"
    _listeners: list[Callable[[str], None]] = field(default_factory=list)

    def __post_init__(self):
        if self.logo_bytes is None:
            self.logo_bytes = generate_default_logo_bmp(self.app_name)

    def add_listener(self, fn: Callable[[str], None]):
        if fn not in self._listeners:
            self._listeners.append(fn)

    def notify(self, source: str = "studio"):
        for fn in list(self._listeners):
            try:
                fn(source)
            except Exception:
                pass

    @property
    def script_filename(self) -> str:
        name = "".join(c if (c.isalnum() or c == "_") else "_" for c in (self.app_name or "MyZenoApp").strip())
        return f"{name or 'MyZenoApp'}.py"

    def get_metadata_text(self) -> str:
        return build_metadata_txt(
            self.app_name or "MyZenoApp",
            self.permissions or DEFAULT_PERMISSIONS,
            self.logo_filename or "logo.bmp",
        )

    def parse_metadata_text(self, text: str, source: str = "scripter"):
        for line in text.splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip().lower()
            v = v.strip()
            if k == "name" and v:
                self.app_name = v
            elif k == "logo" and v:
                self.logo_filename = Path(v).name or "logo.bmp"
            elif k == "permissions" and v:
                self.permissions = v
        self.notify(source)
