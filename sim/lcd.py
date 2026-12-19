"""
sim/lcd.py — Desktop implementation of zeno_modules/zeno_lcd/modzlcd.c & zeno_gfx.c.

Renders ILI9488 480x320 / 320x480 RGB565 primitives onto a Pillow RGB framebuffer
and optionally flushes frames to a shared-memory buffer for live display in Zeno OS IDE.
"""

import math
import struct
import threading
from PIL import Image, ImageDraw, ImageFont

FONT_MONO12 = 0
FONT_MONO16 = 1
FONT_SANS16 = 2
FONT_SANS24B = 3
FONT_DIGITS48 = 4

_FONT_SPECS = {
    FONT_MONO12: ("DejaVuSansMono.ttf", 12),
    FONT_MONO16: ("DejaVuSansMono.ttf", 16),
    FONT_SANS16: ("DejaVuSans.ttf", 16),
    FONT_SANS24B: ("DejaVuSans-Bold.ttf", 24),
    FONT_DIGITS48: ("DejaVuSans-Bold.ttf", 48),
}
_LOADED_FONTS: dict[tuple[int, int], ImageFont.ImageFont] = {}

_lock = threading.Lock()
_rotation = 1
_w = 480
_h = 320
_strict_bounds = True
_ready = False
_img = Image.new("RGB", (_w, _h), (0, 0, 0))
_draw = ImageDraw.Draw(_img)

_shm_buf = None
_frame_seq = 0


def _attach_shm(buf):
    global _shm_buf
    _shm_buf = buf
    _flush()


def _flush():
    global _frame_seq
    if _shm_buf is None:
        return
    raw = _img.tobytes()
    n = len(raw)
    _frame_seq = (_frame_seq + 1) & 0xFFFFFFFF
    struct.pack_into("<HHBI", _shm_buf, 0, _w, _h, _rotation, _frame_seq)
    _shm_buf[16:16 + n] = raw


def _rgb(c565: int) -> tuple[int, int, int]:
    c565 = int(c565) & 0xFFFF
    r = ((c565 >> 11) & 0x1F) * 255 // 31
    g = ((c565 >> 5) & 0x3F) * 255 // 63
    b = (c565 & 0x1F) * 255 // 31
    return (r, g, b)


def _get_font(font_id: int, scale: int = 1):
    scale = max(1, min(8, int(scale)))
    key = (int(font_id), scale)
    if key in _LOADED_FONTS:
        return _LOADED_FONTS[key]
    name, px = _FONT_SPECS.get(int(font_id), ("DejaVuSans.ttf", 14))
    try:
        f = ImageFont.truetype(name, px * scale)
    except Exception:
        f = ImageFont.load_default()
    _LOADED_FONTS[key] = f
    return f


def _rect_ok(fn_name: str, x: int, y: int, w: int, h: int) -> bool:
    if w < 0 or h < 0:
        print(f"lcd.{fn_name}: negative size ({w}x{h}), command ignored")
        return False
    if w == 0 or h == 0:
        return False
    if _strict_bounds:
        if x < 0 or y < 0 or x + w > _w or y + h > _h:
            print(f"lcd.{fn_name}: out of bounds (screen is {_w}x{_h}), command ignored")
            return False
    elif abs(x) > 2048 or abs(y) > 2048 or w > 2048 or h > 2048:
        return False
    return True


def init(rotation: int = 1):
    global _ready
    with _lock:
        _ready = True
    return set_rotation(rotation)


reset = init


def set_rotation(r: int):
    global _rotation, _w, _h, _img, _draw, _ready
    with _lock:
        _ready = True
        _rotation = int(r) & 3
        _w, _h = (480, 320) if (_rotation & 1) else (320, 480)
        _img = Image.new("RGB", (_w, _h), (0, 0, 0))
        _draw = ImageDraw.Draw(_img)
        _flush()
    return (_w, _h)


def width() -> int:
    return _w


def height() -> int:
    return _h


def rotation() -> int:
    return _rotation


def madctl() -> int:
    return _rotation


def strict_bounds(val=None) -> bool:
    global _strict_bounds
    if val is not None:
        _strict_bounds = bool(val)
    return _strict_bounds


def color565(r: int, g: int, b: int) -> int:
    return ((int(r) & 0xF8) << 8) | ((int(g) & 0xFC) << 3) | (int(b) >> 3)


def blend(c0: int, c1: int, alpha: int) -> int:
    a = max(0, min(255, int(alpha)))
    ia = 255 - a
    r = (((c0 >> 11) & 31) * ia + ((c1 >> 11) & 31) * a) // 255
    g = (((c0 >> 5) & 63) * ia + ((c1 >> 5) & 63) * a) // 255
    b = ((c0 & 31) * ia + (c1 & 31) * a) // 255
    return (r << 11) | (g << 5) | b


def fill(color: int):
    with _lock:
        _draw.rectangle([0, 0, _w - 1, _h - 1], fill=_rgb(color))
        _flush()


