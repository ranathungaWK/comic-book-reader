"""Apple iOS / iPadOS + Cover UI components and smooth animations."""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QScrollArea,
                               QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from .theme import current_theme, is_dark_like, tokens

ROLE_CARD_META = Qt.ItemDataRole.UserRole + 20
ROLE_SIDEBAR_COUNT = Qt.ItemDataRole.UserRole + 21
ROLE_SIDEBAR_HEADER = Qt.ItemDataRole.UserRole + 22
ROLE_SIDEBAR_DOT = Qt.ItemDataRole.UserRole + 23      # colour (str) of a custom shelf's book spine
ROLE_SIDEBAR_MUTED = Qt.ItemDataRole.UserRole + 24    # True for action rows such as '+ New shelf'


def _elide_two_lines(fm: QFontMetrics, text: str, width: int) -> list[str]:
    """Word-wrap text cleanly into at most 2 lines, eliding the 2nd line with an ellipsis."""
    text = " ".join((text or "").split())
    if not text:
        return [""]
    if fm.horizontalAdvance(text) <= width:
        return [text]
    words = text.split(" ")
    line1 = ""
    idx = 0
    while idx < len(words):
        cand = (line1 + " " + words[idx]).strip()
        if fm.horizontalAdvance(cand) <= width:
            line1 = cand
            idx += 1
        else:
            break
    if not line1:
        # Single very long token without spaces
        cut = len(text)
        while cut > 1 and fm.horizontalAdvance(text[:cut]) > width:
            cut -= 1
        line1 = text[:cut]
        rem = text[cut:]
    else:
        rem = " ".join(words[idx:])
    line2 = fm.elidedText(rem, Qt.TextElideMode.ElideRight, width) if rem else ""
    return [line1, line2] if line2 else [line1]


def make_apple_placeholder(text: str = "…", badge: str | None = None) -> QPixmap:
    """Crisp Apple-styled placeholder or file-type badge cover pixmap (160x232)."""
    t = tokens()
    pix = QPixmap(160, 232)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 0, 232)
    if is_dark_like():
        grad.setColorAt(0.0, QColor("#25252C"))
        grad.setColorAt(1.0, QColor("#1A1A20"))
    else:
        grad.setColorAt(0.0, QColor("#EBEBF2"))
        grad.setColorAt(1.0, QColor("#DDDDE6"))
    p.setBrush(QBrush(grad))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, 160, 232, 12, 12)
    if badge:
        pill = QRectF(36, 94, 88, 42)
        p.setBrush(QColor(t["surface_hover"]))
        p.setPen(QPen(QColor(t["border"]), 1))
        p.drawRoundedRect(pill, 12, 12)
        p.setPen(QColor(t["text_primary"]))
        f = QFont()
        f.setPointSize(14)
        f.setWeight(QFont.Weight.Bold)
        p.setFont(f)
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, badge)
    else:
        p.setPen(QColor(t["text_muted"]))
        f = QFont()
        f.setPointSize(24)
        f.setWeight(QFont.Weight.Medium)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 160, 232), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pix


def make_search_icon() -> QPixmap:
    """Crisp vector magnifying glass icon for the iOS pill search bar."""
    t = tokens()
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(t["text_muted"]), 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(2.5, 2.5, 8.0, 8.0))
    p.drawLine(QPointF(9.6, 9.6), QPointF(13.5, 13.5))
    p.end()
    return pix


def make_apple_folder_pixmap() -> QPixmap:
    """iPadOS-style sleek translucent blue folder graphic (160x232)."""
    pix = QPixmap(160, 232)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Back tab
    back_grad = QLinearGradient(0, 56, 0, 186)
    back_grad.setColorAt(0.0, QColor("#389CFF"))
    back_grad.setColorAt(1.0, QColor("#0A84FF"))
    p.setBrush(QBrush(back_grad))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(14, 58, 56, 26, 8, 8)
    p.drawRoundedRect(14, 70, 132, 110, 14, 14)

    # Front flap with glossy top highlight
    front_grad = QLinearGradient(0, 82, 0, 184)
    front_grad.setColorAt(0.0, QColor("#5AC8FA"))
    front_grad.setColorAt(0.18, QColor("#2997FF"))
    front_grad.setColorAt(1.0, QColor("#0071E3"))
    p.setBrush(QBrush(front_grad))
    p.drawRoundedRect(14, 82, 132, 100, 14, 14)

    # Subtle top sheen line
    p.setPen(QPen(QColor(255, 255, 255, 95), 1.2))
    p.drawLine(24, 84, 136, 84)
    p.end()
    return pix


