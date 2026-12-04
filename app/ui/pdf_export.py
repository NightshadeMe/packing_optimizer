"""
PDF export of one packaging solution.

Page 1  summary + bill of material (every part, quantity, unit price, line total)
Page 2  box drawings:    top / front / side view
Page 3  pallet drawings: top / front / side view
Page 4  3D preview renderings (isometric; only when the 3D view could be rendered)

Uses Qt's QPdfWriter (no extra dependency). The drawings are rendered from the
same scenes the on-screen views use (PackagingView.render_to), so the PDF
always matches what the user sees. The BOM comes from engine.bom, which is
reconciled with the optimizer's cost/unit.

Branding: GPV Group brand guide (Nov 2023) — dark blue / dark green / light
green, the solid "woosh" arrow as graphic element and bullet, white type on
dark blue. Corporate font Soho Std is used if installed, else Segoe UI.
Logos: the white GPV logo in the page header and the "Accomplish more" logo in
the page footer, both SVG from app/static/logos/ (drawn as vectors).

Layout of the drawing pages: all three drawings share ONE scale (so a 585 mm
side is the same length in every view) and are centred on the same vertical
axis through the middle of the box, and the stack is centred on the page.
"""

from datetime import datetime

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QPageSize, QPainter, QPdfWriter, QPen,
)

from app.engine.bom import BomLine, bom_total, build_bom
from app.engine.geometry import (
    compute_front_view, compute_pallet_front_view, compute_pallet_side_view,
    compute_pallet_top_view, compute_side_view, compute_top_view,
)
from app.engine.optimizer import Solution
from app.engine.pallet import PalletStack
from app.graphics.views import PackagingView
from app.ui.theme import (
    DARK_BLUE, DARK_GREEN, DIGITAL_GREEN, FONT_FAMILIES, GPV_PALETTE,
    LIGHT_GREEN, MUTED, RULE, TINT_GREEN, WHITE, footer_logo, header_logo,
    paint_woosh,
)

DPI = 96                      # 96 dpi so scene text sizes match the on-screen views
MARGIN = 42
HEADER_H = 64                 # dark-blue band at the top of every page

# Brand colours, font, palette and woosh come from the shared theme so the app
# window and the PDF can never drift apart.
INK      = DARK_BLUE                 # body text
TOTAL_BG = TINT_GREEN                # total rows
_woosh = paint_woosh


def _money(v: float, digits: int = 2) -> str:
    return f"€{v:,.{digits}f}"


