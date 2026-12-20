"""Shelf widgets: a comic grid that stands books on wooden planks, and a sidebar that accepts drops."""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QWidget

from .theme import tokens

MIME_PATHS = "application/x-comicreader-paths"
PLANK_GAP = 30        # extra card height under each cover: room for the plank, then the title


CASE_L, CASE_T = 40, 30        # space between the window edge and the books (frame + padding)
FRAME_OUT = 14                 # gap between the window edge and the wooden frame


class _CaseFrame(QWidget):
    """Wooden frame drawn around the shelves. Only the ring paints; the books show through the middle."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _ev):
        w, h = self.width(), self.height()
        p = QPainter(self)
        outer = QRectF(FRAME_OUT, FRAME_OUT - 6, w - 2 * FRAME_OUT, h - 2 * FRAME_OUT + 12)
        inner = QRectF(CASE_L, CASE_T, w - 2 * CASE_L, h - 2 * CASE_T)
        wood = QLinearGradient(0, 0, w, 0)
        wood.setColorAt(0.0, QColor("#6B4426"))
        wood.setColorAt(0.5, QColor("#835532"))
        wood.setColorAt(1.0, QColor("#5E3A1F"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(wood)
        ring = QPainterPath()
        ring.addRoundedRect(outer, 8, 8)
        hole = QPainterPath()
        hole.addRect(inner)
        ring = ring.subtracted(hole)
        p.drawPath(ring)
        p.setClipPath(ring)
        # grain along the frame
        seed = 99
        p.setPen(QPen(QColor(30, 14, 4, 55), 1))
        for _ in range(int(h / 6)):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            y = outer.top() + (seed % int(outer.height()))
            x = outer.left() + (seed >> 9) % 14
            p.drawLine(int(x), int(y), int(x + 6 + (seed >> 5) % 18), int(y))
            p.drawLine(int(outer.right() - x + outer.left()), int(y), int(outer.right() - x + outer.left() - 6 - (seed >> 5) % 18), int(y))
        # bevel: light outer edge, dark inner edge
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(210, 160, 110, 110), 1.5))
        p.drawRoundedRect(outer.adjusted(1, 1, -1, -1), 8, 8)
        p.setPen(QPen(QColor(0, 0, 0, 170), 2))
        p.drawRect(inner)
        p.setClipping(False)
        # inside the case: a soft shadow cast by the frame onto the back wall
        for i, a in enumerate((90, 55, 28, 10)):
            p.setPen(QPen(QColor(0, 0, 0, a), 1))
            p.drawRect(inner.adjusted(i + 2, i + 2, -i - 2, -i - 2))
        p.end()


class ShelfGrid(QListWidget):
    """Comic grid. In shelf mode every row of books stands on a wooden plank."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shelf_mode = False
        self.cover_w, self.cover_h = 160, 232
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self._case = _CaseFrame(self)
        self._case.hide()
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.viewport().update())

    def set_shelf_mode(self, on: bool, delegate, card_w: int, card_h: int):
        self.shelf_mode = on
        delegate.shelf_gap = PLANK_GAP if on else 0
        self.setGridSize(QSize(card_w, card_h + (PLANK_GAP if on else 0)))
        self.setViewportMargins(CASE_L if on else 0, CASE_T if on else 0, CASE_L if on else 0, CASE_T if on else 0)
        self._case.setVisible(on)
        self._place_case()
        self.viewport().update()

    def _place_case(self):
        vp = self.viewport().geometry()
        self._case.setGeometry(0, 0, vp.right() + 1 + CASE_L, self.height())
        self._case.raise_()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_case()

    # drag payload: the comic paths, as plain data
    def mimeData(self, items):
        md = QMimeData()
        md.setData(MIME_PATHS, "\n".join(it.data(Qt.ItemDataRole.UserRole) for it in items).encode("utf-8"))
        return md

    def mimeTypes(self):
        return [MIME_PATHS]

    # ------------------------------------------------------------------ painting
    def paintEvent(self, ev):
        if self.shelf_mode:
            self._paint_planks()
        super().paintEvent(ev)

    def _paint_planks(self):
        """Back wall and one board per row, including empty rows, so the case always fills the window."""
        w, h = self.viewport().width(), self.viewport().height()
        pitch = self.gridSize().height() or (self.cover_h + PLANK_GAP + 60)
        off = self.verticalScrollBar().value()
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        wall = QLinearGradient(0, 0, w, 0)
        wall.setColorAt(0.0, QColor("#33210F"))
        wall.setColorAt(0.5, QColor("#3D2813"))
        wall.setColorAt(1.0, QColor("#33210F"))
        p.fillRect(self.viewport().rect(), wall)
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))            # back-panel seams
        for x in range(60, w, 120):
            p.drawLine(x, 0, x, h)
        k = 0
        while k * pitch - off < h:
            top = k * pitch - off
            k += 1
            base = top + 12 + self.cover_h + 3          # where the books touch the board
            ceil = QLinearGradient(0, top, 0, top + 46)  # shade under the board above
            ceil.setColorAt(0.0, QColor(0, 0, 0, 110))
            ceil.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(0, top, w, 46), ceil)
            floor = QLinearGradient(0, top, 0, base)
            floor.setColorAt(0.0, QColor(0, 0, 0, 0))
            floor.setColorAt(1.0, QColor(0, 0, 0, 80))
            p.fillRect(QRectF(0, top, w, base - top), floor)
            # board: lit top lip, thick front face, shadow beneath
            p.fillRect(QRectF(0, base, w, 4), QColor("#B98150"))
            face = QLinearGradient(0, base + 4, 0, base + 18)
            face.setColorAt(0.0, QColor("#7A4C28"))
            face.setColorAt(1.0, QColor("#46290F"))
            p.fillRect(QRectF(0, base + 4, w, 14), face)
            p.fillRect(QRectF(0, base + 17, w, 1), QColor(0, 0, 0, 120))
            seed = ((k + 3) * 2654435761) & 0xFFFFFFFF      # fixed grain so it never shimmers
            p.setPen(QPen(QColor(25, 12, 4, 55), 1))
            x = 0
            while x < w:
                seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
                x += 10 + seed % 36
                y = base + 6 + (seed >> 8) % 10
                p.drawLine(x, y, x + 14 + (seed >> 4) % 36, y)
            sh = QLinearGradient(0, base + 18, 0, base + 18 + 22)
            sh.setColorAt(0.0, QColor(0, 0, 0, 130))
            sh.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(0, base + 18, w, 22), sh)
        p.end()


