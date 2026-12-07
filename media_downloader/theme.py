"""Visual language: palette, typography and the global stylesheet."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QColor

from .config import resource_path


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    bg_soft: str
    sidebar: str
    topbar: str
    card: str
    card_alt: str
    input: str
    border: str
    border_strong: str
    text: str
    text_dim: str
    text_muted: str
    accent: str
    accent_soft: str
    accent_glow: str
    accent_2: str
    accent_3: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    white: str = "#FFFFFF"

    def alpha(self, color: str, alpha: int) -> str:
        c = QColor(color)
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


DARK = Palette(
    name="dark",
    bg="#080B14",
    bg_soft="#0B101D",
    sidebar="#0B0F1A",
    topbar="#0A0E19",
    card="#101627",
    card_alt="#141C31",
    input="#0D1322",
    border="#1F2940",
    border_strong="#2C3956",
    text="#F4F6FF",
    text_dim="#A6B0C8",
    text_muted="#6C7793",
    accent="#7C5CFF",
    accent_soft="#241D4D",
    accent_glow="#9B84FF",
    accent_2="#22D3EE",
    accent_3="#F472B6",
    success="#34D399",
    success_soft="#102E2A",
    warning="#FBBF24",
    warning_soft="#33270F",
    danger="#FB7185",
    danger_soft="#361520",
)

LIGHT = Palette(
    name="light",
    bg="#F2F4FA",
    bg_soft="#F7F8FD",
    sidebar="#FFFFFF",
    topbar="#F9FAFE",
    card="#FFFFFF",
    card_alt="#F5F7FC",
    input="#F5F7FC",
    border="#E2E6F1",
    border_strong="#CBD2E3",
    text="#151A2D",
    text_dim="#525D78",
    text_muted="#8A93AA",
    accent="#6B4EFF",
    accent_soft="#EDEAFF",
    accent_glow="#5B3BFF",
    accent_2="#0891B2",
    accent_3="#DB2777",
    success="#059669",
    success_soft="#E4F8EF",
    warning="#B45309",
    warning_soft="#FEF4E2",
    danger="#E11D48",
    danger_soft="#FFE8EE",
)


def get_palette(name: str) -> Palette:
    return LIGHT if name == "light" else DARK


DISPLAY_FAMILY = "Sora"
BODY_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Noto Sans Khmer", "Arial"]
KHMER_FAMILY = "Noto Sans Khmer"

_fonts_loaded = False


def load_fonts() -> None:
    global _fonts_loaded
    if _fonts_loaded:
        return
    for name in (
        "Sora-Regular.ttf",
        "Sora-SemiBold.ttf",
        "Sora-Bold.ttf",
        "NotoSansKhmer-Regular.ttf",
        "NotoSansKhmer-SemiBold.ttf",
        "NotoSansKhmer-Bold.ttf",
    ):
        path = resource_path("assets", "fonts", name)
        if path.exists():
            QFontDatabase.addApplicationFont(str(path))
    _fonts_loaded = True


def body_font(size: int = 13, weight: int = 400) -> QFont:
    font = QFont()
    font.setFamilies(BODY_FAMILIES)
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def display_font(size: int = 32, weight: int = 700) -> QFont:
    font = QFont()
    font.setFamilies([DISPLAY_FAMILY, *BODY_FAMILIES])
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def build_qss(p: Palette) -> str:
    accent_soft = p.accent_soft
    secondary_border = p.border_strong if p.name == "light" else p.border
    ghost_background = p.card_alt if p.name == "light" else "transparent"
    ghost_border = p.border_strong if p.name == "light" else "transparent"
    ghost_color = p.text if p.name == "light" else p.text_dim
    video_button_background = "#4B35C5" if p.name == "light" else p.accent
    video_button_hover = "#3C27AE" if p.name == "light" else p.accent_glow
    video_button_pressed = "#342198" if p.name == "light" else p.accent
    return f"""
