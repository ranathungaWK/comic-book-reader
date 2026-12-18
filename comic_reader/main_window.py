"""Main window: smooth crossfade between Library and Reader, fullscreen, theme toggle, drag & drop."""
from __future__ import annotations

import base64
import os

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QVBoxLayout)

from . import __version__
from .archive import is_image_folder
from .library_view import LibraryView
from .reader import ReaderView
from .store import Store
from .theme import THEME_ORDER, THEME_LABELS, apply_theme, current_theme
from .ui_kit import FadeStackedWidget

SHORTCUTS = """
<div style="font-size:17px; font-weight:700; margin-bottom:8px;">Reading</div>
<table cellspacing="6" cellpadding="2" width="100%">
<tr><td width="190"><b>Right / Left</b></td><td>Next / previous page (swapped in manga mode)</td></tr>
<tr><td><b>Space / Shift+Space</b></td><td>Scroll a screen, then turn the page</td></tr>
<tr><td><b>PgDown / PgUp, Backspace</b></td><td>Next / previous page</td></tr>
<tr><td><b>Home / End</b></td><td>First / last page</td></tr>
<tr><td><b>G</b></td><td>Go to page</td></tr>
<tr><td><b>Mouse</b></td><td>Click left/right third to turn pages, center third to toggle HUD, drag to pan, Ctrl+wheel zooms, double-click for fullscreen</td></tr>
<tr><td><b>1 / 2 / 3</b></td><td>Single page / double page / continuous scroll</td></tr>
<tr><td><b>P / W / H / O</b></td><td>Fit page / width / height / original size</td></tr>
<tr><td><b>+ / - / 0</b></td><td>Zoom in / out / reset</td></tr>
<tr><td><b>M</b></td><td>Manga mode (right-to-left)</td></tr>
<tr><td><b>C / N</b></td><td>Crop borders / night mode</td></tr>
<tr><td><b>T</b></td><td>Page thumbnails strip</td></tr>
<tr><td><b>Ctrl+B / B</b></td><td>Add bookmark / list bookmarks</td></tr>
<tr><td><b>F / F11</b></td><td>Fullscreen</td></tr>
<tr><td><b>Tab</b></td><td>Hide / show floating HUD</td></tr>
<tr><td><b>Esc</b></td><td>Leave fullscreen, or back to the library</td></tr>
</table>
<div style="font-size:17px; font-weight:700; margin:14px 0 8px 0;">Library</div>
<table cellspacing="6" cellpadding="2" width="100%">
<tr><td width="190"><b>Ctrl+O</b></td><td>Open a comic file</td></tr>
<tr><td><b>Ctrl+Shift+O</b></td><td>Add a library folder</td></tr>
<tr><td><b>Ctrl+F</b></td><td>Search library</td></tr>
<tr><td><b>F5</b></td><td>Rescan library</td></tr>
<tr><td><b>Enter / double-click</b></td><td>Open the selected comic</td></tr>
</table>
"""


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.resize(560, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        lbl = QLabel(SHORTCUTS)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setContentsMargins(4, 4, 8, 4)
        scroll.setWidget(lbl)
        lay.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("Done")
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        lay.addLayout(row)


class MainWindow(QMainWindow):
    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self._was_maximized = False
        self.setWindowTitle("Comic Reader")
        self.resize(1300, 880)
        self.setAcceptDrops(True)

        self.stack = FadeStackedWidget()
        self.library = LibraryView(store)
        self.reader = ReaderView(store)
        self.stack.addWidget(self.library)
        self.stack.addWidget(self.reader)
        self.setCentralWidget(self.stack)

        self.library.open_requested.connect(self.open_book)
        self.library.theme_toggled.connect(self._apply_theme)
        self.reader.back_requested.connect(self.show_library)
        self.reader.fullscreen_requested.connect(self.toggle_fullscreen)
        self.reader.book_changed.connect(self.library.refresh_book)
        self.reader.book_changed.connect(lambda _p: self.library.drive.refresh_captions())
        self._build_menu()
        self._restore_geometry()
        self.library.refresh_theme()

    def _apply_theme(self, mode: str):
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, mode)
        self.library.refresh_theme()
        self._sync_appearance_menu()

    def _sync_appearance_menu(self):
        if not hasattr(self, "_appearance_actions"):
            return
        for mode, a in self._appearance_actions.items():
            a.setChecked(mode == current_theme())
        self._slideshow_action.setEnabled(current_theme() == "glass")

    def _set_slideshow(self, enabled: bool):
        self.store.set_setting("slideshow", bool(enabled))
        self.library.refresh_theme()

    def _sync_backdrop_pause(self):
        win = self.window()
        hidden = self.isMinimized() or not self.isVisible()
        reading = self.stack.currentWidget() is self.reader
        self.library.backdrop.set_suspended(hidden or reading)

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if hasattr(self, "library") and hasattr(self.library, "backdrop"):
            self._sync_backdrop_pause()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if hasattr(self.library, "backdrop"):
            self.library.backdrop.set_suspended(True)

    def showEvent(self, ev):
        super().showEvent(ev)
        if hasattr(self.library, "backdrop"):
            self._sync_backdrop_pause()

    def _build_menu(self):
        mb = self.menuBar()
        m_file = mb.addMenu("&File")
        self._menu_action(m_file, "Open File…", self.library.open_file_dialog, "Ctrl+O")
        self._menu_action(m_file, "Add Library Folder…", self.library.add_folder_dialog, "Ctrl+Shift+O")
        self._menu_action(m_file, "Rescan Library", self.library.refresh, "F5")
        m_file.addSeparator()
        self._menu_action(m_file, "Exit", self.close, "Alt+F4")
        m_cloud = mb.addMenu("&Google Drive")
        self._menu_action(m_cloud, "Browse Google Drive", self.show_google_drive)
        self._menu_action(m_cloud, "Add Google Drive Folder (Drive for desktop)", self.library.add_google_drive_folder)
        m_view = mb.addMenu("&View")
        self._menu_action(m_view, "Library", self.show_library, "Ctrl+L")
        self._menu_action(m_view, "Fullscreen", self.toggle_fullscreen, "F11")
        self._menu_action(m_view, "Search Library", self._focus_search, "Ctrl+F")
        m_appear = m_view.addMenu("Appearance")
        self._appearance_actions = {}
        for mode in THEME_ORDER:
            a = QAction(THEME_LABELS[mode], self)
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, m=mode: self.library.set_theme(m))
            m_appear.addAction(a)
            self._appearance_actions[mode] = a
        self._slideshow_action = QAction("Background Slideshow", self)
        self._slideshow_action.setCheckable(True)
        self._slideshow_action.setChecked(bool(self.store.setting("slideshow")))
        self._slideshow_action.triggered.connect(lambda checked: self._set_slideshow(checked))
        m_view.addAction(self._slideshow_action)
        self._sync_appearance_menu()
        m_help = mb.addMenu("&Help")
        self._menu_action(m_help, "Keyboard Shortcuts", self.show_shortcuts, "F1")
        self._menu_action(m_help, "About", self.show_about)

    def _menu_action(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(lambda *_: slot())
        menu.addAction(a)
        self.addAction(a)
        return a

    # ------------------------------------------------------------------ navigation
    def open_path(self, path: str):
        """Open whatever the user passed on the command line / dropped on the window."""
        path = os.path.abspath(path)
        if os.path.isdir(path) and not is_image_folder(path):
            self.library.add_folder(path)
            return
        if os.path.isfile(path):
            self.store.add_file(path)
            self.library.refresh()
        self.open_book(path)

    def open_book(self, path: str):
        if self.reader.open_book(path):
            self.stack.setCurrentWidget(self.reader)
            self._sync_backdrop_pause()
            self.setWindowTitle(f"{self.reader.source.title} - Comic Reader")
            self.reader.setFocus()

    def show_google_drive(self):
        if self.stack.currentWidget() is self.reader:
            self.show_library()
        self.library.show_google_drive()

    def show_library(self):
        self.reader.close_book()
        if self.isFullScreen():
            self.toggle_fullscreen()
        self.stack.setCurrentWidget(self.library)
        self.library.populate()
        self.library.backdrop.schedule_refresh()
        self._sync_backdrop_pause()
        self.setWindowTitle("Comic Reader")

    def _focus_search(self):
        if self.stack.currentWidget() is self.library:
            self.library.search.setFocus()
            self.library.search.selectAll()

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.menuBar().show()
            self.reader.set_chrome(True)
            self.showMaximized() if self._was_maximized else self.showNormal()
        else:
            self._was_maximized = self.isMaximized()
            self.menuBar().hide()
            if self.stack.currentWidget() is self.reader:
                self.reader.set_chrome(False)
            self.showFullScreen()

    # ------------------------------------------------------------------ dialogs
    def show_shortcuts(self):
        ShortcutsDialog(self).exec()

    def show_about(self):
        QMessageBox.about(self, "About Comic Reader",
                          f"<b>Comic Reader {__version__}</b><br>An Apple-inspired, Cover-modeled comic and manga "
                          "reader for Windows.<br>Formats: CBZ/ZIP, CBR/RAR, CB7/7Z, CBT/TAR, PDF, EPUB (images), "
                          "image folders, and Google Drive.")

    # ------------------------------------------------------------------ drag & drop
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        for url in ev.mimeData().urls():
            p = url.toLocalFile()
            if p:
                self.open_path(p)

    # ------------------------------------------------------------------ geometry / close
    def _restore_geometry(self):
        g = self.store.setting("geometry")
        if g:
            try:
                self.restoreGeometry(QByteArray(base64.b64decode(g)))
            except Exception:
                pass

    def closeEvent(self, ev):
        self.reader.close_book()
        self.library.shutdown()
        if not self.isFullScreen():
            self.store.set_setting("geometry", base64.b64encode(bytes(self.saveGeometry())).decode("ascii"))
        super().closeEvent(ev)
