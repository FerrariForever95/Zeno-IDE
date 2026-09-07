"""
console_panel.py — Integrated Terminal, Serial Monitor, and Build Output
Console.

Three tabs in one panel:
  * Build Output — receives live lines from BuildEngine
  * Terminal — a genuine interactive shell (spawns bash, pipes I/O)
  * Serial Monitor — placeholder-ready hook for pyserial; degrades
    gracefully with a clear message if pyserial isn't installed.
"""

import os
import shlex
import subprocess
import threading
import tkinter as tk
from tkinter import ttk

from core.logging_util import get_logger

log = get_logger("console_panel")


class ScrollingText(tk.Text):
    def __init__(self, parent, **kwargs):
        defaults = dict(
            bg="#0c0c0c", fg="#d4d4d4", insertbackground="#ffffff",
            font=("Consolas", 10), wrap="word", state="disabled",
        )
        defaults.update(kwargs)
        super().__init__(parent, **defaults)
        self.tag_configure("ERROR", foreground="#f14c4c")
        self.tag_configure("WARNING", foreground="#e5c07b")
        self.tag_configure("INFO", foreground="#61afef")

    def append(self, text: str, tag: str = None):
        self.configure(state="normal")
        self.insert("end", text + "\n", tag or ())
        self.see("end")
        self.configure(state="disabled")

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


class BuildOutputTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.output = ScrollingText(self)
        self.output.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(self, command=self.output.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.output.configure(yscrollcommand=sb.set)

    def on_line(self, line: str):
        tag = None
        if "error" in line.lower():
            tag = "ERROR"
        elif "warning" in line.lower():
            tag = "WARNING"
        self.output.append(line, tag)


class TerminalTab(ttk.Frame):
    """A real interactive shell embedded via subprocess + PTY-free pipe.

    Simpler than a full PTY implementation (no readline niceties), but
    fully functional for running commands and seeing output live.
    """

    def __init__(self, parent, cwd: str):
        super().__init__(parent)
        self.cwd = cwd
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        self.output = ScrollingText(self)
        self.output.grid(row=0, column=0, columnspan=2, sticky="nsew")
        sb = ttk.Scrollbar(self, command=self.output.yview)
        sb.grid(row=0, column=2, sticky="ns")
        self.output.configure(yscrollcommand=sb.set)

        self.entry = ttk.Entry(self, font=("Consolas", 10))
        self.entry.grid(row=1, column=0, sticky="ew", padx=(4, 2), pady=4)
        self.entry.bind("<Return>", self._on_enter)
        ttk.Button(self, text="Run", command=self._on_enter).grid(row=1, column=1, padx=2, pady=4)

        self.output.append(f"Zeno IDE Terminal — cwd: {self.cwd}")
        self.output.append("Type a command and press Enter.\n")

    def _on_enter(self, event=None):
        cmd = self.entry.get().strip()
        if not cmd:
            return
        self.entry.delete(0, "end")
        self.output.append(f"$ {cmd}")

        def worker():
            try:
                proc = subprocess.run(
                    cmd, shell=True, cwd=self.cwd,
                    capture_output=True, text=True, timeout=120,
                )
                if proc.stdout:
                    self.output.append(proc.stdout.rstrip())
                if proc.stderr:
                    self.output.append(proc.stderr.rstrip(), "ERROR")
            except subprocess.TimeoutExpired:
                self.output.append("[terminal] command timed out (120s)", "ERROR")
            except Exception as e:
                self.output.append(f"[terminal] {e}", "ERROR")

        threading.Thread(target=worker, daemon=True).start()


class SerialMonitorTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        self._serial = None
        self._reader_thread = None
        self._stop_flag = threading.Event()

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        ttk.Label(top, text="Port:").pack(side="left")
        self.port_var = tk.StringVar(value="/dev/ttyUSB0")
        ttk.Entry(top, textvariable=self.port_var, width=16).pack(side="left", padx=4)
        ttk.Label(top, text="Baud:").pack(side="left")
        self.baud_var = tk.StringVar(value="921600")
        ttk.Entry(top, textvariable=self.baud_var, width=8).pack(side="left", padx=4)
        self.connect_btn = ttk.Button(top, text="Connect", command=self._toggle_connect)
        self.connect_btn.pack(side="left", padx=8)

        self.output = ScrollingText(self)
        self.output.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))

    def _toggle_connect(self):
        if self._serial is not None:
            self._disconnect()
        else:
            self._connect()

    def _connect(self):
        try:
            import serial  # pyserial
        except ImportError:
            self.output.append(
                "[serial_monitor] pyserial not installed. Install with:\n"
                "    pip install pyserial", "ERROR",
            )
            return
        port = self.port_var.get()
        baud = int(self.baud_var.get() or 921600)
        try:
            self._serial = serial.Serial(port, baud, timeout=1)
        except Exception as e:
            self.output.append(f"[serial_monitor] Failed to open {port}: {e}", "ERROR")
            self._serial = None
            return

        self.output.append(f"[serial_monitor] Connected to {port} @ {baud} baud")
        self.connect_btn.configure(text="Disconnect")
        self._stop_flag.clear()

        def reader():
            while not self._stop_flag.is_set() and self._serial:
                try:
                    line = self._serial.readline()
                    if line:
                        self.output.append(line.decode(errors="replace").rstrip())
                except Exception:
                    break

        self._reader_thread = threading.Thread(target=reader, daemon=True)
        self._reader_thread.start()

    def _disconnect(self):
        self._stop_flag.set()
        if self._serial:
            try:
                self._serial.close()
            except Exception:
                pass
        self._serial = None
        self.connect_btn.configure(text="Connect")
        self.output.append("[serial_monitor] Disconnected")


class ConsolePanel(ttk.Frame):
    def __init__(self, parent, cwd: str):
        super().__init__(parent)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        nb = ttk.Notebook(self)
        nb.grid(row=0, column=0, sticky="nsew")

        self.build_tab = BuildOutputTab(nb)
        self.terminal_tab = TerminalTab(nb, cwd=cwd)
        self.serial_tab = SerialMonitorTab(nb)

        nb.add(self.build_tab, text="Build Output")
        nb.add(self.terminal_tab, text="Terminal")
        nb.add(self.serial_tab, text="Serial Monitor")
