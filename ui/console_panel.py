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
from tkinter import ttk, messagebox

from core.logging_util import get_logger
from core.paths import IDE_THEMES, get_ide_theme

log = get_logger("console_panel")


def list_serial_ports() -> list[str]:
    """Return available serial port device paths, falling back to /dev/ttyUSB0."""
    try:
        from serial.tools import list_ports
        ports = [p.device for p in sorted(list_ports.comports(), key=lambda x: x.device)]
        if ports:
            return ports
    except Exception:
        pass
    return ["/dev/ttyUSB0"]


class ScrollingText(tk.Text):
    def __init__(self, parent, **kwargs):
        t = IDE_THEMES[get_ide_theme()]
        defaults = dict(
            bg=t["console_bg"], fg=t["console_fg"], insertbackground=t["cursor"],
            font=("Consolas", 10), wrap="word", state="disabled", height=8,
        )
        defaults.update(kwargs)
        super().__init__(parent, **defaults)
        is_light = get_ide_theme() == "light"
        self.tag_configure("ERROR", foreground="#dc2626" if is_light else "#f14c4c")
        self.tag_configure("WARNING", foreground="#b45309" if is_light else "#e5c07b")
        self.tag_configure("INFO", foreground="#2563eb" if is_light else "#61afef")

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
                    env=os.environ.copy(),
                )
                if proc.stdout:
                    out = proc.stdout.rstrip()
                    self.after(0, lambda t=out: self.output.append(t))
                if proc.stderr:
                    err = proc.stderr.rstrip()
                    self.after(0, lambda t=err: self.output.append(t, "ERROR"))
            except subprocess.TimeoutExpired:
                self.after(0, lambda: self.output.append("[terminal] command timed out (120s)", "ERROR"))
            except Exception as e:
                self.after(0, lambda err=str(e): self.output.append(f"[terminal] {err}", "ERROR"))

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
        self.port_var = tk.StringVar(value=list_serial_ports()[0])
        self.port_combo = ttk.Combobox(top, textvariable=self.port_var, values=list_serial_ports(), width=16)
        self.port_combo.pack(side="left", padx=4)
        ttk.Button(top, text="⟳", width=3, command=self._refresh_ports).pack(side="left", padx=(0, 6))
        ttk.Label(top, text="Baud:").pack(side="left")
        self.baud_var = tk.StringVar(value="115200")
        ttk.Combobox(
            top, textvariable=self.baud_var,
            values=["9600", "19200", "38400", "57600", "115200", "921600"],
            width=8,
        ).pack(side="left", padx=4)
        self.connect_btn = ttk.Button(top, text="Connect", command=self._toggle_connect)
        self.connect_btn.pack(side="left", padx=8)
        ttk.Button(top, text="Clear", command=lambda: self.output.clear()).pack(side="right", padx=4)

        self.output = ScrollingText(self)
        self.output.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))

        tx_bar = ttk.Frame(self)
        tx_bar.grid(row=2, column=0, sticky="ew", padx=4, pady=(0, 4))
        tx_bar.columnconfigure(0, weight=1)
        self.tx_entry = ttk.Entry(tx_bar, font=("Consolas", 10))
        self.tx_entry.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.tx_entry.bind("<Return>", self._send_tx)
        ttk.Button(tx_bar, text="Send", command=self._send_tx).grid(row=0, column=1)

    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def _send_tx(self, event=None):
        if self._serial is None:
            return
        data = self.tx_entry.get()
        self.tx_entry.delete(0, "end")
        try:
            self._serial.write((data + "\r\n").encode())
        except Exception as e:
            self.output.append(f"[serial_monitor] TX error: {e}", "ERROR")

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
        try:
            baud = int(self.baud_var.get() or 115200)
        except ValueError:
            self.output.append("[serial_monitor] Invalid baud rate", "ERROR")
            return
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
                        decoded = line.decode(errors="replace").rstrip()
                        self.after(0, lambda d=decoded: self.output.append(d))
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


