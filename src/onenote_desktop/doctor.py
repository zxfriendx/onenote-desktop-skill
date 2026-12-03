"""Environment diagnostics: ``onenote-desktop doctor``."""

from __future__ import annotations

import os
import platform
import shutil
import sys
import sysconfig
import time
from dataclasses import dataclass
from typing import List, Optional

from . import __version__


@dataclass
class Check:
    name: str
    ok: Optional[bool]  # None = informational / optional
    detail: str
    hint: str = ""

    def to_dict(self) -> dict:
        return {"check": self.name, "ok": self.ok, "detail": self.detail, "hint": self.hint}


def _file_version(path: str) -> Optional[str]:
    """Windows file version (e.g. 16.0.19127.20000) via version.dll."""
    try:
        import ctypes
        from ctypes import wintypes

        ver = ctypes.WinDLL("version")
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return None
        ptr, length = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in (
                "sig", "struc", "ms", "ls", "pms", "pls", "mask", "flags", "os", "type",
                "sub", "dms", "dls")]

        info = VS_FIXEDFILEINFO.from_address(ptr.value)
        return f"{info.ms >> 16}.{info.ms & 0xFFFF}.{info.ls >> 16}.{info.ls & 0xFFFF}"
    except Exception:
        return None


def pe_bitness(path: str) -> Optional[str]:
    """'64-bit' / '32-bit' from an executable's PE header."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
        off = int.from_bytes(head[0x3C:0x40], "little")
        machine = int.from_bytes(head[off + 4:off + 6], "little")
        return {0x8664: "64-bit", 0x14C: "32-bit", 0xAA64: "ARM64"}.get(machine)
    except (OSError, ValueError):
        return None


def onenote_exe() -> Optional[str]:
    """Path of ONENOTE.EXE from the App Paths registration, if installed."""
    try:
        import winreg
    except ImportError:
        return None
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\onenote.exe"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                    value, _ = winreg.QueryValueEx(k, "")
                    if value and os.path.isfile(value.strip('"')):
                        return value.strip('"')
            except OSError:
                continue
    return None


def run_checks(connect: bool = True) -> List[Check]:
    checks: List[Check] = []
    add = checks.append
    add(Check("onenote-desktop", None, __version__))
    add(Check("Python", sys.version_info >= (3, 9),
              f"{platform.python_version()} ({platform.architecture()[0]}) {sys.executable}",
              "Python 3.9 or newer is required."))
    windows = sys.platform == "win32"
    add(Check("Windows", windows, platform.platform(),
              "OneNote's COM API only exists on Windows."))
    if not windows:
        return checks

    exe = onenote_exe()
    if exe:
        bits = pe_bitness(exe) or "unknown build"
        add(Check("OneNote desktop app", True,
                  f"{_file_version(exe) or 'unknown version'} ({bits}) at {exe}"))
    else:
        add(Check("OneNote desktop app", False, "not found in App Paths",
                  "Install OneNote from Microsoft 365 / Office (free download from "
                  "onenote.com/download). The Store app 'OneNote for Windows 10' has no COM API."))

    try:
        import comtypes
        import comtypes.client

        add(Check("comtypes", True, getattr(comtypes, "__version__", "installed")))
    except ImportError:
        add(Check("comtypes", False, "not installed", "pip install comtypes"))
        return checks

    from .client import TYPELIB

    try:
        comtypes.client.GetModule(TYPELIB)
        add(Check("OneNote type library", True, f"{TYPELIB[0]} v{TYPELIB[1]}.{TYPELIB[2]}"))
    except Exception as exc:
        add(Check("OneNote type library", False, str(exc),
                  "The OneNote desktop app is missing or its registration is broken; "
                  "repair Office from Settings > Apps."))
        return checks

    if connect:
        from .client import OneNoteClient

        try:
            start = time.perf_counter()
            h = OneNoteClient().hierarchy()
            ms = (time.perf_counter() - start) * 1000
            pages = sum(1 for _ in h.iter_pages())
            add(Check("Connect to OneNote", True,
                      f"{len(h.notebooks)} notebook(s), {pages} page(s) in {ms:.0f} ms"))
        except Exception as exc:
            add(Check("Connect to OneNote", False, str(exc),
                      "Open OneNote once interactively (first-run setup must be finished), "
                      "and make sure Python and OneNote run as the same user and elevation."))

    from .backup import default_backup_dir

    bdir = default_backup_dir()
    try:
        bdir.mkdir(parents=True, exist_ok=True)
        probe = bdir / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add(Check("Backup folder", True, str(bdir)))
    except OSError as exc:
        add(Check("Backup folder", False, f"{bdir}: {exc}",
                  "Set ONENOTE_DESKTOP_BACKUP_DIR to a writable folder."))

    on_path = shutil.which("onenote-desktop")
    add(Check("CLI on PATH", None if on_path else False,
              on_path or "onenote-desktop is not on PATH",
              "" if on_path else f'Use "{sys.executable} -m onenote_desktop" instead, or add '
              f"{sysconfig.get_path('scripts')} to PATH."))

    try:
        import mcp.server.mcpserver  # noqa: F401

        add(Check("MCP server support", None, "installed"))
    except ImportError:
        add(Check("MCP server support", None, "not installed (optional)",
                  'pip install "onenote-desktop-skill[mcp]" for `onenote-desktop mcp`'))
    return checks


def format_checks(checks: List[Check]) -> str:
    lines = []
    for c in checks:
        mark = {True: "OK  ", False: "FAIL", None: "info"}[c.ok]
        lines.append(f"[{mark}] {c.name}: {c.detail}")
        if c.hint and c.ok is not True:
            lines.append(f"       -> {c.hint}")
    return "\n".join(lines)
