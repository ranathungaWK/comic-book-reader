"""The reading view: Apple Books + Cover full-bleed canvas with floating translucent glass HUDs.

Navigation, fit modes, zoom, manga (right-to-left) mode, page thumbnails, bookmarks and
reading-progress saving all live here. Keyboard shortcuts are QActions so they work no
matter which child widget has focus.
"""
from __future__ import annotations

import bisect
import time
from collections import OrderedDict

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPropertyAnimation, QRectF, QRunnable,
                            QSize, Qt, QThreadPool, QTimer, Signal)
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QColorDialog, QComboBox, QDialog,
                               QGraphicsOpacityEffect, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QStyle, QToolBar, QVBoxLayout, QWidget)

from .archive import open_source
from .imaging import decode_image
from .store import Store

VIEW_MODES = [("single", "Single"), ("double", "Double"), ("continuous", "Scroll")]
FIT_MODES = [("page", "Fit page"), ("width", "Fit width"), ("height", "Fit height"), ("original", "Original")]
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.25, 6.0, 1.2
NIGHT_OVERLAY = QColor(0, 0, 0, 115)


class PageCache:
    """Least-recently-used cache of decoded pages."""

    def __init__(self, capacity: int = 24):
        self.capacity = capacity
        self._items: OrderedDict[int, QImage] = OrderedDict()

    def get(self, key):
        img = self._items.get(key)
        if img is not None:
            self._items.move_to_end(key)
        return img

    def put(self, key, img):
        self._items[key] = img
        self._items.move_to_end(key)
        while len(self._items) > self.capacity:
            self._items.popitem(last=False)

    def clear(self):
        self._items.clear()


class _ThumbSignals(QObject):
    ready = Signal(str, int, QImage)


class PageThumbJob(QRunnable):
    """Builds the page-thumbnail strip on a pool thread (uses its own archive handle)."""

    def __init__(self, path: str, count: int, height: int = 120):
        super().__init__()
        self.path, self.count, self.height = path, count, height
        self.cancelled = False
        self.signals = _ThumbSignals()
        self.setAutoDelete(False)

    def run(self):
        try:
            src = open_source(self.path)
        except Exception:
            return
        try:
            for i in range(self.count):
                if self.cancelled:
                    return
                try:
                    img = decode_image(src.read_thumbnail_bytes(i))
                except Exception:
                    continue
                if img.isNull():
                    continue
                img = img.scaledToHeight(self.height, Qt.TransformationMode.SmoothTransformation)
                try:
                    self.signals.ready.emit(self.path, i, img)
                except RuntimeError:
                    return
        finally:
            src.close()


class BookmarksDialog(QDialog):
    """Lists a book's bookmarks; lets the user jump to or delete one."""

    def __init__(self, store: Store, path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bookmarks")
        self.resize(400, 380)
        self.store, self.path = store, path
        self.selected_page = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        hdr = QLabel("Bookmarks")
        hdr.setObjectName("stripHeading")
        lay.addWidget(hdr)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda *_: self._go())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        go, delete, close = QPushButton("Go to Page"), QPushButton("Delete"), QPushButton("Close")
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        delete.clicked.connect(self._delete)
        close.clicked.connect(self.reject)
        row.addWidget(go)
        row.addWidget(delete)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self._fill()

    def _fill(self):
        self.list.clear()
        marks = self.store.bookmarks(self.path)
        for m in marks:
            self.list.addItem(f"★  {m['name']}   ·   Page {m['page'] + 1}")
        if not marks:
            self.list.addItem("No bookmarks yet. Press Ctrl+B while reading to add one.")
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        else:
            self.list.setCurrentRow(0)

    def _go(self):
        marks = self.store.bookmarks(self.path)
        row = self.list.currentRow()
        if 0 <= row < len(marks):
            self.selected_page = marks[row]["page"]
            self.accept()

    def _delete(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.store.bookmarks(self.path)):
            self.store.remove_bookmark(self.path, row)
            self._fill()