class _Page:
    """Tiny layout helper: a painter plus the printable area."""

    def __init__(self, painter: QPainter, width: int, height: int):
        self.p = painter
        self.w = width
        self.h = height
        self.left = MARGIN
        self.right = width - MARGIN
        self.content_w = self.right - self.left

    def font(self, size: float, bold: bool = False) -> QFont:
        f = QFont()
        f.setFamilies(list(FONT_FAMILIES))     # first installed family wins
        f.setPointSizeF(size)
        f.setBold(bold)
        return f

    def text(self, x, y, w, h, text, size=9, bold=False, color=INK,
             align=Qt.AlignLeft | Qt.AlignVCenter, elide=True):
        self.p.setFont(self.font(size, bold))
        self.p.setPen(color)
        if elide:
            text = QFontMetrics(self.p.font()).elidedText(
                text, Qt.ElideRight, int(w))
        self.p.drawText(QRectF(x, y, w, h), int(align), text)

    def rule(self, y, color=RULE, width=1.0):
        self.p.setPen(QPen(color, width))
        self.p.drawLine(self.left, int(y), self.right, int(y))

    def header(self, title: str, right: str):
        """Full-bleed dark-blue band: GPV logo, divider, white title, date at
        the right. Falls back to woosh + title if the logo file is missing."""
        self.p.fillRect(QRectF(0, 0, self.w, HEADER_H), DARK_BLUE)

        x = float(self.left)
        logo = header_logo()
        if logo is not None:
            lh = 34.0
            x += logo.paint(self.p, x, (HEADER_H - lh) / 2, lh) + 16
            self.p.setPen(QPen(QColor(255, 255, 255, 70), 1))
            self.p.drawLine(int(x), int(HEADER_H * 0.28), int(x), int(HEADER_H * 0.72))
            x += 16
        else:
            _woosh(self.p, x, HEADER_H / 2 - 13, 26, DIGITAL_GREEN)
            x += 36
        self.text(x, 0, self.right - x, HEADER_H, title, size=19, bold=True,
                  color=WHITE)
        self.text(self.left, 0, self.content_w, HEADER_H, right, size=9,
                  color=WHITE, align=Qt.AlignRight | Qt.AlignVCenter)

    def heading(self, y, title) -> float:
        _woosh(self.p, self.left, y + 5, 14, LIGHT_GREEN)
        self.text(self.left + 20, y, self.content_w - 20, 24, title, size=13, bold=True)
        self.rule(y + 27, LIGHT_GREEN, 1.6)
        return y + 38

    def footer(self, page_no, total):
        """'Accomplish more' logo at the left, page number at the right."""
        y = self.h - 34
        self.rule(y - 4, RULE, 0.8)
        logo = footer_logo()
        if logo is not None:
            lh = 15.0
            logo.paint(self.p, self.left, y + 1, lh)
        else:
            _woosh(self.p, self.left, y + 5, 9, LIGHT_GREEN)
            self.text(self.left + 16, y, 300, 18, "GPV GROUP · PACKAGING OPTIMIZER",
                      size=7.5, bold=True, color=DARK_BLUE)
        self.text(self.left, y, self.content_w, 18, f"Page {page_no} of {total}",
                  size=8, color=MUTED, align=Qt.AlignRight | Qt.AlignVCenter)

    def table(self, y, columns, rows, row_h=24, total_row=False) -> float:
        """columns: [(header, width_fraction, 'l'|'r'), ...]; returns new y."""
        widths = [self.content_w * f for _, f, _ in columns]

        def draw_row(yy, cells, h, bold=False, fill=None, color=INK):
            if fill is not None:
                self.p.fillRect(QRectF(self.left, yy, self.content_w, h), fill)
            x = self.left
            for cell, w, (_, _, al) in zip(cells, widths, columns):
                align = (Qt.AlignRight if al == "r" else Qt.AlignLeft) | Qt.AlignVCenter
                if "\n" in cell:      # main line + muted second line
                    main, sub = cell.split("\n", 1)
                    self.text(x + 5, yy + 1, w - 10, h / 2, main, size=8.5,
                              bold=bold, color=color, align=align)
                    self.text(x + 5, yy + h / 2 - 2, w - 10, h / 2, sub, size=7.5,
                              color=MUTED, align=align)
                else:
                    self.text(x + 5, yy, w - 10, h, cell, size=8.5,
                              bold=bold, color=color, align=align)
                x += w

        draw_row(y, [c[0] for c in columns], row_h, bold=True, fill=DARK_BLUE,
                 color=WHITE)
        y += row_h
        for i, row in enumerate(rows):
            last = total_row and i == len(rows) - 1
            h = row_h * 1.5 if any("\n" in c for c in row) else row_h
            draw_row(y, row, h, bold=last, fill=TOTAL_BG if last else None)
            y += h
            self.rule(y, RULE, 0.6)
        return y + 8

    def kv_block(self, y, pairs, cols=2, row_h=22) -> float:
        col_w = self.content_w / cols
        per_col = (len(pairs) + cols - 1) // cols
        for i, (k, v) in enumerate(pairs):
            c, r = divmod(i, per_col)
            x = self.left + c * col_w
            self.text(x, y + r * row_h, col_w * 0.38, row_h, k, size=8.5, color=MUTED)
            self.text(x + col_w * 0.38, y + r * row_h, col_w * 0.60, row_h, v,
                      size=9, bold=True)
        return y + per_col * row_h + 8


