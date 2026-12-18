"""Generate small sample comics for testing: python -m comic_reader.samples [folder]

Creates the same 12-page comic as CBZ, CB7, CBT, CBR (RAR4, stored), PDF, EPUB and an
image folder. Page file names are page1..page12 so natural sorting is exercised, and page 7
of the CBZ is a wide two-page spread.
"""
from __future__ import annotations

import colorsys
import io
import struct
import sys
import tarfile
import tempfile
import zipfile
import zlib
from pathlib import Path

PAGES = 12


def page_image(n: int, total: int, wide: bool = False):
    from PIL import Image, ImageDraw, ImageFont
    w, h = (1600, 1200) if wide else (800, 1200)
    r, g, b = colorsys.hsv_to_rgb((n / total) % 1.0, 0.45, 0.85)
    img = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, w - 40, h - 40], fill=(int(r * 255), int(g * 255), int(b * 255)), outline=(20, 20, 20), width=8)
    try:
        font = ImageFont.load_default(size=260)
        small = ImageFont.load_default(size=48)
    except TypeError:      # Pillow < 10.1
        font = small = ImageFont.load_default()
    d.text((w / 2, h / 2), str(n), fill=(20, 20, 20), font=font, anchor="mm")
    label = "SPREAD" if wide else ("COVER" if n == 1 else f"page {n} of {total}")
    d.text((w / 2, h - 120), label, fill=(20, 20, 20), font=small, anchor="mm")
    return img


def png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _pages(n: int, spread_at: int | None = None):
    return [(f"page{i}.png", png_bytes(page_image(i, n, wide=(i == spread_at)))) for i in range(1, n + 1)]


def make_cbz(path: Path, n=PAGES):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        for name, data in reversed(_pages(n, spread_at=7)):    # stored out of order on purpose
            z.writestr(name, data)


def make_epub(path: Path, n=PAGES):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
                   'version="2.0"><metadata/><manifest/><spine/></package>')
        for name, data in _pages(n):
            z.writestr("OEBPS/images/" + name, data)


def make_cbt(path: Path, n=PAGES):
    with tarfile.open(path, "w") as t:
        for name, data in _pages(n):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))


def make_cb7(path: Path, n=PAGES):
    import py7zr
    with tempfile.TemporaryDirectory() as td:
        with py7zr.SevenZipFile(path, "w") as z:
            for name, data in _pages(n):
                f = Path(td) / name
                f.write_bytes(data)
                z.write(f, name)


def make_cbr(path: Path, n=PAGES):
    """Hand-written RAR 4 archive with stored (uncompressed) entries - no WinRAR needed."""
    def block(htype: int, flags: int, body: bytes) -> bytes:
        tail = struct.pack("<BHH", htype, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(tail) & 0xFFFF) + tail

    dos_time = ((2024 - 1980) << 25) | (1 << 21) | (1 << 16)
    out = bytearray(b"Rar!\x1a\x07\x00")
    out += block(0x73, 0x0000, struct.pack("<HI", 0, 0))               # main archive header
    for name, data in _pages(n):
        raw = name.encode()
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data) & 0xFFFFFFFF,
                           dos_time, 20, 0x30, len(raw), 0x20) + raw
        out += block(0x74, 0x8000, body) + data                        # file header + data
    out += block(0x7B, 0x4000, b"")                                    # end of archive
    path.write_bytes(bytes(out))


def make_pdf(path: Path, n=PAGES):
    try:
        import pymupdf
    except ImportError:
        import fitz as pymupdf
    doc = pymupdf.open()
    for _name, data in _pages(n):
        page = doc.new_page(width=600, height=900)
        page.insert_image(page.rect, stream=data)
    doc.save(str(path))
    doc.close()


def make_folder(path: Path, n=PAGES):
    path.mkdir(parents=True, exist_ok=True)
    for name, data in _pages(n):
        (path / name).write_bytes(data)


def make_all(dest, n=PAGES) -> dict[str, Path]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    targets = {
        "cbz": (make_cbz, dest / "Sample Comic (CBZ).cbz"),
        "cbr": (make_cbr, dest / "Sample Comic (CBR).cbr"),
        "cb7": (make_cb7, dest / "Sample Comic (CB7).cb7"),
        "cbt": (make_cbt, dest / "Sample Comic (CBT).cbt"),
        "pdf": (make_pdf, dest / "Sample Comic (PDF).pdf"),
        "epub": (make_epub, dest / "Sample Comic (EPUB).epub"),
        "folder": (make_folder, dest / "Sample Comic (image folder)"),
    }
    out = {}
    for kind, (fn, path) in targets.items():
        if not path.exists():
            fn(path, n)
        out[kind] = path
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "samples"
    for kind, p in make_all(folder).items():
        print(f"{kind:7s} {p}")
