"""
simulator_window.py — Live Desktop Zeno OS Display & Touch Simulator Window.

Runs the user's Python script in an isolated subprocess against sim.lcd, sim.touch,
sim.framebuf, and the real Graphics.py, streaming the RGB888 framebuffer via
SharedMemory at ~30 FPS and forwarding mouse press/drag/release as touch events.
"""

from multiprocessing import shared_memory
from pathlib import Path
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk
from typing import Optional

from PIL import Image, ImageTk

from core.paths import IDE_THEMES, get_ide_theme

SHM_SIZE = 16 + 480 * 320 * 3


class ZenoSimulatorWindow(tk.Toplevel):
    def __init__(self, parent, title: str, code: str, graphics_dir: Optional[Path] = None):
        super().__init__(parent)
        t = IDE_THEMES[get_ide_theme()]
        self.configure(bg=t["panel"])
        self.title(f"Zeno OS Simulator — {title}")
        self.resizable(False, False)

        self._code = code
        self._graphics_dir = str(graphics_dir) if graphics_dir else ""
        self._proc: Optional[subprocess.Popen] = None
        self._shm: Optional[shared_memory.SharedMemory] = None
        self._tmp_script: Optional[Path] = None
        self._last_seq = -1
        self._disp_w = 480
        self._disp_h = 320
        self._tk_img = None
        self._log_q: queue.Queue[str] = queue.Queue()
        self._closed = False

        self._build_ui(t)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_sim()
        self._poll_frame()

    def _build_ui(self, t: dict):
        top = ttk.Frame(self, padding=(10, 8, 10, 4))
        top.pack(fill="x")

        self._status_lbl = ttk.Label(top, text="Running (ILI9488 480×320)", font=("Segoe UI", 9, "bold"))
        self._status_lbl.pack(side="left")

        ttk.Button(top, text="Close", command=self._on_close).pack(side="right", padx=(4, 0))
        ttk.Button(top, text="Stop", command=self._stop_sim).pack(side="right", padx=(4, 0))
        ttk.Button(top, text="Restart", style="Accent.TButton", command=self._restart_sim).pack(side="right")

        screen_wrap = ttk.Frame(self, padding=(10, 4))
        screen_wrap.pack()
        self.canvas = tk.Canvas(
            screen_wrap, width=480, height=320, bg="#000000",
            highlightthickness=2, highlightbackground=t["border"], cursor="hand2",
        )
        self.canvas.pack()
        self._img_item = self.canvas.create_image(0, 0, anchor="nw")

        self.canvas.bind("<ButtonPress-1>", self._on_touch_down)
        self.canvas.bind("<B1-Motion>", self._on_touch_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_touch_up)

        log_box = ttk.LabelFrame(self, text="App Output", padding=4)
        log_box.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.log_text = tk.Text(
            log_box, height=6, width=60, bg=t["console_bg"], fg=t["console_fg"],
            font=("Consolas", 9), state="disabled", wrap="word", borderwidth=0,
        )
        self.log_text.pack(fill="both", expand=True)

    def _append_log(self, text: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _start_sim(self):
        self._stop_sim()
        self._last_seq = -1
        self._shm = shared_memory.SharedMemory(create=True, size=SHM_SIZE)
        struct.pack_into("<HHBI", self._shm.buf, 0, 480, 320, 1, 0)

        fd, tmp_path = tempfile.mkstemp(prefix="zeno_sim_", suffix=".py")
        with open(fd, "w", encoding="utf-8") as f:
            f.write(self._code)
        self._tmp_script = Path(tmp_path)

        ide_root = str(Path(__file__).resolve().parent.parent)
        cmd = [sys.executable, "-u", "-m", "sim.runner", str(self._tmp_script), self._shm.name]
        if self._graphics_dir:
            cmd.append(self._graphics_dir)

        self._proc = subprocess.Popen(
            cmd,
            cwd=ide_root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self._status_lbl.configure(text="Running (ILI9488 480×320)")

        def _read_out(proc):
            try:
                for line in proc.stdout:
                    self._log_q.put(line)
            except Exception:
                pass
            rc = proc.wait()
            self._log_q.put(f"\n[sim] Process exited (code {rc})\n")

        threading.Thread(target=_read_out, args=(self._proc,), daemon=True).start()

    def _stop_sim(self):
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.kill()
                    self._proc.wait(timeout=1.5)
            except Exception:
                pass
            self._proc = None
        if self._shm is not None:
            try:
                self._shm.close()
                self._shm.unlink()
            except Exception:
                pass
            self._shm = None
        if self._tmp_script is not None:
            try:
                self._tmp_script.unlink(missing_ok=True)
            except Exception:
                pass
            self._tmp_script = None
        if not self._closed and self.winfo_exists():
            self._status_lbl.configure(text="Stopped")

    def _restart_sim(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self._start_sim()

    def _send_touch(self, msg: str):
        if self._proc and self._proc.poll() is None and self._proc.stdin:
            try:
                self._proc.stdin.write(msg)
                self._proc.stdin.flush()
            except Exception:
                pass

    def _on_touch_down(self, event):
        x = max(0, min(self._disp_w - 1, int(event.x)))
        y = max(0, min(self._disp_h - 1, int(event.y)))
        self._send_touch(f"T {x} {y}\n")

    def _on_touch_move(self, event):
        x = max(0, min(self._disp_w - 1, int(event.x)))
        y = max(0, min(self._disp_h - 1, int(event.y)))
        self._send_touch(f"T {x} {y}\n")

    def _on_touch_up(self, event):
        self._send_touch("R\n")

    def _poll_frame(self):
        if self._closed or not self.winfo_exists():
            return
        while True:
            try:
                line = self._log_q.get_nowait()
                self._append_log(line)
            except queue.Empty:
                break

        if self._shm is not None:
            try:
                w, h, _rot, seq = struct.unpack_from("<HHBI", self._shm.buf, 0)
                if seq != self._last_seq and w > 0 and h > 0 and w * h * 3 + 16 <= SHM_SIZE:
                    self._last_seq = seq
                    if (w, h) != (self._disp_w, self._disp_h):
                        self._disp_w, self._disp_h = w, h
                        self.canvas.configure(width=w, height=h)
                        self._status_lbl.configure(text=f"Running (ILI9488 {w}×{h})")
                    raw = bytes(self._shm.buf[16:16 + w * h * 3])
                    img = Image.frombytes("RGB", (w, h), raw)
                    self._tk_img = ImageTk.PhotoImage(img)
                    self.canvas.itemconfigure(self._img_item, image=self._tk_img)
            except Exception:
                pass

        if self._proc is not None and self._proc.poll() is not None:
            self._status_lbl.configure(text=f"Exited (code {self._proc.returncode})")

        self.after(33, self._poll_frame)

    def _on_close(self):
        self._closed = True
        self._stop_sim()
        self.destroy()