def pixel(x: int, y: int, color: int):
    x, y = int(x), int(y)
    if not _rect_ok("pixel", x, y, 1, 1):
        return
    with _lock:
        if 0 <= x < _w and 0 <= y < _h:
            _img.putpixel((x, y), _rgb(color))
            _flush()


def fill_rect(x: int, y: int, w: int, h: int, color: int):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if not _rect_ok("fill_rect", x, y, w, h):
        return
    with _lock:
        _draw.rectangle([x, y, x + w - 1, y + h - 1], fill=_rgb(color))
        _flush()


def hline(x: int, y: int, w: int, color: int):
    fill_rect(x, y, w, 1, color)


def vline(x: int, y: int, h: int, color: int):
    fill_rect(x, y, 1, h, color)


def line(x0: int, y0: int, x1: int, y1: int, color: int, width: int = 1):
    x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
    width = max(1, int(width))
    with _lock:
        _draw.line([x0, y0, x1, y1], fill=_rgb(color), width=width)
        _flush()


def rect(x: int, y: int, w: int, h: int, color: int):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if not _rect_ok("rect", x, y, w, h):
        return
    with _lock:
        _draw.rectangle([x, y, x + w - 1, y + h - 1], outline=_rgb(color), width=1)
        _flush()


def circle(cx: int, cy: int, r: int, color: int, fill: bool = False):
    cx, cy, r = int(cx), int(cy), int(r)
    if r <= 0:
        return
    col = _rgb(color)
    with _lock:
        box = [cx - r, cy - r, cx + r, cy + r]
        if fill:
            _draw.ellipse(box, fill=col)
        else:
            _draw.ellipse(box, outline=col, width=1)
        _flush()


def ellipse(cx: int, cy: int, rx: int, ry: int, color: int, fill: bool = False):
    cx, cy, rx, ry = int(cx), int(cy), int(rx), int(ry)
    if rx <= 0 or ry <= 0:
        return
    col = _rgb(color)
    with _lock:
        box = [cx - rx, cy - ry, cx + rx, cy + ry]
        if fill:
            _draw.ellipse(box, fill=col)
        else:
            _draw.ellipse(box, outline=col, width=1)
        _flush()


def round_rect(x: int, y: int, w: int, h: int, r: int, color: int, fill: bool = True):
    x, y, w, h, r = int(x), int(y), int(w), int(h), max(0, int(r))
    if not _rect_ok("round_rect", x, y, w, h):
        return
    col = _rgb(color)
    with _lock:
        box = [x, y, x + w - 1, y + h - 1]
        if fill:
            _draw.rounded_rectangle(box, radius=r, fill=col)
        else:
            _draw.rounded_rectangle(box, radius=r, outline=col, width=1)
        _flush()


def triangle(x0: int, y0: int, x1: int, y1: int, x2: int, y2: int, color: int, fill: bool = False):
    pts = [(int(x0), int(y0)), (int(x1), int(y1)), (int(x2), int(y2))]
    col = _rgb(color)
    with _lock:
        if fill:
            _draw.polygon(pts, fill=col)
        else:
            _draw.polygon(pts, outline=col)
        _flush()


def polygon(points, color: int, fill: bool = False):
    if not points:
        return
    if isinstance(points[0], (int, float)):
        pts = [(int(points[i]), int(points[i + 1])) for i in range(0, len(points) - 1, 2)]
    else:
        pts = [(int(p[0]), int(p[1])) for p in points]
    if len(pts) < 3:
        return
    col = _rgb(color)
    with _lock:
        if fill:
            _draw.polygon(pts, fill=col)
        else:
            _draw.polygon(pts, outline=col)
        _flush()


def arc(cx: int, cy: int, r: int, start: int, end: int, color: int):
    cx, cy, r = int(cx), int(cy), int(r)
    if r <= 0:
        return
    with _lock:
        _draw.arc([cx - r, cy - r, cx + r, cy + r], start=start, end=end, fill=_rgb(color))
        _flush()


def pie(cx: int, cy: int, r: int, start: int, end: int, color: int, fill: bool = True):
    cx, cy, r = int(cx), int(cy), int(r)
    if r <= 0:
        return
    col = _rgb(color)
    with _lock:
        if fill:
            _draw.pieslice([cx - r, cy - r, cx + r, cy + r], start=start, end=end, fill=col)
        else:
            _draw.pieslice([cx - r, cy - r, cx + r, cy + r], start=start, end=end, outline=col)
        _flush()


def ring(cx: int, cy: int, r_in: int, r_out: int, color: int, start: int = 0, end: int = 360):
    cx, cy, r_in, r_out = int(cx), int(cy), max(0, int(r_in)), int(r_out)
    if r_out <= r_in or r_out <= 0:
        return
    col = _rgb(color)
    w_ring = max(1, r_out - r_in)
    with _lock:
        _draw.arc(
            [cx - r_out, cy - r_out, cx + r_out, cy + r_out],
            start=start, end=end, fill=col, width=w_ring,
        )
        _flush()


