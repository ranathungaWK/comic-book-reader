"""Ambient low-opacity cover slideshow used behind the Liquid Glass theme."""
from __future__ import annotations

import random
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QObject, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from .store import cache_dir
from .workers import Worker

BASE_COLOR = QColor("#08090D")
COVER_OPACITY = 0.24
SLIDE_INTERVAL_MS = 9000
CROSSFADE_MS = 1600
RENDER_SIZE = QSize(960, 600)
BLUR_RADIUS = 7.0
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def gdrive_thumbs_dir() -> Path:
    from .gdrive_covers import gdrive_thumbs_dir as _d
    return _d()


def discover_covers() -> list[str]:
    """All stored cover thumbnails: local library covers + cached Google Drive covers."""
    found: list[str] = []
    for folder in (cache_dir() / "thumbs", gdrive_thumbs_dir()):
        try:
            for p in sorted(folder.iterdir()):
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.endswith(".tmp.png"):
                    found.append(str(p))
        except OSError:
            continue
    return found


def render_backdrop(path: str) -> tuple[str, QImage]:
    """Downscale + softly blur one cover (runs on a worker thread)."""
    from PIL import Image, ImageEnhance, ImageFilter
    with Image.open(path) as im:
        im = im.convert("RGB")
        tw, th = RENDER_SIZE.width(), RENDER_SIZE.height()
        scale = max(tw / im.width, th / im.height)
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.BILINEAR)
        left = (im.width - tw) // 2
        top = (im.height - th) // 2
        im = im.crop((left, top, left + tw, top + th))
        im = im.filter(ImageFilter.GaussianBlur(BLUR_RADIUS))
        im = ImageEnhance.Color(im).enhance(1.25)
        data = im.tobytes("raw", "RGB")
        qimg = QImage(data, tw, th, tw * 3, QImage.Format.Format_RGB888).copy()
    return path, qimg


