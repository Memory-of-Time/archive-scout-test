"""Design tokens, palette and stylesheet for light and dark themes."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Tokens:
    name: str
    window: str
    surface: str
    surface_alt: str
    sidebar: str
    text: str
    muted: str
    border: str
    accent: str
    accent_hover: str
    accent_text: str
    selection: str
    success: str
    warning: str
    danger: str
    info_bg: str
    warning_bg: str
    danger_bg: str
    success_bg: str
    focus: str


LIGHT = Tokens(
    name="light", window="#F4F5F7", surface="#FFFFFF", surface_alt="#F8F9FB", sidebar="#EBEDF1",
    text="#1B1F24", muted="#555E69", border="#D5D9E0", accent="#2458C6", accent_hover="#1D4AA8",
    accent_text="#FFFFFF", selection="#D6E3FB", success="#1C6E45", warning="#8A5A00", danger="#B42318",
    info_bg="#E8F0FE", warning_bg="#FFF4DC", danger_bg="#FDECEA", success_bg="#E6F4EC", focus="#2458C6",
)
DARK = Tokens(
    name="dark", window="#131518", surface="#1C1F24", surface_alt="#22262C", sidebar="#17191D",
    text="#E8EAED", muted="#A3ACB7", border="#343A42", accent="#6EA2FF", accent_hover="#8DB6FF",
    accent_text="#0B1220", selection="#26406B", success="#5CC28E", warning="#E9B44C", danger="#FF8A7A",
    info_bg="#1B2A44", warning_bg="#3A2E12", danger_bg="#43201C", success_bg="#173525", focus="#8DB6FF",
)
REVIEW_COLORS = {
    "light": {"relevant": "#1C6E45", "possibly_relevant": "#2458C6", "false_positive": "#6B7280",
              "duplicate": "#6B7280", "dead_end": "#6B7280", "needs_follow_up": "#8A5A00", "unreviewed": "#1B1F24"},
    "dark": {"relevant": "#5CC28E", "possibly_relevant": "#6EA2FF", "false_positive": "#9CA3AF",
             "duplicate": "#9CA3AF", "dead_end": "#9CA3AF", "needs_follow_up": "#E9B44C", "unreviewed": "#E8EAED"},
}


def system_is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt < 6.5
        return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def resolve(requested: str) -> Tokens:
    requested = (requested or "system").casefold()
    if requested == "dark":
        return DARK
    if requested == "light":
        return LIGHT
    return DARK if system_is_dark() else LIGHT


def palette_for(tokens: Tokens) -> QPalette:
    palette = QPalette()
    roles = QPalette.ColorRole
    colors = {
        roles.Window: tokens.window, roles.WindowText: tokens.text, roles.Base: tokens.surface,
        roles.AlternateBase: tokens.surface_alt, roles.ToolTipBase: tokens.surface, roles.ToolTipText: tokens.text,
        roles.Text: tokens.text, roles.Button: tokens.surface, roles.ButtonText: tokens.text,
        roles.BrightText: tokens.danger, roles.Highlight: tokens.accent, roles.HighlightedText: tokens.accent_text,
        roles.Link: tokens.accent, roles.PlaceholderText: tokens.muted, roles.Mid: tokens.border,
        roles.Midlight: tokens.surface_alt, roles.Dark: tokens.border, roles.Light: tokens.surface,
    }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    for role in (roles.Text, roles.WindowText, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(tokens.muted))
    return palette


def _image_folder() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    folder = Path(base) / "ui" if base else Path(tempfile.gettempdir()) / "archive-scout-ui"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def indicator_images(t: Tokens, folder: Path | None = None) -> dict[str, str]:
    """Draw the tick and spin-arrow images a stylesheet needs (QSS cannot embed images).

    They are small generated PNGs in the application cache, redrawn when missing;
    nothing is downloaded or read from a project.
    """
    folder = folder or _image_folder()
    shapes = {
        "check": (t.accent_text, [(3.5, 8.5), (6.8, 11.8), (12.8, 4.8)], False),
        "up": (t.muted, [(4.0, 10.5), (8.0, 6.0), (12.0, 10.5)], True),
        "down": (t.muted, [(4.0, 6.0), (8.0, 10.5), (12.0, 6.0)], True),
    }
    paths = {}
    for name, (colour, points, filled) in shapes.items():
        path = folder / f"{name}-{colour.lstrip('#').lower()}.png"
        if not path.is_file():
            image = QImage(32, 32, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(2, 2)
            polygon = QPolygonF([QPointF(x, y) for x, y in points])
            pen = QPen(QColor(colour), 1.0 if filled else 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if filled:
                painter.setBrush(QColor(colour))
                painter.drawPolygon(polygon)
            else:
                painter.drawPolyline(polygon)
            painter.end()
            image.save(str(path), "PNG")
        paths[name] = path.as_posix()
    return paths


def stylesheet(t: Tokens, scale: float = 1.0, images: dict[str, str] | None = None) -> str:
    def px(value: float) -> str:
        return f"{max(1, round(value * scale))}px"
    images = images or {}
    indicators = f"""
