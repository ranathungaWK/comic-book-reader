"""Library scanning (folders -> books and shelves) and cover thumbnail generation."""
from __future__ import annotations

import hashlib
import io
import os
from dataclasses import dataclass
from pathlib import Path

from .archive import FOLDER_ART, is_comic_file, is_image_name, natural_key, open_source
from .store import book_key, cache_dir

THUMB_W, THUMB_H = 240, 360


@dataclass
class Book:
    path: str
    title: str
    shelf: str       # e.g. "Comics / Batman" (sub-folder path, like Cover's shelves)
    root: str        # library folder the book was found in ("" for standalone files)
    mtime: float


def _shelf_name(root: Path, folder: Path) -> str:
    try:
        rel = folder.relative_to(root)
    except ValueError:
        return folder.name
    parts = [root.name or str(root)] + [p for p in rel.parts if p not in (".", "")]
    return " / ".join(parts)


def scan_root(root) -> list[Book]:
    """Find comics under a library folder. Archives/PDFs are books; so is any folder of images."""
    root = Path(root)
    books: list[Book] = []
    if not root.is_dir():
        return books
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted((d for d in dirnames if not d.startswith(".")), key=natural_key)
        here = Path(dirpath)
        comics = sorted((f for f in filenames if is_comic_file(f)), key=natural_key)
        for f in comics:
            p = here / f
            try:
                mtime = p.stat().st_mtime
            except OSError:
                continue
            books.append(Book(str(p), p.stem, _shelf_name(root, here), str(root), mtime))
        images = [f for f in filenames if is_image_name(f) and f.lower() not in FOLDER_ART]
        if images and not comics:
            # A folder full of images is one book (its sub-folders are treated as chapters).
            parent = here.parent if here != root else here
            books.append(Book(str(here), here.name, _shelf_name(root, parent), str(root), here.stat().st_mtime))
            dirnames[:] = []
    return books


def standalone_book(path) -> Book:
    p = Path(path)
    return Book(str(p), p.stem if p.is_file() else p.name, "Opened files", "", p.stat().st_mtime)


def thumb_file(path) -> Path:
    st = os.stat(path)
    ident = f"{book_key(path)}|{st.st_mtime_ns}|{st.st_size}|v1"
    return cache_dir() / "thumbs" / (hashlib.sha1(ident.encode("utf-8", "replace")).hexdigest()[:24] + ".png")


def make_thumbnail(path):
    """Create (or reuse) a cover thumbnail. Returns (path, thumb_path, page_count_or_None)."""
    out = thumb_file(path)
    if out.exists():
        return path, out, None
    from PIL import Image
    p = Path(path)
    data = None
    if p.is_dir():
        for name in os.listdir(p):
            if name.lower() in FOLDER_ART:
                data = (p / name).read_bytes()
                break
    with open_source(p) as src:
        count = src.page_count
        if data is None:
            data = src.read_thumbnail_bytes(0)
    img = Image.open(io.BytesIO(data))
    img.draft("RGB", (THUMB_W * 2, THUMB_H * 2))   # fast JPEG downscale
    img = img.convert("RGB")
    img.thumbnail((THUMB_W, THUMB_H), Image.LANCZOS)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.png")
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    return path, out, count