class _CrossfadeOverlay(QWidget):
    """Transient painted snapshot that fades out smoothly over a newly shown view."""

    def __init__(self, parent: QWidget, pixmap: QPixmap, duration: int = 180):
        super().__init__(parent)
        self._pix = pixmap
        self._opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_val)
        self._anim.finished.connect(self.deleteLater)
        self._anim.start()

    def _on_val(self, val):
        self._opacity = float(val)
        self.update()

    def paintEvent(self, _ev):
        if self._opacity <= 0.01 or self._pix.isNull():
            return
        p = QPainter(self)
        p.setOpacity(self._opacity)
        p.drawPixmap(0, 0, self._pix)
        p.end()


class FadeStackedWidget(QStackedWidget):
    """QStackedWidget drop-in with smooth OutCubic crossfade transitions."""

    def __init__(self, parent=None, duration: int = 180):
        super().__init__(parent)
        self._duration = duration
        self._overlay: _CrossfadeOverlay | None = None

    def setCurrentIndex(self, index: int) -> None:
        old = self.currentWidget()
        if old is not None and index != self.currentIndex() and self.isVisible() and self.width() > 20 and self.height() > 20:
            snap = old.grab()
            super().setCurrentIndex(index)
            if self._overlay is not None:
                try:
                    self._overlay.deleteLater()
                except RuntimeError:
                    pass
            self._overlay = _CrossfadeOverlay(self, snap, self._duration)
            self._overlay.destroyed.connect(lambda *_: setattr(self, "_overlay", None))
        else:
            super().setCurrentIndex(index)

    def setCurrentWidget(self, w: QWidget) -> None:
        idx = self.indexOf(w)
        if idx >= 0:
            self.setCurrentIndex(idx)
        else:
            super().setCurrentWidget(w)


