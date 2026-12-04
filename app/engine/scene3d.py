"""
3D scene description for the 3D preview — pure geometry, no Qt.

World coordinates (millimetres), same axes as the 2D drawings:
    X = box length, Y = box width, Z = up.   Box interior is [0,X]x[0,Y]x[0,Z].

Every number comes from the same code path as the 2D views, so the 3D preview
cannot disagree with them:
  * wall / cell positions come from geometry._build_grid (the top view's own
    grid builder),
  * layer floors, pad positions and the shared layer pitch follow the exact
    stacking rule of compute_front_view / compute_side_view,
  * pallet placement follows compute_pallet_top_view.

What is modelled, and what is assumed
  * Box: the database dimensions are the INTERIOR (a 567 mm divider sits in a
    570 mm box), so the 4 mm walls and floor are added OUTSIDE it. An optional
    lid is drawn as a 5 mm plate (pallet.LID_HEIGHT_MM) over the outer footprint.
  * Dividers: each is a solid slab plus teeth with notches where the crossing
    dividers pass, using slot_direction / slot_depth, so X and Y dividers
    interlock like an egg-crate (X: slots from the top, Y: from the bottom, in
    your data). Thickness = the slot width of the mating divider. Dividers are
    centred in the box like the 2D drawings; unused spare slots are not drawn.
  * Products are plain cuboids; layer pads use their real length x width.
"""

from dataclasses import dataclass, field

from app.engine.geometry import _build_grid
from app.engine.optimizer import Solution
from app.engine.pallet import LID_HEIGHT_MM, PalletStack

BOX_WALL_MM = 4.0
EPS = 1e-6

# part kinds
WALL, LID, DIV_X, DIV_Y, PAD, PRODUCT = "wall", "lid", "div_x", "div_y", "pad", "product"
DECK, PBOX = "deck", "pbox"


@dataclass(frozen=True)
class Part:
    """One axis-aligned cuboid. Several parts can belong to one `owner`
    (a divider is a slab plus teeth) so a click can select the whole object."""
    kind: str
    group: int            # explode group: parts of equal group move together
    owner: int
    box: tuple            # (x0, y0, z0, x1, y1, z1) in mm

    @property
    def size(self) -> tuple:
        b = self.box
        return (b[3] - b[0], b[4] - b[1], b[5] - b[2])


@dataclass
class Owner:
    id: int
    kind: str
    title: str
    detail: str