def bezier(x0, y0, x1, y1, x2, y2, x3, y3, color):
    pts = []
    for i in range(25):
        t = i / 24.0
        mt = 1.0 - t
        px = mt**3 * x0 + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x3
        py = mt**3 * y0 + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y3
        pts.append((int(px), int(py)))
    with _lock:
        _draw.line(pts, fill=_rgb(color), width=1)
        _flush()


def qbezier(x0, y0, x1, y1, x2, y2, color):
    pts = []
    for i in range(21):
        t = i / 20.0
        mt = 1.0 - t
        px = mt**2 * x0 + 2 * mt * t * x1 + t**2 * x2
        py = mt**2 * y0 + 2 * mt * t * y1 + t**2 * y2
        pts.append((int(px), int(py)))
    with _lock:
        _draw.line(pts, fill=_rgb(color), width=1)
        _flush()


def gradient(x: int, y: int, w: int, h: int, c0: int, c1: int, vertical: bool = True):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if not _rect_ok("gradient", x, y, w, h):
        return
    r0, g0, b0 = _rgb(c0)
    r1, g1, b1 = _rgb(c1)
    with _lock:
        steps = h if vertical else w
        denom = max(1, steps - 1)
        for i in range(steps):
            t = i / denom
            col = (
                int(r0 + (r1 - r0) * t),
                int(g0 + (g1 - g0) * t),
                int(b0 + (b1 - b0) * t),
            )
            if vertical:
                _draw.line([x, y + i, x + w - 1, y + i], fill=col)
            else:
                _draw.line([x + i, y, x + i, y + h - 1], fill=col)
        _flush()


def blit(x: int, y: int, w: int, h: int, buf):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if not _rect_ok("blit", x, y, w, h):
        return
    mv = memoryview(buf)
    if len(mv) < w * h * 2:
        raise ValueError("blit buffer too small")
    rgb = bytearray(w * h * 3)
    for i in range(w * h):
        c = mv[i * 2] | (mv[i * 2 + 1] << 8)
        rgb[i * 3] = ((c >> 11) & 0x1F) * 255 // 31
        rgb[i * 3 + 1] = ((c >> 5) & 0x3F) * 255 // 63
        rgb[i * 3 + 2] = (c & 0x1F) * 255 // 31
    patch = Image.frombytes("RGB", (w, h), bytes(rgb))
    with _lock:
        _img.paste(patch, (x, y))
        _flush()


def blit_mono(x: int, y: int, w: int, h: int, bits, fg: int, bg=None, scale: int = 1):
    x, y, w, h = int(x), int(y), int(w), int(h)
    scale = max(1, min(8, int(scale)))
    if not _rect_ok("blit_mono", x, y, w * scale, h * scale):
        return
    bpr = (w + 7) // 8
    if len(bits) != bpr * h:
        raise ValueError("buffer size must be ceil(w/8)*h")
    fg_rgb = _rgb(fg)
    bg_rgb = _rgb(bg) if bg is not None else None
    with _lock:
        for row in range(h):
            row_off = row * bpr
            for col in range(w):
                on = (bits[row_off + (col >> 3)] & (0x80 >> (col & 7))) != 0
                c = fg_rgb if on else bg_rgb
                if c is None:
                    continue
                px = x + col * scale
                py = y + row * scale
                if scale == 1:
                    if 0 <= px < _w and 0 <= py < _h:
                        _img.putpixel((px, py), c)
                else:
                    _draw.rectangle([px, py, px + scale - 1, py + scale - 1], fill=c)
        _flush()


def text_size(s: str, font: int = FONT_SANS16, scale: int = 1) -> tuple[int, int]:
    f = _get_font(font, scale)
    bbox = _draw.textbbox((0, 0), str(s), font=f)
    return (max(0, bbox[2] - bbox[0]), max(0, bbox[3] - bbox[1]))


def text(x: int, y: int, s: str, fg: int, bg=None, font: int = FONT_SANS16, scale: int = 1) -> int:
    x, y = int(x), int(y)
    s = str(s)
    f = _get_font(font, scale)
    bbox = _draw.textbbox((0, 0), s, font=f)
    tw = max(0, bbox[2] - bbox[0])
    th = max(0, bbox[3] - bbox[1])
    with _lock:
        if bg is not None:
            _draw.rectangle([x, y, x + tw, y + th], fill=_rgb(bg))
        _draw.text((x - bbox[0], y - bbox[1]), s, fill=_rgb(fg), font=f)
        _flush()
    return x + tw


def font_info(font: int):
    _, px = _FONT_SPECS.get(int(font), ("DejaVuSans.ttf", 14))
    return (px, px)


def fonts():
    return (FONT_MONO12, FONT_MONO16, FONT_SANS16, FONT_SANS24B, FONT_DIGITS48)


def display(on: bool = True):
    return None


def invert(inv: bool = False):
    return None


def cmd(*args):
    return None


def bus_timing(*args):
    return (0, 0)
