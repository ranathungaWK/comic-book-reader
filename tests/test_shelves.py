r"""Shelves + Reading Room check.  Run:  .venv\Scripts\python tests\test_shelves.py
Drives the real library offscreen with a throw-away data folder and saves screenshots to test-output/."""
import os, sys, tempfile, time
sys.stdout.reconfigure(encoding="utf-8")
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="comicreader-shelves-")
os.environ["COMIC_READER_HOME"] = TMP

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from comic_reader.main_window import MainWindow  # noqa: E402
from comic_reader.shelf_ui import MIME_PATHS  # noqa: E402
from comic_reader.store import Store, book_key  # noqa: E402
from comic_reader.theme import apply_theme, current_theme  # noqa: E402

results = []
def check(name, cond, detail=""):
    results.append(bool(cond)); print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)

def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)

app = QApplication([])
store = Store()
check("new installs use the Reading Room theme", store.setting("theme") == "reading_room")
store.add_folder(str(ROOT / "samples"))
apply_theme(app, store.setting("theme"))
check("Reading Room theme is active", current_theme() == "reading_room")
win = MainWindow(store); win.resize(1280, 760); win.show()
lib = win.library
pump(6)
check("library found the sample comics", len(lib.books) >= 5, str(len(lib.books)))

# store-level shelf behaviour
a = store.create_shelf("DC"); b = store.create_shelf("Marvel")
p0, p1, p2 = (lib.books[i].path for i in range(3))
check("add comic to shelf", store.add_to_shelf(a["id"], p0))
check("adding twice is ignored", not store.add_to_shelf(a["id"], p0))
store.add_to_shelf(a["id"], p1); store.add_to_shelf(b["id"], p0)
check("a comic can be on two shelves", store.shelves_of(p0) == {a["id"], b["id"]})
store2 = Store(store.path)
check("shelves persist to disk", [s["name"] for s in store2.shelves] == ["DC", "Marvel"] and len(store2.shelf(a["id"])["books"]) == 2)

lib._rebuild_shelves(); lib.populate()
names = [lib.shelves.item(i).text() for i in range(lib.shelves.count())]
check("sidebar shows MY SHELVES, both shelves and + New shelf", {"MY SHELVES", "DC", "Marvel", "＋  New shelf"} <= set(names), str(names))
Path(ROOT / "test-output").mkdir(exist_ok=True)
win.grab().save(str(ROOT / "test-output/rr_all.png"))

lib._select_shelf(a["id"]); pump(2)
check("DC shelf lists exactly its 2 comics", lib.grid.count() == 2, str(lib.grid.count()))
check("shelf view turns plank mode on", lib.grid.shelf_mode and lib._card_delegate.shelf_gap > 0)
pump(1.5)
win.grab().save(str(ROOT / "test-output/rr_shelf_dc.png"))

# drag-and-drop onto the sidebar
lib.shelves.setCurrentRow(0); pump(0.3)
row = next(i for i in range(lib.shelves.count()) if (lib.shelves.item(i).data(Qt.ItemDataRole.UserRole + 1) or ("",))[0] == "myshelf"
           and lib.shelves.item(i).data(Qt.ItemDataRole.UserRole + 1)[1] == b["id"])
pos = lib.shelves.visualItemRect(lib.shelves.item(row)).center()
md = QMimeData(); md.setData(MIME_PATHS, p2.encode("utf-8"))
ev = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
lib.shelves.dropEvent(ev)
check("dropping a comic on a shelf adds it", p2 and book_key(p2) in store.shelf(b["id"])["books"])

lib._my_shelf_menu  # exists
store.rename_shelf(b["id"], "Marvel Comics"); store.set_shelf_color(b["id"], "#3D7EA6")
check("rename + recolour", store.shelf(b["id"])["name"] == "Marvel Comics" and store.shelf(b["id"])["color"] == "#3D7EA6")
store.remove_from_shelf(b["id"], p2)
check("remove from shelf", book_key(p2) not in store.shelf(b["id"])["books"])
store.delete_shelf(b["id"]); lib._rebuild_shelves()
check("delete shelf keeps the comics", store.shelf(b["id"]) is None and len(lib.books) >= 5)

# folder shelf also gets planks
for i in range(lib.shelves.count()):
    d = lib.shelves.item(i).data(Qt.ItemDataRole.UserRole + 1)
    if d and d[0] == "shelf":
        lib.shelves.setCurrentRow(i); break
pump(2)
check("folder shelf also stands on planks", lib.grid.shelf_mode)
win.grab().save(str(ROOT / "test-output/rr_shelf_folder.png"))
for t in ("dark", "light", "glass"):
    lib.set_theme(t); pump(0.3)
lib.set_theme("reading_room"); pump(0.3)
check("theme cycle works", current_theme() == "reading_room")
print(f"\n{sum(results)}/{len(results)} checks passed")
os._exit(0 if all(results) else 1)
