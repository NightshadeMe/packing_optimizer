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

Logos (SVG, in app/static/logos/):
    GPV_Logo_White.svg                  header band — app window and every PDF page
    Accomplish_more_Solid_Dark_green.svg  footer — app status bar and every PDF page
They are drawn as vectors (sharp at any size, also inside the PDF). If a file
is missing the header/footer falls back to the woosh + text, so the app never
fails because of a logo.
"""

import os
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBitmap, QColor, QFont, QImage, QPainter, QPalette, QPolygonF, QRegion,
)
from PySide6.QtSvg import QSvgRenderer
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
LOGO_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "static", "logos"))
HEADER_LOGO_FILE = "GPV_Logo_White.svg"
FOOTER_LOGO_FILE = "Accomplish_more_Solid_Dark_green.svg"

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


class SvgLogo:
    """A vector logo cropped to its real artwork.

    Logo exports usually sit on a much larger canvas (the tagline file is an
    A4-sized page with the artwork in a thin strip), so drawing the file as-is
    would give a tiny, off-centre logo. The artwork bounds are measured once
    by rendering the SVG and finding the non-transparent area; the renderer's
    viewBox is then set to exactly that.
    """

    _MEASURE_WIDTH = 1600     # px used to measure the bounds (precision ~0.1 %)

    def __init__(self, path: str):
        self._renderer = QSvgRenderer(path)
        self.valid = self._renderer.isValid()
        self.aspect = 1.0                      # width / height of the artwork
        if not self.valid:
            return
        canvas = self._renderer.viewBoxF()
        w = self._MEASURE_WIDTH
        h = max(1, int(w * canvas.height() / canvas.width()))
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        self._renderer.render(p)
        p.end()
        box = QRegion(QBitmap.fromImage(img.createAlphaMask())).boundingRect()
        if box.isEmpty():                      # nothing drawn: keep full canvas
            self._art = QRectF(canvas)
        else:
            k = canvas.width() / w
            pad = 1.0                          # one measuring pixel of safety
            self._art = QRectF(canvas.x() + box.x() * k - pad,
                               canvas.y() + box.y() * k - pad,
                               box.width() * k + 2 * pad,
                               box.height() * k + 2 * pad).intersected(canvas)
        self._renderer.setViewBox(self._art)
        self.aspect = self._art.width() / self._art.height()

    def width_for_height(self, height: float) -> float:
        return height * self.aspect

    def paint(self, painter: QPainter, x: float, y: float, height: float) -> float:
        """Draw with its top-left at (x, y); returns the drawn width."""
        w = self.width_for_height(height)
        self._renderer.render(painter, QRectF(x, y, w, height))
        return w


@lru_cache(maxsize=None)
def _load_logo(filename: str) -> SvgLogo | None:
    path = os.path.join(LOGO_DIR, filename)
    if not os.path.isfile(path):
        return None
    logo = SvgLogo(path)
    return logo if logo.valid else None


def header_logo() -> SvgLogo | None:
    """White GPV logo for dark-blue header bands (None if the file is missing)."""
    return _load_logo(HEADER_LOGO_FILE)


def footer_logo() -> SvgLogo | None:
    """'Accomplish more' tagline logo for footers on a light background."""
    return _load_logo(FOOTER_LOGO_FILE)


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
QPushButton[tab="true"]:checked {{
    background:{DARK_BLUE.name()}; color:{WHITE.name()}; border:1px solid {DARK_BLUE.name()};
    font-weight:bold;
}}
QPushButton[tab="true"]:checked:disabled {{ background:{DISABLED.name()}; }}
QSlider::groove:horizontal {{ height:4px; background:{RULE.name()}; border-radius:2px; }}
QSlider::sub-page:horizontal {{ background:{LIGHT_GREEN.name()}; border-radius:2px; }}
QSlider::handle:horizontal {{
    background:{WHITE.name()}; border:2px solid {LIGHT_GREEN.name()};
    width:12px; height:12px; margin:-6px 0; border-radius:8px;
}}
QSlider::handle:horizontal:disabled {{ border-color:{DISABLED.name()}; }}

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
    """Dark-blue band across the top of the window: GPV logo, then the white
    title. Falls back to the woosh and a 'GPV GROUP' text if the logo file is
    missing."""

    HEIGHT = 56
    LOGO_H = 30

    def __init__(self, title: str = "Packaging Optimizer", parent=None):
        super().__init__(parent)
        self._title = title
        self._logo = header_logo()
        self.setFixedHeight(self.HEIGHT)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, DARK_BLUE)

        x = 18.0
        if self._logo is not None:
            x += self._logo.paint(p, x, (h - self.LOGO_H) / 2, self.LOGO_H)
            x += 16
            p.setPen(QColor(255, 255, 255, 70))          # thin divider
            p.drawLine(int(x), int(h * 0.28), int(x), int(h * 0.72))
            x += 16
        else:
            paint_woosh(p, x, h / 2 - 12, 24, DIGITAL_GREEN)
            x += 36
            f = brand_font(8, True)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
            p.setFont(f)
            p.setPen(DIGITAL_GREEN)
            p.drawText(QRectF(0, 0, w - 18, h), int(Qt.AlignRight | Qt.AlignVCenter),
                       "GPV GROUP")

        p.setPen(WHITE)
        p.setFont(brand_font(15, True))
        p.drawText(QRectF(x, 0, w - x, h), int(Qt.AlignLeft | Qt.AlignVCenter),
                   self._title)
        p.end()


class FooterLogo(QWidget):
    """The 'Accomplish more' logo, for the window's status bar (light bg)."""

    LOGO_H = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logo = footer_logo()
        if self._logo is not None:
            self.setFixedSize(QSize(int(self._logo.width_for_height(self.LOGO_H)) + 12,
                                    self.LOGO_H + 8))
        else:
            self.setFixedSize(0, 0)

    def paintEvent(self, _event):
        if self._logo is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._logo.paint(p, 6, 4, self.LOGO_H)
        p.end()
