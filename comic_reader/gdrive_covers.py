"""Comic covers for the Google Drive view without downloading whole comic files.

Order of attempts for each Drive comic (see CoverLoader.load):
  1. the persistent cover cache  %LOCALAPPDATA%/ComicReader/gdrive_thumbs  (keyed by file id +
     modifiedTime), so a cover is fetched from Drive only once;
  2. the downloaded copy in gdrive_cache, if the comic was opened before (read locally);
  3. Drive's own thumbnailLink, when Drive provides one (PDF, some images);
  4. partial download with HTTP Range requests:
       * CBZ/ZIP/EPUB: the end of the file (ZIP directory), then only the cover entry;
       * CBR/RAR: the first 4 MB (8 MB if needed) - enough for the first image(s);
       * CBT/TAR: the first 4 MB (8 MB if needed);
       * CB7/7Z and PDF: the whole file only if it is small (<= 8 MB), else give up.
Images are turned into a small JPEG cover with Pillow and stored in gdrive_thumbs.

Only a 2xx/206 response body is read, and never more than the requested range.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile
import threading
import zlib
from pathlib import Path

from .archive import IMAGE_EXTS, is_image_name, natural_key
from .gdrive import DriveCache, DriveItem, friendly_error
from .store import cache_dir

COVER_W, COVER_H = 320, 480
PREFIX = 4 * 1024 * 1024
PREFIX_MAX = 8 * 1024 * 1024
ZIP_TAIL = 128 * 1024
MAX_COVER_BYTES = 40 * 1024 * 1024
SMALL_WHOLE_FILE = 8 * 1024 * 1024
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def gdrive_thumbs_dir() -> Path:
    home = os.environ.get("COMIC_READER_HOME")
    if home:
        base = Path(home) / "gdrive_thumbs"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "ComicReader" / "gdrive_thumbs"
    base.mkdir(parents=True, exist_ok=True)
    return base


# --------------------------------------------------------------------------- image helpers
def make_cover_jpeg(data: bytes) -> bytes | None:
    """Decode an image and return a small JPEG cover, or None if it is not a readable image."""
    if not data:
        return None
    try:
        from PIL import Image, ImageFile
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        img = Image.open(io.BytesIO(data))
        img.draft("RGB", (COVER_W * 2, COVER_H * 2))
        img.load()
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
        img.thumbnail((COVER_W, COVER_H), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
        return out.getvalue()
    except Exception:
        return None


def _is_cover_candidate(name: str) -> bool:
    return is_image_name(name)


def pick_cover_name(names: list[str]) -> str | None:
    imgs = sorted((n for n in names if _is_cover_candidate(n)), key=natural_key)
    return imgs[0] if imgs else None


# --------------------------------------------------------------------------- ZIP (CBZ/EPUB)
def _find_eocd(tail: bytes) -> int:
    pos = tail.rfind(b"PK\x05\x06")
    while pos >= 0:
        if pos + 22 <= len(tail):
            comment_len = struct.unpack_from("<H", tail, pos + 20)[0]
            if pos + 22 + comment_len == len(tail):
                return pos
        pos = tail.rfind(b"PK\x05\x06", 0, pos)
    return -1


def parse_zip_directory(fetch, size: int):
    """Return list of (name, method, comp_size, local_offset) using Range requests.

    fetch(start, end_inclusive) -> bytes
    """
    tail_len = min(size, ZIP_TAIL)
    tail_start = size - tail_len
    tail = fetch(tail_start, size - 1)
    pos = _find_eocd(tail)
    if pos < 0 and size > tail_len:          # long archive comment: look further back
        tail_len = min(size, 66 * 1024 + ZIP_TAIL)
        tail_start = size - tail_len
        tail = fetch(tail_start, size - 1)
        pos = _find_eocd(tail)
    if pos < 0:
        raise ValueError("not a ZIP file (no end-of-central-directory record)")
    cd_size, cd_offset = struct.unpack_from("<II", tail, pos + 12)
    if cd_offset == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:       # ZIP64
        loc = tail.rfind(b"PK\x06\x07", 0, pos)
        if loc < 0:
            raise ValueError("ZIP64 locator missing")
        z64_off = struct.unpack_from("<Q", tail, loc + 8)[0]
        rec = fetch(z64_off, z64_off + 55)
        cd_size, cd_offset = struct.unpack_from("<QQ", rec, 40)
    if cd_offset >= tail_start:
        cd = tail[cd_offset - tail_start: cd_offset - tail_start + cd_size]
    else:
        cd = fetch(cd_offset, cd_offset + cd_size - 1)
    entries, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        method = struct.unpack_from("<H", cd, p + 10)[0]
        comp_size, _unc = struct.unpack_from("<II", cd, p + 20)
        n_len, x_len, c_len = struct.unpack_from("<HHH", cd, p + 28)
        local_off = struct.unpack_from("<I", cd, p + 42)[0]
        name_raw = cd[p + 46:p + 46 + n_len]
        flags = struct.unpack_from("<H", cd, p + 8)[0]
        try:
            name = name_raw.decode("utf-8" if flags & 0x800 else "cp437")
        except UnicodeDecodeError:
            name = name_raw.decode("utf-8", "replace")
        extra = cd[p + 46 + n_len: p + 46 + n_len + x_len]
        if 0xFFFFFFFF in (comp_size, local_off):
            e = 0
            while e + 4 <= len(extra):
                hid, hlen = struct.unpack_from("<HH", extra, e)
                if hid == 1:
                    vals = extra[e + 4:e + 4 + hlen]
                    o = 0
                    if _unc == 0xFFFFFFFF:
                        o += 8
                    if comp_size == 0xFFFFFFFF:
                        comp_size = struct.unpack_from("<Q", vals, o)[0]
                        o += 8
                    if local_off == 0xFFFFFFFF:
                        local_off = struct.unpack_from("<Q", vals, o)[0]
                    break
                e += 4 + hlen
        entries.append((name, method, comp_size, local_off, flags))
        p += 46 + n_len + x_len + c_len
    return entries


def zip_cover_bytes(fetch, size: int) -> bytes | None:
    entries = parse_zip_directory(fetch, size)
    by_name = {e[0]: e for e in entries}
    candidates = sorted((e for e in entries if _is_cover_candidate(e[0])), key=lambda e: natural_key(e[0]))
    for name, method, comp_size, local_off, flags in candidates[:3]:
        if flags & 1 or comp_size > MAX_COVER_BYTES:
            continue
        head = fetch(local_off, local_off + 29)
        if head[:4] != b"PK\x03\x04":
            continue
        n_len, x_len = struct.unpack_from("<HH", head, 26)
        start = local_off + 30 + n_len + x_len
        if comp_size == 0:
            continue
        raw = fetch(start, start + comp_size - 1)
        try:
            if method == 0:
                data = raw
            elif method == 8:
                data = zlib.decompressobj(-15).decompress(raw)
            else:
                continue
        except zlib.error:
            continue
        if make_cover_jpeg(data):
            return data
    return None


# --------------------------------------------------------------------------- RAR parsing
def _vint(buf: bytes, pos: int):
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise EOFError
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 70:
            raise ValueError("bad vint")


def rar_entries(buf: bytes) -> tuple[str, list[dict]]:
    """List file entries visible in a (possibly truncated) RAR buffer.

    Each entry: name, offset of its data, packed size, stored (bool), directory (bool).
    Returns (format, entries) where format is 'rar4' or 'rar5'.
    """
    if buf.startswith(b"Rar!\x1a\x07\x01\x00"):
        return "rar5", _rar5_entries(buf)
    if buf.startswith(b"Rar!\x1a\x07\x00"):
        return "rar4", _rar4_entries(buf)
    raise ValueError("not a RAR file")


def _rar4_entries(buf: bytes) -> list[dict]:
    out = []
    pos = 7
    n = len(buf)
    while pos + 7 <= n:
        _crc, htype, flags, hsize = struct.unpack_from("<HBHH", buf, pos)
        if hsize < 7:
            break
        if htype == 0x74:                                   # file header
            if pos + 32 > n:
                break
            pack = struct.unpack_from("<I", buf, pos + 7)[0]
            unp_ver = buf[pos + 24]
            method = buf[pos + 25]
            name_size = struct.unpack_from("<H", buf, pos + 26)[0]
            if flags & 0x0100 and pos + 36 <= n:            # 64-bit sizes
                pack |= struct.unpack_from("<I", buf, pos + 32)[0] << 32
            name_off = pos + 32 + (8 if flags & 0x0100 else 0)
            raw = buf[name_off:name_off + name_size]
            if flags & 0x0200 and b"\x00" in raw:           # unicode name
                raw = raw.split(b"\x00", 1)[0]
            name = raw.decode("utf-8" if flags & 0x0200 else "cp437", "replace").replace("\\", "/")
            encrypted = bool(flags & 0x0004)
            out.append({"name": name, "offset": pos + hsize, "size": pack,
                        "stored": method == 0x30 and not encrypted,
                        "dir": (flags & 0x00E0) == 0x00E0, "encrypted": encrypted})
            pos = pos + hsize + pack
            continue
        if htype == 0x7B:                                   # end of archive
            break
        skip = hsize + (struct.unpack_from("<I", buf, pos + 7)[0] if flags & 0x8000 and pos + 11 <= n else 0)
        pos += skip
    return out


def _rar5_entries(buf: bytes) -> list[dict]:
    out = []
    pos = 8
    n = len(buf)
    while pos + 5 <= n:
        try:
            hsize, p = _vint(buf, pos + 4)
            hend = p + hsize
            htype, p = _vint(buf, p)
            hflags, p = _vint(buf, p)
            extra_size = data_size = 0
            if hflags & 0x0001:
                extra_size, p = _vint(buf, p)
            if hflags & 0x0002:
                data_size, p = _vint(buf, p)
            if htype == 5:                                  # end of archive
                break
            if htype in (2, 3):                             # file / service header
                fflags, p = _vint(buf, p)
                _unp, p = _vint(buf, p)
                _attr, p = _vint(buf, p)
                if fflags & 0x0002:
                    p += 4
                if fflags & 0x0004:
                    p += 4
                comp, p = _vint(buf, p)
                _host, p = _vint(buf, p)
                nlen, p = _vint(buf, p)
                name = buf[p:p + nlen].decode("utf-8", "replace").replace("\\", "/")
                method = (comp >> 7) & 7
                if htype == 2 and hend <= n:
                    out.append({"name": name, "offset": hend, "size": data_size,
                                "stored": method == 0, "dir": bool(fflags & 0x0001),
                                "encrypted": False})
            pos = hend + data_size
        except (EOFError, ValueError, struct.error):
            break
    return out


def rar_cover_from_prefix(buf: bytes) -> tuple[bytes | None, bool]:
    """Try to get the cover image from a RAR prefix.

    Returns (image_bytes or None, need_more) where need_more means a larger prefix might help.
    """
    fmt, entries = rar_entries(buf)
    images = [e for e in entries if not e["dir"] and _is_cover_candidate(e["name"])]
    if not images:
        # maybe the archive starts with non-image files; if the prefix ended mid-archive, ask for more
        return None, len(buf) >= PREFIX and not _rar_complete(buf, entries)
    images.sort(key=lambda e: natural_key(e["name"]))
    first = images[0]
    if first["stored"] and first["size"] > 0:
        end = first["offset"] + first["size"]
        if end <= len(buf):
            data = buf[first["offset"]:end]
            if make_cover_jpeg(data):
                return data, False
            return None, False
        return None, end <= PREFIX_MAX
    # compressed first image: leave it to the external tool
    return None, False


def _rar_complete(buf, entries) -> bool:
    return buf.rstrip(b"\x00").endswith(b"\x7b") or False


# --------------------------------------------------------------------------- RAR directory walk
HDR_READ = 1024          # bytes fetched per header while walking the archive
MAX_HEADERS = 20000


def _parse_rar4_header(fetch, pos: int, size: int):
    """Return (htype, flags, hsize, raw_header) for the RAR4 block at pos, or None."""
    buf = fetch(pos, min(size, pos + HDR_READ) - 1)
    if len(buf) < 7:
        return None
    _crc, htype, flags, hsize = struct.unpack_from("<HBHH", buf, 0)
    if hsize < 7:
        return None
    if hsize > len(buf):
        buf = fetch(pos, min(size, pos + hsize) - 1)
    return htype, flags, hsize, buf


def rar_index_remote(fetch, size: int, max_images: int | None = None) -> tuple[str, bytes, list[dict]]:
    """Walk a RAR on Drive by reading only block headers (skipping compressed data).

    Returns (format, main_header_bytes, entries). Each entry has header_offset, header bytes,
    data offset, packed size, stored flag and name.
    With max_images, stops as soon as that many image entries are seen (each header costs one
    network round trip, so walking a whole 300-page archive just for its cover takes minutes).
    """
    def enough() -> bool:
        return max_images is not None and sum(
            1 for e in entries if not e["dir"] and _is_cover_candidate(e["name"])) >= max_images

    sig = fetch(0, min(size, 8) - 1)
    entries: list[dict] = []
    if sig.startswith(b"Rar!\x1a\x07\x01\x00"):
        pos, main, count = 8, b"", 0
        while pos + 5 <= size and count < MAX_HEADERS:
            count += 1
            buf = fetch(pos, min(size, pos + HDR_READ) - 1)
            if len(buf) < 5:
                break
            try:
                hsize, p = _vint(buf, 4)
                hend_rel = p + hsize
                if hend_rel > len(buf):
                    buf = fetch(pos, min(size, pos + hend_rel) - 1)
                htype, p = _vint(buf, p)
                hflags, p = _vint(buf, p)
                extra_size = data_size = 0
                if hflags & 0x0001:
                    extra_size, p = _vint(buf, p)
                if hflags & 0x0002:
                    data_size, p = _vint(buf, p)
                if htype == 1:
                    main = buf[:hend_rel]
                if htype == 5:
                    break
                if htype == 2:
                    fflags, p = _vint(buf, p)
                    _u, p = _vint(buf, p)
                    _a, p = _vint(buf, p)
                    if fflags & 0x0002:
                        p += 4
                    if fflags & 0x0004:
                        p += 4
                    comp, p = _vint(buf, p)
                    _h, p = _vint(buf, p)
                    nlen, p = _vint(buf, p)
                    name = buf[p:p + nlen].decode("utf-8", "replace").replace("\\", "/")
                    entries.append({"name": name, "header_offset": pos, "header": buf[:hend_rel],
                                    "offset": pos + hend_rel, "size": data_size,
                                    "stored": ((comp >> 7) & 7) == 0, "dir": bool(fflags & 0x0001),
                                    "solid": bool(comp & 0x40), "encrypted": False})
                    if enough():
                        break
                pos = pos + hend_rel + data_size
            except (EOFError, ValueError, struct.error, IndexError):
                break
        return "rar5", main, entries
    if not sig.startswith(b"Rar!\x1a\x07\x00"):
        raise ValueError("not a RAR file")
    pos, main, count = 7, b"", 0
    while pos + 7 <= size and count < MAX_HEADERS:
        count += 1
        parsed = _parse_rar4_header(fetch, pos, size)
        if parsed is None:
            break
        htype, flags, hsize, buf = parsed
        if htype == 0x73:
            main = buf[:hsize]
            pos += hsize
            continue
        if htype == 0x7B:
            break
        if htype == 0x74:
            if len(buf) < 32:
                break
            pack = struct.unpack_from("<I", buf, 7)[0]
            method = buf[25]
            name_size = struct.unpack_from("<H", buf, 26)[0]
            if flags & 0x0100 and len(buf) >= 36:
                pack |= struct.unpack_from("<I", buf, 32)[0] << 32
            name_off = 32 + (8 if flags & 0x0100 else 0)
            raw = buf[name_off:name_off + name_size]
            if flags & 0x0200 and b"\x00" in raw:
                raw = raw.split(b"\x00", 1)[0]
            name = raw.decode("utf-8" if flags & 0x0200 else "cp437", "replace").replace("\\", "/")
            entries.append({"name": name, "header_offset": pos, "header": buf[:hsize],
                            "offset": pos + hsize, "size": pack, "stored": method == 0x30,
                            "dir": (flags & 0x00E0) == 0x00E0, "solid": bool(flags & 0x0010),
                            "encrypted": bool(flags & 0x0004)})
            if enough():
                break
            pos = pos + hsize + pack
            continue
        pos += hsize + (struct.unpack_from("<I", buf, 7)[0] if flags & 0x8000 and len(buf) >= 11 else 0)
    return "rar4", main, entries


def _rar4_end_block() -> bytes:
    tail = struct.pack("<BHH", 0x7B, 0x4000, 7)
    return struct.pack("<H", zlib.crc32(tail) & 0xFFFF) + tail


def build_mini_rar(fmt: str, main: bytes, entry: dict, data: bytes) -> bytes:
    """A tiny valid RAR holding just one entry (its original header + compressed bytes)."""
    if fmt == "rar5":
        return b"Rar!\x1a\x07\x01\x00" + main + entry["header"] + data
    main = main or b""
    return b"Rar!\x1a\x07\x00" + main + entry["header"] + data + _rar4_end_block()


def extract_single_entry(mini: bytes) -> bytes | None:
    """Extract the (only) file from a mini RAR using UnRAR / WinRAR / 7-Zip / tar, or rarfile."""
    with tempfile.TemporaryDirectory(dir=cache_dir()) as td:
        arc = Path(td) / "mini.rar"
        arc.write_bytes(mini)
        out = Path(td) / "out"
        out.mkdir()
        for kind, exe in _tool_candidates():
            try:
                if kind == "unrar":
                    subprocess.run([exe, "x", "-inul", "-y", "-o+", "-p-", str(arc), str(out) + os.sep],
                                   capture_output=True, creationflags=_NO_WINDOW, timeout=120)
                elif kind == "7z":
                    subprocess.run([exe, "x", "-y", "-p-", f"-o{out}", str(arc)], capture_output=True,
                                   creationflags=_NO_WINDOW, timeout=120)
                else:
                    subprocess.run([exe, "-xf", str(arc), "-C", str(out)], capture_output=True,
                                   creationflags=_NO_WINDOW, timeout=120)
            except Exception:
                continue
            for f in sorted((p for p in out.rglob("*") if p.is_file()), key=lambda p: p.name):
                data = f.read_bytes()
                if make_cover_jpeg(data):
                    return data
            for p in out.iterdir():
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        try:
            import rarfile
            with rarfile.RarFile(str(arc)) as rf:
                for info in rf.infolist():
                    if not info.isdir():
                        data = rf.read(info)
                        if make_cover_jpeg(data):
                            return data
        except Exception:
            pass
    return None


def rar_cover_remote(fetch, size: int) -> bytes | None:
    """Cover of a RAR on Drive: walk headers, fetch only the cover entry, decode it."""
    fmt, main, entries = rar_index_remote(fetch, size, max_images=3)
    images = sorted((e for e in entries if not e["dir"] and not e["encrypted"] and _is_cover_candidate(e["name"])),
                    key=lambda e: natural_key(e["name"]))
    for e in images[:3]:
        if e["size"] <= 0 or e["size"] > MAX_COVER_BYTES or e["offset"] + e["size"] > size:
            continue
        data = fetch(e["offset"], e["offset"] + e["size"] - 1)
        if e["stored"]:
            if make_cover_jpeg(data):
                return data
            continue
        if e.get("solid") and entries and entries[0] is not e:
            continue                      # solid entries depend on earlier files
        img = extract_single_entry(build_mini_rar(fmt, main, e, data))
        if img:
            return img
    return None


# --------------------------------------------------------------------------- TAR (CBT)
def tar_cover_from_prefix(buf: bytes) -> tuple[bytes | None, bool]:
    try:
        tf = tarfile.open(fileobj=io.BytesIO(buf), mode="r:")
    except tarfile.TarError:
        return None, False
    members = []
    truncated = False
    try:
        for m in tf:
            if m.isfile() and _is_cover_candidate(m.name):
                members.append(m)
    except tarfile.TarError:
        truncated = True
    if not members:
        return None, truncated
    members.sort(key=lambda m: natural_key(m.name))
    for m in members[:3]:
        end = m.offset_data + m.size
        if end > len(buf):
            return None, end <= PREFIX_MAX
        f = tf.extractfile(m)
        data = f.read() if f else b""
        if make_cover_jpeg(data):
            return data, False
    return None, False


# --------------------------------------------------------------------------- external tools
def _tool_candidates() -> list[tuple[str, str]]:
    tools = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            for exe in ("UnRAR.exe", "WinRAR.exe"):
                p = Path(base) / "WinRAR" / exe
                if p.exists():
                    tools.append(("unrar", str(p)))
            p = Path(base) / "7-Zip" / "7z.exe"
            if p.exists():
                tools.append(("7z", str(p)))
    for name, kind in (("unrar", "unrar"), ("7z", "7z"), ("7za", "7z")):
        w = shutil.which(name)
        if w:
            tools.append((kind, w))
    win_tar = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
    if win_tar.exists():
        tools.append(("tar", str(win_tar)))
    elif shutil.which("bsdtar"):
        tools.append(("tar", shutil.which("bsdtar")))
    return tools


def extract_cover_with_tools(prefix: bytes, suffix: str) -> bytes | None:
    """Extract the cover from a truncated archive using UnRAR / 7-Zip / tar (best effort)."""
    with tempfile.TemporaryDirectory(dir=cache_dir()) as td:
        arc = Path(td) / ("part" + suffix)
        arc.write_bytes(prefix)
        out = Path(td) / "out"
        out.mkdir()
        for kind, exe in _tool_candidates():
            try:
                if kind == "unrar":
                    subprocess.run([exe, "x", "-inul", "-y", "-o+", "-p-", str(arc), str(out) + os.sep],
                                   capture_output=True, creationflags=_NO_WINDOW, timeout=120)
                elif kind == "7z":
                    subprocess.run([exe, "x", "-y", "-p-", f"-o{out}", str(arc)], capture_output=True,
                                   creationflags=_NO_WINDOW, timeout=120)
                else:
                    subprocess.run([exe, "-xf", str(arc), "-C", str(out)], capture_output=True,
                                   creationflags=_NO_WINDOW, timeout=120)
            except Exception:
                continue
            files = [p for p in out.rglob("*") if p.is_file() and _is_cover_candidate(p.name)]
            if files:
                files.sort(key=lambda p: natural_key(p.relative_to(out).as_posix()))
                for f in files[:3]:
                    data = f.read_bytes()
                    if make_cover_jpeg(data):
                        return data
            for p in out.iterdir():
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    return None


# --------------------------------------------------------------------------- loader
class RangeClient:
    """Reads byte ranges of a Drive file through alt=media. Tracks how many bytes were read."""

    def __init__(self, session_factory=None):
        self._session_factory = session_factory
        self._local = threading.local()
        self.bytes_read = 0
        self.requests: list[tuple[str, int, int]] = []
        self._lock = threading.Lock()

    def _session(self, client):
        if self._session_factory is not None:
            return self._session_factory()
        s = getattr(self._local, "session", None)
        if s is None:
            from google.auth.transport.requests import AuthorizedSession
            creds = client.load_credentials()
            if creds is None:
                from .gdrive import NotSignedInError
                raise NotSignedInError("Not signed in to Google Drive.")
            s = AuthorizedSession(creds)
            self._local.session = s
        return s

    def fetch(self, client, file_id: str, start: int, end: int) -> bytes:
        if end < start:
            return b""
        url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
        try:
            resp = self._session(client).get(url, params={"alt": "media", "supportsAllDrives": "true"},
                                             headers={"Range": f"bytes={start}-{end}"}, timeout=60, stream=True)
            try:
                if resp.status_code not in (200, 206):
                    err = Exception(f"HTTP {resp.status_code} while reading the file")
                    err.resp = type("R", (), {"status": resp.status_code})()
                    raise err
                want = end - start + 1
                data = resp.raw.read(want) if resp.status_code == 206 else _read_slice(resp, start, want)
            finally:
                resp.close()
        except Exception as exc:
            raise friendly_error(exc)
        with self._lock:
            self.bytes_read += len(data)
            self.requests.append((file_id, start, end))
        return data


def _read_slice(resp, start: int, want: int) -> bytes:
    """Server ignored the Range header: skip to start and read only what is needed."""
    raw = resp.raw
    remaining = start
    while remaining > 0:
        chunk = raw.read(min(remaining, 1024 * 1024))
        if not chunk:
            return b""
        remaining -= len(chunk)
    return raw.read(want)


class CoverLoader:
    """Finds a cover image for a Drive comic with as little network traffic as possible."""

    def __init__(self, client, thumbs_dir: Path | None = None, ranges: RangeClient | None = None,
                 download_cache: DriveCache | None = None):
        self.client = client
        self.dir = Path(thumbs_dir) if thumbs_dir else gdrive_thumbs_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ranges = ranges or RangeClient()
        self.downloads = download_cache or DriveCache()

    def cache_path(self, item: DriveItem) -> Path:
        ident = f"{item.id}|{item.modified or ''}|{(item.size or '')}"
        return self.dir / (hashlib.sha1(ident.encode("utf-8", "replace")).hexdigest()[:24] + ".jpg")

    def cached(self, item: DriveItem) -> bytes | None:
        p = self.cache_path(item)
        try:
            return p.read_bytes() if p.exists() else None
        except OSError:
            return None

    def _store(self, item: DriveItem, jpeg: bytes) -> None:
        p = self.cache_path(item)
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(jpeg)
        os.replace(tmp, p)

    def load(self, item: DriveItem) -> bytes | None:
        """Return JPEG cover bytes, or None if no cover could be obtained."""
        hit = self.cached(item)
        if hit:
            return hit
        data = None
        local = self.downloads.cached_path(item.id)
        if local is not None:
            data = self._from_local_file(local)
        if data is None and item.thumbnail_link:
            try:
                thumb = self.client.fetch_thumbnail(item.thumbnail_link)
            except Exception:
                thumb = None
            if thumb and make_cover_jpeg(thumb):
                data = thumb
        if data is None:
            data = self._from_remote(item)
        jpeg = make_cover_jpeg(data) if data else None
        if jpeg:
            self._store(item, jpeg)
        return jpeg

    @staticmethod
    def _from_local_file(path: Path) -> bytes | None:
        try:
            from .archive import open_source
            with open_source(path) as src:
                return src.read_thumbnail_bytes(0)
        except Exception:
            return None

    def _fetch(self, item, start, end):
        return self.ranges.fetch(self.client, item.id, start, end)

    def _from_remote(self, item: DriveItem) -> bytes | None:
        size = item.size or 0
        if size <= 0:
            return None
        ext = item.ext
        try:
            head = self._fetch(item, 0, min(size, 16) - 1)
            if head.startswith(b"PK"):
                return zip_cover_bytes(lambda a, b: self._fetch(item, a, min(b, size - 1)), size)
            if head.startswith(b"Rar!"):
                return self._rar(item, size, ext)
            if head.startswith(b"%PDF"):
                return self._pdf(item, size)
            if head.startswith(b"7z\xbc\xaf\x27\x1c"):
                if size <= SMALL_WHOLE_FILE:
                    return self._whole_with_tools(item, size, ".7z")
                return None
            # tar has "ustar" at offset 257
            probe = self._fetch(item, 257, min(size, 263) - 1) if size > 263 else b""
            if probe.startswith(b"ustar") or ext in (".cbt", ".tar"):
                return self._tar(item, size)
        except Exception:
            return None
        return None

    def _rar(self, item, size, ext):
        try:
            data = rar_cover_remote(lambda a, b: self._fetch(item, a, min(b, size - 1)), size)
            if data:
                return data
        except Exception:
            pass
        limit = min(size, PREFIX)
        buf = self._fetch(item, 0, limit - 1)
        data, need_more = rar_cover_from_prefix(buf)
        if data:
            return data
        if not need_more and limit < min(size, PREFIX_MAX):
            need_more = True            # compressed first image or unseen entries: try a bigger prefix
        if need_more and limit < min(size, PREFIX_MAX):
            limit = min(size, PREFIX_MAX)
            buf = self._fetch(item, 0, limit - 1)
            data, _ = rar_cover_from_prefix(buf)
            if data:
                return data
        try:
            fmt, entries = rar_entries(buf)
            images = [e for e in entries if _is_cover_candidate(e["name"]) and not e["dir"]]
            if images and images[0]["stored"] and not need_more:
                return None
        except ValueError:
            pass
        return extract_cover_with_tools(buf, ".rar")

    def _tar(self, item, size):
        limit = min(size, PREFIX)
        buf = self._fetch(item, 0, limit - 1)
        data, need_more = tar_cover_from_prefix(buf)
        if data is None and need_more and limit < min(size, PREFIX_MAX):
            buf = self._fetch(item, 0, min(size, PREFIX_MAX) - 1)
            data, _ = tar_cover_from_prefix(buf)
        return data

    def _pdf(self, item, size):
        if size > SMALL_WHOLE_FILE:
            return None
        return self._whole_with_tools(item, size, ".pdf")

    def _whole_with_tools(self, item, size, suffix):
        buf = self._fetch(item, 0, size - 1)
        with tempfile.TemporaryDirectory(dir=cache_dir()) as td:
            p = Path(td) / ("file" + suffix)
            p.write_bytes(buf)
            return self._from_local_file(p)
