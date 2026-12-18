r"""Detect the Google Drive for desktop synced "My Drive" folder on Windows.

Google Drive for desktop mounts a virtual drive (often G:) that contains a "My Drive" folder.
It can also be set to a custom mount point. We check, in order:
  1. the mount point configured in the registry (HKCU/HKLM ... Google\DriveFS, value MountPoint),
  2. every drive letter for "<letter>:\My Drive",
  3. %USERPROFILE%\Google Drive (older "Backup and Sync" location).
If Drive for desktop is installed but not running, the virtual drive does not exist and nothing
is found; is_installed() still tells whether it is installed.
"""
from __future__ import annotations

import os
import string
import sys
from pathlib import Path

MY_DRIVE_NAMES = ("My Drive", "MyDrive")


def is_installed() -> bool:
    if sys.platform != "win32":
        return False
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Google" / "Drive File Stream").exists():
            return True
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                winreg.CloseKey(winreg.OpenKey(hive, r"Software\Google\DriveFS"))
                return True
            except OSError:
                pass
    except ImportError:
        pass
    return False


def is_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq GoogleDriveFS.exe", "/NH"], capture_output=True,
                             text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10).stdout
        return "GoogleDriveFS.exe" in out
    except Exception:
        return False


def _registry_mount_points() -> list[Path]:
    points = []
    if sys.platform != "win32":
        return points
    try:
        import winreg
    except ImportError:
        return points
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key in (r"Software\Google\DriveFS", r"Software\Policies\Google\DriveFS"):
            try:
                with winreg.OpenKey(hive, key) as k:
                    value, _ = winreg.QueryValueEx(k, "MountPoint")
            except OSError:
                continue
            value = str(value).strip()
            if value:
                root = Path(value if value.endswith(("\\", "/")) or len(value) > 2 else value + "\\")
                points.append(root)
    return points


def _my_drive_in(root: Path) -> Path | None:
    for name in MY_DRIVE_NAMES:
        p = root / name
        try:
            if p.is_dir():
                return p
        except OSError:
            pass
    return None


def find_my_drive() -> list[Path]:
    """All detected "My Drive" folders (usually zero or one)."""
    found: list[Path] = []

    def add(p: Path | None):
        if p is not None and all(os.path.normcase(str(p)) != os.path.normcase(str(q)) for q in found):
            found.append(p)

    for mount in _registry_mount_points():
        add(_my_drive_in(mount))
        try:
            if mount.name in MY_DRIVE_NAMES and mount.is_dir():
                add(mount)
        except OSError:
            pass
    if sys.platform == "win32":
        for letter in string.ascii_uppercase[3:]:          # skip A:, B:, C:
            add(_my_drive_in(Path(f"{letter}:\\")))
    legacy = Path.home() / "Google Drive"
    try:
        if legacy.is_dir():
            add(legacy)
    except OSError:
        pass
    return found
