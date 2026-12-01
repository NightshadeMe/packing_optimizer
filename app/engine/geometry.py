"""
Geometry module
"""

from dataclasses import dataclass, field
from typing import Optional
from app.engine.optimizer import Solution
from app.engine.pallet import PalletStack

MARGIN = 40
TICK   = 6


@dataclass
class Rect:
    x: float; y: float; w: float; h: float


@dataclass
class DimLine:
    x1: float; y1: float
    x2: float; y2: float
    tick_dir: str
    text: str
    text_x: float; text_y: float


@dataclass
class ViewGeometry:
    box_rect:      Rect
    cells:         list[Rect]
    ghost_lines:   list[tuple[float,float,float,float]]
    filled_lines:  list[tuple[float,float,float,float]]
    base_rects:    list[Rect]
    title:         tuple[float, float, str]
    dim_lines:     list[DimLine] = field(default_factory=list)
    # Layer pads, drawn as thin distinct-colored bands between (and,
    # without a lid, below/above) divider layers — see compute_front_view /
    # compute_side_view. Empty list if the solution has no pad.
    pad_rects:     list[Rect] = field(default_factory=list)
    # Optional override for the cell fill/border color (hex string, e.g.
    # "#c0782e"). None means use the view's default (product-cell blue).
    # Used by pallet views to render boxes in a distinct cardboard tone.
    cell_color:    Optional[str] = None
    # Optional rect that the view must fit when computing zoom/scale, in
    # addition to the auto-computed bounding box of drawn items. Used by
    # paired pallet views (front/side) to force an identical mm-per-pixel
    # scale between them even though their true content widths differ
    # (pallet length 1200mm vs width 800mm) — without this, each view
    # would independently fitInView to its own aspect ratio and the same
    # physical box height would render at different pixel heights in each.
    fit_rect:      Optional[Rect] = None


# ── dim helpers ───────────────────────────────────────────────────────────────

def _dim_h(x1, x2, y, label):
    return DimLine(x1, y, x2, y, "v", label, (x1+x2)/2, y+14)

def _dim_v(y1, y2, x, label):
    return DimLine(x, y1, x, y2, "h", label, x-14, (y1+y2)/2)


# ── grid builder (top view) ───────────────────────────────────────────────────

def _build_grid(
    end_step, offset, step, slot_width,
    total_slots, multiplier, filled_count,
    run_a, run_b, orient, product_dim,
    limit=None,
):
    pitch       = step + slot_width
    group_pitch = multiplier * pitch
    inner_space = group_pitch - slot_width
    cell_margin = max(0.0, (inner_space - product_dim) / 2.0)
    base        = end_step + offset

    def line(pos):
        return (pos, run_a, pos, run_b) if orient == "v" else (run_a, pos, run_b, pos)

    # Ghost lines only mark "available slot positions"; clamp them to the box
    # (limit) so they never get drawn outside it.
    ghosts  = [line(base + i * pitch) for i in range(total_slots)
               if limit is None or base + i * pitch <= limit]
    filled  = []
    origins = []
    for g in range(filled_count):
        pos = base + g * group_pitch
        filled.append(line(pos))
        origins.append(pos + slot_width + cell_margin)
    filled.append(line(base + filled_count * group_pitch))
    return ghosts, filled, origins


# ── band builder (front view — slot teeth visible from front) ─────────────────

def _build_band(
    end_step, offset, step, slot_width,
    total_slots, multiplier, filled_count,
    product_dim, band_bottom, base_height, slot_depth,
    limit=None,
):
    pitch       = step + slot_width
    group_pitch = multiplier * pitch
    inner_space = group_pitch - slot_width
    cell_margin = max(0.0, (inner_space - product_dim) / 2.0)
    base        = end_step + offset

    base_top = band_bottom - base_height
    slot_top = base_top - slot_depth

    ghosts  = []
    filled  = []
    b_rects = []
    origins = []

    for i in range(total_slots):
        x = base + i * pitch
        if limit is not None and x > limit:
            break
        ghosts.append((x, slot_top, x, base_top))

    for g in range(filled_count):
        x = base + g * group_pitch
        filled.append((x, slot_top, x, base_top))
        b_rects.append(Rect(x, base_top, slot_width, base_height))
        origins.append(x + slot_width + cell_margin)

    x_close = base + filled_count * group_pitch
    filled.append((x_close, slot_top, x_close, base_top))
    b_rects.append(Rect(x_close, base_top, slot_width, base_height))

    return ghosts, filled, b_rects, origins


