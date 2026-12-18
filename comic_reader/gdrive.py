"""Google Drive access for Comic Reader (Drive API v3, read-only).

* OAuth: installed-app ("Desktop app") flow. The browser opens for Google sign-in and the
  answer comes back on a loopback address (127.0.0.1). Only the drive.readonly scope is asked for.
* The OAuth client file (client_secret.json, downloaded from Google Cloud Console) is looked up in
  the project folder and in the app data folder (%APPDATA%/ComicReader).
* The user's token is stored in %APPDATA%/ComicReader/gdrive_token.json.
* Downloaded comics are cached in %LOCALAPPDATA%/ComicReader/gdrive_cache/<file id>/<name>.

This module has no Qt dependency so it can be unit-tested with a mocked API.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import ssl
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .archive import COMIC_EXTS, natural_key
from .store import data_dir, gdrive_cache_dir

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
TOKEN_NAME = "gdrive_token.json"
SECRET_NAME = "client_secret.json"
PINS_NAME = "pins.json"
LIST_FIELDS = ("nextPageToken, files(id, name, mimeType, size, thumbnailLink, modifiedTime, "
               "shortcutDetails(targetId, targetMimeType))")
AUTH_TIMEOUT_S = 300


# --------------------------------------------------------------------------- errors
class DriveError(Exception):
    """Base class for errors shown to the user."""


class MissingCredentialsError(DriveError):
    """No client_secret.json was found."""


class NotSignedInError(DriveError):
    """No valid token; the user has to sign in (again)."""


class OfflineError(DriveError):
    """Google Drive could not be reached (no internet / DNS / timeout)."""


class DownloadCancelled(DriveError):
    """The user cancelled a download."""


def friendly_error(exc: Exception) -> DriveError:
    """Turn library/network exceptions into a DriveError with a readable message."""
    if isinstance(exc, DriveError):
        return exc
    name = type(exc).__name__
    text = str(exc)
    network = (OSError, socket.gaierror, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError)
    if isinstance(exc, network) or name in ("ServerNotFoundError", "TransportError", "NewConnectionError",
                                             "MaxRetryError", "ConnectTimeoutError", "ReadTimeoutError"):
        return OfflineError("Can't reach Google Drive. Check your internet connection and try again.")
    if name == "RefreshError" or "invalid_grant" in text:
        return NotSignedInError("Your Google Drive sign-in has expired or was revoked. Please sign in again.")
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status == 401:
        return NotSignedInError("Google Drive rejected the sign-in. Please sign in again.")
    if status == 403 and ("accessNotConfigured" in text or "has not been used" in text or "disabled" in text):
        return DriveError("The Google Drive API is not enabled for this OAuth client. Enable the Google Drive API "
                          "in Google Cloud Console (APIs & Services > Library) and try again.")
    if status == 404:
        return DriveError("This file or folder no longer exists on Google Drive.")
    return DriveError(f"Google Drive error: {text or name}")


# --------------------------------------------------------------------------- credentials files
def project_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def client_secret_locations() -> list[Path]:
    return [data_dir() / SECRET_NAME, project_dir() / SECRET_NAME]


def find_client_secret() -> Path | None:
    for p in client_secret_locations():
        if p.is_file():
            return p
    return None


def validate_client_secret(path) -> str | None:
    """Return an error message if the file is not a Desktop-app OAuth client JSON, else None."""
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return "This file is not a valid JSON file."
    if isinstance(data, dict) and isinstance(data.get("installed"), dict) and data["installed"].get("client_id"):
        return None
    if isinstance(data, dict) and "web" in data:
        return ("This is a 'Web application' OAuth client. Please create an OAuth client of type "
                "'Desktop app' and download that JSON instead.")
    return "This JSON does not look like a Google OAuth client file (no 'installed' section)."


def install_client_secret(src) -> Path:
    """Copy a chosen client_secret JSON into the app data folder as client_secret.json."""
    problem = validate_client_secret(src)
    if problem:
        raise DriveError(problem)
    dest = data_dir() / SECRET_NAME
    if Path(src).resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    return dest


def token_path() -> Path:
    return data_dir() / TOKEN_NAME


# --------------------------------------------------------------------------- items
@dataclass
class DriveItem:
    id: str
    name: str
    mime_type: str
    size: int | None = None
    thumbnail_link: str | None = None
    modified: str | None = None

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @property
    def ext(self) -> str:
        return os.path.splitext(self.name)[1].lower()


def human_size(n) -> str:
    if n is None:
        return ""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "comic"


def _to_item(f: dict) -> DriveItem | None:
    mime = f.get("mimeType", "")
    if mime == SHORTCUT_MIME:          # follow shortcuts to their target
        target = f.get("shortcutDetails") or {}
        if not target.get("targetId"):
            return None
        f = {**f, "id": target["targetId"], "mimeType": target.get("targetMimeType", "")}
        mime = f["mimeType"]
    size = f.get("size")
    return DriveItem(f["id"], f.get("name", ""), mime, int(size) if size is not None else None,
                     f.get("thumbnailLink"), f.get("modifiedTime"))


def filter_items(raw: list[dict]) -> list[DriveItem]:
    """Keep folders and supported comic files; folders first, then natural name order."""
    items = []
    for f in raw:
        it = _to_item(f)
        if it is None:
            continue
        if not it.is_folder and it.mime_type.startswith("application/vnd.google-apps."):
            continue                       # Google Docs/Sheets etc. (folders handled above)
        if it.is_folder or it.ext in COMIC_EXTS:
            items.append(it)
    items.sort(key=lambda i: (not i.is_folder, natural_key(i.name)))
    return items


# --------------------------------------------------------------------------- client
class DriveClient:
    """Thin wrapper around the Drive v3 API. service_factory is injectable for tests."""

    def __init__(self, service_factory=None):
        self._factory = service_factory
        self._creds = None
        self._local = threading.local()
        self._lock = threading.RLock()
        self.account: str | None = None

    # ------------------------------------------------------------- auth
    @staticmethod
    def has_client_secret() -> bool:
        return find_client_secret() is not None

    def has_saved_token(self) -> bool:
        return token_path().is_file()

    def is_signed_in(self) -> bool:
        try:
            return self.load_credentials() is not None
        except DriveError:
            return False

    def load_credentials(self):
        """Load the saved token, refreshing it if expired. Returns None if not signed in."""
        with self._lock:
            if self._creds is not None and self._creds.valid:
                return self._creds
            path = token_path()
            if not path.is_file():
                return None
            try:
                from google.oauth2.credentials import Credentials
                from google.auth.transport.requests import Request
                creds = Credentials.from_authorized_user_file(str(path), SCOPES)
                if not creds.valid:
                    if creds.expired and creds.refresh_token:
                        creds.refresh(Request())
                        self._write_token(creds)
                    else:
                        return None
            except Exception as exc:
                err = friendly_error(exc)
                if isinstance(err, OfflineError):
                    raise err
                raise NotSignedInError("Your saved Google Drive sign-in is no longer valid. Please sign in again.")
            self._creds = creds
            self._local = threading.local()
            return creds

    @staticmethod
    def _write_token(creds) -> None:
        path = token_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(creds.to_json(), "utf-8")
        os.replace(tmp, path)

    def sign_in(self):
        """Run the browser sign-in (blocking; call from a background thread)."""
        secret = find_client_secret()
        if secret is None:
            raise MissingCredentialsError("No Google OAuth client file (client_secret.json) was found.")
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
            flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
            creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=AUTH_TIMEOUT_S,
                                          authorization_prompt_message="",
                                          success_message="Signed in to Comic Reader. You can close this tab.",
                                          access_type="offline", prompt="consent")
        except Exception as exc:
            if "timed out" in str(exc).lower():
                raise DriveError("Sign-in timed out. Please try again and finish signing in in the browser.")
            raise friendly_error(exc)
        if creds is None:
            raise DriveError("Sign-in was not completed.")
        with self._lock:
            self._write_token(creds)
            self._creds = creds
            self._local = threading.local()
        return creds

    def sign_out(self) -> None:
        """Forget the token locally (and try to revoke it at Google if online)."""
        with self._lock:
            creds, self._creds = self._creds, None
            self._local = threading.local()
            path = token_path()
            if creds is None and path.is_file():
                try:
                    from google.oauth2.credentials import Credentials
                    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
                except Exception:
                    creds = None
            if creds is not None:
                try:
                    import requests
                    token = creds.refresh_token or creds.token
                    if token:
                        requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=5)
                except Exception:
                    pass
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            self.account = None

    # ------------------------------------------------------------- service
    def service(self):
        """A Drive service for the current thread (httplib2 connections are not thread-safe)."""
        if self._factory is not None:
            return self._factory()
        creds = self.load_credentials()
        if creds is None:
            raise NotSignedInError("Not signed in to Google Drive.")
        svc = getattr(self._local, "service", None)
        if svc is None:
            from googleapiclient.discovery import build
            svc = build("drive", "v3", credentials=creds, cache_discovery=False)
            self._local.service = svc
        return svc

    def account_email(self) -> str | None:
        try:
            about = self.service().about().get(fields="user(emailAddress,displayName)").execute()
            user = about.get("user", {})
            self.account = user.get("emailAddress") or user.get("displayName")
        except Exception as exc:
            err = friendly_error(exc)
            if isinstance(err, (OfflineError, NotSignedInError)):
                raise err
        return self.account

    # ------------------------------------------------------------- listing
    def _list(self, q: str) -> list[dict]:
        out, token = [], None
        svc = self.service()
        while True:
            try:
                resp = svc.files().list(q=q, spaces="drive", fields=LIST_FIELDS, pageSize=1000,
                                        pageToken=token, orderBy="folder,name_natural",
                                        includeItemsFromAllDrives=True, supportsAllDrives=True).execute()
            except Exception as exc:
                raise friendly_error(exc)
            out.extend(resp.get("files", []))
            token = resp.get("nextPageToken")
            if not token:
                return out

    def list_folder(self, folder_id: str = "root") -> list[DriveItem]:
        fid = folder_id.replace("'", "\\'")
        return filter_items(self._list(f"'{fid}' in parents and trashed = false"))

    def list_shared_with_me(self) -> list[DriveItem]:
        return filter_items(self._list("sharedWithMe = true and trashed = false"))

    # ------------------------------------------------------------- download
    def download(self, item: DriveItem, progress=None, cancel: threading.Event | None = None) -> Path:
        """Download a comic into the cache (returns the cached path; skips download if cached)."""
        cache = DriveCache()
        cached = cache.cached_path(item.id)
        if cached is not None:
            cache.touch(item.id)
            if progress:
                size = cached.stat().st_size
                progress(size, size)
            return cached
        dest = cache.path_for(item.id, item.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        try:
            from googleapiclient.http import MediaIoBaseDownload
            request = self.service().files().get_media(fileId=item.id, supportsAllDrives=True)
            with open(part, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request, chunksize=1024 * 1024)
                done = False
                while not done:
                    if cancel is not None and cancel.is_set():
                        raise DownloadCancelled("Download cancelled.")
                    status, done = downloader.next_chunk()
                    if progress and status is not None:
                        progress(int(status.resumable_progress), int(item.size or status.total_size or 0))
        except Exception as exc:
            part.unlink(missing_ok=True)
            raise friendly_error(exc)
        os.replace(part, dest)
        cache.touch(item.id)
        if progress:
            size = dest.stat().st_size
            progress(size, size)
        return dest

    def fetch_thumbnail(self, link: str) -> bytes | None:
        """Download a Drive thumbnailLink (uses the signed-in session for private files)."""
        try:
            creds = self.load_credentials() if self._factory is None else None
            if creds is not None:
                from google.auth.transport.requests import AuthorizedSession
                resp = AuthorizedSession(creds).get(link, timeout=20)
            else:
                import requests
                resp = requests.get(link, timeout=20)
            if resp.status_code == 200 and resp.content:
                return resp.content
        except Exception:
            pass
        return None


# --------------------------------------------------------------------------- cache
class DriveCache:
    """Downloaded Drive comics: <cache>/<file id>/<name>, with pins in pins.json."""

    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else gdrive_cache_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def folder_for(self, file_id: str) -> Path:
        return self.root / safe_filename(file_id)

    def path_for(self, file_id: str, name: str) -> Path:
        return self.folder_for(file_id) / safe_filename(name)

    def cached_path(self, file_id: str) -> Path | None:
        d = self.folder_for(file_id)
        if not d.is_dir():
            return None
        for f in sorted(d.iterdir()):
            if f.is_file() and not f.name.endswith(".part") and f.suffix.lower() in COMIC_EXTS:
                return f
        return None

    def touch(self, file_id: str) -> None:
        try:
            os.utime(self.folder_for(file_id))
        except OSError:
            pass

    # pins ("Keep offline")
    def _pins_file(self) -> Path:
        return self.root / PINS_NAME

    def pins(self) -> set[str]:
        try:
            return set(json.loads(self._pins_file().read_text("utf-8")))
        except (OSError, ValueError):
            return set()

    def is_pinned(self, file_id: str) -> bool:
        return file_id in self.pins()

    def set_pinned(self, file_id: str, pinned: bool) -> bool:
        with self._lock:
            pins = self.pins()
            if pinned:
                pins.add(file_id)
            else:
                pins.discard(file_id)
            tmp = self._pins_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(pins)), "utf-8")
            os.replace(tmp, self._pins_file())
        return pinned

    # sizes / cleanup
    def _entries(self) -> list[tuple[str, Path, int, float]]:
        out = []
        for d in self.root.iterdir():
            if not d.is_dir():
                continue
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            out.append((d.name, d, size, d.stat().st_mtime))
        return out

    def size(self) -> int:
        return sum(e[2] for e in self._entries())

    def clear(self, include_pinned: bool = False) -> int:
        """Delete cached downloads (keeps 'Keep offline' comics unless include_pinned). Returns bytes freed."""
        freed = 0
        pins = self.pins()
        with self._lock:
            for fid, d, size, _m in self._entries():
                if fid in pins and not include_pinned:
                    continue
                shutil.rmtree(d, ignore_errors=True)
                freed += size
        return freed

    def enforce_limit(self, limit_mb: float, protect: set[str] | None = None) -> int:
        """Evict least-recently-used unpinned downloads until under the limit. Returns bytes freed."""
        limit = int(float(limit_mb) * 1024 * 1024)
        if limit <= 0:
            return 0
        protect = set(protect or ())
        pins = self.pins()
        freed = 0
        with self._lock:
            entries = self._entries()
            total = sum(e[2] for e in entries if e[0] not in pins)
            for fid, d, size, _m in sorted(entries, key=lambda e: e[3]):
                if total <= limit:
                    break
                if fid in pins or fid in protect:
                    continue
                shutil.rmtree(d, ignore_errors=True)
                total -= size
                freed += size
        return freed