QCheckBox::indicator, QGroupBox::indicator, QTableView::indicator, QListView::indicator {{
    width: {px(15)}; height: {px(15)}; border: 1px solid {t.muted}; border-radius: 4px; background: {t.surface}; }}
QCheckBox::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked, QListView::indicator:checked {{
    background: {t.accent}; border-color: {t.accent}; image: url("{images.get('check', '')}"); }}
QCheckBox::indicator:disabled {{ background: {t.surface_alt}; border-color: {t.border}; }}
QCheckBox::indicator:checked:disabled {{ background: {t.border}; border-color: {t.border}; }}
QRadioButton::indicator {{ width: {px(15)}; height: {px(15)}; border: 1px solid {t.muted}; border-radius: {px(8)}; background: {t.surface}; }}
QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QRadioButton::indicator:checked {{ border-color: {t.accent};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {t.accent}, stop:0.45 {t.accent}, stop:0.55 {t.surface}, stop:1 {t.surface}); }}
QSpinBox, QDoubleSpinBox {{ padding-right: {px(22)}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right;
    width: {px(20)}; border: none; border-left: 1px solid {t.border}; border-top-right-radius: 6px; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right;
    width: {px(20)}; border: none; border-left: 1px solid {t.border}; border-bottom-right-radius: 6px; }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background: {t.surface_alt}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{images.get('up', '')}"); width: {px(10)}; height: {px(10)}; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{images.get('down', '')}"); width: {px(10)}; height: {px(10)}; }}
""" if images else ""
    return indicators + f"""
QWidget {{ color: {t.text}; }}
QMainWindow, QDialog, QWizard {{ background: {t.window}; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; padding: 6px; }}
#Sidebar {{ background: {t.sidebar}; border-right: 1px solid {t.border}; }}
#Brand {{ font-size: {px(15)}; font-weight: 600; padding: 4px 6px; }}
#BrandVersion {{ color: {t.muted}; padding: 0 6px; }}
#Nav {{ background: transparent; border: none; outline: none; }}
#Nav::item {{ padding: {px(9)} {px(12)}; margin: 1px 6px; border-radius: 6px; color: {t.text}; }}
#Nav::item:hover {{ background: {t.surface_alt}; }}
#Nav::item:selected {{ background: {t.selection}; color: {t.text}; font-weight: 600; }}
#Nav:focus {{ border: none; }}
#TopBar {{ background: {t.surface}; border-bottom: 1px solid {t.border}; }}
#ProjectName {{ font-weight: 600; font-size: {px(14)}; }}
#RunBar {{ background: {t.surface}; border-top: 1px solid {t.border}; }}
QScrollArea, QScrollArea > QWidget > QWidget#PageBody {{ background: {t.window}; border: none; }}
QFrame[card="true"] {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
QLabel[role="pageTitle"] {{ font-size: {px(22)}; font-weight: 600; }}
QLabel[role="cardTitle"] {{ font-size: {px(15)}; font-weight: 600; }}
QLabel[role="muted"] {{ color: {t.muted}; }}
QLabel[role="statValue"] {{ font-size: {px(22)}; font-weight: 600; }}
QLabel[role="statLabel"] {{ color: {t.muted}; }}
QLabel[role="sectionTitle"] {{ font-weight: 600; color: {t.muted}; }}
QFrame[banner="info"] {{ background: {t.info_bg}; border-radius: 8px; }}
QFrame[banner="warning"] {{ background: {t.warning_bg}; border-radius: 8px; }}
QFrame[banner="error"] {{ background: {t.danger_bg}; border-radius: 8px; }}
QFrame[banner="success"] {{ background: {t.success_bg}; border-radius: 8px; }}
QPushButton {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 6px;
    padding: {px(6)} {px(14)}; min-height: {px(22)}; }}