class ReaderView(QWidget):
    back_requested = Signal()
    fullscreen_requested = Signal()
    book_changed = Signal(str)        # emitted after progress is saved

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self.source = None
        self.book_path: str | None = None
        self.index = 0
        self.manga = False
        self.cache = PageCache(24)
        self.sizes: dict[int, tuple[int, int]] = {}
        self._spreads: list[list[int]] | None = None
        self._canvas_kind = None          # "spread" | "continuous"
        self.page_label: QLabel | None = None
        self._labels: list[QLabel] = []
        self._offsets: list[int] = []
        self._total_height = 0
        self._loaded: set[int] = set()
        self._restoring = False
        self._chrome_hidden = False
        self._hud_faded_out = False
        self._thumb_job: PageThumbJob | None = None
        self._drag_start = None
        self._drag_scroll = (0, 0)
        self._dragged = False
        self._last_turn = 0.0
        self.thumb_pool = QThreadPool(self)
        self.thumb_pool.setMaxThreadCount(1)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save_progress)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(60)
        self._resize_timer.timeout.connect(self._on_resized)

        # Smooth auto-hide timer for floating glass HUDs
        self._hud_timer = QTimer(self)
        self._hud_timer.setSingleShot(True)
        self._hud_timer.setInterval(3500)
        self._hud_timer.timeout.connect(self._auto_hide_hud)

        self._build_ui()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ================================================================== UI
    def _act(self, text, slot, keys=(), tip=None, checkable=False, toolbar=True):
        a = QAction(text, self)
        a.setShortcuts([QKeySequence(k) for k in keys])
        a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        a.setCheckable(checkable)
        a.triggered.connect(lambda *_: slot())
        a.setToolTip(f"{tip or text}" + (f"  ({', '.join(keys)})" if keys else ""))
        self.addAction(a)
        if toolbar:
            self.toolbar.addAction(a)
        return a

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Full-bleed dark reading canvas
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setMouseTracking(True)
        self.scroll.viewport().setMouseTracking(True)
        self.scroll.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)
        lay.addWidget(self.scroll, 1)

        # Polished bottom thumbnail strip
        self.thumbs = QListWidget()
        self.thumbs.setObjectName("readerThumbs")
        self.thumbs.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumbs.setFlow(QListWidget.Flow.LeftToRight)
        self.thumbs.setWrapping(False)
        self.thumbs.setMovement(QListWidget.Movement.Static)
        self.thumbs.setIconSize(QSize(80, 120))
        self.thumbs.setGridSize(QSize(96, 150))
        self.thumbs.setFixedHeight(170)
        self.thumbs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.thumbs.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.thumbs.itemClicked.connect(lambda item: self.go_to(self.thumbs.row(item)))
        self.thumbs.hide()
        lay.addWidget(self.thumbs)

        # Floating translucent glass Top HUD (parented to self so it overlays the canvas)
        self.toolbar = QToolBar(self)
        self.toolbar.setObjectName("readerHud")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.installEventFilter(self)

        self._act("‹ Library", self._escape_or_back, ["Esc"], "Back to library / leave fullscreen")
        self.title_label = QLabel()
        self.title_label.setStyleSheet("font-weight: 600; font-size: 13px; padding: 0 10px;")
        self.title_label.setMaximumWidth(260)
        self.toolbar.addWidget(self.title_label)

        spacer = QWidget()
        spacer.setStyleSheet("background: transparent;")
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.toolbar.addWidget(spacer)

        self.mode_combo = QComboBox()
        for key, label in VIEW_MODES:
            self.mode_combo.addItem(label, key)
        self.mode_combo.setToolTip("Page layout  (1 single, 2 double, 3 continuous)")
        self.mode_combo.currentIndexChanged.connect(lambda _: self.set_view_mode(self.mode_combo.currentData()))
        self.toolbar.addWidget(self.mode_combo)

        self.fit_combo = QComboBox()
        for key, label in FIT_MODES:
            self.fit_combo.addItem(label, key)
        self.fit_combo.setToolTip("Fit  (P page, W width, H height, O original)")
        self.fit_combo.currentIndexChanged.connect(lambda _: self.set_fit(self.fit_combo.currentData()))
        self.toolbar.addWidget(self.fit_combo)

        self._act("−", self.zoom_out, ["-", "Ctrl+-"], "Zoom out")
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(42)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_label.setStyleSheet("font-size: 12px; color: #D4D4D8;")
        self.toolbar.addWidget(self.zoom_label)
        self._act("+", self.zoom_in, ["+", "=", "Ctrl++", "Ctrl+="], "Zoom in")
        self.toolbar.addSeparator()

        self.manga_act = self._act("RTL", self.toggle_manga, ["M"], "Right-to-left (manga) mode", True)
        self.crop_act = self._act("Crop", self.toggle_crop, ["C"], "Crop page borders", True)
        self.night_act = self._act("Night", self.toggle_night, ["N"], "Night mode (dim pages)", True)
        self._act("Bg", self.choose_background, [], "Page background colour")
        self.toolbar.addSeparator()
        self.thumbs_act = self._act("Pages", self.toggle_thumbnails, ["T"], "Page thumbnails strip", True)
        self._act("★", self.add_bookmark, ["Ctrl+B", "Ctrl+D"], "Bookmark this page")
        self._act("Bookmarks", self.show_bookmarks, ["B"], "Show bookmarks")
        self._act("⛶", self.fullscreen_requested.emit, ["F"], "Fullscreen")

        # Floating translucent glass Bottom Scrubber Pill
        self.bottom_hud = QWidget(self)
        self.bottom_hud.setObjectName("readerBottomHud")
        self.bottom_hud.installEventFilter(self)
        bh = QHBoxLayout(self.bottom_hud)
        bh.setContentsMargins(12, 6, 12, 6)
        bh.setSpacing(8)

        prev_btn = QPushButton("‹")
        prev_btn.setToolTip("Previous page")
        prev_btn.clicked.connect(self.go_left)
        bh.addWidget(prev_btn)

        self.page_slider = QSlider(Qt.Orientation.Horizontal)
        self.page_slider.setObjectName("readerSlider")
        self.page_slider.setMinimum(0)
        self.page_slider.setMaximum(0)
        self.page_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.page_slider.sliderMoved.connect(self.go_to)
        self.page_slider.valueChanged.connect(self._on_slider_changed)
        bh.addWidget(self.page_slider, 1)

        self.page_info = QLabel("")
        self.page_info.setMinimumWidth(68)
        self.page_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bh.addWidget(self.page_info)

        next_btn = QPushButton("›")
        next_btn.setToolTip("Next page")
        next_btn.clicked.connect(self.go_right)
        bh.addWidget(next_btn)

        goto_btn = QPushButton("Go…")
        goto_btn.setToolTip("Go to page (G)")
        goto_btn.clicked.connect(self.goto_dialog)
        bh.addWidget(goto_btn)

        # Opacity effects & animations for smooth HUD auto-hide
        self._top_fx = QGraphicsOpacityEffect(self.toolbar)
        self._top_fx.setOpacity(1.0)
        self.toolbar.setGraphicsEffect(self._top_fx)
        self._top_anim = QPropertyAnimation(self._top_fx, b"opacity", self)
        self._top_anim.setDuration(180)
        self._top_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._bot_fx = QGraphicsOpacityEffect(self.bottom_hud)
        self._bot_fx.setOpacity(1.0)
        self.bottom_hud.setGraphicsEffect(self._bot_fx)
        self._bot_anim = QPropertyAnimation(self._bot_fx, b"opacity", self)
        self._bot_anim.setDuration(180)
        self._bot_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._bot_anim.finished.connect(self._on_hud_anim_done)

        # Shortcuts without toolbar buttons
        hidden = [
            (self.first_page, ["Home"]), (self.last_page, ["End"]),
            (self.go_left, ["Left"]), (self.go_right, ["Right"]),
            (self.goto_dialog, ["G", "Ctrl+G"]),
            (self.smart_forward, ["Space"]), (self.smart_backward, ["Shift+Space"]),
            (self.next_page, ["PgDown", "]"]), (self.prev_page, ["PgUp", "Backspace", "["]),
            (lambda: self.scroll_by(120), ["Down"]), (lambda: self.scroll_by(-120), ["Up"]),
            (lambda: self.set_view_mode("single"), ["1"]), (lambda: self.set_view_mode("double"), ["2"]),
            (lambda: self.set_view_mode("continuous"), ["3"]),
            (lambda: self.set_fit("page"), ["P"]), (lambda: self.set_fit("width"), ["W"]),
            (lambda: self.set_fit("height"), ["H"]), (lambda: self.set_fit("original"), ["O"]),
            (self.zoom_reset, ["0", "Ctrl+0"]), (self.toggle_chrome, ["Tab"]),
        ]
        for slot, keys in hidden:
            self._act("", slot, keys, toolbar=False)

        self._apply_background()
        self._layout_hud()

    def _layout_hud(self):
        """Position the floating translucent top bar and bottom scrubber pill."""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        margin_x = 18
        top_w = max(320, w - margin_x * 2)
        self.toolbar.setGeometry(margin_x, 12, top_w, 44)
        self.toolbar.raise_()

        bot_w = min(560, max(300, w - 48))
        bot_h = 42
        thumbs_h = self.thumbs.height() if self.thumbs.isVisible() else 0
        bot_y = max(68, h - thumbs_h - bot_h - 16)
        self.bottom_hud.setGeometry((w - bot_w) // 2, bot_y, bot_w, bot_h)
        self.bottom_hud.raise_()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._layout_hud()

    def _on_slider_changed(self, value: int):
        if self.page_slider.isSliderDown():
            return
        if self.source and value != self.index:
            self.go_to(value)

    def _animate_hud(self, show: bool):
        self._top_anim.stop()
        self._bot_anim.stop()
        if show:
            self._hud_faded_out = False
            self.toolbar.show()
            self.bottom_hud.show()
            self._layout_hud()
            self._top_anim.setStartValue(self._top_fx.opacity())
            self._top_anim.setEndValue(1.0)
            self._bot_anim.setStartValue(self._bot_fx.opacity())
            self._bot_anim.setEndValue(1.0)
            self._top_anim.start()
            self._bot_anim.start()
        else:
            self._hud_faded_out = True
            self._top_anim.setStartValue(self._top_fx.opacity())
            self._top_anim.setEndValue(0.0)
            self._bot_anim.setStartValue(self._bot_fx.opacity())
            self._bot_anim.setEndValue(0.0)
            self._top_anim.start()
            self._bot_anim.start()

    def _on_hud_anim_done(self):
        if self._hud_faded_out and not self._chrome_hidden:
            self.toolbar.hide()
            self.bottom_hud.hide()

    def _poke_hud(self):
        if self._chrome_hidden:
            return
        if self._hud_faded_out or self.toolbar.isHidden():
            self._animate_hud(True)
        self._hud_timer.start()

    def _auto_hide_hud(self):
        if self._chrome_hidden or not self.source or not self.isVisible():
            return
        if self.toolbar.underMouse() or self.bottom_hud.underMouse():
            self._hud_timer.start()
            return
        self._animate_hud(False)

    # ================================================================== settings helpers
    def mode(self) -> str:
        return self.store.setting("view_mode")

    def fit(self) -> str:
        return self.store.setting("fit")

    def zoom(self) -> float:
        return float(self.store.setting("zoom") or 1.0)

    def _sync_controls(self):
        for combo, value in ((self.mode_combo, self.mode()), (self.fit_combo, self.fit())):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.blockSignals(False)
        self.manga_act.setChecked(self.manga)
        self.crop_act.setChecked(bool(self.store.setting("crop")))
        self.night_act.setChecked(bool(self.store.setting("night")))
        self.thumbs_act.setChecked(bool(self.store.setting("show_thumbs")))
        self.zoom_label.setText(f"{round(self.zoom() * 100)}%")

    def _apply_background(self):
        bg = self.store.setting("background") or "#0A0A0C"
        self.scroll.viewport().setStyleSheet(f"background-color: {bg};")

    # ================================================================== open / close
    def open_book(self, path) -> bool:
        self.close_book()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            src = open_source(path)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot open comic", str(exc))
            return False
        self.source = src
        self.book_path = str(path)
        n = src.page_count
        info = self.store.book(path)
        page = int(info.get("page", 0))
        if info.get("read") and page >= n - 1:
            page = 0
        self.index = max(0, min(page, n - 1))
        self.manga = bool(info.get("manga", self.store.setting("manga")))
        self.store.set_page_count(path, n)
        self.title_label.setText(src.title)
        self.title_label.setToolTip(str(path))
        self.page_slider.blockSignals(True)
        self.page_slider.setRange(0, max(0, n - 1))
        self.page_slider.setValue(self.index)
        self.page_slider.blockSignals(False)
        self._sync_controls()
        if not self._chrome_hidden:
            self._hud_faded_out = False
            self._top_fx.setOpacity(1.0)
            self._bot_fx.setOpacity(1.0)
            self.toolbar.show()
            self.bottom_hud.show()
            self._layout_hud()
            self._hud_timer.start()
        try:
            self._canvas_kind = None
            self.render(scroll_to="start")
        finally:
            QApplication.restoreOverrideCursor()
        if self.store.setting("show_thumbs"):
            self._show_thumbs(True)
        self.setFocus()
        return True

    def close_book(self):
        if self.source is None:
            return
        self._hud_timer.stop()
        self._save_timer.stop()
        self._save_progress()
        self._cancel_thumbs()
        try:
            self.source.close()
        except Exception:
            pass
        self.source = None
        self.book_path = None
        self.cache.clear()
        self.sizes.clear()
        self._spreads = None
        self.thumbs.clear()

    # ================================================================== page data
    def page_count(self) -> int:
        return self.source.page_count if self.source else 0

    def page_image(self, i: int) -> QImage:
        img = self.cache.get(i)
        if img is None:
            crop = bool(self.store.setting("crop"))
            try:
                img = decode_image(self.source.read_page(i), crop=crop)
            except Exception:
                img = QImage()
            self.cache.put(i, img)
            if not img.isNull() and not crop:
                self.sizes.setdefault(i, (img.width(), img.height()))
        return img

    def _ensure_sizes(self):
        missing = [i for i in range(self.page_count()) if i not in self.sizes]
        if not missing:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for i in missing:
                size = None
                try:
                    size = self.source.page_size(i)
                except Exception:
                    pass
                self.sizes[i] = tuple(size) if size else (1000, 1500)
        finally:
            QApplication.restoreOverrideCursor()

    def _is_wide(self, i: int) -> bool:
        w, h = self.sizes.get(i, (1, 1.5))
        return w > h * 1.05

    def spreads(self) -> list[list[int]]:
        if self._spreads is None:
            self._ensure_sizes()
            n, out, i = self.page_count(), [], 0
            cover_single = bool(self.store.setting("cover_single"))
            while i < n:
                if (i == 0 and cover_single) or i == n - 1 or self._is_wide(i) or self._is_wide(i + 1):
                    out.append([i])
                    i += 1
                else:
                    out.append([i, i + 1])
                    i += 2
            self._spreads = out
        return self._spreads

    def current_spread(self) -> list[int]:
        if self.mode() != "double" or not self.source:
            return [self.index]
        for s in self.spreads():
            if self.index in s:
                return s
        return [self.index]

    # ================================================================== rendering
    def _available_size(self, fit: str):
        cr = self.scroll.contentsRect()
        w, h = cr.width(), cr.height()
        ext = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        if fit == "width" or self._canvas_kind == "continuous":
            w -= ext
        elif fit == "height":
            h -= ext
        return max(50, w - 4), max(50, h - 4)

    def _scale_for(self, w: float, h: float, aw: int, ah: int, fit: str) -> float:
        if fit == "width":
            s = aw / w
        elif fit == "height":
            s = ah / h
        elif fit == "original":
            s = 1.0
        else:
            s = min(aw / w, ah / h)
        return s * self.zoom()

    def _install_canvas(self):
        kind = "continuous" if self.mode() == "continuous" else "spread"
        if kind == self._canvas_kind:
            return
        self._canvas_kind = kind
        self._labels, self._offsets, self._loaded = [], [], set()
        if kind == "spread":
            self.page_label = QLabel()
            self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.page_label.setStyleSheet("background: transparent;")
            self.scroll.setWidget(self.page_label)
        else:
            self.page_label = None
            self._ensure_sizes()
            container = QWidget()
            container.setStyleSheet("background: transparent;")
            vl = QVBoxLayout(container)
            vl.setContentsMargins(0, 0, 0, 0)
            vl.setSpacing(int(self.store.setting("page_gap")))
            for _ in range(self.page_count()):
                lbl = QLabel()
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl.setStyleSheet("background: transparent;")
                vl.addWidget(lbl, 0, Qt.AlignmentFlag.AlignHCenter)
                self._labels.append(lbl)
            vl.addStretch(1)
            self.scroll.setWidget(container)

    def render(self, scroll_to: str | None = None):
        if not self.source:
            return
        self._install_canvas()
        if self._canvas_kind == "spread":
            self._render_spread(scroll_to)
        else:
            self._layout_continuous()
        self._update_status()
        self._layout_hud()

    def _finish_pixmap(self, img: QImage, w: int, h: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        scaled = img.scaled(QSize(max(1, int(w * dpr)), max(1, int(h * dpr))), Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        pix = QPixmap.fromImage(scaled)
        if self.store.setting("night"):
            p = QPainter(pix)
            p.fillRect(pix.rect(), NIGHT_OVERLAY)
            p.end()
        pix.setDevicePixelRatio(dpr)
        return pix

    def _render_spread(self, scroll_to):
        indices = self.current_spread()
        good = [(i, im) for i, im in ((i, self.page_image(i)) for i in indices) if not im.isNull()]
        if not good:
            self.page_label.setPixmap(QPixmap())
            self.page_label.setText(f"Could not load page {indices[0] + 1}")
            self.page_label.setMinimumSize(0, 0)
            return
        if self.manga and len(good) == 2:
            good.reverse()
        h0 = max(im.height() for _, im in good)
        widths = [im.width() * h0 / im.height() for _, im in good]
        total_w = sum(widths)
        aw, ah = self._available_size(self.fit())
        s = self._scale_for(total_w, h0, aw, ah, self.fit())
        pw, ph = max(1, int(total_w * s)), max(1, int(h0 * s))
        dpr = self.devicePixelRatioF()
        canvas = QPixmap(int(pw * dpr), int(ph * dpr))
        canvas.fill(QColor(self.store.setting("background") or "#0A0A0C"))
        painter = QPainter(canvas)
        x = 0
        for (_, im), w in zip(good, widths):
            tw, th = max(1, int(round(w * s * dpr))), max(1, int(ph * dpr))
            scaled = im.scaled(QSize(tw, th), Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            painter.drawImage(QRectF(x, 0, tw, th), scaled)
            x += tw
        if self.store.setting("night"):
            painter.fillRect(canvas.rect(), NIGHT_OVERLAY)
        painter.end()
        canvas.setDevicePixelRatio(dpr)
        self.page_label.setText("")
        self.page_label.setPixmap(canvas)
        self.page_label.setMinimumSize(pw, ph)
        if scroll_to:
            QTimer.singleShot(0, lambda: self._scroll_edges(scroll_to))
        QTimer.singleShot(30, self._prefetch)

    def _scroll_edges(self, where: str):
        v, h = self.scroll.verticalScrollBar(), self.scroll.horizontalScrollBar()
        v.setValue(v.minimum() if where == "start" else v.maximum())
        h.setValue(h.maximum() if self.manga else h.minimum())

    def _prefetch(self):
        if not self.source or self._canvas_kind != "spread":
            return
        last = self.current_spread()[-1]
        for j in range(last + 1, min(self.page_count(), last + 3)):
            self.page_image(j)

    # ---------------------------------------------------------------- continuous mode
    def _layout_continuous(self):
        aw, ah = self._available_size(self.fit())
        gap = int(self.store.setting("page_gap"))
        y = 0
        self._offsets = []
        for i, lbl in enumerate(self._labels):
            w, h = self.sizes.get(i, (1000, 1500))
            s = self._scale_for(w, h, aw, ah, self.fit())
            tw, th = max(1, int(w * s)), max(1, int(h * s))
            lbl.setFixedSize(tw, th)
            self._offsets.append(y)
            y += th + gap
        self._total_height = y
        for i in self._loaded:
            self._labels[i].clear()
        self._loaded.clear()
        self._scroll_to_page(self.index)

    def _scroll_to_page(self, i: int, attempts: int = 15):
        if not self._offsets:
            return
        self._restoring = True
        for _ in range(3):
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        sb = self.scroll.verticalScrollBar()
        target = self._offsets[i]
        sb.setValue(target)
        expected_max = max(0, self._total_height - self.scroll.viewport().height() - 50)
        if sb.value() == target or sb.maximum() >= min(target, expected_max) or attempts <= 0:
            self._restoring = False
            self._load_visible()
            self._update_status()
        else:
            QTimer.singleShot(25, lambda: self._scroll_to_page(i, attempts - 1))

    def _visible_range(self):
        sb = self.scroll.verticalScrollBar()
        top, vh = sb.value(), self.scroll.viewport().height()
        first = max(0, bisect.bisect_right(self._offsets, top) - 1)
        last = max(0, bisect.bisect_right(self._offsets, top + vh) - 1)
        return first, last

    def _load_visible(self):
        if self._canvas_kind != "continuous" or not self._labels:
            return
        first, last = self._visible_range()
        n = len(self._labels)
        for i in range(max(0, first - 1), min(n, last + 3)):
            if i not in self._loaded:
                img = self.page_image(i)
                lbl = self._labels[i]
                if img.isNull():
                    lbl.setText(f"Could not load page {i + 1}")
                else:
                    lbl.setPixmap(self._finish_pixmap(img, lbl.width(), lbl.height()))
                self._loaded.add(i)
        for i in list(self._loaded):
            if i < first - 8 or i > last + 8:
                self._labels[i].clear()
                self._loaded.discard(i)

    def _on_scroll(self, _value):
        if self._canvas_kind != "continuous" or self._restoring or not self._offsets:
            return
        self._load_visible()
        sb = self.scroll.verticalScrollBar()
        top = sb.value()
        if sb.maximum() > 0 and top >= sb.maximum() - 1:
            idx = self._visible_range()[1]
        else:
            idx = max(0, bisect.bisect_right(self._offsets, top + 2) - 1)
        if idx != self.index:
            self.index = idx
            self._update_status()
            self._save_timer.start()

    # ================================================================== status
    def _update_status(self):
        n = self.page_count()
        if not n:
            self.page_info.setText("")
            return
        s = self.current_spread()
        if len(s) == 2:
            self.page_info.setText(f"{s[0] + 1}-{s[1] + 1} / {n}")
        else:
            self.page_info.setText(f"{s[0] + 1} / {n}")
        self.page_slider.blockSignals(True)
        self.page_slider.setMaximum(max(0, n - 1))
        self.page_slider.setValue(self.index)
        self.page_slider.blockSignals(False)
        if self.thumbs.count() == n:
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(self.index)
            self.thumbs.blockSignals(False)
            item = self.thumbs.item(self.index)
            if item and self.thumbs.isVisible():
                self.thumbs.scrollToItem(item, QListWidget.ScrollHint.PositionAtCenter)

    def _save_progress(self):
        if not self.source or not self.book_path:
            return
        n = self.page_count()
        if self._canvas_kind == "continuous" and self._offsets:
            last_visible = self._visible_range()[1]
        else:
            last_visible = self.current_spread()[-1]
        self.store.set_progress(self.book_path, self.index, n, finished=last_visible >= n - 1)
        self.book_changed.emit(self.book_path)

    # ================================================================== navigation
    def _turned(self):
        self._last_turn = time.monotonic()
        self._save_timer.start()

    def next_page(self):
        if not self.source:
            return
        if self._canvas_kind == "continuous":
            self.go_to(self.index + 1)
            return
        nxt = self.current_spread()[-1] + 1
        if nxt < self.page_count():
            self.index = nxt
            self.render(scroll_to="start")
            self._turned()

    def prev_page(self, scroll_to: str = "start"):
        if not self.source:
            return
        if self._canvas_kind == "continuous":
            self.go_to(self.index - 1)
            return
        prv = self.current_spread()[0] - 1
        if prv >= 0:
            self.index = prv
            self.index = self.current_spread()[0]
            self.render(scroll_to=scroll_to)
            self._turned()

    def go_to(self, i: int):
        if not self.source:
            return
        i = max(0, min(int(i), self.page_count() - 1))
        self.index = i
        if self._canvas_kind == "continuous":
            self._scroll_to_page(i)
        else:
            self.index = self.current_spread()[0]
            self.render(scroll_to="start")
        self._update_status()
        self._turned()

    def first_page(self):
        self.go_to(0)

    def last_page(self):
        self.go_to(self.page_count() - 1)

    def go_left(self):
        self.next_page() if self.manga else self.prev_page()

    def go_right(self):
        self.prev_page() if self.manga else self.next_page()

    def scroll_by(self, dy: int):
        sb = self.scroll.verticalScrollBar()
        sb.setValue(sb.value() + dy)

    def smart_forward(self):
        sb = self.scroll.verticalScrollBar()
        if sb.value() < sb.maximum():
            sb.setValue(sb.value() + int(self.scroll.viewport().height() * 0.9))
        elif self._canvas_kind != "continuous":
            self.next_page()

    def smart_backward(self):
        sb = self.scroll.verticalScrollBar()
        if sb.value() > sb.minimum():
            sb.setValue(sb.value() - int(self.scroll.viewport().height() * 0.9))
        elif self._canvas_kind != "continuous":
            self.prev_page(scroll_to="end")

    def goto_dialog(self):
        if not self.source:
            return
        n = self.page_count()
        page, ok = QInputDialog.getInt(self, "Go to page", f"Page (1-{n}):", self.index + 1, 1, n)
        if ok:
            self.go_to(page - 1)
        self.setFocus()

    # ================================================================== view options
    def set_view_mode(self, mode: str):
        if not mode or mode not in dict(VIEW_MODES):
            return
        self.store.set_setting("view_mode", mode)
        self._sync_controls()
        if self.source:
            if mode == "double":
                self.index = self.current_spread()[0]
            self.render(scroll_to="start")
        self.setFocus()

    def set_fit(self, fit: str):
        if not fit or fit not in dict(FIT_MODES):
            return
        self.store.set_setting("fit", fit)
        self.store.set_setting("zoom", 1.0)
        self._sync_controls()
        self.render()
        self.setFocus()

    def _set_zoom(self, z: float):
        self.store.set_setting("zoom", round(max(ZOOM_MIN, min(ZOOM_MAX, z)), 3))
        self._sync_controls()
        self.render()

    def zoom_in(self):
        self._set_zoom(self.zoom() * ZOOM_STEP)

    def zoom_out(self):
        self._set_zoom(self.zoom() / ZOOM_STEP)

    def zoom_reset(self):
        self._set_zoom(1.0)

    def toggle_manga(self):
        self.manga = not self.manga
        if self.book_path:
            self.store.set_manga(self.book_path, self.manga)
        self._sync_controls()
        self.render(scroll_to="start")

    def toggle_crop(self):
        self.store.set_setting("crop", not self.store.setting("crop"))
        self.cache.clear()
        self._sync_controls()
        self.render()

    def toggle_night(self):
        self.store.set_setting("night", not self.store.setting("night"))
        self._sync_controls()
        self.render()

    def choose_background(self):
        col = QColorDialog.getColor(QColor(self.store.setting("background")), self, "Page background")
        if col.isValid():
            self.store.set_setting("background", col.name())
            self._apply_background()
            self.render()
        self.setFocus()

    # ================================================================== thumbnails strip
    def toggle_thumbnails(self):
        show = not self.store.setting("show_thumbs")
        self.store.set_setting("show_thumbs", show)
        self._sync_controls()
        self._show_thumbs(show)

    def _show_thumbs(self, show: bool):
        self.thumbs.setVisible(show and not self._chrome_hidden)
        if show and self.source and self.thumbs.count() != self.page_count():
            self._start_thumbs()
        self._update_status()
        self._layout_hud()

    def _start_thumbs(self):
        self._cancel_thumbs()
        self.thumbs.clear()
        placeholder = QPixmap(80, 120)
        placeholder.fill(QColor("#222227"))
        icon = QIcon(placeholder)
        for i in range(self.page_count()):
            item = QListWidgetItem(icon, str(i + 1))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.thumbs.addItem(item)
        job = PageThumbJob(self.book_path, self.page_count())
        job.signals.ready.connect(self._on_page_thumb)
        self._thumb_job = job
        self.thumb_pool.start(job)

    def _cancel_thumbs(self):
        if self._thumb_job is not None:
            self._thumb_job.cancelled = True
            self._thumb_job = None

    def _on_page_thumb(self, path: str, i: int, img: QImage):
        if path != self.book_path or i >= self.thumbs.count():
            return
        self.thumbs.item(i).setIcon(QIcon(QPixmap.fromImage(img)))

    # ================================================================== bookmarks
    def add_bookmark(self):
        if not self.source:
            return
        name, ok = QInputDialog.getText(self, "Add bookmark", "Bookmark name:", text=f"Page {self.index + 1}")
        if ok:
            self.store.add_bookmark(self.book_path, self.index, name.strip() or f"Page {self.index + 1}")
        self.setFocus()

    def show_bookmarks(self):
        if not self.source:
            return
        dlg = BookmarksDialog(self.store, self.book_path, self)
        if dlg.exec() and dlg.selected_page is not None:
            self.go_to(dlg.selected_page)
        self.setFocus()

    # ================================================================== chrome / fullscreen
    def set_chrome(self, visible: bool):
        """Show/hide the floating HUD bars and thumbnail strip (hidden in fullscreen)."""
        self._chrome_hidden = not visible
        self._hud_timer.stop()
        self._top_anim.stop()
        self._bot_anim.stop()
        if visible:
            self._hud_faded_out = False
            self._top_fx.setOpacity(1.0)
            self._bot_fx.setOpacity(1.0)
            self.toolbar.show()
            self.bottom_hud.show()
            self.thumbs.setVisible(bool(self.store.setting("show_thumbs")))
            self._layout_hud()
            self._hud_timer.start()
        else:
            self.toolbar.hide()
            self.bottom_hud.hide()
            self.thumbs.hide()
        self._resize_timer.start()

    def toggle_chrome(self):
        self.set_chrome(self._chrome_hidden)

    def _escape_or_back(self):
        if self.window().isFullScreen():
            self.fullscreen_requested.emit()
        else:
            self.back_requested.emit()

    # ================================================================== events
    def _on_resized(self):
        if self.source:
            self.render()

    def eventFilter(self, obj, ev):
        if obj in (getattr(self, "toolbar", None), getattr(self, "bottom_hud", None)):
            if ev.type() in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                self._hud_timer.stop()
            elif ev.type() == QEvent.Type.Leave and not self._chrome_hidden:
                self._hud_timer.start()
            return False
        if obj is self.scroll and ev.type() == QEvent.Type.Resize:
            if self.source:
                self._resize_timer.start()
            self._layout_hud()
            return False
        if obj is self.scroll.viewport() and self.source:
            t = ev.type()
            if t == QEvent.Type.Wheel:
                return self._wheel(ev)
            if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                self._drag_start = ev.position().toPoint()
                self._drag_scroll = (self.scroll.horizontalScrollBar().value(),
                                     self.scroll.verticalScrollBar().value())
                self._dragged = False
                self.setFocus()
                return True
            if t == QEvent.Type.MouseMove:
                self._poke_hud()
                if self._drag_start is not None:
                    d = ev.position().toPoint() - self._drag_start
                    if self._dragged or d.manhattanLength() > 6:
                        self._dragged = True
                        self.scroll.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                        self.scroll.horizontalScrollBar().setValue(self._drag_scroll[0] - d.x())
                        self.scroll.verticalScrollBar().setValue(self._drag_scroll[1] - d.y())
                    return True
            if t == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
                start, self._drag_start = self._drag_start, None
                self.scroll.viewport().unsetCursor()
                if start is not None and not self._dragged:
                    self._click(ev.position().x())
                return True
            if t == QEvent.Type.MouseButtonDblClick:
                self.fullscreen_requested.emit()
                return True
        return super().eventFilter(obj, ev)

    def _click(self, x: float):
        """Click the left / right third of the page to turn pages; center third toggles HUD."""
        if self._canvas_kind != "spread":
            return
        w = self.scroll.viewport().width()
        if x < w / 3:
            self.go_left()
        elif x > 2 * w / 3:
            self.go_right()
        else:
            if not self._chrome_hidden:
                if self._hud_faded_out or self.toolbar.isHidden():
                    self._poke_hud()
                else:
                    self._animate_hud(False)

    def _wheel(self, ev) -> bool:
        dy = ev.angleDelta().y()
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if dy > 0:
                self.zoom_in()
            elif dy < 0:
                self.zoom_out()
            return True
        if self._canvas_kind == "continuous" or dy == 0:
            return False
        sb = self.scroll.verticalScrollBar()
        cooling = time.monotonic() - self._last_turn < 0.35
        if dy < 0 and sb.value() >= sb.maximum():
            if not cooling:
                self.next_page()
            return True
        if dy > 0 and sb.value() <= sb.minimum():
            if not cooling:
                self.prev_page(scroll_to="end")
            return True
        return False