class CoverBackdropWidget(QWidget):
    """Paints the obsidian base + softly blurred, low-opacity cover slideshow."""

    pool_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._pool: list[str] = []
        self._order: list[str] = []
        self._pos = -1
        self._current: QPixmap | None = None
        self._previous: QPixmap | None = None
        self._mix = 1.0
        self._kb = 0.0
        self._cache: dict[str, QPixmap] = {}
        self._loading = False
        self._workers: set = set()
        self._active = False          # glass theme on + slideshow enabled
        self._suspended = False       # reader open / window hidden or minimized
        self.timer = QTimer(self)
        self.timer.setInterval(SLIDE_INTERVAL_MS)
        self.timer.timeout.connect(self.next_slide)
        self._fade = QVariantAnimation(self)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setDuration(CROSSFADE_MS)
        self._fade.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade.valueChanged.connect(self._on_fade)
        self._ken = QVariantAnimation(self)
        self._ken.setStartValue(0.0)
        self._ken.setEndValue(1.0)
        self._ken.setDuration(SLIDE_INTERVAL_MS + CROSSFADE_MS)
        self._ken.valueChanged.connect(self._on_ken)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(1200)
        self._refresh_timer.timeout.connect(self.refresh_pool)
        self.hide()

    # ------------------------------------------------------------ state
    @property
    def pool(self) -> list[str]:
        return list(self._pool)

    def is_running(self) -> bool:
        return self.timer.isActive()

    def set_active(self, active: bool):
        self._active = bool(active)
        self.setVisible(self._active)
        if self._active:
            self.lower()
            if self.parent() is not None:
                self.setGeometry(self.parent().rect())
            self.refresh_pool()
        self._sync_timer()

    def set_suspended(self, suspended: bool):
        self._suspended = bool(suspended)
        self._sync_timer()

    def _sync_timer(self):
        run = self._active and not self._suspended and len(self._pool) > 1
        if run and not self.timer.isActive():
            self.timer.start()
            if self._ken.state() != QVariantAnimation.State.Running:
                self._ken.start()
        elif not run:
            self.timer.stop()
            self._ken.pause() if self._ken.state() == QVariantAnimation.State.Running else None
        if self._suspended:
            self._fade.pause() if self._fade.state() == QVariantAnimation.State.Running else None
        elif self._fade.state() == QVariantAnimation.State.Paused:
            self._fade.resume()

    def schedule_refresh(self):
        if self._active:
            self._refresh_timer.start()

    def refresh_pool(self):
        pool = discover_covers()
        if pool == self._pool:
            self._sync_timer()
            return
        old = set(self._pool)
        self._pool = pool
        added = [p for p in pool if p not in old]
        self._order = [p for p in self._order if p in set(pool)] + added
        random.shuffle(self._order) if not old else None
        self._cache = {k: v for k, v in self._cache.items() if k in set(pool)}
        self.pool_changed.emit(len(pool))
        if self._current is None and pool:
            self._pos = -1
            self.next_slide(initial=True)
        self._sync_timer()
        self.update()

    # ------------------------------------------------------------ slides
    def _pick_next(self) -> str | None:
        if not self._pool:
            return None
        if not self._order or self._pos + 1 >= len(self._order):
            current = self._order[self._pos] if self._order and 0 <= self._pos < len(self._order) else None
            self._order = list(self._pool)
            random.shuffle(self._order)
            if len(self._order) > 1 and self._order[0] == current:
                self._order.append(self._order.pop(0))
            self._pos = -1
        self._pos += 1
        return self._order[self._pos]

    def next_slide(self, initial: bool = False):
        if self._loading:
            return
        path = self._pick_next()
        if path is None:
            return
        if path in self._cache:
            self._show(self._cache[path], initial)
            return
        self._loading = True
        w = Worker(render_backdrop, path)
        self._workers.add(w)
        w.signals.result.connect(lambda res, initial=initial: self._rendered(res, initial))
        w.signals.error.connect(lambda _e: setattr(self, "_loading", False))
        w.signals.result.connect(lambda _r, w=w: self._workers.discard(w))
        w.signals.error.connect(lambda _e, w=w: self._workers.discard(w))
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().start(w)

    def _rendered(self, res, initial: bool):
        self._loading = False
        path, img = res
        pix = QPixmap.fromImage(img)
        self._cache[path] = pix
        if len(self._cache) > 6:
            for k in list(self._cache)[:-6]:
                self._cache.pop(k, None)
        self._show(pix, initial)

    def _show(self, pix: QPixmap, initial: bool):
        if self._current is None or initial:
            self._current = pix
            self._previous = None
            self._mix = 1.0
            self.update()
            return
        self._previous = self._current
        self._current = pix
        self._mix = 0.0
        self._fade.stop()
        self._fade.start()
        self._ken.stop()
        self._ken.start()

    def _on_fade(self, v):
        self._mix = float(v)
        self.update()

    def _on_ken(self, v):
        self._kb = float(v)
        if self._active and not self._suspended:
            self.update()

    # ------------------------------------------------------------ painting
    def _draw_cover(self, p: QPainter, pix: QPixmap, opacity: float, zoom: float):
        if pix.isNull() or opacity <= 0.0:
            return
        w, h = self.width(), self.height()
        scale = max(w / pix.width(), h / pix.height()) * zoom
        dw, dh = pix.width() * scale, pix.height() * scale
        dx = (w - dw) / 2 - (zoom - 1.0) * w * 0.35
        dy = (h - dh) / 2
        p.setOpacity(opacity)
        p.drawPixmap(QRectF(dx, dy, dw, dh), pix, QRectF(pix.rect()))
        p.setOpacity(1.0)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), BASE_COLOR)
        if self._current is not None:
            zoom = 1.04 + 0.06 * self._kb
            if self._previous is not None and self._mix < 1.0:
                self._draw_cover(p, self._previous, COVER_OPACITY, 1.10)
            self._draw_cover(p, self._current, COVER_OPACITY * (self._mix if self._previous is not None else 1.0), zoom)
        else:
            # Fallback ambient mesh when no covers are cached yet
            w, h = self.width(), self.height()
            for cx, cy, r, col in ((0.18, 0.22, 0.55, QColor(10, 90, 200, 70)),
                                   (0.82, 0.30, 0.50, QColor(120, 60, 200, 55)),
                                   (0.55, 0.95, 0.60, QColor(0, 140, 160, 45))):
                g = QRadialGradient(cx * w, cy * h, r * max(w, h))
                g.setColorAt(0.0, col)
                g.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
                p.fillRect(self.rect(), g)
        # Soft vignette keeps edges deep and foreground text crisp
        w, h = self.width(), self.height()
        vg = QRadialGradient(w / 2, h / 2, max(w, h) * 0.72)
        vg.setColorAt(0.0, QColor(8, 9, 13, 8))
        vg.setColorAt(0.65, QColor(8, 9, 13, 40))
        vg.setColorAt(1.0, QColor(8, 9, 13, 120))
        p.fillRect(self.rect(), vg)
        top = QLinearGradient(0, 0, 0, 90)
        top.setColorAt(0.0, QColor(8, 9, 13, 70))
        top.setColorAt(1.0, QColor(8, 9, 13, 0))
        p.fillRect(QRectF(0, 0, w, 90), top)
        p.end()