@dataclass
class Scene3D:
    title: str
    parts: list = field(default_factory=list)
    owners: dict = field(default_factory=dict)
    groups: int = 1               # number of explode groups
    explode_step: float = 60.0    # mm of separation per group at 100 % explode
    min_corner: tuple = (0.0, 0.0, 0.0)
    max_corner: tuple = (1.0, 1.0, 1.0)

    # ── helpers ───────────────────────────────────────────────────────────
    def add_owner(self, kind: str, title: str, detail: str) -> int:
        oid = len(self.owners)
        self.owners[oid] = Owner(oid, kind, title, detail)
        return oid

    def add(self, kind: str, group: int, owner: int, box: tuple):
        if box[3] - box[0] > EPS and box[4] - box[1] > EPS and box[5] - box[2] > EPS:
            self.parts.append(Part(kind, group, owner, box))

    def finish(self):
        xs = [p.box[0] for p in self.parts] + [p.box[3] for p in self.parts]
        ys = [p.box[1] for p in self.parts] + [p.box[4] for p in self.parts]
        zs = [p.box[2] for p in self.parts] + [p.box[5] for p in self.parts]
        self.min_corner = (min(xs), min(ys), min(zs))
        self.max_corner = (max(xs), max(ys), max(zs))
        self.groups = 1 + max((p.group for p in self.parts), default=0)

    @property
    def center(self) -> tuple:
        return tuple((a + b) / 2 for a, b in zip(self.min_corner, self.max_corner))

    @property
    def radius(self) -> float:
        d = [b - a for a, b in zip(self.min_corner, self.max_corner)]
        return 0.5 * (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


# ── dividers ──────────────────────────────────────────────────────────────────

def _segments(a0: float, a1: float, notches: list) -> list:
    """Parts of [a0, a1] not covered by the (sorted) notch intervals."""
    out, cur = [], a0
    for n0, n1 in sorted(notches):
        n0, n1 = max(n0, a0), min(n1, a1)
        if n1 <= n0:
            continue
        if n0 > cur:
            out.append((cur, n0))
        cur = max(cur, n1)
    if cur < a1:
        out.append((cur, a1))
    return out


def _divider_boxes(div, axis_len_start: float, notches: list,
                   cross0: float, cross1: float, z_floor: float, along_x: bool):
    """Boxes (slab + teeth) of one notched divider piece.

    slot_direction "top":    solid slab at the bottom, teeth stand on it, the
                             notches are cut from the top by slot_depth.
    slot_direction "bottom": solid slab at the top, teeth hang below it, the
                             notches are cut from the bottom by slot_depth.
    """
    a0, a1 = axis_len_start, axis_len_start + div.length
    height = div.total_height
    slab_h = height - div.slot_depth           # == base_height for valid dividers
    if div.slot_direction == "top":
        slab = (z_floor, z_floor + slab_h)
        teeth = (z_floor + slab_h, z_floor + height)
    else:
        slab = (z_floor + div.slot_depth, z_floor + height)
        teeth = (z_floor, z_floor + div.slot_depth)

    def make(lo, hi, z):
        return ((lo, cross0, z[0], hi, cross1, z[1]) if along_x
                else (cross0, lo, z[0], cross1, hi, z[1]))

    boxes = [make(a0, a1, slab)]
    boxes += [make(lo, hi, teeth) for lo, hi in _segments(a0, a1, notches)]
    return boxes


# ── package scene ─────────────────────────────────────────────────────────────

def _pad_footprint(pad, xd: float, yd: float) -> tuple:
    """(length along X, width along Y) of the pad: the orientation that fits the
    box interior with the least waste; full interior if its size is unknown."""
    if pad.length is None or pad.width is None:
        return xd, yd
    options = [(pl, pw) for pl, pw in ((pad.length, pad.width), (pad.width, pad.length))
               if pl <= xd + EPS and pw <= yd + EPS]
    if not options:
        return min(pad.length, xd), min(pad.width, yd)
    return min(options, key=lambda o: (xd - o[0]) * (yd - o[1]))


def build_package_scene(sol: Solution, wall: float = BOX_WALL_MM) -> Scene3D:
    box, div_x, div_y = sol.box, sol.div_x, sol.div_y
    xd, yd, H = sol.x_box_dim, sol.y_box_dim, box.height
    p_l, p_w, p_h = sol.orientation
    layers = sol.layers
    pad = sol.layer_pad
    pad_t = pad.thickness if pad else 0.0
    has_lid = sol.has_lid

    sc = Scene3D(title=f"Package — box {box.item_code}  {sol.x_count} × {sol.y_count} × {sol.layers}")
    sc.explode_step = max(40.0, sol.layer_pitch)

    # ---- box (interior [0,xd]x[0,yd]x[0,H]; walls outside) -----------------
    ow, od, oh = xd + 2 * wall, yd + 2 * wall, H + wall
    own = sc.add_owner(WALL, f"Box {box.item_code} rev {box.revision}",
                       f"interior {_fmt(xd)} × {_fmt(yd)} × {_fmt(H)} mm · wall {_fmt(wall)} mm · "
                       f"outer {_fmt(ow)} × {_fmt(od)} × {_fmt(oh)} mm")
    w = wall
    for b in ((-w, -w, -w, xd + w, yd + w, 0),          # floor
              (-w, -w, 0, 0, yd + w, H),                # left  (x = 0)
              (xd, -w, 0, xd + w, yd + w, H),           # right (x = xd)
              (0, -w, 0, xd, 0, H),                     # front (y = 0)
              (0, yd, 0, xd, yd + w, H)):               # back  (y = yd)
        sc.add(WALL, 0, own, b)

    # ---- the same grids the top view draws ---------------------------------
    _, f_x, xs = _build_grid(div_x.end_step_length, sol.x_offset, div_x.step_interval,
                             div_x.slot_width, sol.x_slots_total, sol.x_multiplier,
                             sol.x_count, 0, yd, "v", p_l, limit=xd)
    _, f_y, ys = _build_grid(div_y.end_step_length, sol.y_offset, div_y.step_interval,
                             div_y.slot_width, sol.y_slots_total, sol.y_multiplier,
                             sol.y_count, 0, xd, "h", p_w, limit=yd)
    x_walls = [line[0] for line in f_x]          # x of the walls running along Y
    y_walls = [line[1] for line in f_y]          # y of the walls running along X
    t_x = div_x.slot_width                       # thickness of the walls at x_walls
    t_y = div_y.slot_width                       # thickness of the walls at y_walls

    x_start = (xd - div_x.length) / 2            # dividers are centred like the 2D views
    y_start = (yd - div_y.length) / 2
    x_notches = [(x, x + t_x) for x in x_walls]  # where the Y-running walls cross
    y_notches = [(y, y + t_y) for y in y_walls]

    # ---- layers ------------------------------------------------------------
    z = 0.0 if has_lid else pad_t
    pl, pw = _pad_footprint(pad, xd, yd) if pad else (0.0, 0.0)
    px0, py0 = (xd - pl) / 2, (yd - pw) / 2

    def add_pad(z0: float, group: int, where: str):
        if pad is None or pad_t <= 0:
            return
        oid = sc.add_owner(PAD, f"Layer pad {pad.item_code} rev {pad.revision}",
                           f"{where} · {_fmt(pl)} × {_fmt(pw)} × {_fmt(pad_t)} mm")
        sc.add(PAD, group, oid, (px0, py0, z0, px0 + pl, py0 + pw, z0 + pad_t))

    if not has_lid and pad_t > 0:
        add_pad(0.0, 0, "under the first layer")

    for layer in range(layers):
        zf = z
        tag = f"layer {layer + 1}"
        for i, yy in enumerate(y_walls):                      # dividers along X
            oid = sc.add_owner(DIV_X, f"Divider X {div_x.item_code} rev {div_x.revision}",
                               f"{tag} · piece {i + 1}/{len(y_walls)} · {_fmt(div_x.length)} × "
                               f"{_fmt(t_y)} × {_fmt(div_x.total_height)} mm · slots from "
                               f"{div_x.slot_direction}")
            for b in _divider_boxes(div_x, x_start, x_notches, yy, yy + t_y, zf, True):
                sc.add(DIV_X, layer, oid, b)
        for i, xx in enumerate(x_walls):                      # dividers along Y
            oid = sc.add_owner(DIV_Y, f"Divider Y {div_y.item_code} rev {div_y.revision}",
                               f"{tag} · piece {i + 1}/{len(x_walls)} · {_fmt(div_y.length)} × "
                               f"{_fmt(t_x)} × {_fmt(div_y.total_height)} mm · slots from "
                               f"{div_y.slot_direction}")
            for b in _divider_boxes(div_y, y_start, y_notches, xx, xx + t_x, zf, False):
                sc.add(DIV_Y, layer, oid, b)

        for cx, x0 in enumerate(xs):
            for cy, y0 in enumerate(ys):
                oid = sc.add_owner(PRODUCT, "Product",
                                   f"{tag} · column {cx + 1}, row {cy + 1} · "
                                   f"{_fmt(p_l)} × {_fmt(p_w)} × {_fmt(p_h)} mm")
                sc.add(PRODUCT, layer, oid, (x0, y0, zf, x0 + p_l, y0 + p_w, zf + p_h))

        z += sol.layer_pitch
        if pad_t > 0:                       # a pad above every layer (as in the 2D views)
            add_pad(z, layer + 1, f"above layer {layer + 1}")
        z += pad_t

    # ---- lid ---------------------------------------------------------------
    if has_lid:
        lid = box.active_lid
        oid = sc.add_owner(LID, f"Lid {lid.item_code}",
                           f"{_fmt(ow)} × {_fmt(od)} × {_fmt(LID_HEIGHT_MM)} mm")
        sc.add(LID, layers + 1, oid, (-w, -w, H, xd + w, yd + w, H + LID_HEIGHT_MM))

    sc.finish()
    return sc


# ── pallet scene ──────────────────────────────────────────────────────────────

def build_pallet_scene(stack: PalletStack, gap: float = 1.5) -> Scene3D:
    """EUR pallet with the boxes stacked exactly as compute_pallet_top_view /
    compute_pallet_stack place them. Boxes are solid blocks of their stacking
    footprint (interior length x width as the pallet calculation uses); `gap`
    mm is trimmed off each side only so neighbouring boxes stay distinguishable."""
    pl, pw, dh = stack.pallet_length, stack.pallet_width, stack.deck_height
    bx, by, bh = stack.box_x_dim, stack.box_y_dim, stack.box_height
    sc = Scene3D(title=f"Pallet — {stack.total_boxes} × box {stack.box.item_code}")
    sc.explode_step = max(40.0, bh * 0.5)

    # EUR pallet: 22 top boards, 22 stringers, 78 blocks, 22 bottom boards = 144
    s = dh / 144.0
    t_top, t_str, t_blk, t_bot = 22 * s, 22 * s, 78 * s, 22 * s
    deck = sc.add_owner(DECK, "EUR pallet", f"{_fmt(pl)} × {_fmt(pw)} × {_fmt(dh)} mm")
    cols = [(0, 145), ((pl - 145) / 2, (pl + 145) / 2), (pl - 145, pl)]
    rows = [(0, 145), ((pw - 145) / 2, (pw + 145) / 2), (pw - 145, pw)]
    z_bot_top = t_bot
    z_blk_top = z_bot_top + t_blk
    z_str_top = z_blk_top + t_str
    for (y0, y1) in rows:                                   # bottom boards (along X)
        sc.add(DECK, 0, deck, (0, y0, 0, pl, y1, z_bot_top))
        for (x0, x1) in cols:                               # blocks
            sc.add(DECK, 0, deck, (x0, y0, z_bot_top, x1, y1, z_blk_top))
    for (x0, x1) in cols:                                   # stringers (along Y)
        sc.add(DECK, 0, deck, (x0, 0, z_blk_top, x1, pw, z_str_top))
    sc.add(DECK, 0, deck, (0, 0, dh - t_top, pl, pw, dh))   # top deck

    off_x = (pl - stack.count_x * bx) / 2.0
    off_y = (pw - stack.count_y * by) / 2.0
    for layer in range(stack.layers):
        z0 = dh + layer * bh
        for cx in range(stack.count_x):
            for cy in range(stack.count_y):
                x0, y0 = off_x + cx * bx, off_y + cy * by
                oid = sc.add_owner(PBOX, f"Box {stack.box.item_code} rev {stack.box.revision}",
                                   f"pallet layer {layer + 1} · position {cx + 1}, {cy + 1} · "
                                   f"{_fmt(bx)} × {_fmt(by)} × {_fmt(bh)} mm")
                sc.add(PBOX, layer, oid, (x0 + gap, y0 + gap, z0 + gap,
                                          x0 + bx - gap, y0 + by - gap, z0 + bh - gap))
    sc.finish()
    return sc