def _summary_pairs(sol: Solution, product, weight_g, stack) -> list[tuple[str, str]]:
    pl, pw, ph = product
    pad = sol.layer_pad
    pairs = [
        ("Product", f"{pl:g} × {pw:g} × {ph:g} mm"
                    + (f", {weight_g:g} g" if weight_g else "")),
        ("Orientation in box", f"{sol.orientation_label} mm"),
        ("Box", f"{sol.box.item_code} {sol.box.revision}"),
        ("Layout", f"{sol.x_count} × {sol.y_count} × {sol.layers} layer(s)"),
        ("Dividers X / Y", f"{sol.div_x.item_code} / {sol.div_y.item_code}"),
        ("Units per package", str(sol.total_units)),
        ("Layer pad", f"{pad.item_code} {pad.revision}" if pad else "none"),
        ("Cost per unit", _money(sol.cost_per_unit, 4)),
    ]
    if sol.total_weight_g is not None:
        pairs.append(("Package weight (full)", f"{sol.total_weight_g / 1000:.2f} kg"))
    if stack is not None:
        pairs.append(("Boxes per pallet",
                      f"{stack.total_boxes}  ({stack.count_x}×{stack.count_y}×{stack.layers})"))
        pairs.append(("Units per pallet", str(stack.total_boxes * sol.total_units)))
    return pairs


def _draw_summary_page(pg: _Page, sol, stack, product, weight_g, pages):
    pg.header("Packaging solution", datetime.now().strftime("%Y-%m-%d  %H:%M"))
    y = HEADER_H + 26

    y = pg.kv_block(y, _summary_pairs(sol, product, weight_g, stack))

    # ── Bill of material ──────────────────────────────────────────────────
    y = pg.heading(y + 6, "Bill of material (one package)")
    lines: list[BomLine] = build_bom(sol)
    rows = []
    for l in lines:
        spec = "\n".join(t for t in (l.description, l.note) if t)
        rows.append([l.component, l.item_code, l.revision, spec,
                     str(l.qty), _money(l.unit_price, 4), _money(l.line_total, 4)])
    total = bom_total(lines)
    rows.append(["Total", "", "", "Package material (product not included)", "", "",
                 _money(total, 4)])
    y = pg.table(y, [("Component", .11, "l"), ("Item code", .12, "l"),
                     ("Rev", .085, "l"), ("Description / spec", .375, "l"),
                     ("Qty", .07, "r"), ("Unit price", .12, "r"),
                     ("Line total", .12, "r")],
                 rows, total_row=True)
    pg.text(pg.left, y, pg.content_w, 20,
            f"Cost per unit = {_money(total, 4)} ÷ {sol.total_units} units = "
            f"{_money(total / sol.total_units, 4)}   (product not included)",
            size=8.5, color=MUTED)
    y += 30

    # ── Alternatives ──────────────────────────────────────────────────────
    others = [o for o in sol.pad_options if o is not sol]
    if others:
        y = pg.heading(y, "Alternative layer pads for this layout")
        rows = []
        for o in others:
            name = (f"{o.layer_pad.item_code} {o.layer_pad.revision} "
                    f"({o.layer_pad.thickness:g} mm)") if o.layer_pad else "No pad"
            diff = o.cost_per_unit - sol.cost_per_unit
            rows.append([name, _money(o.total_material_cost, 4),
                         _money(o.cost_per_unit, 4), f"{diff:+.4f}"])
        pg.table(y, [("Layer pad", .46, "l"), ("Package material", .20, "r"),
                     ("Cost / unit", .17, "r"), ("vs. selected", .17, "r")], rows)

    pg.footer(1, pages)


def _draw_views_page(pg: _Page, title, subtitle, views, page_no, pages):
    """views = (top, front, side) PackagingView objects, already drawn.

    All views are rendered at ONE scale and centred on the page's vertical
    axis through the middle of each box (PackagingView.centred_source), so they
    line up instead of drifting left/right with their dimension labels. The
    whole stack is then centred in the free page area."""
    pg.header(title, datetime.now().strftime("%Y-%m-%d  %H:%M"))
    y = HEADER_H + 20
    pg.text(pg.left, y, pg.content_w, 18, subtitle, size=9.5, color=MUTED)
    y += 26

    gap = 12
    area_h = pg.h - y - 48                      # space above the footer
    sources = [v.centred_source() for v in views]
    stack_units = sum(r.height() for r in sources)
    scale = min(pg.content_w / max(r.width() for r in sources),
                (area_h - gap * (len(views) - 1)) / stack_units)

    used = stack_units * scale + gap * (len(views) - 1)
    y += max(0.0, (area_h - used) / 2)          # vertical centring of the stack
    cx = pg.w / 2                               # the shared vertical axis
    for v, src in zip(views, sources):
        w, h = src.width() * scale, src.height() * scale
        v.render_to(pg.p, QRectF(cx - w / 2, y, w, h), src)
        y += h + gap
    pg.footer(page_no, pages)


