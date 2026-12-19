"""
app_builder.py — Zeno OS Application Bundle Builder & Device Deployer.

Builds standard Zeno OS app bundles:
    /SYSTEM32/APPS/<AppName>/
        <AppName>.py
        metadata.txt    (name=..., logo=logo.bmp, permissions=display,touch)
        logo.bmp        (50x50 24-bit BMP icon)

Zero Tkinter imports so it can be unit-tested independently.
"""

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core.device_manager import MicroPythonDevice, DeviceError
from core.logging_util import get_logger

log = get_logger("app_builder")

ICON_SIZE = (50, 50)
DEFAULT_PERMISSIONS = "display,touch"


@dataclass
class AppBundleSpec:
    app_name: str
    code: str
    permissions: str = DEFAULT_PERMISSIONS
    logo_bmp_bytes: Optional[bytes] = None
    logo_filename: str = "logo.bmp"


def build_metadata_txt(
    app_name: str,
    permissions: str = DEFAULT_PERMISSIONS,
    logo_filename: str = "logo.bmp",
) -> str:
    """Generate metadata.txt with all three required keys (case-sensitive name)."""
    perms = (permissions or DEFAULT_PERMISSIONS).strip()
    logo_name = Path(logo_filename or "logo.bmp").name or "logo.bmp"
    return f"name={app_name}\nlogo={logo_name}\npermissions={perms}\n"


def generate_default_logo_bmp(app_name: str, bg_rgb=(37, 99, 235), fg_rgb=(255, 255, 255)) -> bytes:
    """Generate a clean 50x50 24-bit RGB BMP icon with the app's initials."""
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", ICON_SIZE, bg_rgb)
        draw = ImageDraw.Draw(img)
        draw.rectangle([2, 2, 47, 47], outline=(147, 197, 253), width=2)
        initials = (app_name.strip()[:2] or "ZN").upper()
        draw.text((15, 18), initials, fill=fg_rgb)
        buf = io.BytesIO()
        img.save(buf, format="BMP")
        return buf.getvalue()
    except ImportError:
        # Pure-Python 50x50 24-bit uncompressed BMP fallback
        w, h = ICON_SIZE
        row_stride = (w * 3 + 3) & ~3
        pixel_size = row_stride * h
        file_size = 54 + pixel_size
        header = bytearray(54)
        header[0:2] = b"BM"
        header[2:6] = file_size.to_bytes(4, "little")
        header[10:14] = (54).to_bytes(4, "little")
        header[14:18] = (40).to_bytes(4, "little")
        header[18:22] = w.to_bytes(4, "little")
        header[22:26] = h.to_bytes(4, "little")
        header[26:28] = (1).to_bytes(2, "little")
        header[28:30] = (24).to_bytes(2, "little")
        header[34:38] = pixel_size.to_bytes(4, "little")
        bgr = bytes([bg_rgb[2], bg_rgb[1], bg_rgb[0]])
        row = bgr * w + b"\x00" * (row_stride - w * 3)
        return bytes(header) + row * h


def export_app_bundle_local(spec: AppBundleSpec, dest_parent: Path) -> Path:
    """Write <dest_parent>/<AppName>/{<AppName>.py, metadata.txt, <logo>}."""
    name = spec.app_name.strip()
    if not name or "/" in name or "\\" in name:
        raise ValueError(f"Invalid app name: {spec.app_name!r}")

    app_dir = Path(dest_parent) / name
    app_dir.mkdir(parents=True, exist_ok=True)

    logo_name = Path(spec.logo_filename or "logo.bmp").name or "logo.bmp"
    (app_dir / f"{name}.py").write_text(spec.code, encoding="utf-8")
    (app_dir / "metadata.txt").write_text(
        build_metadata_txt(name, spec.permissions, logo_name), encoding="utf-8"
    )
    logo_bytes = spec.logo_bmp_bytes or generate_default_logo_bmp(name)
    (app_dir / logo_name).write_bytes(logo_bytes)

    log.info(f"Exported Zeno app bundle '{name}' to {app_dir}")
    return app_dir


def deploy_app_to_device(
    device: MicroPythonDevice,
    spec: AppBundleSpec,
    run_pkg_register: bool = True,
    super_password: str = "",
    reset_after: bool = False,
    on_log: Optional[Callable[[str], None]] = None,
) -> str:
    """Upload /SYSTEM32/APPS/<AppName>/ to the connected device and optionally register/trust it."""
    if not device.is_connected():
        raise DeviceError("Not connected to a MicroPython device")

    name = spec.app_name.strip()
    if not name or "/" in name or "\\" in name:
        raise ValueError(f"Invalid app name: {spec.app_name!r}")

    def emit(msg: str):
        log.info(msg)
        if on_log:
            on_log(msg)

    app_dir = f"/SYSTEM32/APPS/{name}"
    emit(f"Creating {app_dir} on device...")
    device.mkdirs(app_dir)

    emit(f"Uploading {name}.py ...")
    device.write_file(f"{app_dir}/{name}.py", spec.code.encode("utf-8"))

    logo_name = Path(spec.logo_filename or "logo.bmp").name or "logo.bmp"
    emit("Uploading metadata.txt ...")
    meta = build_metadata_txt(name, spec.permissions, logo_name).encode("utf-8")
    device.write_file(f"{app_dir}/metadata.txt", meta)

    emit(f"Uploading {logo_name} (50x50) ...")
    logo_bytes = spec.logo_bmp_bytes or generate_default_logo_bmp(name)
    device.write_file(f"{app_dir}/{logo_name}", logo_bytes)

    reg_output = ""
    if run_pkg_register:
        emit("Elevating to Super Mode & running pkg scan / checkapps / trust...")
        snippet = f"""
try:
    import zeno
    from Services import usermanager, PackageManager
    um = usermanager()
    if not um.isrooted(zeno.user):
        um.elevate(zeno.user, {super_password!r})
    if not um.isrooted(zeno.user):
        print("SUPER_AUTH_FAILED")
    else:
        pm = PackageManager()
        for fn_name, args in (("scan", ()), ("trust", ({name!r},)), ("checkapps", ())):
            fn = getattr(pm, fn_name, None)
            if callable(fn):
                res = fn(*args)
                print(fn_name, "->", res)
except Exception as e:
    print("pkg register note:", e)
"""
        try:
            reg_output = device.exec_raw(snippet, timeout=15.0)
            if "SUPER_AUTH_FAILED" in reg_output:
                raise DeviceError("Super Mode authentication failed (wrong password).")
            if reg_output.strip():
                emit(reg_output.strip())
        except DeviceError as e:
            emit(f"Registration error: {e}")
            raise

    if reset_after:
        emit("Sending hard reset (machine.reset()) to board...")
        device.hard_reset()

    emit(f"Deployed '{name}' to {app_dir}.")
    return reg_output