# ── Top View (XY) ─────────────────────────────────────────────────────────────

def compute_top_view(sol: Solution) -> ViewGeometry:
    div_x = sol.div_x
    div_y = sol.div_y
    p_l, p_w, _ = sol.orientation
    mx, my = sol.x_multiplier, sol.y_multiplier
    xd = sol.x_box_dim
    yd = sol.y_box_dim

    g_x, f_x, xs = _build_grid(
        div_x.end_step_length, sol.x_offset,
        div_x.step_interval, div_x.slot_width,
        sol.x_slots_total, mx, sol.x_count,
        0, yd, "v", p_l, limit=xd)

    g_y, f_y, ys = _build_grid(
        div_y.end_step_length, sol.y_offset,
        div_y.step_interval, div_y.slot_width,
        sol.y_slots_total, my, sol.y_count,
        0, xd, "h", p_w, limit=yd)

    cells = [Rect(x, y, p_l, p_w) for x in xs for y in ys]

    dim_lines = [
        _dim_h(0, xd, yd + MARGIN * 0.7, f"X  {xd:.0f} mm"),
        _dim_v(0, yd, -MARGIN * 0.7,     f"Y  {yd:.0f} mm"),
    ]
    title = (xd / 2, -MARGIN * 1.6,
             f"Top View (XY)  —  {sol.x_count} × {sol.y_count}")
    return ViewGeometry(Rect(0, 0, xd, yd),
                        cells, g_x + g_y, f_x + f_y, [], title, dim_lines)


# ── Front View (XZ) ───────────────────────────────────────────────────────────

def compute_front_view(sol: Solution) -> ViewGeometry:
    div_x   = sol.div_x
    p_l, _, p_h = sol.orientation
    mx      = sol.x_multiplier
    # Fix #3: use the shared stacking pitch (max of div_x/div_y total_height),
    # not div_x's own height in isolation — this is what optimizer.py
    # actually used to compute sol.layers, and it's what the Side View uses
    # too, so both views' layer boundaries line up with each other and with
    # the real layer count. div_x's own base_height/slot_depth (below) still
    # drive where ITS OWN slot teeth are drawn within that shared band — if
    # div_x is the shorter of the pair, its band will visibly not reach the
    # top of the layer, which is an accurate reflection of the mismatch
    # (see validator.py / the Fix #3 write-up for why mismatches aren't
    # rejected outright).
    layer_h = sol.layer_pitch
    H       = sol.box.height
    xd      = sol.x_box_dim

    pad_thickness = sol.layer_pad.thickness if sol.layer_pad else 0.0
    has_lid       = sol.has_lid

    cells        = []
    ghost_lines  = []
    filled_lines = []
    base_rects   = []
    pad_rects    = []
    dim_lines    = []

    # No bottom pad when the box has a lid (user-specified rule) — the box
    # floor does that job. Otherwise a pad sits under the very first layer
    # too.
    z = 0.0 if has_lid else pad_thickness
    if not has_lid and pad_thickness > 0:
        pad_rects.append(Rect(0, H - pad_thickness, xd, pad_thickness))

    for layer in range(sol.layers):
        base_z     = z
        f_band_bot = H - base_z
        f_band_top = H - (base_z + layer_h)
        f_prod_top = H - (base_z + p_h)

        filled_lines.append((0, f_band_top, xd, f_band_top))

        g, f, br, xs = _build_band(
            div_x.end_step_length, sol.x_offset,
            div_x.step_interval, div_x.slot_width,
            sol.x_slots_total, mx, sol.x_count, p_l,
            f_band_bot, div_x.base_height, div_x.slot_depth, limit=xd)
        ghost_lines  += g
        filled_lines += f
        base_rects   += br
        cells += [Rect(x, f_prod_top, p_l, p_h) for x in xs]

        if layer == 0:
            lx = xd + MARGIN * 0.5
            dim_lines.append(DimLine(
                lx, f_band_top, lx, f_band_bot, "h",
                f"{layer_h:.0f} mm",
                lx + 6, (f_band_top + f_band_bot) / 2 - 7))

        z += layer_h
        # A pad always sits above every layer (between it and the next
        # layer, or under the lid if this was the last one).
        if pad_thickness > 0:
            pad_rects.append(Rect(0, H - (z + pad_thickness), xd, pad_thickness))
        z += pad_thickness

    dim_lines += [
        _dim_h(0, xd, H + MARGIN * 0.7, f"X  {xd:.0f} mm"),
        _dim_v(0, H,  -MARGIN * 0.7, f"Z  {H:.0f} mm"),
    ]
    title = (xd / 2, -MARGIN * 1.6,
             f"Front View (XZ)  —  {sol.layers} layer(s)")
    return ViewGeometry(Rect(0, 0, xd, H),
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines,
                        pad_rects=pad_rects)


