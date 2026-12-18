"""
native_dialogs.py — Native OS file/folder chooser dialogs.

Uses `zenity` (GTK native FileChooserDialog, matching Thonny/GNOME) on Linux
when available, falling back to `tkinter.filedialog` on other platforms.
"""

import shutil
import subprocess
from pathlib import Path
from tkinter import filedialog
from typing import Optional

_ZENITY = shutil.which("zenity")


def _zenity_filters(filetypes) -> list[str]:
    args = []
    if not filetypes:
        return args
    for label, pattern in filetypes:
        pats = " ".join(pattern.split())
        args.extend(["--file-filter", f"{label} | {pats}"])
    return args


def _initial_filename(initialdir: Optional[str], initialfile: Optional[str]) -> Optional[str]:
    if initialdir and initialfile:
        return str(Path(initialdir) / initialfile)
    if initialdir:
        p = str(initialdir)
        return p if p.endswith("/") else p + "/"
    if initialfile:
        return str(initialfile)
    return None


def ask_open_file(parent=None, title: str = "Open file", initialdir: str = None, filetypes=None) -> str:
    if _ZENITY:
        cmd = [_ZENITY, "--file-selection", f"--title={title}"]
        init = _initial_filename(initialdir, None)
        if init:
            cmd.append(f"--filename={init}")
        cmd.extend(_zenity_filters(filetypes))
        res = subprocess.run(cmd, capture_output=True, text=True)
        return res.stdout.strip() if res.returncode == 0 else ""
    return filedialog.askopenfilename(parent=parent, title=title, initialdir=initialdir, filetypes=filetypes or [("All files", "*.*")]) or ""


def ask_open_files(parent=None, title: str = "Open files", initialdir: str = None, filetypes=None) -> tuple[str, ...]:
    if _ZENITY:
        cmd = [_ZENITY, "--file-selection", "--multiple", "--separator=|", f"--title={title}"]
        init = _initial_filename(initialdir, None)
        if init:
            cmd.append(f"--filename={init}")
        cmd.extend(_zenity_filters(filetypes))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return tuple(p for p in res.stdout.strip().split("|") if p)
        return ()
    return tuple(filedialog.askopenfilenames(parent=parent, title=title, initialdir=initialdir, filetypes=filetypes or [("All files", "*.*")]) or ())


def ask_save_file(
    parent=None,
    title: str = "Save file",
    initialdir: str = None,
    initialfile: str = None,
    defaultextension: str = None,
    filetypes=None,
) -> str:
    if _ZENITY:
        cmd = [_ZENITY, "--file-selection", "--save", "--confirm-overwrite", f"--title={title}"]
        init = _initial_filename(initialdir, initialfile)
        if init:
            cmd.append(f"--filename={init}")
        cmd.extend(_zenity_filters(filetypes))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return ""
        chosen = res.stdout.strip()
        if chosen and defaultextension and "." not in Path(chosen).name:
            chosen += defaultextension
        return chosen
    return filedialog.asksaveasfilename(
        parent=parent,
        title=title,
        initialdir=initialdir,
        initialfile=initialfile,
        defaultextension=defaultextension,
        filetypes=filetypes or [("All files", "*.*")],
    ) or ""


def ask_directory(parent=None, title: str = "Select folder", initialdir: str = None) -> str:
    if _ZENITY:
        cmd = [_ZENITY, "--file-selection", "--directory", f"--title={title}"]
        init = _initial_filename(initialdir, None)
        if init:
            cmd.append(f"--filename={init}")
        res = subprocess.run(cmd, capture_output=True, text=True)
        return res.stdout.strip() if res.returncode == 0 else ""
    return filedialog.askdirectory(parent=parent, title=title, initialdir=initialdir) or ""
