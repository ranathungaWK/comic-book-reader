"""Application entry point."""
from __future__ import annotations

import argparse
import sys

from PySide6.QtCore import Qt, QTimer
from pathlib import Path

from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow
from .store import Store
from .theme import apply_theme


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Comic Reader")
    parser.add_argument("path", nargs="?", help="comic file or folder to open")
    parser.add_argument("--autoclose-ms", type=int, default=0, help="quit after N ms (used for launch tests)")
    parser.add_argument("--no-splash", action="store_true", help="skip the start-up splash")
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
    icon_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "comic_reader" / "assets" \
        if hasattr(sys, "_MEIPASS") else Path(__file__).parent / "assets"
    icon_file = icon_dir / "icon.png"
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))
    store = Store()
    apply_theme(app, store.setting("theme") or "dark")

    splash = None
    if not args.no_splash:
        from PySide6.QtGui import QPixmap
        from .splash import SplashScreen
        splash = SplashScreen(QPixmap(str(icon_file)) if icon_file.exists() else None)
        splash.begin()

    win = MainWindow(store)
    if splash:
        splash.finish(win.show)
    else:
        win.show()
    if args.path:
        QTimer.singleShot(0, lambda: win.open_path(args.path))
    if args.autoclose_ms:
        QTimer.singleShot(args.autoclose_ms + (0 if args.no_splash else 2400), win.close)
    return app.exec()
