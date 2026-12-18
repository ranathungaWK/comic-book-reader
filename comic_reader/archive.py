"""Comic book sources: every supported format behind one small interface.

Supported formats
  * CBZ / ZIP / EPUB (images only) - Python's zipfile
  * CB7 / 7Z                       - py7zr (falls back to Windows' tar.exe)
  * CBR / RAR                      - Windows' built-in tar.exe (bsdtar/libarchive, RAR4 + RAR5),
                                     falling back to rarfile (+ UnRAR/7-Zip if installed)
  * CBT / TAR                      - Python's tarfile
  * PDF                            - PyMuPDF
  * Folders of images              - JPEG, PNG, GIF, BMP, WEBP

The real format is detected from the file signature, so a "CBZ" that is really a RAR still opens.
Pages are ordered with natural sorting (page2 comes before page10).
RAR and 7Z archives are extracted once into a small cache folder (the 8 most recent are kept).
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import zipfile
from pathlib import Path

from .store import cache_dir

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
ZIP_EXTS = {".cbz", ".zip", ".epub"}
RAR_EXTS = {".cbr", ".rar"}
SEVENZ_EXTS = {".cb7", ".7z"}
TAR_EXTS = {".cbt", ".tar"}
PDF_EXTS = {".pdf"}
COMIC_EXTS = ZIP_EXTS | RAR_EXTS | SEVENZ_EXTS | TAR_EXTS | PDF_EXTS
FOLDER_ART = {"folder.jpg", "folder.jpeg", "folder.png"}   # folder thumbnails, never pages
MAX_EXTRACTED = 8

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ArchiveError(Exception):
    """Raised when a comic cannot be opened or contains no pages."""


# --------------------------------------------------------------------------- helpers
def natural_key(text: str):
    """Sort key that orders embedded numbers numerically: page2 < page10."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text.replace("\\", "/").lower())]


def is_image_name(name: str) -> bool:
    norm = name.replace("\\", "/")
    base = norm.rsplit("/", 1)[-1]
    if not base or base.startswith(".") or "__MACOSX/" in norm:
        return False
    return os.path.splitext(base)[1].lower() in IMAGE_EXTS


def is_comic_file(path) -> bool:
    return Path(path).suffix.lower() in COMIC_EXTS


def folder_images(folder: Path, recursive: bool = False) -> list[str]:
    """Image files inside folder as relative POSIX paths, naturally sorted."""
    folder = Path(folder)
    found = []
    if recursive:
        for dirpath, _dirs, filenames in os.walk(folder):
            for f in filenames:
                if is_image_name(f) and f.lower() not in FOLDER_ART:
                    found.append(Path(dirpath, f).relative_to(folder).as_posix())
    else:
        try:
            entries = os.listdir(folder)
        except OSError:
            return []
        found = [f for f in entries if is_image_name(f) and f.lower() not in FOLDER_ART
                 and (folder / f).is_file()]
    return sorted(found, key=natural_key)


def is_image_folder(path) -> bool:
    p = Path(path)
    return p.is_dir() and bool(folder_images(p))


def _tar_exe() -> str | None:
    win = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
    if win.exists():
        return str(win)
    return shutil.which("bsdtar") or shutil.which("tar")


def _run_tar(args: list[str], check: bool = True) -> bytes:
    tar = _tar_exe()
    if not tar:
        raise ArchiveError("tar.exe (built into Windows 10/11) was not found")
    proc = subprocess.run([tar, *args], capture_output=True, creationflags=_NO_WINDOW, timeout=900)
    if check and proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        raise ArchiveError(msg or "tar.exe failed")
    return proc.stdout


