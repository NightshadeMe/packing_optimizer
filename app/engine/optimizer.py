"""
Packaging Optimizer
===================
Three modes:
  - AUTO:       optimizer picks best box from all available
  - MANUAL:     user picks box, optimizer finds best divider combo
  - EXACT_UNITS: user enters target unit count; optimizer returns
                 best round-down and best round-up (or exact if found)
"""

import math
from dataclasses import dataclass
from itertools import permutations
from typing import Optional

from app.models.models import Box, Divider, LayerPad, PackagingSet, PackagingRule
from app.engine.validator import dividers_interlock
from app.engine.constraints import apply_rules

# Physical clearance enforced on every product-to-cell fit check, and on the
# divider-length-vs-computed-span check. Previously declared but never
# actually used anywhere (Fix #9) — now genuinely applied. Kept small (1mm)
# since it's meant to guarantee "not a dead-exact fit", not act as a design
# margin — a bigger required gap belongs in the product/divider dimensions
# themselves, not baked into the engine.
FIT_BUFFER = 1.0   # mm

SNUG_TOLERANCE = 40.0  # mm — max allowed gap between div top and box layer ceiling


# ── Solution dataclass ────────────────────────────────────────────────────────

@dataclass
class Solution:
    box: Box
    div_x: Divider
    div_y: Divider
    layer_pad: Optional[LayerPad]

    orientation: tuple[float, float, float]
    x_multiplier: int
    y_multiplier: int
    x_count: int
    y_count: int
    x_offset: float
    y_offset: float
    x_slots_total: int
    y_slots_total: int
    layers: int
    total_units: int

    cost_per_unit: float
    total_weight_g: Optional[float]

    # Actual box dimension used for each divider axis (may differ from
    # box.length/width when the assembly is rotated 90° inside the box)
    x_box_dim: float = 0.0
    y_box_dim: float = 0.0

    # Number of layer pads actually used in this solution (0 if layer_pad is
    # None). Lid-aware (Fix: user-specified lid/pad rule): if the box has a
    # lid, no pad is needed under the bottom-most layer (the box floor does
    # that job), so pad_count == layers. Without a lid, a pad sits under AND
    # on top of every layer, so pad_count == layers + 1.
    pad_count: int = 0

    # Vertical distance one layer "level" actually occupies (excluding pad
    # thickness) — max(div_x.total_height, div_y.total_height). Kept
    # separate from each divider's own total_height so the geometry layer
    # can draw each axis's own divider band at its real height while still
    # keeping both views' layer boundaries aligned with each other and with
    # what the layer-count calculation actually used (Fix #3).
    layer_pitch: float = 0.0

    score: float = 0.0
    from_set: bool = False
    set_name: Optional[str] = None

    # Revision snapshot
    box_revision: str = "REV-A"
    div_x_revision: str = "REV-A"
    div_y_revision: str = "REV-A"
    layer_pad_revision: Optional[str] = None

    # Exact-units mode metadata
    unit_match: str = ""   # "exact" | "round_down" | "round_up" | ""

    @property
    def orientation_label(self) -> str:
        l, w, h = self.orientation
        return f"{l:.0f}×{w:.0f}×{h:.0f}"

    @property
    def has_lid(self) -> bool:
        return self.box.lid_code is not None


# ── Helpers ───────────────────────────────────────────────────────────────────

def find_multiplier(step: float, product_dim: float, buffer: float = FIT_BUFFER) -> int:
    """
    Return the minimum number of slot-pitches needed to span product_dim
    with at least `buffer` mm of clearance to spare. Uses
    ceil((product_dim + buffer) / step): a product that exactly fills N
    slots with zero buffer is bumped to N+1 slots so there is always some
    physical clearance to actually insert/remove the product (Fix #9 —
    FIT_BUFFER is now genuinely enforced, not just declared).
    """
    if step <= 0:
        return 1
    return max(1, math.ceil((product_dim + buffer) / step))


