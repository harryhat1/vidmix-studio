"""Giao diện: tạo bảng style QSS theo theme (dark/light/system) và màu nhấn."""
from __future__ import annotations

import re

from . import config


def resolve_theme(theme: str) -> str:
    """Chuyển 'system' thành 'dark' hoặc 'light' theo Windows."""
    if theme in ("dark", "light"):
        return theme
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return "light" if int(val) == 1 else "dark"
    except Exception:
        return "dark"


def _asset_dir():
    """Thư mục assets: ưu tiên bản đóng gói (_internal/assets), sau đó assets/ cạnh ứng dụng."""
    for root in (config.RESOURCE_DIR, config.BASE_DIR):
        p = root / "assets"
        if p.is_dir():
            return p
    return config.BASE_DIR / "assets"


def _check_image(accent_text: str) -> str:
    """Đường dẫn icon dấu tích cho ô checkbox đã chọn (màu tương phản với màu nhấn)."""
    dark_check = accent_text.lower() in ("#04150f", "#000000", "#0b1220")
    name = "check_dark.svg" if dark_check else "check_light.svg"
    p = _asset_dir() / name
    return f'image: url("{p.as_posix()}");' if p.is_file() else ""


def _asset_url(name: str) -> str:
    p = _asset_dir() / name
    return f'url("{p.as_posix()}")' if p.is_file() else "none"