def _draw_3d_page(pg: _Page, sol, images: list, page_no: int, pages: int):
    """images = [(caption, QImage), ...] stacked, each as large as fits."""
    pg.header("3D preview", datetime.now().strftime("%Y-%m-%d  %H:%M"))
    y = HEADER_H + 20
    pg.text(pg.left, y, pg.content_w, 18,
            f"Box {sol.box.item_code} {sol.box.revision} — {sol.x_count} × {sol.y_count} × "
            f"{sol.layers} layer(s), {sol.total_units} units", size=9.5, color=MUTED)
    y += 30

    cap_h, gap = 22.0, 14.0
    area_h = pg.h - y - 52
    slot_h = (area_h - gap * (len(images) - 1)) / len(images)
    pg.p.setRenderHint(QPainter.SmoothPixmapTransform)
    for caption, img in images:
        pg.text(pg.left, y, pg.content_w, cap_h, caption, size=10, bold=True)
        img_h_max = slot_h - cap_h
        w = min(pg.content_w, img_h_max * img.width() / img.height())
        h = w * img.height() / img.width()
        pg.p.drawImage(QRectF(pg.left + (pg.content_w - w) / 2, y + cap_h, w, h), img)
        pg.p.setPen(QPen(RULE, 0.8))
        pg.p.drawRect(QRectF(pg.left + (pg.content_w - w) / 2, y + cap_h, w, h))
        y += slot_h + gap
    pg.footer(page_no, pages)


def _make_views(geos) -> tuple[PackagingView, PackagingView, PackagingView]:
    views = []
    for geo in geos:
        v = PackagingView(geo.title[2] if geo.title else "", palette=GPV_PALETTE)
        v.draw(geo)
        views.append(v)
    return tuple(views)


def export_solution_pdf(path: str, sol: Solution, stack: PalletStack | None,
                        product: tuple[float, float, float],
                        product_weight_g: float | None = None,
                        views_3d: list | None = None) -> None:
    """Write the PDF. Raises OSError if the file can't be created.

    views_3d: optional [(caption, QImage), ...] from preview3d.render_export_views;
    when given (non-empty) they are added as a final "3D preview" page."""
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setResolution(DPI)
    writer.setTitle(f"Packaging solution — {sol.box.item_code}")
    writer.setCreator("Packaging Optimizer")

    painter = QPainter()
    if not painter.begin(writer):
        raise OSError(f"Cannot write PDF to {path}")
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        pg = _Page(painter, writer.width(), writer.height())
        views_3d = [v for v in (views_3d or []) if v[1] is not None and not v[1].isNull()]
        pages = 4 if views_3d else 3

        _draw_summary_page(pg, sol, stack, product, product_weight_g, pages)

        writer.newPage()
        box_views = _make_views((compute_top_view(sol), compute_front_view(sol),
                                 compute_side_view(sol)))
        _draw_views_page(
            pg, "Package drawings",
            f"Box {sol.box.item_code} {sol.box.revision} — {sol.x_count} × "
            f"{sol.y_count} × {sol.layers} layer(s), {sol.total_units} units",
            box_views, 2, pages)

        writer.newPage()
        if stack is not None:
            pallet_views = _make_views((compute_pallet_top_view(stack),
                                        compute_pallet_front_view(stack),
                                        compute_pallet_side_view(stack)))
            _draw_views_page(
                pg, "Pallet drawings",
                f"{stack.total_boxes} boxes per pallet "
                f"({stack.count_x} × {stack.count_y} × {stack.layers} layers), "
                f"stack height {stack.stack_height:.0f} mm of "
                f"{stack.pallet_max_height:.0f} mm",
                pallet_views, 3, pages)
        else:
            pg.header("Pallet drawings", datetime.now().strftime("%Y-%m-%d  %H:%M"))
            pg.text(pg.left, HEADER_H + 26, pg.content_w, 24,
                    "This box does not fit on the pallet within the "
                    "configured maximum height — no pallet drawings.",
                    size=10, color=MUTED, elide=False)
            pg.footer(3, pages)

        if views_3d:
            writer.newPage()
            _draw_3d_page(pg, sol, views_3d, 4, pages)
    finally:
        painter.end()
