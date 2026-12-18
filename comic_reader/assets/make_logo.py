"""Generates icon.png / icon.ico (run: python make_logo.py)."""
import sys
from pathlib import Path
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

app = QGuiApplication(sys.argv[:1])
S = 512
img = QImage(S, S, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
g = QLinearGradient(0, 0, S, S)
g.setColorAt(0, QColor("#ff6a3d")); g.setColorAt(1, QColor("#c2185b"))
p.setBrush(QBrush(g)); p.setPen(Qt.PenStyle.NoPen)
p.drawRoundedRect(QRectF(16, 16, S - 32, S - 32), 110, 110)
# open comic book: two pages with a spine
page = QColor("#fffaf2")
p.setBrush(page)
left = QPainterPath(); left.moveTo(256, 150); left.cubicTo(200, 120, 140, 120, 96, 140)
left.lineTo(96, 380); left.cubicTo(140, 360, 200, 360, 256, 392); left.closeSubpath()
right = QPainterPath(); right.moveTo(256, 150); right.cubicTo(312, 120, 372, 120, 416, 140)
right.lineTo(416, 380); right.cubicTo(372, 360, 312, 360, 256, 392); right.closeSubpath()
p.drawPath(left); p.drawPath(right)
# comic panels on pages
p.setBrush(QColor("#2b2d42"))
for r in (QRectF(120, 170, 100, 80), QRectF(120, 266, 100, 70), QRectF(292, 170, 100, 80), QRectF(292, 266, 100, 70)):
    p.drawRoundedRect(r, 8, 8)
p.setBrush(QColor("#ffd23f"))
p.drawEllipse(QPointF(350, 210), 22, 22)
p.setPen(QPen(QColor("#d4cbbd"), 4)); p.drawLine(256, 152, 256, 390)
p.end()
out = Path(__file__).parent
img.save(str(out / "icon.png"))
img.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).save(str(out / "icon.ico"), "ICO")
print("ok")