def build_qss(theme: str, accent: str, scale: float = 1.0) -> str:
    resolved = resolve_theme(theme)
    c = config.load_palette(resolved, accent)
    check_img = _check_image(c["accent_text"])
    tone = "light" if resolved == "dark" else "dark"   # màu nét vẽ tương phản với nền
    arrow_down = _asset_url(f"chevron_down_{tone}.svg")
    arrow_up = _asset_url(f"chevron_up_{tone}.svg")
    qss = f"""
* {{ outline: 0; }}
QWidget {{ color: {c['text']}; font-family: "Segoe UI", "Arial", sans-serif; font-size: 10pt; }}
QMainWindow, QWidget#root, QScrollArea#page, QScrollArea#page > QWidget > QWidget {{ background: {c['bg']}; }}
QScrollArea {{ border: none; background: transparent; }}
QFrame#sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['border']}; }}
QLabel#appTitle {{ font-size: 13pt; font-weight: 700; color: {c['text']}; }}
QLabel#appSub {{ font-size: 9pt; color: {c['muted']}; }}
QPushButton#navBtn {{ text-align: left; padding: 11px 14px; border-radius: 9px; border: none;
    background: transparent; color: {c['muted']}; font-size: 10.5pt; }}
QPushButton#navBtn:hover {{ background: {c['hover']}; color: {c['text']}; }}
QPushButton#navBtn:checked {{ background: {c['accent_soft']}; color: {c['accent_soft_text']}; font-weight: 600; }}

QFrame#card {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QFrame#bottombar {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#cardTitle {{ font-size: 12pt; font-weight: 700; }}
QLabel#hint, QLabel#muted {{ color: {c['muted']}; font-size: 9.5pt; }}
QLabel#summary {{ color: {c['text']}; font-size: 10pt; font-weight: 600; }}
QFrame#motionBox {{ background: {c['card2']}; border: 1px solid {c['border']}; border-radius: 8px; }}
QLabel#previewBox {{ background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; color: {c['muted']}; }}
QLabel#okText {{ color: {c['ok']}; }}
QLabel#errText {{ color: {c['danger']}; }}
QLabel#warnText {{ color: {c['warn']}; }}
QLabel#badge {{ background: {c['accent_soft']}; color: {c['accent_soft_text']}; border-radius: 8px; padding: 3px 10px; font-size: 9.5pt; font-weight: 600; }}

QPushButton {{ background: {c['card2']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 12px; color: {c['text']}; }}
QPushButton:hover {{ background: {c['hover']}; border-color: {c['accent']}; }}
QPushButton:pressed {{ background: {c['accent_soft']}; }}
QPushButton:disabled {{ color: {c['disabled']}; border-color: {c['border']}; background: {c['card2']}; }}
QPushButton:checked {{ background: {c['accent_soft']}; color: {c['accent_soft_text']}; border-color: {c['accent']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 600; padding: 9px 18px; }}
QPushButton#primary:hover {{ background: {c['accent_hover']}; }}
QPushButton#primary:disabled {{ background: {c['border']}; color: {c['disabled']}; }}
QPushButton#danger {{ color: {c['danger']}; }}
QPushButton#danger:disabled {{ color: {c['disabled']}; }}
QPushButton#link {{ background: transparent; border: none; padding: 2px 4px; color: {c['accent_soft_text']}; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#iconBtn {{ padding: 4px 8px; border-radius: 6px; }}
QPushButton#themeBtn {{ padding: 6px 10px; border-radius: 8px; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 9px;
    color: {c['text']}; selection-background-color: {c['accent']}; selection-color: {c['accent_text']};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {c['disabled']}; background: {c['card2']}; }}
QDialog, QMessageBox {{ background: {c['bg']}; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; border: none; width: 24px; }}
QComboBox::down-arrow {{ image: {arrow_down}; width: 11px; height: 11px; }}
QComboBox::down-arrow:disabled {{ image: none; }}
QComboBox QAbstractItemView {{ background: {c['card']}; border: 1px solid {c['border']}; color: {c['text']};
    selection-background-color: {c['accent_soft']}; selection-color: {c['text']}; outline: 0; padding: 4px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 20px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; width: 18px; border: none; background: transparent; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; margin: 2px 2px 0 0; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; margin: 0 2px 2px 0; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c['hover']}; border-radius: 3px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: {arrow_up}; width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: {arrow_down}; width: 9px; height: 9px; }}
QSpinBox::up-arrow:disabled, QSpinBox::down-arrow:disabled, QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{ image: none; }}

QCheckBox, QRadioButton {{ spacing: 9px; background: transparent; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c['disabled']}; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {c['border']}; border-radius: 4px; background: {c['input']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; {check_img} }}
QCheckBox::indicator:checked:disabled {{ background: {c['border']}; border-color: {c['border']}; }}
QCheckBox::indicator:hover {{ border-color: {c['accent']}; }}
QRadioButton::indicator {{ width: 18px; height: 18px; border: 1px solid {c['border']}; border-radius: 9px; background: {c['input']}; }}
QRadioButton::indicator:hover {{ border-color: {c['accent']}; }}
QRadioButton::indicator:checked {{ background: {c['input']}; border: 5px solid {c['accent']}; width: 8px; height: 8px; }}
QRadioButton::indicator:disabled {{ background: {c['card2']}; }}

QListWidget, QTableWidget, QTreeWidget {{
    background: {c['input']}; border: 1px solid {c['border']}; border-radius: 8px; alternate-background-color: {c['card2']};
    gridline-color: {c['border']}; selection-background-color: {c['selection']}; selection-color: {c['text']};
}}
QListWidget::item {{ padding: 5px 6px; border-radius: 4px; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QTableWidget::item {{ padding: 4px 6px; }}
QHeaderView::section {{ background: {c['card2']}; color: {c['muted']}; border: none; border-bottom: 1px solid {c['border']};
    padding: 6px 8px; font-weight: 600; font-size: 9.5pt; }}
QTableCornerButton::section {{ background: {c['card2']}; border: none; }}

QListWidget#dropZone {{ border: 1px dashed {c['border']}; border-radius: 8px; background: {c['card2']}; }}
QListWidget#dropZone[dragOver="true"] {{ border-color: {c['accent']}; background: {c['accent_soft']}; }}

QProgressBar {{ background: {c['card2']}; border: 1px solid {c['border']}; border-radius: 6px; height: 14px; text-align: center;
    color: {c['text']}; font-size: 9pt; }}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border']}; border-radius: 5px; min-width: 28px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

QToolTip {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px 6px; }}
QMenu {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 7px 20px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; }}
QSplitter::handle {{ background: {c['border']}; }}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 10px; margin-top: 10px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {c['muted']}; }}
"""
    # mọi cỡ chữ trong bảng style nhân theo lựa chọn Cỡ chữ
    return re.sub(r"(\d+(?:\.\d+)?)pt", lambda m: f"{float(m.group(1)) * scale:.1f}pt", qss)
