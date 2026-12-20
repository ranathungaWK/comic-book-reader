"""Apple iOS / iPadOS-inspired Liquid Glass, Dark & Light themes with layered surfaces and sleek scrollbars."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

THEMES: dict[str, dict[str, str]] = {
    "reading_room": {
        "name": "reading_room",
        "canvas": "#14100D",
        "sidebar": "#1B1511",
        "topbar": "#1B1511",
        "subbar": "#1F1814",
        "surface": "#2A211B",
        "surface_hover": "#352A22",
        "surface_active": "#40332A",
        "input_bg": "#241C17",
        "border": "#3A2E25",
        "border_subtle": "rgba(243, 235, 221, 0.06)",
        "border_strong": "rgba(243, 235, 221, 0.12)",
        "text_primary": "#F3EBDD",
        "text_secondary": "#BFB1A0",
        "text_muted": "#8A7D6E",
        "accent": "#C0652A",
        "accent_hover": "#D4742F",
        "accent_pressed": "#A5531F",
        "accent_soft": "rgba(192, 101, 42, 0.20)",
        "gold": "#F2B84B",
        "green": "#7DBB6A",
        "red": "#E5604F",
        "card_bg": "#1F1814",
        "card_hover": "#2A211B",
        "card_border": "#3A2E25",
        "placeholder_bg": "#2A211B",
        "placeholder_border": "#3A2E25",
        "menu_bg": "#241C17",
        "scroll_handle": "rgba(243, 235, 221, 0.18)",
        "scroll_handle_hover": "rgba(243, 235, 221, 0.32)",
        "hud_bg": "rgba(27, 21, 17, 240)",
        "hud_border": "rgba(243, 235, 221, 0.14)",
        "pill_bg": "rgba(20, 15, 12, 204)",
    },
    "dark": {
        "name": "dark",
        "canvas": "#0E0E10",
        "sidebar": "#161619",
        "topbar": "#141417",
        "subbar": "#18181C",
        "surface": "#222227",
        "surface_hover": "#2C2C32",
        "surface_active": "#36363E",
        "input_bg": "#1F1F24",
        "border": "#2A2A30",
        "border_subtle": "rgba(255, 255, 255, 0.08)",
        "border_strong": "rgba(255, 255, 255, 0.16)",
        "text_primary": "#F5F5F7",
        "text_secondary": "#A1A1AA",
        "text_muted": "#71717A",
        "accent": "#0A84FF",
        "accent_hover": "#3399FF",
        "accent_pressed": "#006EE6",
        "accent_soft": "rgba(10, 132, 255, 0.18)",
        "gold": "#FFD60A",
        "green": "#30D158",
        "red": "#FF453A",
        "card_bg": "#18181C",
        "card_hover": "#202026",
        "card_border": "#2B2B32",
        "placeholder_bg": "#1E1E24",
        "placeholder_border": "#2E2E36",
        "menu_bg": "#1F1F24",
        "scroll_handle": "rgba(255, 255, 255, 0.20)",
        "scroll_handle_hover": "rgba(255, 255, 255, 0.36)",
        "hud_bg": "rgba(20, 20, 24, 240)",
        "hud_border": "rgba(255, 255, 255, 34)",
        "pill_bg": "rgba(16, 16, 20, 204)",
    },
    "light": {
        "name": "light",
        "canvas": "#F5F5F7",
        "sidebar": "#ECECF0",
        "topbar": "#FAFAFC",
        "subbar": "#F1F1F5",
        "surface": "#FFFFFF",
        "surface_hover": "#EAEAEF",
        "surface_active": "#DFDFE6",
        "input_bg": "#E8E8EE",
        "border": "#D8D8DF",
        "border_subtle": "rgba(0, 0, 0, 0.08)",
        "border_strong": "rgba(0, 0, 0, 0.16)",
        "text_primary": "#1D1D1F",
        "text_secondary": "#5E5E66",
        "text_muted": "#86868B",
        "accent": "#007AFF",
        "accent_hover": "#0066D6",
        "accent_pressed": "#0055B3",
        "accent_soft": "rgba(0, 122, 255, 0.12)",
        "gold": "#E5A100",
        "green": "#28CD41",
        "red": "#FF3B30",
        "card_bg": "#FFFFFF",
        "card_hover": "#F0F0F5",
        "card_border": "#DDDDE4",
        "placeholder_bg": "#E8E8EE",
        "placeholder_border": "#D2D2DC",
        "menu_bg": "#FFFFFF",
        "scroll_handle": "rgba(0, 0, 0, 0.22)",
        "scroll_handle_hover": "rgba(0, 0, 0, 0.38)",
        "hud_bg": "rgba(24, 24, 28, 238)",
        "hud_border": "rgba(255, 255, 255, 36)",
        "pill_bg": "rgba(20, 20, 24, 198)",
    },
    "glass": {
        "name": "glass",
        "canvas": "#08090D",
        "sidebar": "rgba(22, 24, 34, 143)",
        "topbar": "rgba(22, 24, 34, 143)",
        "subbar": "rgba(22, 24, 34, 120)",
        "surface": "rgba(38, 42, 56, 112)",
        "surface_hover": "rgba(255, 255, 255, 28)",
        "surface_active": "rgba(255, 255, 255, 42)",
        "input_bg": "rgba(255, 255, 255, 20)",
        "border": "rgba(255, 255, 255, 41)",
        "border_subtle": "rgba(255, 255, 255, 0.10)",
        "border_strong": "rgba(255, 255, 255, 0.20)",
        "text_primary": "#F5F5F7",
        "text_secondary": "#C7C9D3",
        "text_muted": "#9A9DAB",
        "accent": "#0A84FF",
        "accent_hover": "#3399FF",
        "accent_pressed": "#006EE6",
        "accent_soft": "rgba(10, 132, 255, 0.22)",
        "gold": "#FFD60A",
        "green": "#30D158",
        "red": "#FF453A",
        "card_bg": "rgba(38, 42, 56, 112)",
        "card_hover": "rgba(58, 64, 84, 140)",
        "card_border": "rgba(255, 255, 255, 46)",
        "placeholder_bg": "rgba(38, 42, 56, 150)",
        "placeholder_border": "rgba(255, 255, 255, 40)",
        "menu_bg": "#1B1D27",
        "scroll_handle": "rgba(255, 255, 255, 0.26)",
        "scroll_handle_hover": "rgba(255, 255, 255, 0.42)",
        "hud_bg": "rgba(20, 22, 32, 176)",
        "hud_border": "rgba(255, 255, 255, 52)",
        "pill_bg": "rgba(16, 18, 26, 190)",
    },
}

_CURRENT_MODE = "reading_room"
THEME_ORDER = ("reading_room", "dark", "light", "glass")
THEME_LABELS = {"reading_room": "Reading Room", "glass": "Liquid Glass", "dark": "Dark", "light": "Light"}


def current_theme() -> str:
    return _CURRENT_MODE


def normalize_theme(mode) -> str:
    return mode if mode in THEMES else "reading_room"


def next_theme(mode: str | None = None) -> str:
    """Cycle Reading Room -> Dark -> Light -> Liquid Glass -> Reading Room."""
    cur = normalize_theme(mode or _CURRENT_MODE)
    return THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)]


def is_dark_like() -> bool:
    """True when the theme uses a light foreground (Dark or Liquid Glass)."""
    return _CURRENT_MODE != "light"


def tokens(mode: str | None = None) -> dict[str, str]:
    return THEMES.get(mode or _CURRENT_MODE, THEMES["reading_room"])


def build_stylesheet(mode: str = "dark") -> str:
    t = tokens(mode)
    return f"""