# ── Side View (YZ) ────────────────────────────────────────────────────────────

def compute_side_view(sol: Solution) -> ViewGeometry:
    div_y   = sol.div_y
    _, p_w, p_h = sol.orientation
    my      = sol.y_multiplier
    # Fix #3 (was the confirmed bug: this used to hard-code
    # sol.div_x.total_height here, so whenever div_x/div_y heights
    # differed — as some real divider pairs do — this view silently drew
    # the WRONG divider's height. Now uses the same shared stacking pitch
    # as the Front View so both stay consistent with each other and with
    # optimizer.py's actual layer count.
    layer_h = sol.layer_pitch
    H       = sol.box.height
    yd      = sol.y_box_dim

    pad_thickness = sol.layer_pad.thickness if sol.layer_pad else 0.0
    has_lid       = sol.has_lid

    cells        = []
    ghost_lines  = []
    filled_lines = []
    base_rects   = []
    pad_rects    = []
    dim_lines    = []

    z = 0.0 if has_lid else pad_thickness
    if not has_lid and pad_thickness > 0:
        pad_rects.append(Rect(0, H - pad_thickness, yd, pad_thickness))

    for layer in range(sol.layers):
        base_z     = z
        f_band_bot = H - base_z
        f_band_top = H - (base_z + layer_h)
        f_prod_top = H - (base_z + p_h)

        # Draw top edge of each band (skip f_band_bot — always a duplicate).
        filled_lines.append((0, f_band_top, yd, f_band_top))

        # Use _build_band so slot teeth appear just like the front view.
        g, f, br, ys = _build_band(
            div_y.end_step_length, sol.y_offset,
            div_y.step_interval, div_y.slot_width,
            sol.y_slots_total, my, sol.y_count, p_w,
            f_band_bot, div_y.base_height, div_y.slot_depth, limit=yd)
        ghost_lines  += g
        filled_lines += f
        base_rects   += br

        cells += [Rect(y, f_prod_top, p_w, p_h) for y in ys]

        if layer == 0:
            lx = yd + MARGIN * 0.5
            dim_lines.append(DimLine(
                lx, f_band_top, lx, f_band_bot, "h",
                f"{layer_h:.0f} mm",
                lx + 6, (f_band_top + f_band_bot) / 2 - 7))

        z += layer_h
        if pad_thickness > 0:
            pad_rects.append(Rect(0, H - (z + pad_thickness), yd, pad_thickness))
        z += pad_thickness

    dim_lines += [
        _dim_h(0, yd, H + MARGIN * 0.7, f"Y  {yd:.0f} mm"),
        _dim_v(0, H,  -MARGIN * 0.7, f"Z  {H:.0f} mm"),
    ]
    title = (yd / 2, -MARGIN * 1.6,
             f"Side View (YZ)  —  {sol.y_count} col(s)")
    return ViewGeometry(Rect(0, 0, yd, H),
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines,
                        pad_rects=pad_rects)


