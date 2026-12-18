r"""Google Drive layer tests with the Drive API mocked (no network, no Google account needed).

Run:  .venv\Scripts\python tests\test_gdrive.py
Uses a throw-away data folder, so your real library, token and cache are untouched.
"""
import io
import os
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="comicreader-gdrive-test-")
os.environ["COMIC_READER_HOME"] = TMP

from comic_reader import gdrive, gdrive_desktop  # noqa: E402
from comic_reader.gdrive import (DriveCache, DriveClient, DriveError, DriveItem, MissingCredentialsError,  # noqa: E402
                                 NotSignedInError, OfflineError, filter_items, friendly_error)
from comic_reader.samples import make_cbz  # noqa: E402
from comic_reader.store import Store, book_key, data_dir, gdrive_key  # noqa: E402

FOLDER = "application/vnd.google-apps.folder"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


# ------------------------------------------------------------------ fake Drive API
class FakeRequest:
    def __init__(self, value=None, error=None):
        self.value, self.error = value, error

    def execute(self):
        if self.error:
            raise self.error
        return self.value


class FakeFiles:
    def __init__(self, api):
        self.api = api

    def list(self, **kw):
        self.api.queries.append(kw)
        if self.api.error:
            return FakeRequest(error=self.api.error)
        q = kw["q"]
        pages = self.api.pages_for(q)
        idx = int(kw.get("pageToken") or 0)
        resp = {"files": pages[idx]}
        if idx + 1 < len(pages):
            resp["nextPageToken"] = str(idx + 1)
        return FakeRequest(resp)

    def get_media(self, fileId, **kw):
        return ("media", fileId)


class FakeService:
    def __init__(self, api):
        self.api = api

    def files(self):
        return FakeFiles(self.api)