class FlashFirmwareTab(ttk.Frame):
    """Tab for flashing firmware to connected boards."""

    def __init__(self, parent, firmware_manager, layout, serial_tab=None):
        super().__init__(parent)
        self.fm = firmware_manager
        self.layout = layout
        self.serial_tab = serial_tab

        # Variables
        self._flashing = False
        self._flash_thread = None
        self._proc = None
        self._stop_flash = threading.Event()

        self.rowconfigure(2, weight=1)
        self.columnconfigure(0, weight=1)

        # UI Setup
        self._create_widgets()
        self._refresh_firmware_list()

    @staticmethod
    def _bootloader_offset(board_name: str) -> str:
        upper = (board_name or "").upper()
        if any(chip in upper for chip in ("S3", "C3", "C6", "H2")):
            return "0x0"
        return "0x1000"

    def select_firmware(self, name: str):
        self._refresh_firmware_list()
        if name:
            self.firmware_var.set(name)

    def _create_widgets(self):
        """Create the tab's UI components."""
        # Top frame: Firmware selection
        top_frame = ttk.Frame(self)
        top_frame.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        top_frame.columnconfigure(1, weight=1)

        ttk.Label(top_frame, text="Firmware:").grid(row=0, column=0, sticky="w", padx=(0, 4))
        self.firmware_var = tk.StringVar()
        self.firmware_combo = ttk.Combobox(
            top_frame,
            textvariable=self.firmware_var,
            state="readonly",
            width=30
        )
        self.firmware_combo.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(top_frame, text="Refresh", command=self._refresh_firmware_list).grid(row=0, column=2, sticky="e")

        # Middle frame: Connection settings (reuse from SerialMonitorTab)
        conn_frame = ttk.LabelFrame(self, text="Connection")
        conn_frame.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        conn_frame.columnconfigure(1, weight=1)

        ttk.Label(conn_frame, text="Port:").grid(row=0, column=0, sticky="w", padx=(8, 4), pady=4)
        self.port_var = tk.StringVar(value=list_serial_ports()[0])
        port_row = ttk.Frame(conn_frame)
        port_row.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=4)
        port_row.columnconfigure(0, weight=1)
        self.port_combo = ttk.Combobox(port_row, textvariable=self.port_var, values=list_serial_ports(), width=16)
        self.port_combo.grid(row=0, column=0, sticky="ew")
        ttk.Button(port_row, text="⟳", width=3, command=self._refresh_ports).grid(row=0, column=1, padx=(4, 0))

        ttk.Label(conn_frame, text="Baud:").grid(row=1, column=0, sticky="w", padx=(8, 4), pady=4)
        self.baud_var = tk.StringVar(value="921600")
        ttk.Combobox(
            conn_frame,
            textvariable=self.baud_var,
            values=["9600", "19200", "38400", "57600", "115200", "921600"],
            state="readonly",
            width=10
        ).grid(row=1, column=1, sticky="w", padx=(0, 8), pady=4)

        # Bottom frame: Flash button and output
        bottom_frame = ttk.Frame(self)
        bottom_frame.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 8))
        bottom_frame.rowconfigure(1, weight=1)
        bottom_frame.columnconfigure(0, weight=1)

        self.flash_btn = ttk.Button(bottom_frame, text="Flash Firmware", command=self._toggle_flash)
        self.flash_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 4))

        self.output = ScrollingText(bottom_frame)
        self.output.grid(row=1, column=0, sticky="nsew")

    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if ports and self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def _refresh_firmware_list(self):
        """Refresh the list of available firmware snapshots."""
        try:
            firmware_list = self.fm.list_saved_firmwares()
            self.firmware_combo['values'] = firmware_list
            if firmware_list and not self.firmware_var.get():
                self.firmware_var.set(firmware_list[0])  # Select first by default
            elif not firmware_list:
                self.firmware_var.set("")
                self.firmware_combo['values'] = []
        except Exception as e:
            self.output.append(f"[flash] Error refreshing firmware list: {e}", "ERROR")

    def _toggle_flash(self):
        """Toggle flashing on/off."""
        if self._flashing:
            self._stop_flashing()
        else:
            self._start_flashing()

    def _start_flashing(self):
        """Start the flashing process."""
        firmware_name = self.firmware_var.get()
        port = self.port_var.get()
        baud_str = self.baud_var.get()

        # Validation
        if not firmware_name:
            messagebox.showwarning("Flash Error", "Please select a firmware to flash")
            return

        if not port:
            messagebox.showwarning("Flash Error", "Please specify a serial port")
            return

        try:
            baud = int(baud_str)
        except ValueError:
            messagebox.showwarning("Flash Error", "Please specify a valid baud rate")
            return

        # Check if firmware exists
        firmware_path = self.layout.firmware_output_dir(firmware_name)
        if not firmware_path.exists():
            messagebox.showerror("Flash Error", f"Firmware '{firmware_name}' not found")
            return

        # Check for required binaries
        required_files = ["bootloader.bin", "partition-table.bin", "micropython.bin"]
        missing_files = []
        for fname in required_files:
            if not (firmware_path / fname).exists():
                missing_files.append(fname)

        if missing_files:
            messagebox.showerror(
                "Flash Error",
                f"Missing required files in firmware: {', '.join(missing_files)}"
            )
            return

        # Release Serial Monitor if it holds the target port
        if self.serial_tab is not None and self.serial_tab._serial is not None:
            self.serial_tab._disconnect()

        # Update UI
        self._flashing = True
        self.flash_btn.configure(text="Stop Flashing")
        self.output.clear()
        self.output.append(f"[flash] Starting to flash firmware '{firmware_name}'")
        self.output.append(f"[flash] Port: {port}, Baud: {baud}")
        self._stop_flash.clear()

        # Start flashing thread
        self._flash_thread = threading.Thread(
            target=self._flash_worker,
            args=(firmware_name, port, baud),
            daemon=True
        )
        self._flash_thread.start()

    def _stop_flashing(self):
        """Stop the flashing process."""
        self._stop_flash.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
        self._flashing = False
        self.flash_btn.configure(text="Flash Firmware")
        self.output.append("[flash] Flashing stopped by user")

    def _flash_worker(self, firmware_name: str, port: str, baud: int):
        """Worker thread for flashing firmware."""
        try:
            firmware_path = self.layout.firmware_output_dir(firmware_name)
            boot_offset = self._bootloader_offset(self.layout.board)

            cmd = [
                "esptool.py",
                "--port", port,
                "--baud", str(baud),
                "write_flash",
                boot_offset, str(firmware_path / "bootloader.bin"),
                "0x8000", str(firmware_path / "partition-table.bin"),
                "0x10000", str(firmware_path / "micropython.bin")
            ]

            self.after(0, lambda c=" ".join(cmd): self.output.append(f"[flash] Running: {c}"))

            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=os.environ.copy(),
            )

            for line in self._proc.stdout:
                if self._stop_flash.is_set():
                    self._proc.terminate()
                    break
                line = line.rstrip("\n")
                if line:
                    tag = None
                    if "error" in line.lower() or "failed" in line.lower():
                        tag = "ERROR"
                    elif "warning" in line.lower():
                        tag = "WARNING"
                    self.after(0, lambda l=line, t=tag: self.output.append(l, t))

            return_code = self._proc.wait()

            if self._stop_flash.is_set():
                self.after(0, lambda: self.output.append("[flash] Flashing terminated", "WARNING"))
            elif return_code == 0:
                self.after(0, lambda: self.output.append("[flash] Flashing completed successfully!", "INFO"))
            else:
                self.after(0, lambda rc=return_code: self.output.append(f"[flash] Flashing failed with exit code {rc}", "ERROR"))

        except FileNotFoundError:
            self.after(0, lambda: self.output.append(
                "[flash] esptool.py not found. Please ensure ESP-IDF is loaded and esptool.py is in PATH.",
                "ERROR"
            ))
        except Exception as e:
            self.after(0, lambda err=str(e): self.output.append(f"[flash] Unexpected error: {err}", "ERROR"))
        finally:
            self._proc = None
            self.after(0, self._flash_complete)

    def _flash_complete(self):
        """Called when flashing completes or is stopped."""
        self._flashing = False
        self.flash_btn.configure(text="Flash Firmware")
        self._stop_flash.clear()


class ConsolePanel(ttk.Frame):
    def __init__(self, parent, cwd: str, firmware_manager=None, layout=None):
        super().__init__(parent)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        # Store references for potential use by child tabs or other methods
        self.firmware_manager = firmware_manager
        self.layout = layout

        self.nb = ttk.Notebook(self)
        self.nb.grid(row=0, column=0, sticky="nsew")

        self.build_tab = BuildOutputTab(self.nb)
        self.terminal_tab = TerminalTab(self.nb, cwd=cwd)
        self.serial_tab = SerialMonitorTab(self.nb)
        self.flash_tab = FlashFirmwareTab(self.nb, firmware_manager, layout, serial_tab=self.serial_tab)

        self.nb.add(self.build_tab, text="Build Output")
        self.nb.add(self.terminal_tab, text="Terminal")
        self.nb.add(self.serial_tab, text="Serial Monitor")
        self.nb.add(self.flash_tab, text="Flash Firmware")