# ══════════════════════════════════════════════════════════════════════════════
# Pallet stacking views — how the outer box (from the selected Solution) stacks
# on a standard EURO pallet. These render at a coarser grain than the box
# views above: each "cell" is a whole box (not a product), and the pallet
# deck is drawn using the same base_rect styling as a divider base plate.
#
# The pallet's own footprint (1200 x 800mm) is fixed; the box grid is always
# centered within it (both axes) since count_x/count_y are floor()'d and
# rarely fill the pallet exactly.
#
# Front (1200mm wide canvas) and Side (800mm wide canvas) would, if fit
# independently, end up at different mm-per-pixel scales — making the same
# physical box height render at different pixel heights and the ground line
# sit at different pixel rows in each view. To prevent that, both views set
# fit_rect to the SAME size (pallet_length x pallet_max_height); the Side
# view's true 800mm-wide content is drawn centered within that wider virtual
# frame, so both views end up fit to an identical bounding box and therefore
# an identical scale.
# ══════════════════════════════════════════════════════════════════════════════

PALLET_CELL_COLOR = "#c0782e"   # cardboard-box tone, distinct from product blue


# ── Pallet Top View (XY) ──────────────────────────────────────────────────────

def compute_pallet_top_view(stack: PalletStack) -> ViewGeometry:
    pl, pw = stack.pallet_length, stack.pallet_width
    bx, by = stack.box_x_dim, stack.box_y_dim

    used_x = stack.count_x * bx
    used_y = stack.count_y * by
    off_x  = (pl - used_x) / 2.0
    off_y  = (pw - used_y) / 2.0

    cells = [
        Rect(off_x + cx * bx, off_y + cy * by, bx, by)
        for cx in range(stack.count_x)
        for cy in range(stack.count_y)
    ]

    dim_lines = [
        _dim_h(0, pl, pw + MARGIN * 0.7, f"X  {pl:.0f} mm"),
        _dim_v(0, pw, -MARGIN * 0.7,     f"Y  {pw:.0f} mm"),
    ]
    title = (pl / 2, -MARGIN * 1.6,
             f"Pallet Top View (XY)  —  {stack.count_x} × {stack.count_y} = "
             f"{stack.count_x * stack.count_y} boxes/layer")
    return ViewGeometry(Rect(0, 0, pl, pw),
                        cells, [], [], [], title, dim_lines,
                        cell_color=PALLET_CELL_COLOR)


# ── Pallet Front View (XZ) ────────────────────────────────────────────────────
#
# The drawing canvas always spans the FULL pallet_max_height (not just the
# achieved stack height). This means any unused headroom — from the layer
# count being floor()'d — shows up naturally as empty space above the stack,
# with a dashed ghost line marking where the actual stack top sits, rather
# than needing separate off-canvas annotation.

