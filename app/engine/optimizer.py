"""
Packaging Optimizer
===================
Three modes:
  - AUTO:       optimizer picks best box from all available
  - MANUAL:     user picks box, optimizer finds best divider combo
  - EXACT_UNITS: user enters target unit count; optimizer returns the best
                 exact match if one exists, AND the best round-down and
                 best round-up alternatives, whichever of the three exist

Result selection (all modes): every layout ("arrangement") is first expanded
into pad variants. The headline of each result is the best-scoring pad for that
layout; the next two best pads are kept as alternatives (Solution.pad_options).
The returned results must also differ in their raster (cells per axis x layers,
see _raster_key), so the 3 results are 3 genuinely different divider layouts
rather than one layout repeated with different pads.

Layer-pad policy (pad_mode) applies to every mode:
  - "auto":    no-pad and every covering pad compete on score
  - "require": only candidates that use a covering pad are considered
  - "none":    pads are never used
"""

import math
from dataclasses import dataclass, field
from itertools import permutations
from typing import Optional

from app.models.models import Box, Divider, LayerPad, PackagingRule
from app.engine.validator import dividers_interlock
from app.engine.constraints import apply_rules

SNUG_TOLERANCE = 40.0  # mm — max allowed gap between div top and box layer ceiling

PAD_MODES = ("auto", "require", "none")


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

    # Revision snapshot (which exact material revisions this result used)
    box_revision: str = "REV-A"
    div_x_revision: str = "REV-A"
    div_y_revision: str = "REV-A"
    layer_pad_revision: Optional[str] = None

    # Exact-units mode metadata
    unit_match: str = ""   # "exact" | "round_down" | "round_up" | ""

    # Bill-of-material quantities for the physical parts of THIS result
    # (div_x / div_y are the presented dividers, i.e. already swapped for
    # rotated layouts). Every layer has its own grid and N cells need N+1
    # walls, so n_div_x = (y_count+1)*layers and n_div_y = (x_count+1)*layers.
    n_div_x: int = 0
    n_div_y: int = 0
    # Total material cost of one package (box + lid + dividers + pads).
    total_material_cost: float = 0.0

    # Pad variants of this exact layout, best first (index 0 is the best-scoring
    # pad, up to 2 alternatives follow). Includes this solution itself. Each
    # entry is a full Solution (own pad, cost, score, pad_count, ...).
    pad_options: list = field(default_factory=list, repr=False, compare=False)

    @property
    def orientation_label(self) -> str:
        l, w, h = self.orientation
        return f"{l:.0f}×{w:.0f}×{h:.0f}"

    @property
    def has_lid(self) -> bool:
        return self.box.active_lid is not None

    @property
    def esd_internals_rated(self) -> bool:
        """
        True if the parts that actually touch the product — both
        dividers, and the pad too if one is used — are all ESD-rated.
        This is what _build_candidates enforces when esd_required=True
        (the box's own is_esd is irrelevant to that requirement — the box
        doesn't touch the electronics). Kept as a property mainly so the
        UI can note when a box that happens not to be ESD-rated is still
        a fully valid match because everything touching the product is.
        """
        return (
            self.div_x.is_esd and self.div_y.is_esd
            and (self.layer_pad is None or self.layer_pad.is_esd)
        )


# ── Helpers ───────────────────────────────────────────────────────────────────