class ComicCardDelegate(QStyledItemDelegate):
    """Cover-inspired comic card delegate with Apple Books polish, smooth hover lift & cover fade-in."""

    CARD_W = 192
    CARD_H = 316
    COVER_W = 160
    COVER_H = 232
    RADIUS = 12

    def __init__(self, view: QListWidget):
        super().__init__(view)
        self._view = view
        self.shelf_gap = 0            # extra space under the cover for a wooden plank (shelf view)
        self._hover_row: int = -1
        self._hover_progress: dict[int, float] = {}
        self._hover_anims: dict[int, QVariantAnimation] = {}
        self._fade_progress: dict[str, float] = {}
        self._fade_anims: dict[str, QVariantAnimation] = {}
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def sizeHint(self, option, index) -> QSize:
        return QSize(self.CARD_W, self.CARD_H)

    def stagger_in(self, keys: list[str], step_ms: int = 40, limit: int = 24):
        """Books appear one after another (each fades in a little after the previous one)."""
        from PySide6.QtCore import QTimer
        for i, k in enumerate(keys[:limit]):
            self._fade_progress[k] = 0.0
            QTimer.singleShot(i * step_ms, lambda k=k: self.trigger_fade_in(k))
        self._view.viewport().update()

    def trigger_fade_in(self, key: str):
        """Smoothly fade in a newly loaded cover image (220ms OutCubic)."""
        if not key:
            return
        old = self._fade_anims.pop(key, None)
        if old is not None:
            old.stop()
        self._fade_progress[key] = 0.0
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(220)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v, k=key: self._on_fade(k, float(v)))
        anim.finished.connect(lambda k=key: self._finish_fade(k))
        self._fade_anims[key] = anim
        anim.start()

    def _on_fade(self, key: str, val: float):
        self._fade_progress[key] = val
        self._view.viewport().update()

    def _finish_fade(self, key: str):
        self._fade_progress.pop(key, None)
        self._fade_anims.pop(key, None)
        self._view.viewport().update()

    def _animate_hover(self, row: int, target: float):
        if row < 0:
            return
        start = self._hover_progress.get(row, 0.0)
        if abs(start - target) < 0.01:
            return
        old = self._hover_anims.pop(row, None)
        if old is not None:
            old.stop()
        anim = QVariantAnimation(self)
        anim.setStartValue(start)
        anim.setEndValue(target)
        anim.setDuration(160)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v, r=row: self._on_hover_val(r, float(v)))
        anim.finished.connect(lambda r=row, t=target: self._on_hover_done(r, t))
        self._hover_anims[row] = anim
        anim.start()

    def _on_hover_val(self, row: int, val: float):
        self._hover_progress[row] = val
        self._view.viewport().update()

    def _on_hover_done(self, row: int, target: float):
        self._hover_anims.pop(row, None)
        if target <= 0.0:
            self._hover_progress.pop(row, None)

    def eventFilter(self, obj: QObject, ev: QEvent) -> bool:
        try:
            vp = self._view.viewport()
        except RuntimeError:
            return False
        if obj is vp:
            t = ev.type()
            if t == QEvent.Type.MouseMove:
                idx = self._view.indexAt(ev.position().toPoint())
                row = idx.row() if idx.isValid() else -1
                if row != self._hover_row:
                    if self._hover_row >= 0:
                        self._animate_hover(self._hover_row, 0.0)
                    self._hover_row = row
                    if row >= 0:
                        self._animate_hover(row, 1.0)
            elif t == QEvent.Type.Leave:
                if self._hover_row >= 0:
                    self._animate_hover(self._hover_row, 0.0)
                    self._hover_row = -1
        return super().eventFilter(obj, ev)

    def paint(self, painter: QPainter, option, index):
        t = tokens()
        dark = is_dark_like()
        glass = current_theme() == "glass"
        meta = index.data(ROLE_CARD_META) or {}
        row = index.row()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover_t = self._hover_progress.get(row, 1.0 if (option.state & QStyle.StateFlag.State_MouseOver) else 0.0)
        fade_t = self._fade_progress.get(meta.get("key", ""), 1.0)

        rect = option.rect
        cx = rect.left() + (rect.width() - self.COVER_W) // 2
        lift = round((9.0 if self.shelf_gap else 4.0) * hover_t)
        cy = rect.top() + 12 - lift
        cover_rect = QRectF(cx, cy, self.COVER_W, self.COVER_H)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Subtle card selection backdrop
        if selected:
            sel_rect = QRectF(rect.adjusted(6, 4, -6, -4))
            sel_c = QColor(t["accent"])
            sel_c.setAlpha(70 if glass else (46 if dark else 30))
            painter.setBrush(sel_c)
            painter.setPen(QPen(QColor(t["accent"]), 1.2))
            painter.drawRoundedRect(sel_rect, 15, 15)

        is_folder = bool(meta.get("is_folder", False))

        # Soft layered drop shadow beneath cover
        if not is_folder:
            base_alpha = 72 if dark else 26
            extra_alpha = int(34 * hover_t) if dark else int(18 * hover_t)
            for layer, spread, dy in ((0, 5, 6 + lift), (1, 2, 3 + lift // 2)):
                s_rect = cover_rect.adjusted(-spread, dy, spread, dy + spread)
                painter.setBrush(QColor(0, 0, 0, max(10, (base_alpha + extra_alpha) // (layer + 2))))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(s_rect, self.RADIUS + 2, self.RADIUS + 2)

        # Clip cover area
        clip = QPainterPath()
        clip.addRoundedRect(cover_rect, self.RADIUS, self.RADIUS)
        painter.save()
        painter.setClipPath(clip)

        # Card surface behind cover (visible during fade-in or transparent icons)
        if not is_folder:
            painter.fillRect(cover_rect, QColor(t["placeholder_bg"]))

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None and not icon.isNull():
            pix = icon.pixmap(QSize(self.COVER_W * 2, self.COVER_H * 2))
            if not pix.isNull():
                painter.setOpacity(fade_t)
                if is_folder or meta.get("fit_contain", False):
                    scaled = pix.scaled(self.COVER_W, self.COVER_H,
                                        Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
                    px = cover_rect.left() + (self.COVER_W - scaled.width()) / 2
                    py = cover_rect.top() + (self.COVER_H - scaled.height()) / 2
                    painter.drawPixmap(QPointF(px, py), scaled)
                else:
                    scaled = pix.scaled(self.COVER_W, self.COVER_H,
                                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                        Qt.TransformationMode.SmoothTransformation)
                    sx = max(0, (scaled.width() - self.COVER_W) // 2)
                    sy = max(0, (scaled.height() - self.COVER_H) // 2)
                    painter.drawPixmap(cover_rect.toRect(), scaled, QRect(sx, sy, self.COVER_W, self.COVER_H))
                painter.setOpacity(1.0)

        # Subtle bottom vignette when progress bar or hover pill is shown
        progress = meta.get("progress")
        if not is_folder and (progress is not None or hover_t > 0.02):
            vig = QLinearGradient(0, cover_rect.bottom() - 56, 0, cover_rect.bottom())
            vig.setColorAt(0.0, QColor(0, 0, 0, 0))
            vig.setColorAt(1.0, QColor(0, 0, 0, int(140 + 40 * hover_t)))
            painter.fillRect(QRectF(cover_rect.left(), cover_rect.bottom() - 56, self.COVER_W, 56), vig)

        # Cover-style sleek progress bar along bottom edge of cover
        if not is_folder and progress is not None and 0.0 < progress < 1.0:
            bar_w = self.COVER_W - 20
            bar_x = cover_rect.left() + 10
            bar_y = cover_rect.bottom() - 10
            painter.setBrush(QColor(255, 255, 255, 58))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 4.0), 2.0, 2.0)
            painter.setBrush(QColor(t["accent"]))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, max(6.0, bar_w * progress), 4.0), 2.0, 2.0)

        # Hover action pill overlay
        if hover_t > 0.04 and not is_folder:
            action_text = meta.get("hover_label") or ("Continue" if progress else "Read")
            f_pill = QFont(option.font)
            f_pill.setPointSize(9)
            f_pill.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f_pill)
            fm_p = QFontMetrics(f_pill)
            pw = fm_p.horizontalAdvance(action_text) + 22
            ph = 24
            px = cover_rect.center().x() - pw / 2
            py = cover_rect.bottom() - (22 if progress else 14) - ph
            painter.setOpacity(hover_t * 0.96)
            painter.setBrush(QColor(18, 18, 22, 220))
            painter.setPen(QPen(QColor(255, 255, 255, 45), 1))
            painter.drawRoundedRect(QRectF(px, py, pw, ph), 12, 12)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRectF(px, py, pw, ph), Qt.AlignmentFlag.AlignCenter, action_text)
            painter.setOpacity(1.0)

        painter.restore()  # end clip

        # Crisp 1px inner edge highlight around cover
        if not is_folder:
            if selected:
                pen = QPen(QColor(t["accent"]), 2.0)
            elif hover_t > 0.05:
                alpha = int((42 if dark else 28) + 46 * hover_t)
                pen = QPen(QColor(255, 255, 255, alpha) if dark else QColor(0, 0, 0, alpha), 1.2)
            else:
                pen = QPen(QColor(255, 255, 255, 34) if dark else QColor(0, 0, 0, 22), 1.0)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            painter.drawRoundedRect(cover_rect.adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)

        # Top-left favorite star badge
        if meta.get("favorite"):
            star_rect = QRectF(cover_rect.left() + 8, cover_rect.top() + 8, 22, 22)
            painter.setBrush(QColor(18, 18, 22, 200))
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1))
            painter.drawRoundedRect(star_rect, 11, 11)
            f_star = QFont(option.font)
            f_star.setPointSize(10)
            painter.setFont(f_star)
            painter.setPen(QColor(t["gold"]))
            painter.drawText(star_rect, Qt.AlignmentFlag.AlignCenter, "★")

        # Top-right status pill (NEW / % / checkmark / Offline / Cached)
        badge_text = meta.get("badge_text")
        if badge_text and not is_folder:
            kind = meta.get("badge_kind", "muted")
            f_b = QFont(option.font)
            f_b.setPointSize(8)
            f_b.setWeight(QFont.Weight.Bold)
            painter.setFont(f_b)
            fm_b = QFontMetrics(f_b)
            bw = max(22, fm_b.horizontalAdvance(badge_text) + 14)
            bh = 20
            brect = QRectF(cover_rect.right() - bw - 8, cover_rect.top() + 8, bw, bh)
            if kind == "green":
                bg = QColor(t["green"])
                fg = QColor("#FFFFFF")
                border = Qt.PenStyle.NoPen
            elif kind == "accent":
                bg = QColor(t["accent"])
                fg = QColor("#FFFFFF")
                border = Qt.PenStyle.NoPen
            else:
                bg = QColor(18, 18, 22, 212)
                fg = QColor("#F5F5F7")
                border = QPen(QColor(255, 255, 255, 38), 1)
            painter.setBrush(bg)
            painter.setPen(border)
            painter.drawRoundedRect(brect, 10, 10)
            painter.setPen(fg)
            painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # Title (clean 2-line elide) & Subtitle (clean 1-line elide)
        raw_text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        parts = raw_text.split("\n", 1)
        title = meta.get("title") or parts[0]
        subtitle = meta.get("subtitle") if "subtitle" in meta else (parts[1] if len(parts) > 1 else "")

        text_x = int(cover_rect.left())
        text_w = self.COVER_W
        title_y = rect.top() + 12 + self.COVER_H + 8 + self.shelf_gap

        f_title = QFont(option.font)
        f_title.setPointSizeF(9.5)
        f_title.setWeight(QFont.Weight.DemiBold)
        painter.setFont(f_title)
        fm_t = QFontMetrics(f_title)
        lines = _elide_two_lines(fm_t, title, text_w)
        painter.setPen(QColor(t["text_primary"]))
        lh = fm_t.height()
        for i, line in enumerate(lines[:2]):
            painter.drawText(QRect(text_x, title_y + i * lh, text_w, lh),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)

        if subtitle:
            f_sub = QFont(option.font)
            f_sub.setPointSizeF(8.5)
            f_sub.setWeight(QFont.Weight.Normal)
            painter.setFont(f_sub)
            fm_s = QFontMetrics(f_sub)
            sub_y = title_y + len(lines[:2]) * lh + 3
            elided_sub = fm_s.elidedText(subtitle, Qt.TextElideMode.ElideRight, text_w)
            painter.setPen(QColor(t["text_secondary"]))
            painter.drawText(QRect(text_x, sub_y, text_w, fm_s.height()),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_sub)

        painter.restore()


