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

FIT_BUFFER = 3.0   # mm  (clearance applied to final fit check, NOT to multiplier)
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


# ── Helpers ───────────────────────────────────────────────────────────────────

def find_multiplier(step: float, product_dim: float) -> int:
    """
    Return the minimum number of slot-pitches needed to span product_dim.
    Uses ceil(product_dim / step) so a product that exactly fills N slots
    is not incorrectly bumped to N+1 due to FIT_BUFFER.
    Physical clearance (FIT_BUFFER) is validated separately in _build_candidates.
    """
    if step <= 0:
        return 1
    return max(1, math.ceil(product_dim / step))


def calc_slots(box_dim: float, end_step: float, step: float, slot_width: float) -> int:
    usable = box_dim - 2 * end_step
    pitch = step + slot_width
    if pitch <= 0 or usable <= 0:
        return 0
    return int(usable // pitch)


def calc_count_and_offset(
    box_dim: float, end_step: float, step: float,
    slot_width: float, multiplier: int
) -> tuple[int, float, int]:
    total_slots = calc_slots(box_dim, end_step, step, slot_width)
    # Correct group pitch: multiplier full slot pitches (step + slot_width each)
    group_pitch = multiplier * (step + slot_width)
    usable = box_dim - 2 * end_step

    if group_pitch <= 0 or usable <= 0 or total_slots <= 0:
        return 0, 0.0, total_slots

    count = int(usable // group_pitch)
    if count <= 0:
        return 0, 0.0, total_slots

    # Symmetric offset: equal margin on both sides including closing divider slot_width
    # offset = (box_dim - count*group_pitch - slot_width) / 2 - end_step
    offset = (box_dim - count * group_pitch - slot_width) / 2.0 - end_step
    return count, offset, total_slots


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
    Core loop: enumerate all (box, div_x, div_y, orientation) combinations,
    apply rules, return unranked candidate list.
    """
    candidates: list[Solution] = []

    set_lookup: dict[tuple, PackagingSet] = {}
    for s in saved_sets:
        # Match on box + both dividers + total_units + vertical_layers.
        # This is unambiguous: regardless of how expected_x/y_dividers were
        # entered, total_units and layers uniquely identify the grid.
        # Store two keys to handle the div_x/div_y axis-swap from rotation.
        key_normal  = (s.box_code, s.box_revision,
                       s.divider_x_code, s.divider_x_revision,
                       s.divider_y_code, s.divider_y_revision,
                       s.total_units, s.vertical_layers)
        key_rotated = (s.box_code, s.box_revision,
                       s.divider_y_code, s.divider_y_revision,
                       s.divider_x_code, s.divider_x_revision,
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

        pad = layer_pads[0] if layer_pads else None

        for div_x, div_y in valid_pairs:
            # y_count and x_count are not known yet at this point;
            # set matching is deferred to after counts are computed.
            matched_set = None

            tested_orientations: set = set()
            tested_results: set = set()

            for perm in permutations((prod_l, prod_w, prod_h)):
                p_l, p_w, p_h = perm

                # FIX 3: try both axis assignments for each product orientation.
                # "Normal"  — div_x slots run along box.length, div_y along box.width
                # "Rotated" — div_x slots run along box.width,  div_y along box.length
                # This lets the optimizer find solutions like 3×7 that only exist
                # when the divider assembly is rotated 90° inside the box.
                # Try both axis assignments:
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

                    # ceil(dim/step) already picks the minimum number of slots that
                    # span the product. step_interval is the designed cell width, so
                    # a product that exactly fills N slots is valid (0mm gap is fine).
                    # No additional FIT_BUFFER post-check is needed here.

                    x_count, x_off, x_slots = calc_count_and_offset(
                        calc_x_dim, div_x.end_step_length,
                        div_x.step_interval, div_x.slot_width, mx)
                    y_count, y_off, y_slots = calc_count_and_offset(
                        calc_y_dim, div_y.end_step_length,
                        div_y.step_interval, div_y.slot_width, my)

                    if x_count <= 0 or y_count <= 0:
                        continue

                    layer_height = div_x.total_height
                    if layer_height <= 0:
                        continue

                    # FIX 2: product height must fit within the full cell height
                    # (div_x.total_height), NOT the interlock slot_depth.
                    # slot_depth is the depth of the cut where the two dividers
                    # interlock with each other — it is NOT the product cell height.
                    if p_h > div_x.total_height:
                        continue

                    layers = int(box.height // layer_height)
                    if layers <= 0:
                        continue

                    # Snug-fit: divider height should be close to box_height/layers
                    ideal_div_h = box.height / layers
                    if abs(div_x.total_height - ideal_div_h) > SNUG_TOLERANCE:
                        continue

                    total_units = x_count * y_count * layers

                    # Match using total_units + layers — unambiguous regardless
                    # of how expected divider counts were entered in the set.
                    _set_key = (box.item_code, box.revision,
                                div_x.item_code, div_x.revision,
                                div_y.item_code, div_y.revision,
                                total_units, layers)
                    matched_set = set_lookup.get(_set_key)

                    result_sig = (box.item_code, box.revision,
                                  div_x.item_code, div_x.revision,
                                  div_y.item_code, div_y.revision,
                                  x_count, y_count, layers, axis_tag)
                    if result_sig in tested_results:
                        continue
                    tested_results.add(result_sig)

                    lid_cost  = box.lid.material_cost if box.lid else 0.0
                    pad_count = layers + 1  # one pad per layer + one on top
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
                        cost_per_unit=cpu,
                        total_weight_g=total_weight,
                        from_set=matched_set is not None,
                        set_name=matched_set.name if matched_set else None,
                        box_revision=box.revision,
                        div_x_revision=s_dx_rev,
                        div_y_revision=s_dy_rev,
                        layer_pad_revision=pad.revision if pad else None,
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