def find_multiplier(step: float, product_dim: float) -> int:
    """
    Return the minimum number of slot-pitches needed to span product_dim
    exactly (ceil(product_dim / step)) — a product that exactly fills N
    slots is accepted at N, with zero required clearance. (An earlier pass
    added a small mandatory buffer here to guarantee clearance, but it was
    removed — dropped per request, since it meaningfully changed real
    saved-set results whenever a product dimension exactly matched a
    step interval, e.g. 42 -> 18 achievable units for one real config.)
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
    slot_width: float, multiplier: int, divider_length: float,
    buffer: float = 0.0,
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
    divider isn't actually long enough to carry it. `buffer` defaults to 0
    (exact fit required); pass a small positive value only if you want some
    manufacturing/measurement tolerance on top of an exact match.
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


def _pad_fit_score(pad: LayerPad, box: Box,
                   need_x: float = 0.0, need_y: float = 0.0) -> Optional[float]:
    """
    Wasted footprint area (mm²) if `pad` is placed in `box`, trying both
    90° orientations. Returns None if the pad doesn't fit.

    A pad "fits" only if BOTH hold in the same orientation:
      1. it is no bigger than the box floor (pad <= box), and
      2. it covers the divider grid it sits on: pad >= (need_x, need_y),
         where need_x / need_y are the outer extents of the grid along
         box.length / box.width. (The old check only did (1), so a pad far
         smaller than the grid still "fitted" and, being cheaper, won.)

    Pads with unknown (None) length/width are never selected.
    """
    if pad.length is None or pad.width is None:
        return None
    options = []
    for pl, pw in ((pad.length, pad.width), (pad.width, pad.length)):
        if pl <= box.length and pw <= box.width and pl >= need_x and pw >= need_y:
            options.append((box.length - pl) * (box.width - pw))
    return min(options) if options else None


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
    rules: list[PackagingRule],
    esd_required: bool = False,
    pad_mode: str = "auto",
) -> list[Solution]:
    """
    Core loop: enumerate all (box, div_x, div_y, orientation, pad option)
    combinations, apply rules, return unranked candidate list.
    """
    if pad_mode not in PAD_MODES:
        raise ValueError(f"pad_mode must be one of {PAD_MODES}, got {pad_mode!r}")
    candidates: list[Solution] = []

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

        # Pads are filtered per candidate (below): whether a pad covers the
        # grid depends on how many cells the grid has, which isn't known
        # until the divider/orientation combination is evaluated.
        usable_pads = [] if pad_mode == "none" else layer_pads

        # active_lid (not lid_code / .lid directly): a box can still point
        # at a lid_code for a lid that's since been deactivated. Treating
        # that as "no lid" here — rather than trusting the raw FK — keeps
        # every lid-aware calculation (pad count, cost, pallet height)
        # consistent the moment a lid is retired, with no separate
        # migration or reference-cleanup step needed.
        has_lid = box.active_lid is not None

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

                    # A divider can't be longer than the box side it lies
                    # along. The pre-filter above only checks "fits at least
                    # one side"; each axis assignment must be checked here.
                    if div_x.length > calc_x_dim or div_y.length > calc_y_dim:
                        continue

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

                    if p_h > cell_ceiling:
                        continue

                    # Outer extent of the divider grid (incl. closing wall)
                    # along each calc axis, then mapped onto box.length /
                    # box.width so the pad can be compared to the box axes.
                    span_x = x_count * mx * (div_x.step_interval + div_x.slot_width) + div_x.slot_width
                    span_y = y_count * my * (div_y.step_interval + div_y.slot_width) + div_y.slot_width
                    if axis_tag == "normal":
                        need_len, need_wid = span_x, span_y
                    else:
                        need_len, need_wid = span_y, span_x

                    pad_options: list[Optional[LayerPad]] = []
                    if pad_mode != "require":
                        pad_options.append(None)
                    covering = [(_pad_fit_score(p, box, need_len, need_wid), p.material_cost, p)
                                for p in usable_pads]
                    pad_options += [p for fit, _, p in sorted(
                        (c for c in covering if c[0] is not None),
                        key=lambda t: (t[0], t[1]))]

                    for pad in pad_options:
                        if esd_required:
                            # Everything that touches the product must be
                            # ESD-rated: both dividers, and the pad if used.
                            # The box's own is_esd does not count (the box
                            # doesn't touch the electronics).
                            if not (div_x.is_esd and div_y.is_esd
                                    and (pad is None or pad.is_esd)):
                                continue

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

                        result_sig = (box.item_code, box.revision,
                                      div_x.item_code, div_x.revision,
                                      div_y.item_code, div_y.revision,
                                      x_count, y_count, layers, axis_tag, pad_code)
                        if result_sig in tested_results:
                            continue
                        tested_results.add(result_sig)

                        lid_cost  = box.active_lid.material_cost if box.active_lid else 0.0
                        # Lid-aware pad count: no bottom pad when box has a lid.
                        pad_count = (layers if has_lid else layers + 1) if pad else 0
                        pad_cost  = (pad.material_cost * pad_count) if pad else 0.0

                        # Divider quantities. Every layer has its own grid, and
                        # a grid of N cells needs N+1 walls (closing wall).
                        #   div_x runs along X and separates the y_count cells
                        #   div_y runs along Y and separates the x_count cells
                        n_div_x = (y_count + 1) * layers
                        n_div_y = (x_count + 1) * layers
                        total_mat = (box.material_cost + lid_cost
                                     + div_x.material_cost * n_div_x
                                     + div_y.material_cost * n_div_y
                                     + pad_cost)
                        cpu = total_mat / total_units if total_units > 0 else float("inf")

                        total_weight: Optional[float] = None
                        if prod_weight_g is not None:
                            pad_w = (pad.material_weight * pad_count) if pad else 0.0
                            total_weight = (
                                box.material_weight
                                + div_x.material_weight * n_div_x
                                + div_y.material_weight * n_div_y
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
                            s_ndx, s_ndy = n_div_y, n_div_x
                            s_orientation = (p_w, p_l, p_h)  # swap: p_w now runs along X
                        else:
                            s_div_x, s_div_y = div_x, div_y
                            s_mx, s_my = mx, my
                            s_xc, s_yc = x_count, y_count
                            s_xoff, s_yoff = x_off, y_off
                            s_xsl, s_ysl = x_slots, y_slots
                            s_dx_rev = div_x.revision
                            s_dy_rev = div_y.revision
                            s_ndx, s_ndy = n_div_x, n_div_y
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
                            box_revision=box.revision,
                            div_x_revision=s_dx_rev,
                            div_y_revision=s_dy_rev,
                            layer_pad_revision=pad_rev,
                            n_div_x=s_ndx, n_div_y=s_ndy,
                            total_material_cost=total_mat,
                        ))

    return candidates


# ── Result selection: pad variants + distinct rasters ────────────────────────

PAD_OPTIONS_PER_RESULT = 3   # best pad + 2 alternatives


def _arrangement_key(sol: Solution) -> tuple:
    """Identity of a physical layout, ignoring the layer pad. Candidates that
    share this key are pad variants of one layout (same units, same layers)."""
    return (sol.box.item_code, sol.box.revision,
            sol.div_x.item_code, sol.div_x.revision,
            sol.div_y.item_code, sol.div_y.revision,
            sol.orientation, sol.x_count, sol.y_count, sol.layers)


def _raster_key(sol: Solution) -> tuple:
    """What makes two results 'the same raster': the same cell counts per axis
    (order ignored: 3x7 and 7x3 are the same grid turned 90 degrees) and the
    same number of layers, i.e. the same divider quantities."""
    return (tuple(sorted((sol.x_count, sol.y_count))), sol.layers)


def _index_arrangements(candidates: list[Solution]) -> dict[tuple, list[Solution]]:
    """Group scored candidates into arrangements; each group's pad variants are
    sorted best score first."""
    index: dict[tuple, list[Solution]] = {}
    for sol in candidates:
        index.setdefault(_arrangement_key(sol), []).append(sol)
    for variants in index.values():
        variants.sort(key=lambda s: s.score, reverse=True)
    return index


def _attach_pad_options(head: Solution, index: dict[tuple, list[Solution]]) -> Solution:
    """Give `head` (the best pad of its arrangement) its alternatives. The same
    list is shared by all variants so the UI can switch between them."""
    options = index[_arrangement_key(head)][:PAD_OPTIONS_PER_RESULT]
    for variant in options:
        variant.pad_options = options
    return options[0]


# ── Public API ────────────────────────────────────────────────────────────────

def run_optimizer(
    prod_l: float, prod_w: float, prod_h: float,
    prod_weight_g: Optional[float],
    boxes: list[Box],
    x_dividers: list[Divider],
    y_dividers: list[Divider],
    layer_pads: list[LayerPad],
    rules: list[PackagingRule],
    top_n: int = 3,
    esd_required: bool = False,
    pad_mode: str = "auto",
) -> list[Solution]:
    """Standard auto/manual mode — return top_n by score."""
    candidates = _build_candidates(
        prod_l, prod_w, prod_h, prod_weight_g,
        boxes, x_dividers, y_dividers, layer_pads, rules,
        esd_required=esd_required, pad_mode=pad_mode)

    if not candidates:
        return []

    _score_candidates(candidates)
    index = _index_arrangements(candidates)

    # One head per arrangement = its best pad. Rank the heads, then walk down
    # the ranking keeping only the first head of each raster, so the top_n
    # results differ in divider counts.
    heads = sorted((variants[0] for variants in index.values()),
                   key=lambda s: s.score, reverse=True)
    results: list[Solution] = []
    seen_rasters: set = set()
    for head in heads:
        key = _raster_key(head)
        if key in seen_rasters:
            continue
        seen_rasters.add(key)
        results.append(_attach_pad_options(head, index))
        if len(results) == top_n:
            break
    return results


def run_optimizer_exact_units(
    target_units: int,
    prod_l: float, prod_w: float, prod_h: float,
    prod_weight_g: Optional[float],
    boxes: list[Box],
    x_dividers: list[Divider],
    y_dividers: list[Divider],
    layer_pads: list[LayerPad],
    rules: list[PackagingRule],
    esd_required: bool = False,
    pad_mode: str = "auto",
) -> list[Solution]:
    """
    Exact-units mode.
    Finds all achievable unit counts, then returns up to 3 results:
      - Best exact match (if any), labelled "exact"
      - Best round-down (largest count < target), labelled "round_down"
      - Best round-up   (smallest count > target), labelled "round_up"

    Second-pass fix: an exact match used to suppress round_down/round_up
    entirely (early-return with just one result), which contradicted this
    docstring. Now all three are independently computed and returned
    whenever they exist — seeing an exact match doesn't mean the nearest
    alternatives aren't still useful context (e.g. if the exact match
    turns out impractical for some other reason, like cost or a preferred
    box not being part of it).
    """
    candidates = _build_candidates(
        prod_l, prod_w, prod_h, prod_weight_g,
        boxes, x_dividers, y_dividers, layer_pads, rules,
        esd_required=esd_required, pad_mode=pad_mode)

    if not candidates:
        return []

    _score_candidates(candidates)
    index = _index_arrangements(candidates)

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
    def _finish(best: Solution, label: str) -> Solution:
        best = _attach_pad_options(best, index)
        for variant in best.pad_options:      # label survives a pad switch
            variant.unit_match = label
        return best

    if target_units in by_units:
        results.append(_finish(by_units[target_units][0], "exact"))

    # Round down: largest count strictly less than target
    down_counts = [c for c in all_counts if c < target_units]
    if down_counts:
        results.append(_finish(by_units[max(down_counts)][0], "round_down"))

    # Round up: smallest count strictly greater than target
    up_counts = [c for c in all_counts if c > target_units]
    if up_counts:
        results.append(_finish(by_units[min(up_counts)][0], "round_up"))

    return results