"""
app_deploy_dialog.py — Build & Save Zeno OS Application Bundle to Device or Disk.

Creates /SYSTEM32/APPS/<AppName>/:
    <AppName>.py
    metadata.txt
    logo.bmp (50x50)
"""

import io
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from typing import Optional, Callable

from core.native_dialogs import ask_directory
from core.app_builder import (
    AppBundleSpec,
    DEFAULT_PERMISSIONS,
    deploy_app_to_device,
    export_app_bundle_local,
    generate_default_logo_bmp,
)
from core.device_manager import MicroPythonDevice
from ui.console_panel import ScrollingText, list_serial_ports
from ui.logo_editor_dialog import LogoEditorDialog


class AppDeployDialog(tk.Toplevel):
    def __init__(
        self,
        parent,
        app_name: str,
        code: str,
        logo_bmp: Optional[bytes] = None,
        logo_filename: str = "logo.bmp",
        device: Optional[MicroPythonDevice] = None,
        on_logo_updated: Optional[Callable[[bytes, str], None]] = None,
    ):
        super().__init__(parent)
        self.title("Build & Save Zeno OS Application")
        self.geometry("620x520")
        self.transient(parent.winfo_toplevel())
        self.grab_set()

        self.code = code
        self.device = device or MicroPythonDevice()
        self._owns_device = device is None
        self.on_logo_updated = on_logo_updated

        self.app_name_var = tk.StringVar(value=app_name or "MyApp")
        self.perms_var = tk.StringVar(value=DEFAULT_PERMISSIONS)
        _ports = list_serial_ports()
        self.port_var = tk.StringVar(value=self.device.port or (_ports[0] if _ports else ""))
        self.baud_var = tk.StringVar(value=str(self.device.baud or 115200))
        self.super_pw_var = tk.StringVar(value="")
        self.register_var = tk.BooleanVar(value=True)
        self.reset_var = tk.BooleanVar(value=False)

        self.logo_bmp = logo_bmp or generate_default_logo_bmp(self.app_name_var.get())
        self.logo_filename = logo_filename or "logo.bmp"
        self._tk_logo = None
        self._busy = False

        self._build_ui()
        self._update_logo_preview()

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        # App & Metadata section
        top = ttk.LabelFrame(self, text="Application Bundle (/SYSTEM32/APPS/<AppName>/)", padding=10)
        top.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="App Name (case-sensitive):").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(top, textvariable=self.app_name_var, width=26).grid(row=0, column=1, sticky="ew", padx=8, pady=3)

        ttk.Label(top, text="Permissions:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(top, textvariable=self.perms_var, width=26).grid(row=1, column=1, sticky="ew", padx=8, pady=3)

        # Logo preview on right of top frame
        logo_box = ttk.Frame(top)
        logo_box.grid(row=0, column=2, rowspan=2, padx=(10, 0))
        self.logo_canvas = tk.Canvas(logo_box, width=54, height=54, bg="#111318", highlightthickness=1, highlightbackground="#323744")
        self.logo_canvas.pack()
        ttk.Button(logo_box, text="Edit Logo...", command=self._edit_logo).pack(pady=(4, 0))

        # Device connection & options
        dev_box = ttk.LabelFrame(self, text="Target Device (MicroPython)", padding=10)
        dev_box.grid(row=1, column=0, sticky="ew", padx=10, pady=6)
        dev_box.columnconfigure(1, weight=1)

        row0 = ttk.Frame(dev_box)
        row0.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(row0, text="Port:").pack(side="left")
        self.port_combo = ttk.Combobox(row0, textvariable=self.port_var, values=list_serial_ports(), width=18)
        self.port_combo.pack(side="left", padx=4)
        ttk.Button(row0, text="⟳", width=3, command=self._refresh_ports).pack(side="left", padx=(0, 8))
        ttk.Label(row0, text="Baud:").pack(side="left")
        ttk.Combobox(row0, textvariable=self.baud_var, values=["115200", "460800", "921600"], width=8, state="readonly").pack(side="left", padx=4)

        status_txt = f"Already connected ({self.device.port})" if self.device.is_connected() else "Will connect on deploy"
        ttk.Label(row0, text=status_txt).pack(side="right")

        ttk.Checkbutton(
            dev_box, text="Run super -> pkg scan / checkapps / pkg trust <AppName> after upload",
            variable=self.register_var,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        pw_row = ttk.Frame(dev_box)
        pw_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Label(pw_row, text="Super Password (root):").pack(side="left")
        ttk.Entry(pw_row, textvariable=self.super_pw_var, show="*", width=22).pack(side="left", padx=6)

        ttk.Checkbutton(
            dev_box, text="Hard reset board after deploy (machine.reset())",
            variable=self.reset_var,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # Progress log
        log_box = ttk.LabelFrame(self, text="Deploy Log", padding=6)
        log_box.grid(row=2, column=0, sticky="nsew", padx=10, pady=6)
        log_box.rowconfigure(0, weight=1)
        log_box.columnconfigure(0, weight=1)

        self.log_text = ScrollingText(log_box, height=9)
        self.log_text.grid(row=0, column=0, sticky="nsew")

        # Bottom action buttons
        btns = ttk.Frame(self, padding=(10, 4, 10, 10))
        btns.grid(row=3, column=0, sticky="ew")
        ttk.Button(btns, text="Save Bundle Locally...", command=self._save_local).pack(side="left")
        ttk.Button(btns, text="Close", command=self.destroy).pack(side="right", padx=(6, 0))
        self.deploy_btn = ttk.Button(btns, text="Save App to Device", command=self._deploy_to_device)
        self.deploy_btn.pack(side="right")

    def _refresh_ports(self):
        ports = list_serial_ports()
        self.port_combo["values"] = ports
        if not ports:
            self.port_var.set("")
        elif self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def _edit_logo(self):
        dlg = LogoEditorDialog(
            self, app_name=self.app_name_var.get(),
            initial_bmp=self.logo_bmp, initial_filename=self.logo_filename,
        )
        self.wait_window(dlg)
        if dlg.result_bmp:
            self.logo_bmp = dlg.result_bmp
            self.logo_filename = dlg.result_filename or "logo.bmp"
            self._update_logo_preview()
            if self.on_logo_updated:
                try:
                    self.on_logo_updated(self.logo_bmp, self.logo_filename)
                except TypeError:
                    self.on_logo_updated(self.logo_bmp)

    def _update_logo_preview(self):
        try:
            from PIL import Image, ImageTk
            img = Image.open(io.BytesIO(self.logo_bmp)).resize((50, 50), Image.NEAREST)
            self._tk_logo = ImageTk.PhotoImage(img)
            self.logo_canvas.delete("all")
            self.logo_canvas.create_image(2, 2, anchor="nw", image=self._tk_logo)
        except Exception:
            pass

    def _make_spec(self) -> AppBundleSpec:
        name = self.app_name_var.get().strip()
        if not name:
            raise ValueError("Application name cannot be empty.")
        return AppBundleSpec(
            app_name=name,
            code=self.code,
            permissions=self.perms_var.get().strip() or DEFAULT_PERMISSIONS,
            logo_bmp_bytes=self.logo_bmp,
            logo_filename=self.logo_filename,
        )

    def _save_local(self):
        try:
            spec = self._make_spec()
        except ValueError as e:
            messagebox.showwarning("Invalid App", str(e), parent=self)
            return
        dest = ask_directory(parent=self, title="Select Parent Folder for App Bundle")
        if not dest:
            return
        try:
            app_dir = export_app_bundle_local(spec, Path(dest))
            self.log_text.append(f"[local] Saved bundle to {app_dir}", "INFO")
            messagebox.showinfo("Saved", f"Exported Zeno OS app bundle to:\n{app_dir}", parent=self)
        except Exception as e:
            self.log_text.append(f"[local] Error: {e}", "ERROR")
            messagebox.showerror("Save Failed", str(e), parent=self)

    def _deploy_to_device(self):
        if self._busy:
            return
        try:
            spec = self._make_spec()
        except ValueError as e:
            messagebox.showwarning("Invalid App", str(e), parent=self)
            return

        reg = self.register_var.get()
        rst = self.reset_var.get()
        super_pw = self.super_pw_var.get()
        if reg and not super_pw:
            entered = simpledialog.askstring(
                "Super Mode Password",
                "Enter device password for Super Mode (pkg scan / trust):",
                show="*",
                parent=self,
            )
            if entered is None:
                return
            super_pw = entered
            self.super_pw_var.set(super_pw)

        self._busy = True
        self.deploy_btn.configure(state="disabled")
        self.log_text.clear()
        port = self.port_var.get().strip()
        baud = int(self.baud_var.get() or 115200)

        def emit(msg: str):
            self.after(0, lambda m=msg: self.log_text.append(m))

        def worker():
            connected_here = False
            try:
                if not self.device.is_connected():
                    emit(f"Connecting to {port} @ {baud}...")
                    self.device.connect(port, baud)
                    connected_here = True
                deploy_app_to_device(
                    self.device,
                    spec,
                    run_pkg_register=reg,
                    super_password=super_pw,
                    reset_after=rst,
                    on_log=emit,
                )
                self.after(0, lambda: messagebox.showinfo(
                    "Deployed",
                    f"Saved '{spec.app_name}' to /SYSTEM32/APPS/{spec.app_name}/ on device.",
                    parent=self,
                ))
            except Exception as e:
                err = str(e)
                self.after(0, lambda msg=err: (
                    self.log_text.append(f"[error] {msg}", "ERROR"),
                    messagebox.showerror("Deploy Failed", msg, parent=self),
                ))
            finally:
                if connected_here and self._owns_device:
                    self.device.disconnect()
                self.after(0, lambda: (
                    setattr(self, "_busy", False),
                    self.deploy_btn.configure(state="normal"),
                ))

        threading.Thread(target=worker, daemon=True).start()
