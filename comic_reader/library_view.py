"""Library screen: Apple iPadOS sidebar on the left, Cover-inspired cover grid on the right."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from . import gdrive_desktop
from .archive import natural_key
from .gdrive_view import GoogleDriveView
from .library import Book, make_thumbnail, scan_root, standalone_book, thumb_file
from .store import Store, book_key
from .backdrop import CoverBackdropWidget
from .theme import THEME_LABELS, current_theme, next_theme
from .shelf_ui import ShelfGrid, ShelfSidebar
from .ui_kit import (ROLE_CARD_META, ROLE_SIDEBAR_COUNT, ROLE_SIDEBAR_DOT, ROLE_SIDEBAR_HEADER,
                     ROLE_SIDEBAR_MUTED, ComicCardDelegate,
                     ContinueReadingStrip, FadeStackedWidget, SidebarDelegate,
                     make_apple_placeholder, make_search_icon)
from .workers import Worker

OPEN_FILTER = ("Comics (*.cbz *.cbr *.cb7 *.cbt *.zip *.rar *.7z *.tar *.pdf *.epub);;"
               "All files (*)")
SPECIAL_SHELVES = [
    ("all", "▦  All Comics"),
    ("continue", "▶  Continue Reading"),
    ("favorites", "★  Favorites"),
    ("unread", "○  Unread"),
    ("read", "✓  Read"),
]
SHELF_TITLES = {
    "all": "All Comics",
    "continue": "Continue Reading",
    "favorites": "Favorites",
    "unread": "Unread",
    "read": "Read",
}
SORTS = [("title", "Title"), ("recent", "Recently read"), ("progress", "Progress"), ("added", "Newest files")]
ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_SHELF = Qt.ItemDataRole.UserRole + 1


class LibraryView(QWidget):
    open_requested = Signal(str)
    theme_toggled = Signal(str)

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self.books: list[Book] = []
        self._items: dict[str, QListWidgetItem] = {}
        self._pending: set[str] = set()
        self._workers: set[Worker] = set()
        self._errors: dict[str, str] = {}
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.placeholder = self._make_placeholder("…")
        self.broken = self._make_placeholder("!")
        self.watcher = QFileSystemWatcher(self)
        self._rescan_timer = QTimer(self)
        self._rescan_timer.setSingleShot(True)
        self._rescan_timer.setInterval(1500)
        self._rescan_timer.timeout.connect(self.refresh)
        self.watcher.directoryChanged.connect(lambda _p: self._rescan_timer.start())
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(1500)
        self._save_timer.timeout.connect(self.store.save)
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _make_placeholder(self, text: str) -> QIcon:
        return QIcon(make_apple_placeholder(text))

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Uncluttered Apple iOS/iPadOS Top Bar
        bar = QWidget()
        bar.setObjectName("topBar")
        top = QHBoxLayout(bar)
        top.setContentsMargins(18, 10, 16, 10)
        top.setSpacing(10)

        self.heading = QLabel("All Comics")
        self.heading.setObjectName("heading")
        top.addWidget(self.heading)

        self.count_label = QLabel("")
        self.count_label.setObjectName("countPill")
        top.addWidget(self.count_label)

        top.addStretch(1)

        self.search = QLineEdit()
        self.search.setObjectName("searchBar")
        self.search.setPlaceholderText("Search library…  (Ctrl+F)")
        self._search_action = self.search.addAction(QIcon(make_search_icon()), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(320)
        self.search.textChanged.connect(lambda _t: self.populate())
        top.addWidget(self.search)

        self.sort_combo = QComboBox()
        for key, label in SORTS:
            self.sort_combo.addItem(label, key)
        self.sort_combo.setToolTip("Sort comics")
        self.sort_combo.setCurrentIndex(max(0, self.sort_combo.findData(self.store.setting("sort"))))
        self.sort_combo.currentIndexChanged.connect(self._sort_changed)
        top.addWidget(self.sort_combo)

        add_btn = QPushButton("+ Add Folder")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self.add_folder_dialog)

        open_btn = QPushButton("Open File")
        open_btn.clicked.connect(self.open_file_dialog)

        self.drive_folder_btn = QPushButton("Drive Folder")
        self.drive_folder_btn.setToolTip("Add the 'My Drive' folder synced by Google Drive for desktop")
        self.drive_folder_btn.clicked.connect(self.add_google_drive_folder)

        refresh_btn = QPushButton("↻")
        refresh_btn.setObjectName("iconBtn")
        refresh_btn.setToolTip("Rescan library (F5)")
        refresh_btn.clicked.connect(self.refresh)

        self.theme_btn = QPushButton(self._theme_icon())
        self.theme_btn.setObjectName("iconBtn")
        self._update_theme_tip()
        self.theme_btn.clicked.connect(self._toggle_theme)

        for b in (add_btn, open_btn, self.drive_folder_btn, refresh_btn, self.theme_btn):
            top.addWidget(b)
        root.addWidget(bar)

        # Main Split: iPadOS Sidebar + Content Canvas
        splitter = QSplitter()
        splitter.setHandleWidth(1)

        sidebar = QWidget()
        sidebar.setObjectName("sidebarPanel")
        sidebar.setMinimumWidth(215)
        sidebar.setMaximumWidth(300)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(0, 6, 0, 0)
        sb_lay.setSpacing(0)

        lib_hdr = QLabel("LIBRARY")
        lib_hdr.setObjectName("sectionHeader")
        sb_lay.addWidget(lib_hdr)

        self.shelves = ShelfSidebar()
        self.shelves.books_dropped.connect(self._books_dropped)
        self.shelves.setObjectName("shelves")
        self.shelves.setMouseTracking(True)
        self.shelves.setItemDelegate(SidebarDelegate(self.shelves))
        self.shelves.currentItemChanged.connect(self._shelf_changed)
        self.shelves.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.shelves.customContextMenuRequested.connect(self._shelf_menu)
        sb_lay.addWidget(self.shelves, 1)
        splitter.addWidget(sidebar)

        # Right Pane: Continue Reading strip + FadeStackedWidget (grid / empty / drive)
        right = QWidget()
        right.setObjectName("rightPane")
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self.continue_strip = ContinueReadingStrip()
        self.continue_strip.open_requested.connect(self.open_requested.emit)
        right_lay.addWidget(self.continue_strip)

        self.stack = FadeStackedWidget()
        self.grid = ShelfGrid()
        self.grid.setObjectName("comicGrid")
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setIconSize(QSize(160, 232))
        self.grid.setGridSize(QSize(ComicCardDelegate.CARD_W, ComicCardDelegate.CARD_H))
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSpacing(4)
        self.grid.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.grid.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._card_delegate = ComicCardDelegate(self.grid)
        self.grid.setItemDelegate(self._card_delegate)
        self.grid.itemActivated.connect(lambda item: self.open_requested.emit(item.data(ROLE_PATH)))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)

        self.empty = QLabel()
        self.empty.setObjectName("empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setTextFormat(Qt.TextFormat.RichText)

        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.empty)
        self.drive = GoogleDriveView(self.store, self.placeholder)
        self.drive.open_requested.connect(self.open_requested.emit)
        self.drive.covers_changed.connect(lambda: self.backdrop.schedule_refresh())
        self.stack.addWidget(self.drive)

        right_lay.addWidget(self.stack, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([235, 1045])
        root.addWidget(splitter, 1)

        # Ambient cover slideshow behind everything (Liquid Glass only)
        self.backdrop = CoverBackdropWidget(self)
        self.backdrop.setGeometry(self.rect())
        self.backdrop.lower()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "backdrop"):
            self.backdrop.setGeometry(self.rect())
            self.backdrop.lower()

    @staticmethod
    def _theme_icon() -> str:
        return {"reading_room": "\u2616", "glass": "\u25d0", "dark": "\u263e", "light": "\u2600"}.get(current_theme(), "\u2616")

    def _update_theme_tip(self):
        cur = current_theme()
        self.theme_btn.setToolTip(f"Appearance: {THEME_LABELS.get(cur, cur)} \u2014 click for {THEME_LABELS[next_theme(cur)]}")

    def _toggle_theme(self):
        self.set_theme(next_theme())

    def set_theme(self, mode: str):
        self.store.set_setting("theme", mode)
        self.store.set_setting("theme_user_set", True)
        self.theme_toggled.emit(mode)

    def refresh_theme(self):
        """Refresh generated icons and delegate paints after a Dark/Light switch."""
        self.placeholder = self._make_placeholder("…")
        self.broken = self._make_placeholder("!")
        self.theme_btn.setText(self._theme_icon())
        self._update_theme_tip()
        glass = current_theme() == "glass"
        self.backdrop.set_active(glass and bool(self.store.setting("slideshow")))
        if hasattr(self, "_search_action"):
            self._search_action.setIcon(QIcon(make_search_icon()))
        self.drive.placeholder = self.placeholder
        self.drive.refresh_theme()
        self.shelves.viewport().update()
        self.grid.viewport().update()
        self.continue_strip.update()

    # ------------------------------------------------------------------ data
    def refresh(self):
        """Rescan every library folder (also triggered automatically when folders change)."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            books, seen = [], set()
            for folder in self.store.folders:
                for b in scan_root(folder):
                    k = book_key(b.path)
                    if k not in seen:
                        seen.add(k)
                        books.append(b)
            for f in self.store.files:
                if book_key(f) not in seen:
                    seen.add(book_key(f))
                    books.append(standalone_book(f))
            self.books = books
            self._update_watcher()
            self._rebuild_shelves()
            self.populate()
        finally:
            QApplication.restoreOverrideCursor()

    def _update_watcher(self):
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        dirs = []
        for folder in self.store.folders:
            for dirpath, dirnames, _files in os.walk(folder):
                dirs.append(dirpath)
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                if len(dirs) > 400:
                    break
        if dirs:
            self.watcher.addPaths(dirs)

    def _shelf_counts(self) -> tuple[dict[str, int], dict[str, int]]:
        special = {"all": len(self.books), "continue": 0, "favorites": 0, "unread": 0, "read": 0}
        by_shelf: dict[str, int] = {}
        for b in self.books:
            info = self.store.book(b.path)
            st = self.store.status(b.path)
            if st == "reading":
                special["continue"] += 1
            elif st == "read":
                special["read"] += 1
            else:
                special["unread"] += 1
            if info.get("favorite"):
                special["favorites"] += 1
            by_shelf[b.shelf] = by_shelf.get(b.shelf, 0) + 1
        return special, by_shelf

    def _rebuild_shelves(self):
        current = self.shelves.currentItem()
        current_key = current.data(ROLE_SHELF) if current else ("special", "all")
        if tuple(current_key)[:1] == ("newshelf",):
            current_key = getattr(self, "_last_sel", ("special", "all"))
        special_counts, shelf_counts = self._shelf_counts()

        self.shelves.blockSignals(True)
        self.shelves.clear()
        restore = None
        for key, label in SPECIAL_SHELVES:
            it = QListWidgetItem(label)
            it.setData(ROLE_SHELF, ("special", key))
            it.setData(ROLE_SIDEBAR_COUNT, special_counts.get(key, 0))
            self.shelves.addItem(it)
            if ("special", key) == tuple(current_key):
                restore = it

        header = QListWidgetItem("MY SHELVES")
        header.setFlags(Qt.ItemFlag.NoItemFlags)
        header.setData(ROLE_SIDEBAR_HEADER, True)
        self.shelves.addItem(header)
        have = {book_key(b.path) for b in self.books}
        for sh in self.store.shelves:
            it = QListWidgetItem(sh["name"])
            it.setData(ROLE_SHELF, ("myshelf", sh["id"]))
            it.setData(ROLE_SIDEBAR_COUNT, sum(1 for k in sh["books"] if k in have))
            it.setData(ROLE_SIDEBAR_DOT, sh["color"])
            it.setToolTip("Drag comics here. Right-click to rename, recolour or delete.")
            self.shelves.addItem(it)
            if tuple(current_key)[:2] == ("myshelf", sh["id"]):
                restore = it
        new = QListWidgetItem("＋  New shelf")
        new.setData(ROLE_SHELF, ("newshelf",))
        new.setData(ROLE_SIDEBAR_MUTED, True)
        self.shelves.addItem(new)

        names = sorted({b.shelf for b in self.books}, key=natural_key)
        if names:
            header = QListWidgetItem("FOLDERS")
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            header.setData(ROLE_SIDEBAR_HEADER, True)
            self.shelves.addItem(header)
        roots = {Path(f).name or f: f for f in self.store.folders}
        for name in names:
            depth = name.count(" / ")
            count = sum(c for s, c in shelf_counts.items() if s == name or s.startswith(name + " / "))
            it = QListWidgetItem("   " * depth + "▸  " + name.rsplit(" / ", 1)[-1])
            it.setToolTip(name)
            it.setData(ROLE_SHELF, ("shelf", name, roots.get(name, "")))
            it.setData(ROLE_SIDEBAR_COUNT, count)
            self.shelves.addItem(it)
            if tuple(current_key)[:2] == ("shelf", name):
                restore = it

        header = QListWidgetItem("CLOUD")
        header.setFlags(Qt.ItemFlag.NoItemFlags)
        header.setData(ROLE_SIDEBAR_HEADER, True)
        self.shelves.addItem(header)
        gd = QListWidgetItem("☁  Google Drive")
        gd.setData(ROLE_SHELF, ("gdrive", ""))
        gd.setToolTip("Browse comics stored in your Google Drive")
        self.shelves.addItem(gd)
        if tuple(current_key)[0] == "gdrive":
            restore = gd
        self.shelves.setCurrentItem(restore or self.shelves.item(0))
        self.shelves.blockSignals(False)

    def _visible_books(self) -> list[Book]:
        cur = self.shelves.currentItem()
        sel = cur.data(ROLE_SHELF) if cur else ("special", "all")
        text = self.search.text().strip().lower()
        out = []
        for b in self.books:
            info = self.store.book(b.path)
            status = self.store.status(b.path)
            if sel[0] == "special":
                key = sel[1]
                if key == "continue" and status != "reading":
                    continue
                if key == "favorites" and not info.get("favorite"):
                    continue
                if key == "unread" and status != "unread":
                    continue
                if key == "read" and status != "read":
                    continue
            elif sel[0] == "myshelf":
                sh = self.store.shelf(sel[1])
                if sh is None or book_key(b.path) not in sh["books"]:
                    continue
            elif not (b.shelf == sel[1] or b.shelf.startswith(sel[1] + " / ")):
                continue
            if text and text not in b.title.lower() and text not in b.shelf.lower():
                continue
            out.append(b)
        sort = self.store.setting("sort")
        if sort == "recent":
            out.sort(key=lambda b: -(self.store.book(b.path).get("last_read") or 0))
        elif sort == "progress":
            def frac(b):
                i = self.store.book(b.path)
                return 1.0 if i.get("read") else (i.get("page", 0) + 1) / max(1, i.get("pages") or 1e9)
            out.sort(key=lambda b: -frac(b))
        elif sort == "added":
            out.sort(key=lambda b: -b.mtime)
        else:
            out.sort(key=lambda b: natural_key(b.title))
        return out

    def _book_meta(self, b: Book, has_cover: bool = True) -> dict:
        info = self.store.book(b.path)
        pages = info.get("pages")
        status = self.store.status(b.path)
        progress = None
        badge_text = None
        badge_kind = "muted"
        if status == "read":
            subtitle = f"Finished · {pages} pages" if pages else "Finished"
            badge_text = "✓"
            badge_kind = "green"
        elif status == "reading":
            pg = info.get("page", 0) + 1
            subtitle = f"Page {pg} of {pages}" if pages else f"Page {pg}"
            if pages and pages > 0:
                progress = min(0.99, max(0.03, pg / pages))
                badge_text = f"{round(pg * 100 / pages)}%"
                badge_kind = "muted"
        else:
            subtitle = f"{pages} pages" if pages else "Unread"
            badge_text = "NEW"
            badge_kind = "accent"
        return {
            "key": book_key(b.path),
            "title": b.title,
            "subtitle": subtitle,
            "progress": progress,
            "status": status,
            "favorite": bool(info.get("favorite")),
            "badge_text": badge_text,
            "badge_kind": badge_kind,
            "hover_label": "Continue" if status == "reading" else "Read",
            "fit_contain": not has_cover,
        }

    def _label(self, b: Book) -> str:
        meta = self._book_meta(b)
        star = "★ " if meta["favorite"] else ""
        return f"{star}{b.title}\n{meta['subtitle']}"

    def _update_continue_strip(self):
        cur = self.shelves.currentItem()
        sel = cur.data(ROLE_SHELF) if cur else ("special", "all")
        if self.showing_drive() or self.search.text().strip() or sel != ("special", "all"):
            self.continue_strip.set_items([])
            return
        in_progress = []
        for b in self.books:
            if self.store.status(b.path) != "reading":
                continue
            info = self.store.book(b.path)
            pg = info.get("page", 0) + 1
            pages = info.get("pages") or 0
            prog = min(0.99, max(0.04, pg / pages)) if pages > 0 else 0.15
            pct = f" · {round(pg * 100 / pages)}%" if pages > 0 else ""
            try:
                tf = thumb_file(b.path)
                thumb_str = str(tf) if tf and tf.exists() else None
            except OSError:
                thumb_str = None
            in_progress.append({
                "path": b.path,
                "title": b.title,
                "subtitle": f"Page {pg} of {pages}{pct}" if pages else f"Page {pg}",
                "progress": prog,
                "thumb": thumb_str,
                "last_read": info.get("last_read") or 0,
            })
        in_progress.sort(key=lambda d: -d["last_read"])
        self.continue_strip.set_items(in_progress[:8])

    def showing_drive(self) -> bool:
        cur = self.shelves.currentItem()
        sel = cur.data(ROLE_SHELF) if cur else None
        return bool(sel) and sel[0] == "gdrive"

    def _shelf_changed(self, *_):
        cur = self.shelves.currentItem()
        data = cur.data(ROLE_SHELF) if cur else None
        if data and data[0] == "newshelf":
            QTimer.singleShot(0, self.new_shelf)
            return
        if data:
            self._last_sel = data
        if self.showing_drive():
            self.continue_strip.set_items([])
            self.heading.setText("Google Drive")
            self.count_label.hide()
            self.stack.setCurrentWidget(self.drive)
            self.drive.activate()
        else:
            self.count_label.show()
            self.populate()

    def show_google_drive(self):
        for i in range(self.shelves.count()):
            data = self.shelves.item(i).data(ROLE_SHELF)
            if data and data[0] == "gdrive":
                self.shelves.setCurrentRow(i)
                return

    def add_google_drive_folder(self):
        """One click: add the Google Drive for desktop 'My Drive' folder to the library."""
        found = gdrive_desktop.find_my_drive()
        if not found:
            if gdrive_desktop.is_installed():
                msg = ("Google Drive for desktop is installed, but its 'My Drive' folder isn't available right now."
                       "\n\nStart Google Drive for desktop from the Start menu, wait until its drive (for example "
                       "G:) appears in File Explorer, then try again.\n\nYou can also browse Google Drive directly: "
                       "choose 'Google Drive' in the left sidebar.")
            else:
                msg = ("Google Drive for desktop doesn't seem to be installed, so there is no synced 'My Drive' "
                       "folder.\n\nYou can browse Google Drive directly instead: choose 'Google Drive' in the "
                       "left sidebar. Or click '+ Add Folder' to pick a folder yourself.")
            QMessageBox.information(self, "Google Drive for desktop", msg)
            return
        folder = found[0]
        if len(found) > 1:
            choice, ok = QInputDialog.getItem(self, "Google Drive for desktop", "Which folder?",
                                              [str(f) for f in found], 0, False)
            if not ok:
                return
            folder = Path(choice)
        added = self.store.add_folder(folder)
        self.refresh()
        QMessageBox.information(self, "Google Drive for desktop",
                                (f"Added {folder} to your library." if added else f"{folder} is already in your library."))

    def populate(self):
        if self.showing_drive():
            self.continue_strip.set_items([])
            self.stack.setCurrentWidget(self.drive)
            return

        cur = self.shelves.currentItem()
        sel = cur.data(ROLE_SHELF) if cur else ("special", "all")
        if sel[0] == "special":
            self.heading.setText(SHELF_TITLES.get(sel[1], "Library"))
        elif sel[0] == "myshelf":
            sh = self.store.shelf(sel[1])
            self.heading.setText(sh["name"] if sh else "Shelf")
        else:
            self.heading.setText(sel[1].rsplit(" / ", 1)[-1])
        on_shelf = sel[0] in ("myshelf", "shelf")
        self.grid.set_shelf_mode(on_shelf, self._card_delegate, ComicCardDelegate.CARD_W, ComicCardDelegate.CARD_H)

        self._update_continue_strip()
        books = self._visible_books()
        self.grid.clear()
        self._items.clear()
        for b in books:
            item = QListWidgetItem(self._label(b))
            item.setData(ROLE_PATH, b.path)
            item.setToolTip(b.path + (f"\n\n{self._errors[b.path]}" if b.path in self._errors else ""))
            try:
                tf = thumb_file(b.path)
            except OSError:
                tf = None
            has_cover = tf is not None and tf.exists()
            if has_cover:
                item.setIcon(QIcon(str(tf)))
            elif b.path in self._errors:
                item.setIcon(self.broken)
            else:
                item.setIcon(self.placeholder)
                self._queue_thumb(b.path)
            item.setData(ROLE_CARD_META, self._book_meta(b, has_cover=has_cover))
            self.grid.addItem(item)
            self._items[book_key(b.path)] = item

        if on_shelf and books:
            self._card_delegate.stagger_in([book_key(b.path) for b in books])
        self.count_label.show()
        self.count_label.setText(f"{len(books)} of {len(self.books)}" if len(books) != len(self.books)
                                 else f"{len(books)} comic" + ("" if len(books) == 1 else "s"))
        if books:
            self.stack.setCurrentWidget(self.grid)
        else:
            if sel[0] == "myshelf":
                self.empty.setText(
                    "<div style='font-size:20px; font-weight:700; margin-bottom:10px;'>This shelf is empty</div>"
                    "<div style='font-size:13px; line-height:1.5;'>Drag a comic from <b>All Comics</b> onto this shelf "
                    "in the sidebar,<br>or right-click a comic and choose <b>Add to shelf</b>.</div>"
                )
            elif not self.store.folders and not self.store.files:
                self.empty.setText(
                    "<div style='font-size:20px; font-weight:700; margin-bottom:10px;'>Your library is empty</div>"
                    "<div style='font-size:13px; line-height:1.5;'>Click <b>+ Add Folder</b> to add the folder holding "
                    "your comics (CBZ, CBR, CB7, CBT, PDF, EPUB or image folders),<br>"
                    "drag files onto this window, or browse <b>Google Drive</b> in the sidebar.</div>"
                )
            else:
                self.empty.setText(
                    "<div style='font-size:18px; font-weight:600; margin-bottom:6px;'>No comics found</div>"
                    "<div style='font-size:13px;'>Try a different shelf or clear your search filter.</div>"
                )
            self.stack.setCurrentWidget(self.empty)

    def refresh_book(self, path: str):
        """Update one item's caption & progress (called by the reader after saving progress)."""
        item = self._items.get(book_key(path))
        if item is not None:
            for b in self.books:
                if book_key(b.path) == book_key(path):
                    item.setText(self._label(b))
                    meta = item.data(ROLE_CARD_META) or {}
                    item.setData(ROLE_CARD_META, self._book_meta(b, has_cover=not meta.get("fit_contain", False)))
                    break
        self._rebuild_shelves()
        self._update_continue_strip()

    # ------------------------------------------------------------------ thumbnails
    def _queue_thumb(self, path: str):
        if path in self._pending:
            return
        self._pending.add(path)
        w = Worker(make_thumbnail, path)
        w.signals.result.connect(self._on_thumb)
        w.signals.error.connect(self._on_thumb_error)
        self._workers.add(w)
        w.signals.result.connect(lambda _r, w=w: self._workers.discard(w))
        w.signals.error.connect(lambda _e, w=w: self._workers.discard(w))
        self.pool.start(w)

    def _on_thumb(self, res):
        path, tf, count = res
        self._pending.discard(path)
        if count:
            self.store.set_page_count(path, count, save=False)
            self._save_timer.start()
        k = book_key(path)
        item = self._items.get(k)
        if item is not None and tf is not None:
            item.setIcon(QIcon(str(tf)))
            for b in self.books:
                if book_key(b.path) == k:
                    item.setData(ROLE_CARD_META, self._book_meta(b, has_cover=True))
                    item.setText(self._label(b))
                    break
            self._card_delegate.trigger_fade_in(k)
            self.backdrop.schedule_refresh()

    def _on_thumb_error(self, err):
        args, msg = err
        path = args[0]
        self._pending.discard(path)
        self._errors[path] = msg
        item = self._items.get(book_key(path))
        if item is not None:
            item.setIcon(self.broken)
            item.setToolTip(f"{path}\n\nCannot open: {msg}")

    def pending_thumbnails(self) -> int:
        return len(self._pending)

    # ------------------------------------------------------------------ actions
    def _sort_changed(self):
        self.store.set_setting("sort", self.sort_combo.currentData())
        self.populate()

    def add_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder with comics")
        if folder:
            self.add_folder(folder)

    def add_folder(self, folder: str):
        self.store.add_folder(folder)
        self.refresh()

    def open_file_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open comic", "", OPEN_FILTER)
        if path:
            self.store.add_file(path)
            self.refresh()
            self.open_requested.emit(path)

    def _selected_paths(self) -> list[str]:
        return [it.data(ROLE_PATH) for it in self.grid.selectedItems()]

    def _grid_menu(self, pos):
        item = self.grid.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.grid.clearSelection()
            item.setSelected(True)
        paths = self._selected_paths()
        menu = QMenu(self)
        a_open = menu.addAction("Open")
        a_fav = menu.addAction("Toggle Favorite")
        a_read = menu.addAction("Mark as Read")
        a_unread = menu.addAction("Mark as Unread")
        menu.addSeparator()
        shelf_actions: dict = {}
        sub = menu.addMenu("Add to shelf")
        for sh in self.store.shelves:
            shelf_actions[sub.addAction(sh["name"])] = sh["id"]
        if self.store.shelves:
            sub.addSeparator()
        a_new_shelf = sub.addAction("New shelf…")
        a_unshelve = None
        cur = self.shelves.currentItem()
        cur_data = cur.data(ROLE_SHELF) if cur else None
        if cur_data and cur_data[0] == "myshelf":
            a_unshelve = menu.addAction("Remove from this shelf")
        menu.addSeparator()
        a_show = menu.addAction("Show in File Explorer")
        chosen = menu.exec(self.grid.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen in shelf_actions:
            self._add_to_shelf(shelf_actions[chosen], paths)
            return
        if chosen == a_new_shelf:
            sh = self.new_shelf(select=False)
            if sh:
                self._add_to_shelf(sh["id"], paths)
            return
        if a_unshelve is not None and chosen == a_unshelve:
            for p in paths:
                self.store.remove_from_shelf(cur_data[1], p)
            self._rebuild_shelves()
            self.populate()
            return
        if chosen == a_open:
            self.open_requested.emit(paths[0])
            return
        for p in paths:
            if chosen == a_fav:
                self.store.toggle_favorite(p)
            elif chosen == a_read:
                self.store.set_read(p, True)
            elif chosen == a_unread:
                self.store.set_read(p, False)
            elif chosen == a_show:
                self._show_in_explorer(p)
                break
        self._rebuild_shelves()
        self.populate()

    @staticmethod
    def _show_in_explorer(path: str):
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])

    def _shelf_menu(self, pos):
        item = self.shelves.itemAt(pos)
        data = item.data(ROLE_SHELF) if item else None
        if data and data[0] == "myshelf":
            self._my_shelf_menu(data[1], self.shelves.viewport().mapToGlobal(pos))
            return
        if not data or data[0] != "shelf" or not data[2]:
            return
        menu = QMenu(self)
        a_remove = menu.addAction("Remove this folder from the library (files are not deleted)")
        if menu.exec(self.shelves.viewport().mapToGlobal(pos)) == a_remove:
            self.store.remove_folder(data[2])
            self.refresh()

    # ------------------------------------------------------------------ my shelves
    def new_shelf(self, select: bool = True):
        name, ok = QInputDialog.getText(self, "New shelf", "Shelf name (for example DC or Marvel):")
        if not ok or not name.strip():
            self._rebuild_shelves()
            self.populate()
            return None
        sh = self.store.create_shelf(name)
        self._rebuild_shelves()
        if select:
            self._select_shelf(sh["id"])
        return sh

    def _select_shelf(self, shelf_id: str):
        for i in range(self.shelves.count()):
            data = self.shelves.item(i).data(ROLE_SHELF)
            if data and data[0] == "myshelf" and data[1] == shelf_id:
                self.shelves.setCurrentRow(i)
                return

    def _add_to_shelf(self, shelf_id: str, paths: list[str]):
        added = sum(1 for p in paths if self.store.add_to_shelf(shelf_id, p))
        self._rebuild_shelves()
        self.populate()
        sh = self.store.shelf(shelf_id)
        if sh and added:
            self.heading_hint(f"Added {added} to {sh['name']}")

    def heading_hint(self, text: str):
        """Brief confirmation next to the count pill."""
        old = self.count_label.text()
        self.count_label.setText(text)
        QTimer.singleShot(1800, lambda: self.count_label.setText(old))

    def _books_dropped(self, shelf_id: str, paths: list):
        self._add_to_shelf(shelf_id, paths)

    def _my_shelf_menu(self, shelf_id: str, global_pos):
        sh = self.store.shelf(shelf_id)
        if sh is None:
            return
        menu = QMenu(self)
        a_rename = menu.addAction("Rename…")
        colors = menu.addMenu("Colour")
        color_actions = {colors.addAction(c): c for c in self.store.SHELF_COLORS}
        for act, c in color_actions.items():
            pm = QPixmap(14, 14)
            pm.fill(QColor(c))
            act.setIcon(QIcon(pm))
            act.setText(" ")
        menu.addSeparator()
        a_delete = menu.addAction("Delete shelf (comics are not deleted)")
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen == a_rename:
            name, ok = QInputDialog.getText(self, "Rename shelf", "Name:", text=sh["name"])
            if ok:
                self.store.rename_shelf(shelf_id, name)
        elif chosen in color_actions:
            self.store.set_shelf_color(shelf_id, color_actions[chosen])
        elif chosen == a_delete:
            if QMessageBox.question(self, "Delete shelf", f"Delete the shelf '{sh['name']}'?\nThe comics stay in your library.") \
                    == QMessageBox.StandardButton.Yes:
                self.store.delete_shelf(shelf_id)
        self._rebuild_shelves()
        self.populate()

    def shutdown(self):
        self.drive.shutdown()
        self.pool.clear()
        self.pool.waitForDone(3000)