def compute_pallet_front_view(stack: PalletStack) -> ViewGeometry:
    pl      = stack.pallet_length
    H_env   = stack.pallet_max_height   # full canvas height = user's limit
    deck_h  = stack.deck_height
    box_h   = stack.box_height
    bx      = stack.box_x_dim
    cx      = stack.count_x

    def scene_y(h):  # physical height above ground -> scene y (0 = top)
        return H_env - h

    # Center the visible row of boxes within the pallet length (requirement:
    # boxes centered on the pallet when they don't fill it exactly). The deck
    # itself always spans the FULL pallet length regardless of centering.
    used_x = cx * bx
    off_x  = (pl - used_x) / 2.0

    cells        = []
    filled_lines = []
    base_rects   = []
    ghost_lines  = []
    dim_lines    = []

    # Pallet deck at the bottom of the canvas — full pallet length
    base_rects.append(Rect(0, scene_y(deck_h), pl, deck_h))
    filled_lines.append((0, scene_y(deck_h), pl, scene_y(deck_h)))

    for layer in range(stack.layers):
        base_z      = deck_h + layer * box_h
        f_layer_top = scene_y(base_z + box_h)

        filled_lines.append((0, f_layer_top, pl, f_layer_top))
        cells += [Rect(off_x + j * bx, f_layer_top, bx, box_h) for j in range(cx)]

    # Dashed line marking the top of the achieved stack, if there's unused
    # headroom up to the user's max-height limit.
    if stack.stack_height < H_env:
        stack_top_y = scene_y(stack.stack_height)
        ghost_lines.append((0, stack_top_y, pl, stack_top_y))

    dim_lines += [
        _dim_h(0, pl,    H_env + MARGIN * 0.7, f"X  {pl:.0f} mm"),
        _dim_v(0, H_env, -MARGIN * 0.7, f"Z  {H_env:.0f} mm max"),
    ]
    title = (pl / 2, -MARGIN * 1.6,
             f"Pallet Front View (XZ)  —  {stack.layers} layer(s), "
             f"{stack.stack_height:.0f}/{H_env:.0f} mm")
    box_rect = Rect(0, 0, pl, H_env)
    return ViewGeometry(box_rect,
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines,
                        cell_color=PALLET_CELL_COLOR,
                        fit_rect=box_rect)


# ── Pallet Side View (YZ) ─────────────────────────────────────────────────────
#
# Drawn at true 800mm pallet width, but centered within a VIRTUAL frame the
# same width as the front view's pallet length (1200mm) — via fit_rect — so
# both views end up scaled identically. See module-level comment above.

def compute_pallet_side_view(stack: PalletStack) -> ViewGeometry:
    pw            = stack.pallet_width
    ref_width     = stack.pallet_length   # match front view's frame width
    H_env         = stack.pallet_max_height
    deck_h        = stack.deck_height
    box_h         = stack.box_height
    by            = stack.box_y_dim
    cy            = stack.count_y

    def scene_y(h):
        return H_env - h

    # Position of the TRUE 800mm-wide pallet outline within the wider
    # 1200mm-wide virtual reference frame (centers the pallet in the frame).
    outline_x = (ref_width - pw) / 2.0

    # Center the visible row of boxes within the pallet width, same as front.
    used_y  = cy * by
    box_off = (pw - used_y) / 2.0
    box_x0  = outline_x + box_off

    cells        = []
    filled_lines = []
    base_rects   = []
    ghost_lines  = []
    dim_lines    = []

    base_rects.append(Rect(outline_x, scene_y(deck_h), pw, deck_h))
    filled_lines.append((outline_x, scene_y(deck_h), outline_x + pw, scene_y(deck_h)))

    for layer in range(stack.layers):
        base_z      = deck_h + layer * box_h
        f_layer_top = scene_y(base_z + box_h)

        filled_lines.append((outline_x, f_layer_top, outline_x + pw, f_layer_top))
        cells += [Rect(box_x0 + j * by, f_layer_top, by, box_h) for j in range(cy)]

    if stack.stack_height < H_env:
        stack_top_y = scene_y(stack.stack_height)
        ghost_lines.append((outline_x, stack_top_y, outline_x + pw, stack_top_y))

    dim_lines += [
        _dim_h(outline_x, outline_x + pw, H_env + MARGIN * 0.7, f"Y  {pw:.0f} mm"),
        _dim_v(0, H_env, outline_x - MARGIN * 0.7,        f"Z  {H_env:.0f} mm max"),
    ]
    title = (outline_x + pw / 2, -MARGIN * 1.6,
             f"Pallet Side View (YZ)  —  {stack.count_y} col(s)")
    return ViewGeometry(Rect(outline_x, 0, pw, H_env),
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines,
                        cell_color=PALLET_CELL_COLOR,
                        fit_rect=Rect(0, 0, ref_width, H_env))