/* Base Typography & Surfaces */
QMainWindow, QWidget {{
    font-family: "Segoe UI Variable Text", "Segoe UI Variable", "SF Pro Text", "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    color: {t["text_primary"]};
    background-color: {t["canvas"]};
}}

QDialog, QMessageBox {{
    background-color: {t["topbar"]};
    color: {t["text_primary"]};
}}

/* Menu Bar */
QMenuBar {{
    background-color: {t["topbar"]};
    color: {t["text_secondary"]};
    border-bottom: 1px solid {t["border"]};
    padding: 2px 8px;
    font-size: 12px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 6px;
}}
QMenuBar::item:selected {{
    background: {t["surface_hover"]};
    color: {t["text_primary"]};
}}

/* Menus */
QMenu {{
    background-color: {t["menu_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
    margin: 1px 0px;
}}
QMenu::item:selected {{
    background-color: {t["accent"]};
    color: #FFFFFF;
}}
QMenu::item:disabled {{
    color: {t["text_muted"]};
}}
QMenu::separator {{
    height: 1px;
    background: {t["border"]};
    margin: 5px 8px;
}}

/* Top Bars & Panels */
QWidget#topBar {{
    background-color: {t["topbar"]};
    border-bottom: 1px solid {t["border"]};
}}
QWidget#subBar {{
    background-color: {t["subbar"]};
    border-bottom: 1px solid {t["border"]};
}}
QWidget#sidebarPanel {{
    background-color: {t["sidebar"]};
    border-right: 1px solid {t["border"]};
}}
QWidget#continueStrip {{
    background-color: {t["canvas"]};
    border-bottom: 1px solid {t["border"]};
}}

