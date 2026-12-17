"""
device_manager.py — MicroPython Device Manager (Thonny-style Raw REPL transport).

Provides file listing, recursive search, reading, writing, uploading,
downloading, full-device backup ("Download All"), and script execution
over pyserial without requiring external CLI tools.
"""

import ast
import base64
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core.logging_util import get_logger

log = get_logger("device_manager")


class DeviceError(Exception):
    pass


@dataclass
class DeviceEntry:
    path: str
    name: str
    is_dir: bool
    size: int = 0


class MicroPythonDevice:
    """Raw-REPL serial client for MicroPython devices (ESP32 / Zeno OS)."""

    def __init__(self):
        self._ser = None
        self._rx_buf = bytearray()
        self.port: str = ""
        self.baud: int = 115200

    def is_connected(self) -> bool:
        return self._ser is not None and getattr(self._ser, "is_open", False)

    def interrupt(self):
        """Send KeyboardInterrupt (Ctrl+C) and exit raw REPL if active."""
        self._ensure_connected()
        self._rx_buf.clear()
        self._ser.reset_input_buffer()
        self._ser.write(b"\x02")  # Ctrl-B: ensure not stuck in raw REPL
        time.sleep(0.05)
        self._ser.write(b"\r\x03")
        time.sleep(0.12)
        self._ser.write(b"\x03")
        time.sleep(0.2)
        try:
            waiting = self._ser.in_waiting
            if waiting:
                self._ser.read(waiting)
        except Exception:
            pass
        self._rx_buf.clear()

    def connect(self, port: str, baud: int = 115200):
        try:
            import serial
        except ImportError:
            raise DeviceError("pyserial is not installed. Run: pip install pyserial")

        self.disconnect()
        try:
            ser = serial.Serial()
            ser.port = port
            ser.baudrate = baud
            ser.timeout = 0.5
            ser.write_timeout = 2.0
            # Avoid unintended ESP32 auto-reset on DTR/RTS assertion when opening port
            ser.dtr = False
            ser.rts = False
            ser.open()
            self._ser = ser
            self._rx_buf.clear()
            self.port = port
            self.baud = baud
            time.sleep(0.15)
            # Send KeyboardInterrupt on connect so any running app/loop yields the REPL
            self.interrupt()
            log.info(f"Connected to MicroPython device on {port} @ {baud}")
        except Exception as e:
            self._ser = None
            raise DeviceError(f"Failed to open {port}: {e}")

    def disconnect(self):
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
            self._rx_buf.clear()
            log.info("Disconnected from MicroPython device")

    def _ensure_connected(self):
        if not self.is_connected():
            raise DeviceError("Not connected to any device")

    def _read_until(self, marker: bytes, timeout: float = 5.0) -> bytes:
        """Read from serial preserving any bytes after `marker` in `self._rx_buf`."""
        deadline = time.time() + timeout
        while True:
            idx = self._rx_buf.find(marker)
            if idx != -1:
                end = idx + len(marker)
                out = bytes(self._rx_buf[:end])
                del self._rx_buf[:end]
                return out
            if time.time() >= deadline:
                raise DeviceError(f"Timed out waiting for device response ({marker!r})")
            waiting = self._ser.in_waiting
            chunk = self._ser.read(waiting or 1)
            if chunk:
                self._rx_buf.extend(chunk)

    def enter_raw_repl(self):
        self._ensure_connected()
        for attempt in range(3):
            self._rx_buf.clear()
            self._ser.reset_input_buffer()
            # Interrupt any running loop (e.g. Graphics.py app)
            self._ser.write(b"\r\x03\x03")
            time.sleep(0.15 + attempt * 0.15)
            self._ser.reset_input_buffer()
            self._rx_buf.clear()
            self._ser.write(b"\r\x01")  # Ctrl-A: enter raw REPL
            try:
                self._read_until(b"raw REPL; CTRL-B to exit", timeout=2.5)
                self._read_until(b">", timeout=1.5)
                return
            except DeviceError:
                if attempt == 2:
                    raise
        raise DeviceError("Device did not enter raw REPL")

    def exit_raw_repl(self):
        if self.is_connected():
            try:
                self._ser.write(b"\x02")  # Ctrl-B: exit raw REPL
            except Exception:
                pass

    def exec_raw(self, code: str, timeout: float = 10.0) -> str:
        """Execute Python snippet in raw REPL and return stdout; raises DeviceError on stderr."""
        self.enter_raw_repl()
        try:
            payload = code.encode("utf-8")
            for i in range(0, len(payload), 256):
                self._ser.write(payload[i:i + 256])
                time.sleep(0.01)
            self._ser.write(b"\x04")  # Ctrl-D: execute

            # Wait for 'OK'
            ok_data = self._read_until(b"OK", timeout=timeout)
            # Read stdout until \x04, then stderr until \x04>
            out_raw = self._read_until(b"\x04", timeout=timeout)
            err_raw = self._read_until(b"\x04>", timeout=timeout)

            stdout = out_raw[:-1].decode("utf-8", errors="replace")
            stderr = err_raw[:-2].decode("utf-8", errors="replace").strip()
            if stderr:
                raise DeviceError(stderr)
            return stdout
        finally:
            self.exit_raw_repl()

    def walk_files(self, root: str = "/") -> list[DeviceEntry]:
        """Recursively list all files and directories under `root` on the device."""
        code = f"""
import os
def _walk(d, out):
    try:
        entries = os.listdir(d)
    except OSError:
        return
    for name in sorted(entries):
        p = (d.rstrip('/') + '/' + name) if d != '/' else ('/' + name)
        try:
            st = os.stat(p)
            is_dir = (st[0] & 0x4000) != 0
            sz = st[6] if not is_dir else 0
            out.append((p, name, is_dir, sz))
            if is_dir:
                _walk(p, out)
        except OSError:
            pass
res = []
_walk({root!r}, res)
print(repr(res))
"""
        out = self.exec_raw(code, timeout=15.0).strip()
        try:
            raw_list = ast.literal_eval(out.splitlines()[-1]) if out else []
        except Exception as e:
            raise DeviceError(f"Failed to parse device directory listing: {e}")
        return [DeviceEntry(path=p, name=n, is_dir=d, size=s) for (p, n, d, s) in raw_list]

    def search_files(self, query: str, root: str = "/") -> list[DeviceEntry]:
        q = query.strip().lower()
        entries = self.walk_files(root)
        if not q:
            return entries
        return [e for e in entries if q in e.path.lower()]

    def read_file(self, remote_path: str) -> bytes:
        code = f"""
import ubinascii
with open({remote_path!r}, 'rb') as f:
    while True:
        chunk = f.read(512)
        if not chunk:
            break
        print(ubinascii.b2a_base64(chunk).decode().strip())
"""
        out = self.exec_raw(code, timeout=20.0)
        raw = bytearray()
        for line in out.splitlines():
            line = line.strip()
            if line:
                raw.extend(base64.b64decode(line))
        return bytes(raw)

    def write_file(self, remote_path: str, data: bytes):
        parent = remote_path.rsplit("/", 1)[0]
        if parent and parent != "/":
            self.mkdirs(parent)

        self.exec_raw(f"f = open({remote_path!r}, 'wb')\nf.close()", timeout=5.0)
        chunk_size = 512
        for i in range(0, len(data), chunk_size):
            b64 = base64.b64encode(data[i:i + chunk_size]).decode("ascii")
            snippet = (
                "import ubinascii\n"
                f"with open({remote_path!r}, 'ab') as f:\n"
                f"    f.write(ubinascii.a2b_base64({b64!r}))\n"
            )
            self.exec_raw(snippet, timeout=10.0)

    def mkdirs(self, remote_dir: str):
        code = f"""
import os
parts = [p for p in {remote_dir!r}.split('/') if p]
cur = ''
for p in parts:
    cur += '/' + p
    try:
        os.mkdir(cur)
    except OSError:
        pass
"""
        self.exec_raw(code, timeout=5.0)

    def delete_path(self, remote_path: str):
        code = f"""
import os
def _rm(p):
    st = os.stat(p)
    if (st[0] & 0x4000) != 0:
        for name in os.listdir(p):
            _rm(p.rstrip('/') + '/' + name)
        os.rmdir(p)
    else:
        os.remove(p)
_rm({remote_path!r})
"""
        self.exec_raw(code, timeout=10.0)

    def download_all(
        self,
        local_dir: Path,
        root: str = "/",
        on_progress: Optional[Callable[[int, int, str], None]] = None,
    ) -> int:
        """Download all files from the connected device into `local_dir`."""
        entries = [e for e in self.walk_files(root) if not e.is_dir]
        total = len(entries)
        local_root = Path(local_dir)
        local_root.mkdir(parents=True, exist_ok=True)

        for idx, entry in enumerate(entries, 1):
            if on_progress:
                on_progress(idx, total, entry.path)
            rel = entry.path.lstrip("/")
            dest = local_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = self.read_file(entry.path)
            dest.write_bytes(data)
        return total

    def soft_reset(self):
        self._ensure_connected()
        self._ser.write(b"\r\x03\x04")