def calc_slots(box_dim: float, end_step: float, step: float, slot_width: float) -> int:
    usable = box_dim - 2 * end_step
    pitch = step + slot_width
    if pitch <= 0 or usable <= 0:
        return 0
    return int(usable // pitch)


def calc_count_and_offset(
    box_dim: float, end_step: float, step: float,
    slot_width: float, multiplier: int, divider_length: float,
    buffer: float = FIT_BUFFER,
) -> tuple[int, float, int]:
    """
    Fix #2 (Critical): previously the divider's own manufactured `length`
    was only checked with a loose pre-filter ("fits under at least one of
    the box's two horizontal dimensions") and never compared against how
    much physical span the computed slot groups actually need. That let the
    optimizer recommend e.g. a divider with a 289mm manufactured length to
    carry slot groups spanning ~535mm — physically impossible.

    Now: after computing how many groups (`count`) fit, we compute the real
    physical span those groups require and reject the combination if the
    divider isn't actually long enough (minus a small buffer) to carry it.
    """
    total_slots = calc_slots(box_dim, end_step, step, slot_width)
    group_pitch = multiplier * (step + slot_width)
    usable = box_dim - 2 * end_step

    if group_pitch <= 0 or usable <= 0 or total_slots <= 0:
        return 0, 0.0, total_slots

    count = int(usable // group_pitch)
    if count <= 0:
        return 0, 0.0, total_slots

    required_span = count * group_pitch + slot_width
    if divider_length < required_span - buffer:
        return 0, 0.0, total_slots

    # Symmetric offset: equal margin on both sides including closing divider slot_width
    offset = (box_dim - count * group_pitch - slot_width) / 2.0 - end_step
    return count, offset, total_slots


def max_layers(box_height: float, layer_pitch: float, pad_thickness: float, has_lid: bool) -> int:
    """
    Fix #1 (Critical): the previous version computed
    `int(box.height // div_x.total_height)` and never accounted for the
    layer pads physically inserted between (and, without a lid, on top of)
    each layer — it could recommend a stack physically taller than the box.

    - No lid: a pad sits under AND on top of every layer -> pad_count = layers+1
        layers*layer_pitch + (layers+1)*pad_thickness <= box_height
    - Has lid (user-specified rule): the box floor already does the bottom
      pad's job, so no pad is needed under the first layer -> pad_count = layers
        layers*(layer_pitch+pad_thickness) <= box_height
    """
    if layer_pitch <= 0:
        return 0
    if pad_thickness <= 0:
        return max(0, int(box_height // layer_pitch))

    pitch = layer_pitch + pad_thickness
    budget = box_height if has_lid else (box_height - pad_thickness)
    if budget <= 0:
        return 0
    return max(0, int(budget // pitch))


def _pad_fit_score(pad: LayerPad, box: Box) -> Optional[float]:
    """
    Wasted footprint area (mm²) if `pad` is placed under `box`'s contents,
    trying both orientations (a flat pad can be rotated 90°). Returns None
    if it doesn't fit in either orientation, or if the pad has no recorded
    dimensions (Fix #4 — pads with unknown length/width are never
    auto-selected; see database/db.py migration notes for why some
    existing rows may still be unset after upgrade).
    """
    if pad.length is None or pad.width is None:
        return None
    options = []
    if pad.length <= box.length and pad.width <= box.width:
        options.append((box.length - pad.length) * (box.width - pad.width))
    if pad.length <= box.width and pad.width <= box.length:
        options.append((box.width - pad.length) * (box.length - pad.width))
    return min(options) if options else None


def _select_pad(layer_pads: list[LayerPad], box: Box) -> Optional[LayerPad]:
    """
    Fix #4 (High): previously always `layer_pads[0]` regardless of the box
    — e.g. a 380x280mm pad would get attached to a 585x385mm box. Now picks
    the best *fitting* pad (least wasted footprint area, cheapest as
    tie-break), or None if nothing in the catalog actually fits.
    """
    scored = []
    for p in layer_pads:
        fit = _pad_fit_score(p, box)
        if fit is not None:
            scored.append((fit, p.material_cost, p))
    if not scored:
        return None
    scored.sort(key=lambda t: (t[0], t[1]))
    return scored[0][2]


def _score_candidates(candidates: list[Solution]) -> None:
    """Compute and assign scores in-place. Normalises across the candidate pool."""
    if not candidates:
        return

    max_units    = max(s.total_units for s in candidates)
    max_cpu      = max(s.cost_per_unit for s in candidates)
    max_vol      = max(
        s.total_units / (s.box.length * s.box.width * s.box.height)
        for s in candidates)
    max_assembly = max((s.x_count + s.y_count) * s.layers for s in candidates)

    for sol in candidates:
        bv  = sol.box.length * sol.box.width * sol.box.height
        y_s = sol.total_units / max_units if max_units > 0 else 0
        p_s = (1 - sol.cost_per_unit / max_cpu) if max_cpu > 0 else 0
        d_s = (sol.total_units / bv) / max_vol if max_vol > 0 else 0
        a_v = (sol.x_count + sol.y_count) * sol.layers
        a_s = (1 - a_v / max_assembly) if max_assembly > 0 else 0
        sol.score = 0.5 * y_s + 0.3 * p_s + 0.1 * d_s + 0.1 * a_s


def _build_candidates(
    prod_l: float, prod_w: float, prod_h: float,
    prod_weight_g: Optional[float],
    boxes: list[Box],
    x_dividers: list[Divider],
    y_dividers: list[Divider],
    layer_pads: list[LayerPad],
    saved_sets: list[PackagingSet],
    rules: list[PackagingRule],
) -> list[Solution]:
    """
    Core loop: enumerate all (box, div_x, div_y, orientation, pad option)
    combinations, apply rules, return unranked candidate list.
    """
    candidates: list[Solution] = []

    set_lookup: dict[tuple, PackagingSet] = {}
    for s in saved_sets:
        # Match on box + both dividers + pad + total_units + vertical_layers.
        # Fix #5 (High): pad identity is now part of the key — previously a
        # candidate could be badged "matches saved set X" while silently
        # carrying a different pad than the one X actually specifies.
        key_normal  = (s.box_code, s.box_revision,
                       s.divider_x_code, s.divider_x_revision,
                       s.divider_y_code, s.divider_y_revision,
                       s.layer_pad_code, s.layer_pad_revision,
                       s.total_units, s.vertical_layers)
        key_rotated = (s.box_code, s.box_revision,
                       s.divider_y_code, s.divider_y_revision,
                       s.divider_x_code, s.divider_x_revision,
                       s.layer_pad_code, s.layer_pad_revision,
                       s.total_units, s.vertical_layers)
        if key_normal not in set_lookup:
            set_lookup[key_normal]  = s
        if key_rotated not in set_lookup:
            set_lookup[key_rotated] = s

    for box in boxes:
        fit_x = [d for d in x_dividers
                 if d.length <= box.length or d.length <= box.width]
        fit_y = [d for d in y_dividers
                 if d.length <= box.length or d.length <= box.width]
        if not fit_x or not fit_y:
            continue

        valid_pairs = [
            (dx, dy) for dx in fit_x for dy in fit_y
            if dividers_interlock(dx, dy)
        ]
        if not valid_pairs:
            continue

        # Best-fitting pad for this box's footprint, if any fits at all.
        # We always also consider "no pad" as a distinct, legitimate
        # candidate (not every design needs a foam layer pad between
        # dividers) — the two are scored independently and let the ranking
        # + saved-set matching sort out which one is actually correct for
        # a given design. See the accompanying write-up for the tradeoff
        # this implies for scoring.
        best_pad = _select_pad(layer_pads, box)
        pad_options: list[Optional[LayerPad]] = [None] if best_pad is None else [None, best_pad]

        has_lid = box.lid_code is not None

        for div_x, div_y in valid_pairs:
            tested_orientations: set = set()
            tested_results: set = set()

            for perm in permutations((prod_l, prod_w, prod_h)):
                p_l, p_w, p_h = perm

                # FIX 3 (pre-existing): try both axis assignments for each
                # product orientation.
                #   normal  — div_x slots run along box.length, div_y along box.width
                #   rotated — div_x slots run along box.width,  div_y along box.length
                # In both cases x_box_dim = box.length and y_box_dim = box.width so
                # the viewer always shows the box in the same orientation.
                for calc_x_dim, calc_y_dim, axis_tag in (
                    (box.length, box.width,  "normal"),
                    (box.width,  box.length, "rotated"),
                ):
                    if (p_l, p_w, axis_tag) in tested_orientations:
                        continue
                    tested_orientations.add((p_l, p_w, axis_tag))

                    mx = find_multiplier(div_x.step_interval, p_l)
                    my = find_multiplier(div_y.step_interval, p_w)

                    x_count, x_off, x_slots = calc_count_and_offset(
                        calc_x_dim, div_x.end_step_length,
                        div_x.step_interval, div_x.slot_width, mx,
                        divider_length=div_x.length)
                    y_count, y_off, y_slots = calc_count_and_offset(
                        calc_y_dim, div_y.end_step_length,
                        div_y.step_interval, div_y.slot_width, my,
                        divider_length=div_y.length)

                    if x_count <= 0 or y_count <= 0:
                        continue

                    # Fix #3: div_x/div_y are not required to share the same
                    # total_height (dividers_interlock only checks
                    # base_height/slot_depth compatibility) — your own data
                    # has pairs that differ (e.g. 105mm vs 115mm). The
                    # STACKING pitch (how much vertical space one layer
                    # level consumes, and where the next layer's base sits)
                    # is bounded by whichever divider is TALLER — that's
                    # what would physically collide with the layer above.
                    # The PRODUCT's clearance within the cell is bounded by
                    # whichever divider is SHORTER — that's the lowest
                    # "ceiling" the product must actually clear.
                    layer_pitch  = max(div_x.total_height, div_y.total_height)
                    cell_ceiling = min(div_x.total_height, div_y.total_height)
                    if layer_pitch <= 0:
                        continue

                    if p_h > cell_ceiling - FIT_BUFFER:
                        continue

                    for pad in pad_options:
                        pad_thickness = pad.thickness if pad else 0.0
                        layers = max_layers(box.height, layer_pitch, pad_thickness, has_lid)
                        if layers <= 0:
                            continue

                        # Snug-fit: divider height should be close to box_height/layers
                        ideal_div_h = box.height / layers
                        if abs(layer_pitch - ideal_div_h) > SNUG_TOLERANCE:
                            continue

                        total_units = x_count * y_count * layers

                        pad_code = pad.item_code if pad else None
                        pad_rev  = pad.revision if pad else None

                        _set_key = (box.item_code, box.revision,
                                    div_x.item_code, div_x.revision,
                                    div_y.item_code, div_y.revision,
                                    pad_code, pad_rev,
                                    total_units, layers)
                        matched_set = set_lookup.get(_set_key)

                        result_sig = (box.item_code, box.revision,
                                      div_x.item_code, div_x.revision,
                                      div_y.item_code, div_y.revision,
                                      x_count, y_count, layers, axis_tag, pad_code)
                        if result_sig in tested_results:
                            continue
                        tested_results.add(result_sig)

                        lid_cost  = box.lid.material_cost if box.lid else 0.0
                        # Lid-aware pad count (user-specified rule): no
                        # bottom pad needed when the box has a lid.
                        pad_count = (layers if has_lid else layers + 1) if pad else 0
                        pad_cost  = (pad.material_cost * pad_count) if pad else 0.0
                        total_mat = (box.material_cost + lid_cost
                                     + div_x.material_cost * y_count
                                     + div_y.material_cost * x_count
                                     + pad_cost)
                        cpu = total_mat / total_units if total_units > 0 else float("inf")

                        total_weight: Optional[float] = None
                        if prod_weight_g is not None:
                            pad_w = (pad.material_weight * pad_count) if pad else 0.0
                            total_weight = (
                                box.material_weight
                                + div_x.material_weight * y_count
                                + div_y.material_weight * x_count
                                + pad_w
                                + prod_weight_g * total_units
                            )

                        if not apply_rules(rules, total_units, total_weight):
                            continue

                        # For rotated solutions, swap x/y fields so the Solution
                        # always presents div_x running along box.length.
                        # Also swap p_l<->p_w in orientation so the stored (p_l, p_w)
                        # always matches (X-axis product dim, Y-axis product dim).
                        if axis_tag == "rotated":
                            s_div_x, s_div_y = div_y, div_x
                            s_mx, s_my = my, mx
                            s_xc, s_yc = y_count, x_count
                            s_xoff, s_yoff = y_off, x_off
                            s_xsl, s_ysl = y_slots, x_slots
                            s_dx_rev = div_y.revision
                            s_dy_rev = div_x.revision
                            s_orientation = (p_w, p_l, p_h)  # swap: p_w now runs along X
                        else:
                            s_div_x, s_div_y = div_x, div_y
                            s_mx, s_my = mx, my
                            s_xc, s_yc = x_count, y_count
                            s_xoff, s_yoff = x_off, y_off
                            s_xsl, s_ysl = x_slots, y_slots
                            s_dx_rev = div_x.revision
                            s_dy_rev = div_y.revision
                            s_orientation = perm

                        candidates.append(Solution(
                            box=box, div_x=s_div_x, div_y=s_div_y, layer_pad=pad,
                            orientation=s_orientation,
                            x_multiplier=s_mx, y_multiplier=s_my,
                            x_count=s_xc, y_count=s_yc,
                            x_offset=s_xoff, y_offset=s_yoff,
                            x_slots_total=s_xsl, y_slots_total=s_ysl,
                            layers=layers, total_units=total_units,
                            x_box_dim=box.length, y_box_dim=box.width,
                            pad_count=pad_count,
                            layer_pitch=layer_pitch,
                            cost_per_unit=cpu,
                            total_weight_g=total_weight,
                            from_set=matched_set is not None,
                            set_name=matched_set.name if matched_set else None,
                            box_revision=box.revision,
                            div_x_revision=s_dx_rev,
                            div_y_revision=s_dy_rev,
                            layer_pad_revision=pad_rev,
                        ))

    return candidates


# ── Public API ────────────────────────────────────────────────────────────────

def run_optimizer(
    prod_l: float, prod_w: float, prod_h: float,
    prod_weight_g: Optional[float],
    boxes: list[Box],
    x_dividers: list[Divider],
    y_dividers: list[Divider],
    layer_pads: list[LayerPad],
    saved_sets: list[PackagingSet],
    rules: list[PackagingRule],
    top_n: int = 3,
) -> list[Solution]:
    """Standard auto/manual mode — return top_n by score."""
    candidates = _build_candidates(
        prod_l, prod_w, prod_h, prod_weight_g,
        boxes, x_dividers, y_dividers, layer_pads, saved_sets, rules)

    if not candidates:
        return []

    _score_candidates(candidates)
    candidates.sort(key=lambda s: s.score, reverse=True)

    # Take top_n by score only
    top = candidates[:top_n]

    # If no saved set appears in the top results, append the highest-scoring
    # saved-set candidate as an extra result (position top_n+1).
    if not any(s.from_set for s in top):
        set_candidates = [s for s in candidates[top_n:] if s.from_set]
        if set_candidates:
            top.append(set_candidates[0])

    return top


def run_optimizer_exact_units(
    target_units: int,
    prod_l: float, prod_w: float, prod_h: float,
    prod_weight_g: Optional[float],
    boxes: list[Box],
    x_dividers: list[Divider],
    y_dividers: list[Divider],
    layer_pads: list[LayerPad],
    saved_sets: list[PackagingSet],
    rules: list[PackagingRule],
) -> list[Solution]:
    """
    Exact-units mode.
    Finds all achievable unit counts, then returns:
      - Best exact match (if any), labelled "exact"
      - Best round-down (largest count < target), labelled "round_down"
      - Best round-up   (smallest count > target), labelled "round_up"
    Exact match is shown as both round_down and round_up slots if found.
    Result list has at most 3 entries (exact/down/up), each the best-scored
    candidate for that unit count band.
    """
    candidates = _build_candidates(
        prod_l, prod_w, prod_h, prod_weight_g,
        boxes, x_dividers, y_dividers, layer_pads, saved_sets, rules)

    if not candidates:
        return []

    _score_candidates(candidates)

    # Group by total_units
    by_units: dict[int, list[Solution]] = {}
    for sol in candidates:
        by_units.setdefault(sol.total_units, []).append(sol)

    # Sort each group by score desc
    for group in by_units.values():
        group.sort(key=lambda s: s.score, reverse=True)

    all_counts = sorted(by_units.keys())
    results: list[Solution] = []

    # Exact match
    if target_units in by_units:
        best = by_units[target_units][0]
        best.unit_match = "exact"
        results.append(best)
        return results   # exact found — no need for round down/up

    # Round down: largest count strictly less than target
    down_counts = [c for c in all_counts if c < target_units]
    if down_counts:
        best_down = by_units[max(down_counts)][0]
        best_down.unit_match = "round_down"
        results.append(best_down)

    # Round up: smallest count strictly greater than target
    up_counts = [c for c in all_counts if c > target_units]
    if up_counts:
        best_up = by_units[min(up_counts)][0]
        best_up.unit_match = "round_up"
        results.append(best_up)

    return results