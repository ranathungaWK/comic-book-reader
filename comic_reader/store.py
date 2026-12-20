r"""Persistent storage: library folders, per-book progress/bookmarks and app settings.

Everything lives in one small JSON file under %APPDATA%\ComicReader (or under the folder
named by the COMIC_READER_HOME environment variable, which the tests use).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

APP_NAME = "ComicReader"

DEFAULT_SETTINGS = {
    "view_mode": "single",   # single | double | continuous
    "fit": "page",           # page | width | height | original
    "zoom": 1.0,
    "manga": False,          # default reading direction for books never opened before
    "cover_single": True,    # show the cover on its own in double-page mode
    "crop": False,           # trim uniform page borders
    "night": False,          # dim pages for night reading
    "background": "#121212",
    "show_thumbs": False,
    "page_gap": 8,           # gap between pages in continuous mode (px)
    "sort": "title",
    "geometry": None,
    "gdrive_cache_limit_mb": 2048,
    "theme": "reading_room",         # reading_room | glass (Liquid Glass) | dark | light
    "theme_user_set": False,         # True once the user picks an appearance
    "reading_room_default": True,    # old files are switched to the Reading Room theme once on load
    "slideshow": True,               # Liquid Glass background cover slideshow
}


def data_dir() -> Path:
    home = os.environ.get("COMIC_READER_HOME")
    base = Path(home) if home else Path(os.environ.get("APPDATA") or Path.home() / ".config") / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def cache_dir() -> Path:
    home = os.environ.get("COMIC_READER_HOME")
    if home:
        base = Path(home) / "cache"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / APP_NAME / "cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


def gdrive_cache_dir() -> Path:
    """Folder holding comics downloaded from Google Drive (LOCALAPPDATA/ComicReader/gdrive_cache)."""
    home = os.environ.get("COMIC_READER_HOME")
    if home:
        base = Path(home) / "gdrive_cache"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / APP_NAME / "gdrive_cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


def gdrive_key(file_id: str) -> str:
    """Progress/bookmark key for a Google Drive comic (stable: based on the Drive file id)."""
    return "gdrive:" + str(file_id)


def book_key(path) -> str:
    """Stable dictionary key for a comic path (absolute, case-normalised on Windows).

    Comics downloaded from Google Drive live in <gdrive_cache>/<file id>/<name>, so they are
    keyed by their Drive file id and keep their progress even if the cached copy is cleared.
    """
    s = str(path)
    if s.startswith("gdrive:"):
        return s
    absolute = os.path.abspath(s)
    try:
        rel = os.path.relpath(absolute, str(gdrive_cache_dir()))
    except ValueError:          # different drive on Windows
        rel = ".."
    parts = rel.replace(os.sep, "/").replace(chr(92), "/").split("/")
    if len(parts) >= 2 and parts[0] not in ("..", ".") and not rel.startswith(".."):
        return gdrive_key(parts[0])
    return os.path.normcase(absolute)


class Store:
    """Tiny JSON-backed store. All mutating methods save immediately unless told otherwise."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else data_dir() / "library.json"
        self._lock = threading.RLock()
        self.data = {"folders": [], "files": [], "books": {}, "shelves": [], "settings": dict(DEFAULT_SETTINGS)}
        self.load()

    # ----------------------------------------------------------------- persistence
    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            try:
                self.path.replace(self.path.with_suffix(".corrupt.json"))
            except OSError:
                pass
            return
        self.data["folders"] = [str(f) for f in raw.get("folders", [])]
        self.data["files"] = [str(f) for f in raw.get("files", [])]
        self.data["books"] = dict(raw.get("books", {}))
        self.data["settings"].update(raw.get("settings", {}))
        self.data["shelves"] = [
            {"id": str(sh.get("id")), "name": str(sh.get("name", "Shelf")), "color": str(sh.get("color", "#C0652A")),
             "books": [str(b) for b in sh.get("books", [])]}
            for sh in raw.get("shelves", []) if isinstance(sh, dict) and sh.get("id")]
        if not raw.get("settings", {}).get("reading_room_default"):
            # One-time switch to the Reading Room theme (no white glass glow). Folders, books,
            # shelves and progress are untouched; the user can pick another appearance later.
            self.data["settings"]["theme"] = "reading_room"
            self.data["settings"]["reading_room_default"] = True
            try:
                self.save()
            except OSError:
                pass

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), "utf-8")
            os.replace(tmp, self.path)

    # ----------------------------------------------------------------- settings
    def setting(self, key):
        return self.data["settings"].get(key, DEFAULT_SETTINGS.get(key))

    def set_setting(self, key, value) -> None:
        self.data["settings"][key] = value
        self.save()

    # ----------------------------------------------------------------- library sources
    @property
    def folders(self) -> list[str]:
        return list(self.data["folders"])

    @property
    def files(self) -> list[str]:
        return [f for f in self.data["files"] if os.path.exists(f)]

    def add_folder(self, path) -> bool:
        path = os.path.abspath(str(path))
        if any(book_key(f) == book_key(path) for f in self.data["folders"]):
            return False
        self.data["folders"].append(path)
        self.save()
        return True

    def remove_folder(self, path) -> None:
        self.data["folders"] = [f for f in self.data["folders"] if book_key(f) != book_key(path)]
        self.save()

    def add_file(self, path) -> None:
        path = os.path.abspath(str(path))
        if os.path.isdir(path) or any(book_key(f) == book_key(path) for f in self.data["files"]):
            return
        self.data["files"].append(path)
        self.save()

    # ----------------------------------------------------------------- books
    def book(self, path, create: bool = False) -> dict:
        key = book_key(path)
        info = self.data["books"].get(key)
        if info is None:
            info = {}
            if create:
                self.data["books"][key] = info
        return info

    def set_page_count(self, path, count: int, save: bool = True) -> None:
        info = self.book(path, create=True)
        if info.get("pages") != count:
            info["pages"] = count
            if save:
                self.save()

    def set_progress(self, path, page: int, count: int, finished: bool = False) -> None:
        info = self.book(path, create=True)
        info.update(page=int(page), pages=int(count), last_read=time.time())
        if finished:
            info["read"] = True
        self.save()

    def set_read(self, path, read: bool) -> None:
        info = self.book(path, create=True)
        info["read"] = bool(read)
        if not read:
            info["page"] = 0
        self.save()

    def set_manga(self, path, manga: bool) -> None:
        self.book(path, create=True)["manga"] = bool(manga)
        self.save()

    def toggle_favorite(self, path) -> bool:
        info = self.book(path, create=True)
        info["favorite"] = not info.get("favorite", False)
        self.save()
        return info["favorite"]

    def status(self, path) -> str:
        """'read', 'reading' or 'unread'."""
        info = self.book(path)
        if info.get("read"):
            return "read"
        if info.get("page", 0) > 0:
            return "reading"
        return "unread"

    # ----------------------------------------------------------------- custom shelves
    SHELF_COLORS = ["#C0652A", "#3D7EA6", "#B5473E", "#5E8C4A", "#8A5FA8", "#C79A2B"]

    @property
    def shelves(self) -> list[dict]:
        return self.data["shelves"]

    def shelf(self, shelf_id: str) -> dict | None:
        return next((sh for sh in self.data["shelves"] if sh["id"] == shelf_id), None)

    def create_shelf(self, name: str, color: str | None = None) -> dict:
        name = name.strip() or "Shelf"
        color = color or self.SHELF_COLORS[len(self.data["shelves"]) % len(self.SHELF_COLORS)]
        sh = {"id": f"{int(time.time() * 1000):x}", "name": name, "color": color, "books": []}
        self.data["shelves"].append(sh)
        self.save()
        return sh

    def rename_shelf(self, shelf_id: str, name: str) -> None:
        sh = self.shelf(shelf_id)
        if sh and name.strip():
            sh["name"] = name.strip()
            self.save()

    def set_shelf_color(self, shelf_id: str, color: str) -> None:
        sh = self.shelf(shelf_id)
        if sh:
            sh["color"] = color
            self.save()

    def delete_shelf(self, shelf_id: str) -> None:
        self.data["shelves"] = [sh for sh in self.data["shelves"] if sh["id"] != shelf_id]
        self.save()

    def add_to_shelf(self, shelf_id: str, path) -> bool:
        sh, key = self.shelf(shelf_id), book_key(path)
        if sh is None or key in sh["books"]:
            return False
        sh["books"].append(key)
        self.save()
        return True

    def remove_from_shelf(self, shelf_id: str, path) -> None:
        sh, key = self.shelf(shelf_id), book_key(path)
        if sh and key in sh["books"]:
            sh["books"].remove(key)
            self.save()

    def shelves_of(self, path) -> set[str]:
        key = book_key(path)
        return {sh["id"] for sh in self.data["shelves"] if key in sh["books"]}

    # ----------------------------------------------------------------- bookmarks
    def bookmarks(self, path) -> list[dict]:
        return list(self.book(path).get("bookmarks", []))

    def add_bookmark(self, path, page: int, name: str) -> None:
        marks = self.book(path, create=True).setdefault("bookmarks", [])
        marks.append({"page": int(page), "name": name, "created": time.time()})
        marks.sort(key=lambda m: m["page"])
        self.save()

    def remove_bookmark(self, path, index: int) -> None:
        marks = self.book(path, create=True).setdefault("bookmarks", [])
        if 0 <= index < len(marks):
            marks.pop(index)
            self.save()
