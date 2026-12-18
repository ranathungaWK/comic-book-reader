"""Google Drive screen: Apple iPadOS + Cover styled Drive browser with partial cover loading."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QProgressDialog,
                               QPushButton, QVBoxLayout, QWidget)

from .gdrive import (DriveCache, DriveClient, DriveError, DownloadCancelled, MissingCredentialsError,
                     NotSignedInError, OfflineError, client_secret_locations, human_size,
                     install_client_secret)
from .gdrive_covers import CoverLoader
from .imaging import decode_image
from .store import Store, gdrive_key
from .ui_kit import (ROLE_CARD_META, ComicCardDelegate, make_apple_folder_pixmap,
                     make_apple_placeholder)
from .workers import WorkerSignals


class DriveWorker(QRunnable):
    """Like workers.Worker, but reports the exception object itself (so its type can be checked)."""

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args
        self.signals = WorkerSignals()
        self.setAutoDelete(False)

    def run(self):
        try:
            res = self.fn(*self.args)
        except Exception as exc:
            try:
                self.signals.error.emit(exc)
            except RuntimeError:
                pass
            return
        try:
            self.signals.result.emit(res)
        except RuntimeError:
            pass


ROLE_ITEM = Qt.ItemDataRole.UserRole
SHARED_ID = "__shared__"

SETUP_STEPS = """
<div style="font-size:18px; font-weight:700; margin-bottom:8px;">Set up Google Drive Access</div>
<p style="line-height:1.45;">Comic Reader needs a Google Cloud <b>OAuth client</b> file before it can sign in to your Google Drive.
You only do this once:</p>
<ol style="line-height:1.55;">
<li>Open <a href="https://console.cloud.google.com/">console.cloud.google.com</a> and sign in with your Google account.</li>
<li>Create a project (top bar project picker &gt; <b>New project</b>), e.g. "Comic Reader".</li>
<li>Go to <b>APIs &amp; Services &gt; Library</b>, search for <b>Google Drive API</b> and click <b>Enable</b>.</li>
<li>Go to <b>Google Auth Platform</b> (OAuth consent screen). Choose user type <b>External</b>, fill in the
app name and your email, and under <b>Audience &gt; Test users</b> add your own Google account.</li>
<li>Go to <b>Clients</b> (APIs &amp; Services &gt; Credentials) &gt; <b>Create client</b>, choose
application type <b>Desktop app</b>, and click <b>Create</b>.</li>
<li>Click <b>Download JSON</b>. Then use <b>Choose File…</b> below to select it
(it is copied into your app data folder).</li>
</ol>
<p style="line-height:1.45;">While the consent screen is in "Testing" mode, Google may show an "unverified app" warning:
click <b>Continue</b> (it is your own app). Comic Reader only asks for <i>read-only</i> access to Drive.</p>
<p style="opacity:0.7; font-size:12px;">Looked for client_secret.json in:<br>{locations}</p>
"""


class CredentialsDialog(QDialog):
    """Explains how to create client_secret.json and lets the user pick the downloaded file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Google Drive Setup")
        self.resize(620, 500)
        self.installed = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(16)
        label = QLabel(SETUP_STEPS.format(locations="<br>".join(str(p) for p in client_secret_locations())))
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(label, 1)
        row = QHBoxLayout()
        choose = QPushButton("Choose File…")
        choose.setObjectName("primary")
        choose.clicked.connect(self._choose)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(choose)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select the downloaded OAuth client JSON", "",
                                              "JSON files (*.json);;All files (*)")
        if not path:
            return
        try:
            dest = install_client_secret(path)
        except DriveError as exc:
            QMessageBox.warning(self, "Not a Desktop app client", str(exc))
            return
        self.installed = True
        QMessageBox.information(self, "Google Drive setup", f"Saved to:\n{dest}\n\nYou can now click Sign in.")
        self.accept()


class _DownloadSignals(QObject):
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(object)