class ShelfSidebar(QListWidget):
    """Sidebar list. Comics dragged from the grid can be dropped onto a custom shelf."""

    books_dropped = Signal(str, list)       # shelf id, comic paths

    def __init__(self, parent=None):
        super().__init__(parent)
        self.drop_row = -1
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

    def _target(self, ev):
        it = self.itemAt(ev.position().toPoint())
        data = it.data(Qt.ItemDataRole.UserRole + 1) if it else None
        if data and data[0] == "myshelf":
            return self.row(it), data[1]
        return -1, None

    def _set_drop_row(self, row: int):
        if row != self.drop_row:
            self.drop_row = row
            self.viewport().update()

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasFormat(MIME_PATHS):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        row, sid = self._target(ev)
        self._set_drop_row(row)
        if sid:
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragLeaveEvent(self, ev):
        self._set_drop_row(-1)
        super().dragLeaveEvent(ev)

    def dropEvent(self, ev):
        _row, sid = self._target(ev)
        self._set_drop_row(-1)
        if not sid or not ev.mimeData().hasFormat(MIME_PATHS):
            ev.ignore()
            return
        paths = bytes(ev.mimeData().data(MIME_PATHS)).decode("utf-8").split("\n")
        ev.acceptProposedAction()
        self.books_dropped.emit(sid, [p for p in paths if p])
