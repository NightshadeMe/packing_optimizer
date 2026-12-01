from typing import Optional

from PySide6.QtWidgets import QGraphicsScene, QGraphicsView
from PySide6.QtGui import QPen, QBrush, QColor, QFont, QWheelEvent, QPainter, QTransform
from PySide6.QtCore import Qt, QRectF

from app.engine.geometry import ViewGeometry, DimLine
from app.engine.optimizer import Solution
from app.engine.pallet import PalletStack
from app.engine.geometry import (
    compute_top_view, compute_front_view, compute_side_view,
    compute_pallet_top_view, compute_pallet_front_view, compute_pallet_side_view,
)

COLOR_BOX    = QColor("#2c3e50")
COLOR_CELL   = QColor("#3498db")
COLOR_GHOST  = QColor("#c8a800")
COLOR_FILLED = QColor("#e05c00")
COLOR_BASE   = QColor("#c0392b")
COLOR_DIM    = QColor("#c0392b")
COLOR_TITLE  = QColor("#1a252f")
COLOR_BG     = QColor("#f8f9fa")
# Layer pad — distinct grey/green so it reads as a separate physical part
# from the (red) divider base plates it sits between. See geometry.py's
# pad_rects (Fix #1 vertical-capacity fix: pads now occupy real drawn
# vertical space instead of being invisible cost-only line items).
COLOR_PAD    = QColor("#7f8c8d")

CELL_ALPHA = 80
TICK       = 6


class Palette:
    """Colours + font of a drawing. DEFAULT_PALETTE reproduces the on-screen
    look exactly; the PDF export passes a branded one."""

    def __init__(self, box=COLOR_BOX, cell=COLOR_CELL, ghost=COLOR_GHOST,
                 filled=COLOR_FILLED,      # divider walls and base plates
                 base=COLOR_BASE,          # outline of base plates
                 dim=COLOR_DIM, title=COLOR_TITLE, pad=COLOR_PAD,
                 pallet_cell: Optional[QColor] = None,   # replaces geometry's pallet-box colour
                 font_families: tuple = ("Segoe UI",)):
        self.box, self.cell, self.ghost = box, cell, ghost
        self.filled, self.base, self.dim = filled, base, dim
        self.title, self.pad = title, pad
        self.pallet_cell = pallet_cell
        self.font_families = font_families


DEFAULT_PALETTE = Palette()


def _font(pal: Palette, size: int, weight=QFont.Normal) -> QFont:
    f = QFont()
    f.setFamilies(list(pal.font_families))   # first installed family wins
    f.setPointSize(size)
    f.setWeight(weight)
    return f


