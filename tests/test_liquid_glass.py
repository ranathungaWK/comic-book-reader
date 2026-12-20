"""Liquid Glass theme, theme cycling/persistence and ambient cover slideshow checks."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.mkdtemp(prefix="comicreader-glass-test-")
os.environ["COMIC_READER_HOME"] = TMP
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


from comic_reader import theme  # noqa: E402
from comic_reader.store import Store, cache_dir  # noqa: E402

check("four themes available", set(theme.THEMES) == {"reading_room", "glass", "dark", "light"})
check("default theme is Reading Room", Store().setting("theme") == "reading_room", Store().setting("theme"))
check("cycle reading_room -> dark -> light -> glass -> reading_room",
      (theme.next_theme("reading_room"), theme.next_theme("dark"), theme.next_theme("light"), theme.next_theme("glass")) == ("dark", "light", "glass", "reading_room"))
check("unknown theme falls back to reading_room", theme.normalize_theme("neon") == "reading_room")
check("glass stylesheet has transparent panels + glass rules",
      "Liquid Glass" in theme.GLASS_CSS and "transparent" in theme.GLASS_CSS)

# upgrade of an existing config keeps library data and switches to glass once
lib = Path(TMP) / "library.json"
lib.write_text(json.dumps({"folders": ["C:/comics"], "files": [], "books": {"k": {"page": 3}},
                           "settings": {"theme": "light", "sort": "recent"}}), "utf-8")
s = Store(lib)
check("existing install moved to Reading Room", s.setting("theme") == "reading_room")
check("upgrade keeps folders, books and other settings",
      s.data["folders"] == ["C:/comics"] and s.data["books"]["k"]["page"] == 3 and s.setting("sort") == "recent")
s.set_setting("theme", "dark")
s.data["settings"]["theme_user_set"] = True
s.save()
check("later user choice is kept on next start", Store(lib).setting("theme") == "dark")
lib.unlink()

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from comic_reader.backdrop import discover_covers, render_backdrop, CoverBackdropWidget  # noqa: E402
from comic_reader.gdrive_covers import gdrive_thumbs_dir  # noqa: E402

(cache_dir() / "thumbs").mkdir(parents=True, exist_ok=True)
Image.new("RGB", (160, 240), (220, 40, 60)).save(cache_dir() / "thumbs" / "local1.png")
Image.new("RGB", (160, 240), (30, 90, 220)).save(gdrive_thumbs_dir() / "drive1.jpg")
pool = discover_covers()
check("slideshow pool includes local library covers", any(p.endswith("local1.png") for p in pool))
check("slideshow pool includes cached Google Drive covers", any(p.endswith("drive1.jpg") for p in pool))
_, img = render_backdrop(str(gdrive_thumbs_dir() / "drive1.jpg"))
check("backdrop render is blurred RGB image", not img.isNull() and img.width() == 960 and img.height() == 600)

app = QApplication.instance() or QApplication([])
theme.apply_theme(app, "glass")
from comic_reader.main_window import MainWindow  # noqa: E402

store = Store()
win = MainWindow(store)
win.resize(1280, 800)
win.show()


def pump(sec=0.3, until=None):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if until and until():
            return
        time.sleep(0.015)


bd = win.library.backdrop
pump(3, until=lambda: bd._current is not None)
check("glass: backdrop visible", bd.isVisible())
check("glass: slideshow running in library", bd.is_running())
check("glass: first slide rendered", bd._current is not None)

before = bd._current.cacheKey() if bd._current else None
bd.next_slide()
pump(3, until=lambda: bd._mix >= 1.0 and bd._current is not None and bd._current.cacheKey() != before)
check("slideshow advances to next cover with crossfade", bd._current is not None and bd._current.cacheKey() != before)

win.library.set_theme("dark")
pump(0.3)
check("switch to Dark hides backdrop and stops slideshow", not bd.isVisible() and not bd.is_running())
check("theme choice persisted", Store().setting("theme") == "dark", Store().setting("theme"))
win.library._toggle_theme()
pump(0.2)
check("top-bar button cycles Dark -> Light", theme.current_theme() == "light")
win.library._toggle_theme()
pump(0.3)
check("top-bar button cycles Light -> Liquid Glass", theme.current_theme() == "glass" and bd.isVisible())
check("appearance menu reflects Liquid Glass", win._appearance_actions["glass"].isChecked())

sample = ROOT / "samples" / "Sample Comic (CBZ).cbz"
win.open_book(str(sample))
pump(0.4)
check("slideshow pauses while reading", win.stack.currentWidget() is win.reader and not bd.is_running())
win.show_library()
pump(0.4)
check("slideshow resumes back in library", bd.is_running())

win._slideshow_action.setChecked(False)
win._set_slideshow(False)
pump(0.3)
check("Background Slideshow off hides backdrop", not bd.isVisible() and not bd.is_running()
      and Store().setting("slideshow") is False)
win._set_slideshow(True)
pump(0.3)
check("Background Slideshow on restores backdrop", bd.isVisible() and bd.is_running())

win.showMinimized()
pump(0.3)
check("slideshow pauses when window minimized", not bd.is_running())
win.showNormal()
pump(0.3)
check("slideshow resumes when window restored", bd.is_running())

out = ROOT / "test-output"
out.mkdir(exist_ok=True)
win.grab().save(str(out / "liquid_glass_test.png"))
win.close()

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} Liquid Glass checks passed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if passed == len(results) else 1)
