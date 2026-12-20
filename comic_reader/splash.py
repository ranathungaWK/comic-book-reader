"""Start-up splash: red window, then a dimmed wall of your own covers on wooden shelves, the logo and a spinner."""
from __future__ import annotations

import random
import time
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .store import cache_dir

W, H = 760, 460
RED = QColor("#B00000")


def _cover_files(limit: int = 40) -> list[Path]:
    try:
        files = sorted((cache_dir() / "thumbs").glob("*.png"), key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        return []
    return files[:limit]


def build_wall(w: int = W, h: int = H) -> QPixmap:
    """Rows of covers standing on boards, softened so it reads as a backdrop."""
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#1A110B"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    files = _cover_files()
    covers = [QPixmap(str(f)) for f in files]
    covers = [c for c in covers if not c.isNull()]
    rnd = random.Random(7)
    palette = ["#7A2E2A", "#2D5C7A", "#C9A03A", "#3F6B3A", "#6A3C7A", "#B5622A", "#2F2F3F"]
    cw, ch, gap, rows = 104, 150, 12, 3
    row_h = h // rows
    i = 0
    for r in range(rows):
        base = r * row_h + row_h - 16
        top = base - ch
        x = -rnd.randint(10, 60)
        while x < w:
            if covers:
                pm = covers[i % len(covers)]
                p.drawPixmap(QRectF(x, top, cw, ch), pm, QRectF(pm.rect()))
            else:
                c = QColor(palette[(i + r) % len(palette)])
                g = QLinearGradient(x, top, x, base)
                g.setColorAt(0, c.lighter(125))
                g.setColorAt(1, c.darker(150))
                p.fillRect(QRectF(x, top, cw, ch), g)
                p.fillRect(QRectF(x + 8, top + 10, cw - 16, 26), QColor(255, 240, 200, 70))
            i += 1
            x += cw + gap
        board = QLinearGradient(0, base, 0, base + 16)
        board.setColorAt(0, QColor("#8A5A33"))
        board.setColorAt(0.35, QColor("#5B3A1E"))
        board.setColorAt(1, QColor("#1E130A"))
        p.fillRect(QRectF(0, base, w, 16), board)
    p.end()
    small = img.scaled(w // 3, h // 3, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    soft = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return QPixmap.fromImage(soft)


class SplashScreen(QWidget):
    MIN_MS = 1700

    def __init__(self, icon: QPixmap | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.SplashScreen)
        self.setFixedSize(W, H)
        self._icon = icon if icon is not None and not icon.isNull() else None
        self._wall = build_wall()
        self._wall_a = 0.0      # how far the shelves have faded in
        self._icon_a = 0.0      # logo pop-in
        self._angle = 0
        self._t0 = time.monotonic()
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - W // 2, scr.center().y() - H // 2)

        self._fade_in = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=750)
        self._fade_in.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._fade_in.valueChanged.connect(self._set_wall)
        self._pop = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=520)
        self._pop.setEasingCurve(QEasingCurve.Type.OutBack)
        self._pop.valueChanged.connect(self._set_icon)
        self._spin = QTimer(self, interval=16)
        self._spin.timeout.connect(self._tick)

    def _set_wall(self, v):
        self._wall_a = float(v)
        self.update()

    def _set_icon(self, v):
        self._icon_a = float(v)
        self.update()

    def _tick(self):
        self._angle = (self._angle + 7) % 360
        self.update()

    def begin(self):
        self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        QTimer.singleShot(250, self._fade_in.start)
        QTimer.singleShot(450, self._pop.start)
        self._spin.start()
        QGuiApplication.processEvents()

    def finish(self, then=None):
        """Wait until the splash has been up long enough, then fade out and call then()."""
        wait = max(0, int(self.MIN_MS - (time.monotonic() - self._t0) * 1000))

        def go():
            if then:
                then()
            out = QVariantAnimation(self, startValue=1.0, endValue=0.0, duration=320)
            out.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
            out.finished.connect(self._done)
            self._out = out
            out.start()

        QTimer.singleShot(wait, go)

    def _done(self):
        self._spin.stop()
        self.close()
        self.deleteLater()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), RED)
        p.setOpacity(self._wall_a)
        p.drawPixmap(0, 0, self._wall)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))     # dim so the logo stands out
        p.setOpacity(1.0)
        cx, cy = W / 2, H / 2 - 24
        s = 0.55 + 0.45 * self._icon_a
        size = 92 * s
        p.setOpacity(min(1.0, self._icon_a * 1.4))
        if self._icon:
            p.drawPixmap(QRectF(cx - size / 2, cy - size / 2, size, size), self._icon, QRectF(self._icon.rect()))
        else:
            p.setBrush(QColor("#C0652A"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(cx - size / 2, cy - size / 2, size, size), 20, 20)
        # spinner
        p.setOpacity(self._wall_a)
        r = QRectF(cx - 11, cy + 70, 22, 22)
        p.setPen(QPen(QColor(255, 255, 255, 50), 3))
        p.drawEllipse(r)
        pen = QPen(QColor("#F2B84B"), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self._angle * 16, 100 * 16)
        p.end()