class DownloadThread(QThread):
    def __init__(self, client: DriveClient, item, parent=None):
        super().__init__(parent)
        self.client, self.item = client, item
        self.cancel = threading.Event()
        self.signals = _DownloadSignals()

    def run(self):
        try:
            path = self.client.download(self.item, progress=lambda a, b: self.signals.progress.emit(a, b),
                                        cancel=self.cancel)
            self.signals.done.emit(path)
        except Exception as exc:
            self.signals.failed.emit(exc)


class _AuthThread(QThread):
    done = Signal(object)     # None on success, else the exception

    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client

    def run(self):
        try:
            self.client.sign_in()
            self.done.emit(None)
        except Exception as exc:
            self.done.emit(exc)


class GoogleDriveView(QWidget):
    open_requested = Signal(str)
    library_changed = Signal()
    covers_changed = Signal()

    def __init__(self, store: Store, placeholder: QIcon, parent=None, client: DriveClient | None = None):
        super().__init__(parent)
        self.store = store
        self.client = client or DriveClient()
        self.cache = DriveCache()
        self.placeholder = placeholder
        self.folder_icon = self._folder_icon()
        self.stack_path: list[tuple[str, str]] = [("root", "My Drive")]
        self.items = []
        self._workers: set = set()
        self._thumb_pending: set[str] = set()
        self._thumbs: dict[str, QIcon] = {}
        self._badges: dict[str, QIcon] = {}
        self.covers = CoverLoader(self.client)
        self.cover_pool = QThreadPool(self)
        self.cover_pool.setMaxThreadCount(4)
        self._list_seq = 0
        self._download: DownloadThread | None = None
        self._auth: _AuthThread | None = None
        self._signed_in = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self._build_ui()
        self.update_state()

    # ------------------------------------------------------------------ UI
    @staticmethod
    def _folder_icon() -> QIcon:
        return QIcon(make_apple_folder_pixmap())

    def _button(self, text, slot, primary=False, obj_name=None):
        b = QPushButton(text)
        if primary:
            b.setObjectName("primary")
        elif obj_name:
            b.setObjectName(obj_name)
        b.clicked.connect(lambda *_: slot())
        return b

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Clean Apple Sub-Header Bar (Navigation + Segmented Control + Account/Actions)
        nav = QWidget()
        nav.setObjectName("subBar")
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(18, 9, 16, 9)
        nl.setSpacing(10)

        self.up_btn = self._button("‹ Back", self.go_up)
        nl.addWidget(self.up_btn)

        # iOS-style Segmented Control for My Drive / Shared with me
        seg = QWidget()
        seg.setObjectName("segmentedContainer")
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)
        self.my_drive_btn = self._button("My Drive", lambda: self.go_root("root", "My Drive"), obj_name="segBtn")
        self.shared_btn = self._button("Shared with me", lambda: self.go_root(SHARED_ID, "Shared with me"), obj_name="segBtn")
        seg_lay.addWidget(self.my_drive_btn)
        seg_lay.addWidget(self.shared_btn)
        nl.addWidget(seg)

        self.path_label = QLabel("My Drive")
        self.path_label.setObjectName("muted")
        nl.addWidget(self.path_label, 1)

        self.account_label = QLabel("")
        self.account_label.setObjectName("countPill")
        self.account_label.hide()
        nl.addWidget(self.account_label)

        self.sign_in_btn = self._button("Sign In", self.sign_in, primary=True)
        self.sign_out_btn = self._button("Sign Out", self.sign_out)
        self.refresh_btn = self._button("↻", self.reload, obj_name="iconBtn")
        self.refresh_btn.setToolTip("Refresh Google Drive folder")
        self.cache_btn = self._button("Cache…", self.cache_menu_popup)
        for b in (self.sign_in_btn, self.sign_out_btn, self.refresh_btn, self.cache_btn):
            nl.addWidget(b)
        root.addWidget(nav)

        self.status = QLabel("")
        self.status.setObjectName("empty")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.status.linkActivated.connect(lambda _l: self.sign_in())
        root.addWidget(self.status, 1)

        self.list = QListWidget()
        self.list.setObjectName("comicGrid")
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(160, 232))
        self.list.setGridSize(QSize(ComicCardDelegate.CARD_W, ComicCardDelegate.CARD_H))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(True)
        self.list.setSpacing(4)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._card_delegate = ComicCardDelegate(self.list)
        self.list.setItemDelegate(self._card_delegate)
        self.list.itemActivated.connect(self._activate)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        root.addWidget(self.list, 1)
        root.setStretch(1, 1)
        root.setStretch(2, 1)
        self._sync_segment()

    def _sync_segment(self):
        root_id = self.stack_path[0][0] if self.stack_path else "root"
        self.my_drive_btn.setProperty("active", root_id != SHARED_ID)
        self.shared_btn.setProperty("active", root_id == SHARED_ID)
        for b in (self.my_drive_btn, self.shared_btn):
            b.style().unpolish(b)
            b.style().polish(b)

    def refresh_theme(self):
        self._badges.clear()
        self.list.viewport().update()

    # ------------------------------------------------------------------ state
    def update_state(self, message: str | None = None):
        """Show the right screen for: missing client secret / signed out / signed in."""
        if not DriveClient.has_client_secret():
            self._signed_in = False
            self._show_message(
                "<div style='font-size:19px; font-weight:700; margin-bottom:10px;'>Google Drive isn't set up yet</div>"
                "<a href='setup'>Set up Google Drive access</a> (one-time, about 5 minutes), then sign in.<br><br>"
                "Or click <b>Drive Folder</b> in the top bar if you use Google Drive for desktop."
            )
            try:
                self.status.linkActivated.disconnect()
            except RuntimeError:
                pass
            self.status.linkActivated.connect(lambda _l: self.setup_credentials())
        elif not self._signed_in:
            self._signed_in = self.client.is_signed_in()
            if not self._signed_in:
                self._show_message(
                    "<div style='font-size:19px; font-weight:700; margin-bottom:10px;'>Sign in to Google Drive</div>"
                    "You're not signed in to Google Drive.<br><br><a href='signin'>Sign in now</a>"
                )
                try:
                    self.status.linkActivated.disconnect()
                except RuntimeError:
                    pass
                self.status.linkActivated.connect(lambda _l: self.sign_in())
        self.sign_in_btn.setVisible(not self._signed_in)
        self.sign_out_btn.setVisible(self._signed_in)
        self.refresh_btn.setEnabled(self._signed_in)
        if self._signed_in and self.client.account:
            self.account_label.setText(self.client.account)
            self.account_label.show()
        else:
            self.account_label.hide()
        if self._signed_in:
            self.status.hide()
            self.list.show()
            if message is None and not self.items:
                self.reload()
        if message:
            self._show_message(message)

    def _show_message(self, html: str):
        self.status.setText(html)
        self.status.show()
        self.list.hide()

    def activate(self):
        """Called when the user selects Google Drive in the sidebar."""
        self.update_state()

    # ------------------------------------------------------------------ credentials / auth
    def setup_credentials(self) -> bool:
        dlg = CredentialsDialog(self)
        dlg.exec()
        self.update_state()
        return dlg.installed

    def sign_in(self):
        if not DriveClient.has_client_secret():
            if not self.setup_credentials() or not DriveClient.has_client_secret():
                return
        if self._auth is not None and self._auth.isRunning():
            return
        self._show_message(
            "<div style='font-size:18px; font-weight:600; margin-bottom:8px;'>Waiting for Google sign-in…</div>"
            "Finish signing in using your browser, then return here."
        )
        self._auth = _AuthThread(self.client, self)
        self._auth.done.connect(self._signed_in_result)
        self._auth.start()

    def _signed_in_result(self, err):
        if err is None:
            self._signed_in = True
            self.items = []
            self.update_state()
            self._run(self.client.account_email, self._account_loaded)
        else:
            self._signed_in = False
            self.update_state()
            self._error(err, "Sign-in failed")

    def _account_loaded(self, email):
        if email:
            self.account_label.setText(email)
            self.account_label.show()
        else:
            self.account_label.hide()

    def sign_out(self):
        if QMessageBox.question(self, "Sign out", "Sign out of Google Drive? Downloaded comics stay cached; "
                                "your reading progress is kept.") != QMessageBox.StandardButton.Yes:
            return
        self._run(self.client.sign_out, lambda _r: self._after_sign_out())

    def _after_sign_out(self):
        self._signed_in = False
        self.items = []
        self.list.clear()
        self.update_state()

    # ------------------------------------------------------------------ browsing
    def go_root(self, fid: str, name: str):
        self.stack_path = [(fid, name)]
        self._sync_segment()
        self.reload()

    def go_up(self):
        if len(self.stack_path) > 1:
            self.stack_path.pop()
            self._sync_segment()
            self.reload()

    def reload(self):
        if not self._signed_in:
            self.update_state()
            return
        self._sync_segment()
        crumb = "  ›  ".join(n for _i, n in self.stack_path)
        self.up_btn.setEnabled(len(self.stack_path) > 1)
        fid = self.stack_path[-1][0]
        self._list_seq += 1
        seq = self._list_seq
        self.path_label.setText(crumb + "   ·   Loading…")
        fn = (lambda: self.client.list_shared_with_me()) if fid == SHARED_ID else (lambda: self.client.list_folder(fid))
        self._run(fn, lambda items: self._listed(seq, items), lambda err: self._list_failed(seq, err))

    def _drive_meta(self, it, has_cover: bool = False) -> dict:
        if it.is_folder:
            return {
                "key": it.id,
                "title": it.name,
                "subtitle": "Folder",
                "is_folder": True,
                "fit_contain": True,
            }
        info = self.store.book(gdrive_key(it.id))
        cached = self.cache.cached_path(it.id) is not None
        pinned = self.cache.is_pinned(it.id)
        progress = None
        badge_text = None
        badge_kind = "muted"
        if info.get("read"):
            badge_text = "✓"
            badge_kind = "green"
        elif info.get("page", 0) > 0:
            pg = info["page"] + 1
            pages = info.get("pages") or 0
            if pages > 0:
                progress = min(0.99, max(0.03, pg / pages))
                badge_text = f"{round(pg * 100 / pages)}%"
                badge_kind = "muted"
        elif pinned and cached:
            badge_text = "Offline"
            badge_kind = "green"
        elif cached:
            badge_text = "Cached"
            badge_kind = "muted"

        return {
            "key": it.id,
            "title": it.name,
            "subtitle": self._file_caption(it),
            "progress": progress,
            "badge_text": badge_text,
            "badge_kind": badge_kind,
            "hover_label": "Read" if cached else "Open",
            "fit_contain": not has_cover,
        }

    def _listed(self, seq, items):
        if seq != self._list_seq:
            return
        self.items = items
        crumb = "  ›  ".join(n for _i, n in self.stack_path)
        self.path_label.setText(f"{crumb}   ·   {len(items)} item" + ("" if len(items) == 1 else "s"))
        self.list.clear()
        self.status.hide()
        self.list.show()
        for it in items:
            lw = QListWidgetItem()
            lw.setData(ROLE_ITEM, it)
            if it.is_folder:
                lw.setIcon(self.folder_icon)
                lw.setText(it.name)
                lw.setData(ROLE_CARD_META, self._drive_meta(it, has_cover=False))
            else:
                has_thumb = it.id in self._thumbs
                lw.setIcon(self._thumbs.get(it.id, self.placeholder))
                lw.setText(f"{it.name}\n{self._file_caption(it)}")
                lw.setData(ROLE_CARD_META, self._drive_meta(it, has_cover=has_thumb))
                if not has_thumb:
                    self._queue_thumb(it)
            lw.setToolTip(it.name)
            self.list.addItem(lw)
        if not items:
            self._show_message("No comic files or folders here.")

    def _file_caption(self, it) -> str:
        bits = [human_size(it.size)]
        if self.cache.cached_path(it.id):
            bits.append("Offline" if self.cache.is_pinned(it.id) else "Cached")
        info = self.store.book(gdrive_key(it.id))
        if info.get("read"):
            bits.append("✓ Read")
        elif info.get("page", 0) > 0:
            bits.append(f"Pg {info['page'] + 1}" + (f"/{info['pages']}" if info.get("pages") else ""))
        return " · ".join(b for b in bits if b)

    def refresh_captions(self):
        for i in range(self.list.count()):
            lw = self.list.item(i)
            it = lw.data(ROLE_ITEM)
            if it is not None and not it.is_folder:
                lw.setText(f"{it.name}\n{self._file_caption(it)}")
                meta = lw.data(ROLE_CARD_META) or {}
                lw.setData(ROLE_CARD_META, self._drive_meta(it, has_cover=not meta.get("fit_contain", True)))

    def _list_failed(self, seq, err):
        if seq != self._list_seq:
            return
        if isinstance(err, NotSignedInError):
            self._signed_in = False
        self._error(err, "Couldn't load Google Drive")

    def _activate(self, lw):
        it = lw.data(ROLE_ITEM)
        if it is None:
            return
        if it.is_folder:
            self.stack_path.append((it.id, it.name))
            self.reload()
        else:
            self.open_item(it)

    # ------------------------------------------------------------------ thumbnails
    def _badge(self, it) -> QIcon:
        """Placeholder for comics whose cover could not be read: sleek Apple card with file type."""
        ext = (it.ext.lstrip(".") or "file").upper()
        if ext not in self._badges:
            self._badges[ext] = QIcon(make_apple_placeholder(badge=ext))
        return self._badges[ext]

    def _queue_thumb(self, it):
        if it.id in self._thumb_pending:
            return
        self._thumb_pending.add(it.id)
        seq = self._list_seq
        w = DriveWorker(self.covers.load, it)
        self._workers.add(w)
        w.signals.result.connect(lambda data, it=it, seq=seq: self._thumb_ready(it, data, seq))
        w.signals.error.connect(lambda _e, it=it, seq=seq: self._thumb_ready(it, None, seq))
        w.signals.result.connect(lambda _r, w=w: self._workers.discard(w))
        w.signals.error.connect(lambda _e, w=w: self._workers.discard(w))
        self.cover_pool.start(w)

    def _thumb_ready(self, it, data, seq):
        fid = it.id
        self._thumb_pending.discard(fid)
        if seq != self._list_seq:
            return
        if not data:
            self._set_icon(fid, self._badge(it), has_cover=False)
            return
        img = decode_image(data)
        if img.isNull():
            self._set_icon(fid, self._badge(it), has_cover=False)
            return
        self._thumbs[fid] = QIcon(QPixmap.fromImage(img))
        self._set_icon(fid, self._thumbs[fid], has_cover=True)
        self._card_delegate.trigger_fade_in(fid)
        self.covers_changed.emit()

    def _set_icon(self, fid, icon, has_cover: bool = True):
        for i in range(self.list.count()):
            lw = self.list.item(i)
            it = lw.data(ROLE_ITEM)
            if it is not None and it.id == fid:
                lw.setIcon(icon)
                lw.setData(ROLE_CARD_META, self._drive_meta(it, has_cover=has_cover))

    # ------------------------------------------------------------------ opening / downloading
    def open_item(self, it):
        cached = self.cache.cached_path(it.id)
        if cached is not None:
            self.cache.touch(it.id)
            self.open_requested.emit(str(cached))
            return
        if self._download is not None and self._download.isRunning():
            return
        dlg = QProgressDialog(f"Downloading {it.name}…", "Cancel", 0, 1000, self)
        dlg.setWindowTitle("Google Drive")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        t = DownloadThread(self.client, it, self)
        self._download = t

        def on_progress(done, total):
            if total > 0:
                dlg.setValue(int(done * 1000 / total))
                dlg.setLabelText(f"Downloading {it.name}…\n{human_size(done)} of {human_size(total)}")
            else:
                dlg.setRange(0, 0)

        def on_done(path):
            dlg.close()
            self._download = None
            self.cache.enforce_limit(self.store.setting("gdrive_cache_limit_mb"), protect={it.id})
            self.refresh_captions()
            self.open_requested.emit(str(path))

        def on_failed(err):
            dlg.close()
            self._download = None
            if not isinstance(err, DownloadCancelled):
                self._error(err, "Download failed", refresh_state=False)

        t.signals.progress.connect(on_progress)
        t.signals.done.connect(on_done)
        t.signals.failed.connect(on_failed)
        dlg.canceled.connect(t.cancel.set)
        t.start()
        dlg.show()

    # ------------------------------------------------------------------ cache options
    def cache_menu_popup(self):
        menu = QMenu(self)
        size = self.cache.size()
        limit = self.store.setting("gdrive_cache_limit_mb")
        info = menu.addAction(f"Cache: {human_size(size)}  (limit {limit} MB)")
        info.setEnabled(False)
        a_limit = menu.addAction("Set cache size limit…")
        a_clear = menu.addAction("Clear cache (keep 'Keep offline' comics)")
        a_clear_all = menu.addAction("Clear cache including 'Keep offline' comics")
        chosen = menu.exec(self.cache_btn.mapToGlobal(self.cache_btn.rect().bottomLeft()))
        if chosen == a_limit:
            mb, ok = QInputDialog.getInt(self, "Cache size limit", "Keep downloaded comics up to (MB):",
                                         int(limit), 50, 1_000_000, 50)
            if ok:
                self.store.set_setting("gdrive_cache_limit_mb", mb)
                self.cache.enforce_limit(mb)
                self.refresh_captions()
        elif chosen in (a_clear, a_clear_all):
            freed = self.cache.clear(include_pinned=chosen == a_clear_all)
            self.refresh_captions()
            QMessageBox.information(self, "Google Drive cache", f"Freed {human_size(freed)}.")

    def _context_menu(self, pos):
        lw = self.list.itemAt(pos)
        it = lw.data(ROLE_ITEM) if lw else None
        if it is None or it.is_folder:
            return
        menu = QMenu(self)
        a_open = menu.addAction("Open")
        cached = self.cache.cached_path(it.id) is not None
        pinned = self.cache.is_pinned(it.id)
        a_pin = menu.addAction("Remove 'Keep offline'" if pinned else "Keep offline")
        a_remove = menu.addAction("Remove download from cache")
        a_remove.setEnabled(cached)
        menu.addSeparator()
        a_read = menu.addAction("Mark as Read")
        a_unread = menu.addAction("Mark as Unread")
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        if chosen == a_open:
            self.open_item(it)
        elif chosen == a_pin:
            self.cache.set_pinned(it.id, not pinned)
            if not pinned and not cached:
                QMessageBox.information(self, "Keep offline", "The comic will be kept offline after it is "
                                        "downloaded (open it once).")
            if pinned:
                self.cache.enforce_limit(self.store.setting("gdrive_cache_limit_mb"))
        elif chosen == a_remove and cached:
            self.cache.set_pinned(it.id, False)
            import shutil
            shutil.rmtree(self.cache.folder_for(it.id), ignore_errors=True)
        elif chosen == a_read:
            self.store.set_read(gdrive_key(it.id), True)
        elif chosen == a_unread:
            self.store.set_read(gdrive_key(it.id), False)
        self.refresh_captions()

    # ------------------------------------------------------------------ helpers
    def _run(self, fn, on_ok, on_err=None, *args):
        w = DriveWorker(fn, *args)
        self._workers.add(w)
        w.signals.result.connect(on_ok)
        w.signals.error.connect(lambda e: (on_err or self._worker_error)(e))
        w.signals.result.connect(lambda _r, w=w: self._workers.discard(w))
        w.signals.error.connect(lambda _e, w=w: self._workers.discard(w))
        self.pool.start(w)

    def _worker_error(self, err):
        self._error(err, "Google Drive")

    def _error(self, err, title, refresh_state=True):
        if isinstance(err, str):
            err = DriveError(err)
        if isinstance(err, MissingCredentialsError):
            self.setup_credentials()
            return
        if isinstance(err, NotSignedInError):
            self._signed_in = False
        msg = str(err)
        if isinstance(err, OfflineError):
            msg += "\n\nComics you chose 'Keep offline' for (or opened before) can still be opened from the cache."
        if refresh_state and not self._signed_in:
            self.update_state()
        QMessageBox.warning(self, title, msg)

    def shutdown(self):
        self.cover_pool.clear()
        self.cover_pool.waitForDone(3000)
        if self._download is not None:
            self._download.cancel.set()
            self._download.wait(3000)
        self.pool.clear()
        self.pool.waitForDone(3000)