class FakeApi:
    def __init__(self):
        self.queries = []
        self.error = None
        self.root_pages = [[
            {"id": "fold1", "name": "Comics", "mimeType": FOLDER},
            {"id": "f10", "name": "Saga 10.cbz", "mimeType": "application/octet-stream", "size": "1000"},
            {"id": "doc", "name": "notes.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
            {"id": "gdoc", "name": "Plan.cbz", "mimeType": "application/vnd.google-apps.document"},
        ], [
            {"id": "f2", "name": "Saga 2.cbr", "mimeType": "application/x-rar", "size": "2000",
             "thumbnailLink": "https://example.invalid/thumb"},
            {"id": "pdf", "name": "Watchmen.pdf", "mimeType": "application/pdf", "size": "3000"},
            {"id": "sc", "name": "Batman shortcut.cbz", "mimeType": "application/vnd.google-apps.shortcut",
             "shortcutDetails": {"targetId": "bat", "targetMimeType": "application/zip"}},
            {"id": "sc2", "name": "Linked folder", "mimeType": "application/vnd.google-apps.shortcut",
             "shortcutDetails": {"targetId": "fold2", "targetMimeType": FOLDER}},
            {"id": "epub", "name": "Manga.epub", "mimeType": "application/epub+zip", "size": "10"},
            {"id": "img", "name": "photo.jpg", "mimeType": "image/jpeg"},
        ]]
        self.shared = [[{"id": "sh1", "name": "Shared comic.cb7", "mimeType": "application/x-7z-compressed"}]]
        self.fold1 = [[{"id": "sub", "name": "Vol 1.cbz", "mimeType": "application/zip", "size": "5"}]]

    def pages_for(self, q):
        if q.startswith("sharedWithMe"):
            return self.shared
        if "'fold1' in parents" in q:
            return self.fold1
        return self.root_pages


api = FakeApi()
client = DriveClient(service_factory=lambda: FakeService(api))

# ------------------------------------------------------------------ missing credentials
check("missing client_secret detected", gdrive.find_client_secret() is None)
try:
    DriveClient().sign_in()
    check("sign-in without client_secret raises MissingCredentialsError", False)
except MissingCredentialsError:
    check("sign-in without client_secret raises MissingCredentialsError", True)
except Exception as exc:
    check("sign-in without client_secret raises MissingCredentialsError", False, repr(exc))
check("not signed in without token", DriveClient().load_credentials() is None)
bad = Path(TMP) / "web.json"
bad.write_text('{"web": {"client_id": "x"}}')
check("web client JSON rejected", "Desktop app" in (gdrive.validate_client_secret(bad) or ""))
good = Path(TMP) / "desktop.json"
good.write_text('{"installed": {"client_id": "x.apps.googleusercontent.com", "client_secret": "y"}}')
check("desktop client JSON accepted", gdrive.validate_client_secret(good) is None)
gdrive.install_client_secret(good)
check("chosen client_secret copied into app data", (data_dir() / "client_secret.json").is_file()
      and gdrive.find_client_secret() == data_dir() / "client_secret.json")
(data_dir() / "client_secret.json").unlink()

# ------------------------------------------------------------------ listing / filtering
items = client.list_folder("root")
names = [i.name for i in items]
check("listing follows pagination (2 pages queried)", len([q for q in api.queries if "'root' in parents" in q["q"]]) == 2)
check("folders and comics kept, other files dropped",
      names == ["Comics", "Linked folder", "Batman shortcut.cbz", "Manga.epub", "Saga 2.cbr", "Saga 10.cbz", "Watchmen.pdf"],
      str(names))
check("shortcut resolved to target id", any(i.id == "bat" for i in items))
check("thumbnailLink kept", next(i for i in items if i.id == "f2").thumbnail_link is not None)
check("subfolder listing", [i.name for i in client.list_folder("fold1")] == ["Vol 1.cbz"])
check("shared with me listing", [i.name for i in client.list_shared_with_me()] == ["Shared comic.cb7"])
check("query excludes trashed", all("trashed = false" in q["q"] for q in api.queries))

# ------------------------------------------------------------------ errors
api.error = socket.gaierror("getaddrinfo failed")
try:
    client.list_folder("root")
    check("no network -> OfflineError", False)
except OfflineError as exc:
    check("no network -> OfflineError", "internet" in str(exc))
api.error = None


class RefreshError(Exception):
    pass


check("expired/revoked token -> NotSignedInError", isinstance(friendly_error(RefreshError("invalid_grant")), NotSignedInError))


class Resp:
    status = 401


class HttpError(Exception):
    resp = Resp()


check("HTTP 401 -> NotSignedInError", isinstance(friendly_error(HttpError("unauthorized")), NotSignedInError))

# expired saved token is refreshed
tok = gdrive.token_path()
tok.write_text("{}")
import google.oauth2.credentials as gcreds  # noqa: E402


class FakeCreds:
    valid = False
    expired = True
    refresh_token = "r"

    def refresh(self, _req):
        self.valid = True

    def to_json(self):
        return '{"token": "new"}'


orig = gcreds.Credentials.from_authorized_user_file
gcreds.Credentials.from_authorized_user_file = staticmethod(lambda *_a, **_k: FakeCreds())
try:
    c = DriveClient().load_credentials()
    check("expired token refreshed and saved", c is not None and c.valid and "new" in tok.read_text())
except Exception as exc:
    check("expired token refreshed and saved", False, repr(exc))


def boom(*_a, **_k):
    raise RefreshError("invalid_grant: Token has been expired or revoked.")


gcreds.Credentials.from_authorized_user_file = staticmethod(boom)
try:
    DriveClient().load_credentials()
    check("revoked saved token -> NotSignedInError", False)
except NotSignedInError:
    check("revoked saved token -> NotSignedInError", True)
gcreds.Credentials.from_authorized_user_file = orig
tok.unlink()

# ------------------------------------------------------------------ download to cache
sample = Path(TMP) / "sample.cbz"
make_cbz(sample)
payload = sample.read_bytes()
downloads = []


class FakeDownloader:
    def __init__(self, fh, request, chunksize=None):
        self.fh, self.pos = fh, 0
        downloads.append(request[1])

    def next_chunk(self):
        chunk = payload[self.pos:self.pos + 4096]
        self.fh.write(chunk)
        self.pos += len(chunk)
        done = self.pos >= len(payload)

        class S:
            resumable_progress = self.pos
            total_size = len(payload)
        return S(), done


import googleapiclient.http as ghttp  # noqa: E402
ghttp.MediaIoBaseDownload = FakeDownloader

item = DriveItem("driveID123", "Saga 2.cbz", "application/zip", len(payload))
progress = []
path = client.download(item, progress=lambda a, b: progress.append((a, b)))
cache = DriveCache()
check("download saved under gdrive_cache/<file id>/<name>",
      path.exists() and path.parent.name == "driveID123" and path.read_bytes() == payload, str(path))
check("download reports progress", progress and progress[-1][0] == len(payload))
client.download(item)
check("second open uses cached copy (no re-download)", downloads == ["driveID123"], str(downloads))

# progress keyed by Drive file id
store = Store()
store.set_progress(path, 5, 12)
store.add_bookmark(path, 5, "Drive mark")
check("progress keyed by Drive file id", book_key(path) == gdrive_key("driveID123")
      and "gdrive:driveID123" in store.data["books"], str(list(store.data["books"])))
cache.clear(include_pinned=True)
check("cache cleared", cache.cached_path("driveID123") is None)
path2 = client.download(item)
check("progress + bookmarks survive cache clear + re-download",
      Store().book(path2).get("page") == 5 and Store().bookmarks(path2)[0]["name"] == "Drive mark")

# pins and limit
for fid in ("a", "b", "c"):
    p = cache.path_for(fid, f"{fid}.cbz")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * (600 * 1024))
    time.sleep(0.05)
