"""Application entry point."""
from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow
from .store import Store
from .theme import apply_theme


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Comic Reader")
    parser.add_argument("path", nargs="?", help="comic file or folder to open")
    parser.add_argument("--autoclose-ms", type=int, default=0, help="quit after N ms (used for launch tests)")
    args = parser.parse_args(argv)

    if sys.platform == "win32":
        try:   # own taskbar icon/group instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ComicReader.Desktop")
        except Exception:
            pass
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Comic Reader")
    app.setOrganizationName("ComicReader")
    store = Store()
    apply_theme(app, store.setting("theme") or "dark")

    win = MainWindow(store)
    win.show()
    if args.path:
        QTimer.singleShot(0, lambda: win.open_path(args.path))
    if args.autoclose_ms:
        QTimer.singleShot(args.autoclose_ms, win.close)
    return app.exec()
