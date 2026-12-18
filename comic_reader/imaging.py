"""Image decoding helpers (Qt first, Pillow as a fallback) and automatic border cropping."""
from __future__ import annotations

import io

from PySide6.QtGui import QImage


def autocrop(img, tolerance: int = 28, max_fraction: float = 0.2):
    """Trim uniform borders (white/black margins). Never removes more than max_fraction per side."""
    from PIL import Image, ImageChops
    rgb = img.convert("RGB")
    w, h = rgb.size
    bg = rgb.getpixel((0, 0))
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L")
    bbox = diff.point(lambda v: 255 if v > tolerance else 0).getbbox()
    if not bbox:
        return img
    left, top, right, bottom = bbox
    left = min(left, int(w * max_fraction))
    top = min(top, int(h * max_fraction))
    right = max(right, int(w * (1 - max_fraction)))
    bottom = max(bottom, int(h * (1 - max_fraction)))
    pad = 4
    return img.crop((max(0, left - pad), max(0, top - pad), min(w, right + pad), min(h, bottom + pad)))


def decode_image(data: bytes, crop: bool = False) -> QImage:
    """Decode image bytes into a QImage. Returns a null QImage on failure."""
    if not data:
        return QImage()
    if not crop:
        img = QImage()
        if img.loadFromData(data) and not img.isNull():
            return img
    try:
        from PIL import Image
        pil = Image.open(io.BytesIO(data))
        pil.load()
    except Exception:
        return QImage()
    if crop:
        pil = autocrop(pil)
    pil = pil.convert("RGBA")
    w, h = pil.size
    raw = pil.tobytes("raw", "RGBA")
    return QImage(raw, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