/* Typography Roles */
QLabel {{
    background: transparent;
    color: {t["text_primary"]};
}}
QLabel#heading {{
    font-family: "Segoe UI Variable Display", "SF Pro Display", "Segoe UI", sans-serif;
    font-size: 22px;
    font-weight: 700;
    color: {t["text_primary"]};
    letter-spacing: -0.3px;
}}
QLabel#sectionHeader {{
    font-size: 11px;
    font-weight: 700;
    color: {t["text_muted"]};
    letter-spacing: 0.8px;
    padding: 10px 16px 4px 16px;
}}
QLabel#stripHeading {{
    font-family: "Segoe UI Variable Display", "SF Pro Display", "Segoe UI", sans-serif;
    font-size: 15px;
    font-weight: 700;
    color: {t["text_primary"]};
}}
QLabel#countPill {{
    background-color: {t["surface"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#muted {{
    color: {t["text_secondary"]};
    font-size: 12px;
}}
QLabel#empty {{
    color: {t["text_secondary"]};
    font-size: 14px;
    padding: 32px;
}}

/* Search Input (iOS Pill) */
QLineEdit {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 10px;
    padding: 6px 12px;
    color: {t["text_primary"]};
    selection-background-color: {t["accent"]};
}}
QLineEdit:focus {{
    border: 1.5px solid {t["accent"]};
}}
QLineEdit#searchBar {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 16px;
    padding: 5px 14px;
    min-height: 22px;
    font-size: 13px;
}}
QLineEdit#searchBar:focus {{
    border: 1.5px solid {t["accent"]};
    background-color: {t["surface"]};
}}

/* ComboBox & SpinBox */
QComboBox, QSpinBox {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 9px;
    padding: 5px 11px;
    color: {t["text_primary"]};
    min-height: 20px;
}}
QComboBox:hover, QSpinBox:hover {{
    background-color: {t["surface_hover"]};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {t["menu_bg"]};
    color: {t["text_primary"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {t["accent"]};
    selection-color: #FFFFFF;
    outline: none;
}}

/* Buttons (Apple Pill & Secondary) */
QPushButton {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 9px;
    padding: 6px 13px;
    color: {t["text_primary"]};
    font-weight: 500;
    font-size: 12.5px;
}}
QPushButton:hover {{
    background-color: {t["surface_hover"]};
}}
QPushButton:pressed {{
    background-color: {t["surface_active"]};
}}
QPushButton:disabled {{
    color: {t["text_muted"]};
    background-color: {t["input_bg"]};
}}
QPushButton#primary {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#primary:hover {{
    background-color: {t["accent_hover"]};
    border-color: {t["accent_hover"]};
}}
QPushButton#primary:pressed {{
    background-color: {t["accent_pressed"]};
}}
QPushButton#iconBtn {{
    background-color: {t["surface"]};
    border: 1px solid {t["border"]};
    border-radius: 9px;
    padding: 5px 9px;
    font-size: 14px;
}}
QPushButton#iconBtn:hover {{
    background-color: {t["surface_hover"]};
}}
QPushButton#segBtn {{
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 5px 12px;
    color: {t["text_secondary"]};
    font-weight: 500;
    font-size: 12.5px;
}}
QPushButton#segBtn:hover {{
    color: {t["text_primary"]};
    background-color: {t["surface_hover"]};
}}
QPushButton#segBtn[active="true"] {{
    background-color: {t["surface"]};
    color: {t["text_primary"]};
    font-weight: 600;
    border: 1px solid {t["border"]};
}}
QWidget#segmentedContainer {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 9px;
    padding: 2px;
}}

/* Sidebar & Grids */
QListWidget {{
    background-color: {t["canvas"]};
    border: none;
    color: {t["text_primary"]};
    outline: none;
}}
QListWidget#shelves {{
    background-color: {t["sidebar"]};
    border: none;
    padding: 2px 0px 10px 0px;
}}
QListWidget#shelves::item {{
    border: none;
    background: transparent;
}}
QListWidget#comicGrid {{
    background-color: {t["canvas"]};
    padding: 12px 16px;
}}
QListWidget#comicGrid::item {{
    background: transparent;
    border: none;
}}

/* Splitter */
QSplitter::handle {{
    background-color: {t["border"]};
    width: 1px;
}}

