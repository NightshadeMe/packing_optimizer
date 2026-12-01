"""
GPV Group branding — single source of truth for the app window AND the PDF.

Colours are from the GPV Group Brand Guide (Nov 2023), "Basic elements" p.24:
    Dark blue   #00343a   primary   (text, dark backgrounds, headers)
    Dark green  #007858   primary
    Light green #00a070   primary   (accents, primary actions)
    Digital green #00ffc3 secondary (digital use; used on dark backgrounds only)
White is a brand colour; greys/tints of the dark blue are used for text and
backgrounds. The corporate font is Soho Std: used when installed, otherwise
Segoe UI. The solid "woosh" arrow is used as graphic element / bullet.

Optional logo: a light/white version at  app/assets/gpv_logo.png  is shown at
the right of the header band (app) and of every PDF page header.
"""

import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPalette, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

from app.graphics.views import Palette

# ── Brand colours ────────────────────────────────────────────────────────────
DARK_BLUE     = QColor("#00343a")
DARK_GREEN    = QColor("#007858")
LIGHT_GREEN   = QColor("#00a070")
DIGITAL_GREEN = QColor("#00ffc3")
WHITE         = QColor("#ffffff")

# Neutrals derived from the dark blue (the guide allows greys / tints for UI)
MUTED      = QColor("#587a7e")    # secondary text
RULE       = QColor("#cbd8d6")    # hairlines, borders
SURFACE    = QColor("#f1f4f3")    # window background
TINT_GREEN = QColor("#e3f2ed")    # selected / total-row tint
DISABLED   = QColor("#a9c2bc")

FONT_FAMILIES = ("Soho Std", "Segoe UI", "Arial")
LOGO_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "assets", "gpv_logo.png"))

# Branded colours for the drawings (used by the app views and the PDF)
GPV_PALETTE = Palette(
    box=DARK_BLUE,
    cell=LIGHT_GREEN,
    ghost=QColor("#9db8b3"),
    filled=DARK_GREEN,
    base=DARK_GREEN,
    dim=QColor("#4f7378"),
    title=DARK_BLUE,
    pad=QColor("#8a9a9c"),
    pallet_cell=LIGHT_GREEN,
    font_families=FONT_FAMILIES,
)


def brand_font(size: float, bold: bool = False) -> QFont:
    """A QFont with the brand family list (first installed family wins)."""
    f = QFont()
    f.setFamilies(list(FONT_FAMILIES))
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def paint_woosh(p: QPainter, x: float, y: float, h: float, color: QColor):
    """The solid GPV 'woosh' (right-pointing chevron). The brand guide allows
    the arrow as a stand-alone graphic element and as a bullet."""
    w = h * 0.78
    poly = QPolygonF([
        QPointF(x, y), QPointF(x + w * 0.5, y), QPointF(x + w, y + h / 2),
        QPointF(x + w * 0.5, y + h), QPointF(x, y + h),
        QPointF(x + w * 0.5, y + h / 2),
    ])
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(poly)
    p.restore()


def load_logo() -> QImage | None:
    if os.path.isfile(LOGO_PATH):
        img = QImage(LOGO_PATH)
        if not img.isNull():
            return img
    return None


# ── Application-wide style ───────────────────────────────────────────────────