cache.set_pinned("a", True)
cache.enforce_limit(1)      # 1 MB limit, unpinned b + c = 1.2 MB -> oldest unpinned (b) evicted
check("cache limit evicts oldest unpinned", cache.cached_path("b") is None and cache.cached_path("c") is not None
      and cache.cached_path("a") is not None)
cache.clear()
check("clear cache keeps 'Keep offline' comics", cache.cached_path("a") is not None and cache.cached_path("c") is None)

# ------------------------------------------------------------------ desktop detection (no crash)
try:
    found = gdrive_desktop.find_my_drive()
    check("Drive for desktop detection runs", isinstance(found, list),
          f"installed={gdrive_desktop.is_installed()} running={gdrive_desktop.is_running()} found={[str(f) for f in found]}")
except Exception as exc:
    check("Drive for desktop detection runs", False, repr(exc))

# ------------------------------------------------------------------ GUI with mocked client
try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    from comic_reader.main_window import MainWindow
    from comic_reader.theme import apply_dark_theme

    app = QApplication.instance() or QApplication([])
    apply_dark_theme(app)
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    QMessageBox.information = staticmethod(lambda *a, **k: None)

    def pump(seconds=0.2, until=None):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            if until and until():
                return True
            time.sleep(0.01)
        return until() if until else True

    win = MainWindow(Store())
    win.resize(1280, 860)
    win.show()
    pump(0.3)
    lib = win.library
    drive = lib.drive
    drive.client = client
    lib.show_google_drive()
    pump(0.2)
    check("sidebar Google Drive entry shows Drive screen", lib.showing_drive() and lib.stack.currentWidget() is drive)
    check("missing client_secret shows setup message", "set up" in drive.status.text().lower(), drive.status.text()[:60])
    gdrive.install_client_secret(good)
    drive.update_state()
    check("signed-out state shows Sign in", "not signed in" in drive.status.text().lower())
    drive._signed_in = True
    drive.items = []
    drive.reload()
    pump(3, until=lambda: drive.list.count() > 0)
    check("Drive screen lists mocked folder", drive.list.count() == 7, f"{drive.list.count()} items")

    saga = next(i for i in drive.items if i.id == "f2")
    saga = DriveItem("f2", "Saga 2.cbz", "application/zip", len(payload))
    drive.open_item(saga)
    pump(5, until=lambda: win.stack.currentWidget() is win.reader and win.reader.source is not None)
    opened = win.reader.book_path
    check("opening Drive comic downloads and opens it in reader",
          opened is not None and book_key(opened) == "gdrive:f2" and win.reader.page_count() == 12, str(opened))
    win.reader.go_to(3)
    win.show_library()
    pump(0.3)
    check("Drive comic progress saved by file id", Store().book("gdrive:f2").get("page") == 3,
          str(Store().book("gdrive:f2")))
    check("back from reader returns to Drive screen", lib.stack.currentWidget() is drive)
    win.grab().save(str(ROOT / "test-output" / "gdrive.png"))
    lib.shelves.setCurrentRow(0)
    pump(0.2)
    check("back to local library", not lib.showing_drive() and lib.stack.currentWidget() in (lib.grid, lib.empty),
          f"items={lib.grid.count()}")
    win.close()
    pump(0.3)
except Exception as exc:
    import traceback
    traceback.print_exc()
    check("gui", False, repr(exc))

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} Google Drive checks passed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