def _decode_listing(raw: bytes) -> list[str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("mbcs" if os.name == "nt" else "latin-1", "replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _extract_dir(path: Path) -> Path:
    st = path.stat()
    ident = f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}"
    return cache_dir() / "extracted" / hashlib.sha1(ident.encode("utf-8", "replace")).hexdigest()[:20]


def _prune_extracted(keep: Path) -> None:
    root = keep.parent
    try:
        dirs = sorted((d for d in root.iterdir() if d.is_dir() and d != keep),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in dirs[MAX_EXTRACTED - 1:]:
        shutil.rmtree(old, ignore_errors=True)


# --------------------------------------------------------------------------- sources
class ComicSource:
    """Base class: a list of page names plus a way to read each page's bytes."""

    kind = "comic"

    def __init__(self, path):
        self.path = Path(path)
        self.pages: list[str] = []
        self._lock = threading.RLock()

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def title(self) -> str:
        return self.path.name if self.path.is_dir() else self.path.stem

    def read_page(self, index: int) -> bytes:
        raise NotImplementedError

    def read_thumbnail_bytes(self, index: int = 0) -> bytes:
        """Bytes good enough for a thumbnail (subclasses may return something cheaper)."""
        return self.read_page(index)

    def page_size(self, index: int):
        """(width, height) of a page in pixels, read from the image header when possible."""
        try:
            from PIL import Image
            with Image.open(io.BytesIO(self.read_page(index))) as im:
                return im.size
        except Exception:
            return None

    def close(self) -> None:
        pass

    def _check(self, index: int) -> None:
        if not 0 <= index < len(self.pages):
            raise IndexError(f"page {index} out of range")

    def _require_pages(self) -> None:
        if not self.pages:
            self.close()
            raise ArchiveError(f"No images found in {self.path.name}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FolderSource(ComicSource):
    kind = "folder"

    def __init__(self, path):
        super().__init__(path)
        self.pages = folder_images(self.path) or folder_images(self.path, recursive=True)
        self._require_pages()

    def read_page(self, index):
        self._check(index)
        return (self.path / self.pages[index]).read_bytes()


class ZipSource(ComicSource):
    kind = "zip"

    def __init__(self, path):
        super().__init__(path)
        try:
            self._zip = zipfile.ZipFile(self.path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ArchiveError(f"Cannot open {self.path.name}: {exc}") from exc
        names = [i.filename for i in self._zip.infolist() if not i.is_dir() and is_image_name(i.filename)]
        self.pages = sorted(names, key=natural_key)
        self._require_pages()

    def read_page(self, index):
        self._check(index)
        with self._lock:
            return self._zip.read(self.pages[index])

    def close(self):
        self._zip.close()


class TarSource(ComicSource):
    kind = "tar"

    def __init__(self, path):
        super().__init__(path)
        try:
            self._tar = tarfile.open(self.path)
        except (tarfile.TarError, OSError) as exc:
            raise ArchiveError(f"Cannot open {self.path.name}: {exc}") from exc
        self._members = {m.name: m for m in self._tar.getmembers() if m.isfile() and is_image_name(m.name)}
        self.pages = sorted(self._members, key=natural_key)
        self._require_pages()

    def read_page(self, index):
        self._check(index)
        with self._lock:
            f = self._tar.extractfile(self._members[self.pages[index]])
            return f.read() if f else b""

    def close(self):
        self._tar.close()


class _ExtractingSource(ComicSource):
    """Lists entries cheaply; extracts the whole archive into the cache on the first full read."""

    def __init__(self, path):
        super().__init__(path)
        self._dir = _extract_dir(self.path)
        self._extracted = False
        if self._complete():
            self._load_from_dir()
        else:
            try:
                names = self._list_names()
            except ArchiveError:
                raise
            except Exception as exc:
                raise ArchiveError(f"Cannot open {self.path.name}: {exc}") from exc
            self.pages = sorted((n for n in names if is_image_name(n)), key=natural_key)
        self._require_pages()

    # subclasses implement these three
    def _list_names(self) -> list[str]:
        raise NotImplementedError

    def _extract_all(self, dest: Path) -> None:
        raise NotImplementedError

    def _read_single(self, name: str) -> bytes:
        raise NotImplementedError

    def _complete(self) -> bool:
        return (self._dir / ".complete").exists()

    def _load_from_dir(self) -> None:
        self.pages = folder_images(self._dir, recursive=True)
        self._extracted = True
        try:
            os.utime(self._dir)
        except OSError:
            pass

    def _ensure_extracted(self) -> None:
        if self._extracted:
            return
        with _lock_for(str(self._dir)):
            if not self._complete():
                tmp = self._dir.with_name(self._dir.name + ".part")
                shutil.rmtree(tmp, ignore_errors=True)
                tmp.mkdir(parents=True)
                try:
                    self._extract_all(tmp)
                except ArchiveError:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise
                except Exception as exc:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise ArchiveError(f"Cannot extract {self.path.name}: {exc}") from exc
                if not folder_images(tmp, recursive=True):
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise ArchiveError(f"Could not extract any pages from {self.path.name}")
                shutil.rmtree(self._dir, ignore_errors=True)
                os.replace(tmp, self._dir)
                (self._dir / ".complete").write_text("ok")
                _prune_extracted(self._dir)
        self._load_from_dir()

    def read_page(self, index):
        self._check(index)
        with self._lock:
            self._ensure_extracted()
            self._check(index)
            return (self._dir / self.pages[index]).read_bytes()

    def read_thumbnail_bytes(self, index=0):
        if self._extracted or self._complete():
            return self.read_page(index)
        try:
            data = self._read_single(self.pages[index])
            if data:
                return data
        except Exception:
            pass
        return self.read_page(index)


class SevenZipSource(_ExtractingSource):
    kind = "7z"

    def _list_names(self):
        try:
            import py7zr
            with py7zr.SevenZipFile(self.path, "r") as z:
                return list(z.getnames())
        except Exception:
            return _decode_listing(_run_tar(["-tf", str(self.path)]))

    def _extract_all(self, dest):
        try:
            import py7zr
            with py7zr.SevenZipFile(self.path, "r") as z:
                z.extractall(path=dest)
        except Exception:
            _run_tar(["-xf", str(self.path), "-C", str(dest)], check=False)

    def _read_single(self, name):
        import py7zr
        with tempfile.TemporaryDirectory(dir=cache_dir()) as td:
            with py7zr.SevenZipFile(self.path, "r") as z:
                z.extract(path=td, targets=[name])
            return (Path(td) / name).read_bytes()


class RarSource(_ExtractingSource):
    kind = "rar"

    def _list_names(self):
        try:
            return _decode_listing(_run_tar(["-tf", str(self.path)]))
        except Exception as tar_exc:
            try:
                import rarfile
                with rarfile.RarFile(self.path) as rf:
                    return rf.namelist()
            except Exception:
                raise ArchiveError(f"Cannot read RAR file {self.path.name}: {tar_exc}") from tar_exc

    def _extract_all(self, dest):
        try:
            _run_tar(["-xf", str(self.path), "-C", str(dest)], check=False)
            if folder_images(dest, recursive=True):
                return
        except ArchiveError:
            pass
        import rarfile   # needs UnRAR / 7-Zip for compressed entries
        try:
            with rarfile.RarFile(self.path) as rf:
                rf.extractall(dest)
        except Exception as exc:
            raise ArchiveError(
                f"Cannot extract {self.path.name}. Windows' tar.exe could not read it; installing "
                f"7-Zip or WinRAR may help. ({exc})") from exc

    def _read_single(self, name):
        return _run_tar(["-xOf", str(self.path), name])


class PdfSource(ComicSource):
    kind = "pdf"
    TARGET_WIDTH = 1600    # pages are rendered at roughly this many pixels wide

    def __init__(self, path):
        super().__init__(path)
        try:
            import pymupdf
        except ImportError:   # older PyMuPDF
            import fitz as pymupdf
        self._pm = pymupdf
        try:
            self._doc = pymupdf.open(str(self.path))
        except Exception as exc:
            raise ArchiveError(f"Cannot open PDF {self.path.name}: {exc}") from exc
        self.pages = [f"Page {i + 1}" for i in range(self._doc.page_count)]
        self._require_pages()

    def _zoom(self, rect_width: float, width: int) -> float:
        return max(0.2, min(4.0, width / max(1.0, rect_width)))

    def _render(self, index: int, width: int) -> bytes:
        self._check(index)
        with self._lock:
            page = self._doc.load_page(index)
            z = self._zoom(page.rect.width, width)
            pix = page.get_pixmap(matrix=self._pm.Matrix(z, z), alpha=False)
            return pix.tobytes("png")

    def read_page(self, index):
        return self._render(index, self.TARGET_WIDTH)

    def read_thumbnail_bytes(self, index=0):
        return self._render(index, 360)

    def page_size(self, index):
        with self._lock:
            r = self._doc.load_page(index).rect
        z = self._zoom(r.width, self.TARGET_WIDTH)
        return int(r.width * z), int(r.height * z)

    def close(self):
        try:
            self._doc.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- factory
def _sniff(path: Path) -> str | None:
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError as exc:
        raise ArchiveError(f"Cannot read {path.name}: {exc}") from exc
    if head.startswith(b"PK"):
        return "zip"
    if head.startswith(b"Rar!"):
        return "rar"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if head.startswith(b"%PDF"):
        return "pdf"
    try:
        if tarfile.is_tarfile(path):
            return "tar"
    except OSError:
        pass
    return None


_BY_EXT = {**{e: "zip" for e in ZIP_EXTS}, **{e: "rar" for e in RAR_EXTS},
           **{e: "7z" for e in SEVENZ_EXTS}, **{e: "tar" for e in TAR_EXTS}, ".pdf": "pdf"}
_CLASSES = {"zip": ZipSource, "rar": RarSource, "7z": SevenZipSource, "tar": TarSource, "pdf": PdfSource}


def open_source(path) -> ComicSource:
    """Open any supported comic (file or image folder). Raises ArchiveError on failure."""
    p = Path(path)
    if p.is_dir():
        return FolderSource(p)
    if not p.exists():
        raise ArchiveError(f"File not found: {p}")
    kind = _sniff(p) or _BY_EXT.get(p.suffix.lower())
    if kind not in _CLASSES:
        raise ArchiveError(f"Unsupported file type: {p.name}")
    return _CLASSES[kind](p)
