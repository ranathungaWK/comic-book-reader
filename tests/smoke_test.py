r"""Headless smoke test.  Run:  .venv\Scripts\python tests\smoke_test.py

* builds sample comics (CBZ, CBR, CB7, CBT, PDF, EPUB, image folder) in ./samples
* checks every format opens, pages are naturally sorted and decode
* drives the real GUI offscreen: library scan + thumbnails, reader modes, navigation,
  manga mode, fits, zoom, crop, night mode, thumbnail strip, bookmarks, fullscreen and
  persistence of reading progress
Uses a throw-away data folder, so your real library/progress are untouched.
"""
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="comicreader-test-")
os.environ["COMIC_READER_HOME"] = TMP

from PySide6.QtWidgets import QApplication  # noqa: E402

from comic_reader.archive import natural_key, open_source  # noqa: E402
from comic_reader.imaging import decode_image  # noqa: E402
from comic_reader.library import make_thumbnail  # noqa: E402
from comic_reader.main_window import MainWindow  # noqa: E402
from comic_reader.samples import PAGES, make_all  # noqa: E402
from comic_reader.store import Store  # noqa: E402
from comic_reader.theme import apply_dark_theme  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def pump(seconds=0.2, until=None):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return until() if until else True


app = QApplication([])
apply_dark_theme(app)

# ---------------------------------------------------------------- formats
samples_dir = ROOT / "samples"
paths = make_all(samples_dir)
check("natural sort", sorted(["page10.png", "page2.png", "page1.png"], key=natural_key)
      == ["page1.png", "page2.png", "page10.png"])
for kind, path in paths.items():
    try:
        t0 = time.time()
        with open_source(path) as src:
            ok_count = src.page_count == PAGES
            names_ok = kind == "pdf" or (src.pages[0].endswith("page1.png") and src.pages[1].endswith("page2.png")
                                         and src.pages[-1].endswith(f"page{PAGES}.png"))
            first = decode_image(src.read_page(0))
            last = decode_image(src.read_page(PAGES - 1))
            thumb = decode_image(src.read_thumbnail_bytes(0))
        check(f"open {kind}", ok_count and names_ok and not first.isNull() and not last.isNull() and not thumb.isNull(),
              f"{src.kind}, {src.page_count} pages, first {first.width()}x{first.height()}, {time.time() - t0:.2f}s")
        _p, tf, _n = make_thumbnail(str(path))
        check(f"thumbnail {kind}", Path(tf).exists())
    except Exception as exc:
        traceback.print_exc()
        check(f"open {kind}", False, repr(exc))

# ---------------------------------------------------------------- GUI
try:
    store = Store()
    store.add_folder(samples_dir)
    win = MainWindow(store)
    win.resize(1280, 860)
    win.show()
    pump(0.3)
    lib = win.library
    lib.refresh()
    check("library lists all samples", lib.grid.count() == len(paths), f"{lib.grid.count()} items")
    pump(20, until=lambda: lib.pending_thumbnails() == 0)
    check("library thumbnails generated", lib.pending_thumbnails() == 0 and not lib._errors, str(lib._errors))
    lib.search.setText("CB7")
    check("library search", lib.grid.count() == 1)
    lib.search.setText("")

    r = win.reader
    cbz = str(paths["cbz"])
    store.set_setting("view_mode", "single")
    win.open_book(cbz)
    pump(0.2)
    check("reader opens cbz", win.stack.currentWidget() is r and r.page_count() == PAGES)
    check("single page renders", r.page_label is not None and not r.page_label.pixmap().isNull())
    r.next_page(); r.next_page()
    check("next page", r.index == 2, f"index={r.index}")
    r.prev_page()
    check("previous page", r.index == 1)
    r.last_page()
    check("last page", r.index == PAGES - 1)
    r.first_page()

    r.set_view_mode("double")
    pump(0.1)
    check("double: cover alone", r.current_spread() == [0])
    r.next_page()
    check("double: pages 2-3 together", r.current_spread() == [1, 2], str(r.current_spread()))
    r.go_to(6)
    check("double: wide page alone", r.current_spread() == [6], str(r.current_spread()))
    r.go_to(3)
    pix_ltr = r.page_label.pixmap().toImage()
    r.toggle_manga()
    pix_rtl = r.page_label.pixmap().toImage()
    check("manga mode swaps page order", r.manga and pix_ltr.size() == pix_rtl.size() and pix_ltr != pix_rtl)
    r.manga_act.setChecked(True)
    idx = r.index
    r.go_left()
    check("manga: left arrow = next page", r.index > idx, f"{idx}->{r.index}")
    r.toggle_manga()

    for fit in ("page", "width", "height", "original"):
        r.set_fit(fit)
        pump(0.05)
        check(f"fit {fit}", not r.page_label.pixmap().isNull())
    r.set_fit("page")
    w0 = r.page_label.pixmap().width()
    r.zoom_in()
    check("zoom in enlarges page", r.page_label.pixmap().width() > w0)
    r.zoom_reset()

    r.set_view_mode("continuous")
    pump(0.3)
    check("continuous: one label per page", len(r._labels) == PAGES)
    r.go_to(5)
    pump(0.3)
    check("continuous: jump to page 6", r.index == 5 and 5 in r._loaded, f"index={r.index}")
    r.scroll_by(-10 ** 6)
    pump(0.2)
    check("continuous: scroll updates page", r.index == 0, f"index={r.index}")
    r.set_view_mode("single")

    r.toggle_crop(); pump(0.05); r.toggle_crop()
    r.toggle_night(); pump(0.05)
    check("night + crop render", not r.page_label.pixmap().isNull())
    r.toggle_night()

    r.toggle_thumbnails()
    pump(10, until=lambda: r.thumbs.count() == PAGES and not r.thumbs.item(PAGES - 1).icon().pixmap(80, 120).isNull()
         and r._thumb_job is not None and r.thumb_pool.activeThreadCount() == 0)
    check("thumbnail strip", r.thumbs.count() == PAGES)
    r.thumbs.itemClicked.emit(r.thumbs.item(4))
    check("thumbnail click jumps", r.index == 4)
    r.toggle_thumbnails()

    store.add_bookmark(cbz, 4, "Test mark")
    check("bookmark saved", Store().bookmarks(cbz)[0]["name"] == "Test mark")

    win.toggle_fullscreen(); pump(0.2)
    check("fullscreen hides toolbar", r.toolbar.isHidden())
    win.toggle_fullscreen(); pump(0.2)
    check("leave fullscreen", not r.toolbar.isHidden())

    r.go_to(7)
    out = ROOT / "test-output"
    out.mkdir(exist_ok=True)
    win.grab().save(str(out / "reader.png"))
    win.show_library()
    pump(0.2)
    win.grab().save(str(out / "library.png"))
    check("progress persisted", Store().book(cbz).get("page") == 7, str(Store().book(cbz)))

    for kind in ("cbr", "cb7", "cbt", "pdf", "epub", "folder"):
        win.open_book(str(paths[kind]))
        pump(0.1)
        ok = r.source is not None and r.page_count() == PAGES and not r.page_label.pixmap().isNull()
        check(f"reader renders {kind}", ok)
        win.show_library()
    win.close()
    pump(0.2)
except Exception as exc:
    traceback.print_exc()
    check("gui", False, repr(exc))

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} checks passed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