class SidebarDelegate(QStyledItemDelegate):
    """iPadOS / Apple Books rounded pill sidebar rows with right-aligned count pills."""

    def sizeHint(self, option, index) -> QSize:
        if index.data(ROLE_SIDEBAR_HEADER):
            return QSize(180, 30)
        return QSize(180, 34)

    def paint(self, painter: QPainter, option, index):
        t = tokens()
        rect = option.rect
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if index.data(ROLE_SIDEBAR_HEADER):
            f = QFont(option.font)
            f.setPointSizeF(8.0)
            f.setWeight(QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
            painter.setFont(f)
            painter.setPen(QColor(t["text_muted"]))
            painter.drawText(rect.adjusted(16, 10, -12, 0),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            painter.restore()
            return

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        pill = QRectF(rect.adjusted(10, 2, -10, -2))

        if selected and current_theme() == "glass":
            g = QLinearGradient(0, pill.top(), 0, pill.bottom())
            g.setColorAt(0.0, QColor(70, 160, 255, 215))
            g.setColorAt(1.0, QColor(10, 120, 245, 196))
            painter.setBrush(QBrush(g))
            painter.setPen(QPen(QColor(150, 205, 255, 150), 1.0))
            painter.drawRoundedRect(pill, 10, 10)
        elif selected:
            painter.setBrush(QColor(t["accent"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(pill, 10, 10)
        elif hovered:
            painter.setBrush(QColor(t["surface_hover"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(pill, 10, 10)

        drop_row = getattr(self.parent(), "drop_row", -1)
        if drop_row == index.row():
            painter.setBrush(QColor(t["accent_soft"]))
            painter.setPen(QPen(QColor(t["accent"]), 1.5))
            painter.drawRoundedRect(pill, 10, 10)

        dot = index.data(ROLE_SIDEBAR_DOT)
        muted = bool(index.data(ROLE_SIDEBAR_MUTED))
        text_left = 12
        if dot:
            spine = QRectF(pill.left() + 13, pill.center().y() - 8, 7, 16)
            painter.setBrush(QColor(dot))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(spine, 2, 2)
            painter.setBrush(QColor(255, 255, 255, 46))
            painter.drawRoundedRect(QRectF(spine.left() + 1.5, spine.top() + 2, 1.6, spine.height() - 4), 1, 1)
            text_left = 28

        count = index.data(ROLE_SIDEBAR_COUNT)
        right_pad = 12
        if isinstance(count, int) and count >= 0:
            c_text = str(count)
            f_c = QFont(option.font)
            f_c.setPointSizeF(8.0)
            f_c.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f_c)
            fm_c = QFontMetrics(f_c)
            cw = max(22, fm_c.horizontalAdvance(c_text) + 12)
            ch = 18
            crect = QRectF(pill.right() - cw - 8, pill.center().y() - ch / 2, cw, ch)
            if selected:
                painter.setBrush(QColor(255, 255, 255, 58))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(crect, 9, 9)
                painter.setPen(QColor("#FFFFFF"))
            else:
                painter.setBrush(QColor(t["surface"]))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(crect, 9, 9)
                painter.setPen(QColor(t["text_secondary"]))
            painter.drawText(crect, Qt.AlignmentFlag.AlignCenter, c_text)
            right_pad = int(cw) + 18

        f = QFont(option.font)
        f.setPointSizeF(9.5)
        f.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        painter.setFont(f)
        painter.setPen(QColor("#FFFFFF") if selected else QColor(t["text_muted" if muted else "text_primary"]))
        fm = QFontMetrics(f)
        avail_w = max(20, int(pill.width()) - text_left - 2 - right_pad)
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, avail_w)
        painter.drawText(QRectF(pill.left() + text_left, pill.top(), avail_w, pill.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        painter.restore()


class _ContinueCard(QFrame):
    """Compact Cover/Apple Books 'Continue Reading' card."""
    clicked = Signal(str)

    def __init__(self, path: str, title: str, subtitle: str, progress: float, thumb_path: str | None, parent=None):
        super().__init__(parent)
        self.path = path
        self.setFixedSize(268, 92)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hovered = False
        self._title = title
        self._subtitle = subtitle
        self._progress = max(0.0, min(1.0, progress))
        self._pix: QPixmap | None = None
        if thumb_path:
            px = QPixmap(thumb_path)
            if not px.isNull():
                self._pix = px

    def enterEvent(self, ev):
        self._hovered = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self._hovered = False
        self.update()
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.path)
        super().mouseReleaseEvent(ev)

    def paintEvent(self, _ev):
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if current_theme() == "glass" and not self._hovered:
            sheen = QLinearGradient(0, r.top(), 0, r.bottom())
            sheen.setColorAt(0.0, QColor(255, 255, 255, 40))
            sheen.setColorAt(0.45, QColor(40, 44, 60, 120))
            sheen.setColorAt(1.0, QColor(30, 33, 46, 104))
            p.setBrush(QBrush(sheen))
        elif current_theme() == "glass":
            p.setBrush(QColor(70, 76, 98, 150))
        else:
            p.setBrush(QColor(t["card_hover"] if self._hovered else t["card_bg"]))
        if current_theme() == "glass" and not self._hovered:
            p.setPen(QPen(QColor(255, 255, 255, 52), 1.0))
        else:
            p.setPen(QPen(QColor(t["accent"] if self._hovered else t["card_border"]), 1.2 if self._hovered else 1.0))
        p.drawRoundedRect(r, 14, 14)
        if current_theme() == "glass":
            p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
            p.drawLine(QPointF(r.left() + 16, r.top() + 1.0), QPointF(r.right() - 16, r.top() + 1.0))

        # Mini cover on left
        cov = QRectF(10, 9, 52, 74)
        clip = QPainterPath()
        clip.addRoundedRect(cov, 8, 8)
        p.save()
        p.setClipPath(clip)
        p.fillRect(cov, QColor(t["placeholder_bg"]))
        if self._pix is not None:
            sc = self._pix.scaled(52, 74, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                  Qt.TransformationMode.SmoothTransformation)
            sx = max(0, (sc.width() - 52) // 2)
            sy = max(0, (sc.height() - 74) // 2)
            p.drawPixmap(cov.toRect(), sc, QRect(sx, sy, 52, 74))
        p.restore()

        # Right metadata
        tx = 74
        tw = self.width() - tx - 12
        f_t = QFont(self.font())
        f_t.setPointSizeF(9.5)
        f_t.setWeight(QFont.Weight.DemiBold)
        p.setFont(f_t)
        fm_t = QFontMetrics(f_t)
        p.setPen(QColor(t["text_primary"]))
        p.drawText(QRect(tx, 12, tw, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm_t.elidedText(self._title, Qt.TextElideMode.ElideRight, tw))

        f_s = QFont(self.font())
        f_s.setPointSizeF(8.5)
        p.setFont(f_s)
        fm_s = QFontMetrics(f_s)
        p.setPen(QColor(t["text_secondary"]))
        p.drawText(QRect(tx, 33, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm_s.elidedText(self._subtitle, Qt.TextElideMode.ElideRight, tw))

        # Progress bar
        bar_y = 58
        p.setBrush(QColor(t["surface_hover"]))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(tx, bar_y, tw, 4.5), 2.25, 2.25)
        p.setBrush(QColor(t["accent"]))
        p.drawRoundedRect(QRectF(tx, bar_y, max(8.0, tw * self._progress), 4.5), 2.25, 2.25)

        # Resume label
        f_r = QFont(self.font())
        f_r.setPointSizeF(8.5)
        f_r.setWeight(QFont.Weight.DemiBold)
        p.setFont(f_r)
        p.setPen(QColor(t["accent"]))
        p.drawText(QRect(tx, 66, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Resume ›")
        p.end()


class ContinueReadingStrip(QWidget):
    """Horizontal Cover / Apple Books 'Continue Reading' shelf."""
    open_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("continueStrip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 12, 20, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Continue Reading")
        title.setObjectName("stripHeading")
        hdr.addWidget(title)
        self.sub = QLabel("Pick up where you left off")
        self.sub.setObjectName("muted")
        hdr.addWidget(self.sub)
        hdr.addStretch(1)
        lay.addLayout(hdr)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFixedHeight(104)
        self._scroll.setStyleSheet("background: transparent;")

        self._inner = QWidget()
        self._inner.setStyleSheet("background: transparent;")
        self._row = QHBoxLayout(self._inner)
        self._row.setContentsMargins(0, 2, 0, 4)
        self._row.setSpacing(12)
        self._row.addStretch(1)
        self._scroll.setWidget(self._inner)
        lay.addWidget(self._scroll)
        self.hide()

    def set_items(self, items: list[dict]):
        while self._row.count() > 1:
            it = self._row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        if not items:
            self.hide()
            return
        for data in items:
            card = _ContinueCard(data["path"], data["title"], data["subtitle"],
                                 data["progress"], data.get("thumb"))
            card.clicked.connect(self.open_requested.emit)
            self._row.insertWidget(self._row.count() - 1, card)
        self.show()