QPushButton:hover {{ border-color: {t.accent}; }}
QPushButton:focus {{ border: 2px solid {t.focus}; }}
QPushButton:disabled {{ color: {t.muted}; background: {t.surface_alt}; border-color: {t.border}; }}
QPushButton[kind="primary"] {{ background: {t.accent}; color: {t.accent_text}; border-color: {t.accent}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[kind="primary"]:disabled {{ background: {t.border}; color: {t.muted}; border-color: {t.border}; }}
QPushButton[kind="danger"] {{ color: {t.danger}; }}
QPushButton[kind="danger"]:disabled {{ color: {t.muted}; }}
QPushButton[kind="ghost"] {{ background: transparent; border-color: transparent; color: {t.accent}; }}
QPushButton[kind="ghost"]:hover {{ border-color: {t.border}; }}
QToolButton {{ border: none; padding: 4px; border-radius: 4px; }}
QToolButton:hover {{ background: {t.surface_alt}; }}
QToolButton:focus {{ border: 2px solid {t.focus}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 6px; padding: {px(4)} {px(6)};
    selection-background-color: {t.accent}; selection-color: {t.accent_text}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 2px solid {t.focus}; }}
QLineEdit:read-only {{ background: {t.surface_alt}; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.border}; selection-background-color: {t.selection}; selection-color: {t.text}; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox:focus, QRadioButton:focus {{ color: {t.accent}; }}
QProgressBar {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 6px; text-align: center; height: {px(14)}; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 5px; }}
QTableView, QTreeView, QListView {{ background: {t.surface}; alternate-background-color: {t.surface_alt};
    border: 1px solid {t.border}; border-radius: 6px; gridline-color: {t.border};
    selection-background-color: {t.selection}; selection-color: {t.text}; }}
QTableView:focus, QTreeView:focus, QListView:focus {{ border: 2px solid {t.focus}; }}
QHeaderView::section {{ background: {t.surface_alt}; color: {t.muted}; border: none; border-bottom: 1px solid {t.border};
    padding: {px(6)} {px(8)}; font-weight: 600; }}
QTabWidget::pane {{ border: 1px solid {t.border}; border-radius: 8px; background: {t.surface}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: {px(7)} {px(14)}; color: {t.muted}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; font-weight: 600; }}
QTabBar::tab:focus {{ color: {t.accent}; }}
QSplitter::handle {{ background: {t.border}; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.border}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.border}; }}
QMenu::item:selected {{ background: {t.selection}; }}
"""


def apply(app: QApplication, requested: str = "system", font_scale: float = 1.0) -> Tokens:
    tokens = resolve(requested)
    # Replacing the application style deletes the old QStyle while existing
    # widgets (open dialogs, wizards) can still reference it, which crashes
    # Qt on the next stylesheet change. Install Fusion once and only restyle
    # through the palette and stylesheet afterwards.
    if app.property("archive_scout_style_installed") is None:
        app.setStyle("Fusion")
        app.setProperty("archive_scout_style_installed", True)
    app.setPalette(palette_for(tokens))
    base = app.property("archive_scout_base_point_size")
    if base is None:
        base = app.font().pointSizeF() if app.font().pointSizeF() > 0 else 10.0
        app.setProperty("archive_scout_base_point_size", base)
    font = QFont(app.font())
    font.setPointSizeF(float(base) * max(0.8, min(1.6, float(font_scale))))
    app.setFont(font)
    try:
        images = indicator_images(tokens)
    except OSError:
        images = None  # Fusion's own indicators are used instead
    app.setStyleSheet(stylesheet(tokens, max(0.8, min(1.6, float(font_scale))), images))
    app.setProperty("archive_scout_theme", tokens.name)
    return tokens


def current(app: QApplication | None = None) -> Tokens:
    app = app or QApplication.instance()
    return DARK if app is not None and app.property("archive_scout_theme") == "dark" else LIGHT