_STYLESHEET = f"""
QMainWindow, QDialog {{ background:{SURFACE.name()}; }}
QWidget {{ color:{DARK_BLUE.name()}; }}

QGroupBox {{
    background:{WHITE.name()}; border:1px solid {RULE.name()};
    border-radius:5px; margin-top:12px; padding-top:2px;
}}
QGroupBox::title {{
    subcontrol-origin:margin; subcontrol-position:top left;
    left:10px; padding:0 4px; color:{DARK_GREEN.name()}; font-weight:bold;
}}

QPushButton {{
    background:{WHITE.name()}; color:{DARK_BLUE.name()};
    border:1px solid {DARK_BLUE.name()}; border-radius:4px; padding:5px 10px;
}}
QPushButton:hover {{ background:{TINT_GREEN.name()}; }}
QPushButton:pressed {{ background:{RULE.name()}; }}
QPushButton:disabled {{
    color:{DISABLED.name()}; border-color:{RULE.name()}; background:{SURFACE.name()};
}}
QPushButton[primary="true"] {{
    background:{LIGHT_GREEN.name()}; color:{WHITE.name()}; border:none;
    font-weight:bold; font-size:13px;
}}
QPushButton[primary="true"]:hover   {{ background:{DARK_GREEN.name()}; }}
QPushButton[primary="true"]:pressed {{ background:{DARK_BLUE.name()}; }}
QPushButton[accent="dark"] {{
    background:{DARK_BLUE.name()}; color:{WHITE.name()}; border:none; font-weight:bold;
}}
QPushButton[accent="dark"]:hover   {{ background:{DARK_GREEN.name()}; }}
QPushButton[accent="dark"]:pressed {{ background:{LIGHT_GREEN.name()}; }}
QPushButton[accent="dark"]:disabled {{
    background:{DISABLED.name()}; color:{WHITE.name()};
}}

/* Spin boxes / combos keep native Fusion drawing: giving them a custom border
   in QSS replaces their arrow buttons with broken-looking glyphs. */
QLineEdit {{
    background:{WHITE.name()}; border:1px solid {RULE.name()};
    border-radius:3px; padding:2px 4px;
    selection-background-color:{LIGHT_GREEN.name()}; selection-color:{WHITE.name()};
}}
QLineEdit:focus {{ border:1px solid {LIGHT_GREEN.name()}; }}
QComboBox QAbstractItemView {{
    background:{WHITE.name()}; color:{DARK_BLUE.name()};
    selection-background-color:{TINT_GREEN.name()}; selection-color:{DARK_BLUE.name()};
}}

QTabWidget::pane {{ border:1px solid {RULE.name()}; background:{WHITE.name()}; }}
QTabBar::tab {{
    background:{SURFACE.name()}; color:{MUTED.name()}; padding:6px 14px;
    border:1px solid {RULE.name()}; border-bottom:none;
}}
QTabBar::tab:selected {{
    background:{WHITE.name()}; color:{DARK_BLUE.name()}; font-weight:bold;
    border-bottom:3px solid {LIGHT_GREEN.name()};
}}

QTableWidget {{
    background:{WHITE.name()}; gridline-color:{RULE.name()};
    alternate-background-color:{SURFACE.name()};
    selection-background-color:{TINT_GREEN.name()}; selection-color:{DARK_BLUE.name()};
}}
QHeaderView::section {{
    background:{DARK_BLUE.name()}; color:{WHITE.name()}; padding:5px;
    border:none; border-right:1px solid {DARK_GREEN.name()}; font-weight:bold;
}}

QScrollArea {{ border:none; background:transparent; }}
QScrollBar:vertical {{ background:{SURFACE.name()}; width:10px; margin:0; }}
QScrollBar::handle:vertical {{
    background:{DISABLED.name()}; border-radius:5px; min-height:24px;
}}
QScrollBar::handle:vertical:hover {{ background:{LIGHT_GREEN.name()}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height:0; width:0; }}

QToolTip {{
    background:{DARK_BLUE.name()}; color:{WHITE.name()}; border:none; padding:4px;
}}
QStatusBar {{ background:{WHITE.name()}; color:{MUTED.name()}; }}
"""


def apply_theme(app: QApplication):
    """Fusion style + brand palette + stylesheet + brand font, app-wide."""
    app.setStyle("Fusion")

    pal = QPalette()
    pal.setColor(QPalette.Window, SURFACE)
    pal.setColor(QPalette.WindowText, DARK_BLUE)
    pal.setColor(QPalette.Base, WHITE)
    pal.setColor(QPalette.AlternateBase, SURFACE)
    pal.setColor(QPalette.Text, DARK_BLUE)
    pal.setColor(QPalette.Button, WHITE)
    pal.setColor(QPalette.ButtonText, DARK_BLUE)
    pal.setColor(QPalette.Highlight, LIGHT_GREEN)
    pal.setColor(QPalette.HighlightedText, WHITE)
    pal.setColor(QPalette.ToolTipBase, DARK_BLUE)
    pal.setColor(QPalette.ToolTipText, WHITE)
    pal.setColor(QPalette.PlaceholderText, MUTED)
    pal.setColor(QPalette.Link, DARK_GREEN)
    app.setPalette(pal)

    app.setFont(brand_font(9))
    app.setStyleSheet(_STYLESHEET)


# ── Header band ──────────────────────────────────────────────────────────────

class BrandHeader(QWidget):
    """Dark-blue band across the top of the window: woosh, white title and
    (when a logo file is present) the logo at the right."""

    HEIGHT = 52

    def __init__(self, title: str = "Packaging Optimizer", parent=None):
        super().__init__(parent)
        self._title = title
        self._logo = load_logo()
        self.setFixedHeight(self.HEIGHT)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, DARK_BLUE)

        paint_woosh(p, 18, h / 2 - 12, 24, DIGITAL_GREEN)

        p.setPen(WHITE)
        p.setFont(brand_font(15, True))
        p.drawText(QRectF(54, 0, w * 0.6, h), int(Qt.AlignLeft | Qt.AlignVCenter),
                   self._title)

        right = w - 18
        if self._logo is not None:
            lh = 30.0
            lw = lh * self._logo.width() / self._logo.height()
            p.drawImage(QRectF(right - lw, (h - lh) / 2, lw, lh), self._logo)
            right -= lw + 14

        f = brand_font(8, True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
        p.setFont(f)
        p.setPen(DIGITAL_GREEN)
        p.drawText(QRectF(0, 0, right, h), int(Qt.AlignRight | Qt.AlignVCenter),
                   "GPV GROUP")
        p.end()