class PackagingView(QGraphicsView):
    def __init__(self, title: str, parent=None, palette: Palette = DEFAULT_PALETTE):
        super().__init__(parent)
        self.title = title
        self.palette = palette
        self._box_rect: QRectF | None = None
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QBrush(COLOR_BG))
        self.setMinimumSize(220, 180)
        # NoAnchor: Qt never touches our transform automatically.
        self.setResizeAnchor(QGraphicsView.NoAnchor)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)

        self._fit_on_next_draw = True
        self._content_rect: QRectF | None = None
        self._drawing = False

    # ── fit helper ────────────────────────────────────────────────────────────

    def _fit_to_content(self):
        """Fit content rect into the viewport using Qt's fitInView."""
        if self._content_rect is not None:
            self.fitInView(self._content_rect, Qt.KeepAspectRatio)

    # ── wheel zoom ────────────────────────────────────────────────────────────

    def wheelEvent(self, event: QWheelEvent):
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.scale(factor, factor)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)

    # ── resize: do nothing — transform is managed entirely by draw() ──────────

    def resizeEvent(self, event):
        # Call super so Qt updates scrollbar geometry, but do NOT touch the
        # view transform. The diagram will stay at the same scale; if the
        # window grows the extra space is just background. reset_zoom() +
        # the next draw() is the only thing that changes the fit.
        super().resizeEvent(event)

    # ── draw ──────────────────────────────────────────────────────────────────

    def draw(self, geo: ViewGeometry):
        self._drawing = True
        try:
            self._scene.clear()

            pal = self.palette
            if geo.cell_color:
                cell_color = pal.pallet_cell or QColor(geo.cell_color)
            else:
                cell_color = pal.cell

            pen_box    = QPen(pal.box,    2)
            pen_ghost  = QPen(pal.ghost,  0.8, Qt.DashLine)
            pen_filled = QPen(pal.filled, 2.0, Qt.SolidLine)
            pen_cell   = QPen(cell_color,   1)
            pen_dim    = QPen(pal.dim,    1)
            pen_base   = QPen(pal.base,   1)
            base_brush = QBrush(QColor(pal.filled.red(), pal.filled.green(),
                                       pal.filled.blue(), 180))
            pen_pad    = QPen(pal.pad,    1)
            pad_brush  = QBrush(QColor(pal.pad.red(), pal.pad.green(),
                                       pal.pad.blue(), 200))
            cell_brush = QBrush(QColor(
                cell_color.red(), cell_color.green(), cell_color.blue(), CELL_ALPHA))

            font_title = _font(pal, 24, QFont.Bold)
            font_dim   = _font(pal, 21)

            r = geo.box_rect
            self._box_rect = QRectF(r.x, r.y, r.w, r.h)
            self._scene.addRect(r.x, r.y, r.w, r.h, pen_box, QBrush(Qt.NoBrush))

            for x1, y1, x2, y2 in geo.ghost_lines:
                self._scene.addLine(x1, y1, x2, y2, pen_ghost)

            for x1, y1, x2, y2 in geo.filled_lines:
                self._scene.addLine(x1, y1, x2, y2, pen_filled)

            for br in geo.base_rects:
                self._scene.addRect(br.x, br.y, br.w, br.h, pen_base, base_brush)

            for pr in geo.pad_rects:
                item = self._scene.addRect(pr.x, pr.y, pr.w, pr.h, pen_pad, pad_brush)
                item.setToolTip(f"Layer pad — {pr.h:.1f} mm")

            for cell in geo.cells:
                item = self._scene.addRect(
                    cell.x, cell.y, cell.w, cell.h, pen_cell, cell_brush)
                item.setToolTip(f"{cell.w:.0f} × {cell.h:.0f} mm")
                item.setAcceptHoverEvents(True)

            for dl in geo.dim_lines:
                self._draw_dim(dl, pen_dim, font_dim)

            tx, ty, text = geo.title
            t = self._scene.addText(text, font_title)
            t.setPos(tx - t.boundingRect().width() / 2, ty)   # centred on the real width
            t.setDefaultTextColor(pal.title)

            scene_rect = self._scene.sceneRect()
            if geo.fit_rect is not None:
                fr = geo.fit_rect
                scene_rect = scene_rect.united(QRectF(fr.x, fr.y, fr.w, fr.h))
            padded = scene_rect.adjusted(-55, -65, 55, 45)
            self._scene.setSceneRect(padded)
            self._content_rect = padded

            if self._fit_on_next_draw:
                self._fit_on_next_draw = False
                self._fit_to_content()

        finally:
            self._drawing = False

    def _draw_dim(self, dl: DimLine, pen: QPen, font: QFont):
        s = self._scene
        s.addLine(dl.x1, dl.y1, dl.x2, dl.y2, pen)

        if dl.tick_dir == "v":
            s.addLine(dl.x1, dl.y1 - TICK, dl.x1, dl.y1 + TICK, pen)
            s.addLine(dl.x2, dl.y2 - TICK, dl.x2, dl.y2 + TICK, pen)
            if dl.y1 > 0:
                s.addLine(dl.x1, 0, dl.x1, dl.y1, QPen(pen.color(), 0.5, Qt.DotLine))
                s.addLine(dl.x2, 0, dl.x2, dl.y2, QPen(pen.color(), 0.5, Qt.DotLine))
        else:
            s.addLine(dl.x1 - TICK, dl.y1, dl.x1 + TICK, dl.y1, pen)
            s.addLine(dl.x2 - TICK, dl.y2, dl.x2 + TICK, dl.y2, pen)
            if dl.x1 < 0:
                s.addLine(0, dl.y1, dl.x1, dl.y1, QPen(pen.color(), 0.5, Qt.DotLine))
                s.addLine(0, dl.y2, dl.x2, dl.y2, QPen(pen.color(), 0.5, Qt.DotLine))

        t = s.addText(dl.text, font)
        t.setDefaultTextColor(pen.color())
        if dl.text_x > max(dl.x1, dl.x2):
            t.setPos(dl.text_x, dl.text_y - 21)
        else:
            # right-align against the dimension line using the real text width
            # (an estimated per-character width only worked for one font)
            t.setPos(dl.text_x - t.boundingRect().width(), dl.text_y - 21)

    def centred_source(self) -> QRectF:
        """The drawing's content rect widened so that the BOX is exactly in its
        horizontal middle. Dimension labels sit on one side of the box, so the
        raw content rect is lopsided; rendering that would shift each drawing
        sideways by a different amount."""
        cr = self._content_rect
        if cr is None:
            return QRectF()
        if self._box_rect is None:
            return QRectF(cr)
        cx = self._box_rect.center().x()
        half = max(cx - cr.left(), cr.right() - cx)
        return QRectF(cx - half, cr.top(), 2 * half, cr.height())

    def render_to(self, painter, target: QRectF, source: QRectF | None = None):
        """Paint the drawing onto any QPainter — used by the PDF export so it
        reuses exactly the scene the on-screen view shows, regardless of
        zoom/pan state. `source` defaults to the whole content rect; with an
        explicit source the caller controls the exact scale."""
        if self._content_rect is None:
            return
        self._scene.render(painter, target,
                           source if source is not None else self._content_rect,
                           Qt.KeepAspectRatio)

    def reset_zoom(self):
        """Request fit-to-view on the next draw (called before a new optimizer run)."""
        self._fit_on_next_draw = True

    def clear_view(self):
        self._scene.clear()
        self._content_rect = None
        self._fit_on_next_draw = True


def draw_solution(sol: Solution,
                  top_view: PackagingView,
                  front_view: PackagingView,
                  side_view: PackagingView):
    top_view.draw(compute_top_view(sol))
    front_view.draw(compute_front_view(sol))
    side_view.draw(compute_side_view(sol))


def draw_pallet_stack(stack: PalletStack,
                      top_view: PackagingView,
                      front_view: PackagingView,
                      side_view: PackagingView):
    top_view.draw(compute_pallet_top_view(stack))
    front_view.draw(compute_pallet_front_view(stack))
    side_view.draw(compute_pallet_side_view(stack))