/* Reader Floating Glass HUD */
QToolBar#readerHud {{
    background-color: {t["hud_bg"]};
    border: 1px solid {t["hud_border"]};
    border-radius: 14px;
    spacing: 6px;
    padding: 5px 12px;
}}
QToolBar#readerHud QToolButton {{
    background: transparent;
    color: #F5F5F7;
    border: none;
    border-radius: 8px;
    padding: 5px 9px;
    font-size: 12.5px;
    font-weight: 500;
}}
QToolBar#readerHud QToolButton:hover {{
    background: rgba(255, 255, 255, 0.14);
}}
QToolBar#readerHud QToolButton:checked {{
    background: #0A84FF;
    color: #FFFFFF;
}}
QToolBar#readerHud QLabel {{
    color: #F5F5F7;
    background: transparent;
}}
QToolBar#readerHud QComboBox {{
    background: rgba(255, 255, 255, 0.10);
    color: #F5F5F7;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    padding: 3px 8px;
    font-size: 12px;
    min-height: 18px;
}}
QToolBar#readerHud QComboBox:hover {{
    background: rgba(255, 255, 255, 0.16);
}}
QToolBar#readerHud::separator {{
    background: rgba(255, 255, 255, 0.14);
    width: 1px;
    margin: 5px 5px;
}}

QWidget#readerBottomHud {{
    background-color: {t["hud_bg"]};
    border: 1px solid {t["hud_border"]};
    border-radius: 16px;
}}
QWidget#readerBottomHud QLabel {{
    color: #F5F5F7;
    font-size: 12px;
    font-weight: 600;
}}
QWidget#readerBottomHud QPushButton {{
    background: transparent;
    color: #F5F5F7;
    border: none;
    border-radius: 8px;
    padding: 4px 8px;
    font-size: 13px;
}}
QWidget#readerBottomHud QPushButton:hover {{
    background: rgba(255, 255, 255, 0.14);
}}
QSlider#readerSlider::groove:horizontal {{
    background: rgba(255, 255, 255, 0.18);
    height: 4px;
    border-radius: 2px;
}}
QSlider#readerSlider::sub-page:horizontal {{
    background: #0A84FF;
    height: 4px;
    border-radius: 2px;
}}
QSlider#readerSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid #0A84FF;
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}
QListWidget#readerThumbs {{
    background-color: rgba(18, 18, 22, 236);
    border-top: 1px solid rgba(255, 255, 255, 0.12);
    padding: 8px 10px;
    color: #E5E5EA;
}}
QListWidget#readerThumbs::item {{
    border-radius: 8px;
    padding: 4px;
    color: #A1A1AA;
}}
QListWidget#readerThumbs::item:hover {{
    background: rgba(255, 255, 255, 0.10);
}}
QListWidget#readerThumbs::item:selected {{
    background: rgba(10, 132, 255, 0.28);
    border: 1.5px solid #0A84FF;
    color: #FFFFFF;
}}

/* Progress Dialog */
QProgressBar {{
    background-color: {t["input_bg"]};
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: {t["accent"]};
    border-radius: 4px;
}}

