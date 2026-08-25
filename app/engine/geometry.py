"""
Geometry module
"""

from dataclasses import dataclass, field
from app.engine.optimizer import Solution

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
):
    pitch       = step + slot_width
    group_pitch = multiplier * pitch
    inner_space = group_pitch - slot_width
    cell_margin = max(0.0, (inner_space - product_dim) / 2.0)
    base        = end_step + offset

    def line(pos):
        return (pos, run_a, pos, run_b) if orient == "v" else (run_a, pos, run_b, pos)

    ghosts  = [line(base + i * pitch) for i in range(total_slots)]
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
        0, yd, "v", p_l)

    g_y, f_y, ys = _build_grid(
        div_y.end_step_length, sol.y_offset,
        div_y.step_interval, div_y.slot_width,
        sol.y_slots_total, my, sol.y_count,
        0, xd, "h", p_w)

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
    layer_h = div_x.total_height
    H       = sol.box.height
    xd      = sol.x_box_dim

    cells        = []
    ghost_lines  = []
    filled_lines = []
    base_rects   = []
    dim_lines    = []

    for layer in range(sol.layers):
        base_z     = layer * layer_h
        f_band_bot = H - base_z
        f_band_top = H - (base_z + layer_h)
        f_prod_top = H - (base_z + p_h)

        # Only draw the top edge of each band (f_band_bot of layer N
        # equals f_band_top of layer N-1, so it's already drawn).
        # Layer 0's f_band_bot == H == box bottom edge (box outline draws it).
        filled_lines.append((0, f_band_top, xd, f_band_top))

        g, f, br, xs = _build_band(
            div_x.end_step_length, sol.x_offset,
            div_x.step_interval, div_x.slot_width,
            sol.x_slots_total, mx, sol.x_count, p_l,
            f_band_bot, div_x.base_height, div_x.slot_depth)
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

    dim_lines += [
        _dim_h(0, xd, -MARGIN * 0.7, f"X  {xd:.0f} mm"),
        _dim_v(0, H,  -MARGIN * 0.7, f"Z  {H:.0f} mm"),
    ]
    title = (xd / 2, H + MARGIN * 0.6,
             f"Front View (XZ)  —  {sol.layers} layer(s)")
    return ViewGeometry(Rect(0, 0, xd, H),
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines)


# ── Side View (YZ) ────────────────────────────────────────────────────────────

def compute_side_view(sol: Solution) -> ViewGeometry:
    div_y   = sol.div_y
    _, p_w, p_h = sol.orientation
    my      = sol.y_multiplier
    layer_h = sol.div_x.total_height   # layer height always from div_x
    H       = sol.box.height
    yd      = sol.y_box_dim

    cells        = []
    ghost_lines  = []
    filled_lines = []
    base_rects   = []
    dim_lines    = []

    for layer in range(sol.layers):
        base_z     = layer * layer_h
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
            f_band_bot, div_y.base_height, div_y.slot_depth)
        ghost_lines  += g
        filled_lines += f
        base_rects   += br

        cells += [Rect(y, f_prod_top, p_w, p_h) for y in ys]

        if layer == 0:
            lx = yd + MARGIN * 0.5
            dim_lines.append(DimLine(
                lx, f_band_top, lx, f_band_bot, "h",
                f"{div_y.total_height:.0f} mm",
                lx + 6, (f_band_top + f_band_bot) / 2 - 7))

    dim_lines += [
        _dim_h(0, yd, -MARGIN * 0.7, f"Y  {yd:.0f} mm"),
        _dim_v(0, H,  -MARGIN * 0.7, f"Z  {H:.0f} mm"),
    ]
    title = (yd / 2, H + MARGIN * 0.6,
             f"Side View (YZ)  —  {sol.y_count} col(s)")
    return ViewGeometry(Rect(0, 0, yd, H),
                        cells, ghost_lines, filled_lines, base_rects, title, dim_lines)