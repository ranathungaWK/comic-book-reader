r"""Cover fetching for the Google Drive view (no full downloads). Drive is simulated in memory.

Run:  .venv\Scripts\python tests\test_gdrive_covers.py
"""
import io
import os
import shutil
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="comicreader-covers-test-")
os.environ["COMIC_READER_HOME"] = TMP

from comic_reader import gdrive_covers as gc  # noqa: E402
from comic_reader.gdrive import DriveItem  # noqa: E402
from comic_reader.samples import make_cbr, page_image, png_bytes  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


class FakeDrive:
    """Serves byte ranges of in-memory files and counts bytes/requests."""

    def __init__(self):
        self.files = {}
        self.bytes = 0
        self.requests = 0

    def add(self, fid, data):
        self.files[fid] = data

    def fetch(self, client, fid, start, end):
        data = self.files[fid]
        end = min(end, len(data) - 1)
        chunk = data[start:end + 1]
        self.bytes += len(chunk)
        self.requests += 1
        return chunk


class FakeClient:
    def fetch_thumbnail(self, link):
        return None


def big_zip(path_unused=None):
    """A CBZ whose pages are large incompressible images, stored out of order, > 1 MB."""
    import random
    from PIL import Image
    buf = io.BytesIO()
    rnd = random.Random(1)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for i in [10, 3, 2, 1, 11, 4]:
            img = Image.frombytes("RGB", (700, 1000), rnd.randbytes(700 * 1000 * 3))
            b = io.BytesIO()
            img.save(b, "PNG", compress_level=0)
            z.writestr(f"page{i}.png", b.getvalue())
        z.writestr("ComicInfo.xml", "<x/>")
    return buf.getvalue()