/* Sleek Overlay-Style Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    border-radius: 4px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 9px;
    margin: 1px 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t["scroll_handle"]};
    border-radius: 4px;
    min-width: 32px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar::add-line, QScrollBar::sub-line,
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
    width: 0;
    height: 0;
}}
"""



GLASS_CSS = """
/* ===== Liquid Glass: transparent panels so the ambient cover slideshow shows through ===== */
QMainWindow, QStackedWidget, QSplitter, QSplitter::handle { background: transparent; }
QWidget { background-color: transparent; }
QMenu, QMenu::item { }
QAbstractItemView { background-color: #1B1D27; }
LibraryView, GoogleDriveView, FadeStackedWidget { background: transparent; }
QWidget#rightPane { background: transparent; }
QWidget#topBar, QWidget#subBar, QWidget#sidebarPanel {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(34, 37, 50, 168), stop:0.08 rgba(22, 24, 34, 146), stop:1 rgba(16, 18, 26, 138));
}
QWidget#topBar { border-bottom: 1px solid rgba(255, 255, 255, 34); }
QWidget#subBar { border-bottom: 1px solid rgba(255, 255, 255, 26); }
QWidget#sidebarPanel { border-right: 1px solid rgba(255, 255, 255, 30); }
QWidget#continueStrip { background: transparent; border-bottom: 1px solid rgba(255, 255, 255, 22); }
QMenuBar { background-color: rgba(14, 15, 22, 200); border-bottom: 1px solid rgba(255, 255, 255, 26); }
QListWidget, QListWidget#comicGrid, QListWidget#shelves, QAbstractScrollArea, QScrollArea { background: transparent; }
QAbstractScrollArea::viewport { background: transparent; }
QLabel#countPill {
    background-color: rgba(255, 255, 255, 24);
    border: 1px solid rgba(255, 255, 255, 46);
    color: #E5E7EF;
}
QLineEdit, QLineEdit#searchBar {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 34), stop:1 rgba(255, 255, 255, 16));
    border: 1px solid rgba(255, 255, 255, 52);
    color: #F5F5F7;
}
QLineEdit:focus, QLineEdit#searchBar:focus {
    border: 1.5px solid rgba(90, 170, 255, 230);
    background-color: rgba(255, 255, 255, 34);
}
QComboBox, QSpinBox {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 40), stop:1 rgba(255, 255, 255, 16));
    border: 1px solid rgba(255, 255, 255, 50);
}
QComboBox QAbstractItemView { background-color: #1B1D27; }
QPushButton, QPushButton#iconBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 44), stop:0.5 rgba(255, 255, 255, 22), stop:1 rgba(255, 255, 255, 12));
    border: 1px solid rgba(255, 255, 255, 54);
    color: #F5F5F7;
}
QPushButton:hover, QPushButton#iconBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 70), stop:1 rgba(255, 255, 255, 30));
    border-color: rgba(255, 255, 255, 84);
}
QPushButton:pressed { background-color: rgba(255, 255, 255, 60); }
QPushButton:disabled { background-color: rgba(255, 255, 255, 12); color: #8A8D9A; border-color: rgba(255, 255, 255, 26); }
QPushButton#primary {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(70, 160, 255, 215), stop:1 rgba(10, 120, 245, 196));
    border: 1px solid rgba(150, 205, 255, 150);
    color: #FFFFFF;
}
QPushButton#primary:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(100, 180, 255, 230), stop:1 rgba(30, 140, 255, 215));
}
QWidget#segmentedContainer {
    background-color: rgba(255, 255, 255, 18);
    border: 1px solid rgba(255, 255, 255, 44);
}
QPushButton#segBtn { border: 1px solid transparent; background: transparent; }
QPushButton#segBtn:hover { background-color: rgba(255, 255, 255, 22); }
QPushButton#segBtn[active="true"] {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255, 255, 255, 64), stop:1 rgba(255, 255, 255, 28));
    border: 1px solid rgba(255, 255, 255, 70);
}
QMenu { background-color: rgba(24, 26, 36, 244); border: 1px solid rgba(255, 255, 255, 40); }
QDialog, QMessageBox, QProgressDialog { background-color: #14161F; }
QToolBar#readerHud, QWidget#readerBottomHud {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(44, 47, 62, 190), stop:1 rgba(16, 18, 28, 172));
    border: 1px solid rgba(255, 255, 255, 58);
}
QListWidget#readerThumbs { background-color: rgba(14, 16, 24, 215); }
QToolTip { background-color: #1B1D27; color: #F5F5F7; border: 1px solid rgba(255, 255, 255, 40); }
"""


def apply_theme(app: QApplication, mode: str = "dark") -> None:
    global _CURRENT_MODE
    _CURRENT_MODE = normalize_theme(mode)
    t = tokens(_CURRENT_MODE)
    app.setStyle("Fusion")
    pal = QPalette()
    colors = {
        QPalette.ColorRole.Window: t["canvas"],
        QPalette.ColorRole.WindowText: t["text_primary"],
        QPalette.ColorRole.Base: t["canvas"],
        QPalette.ColorRole.AlternateBase: t["topbar"],
        QPalette.ColorRole.ToolTipBase: t["menu_bg"],
        QPalette.ColorRole.ToolTipText: t["text_primary"],
        QPalette.ColorRole.Text: t["text_primary"],
        QPalette.ColorRole.Button: t["surface"],
        QPalette.ColorRole.ButtonText: t["text_primary"],
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Highlight: t["accent"],
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.Link: t["accent"],
        QPalette.ColorRole.PlaceholderText: t["text_muted"],
    }
    for role, c in colors.items():
        pal.setColor(role, QColor(c))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(t["text_muted"]))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(t["text_muted"]))
    app.setPalette(pal)
    css = build_stylesheet(_CURRENT_MODE)
    if _CURRENT_MODE == "glass":
        css += GLASS_CSS
    app.setStyleSheet(css)


def apply_dark_theme(app: QApplication) -> None:
    """Backwards-compatible entry point (applies Apple Dark Mode)."""
    apply_theme(app, "dark")
