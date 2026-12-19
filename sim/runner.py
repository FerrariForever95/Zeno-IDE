"""
sim/runner.py — Executes a Zeno OS Python app against the desktop sim drivers.

Usage:
    python3 -m sim.runner <script_path> <shm_name> [graphics_dir]
"""

import builtins
import json
from multiprocessing import shared_memory
import os
import random
import struct
import sys
import threading
import time
import types

from sim import framebuf as sim_framebuf
from sim import lcd as sim_lcd
from sim import touch as sim_touch


class APP_EXIT(BaseException):
    pass


def _install_time_shims():
    t0_ns = time.monotonic_ns()

    if not hasattr(time, "ticks_ms"):
        time.ticks_ms = lambda: (time.monotonic_ns() - t0_ns) // 1_000_000
    if not hasattr(time, "ticks_us"):
        time.ticks_us = lambda: (time.monotonic_ns() - t0_ns) // 1_000
    if not hasattr(time, "ticks_diff"):
        time.ticks_diff = lambda a, b: a - b
    if not hasattr(time, "ticks_add"):
        time.ticks_add = lambda a, b: a + b
    if not hasattr(time, "sleep_ms"):
        time.sleep_ms = lambda ms: time.sleep(max(0.0, ms / 1000.0))
    if not hasattr(time, "sleep_us"):
        time.sleep_us = lambda us: time.sleep(max(0.0, us / 1_000_000.0))


def _install_vector_shim():
    vec = types.ModuleType("vector")

    def info():
        return "desktop-sim"

    def matmul(src, mat, dst, m, n, k, shift=0):
        for r in range(m):
            for c in range(k):
                acc = 0.0
                for i in range(n):
                    acc += src[r * n + i] * mat[i * k + c]
                dst[r * k + c] = acc

    def scale(src, factor, dst, shift=0):
        div = 1 << shift if shift > 0 else 1
        for i in range(len(src)):
            dst[i] = (src[i] * factor) // div

    def add(a, b, dst):
        for i in range(len(a)):
            dst[i] = a[i] + b[i]

    vec.info = info
    vec.matmul = matmul
    vec.scale = scale
    vec.add = add
    sys.modules["vector"] = vec


class _StubObj:
    def __init__(self, name="stub"):
        self._name = name

    def __getattr__(self, item):
        return _StubObj(f"{self._name}.{item}")

    def __call__(self, *args, **kwargs):
        return _StubObj(f"{self._name}()")

    def __bool__(self):
        return False

    def __int__(self):
        return 0

    def __float__(self):
        return 0.0

    def __str__(self):
        return ""

    def __iter__(self):
        return iter(())


def _make_stub_module(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__getattr__ = lambda attr, n=name: _StubObj(f"{n}.{attr}")
    return mod


def _install_mp_aliases_and_safe_import():
    sys.modules.setdefault("utime", time)
    sys.modules.setdefault("uos", os)
    sys.modules.setdefault("ujson", json)
    sys.modules.setdefault("ustruct", struct)
    sys.modules.setdefault("urandom", random)

    mp_mod = types.ModuleType("micropython")
    mp_mod.const = lambda x: x
    sys.modules.setdefault("micropython", mp_mod)

    # Pre-stub Zeno/ESP32 device-only modules so OSBuild copies don't run interactive shells or hardware probes
    for dev_mod in ("ZenCMD", "Services", "machine", "network", "esp32", "esp", "bluetooth", "sdcard"):
        sys.modules.setdefault(dev_mod, _make_stub_module(dev_mod))

    orig_import = builtins.__import__
    stdlib_dir = os.path.dirname(os.__file__)

    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        try:
            return orig_import(name, globals, locals, fromlist, level)
        except ImportError:
            caller_file = (globals or {}).get("__file__", "") or ""
            if name in ("Graphics", "lcd", "touch", "framebuf", "zeno") or name.startswith("_") or caller_file.startswith(stdlib_dir):
                raise
            print(f"[sim] Ignoring missing device module '{name}' (UI-only mode)", flush=True)
            mod = _make_stub_module(name)
            sys.modules[name] = mod
            return mod

    builtins.__import__ = safe_import


def _start_touch_reader():
    def _reader():
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            if line == "R":
                sim_touch._set_state(0, 0, False)
            elif line.startswith("T "):
                parts = line.split()
                if len(parts) >= 3:
                    try:
                        sim_touch._set_state(int(parts[1]), int(parts[2]), True)
                    except ValueError:
                        pass

    t = threading.Thread(target=_reader, daemon=True)
    t.start()


def main():
    if len(sys.argv) < 3:
        print("Usage: python3 -m sim.runner <script_path> <shm_name> [graphics_dir]", file=sys.stderr)
        sys.exit(2)

    script_path = sys.argv[1]
    shm_name = sys.argv[2]
    graphics_dir = sys.argv[3] if len(sys.argv) > 3 else ""

    try:
        shm = shared_memory.SharedMemory(name=shm_name, track=False)
    except TypeError:
        shm = shared_memory.SharedMemory(name=shm_name)
    sim_lcd._attach_shm(shm.buf)

    _install_time_shims()
    builtins.APP_EXIT = APP_EXIT

    sys.modules["lcd"] = sim_lcd
    sys.modules["touch"] = sim_touch
    sys.modules["framebuf"] = sim_framebuf

    zeno_mod = types.ModuleType("zeno")
    zeno_mod.ui = sim_lcd
    sys.modules["zeno"] = zeno_mod

    if "vector" not in sys.modules:
        _install_vector_shim()

    _install_mp_aliases_and_safe_import()

    if graphics_dir and os.path.isdir(graphics_dir) and graphics_dir not in sys.path:
        sys.path.insert(0, graphics_dir)

    script_dir = os.path.dirname(os.path.abspath(script_path))
    if script_dir and script_dir not in sys.path:
        sys.path.insert(0, script_dir)

    # Mirror boot.py: bring up Graphics with hw_init=False before launching app
    try:
        import Graphics as gfx
        if not hasattr(gfx, "Graphics"):
            gfx.Graphics = gfx
        gfx.init_display(1, lcd_obj=sim_lcd, hw_init=False)
    except Exception as e:
        print(f"[sim] Warning: could not pre-init Graphics: {e}", flush=True)

    _start_touch_reader()

    try:
        with open(script_path, "r", encoding="utf-8") as f:
            code = f.read()
        ns = {"__name__": "__main__", "__file__": script_path}
        exec(compile(code, script_path, "exec"), ns)
    except (APP_EXIT, SystemExit):
        pass
    except KeyboardInterrupt:
        pass
    finally:
        try:
            shm.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