def colour_of(jpeg):
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    return im.getpixel((im.width // 2, im.height // 2))


drive = FakeDrive()
ranges = gc.RangeClient.__new__(gc.RangeClient)
loader = gc.CoverLoader(FakeClient(), thumbs_dir=Path(TMP) / "thumbs", ranges=None,
                        download_cache=__import__("comic_reader.gdrive", fromlist=["DriveCache"]).DriveCache(Path(TMP) / "dl"))
loader.ranges.fetch = drive.fetch

# ---------------------------------------------------------------- CBZ via ranges
zdata = big_zip()
drive.add("z1", zdata)
item = DriveItem("z1", "Big.cbz", "application/zip", len(zdata), None, "2026-01-01T00:00:00Z")
drive.bytes = drive.requests = 0
cov = loader.load(item)
check("cbz cover extracted", cov is not None and cov[:2] == b"\xff\xd8", f"zip size {len(zdata)}")
check("cbz: only small ranges read, not the whole file", drive.bytes < len(zdata) * 0.6,
      f"read {drive.bytes} of {len(zdata)} bytes in {drive.requests} requests")

# natural-sort first image is page1 (sample pages have distinct colours)
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w", zipfile.ZIP_DEFLATED) as z:
    for i in [10, 2, 1, 3]:
        z.writestr(f"page{i}.png", png_bytes(page_image(i, 10)))
drive.add("z2", zb.getvalue())
c2 = loader.load(DriveItem("z2", "s.cbz", "application/zip", len(zb.getvalue())))
p1 = page_image(1, 10).convert("RGB").getpixel((400, 600))
got = colour_of(c2) if c2 else None
check("cbz: cover is natural-sort first page (page1)", got is not None and sum(abs(a - b) for a, b in zip(got, p1)) < 30,
      f"{got} vs {p1}")

# ---------------------------------------------------------------- cache hit
before = drive.requests
c3 = loader.load(item)
check("persistent gdrive_thumbs cache hit (no network on second load)", c3 == cov and drive.requests == before,
      f"requests before {before}, after {drive.requests}")
check("cache file written to gdrive_thumbs", loader.cache_path(item).exists())
moved = DriveItem("z1", "Big.cbz", "application/zip", len(zdata), None, "2026-02-02T00:00:00Z")
check("changed modifiedTime invalidates cached cover", loader.cache_path(moved) != loader.cache_path(item))

# ---------------------------------------------------------------- CBR
tools = gc._tool_candidates()
print("RAR tools found:", tools)
rar_cases = [("rar4 stored (synthetic)", None)]
for name in ("stored4", "stored5", "comp4", "comp5", "solid5"):
    if (FIX / f"{name}.rar").exists():
        rar_cases.append((name, FIX / f"{name}.rar"))
for label, path in rar_cases:
    if path is None:
        p = Path(TMP) / "syn.cbr"
        make_cbr(p)
    else:
        p = path
    data = p.read_bytes()
    fid = "r_" + label.split()[0]
    drive.add(fid, data)
    it = DriveItem(fid, "x.cbr", "application/x-rar", len(data))
    drive.bytes = drive.requests = 0
    c = loader.load(it)
    compressed = label.startswith("comp") or label.startswith("solid")
    if compressed and not tools:
        check(f"cbr {label}: no tool available -> graceful None", c is None)
    else:
        check(f"cbr {label}: cover extracted", c is not None, f"read {drive.bytes} of {len(data)} bytes in {drive.requests} requests")

# truncated prefix parsing (stored RAR4/RAR5)
for name in ("stored4", "stored5"):
    if (FIX / f"{name}.rar").exists():
        b = (FIX / f"{name}.rar").read_bytes()
        cov, _ = gc.rar_cover_from_prefix(b[:20000])
        check(f"truncated prefix {name}: first image readable", cov is not None)

# ---------------------------------------------------------------- CBT
tb = io.BytesIO()
with tarfile.open(fileobj=tb, mode="w") as t:
    for i in [3, 1, 2]:
        d = png_bytes(page_image(i, 3))
        info = tarfile.TarInfo(f"p{i}.png")
        info.size = len(d)
        t.addfile(info, io.BytesIO(d))
    pad = b"\0" * 3_000_000          # make the archive bigger than the part we need? keep small content
drive.add("t1", tb.getvalue())
ct = loader.load(DriveItem("t1", "x.cbt", "application/x-tar", len(tb.getvalue())))
p1 = page_image(1, 3).convert("RGB").getpixel((400, 600))
got = colour_of(ct) if ct else None
check("cbt cover extracted (natural-sort first)", got is not None and sum(abs(a - b) for a, b in zip(got, p1)) < 30, f"{got} vs {p1}")

# ---------------------------------------------------------------- failure -> None (UI shows badge)
drive.add("bad", b"Rar!\x1a\x07\x00" + b"\0" * 5000)
cb = loader.load(DriveItem("bad", "broken.cbr", "application/x-rar", 5008))
check("unreadable comic returns None instead of raising", cb is None)

# ---------------------------------------------------------------- downloaded copy used locally
from comic_reader.gdrive import DriveCache  # noqa: E402
dl = loader.downloads
src = Path(TMP) / "syn2.cbr"
make_cbr(src)
dest = dl.path_for("local1", "syn2.cbr")
dest.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(src, dest)
drive.requests = 0
cl = loader.load(DriveItem("local1", "syn2.cbr", "application/x-rar", src.stat().st_size))
check("already-downloaded comic: cover read from local gdrive_cache", cl is not None and drive.requests == 0)

# ---------------------------------------------------------------- UI: no card stuck on '...'
try:
    from PySide6.QtWidgets import QApplication
    from comic_reader.gdrive_view import GoogleDriveView
    from comic_reader.library_view import LibraryView
    from comic_reader.store import Store
    from comic_reader.theme import apply_dark_theme
    app = QApplication.instance() or QApplication([])
    apply_dark_theme(app)
    store = Store()
    lib = LibraryView(store)
    view = lib.drive
    view.covers = loader
    view.resize(1200, 800)
    view.show()
    items = [DriveItem("z2", "Sample Comic With A Very Long Title That Wraps Onto Three Lines Easily.cbz", "application/zip", len(zb.getvalue())),
             DriveItem("bad", "Broken Comic With A Very Long Title That Wraps Onto Three Lines Easily.cbr", "application/x-rar", 5008)]
    view._signed_in = True
    view._list_seq += 1
    view._listed(view._list_seq, items)
    end = time.time() + 15
    while time.time() < end and view._thumb_pending:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    icons = [view.list.item(i).icon().cacheKey() for i in range(view.list.count())]
    check("UI: finished cards are not left on the '...' placeholder",
          view.list.count() == 2 and all(k != view.placeholder.cacheKey() for k in icons))
    check("UI: failed cover shows the file-type badge",
          view.list.item(1).icon().cacheKey() == view._badge(items[1]).cacheKey())
    check("UI: successful cover shown", view.list.item(0).icon().cacheKey() != view._badge(items[0]).cacheKey())
    out = ROOT / "test-output"
    out.mkdir(exist_ok=True)
    view.grab().save(str(out / "gdrive_covers.png"))
    lib.shutdown()
except Exception as exc:
    import traceback
    traceback.print_exc()
    check("ui", False, repr(exc))

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} cover checks passed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
