"""
sim/touch.py — Desktop implementation of zeno_modules/zeno_lcd/modztouch.c.
"""

_initialized = False
_pressed = False
_tx = 0
_ty = 0
_calib_pts = []
_calib_ok = True


def _set_state(x: int, y: int, pressed: bool):
    global _tx, _ty, _pressed
    _tx = int(x)
    _ty = int(y)
    _pressed = bool(pressed)


def init():
    global _initialized
    _initialized = True


def raw():
    return (_tx, _ty, 512 if _pressed else 0, _pressed)


def read():
    if not _pressed:
        return None
    return (_tx, _ty)


def calib_begin():
    _calib_pts.clear()


def calib_add_point(rx, ry, tx, ty):
    _calib_pts.append((rx, ry, tx, ty))


def calib_solve():
    global _calib_ok
    _calib_ok = True
    return (0.0, 0.0)


def calib_save():
    return None


def calib_clear():
    global _calib_ok
    _calib_pts.clear()
    _calib_ok = False


def calib_active():
    return _calib_ok