* {{
    outline: none;
}}
QWidget {{
    color: {p.text};
    font-family: "Segoe UI Variable Text", "Segoe UI", "Noto Sans Khmer", "Arial";
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background: {p.bg};
}}
QMainWindow#AppWindow, QDialog#PreviewDialog, QDialog#ConfirmDialog {{
    background: transparent;
}}
QMenu {{
    background: {p.card_alt};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 8px 22px 8px 12px;
    border-radius: 7px;
}}
QMenu::item:selected {{
    background: {accent_soft};
    color: {p.text};
}}
QMenu::separator {{
    height: 1px;
    background: {p.border};
    margin: 5px 8px;
}}
QToolTip {{
    background: {p.card_alt};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 7px 10px;
    font-size: 12px;
}}
#RootFrame {{
    background: {p.bg};
    border: 1px solid {p.border};
    border-radius: 18px;
}}
#RootFrame[maximized="true"] {{
    border: none;
    border-radius: 0px;
}}
#PreviewRoot {{
    background: {p.bg};
    border: 1px solid {p.border_strong};
    border-radius: 20px;
}}
#ConfirmRoot {{
    background: {p.card};
    border: 1px solid {p.border_strong};
    border-radius: 18px;
}}
#PreviewStage {{
    background: {p.bg_soft};
    border: 1px solid {p.border};
    border-radius: 15px;
}}
#PreviewStrip {{
    background: {p.card_alt};
    border: 1px solid {p.border};
    border-radius: 14px;
}}
#Sidebar {{
    background: {p.sidebar};
    border-right: 1px solid {p.border};
    border-top-left-radius: 18px;
    border-bottom-left-radius: 18px;
}}
#Sidebar[maximized="true"] {{
    border-top-left-radius: 0px;
    border-bottom-left-radius: 0px;
}}
#TopBar {{
    background: transparent;
}}
#ContentArea {{
    background: transparent;
}}
#PageScroll, #PageScroll > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
#PageCanvas {{
    background: transparent;
}}
QLabel {{
    background: transparent;
}}
QLabel[role="display"] {{
    color: {p.text};
    font-size: 42px;
    font-weight: 700;
}}
QLabel[role="h1"] {{
    color: {p.text};
    font-size: 28px;
    font-weight: 700;
}}
QLabel[role="h2"] {{
    color: {p.text};
    font-size: 20px;
    font-weight: 700;
}}
QLabel[role="h3"] {{
    color: {p.text};
    font-size: 15px;
    font-weight: 600;
}}
QLabel[role="body"] {{
    color: {p.text_dim};
    font-size: 13px;
}}
QLabel[role="small"] {{
    color: {p.text_muted};
    font-size: 11px;
}}
QLabel[role="eyebrow"] {{
    color: {p.accent_glow};
    font-size: 10px;
    font-weight: 600;
}}
QLabel[role="metric"] {{
    color: {p.text};
    font-size: 18px;
    font-weight: 700;
}}
QLabel[role="muted"] {{
    color: {p.text_muted};
    font-size: 12px;
}}
QLabel[role="accent"] {{
    color: {p.accent_glow};
}}
QLabel[role="danger"] {{
    color: {p.danger};
}}
QLabel[role="success"] {{
    color: {p.success};
}}
QLabel[role="badge"] {{
    background: {accent_soft};
    color: {p.accent_glow};
    border-radius: 10px;
    padding: 5px 10px;
    font-size: 10px;
    font-weight: 600;
}}
QFrame[card="true"] {{
    background: {p.card};
    border: 1px solid {p.border};
    border-radius: 18px;
}}
QFrame[card="soft"] {{
    background: {p.card_alt};
    border: 1px solid {p.border};
    border-radius: 14px;
}}
QFrame[card="flat"] {{
    background: {p.card_alt};
    border: none;
    border-radius: 12px;
}}
QFrame[line="true"] {{
    background: {p.border};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QFrame#UrlCard {{
    background: {p.card};
    border: 1px solid {p.border_strong};
    border-radius: 20px;
}}
QFrame#UrlCard[focused="true"] {{
    border: 1px solid {p.accent};
}}
QFrame#SummaryCard {{
    background: {p.card};
    border: 1px solid {p.border};
    border-radius: 18px;
}}
QFrame#VideoHero {{
    background: {p.card_alt};
    border: 1px solid {p.border};
    border-radius: 16px;
}}
QFrame#SelectionBar {{
    background: {p.card_alt};
    border: 1px solid {p.border_strong};
    border-radius: 14px;
}}
QFrame#MediaCard {{
    background: {p.card_alt};
    border: 1px solid {p.border};
    border-radius: 15px;
}}
QFrame#MediaCard:hover {{
    background: {p.card};
    border-color: {p.border_strong};
}}
QFrame#MediaCard[selected="true"] {{
    border: 2px solid {p.accent};
    background: {p.card};
}}
QFrame#StreamRow, QFrame#JobRow, QFrame#HistoryRow {{
    background: {p.card};
    border: 1px solid {p.border};
    border-radius: 14px;
}}
QFrame#StreamRow:hover, QFrame#JobRow:hover, QFrame#HistoryRow:hover {{
    border-color: {p.border_strong};
    background: {p.card_alt};
}}
QFrame#EmptyIconWrap {{
    background: {p.accent_soft};
    border: 1px solid {p.alpha(p.accent, 55)};
    border-radius: 20px;
}}
QFrame#Toast {{
    background: {p.card_alt};
    border: 1px solid {p.border_strong};
    border-radius: 12px;
}}
QFrame#SettingCard {{
    background: {p.card};
    border: 1px solid {p.border};
    border-radius: 18px;
}}
QFrame#StatTile {{
    background: {p.card_alt};
    border: 1px solid {p.border};
    border-radius: 13px;
}}
QFrame#ToolbarBar {{
    background: transparent;
    border: none;
}}
QFrame#DropOverlay {{
    background: {p.alpha(p.accent, 28)};
    border: 2px dashed {p.accent};
    border-radius: 18px;
}}
QLineEdit {{
    background: {p.input};
    color: {p.text};
    border: 1px solid {p.border};
    border-radius: 11px;
    padding: 10px 13px;
    selection-background-color: {p.accent};
    selection-color: #FFFFFF;
}}
QLineEdit:hover {{
    border-color: {p.border_strong};
}}
QLineEdit:focus {{
    border: 1px solid {p.accent};
    background: {p.input};
}}
QLineEdit#UrlInput {{
    background: transparent;
    border: none;
    font-size: 15px;
    padding: 0px;
}}
QLineEdit#SearchInput {{
    background: {p.input};
    border: 1px solid {p.border};
    border-radius: 12px;
    padding-left: 38px;
    padding-right: 12px;
    height: 40px;
}}
QTextEdit, QPlainTextEdit {{
    background: {p.input};
    color: {p.text};
    border: 1px solid {p.border};
    border-radius: 12px;
    padding: 10px;
    selection-background-color: {p.accent};
}}
QComboBox {{
    background: {p.input};
    color: {p.text};
    border: 1px solid {p.border};
    border-radius: 10px;
    padding: 9px 34px 9px 13px;
    min-height: 20px;
}}
QComboBox:hover {{
    border-color: {p.border_strong};
}}
QComboBox:focus {{
    border-color: {p.accent};
}}
QComboBox::drop-down {{
    border: none;
    width: 30px;
}}
QComboBox::down-arrow {{
    image: none;
}}
QComboBox QAbstractItemView {{
    background: {p.card_alt};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 5px;
    selection-background-color: {accent_soft};
    selection-color: {p.text};
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    min-height: 30px;
    padding: 4px 9px;
    border-radius: 6px;
}}
QSpinBox {{
    background: {p.input};
    color: {p.text};
    border: 1px solid {p.border};
    border-radius: 10px;
    padding: 8px 10px;
}}
QPushButton {{
    border: none;
    border-radius: 10px;
    padding: 9px 14px;
    background: transparent;
    color: {p.text};
    font-weight: 500;
}}
QPushButton:disabled {{
    color: {p.text_muted};
}}
QPushButton#PrimaryButton {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {p.accent}, stop:0.55 {p.accent}, stop:1 {p.accent_2});
    color: #FFFFFF;
    border-radius: 12px;
    padding: 0px 20px;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 {p.accent_glow}, stop:0.55 {p.accent}, stop:1 {p.accent_3});
}}
QPushButton#PrimaryButton:pressed {{
    background: {p.accent};
}}
QPushButton#PrimaryButton:disabled {{
    background: {p.border_strong};
    color: {p.text_muted};
}}
QPushButton#VideoDownloadButton {{
    background: {video_button_background};
    color: #FFFFFF;
    border: 1px solid {video_button_pressed};
    border-radius: 11px;
    padding: 0px 16px;
    font-weight: 700;
}}
QPushButton#VideoDownloadButton:hover {{
    background: {video_button_hover};
    border-color: {video_button_hover};
}}
QPushButton#VideoDownloadButton:pressed {{
    background: {video_button_pressed};
    border-color: {video_button_pressed};
}}
QPushButton#VideoDownloadButton:disabled {{
    background: {p.border_strong};
    color: {p.text_muted};
}}
QPushButton#SecondaryButton {{
    background: {p.card_alt};
    color: {p.text};
    border: 1px solid {secondary_border};
    border-radius: 11px;
    padding: 0px 16px;
}}
QPushButton#SecondaryButton:hover {{
    border-color: {p.accent};
    background: {accent_soft if p.name == "light" else p.card};
}}
QPushButton#GhostButton {{
    background: {ghost_background};
    color: {ghost_color};
    border: 1px solid {ghost_border};
    border-radius: 10px;
    padding: 0px 12px;
}}
QPushButton#GhostButton:hover {{
    background: {accent_soft if p.name == "light" else p.card_alt};
    color: {p.text};
    border-color: {p.accent if p.name == "light" else p.border_strong};
}}
QPushButton#DangerButton {{
    background: {p.danger_soft};
    color: {p.danger};
    border: 1px solid {p.alpha(p.danger, 55)};
    border-radius: 10px;
    padding: 0px 14px;
}}
QPushButton#DangerButton:hover {{
    background: {p.alpha(p.danger, 40)};
}}
QPushButton#IconButton {{
    background: transparent;
    border: none;
    border-radius: 10px;
    padding: 0px;
}}
QPushButton#IconButton:hover {{
    background: {p.card_alt};
}}
QPushButton#WindowButton {{
    background: transparent;
    border-radius: 8px;
    padding: 0px;
}}
QPushButton#WindowButton:hover {{
    background: {p.card_alt};
}}
QPushButton#CloseButton {{
    background: transparent;
    border-radius: 8px;
    padding: 0px;
}}
QPushButton#CloseButton:hover {{
    background: {p.danger};
}}
QPushButton#Chip {{
    background: {p.card_alt};
    color: {p.text_dim};
    border: 1px solid {p.border};
    border-radius: 13px;
    padding: 4px 10px;
    font-size: 11px;
}}
QPushButton#Chip:hover {{
    border-color: {p.accent};
    color: {p.text};
}}
QPushButton#Chip:checked {{
    background: {accent_soft};
    color: {p.accent_glow};
    border-color: {p.alpha(p.accent, 110)};
}}
QPushButton#NavButton {{
    background: transparent;
    color: {p.text_dim};
    text-align: left;
    padding: 0px 14px 0px 42px;
    border-radius: 12px;
    font-weight: 500;
    font-size: 13px;
}}
QPushButton#NavButton:hover {{
    background: {p.card};
    color: {p.text};
}}
QPushButton#NavButton:checked {{
    background: {accent_soft};
    color: {p.text};
    font-weight: 600;
}}
QPushButton#LinkButton {{
    background: transparent;
    color: {p.accent_glow};
    padding: 2px 0px;
    text-align: left;
    font-weight: 500;
}}
QPushButton#LinkButton:hover {{
    color: {p.accent_2};
}}
QPushButton#SegmentButton {{
    background: transparent;
    color: {p.text_muted};
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#SegmentButton:checked {{
    background: {p.card};
    color: {p.text};
    border: 1px solid {p.border_strong};
}}
QPushButton#TabButton {{
    background: transparent;
    color: {p.text_dim};
    border-radius: 9px;
    padding: 8px 15px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#TabButton:hover {{
    background: {p.card_alt if p.name == "light" else "transparent"};
    color: {p.text};
}}
QPushButton#TabButton:checked {{
    background: {accent_soft};
    color: {p.accent_glow};
}}
QProgressBar {{
    background: {p.border};
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
    text-align: center;
}}
QProgressBar::chunk {{
    border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {p.accent}, stop:1 {p.accent_2});
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 2px;
}}
QScrollBar::handle:vertical {{
    background: {p.border_strong};
    min-height: 34px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p.text_muted};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {p.border_strong};
    min-width: 34px;
    border-radius: 3px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QCheckBox {{
    color: {p.text_dim};
    spacing: 9px;
    font-size: 12px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {p.border_strong};
    background: {p.input};
}}
QCheckBox::indicator:hover {{
    border-color: {p.accent};
}}
QCheckBox::indicator:checked {{
    background: {p.accent};
    border-color: {p.accent};
}}
QMenu {{
    background: {p.card_alt};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 22px 7px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {accent_soft};
}}
QListWidget, QTableView {{
    background: transparent;
    border: none;
    color: {p.text};
}}
QListWidget::item {{
    border-radius: 10px;
    padding: 8px;
}}
QListWidget::item:selected {{
    background: {accent_soft};
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {p.border};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -6px 0px;
    border-radius: 8px;
    background: {p.accent};
}}
"""


def qcolor(hex_value: str, alpha: int = 255) -> QColor:
    color = QColor(hex_value)
    color.setAlpha(alpha)
    return color


def write_qss_cache(palette: Palette, path: Path) -> None:
    path.write_text(build_qss(palette), encoding="utf-8")
