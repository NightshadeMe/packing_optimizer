"""
Centralized material geometry validation.

Second-pass fix: previously the engine only had scattered defensive
fallbacks (`if step <= 0: return 1`, etc.) — a malformed record wouldn't
error, it would just silently produce a weird/degenerate result somewhere
downstream. These functions actively flag what's wrong instead.

Two invariants below (`base_height + slot_depth ≈ total_height` and
`slot_width < step_interval`) were checked against the full real active
divider catalog (13 dividers) before being added here: both hold exactly
for every one of them, so these rules reject nothing that currently
exists in production data — only genuinely malformed future records.

Used in two places:
  - materials_dialog.py: at save time, to block bad data being entered.
  - main_window.py: at optimizer-run time, to catch anything already in
    the DB (e.g. from direct edits or older data) and warn instead of
    silently feeding it into the slot-count math.
"""

from app.models.models import Box, Divider, LayerPad

GEOMETRY_TOLERANCE = 0.5  # mm — measurement/rounding allowance, not a design margin


def validate_box(b: Box) -> list[str]:
    problems = []
    if b.length <= 0:
        problems.append(f"length must be > 0 (got {b.length})")
    if b.width <= 0:
        problems.append(f"width must be > 0 (got {b.width})")
    if b.height <= 0:
        problems.append(f"height must be > 0 (got {b.height})")
    return problems


def validate_divider(d: Divider) -> list[str]:
    problems = []
    if d.length <= 0:
        problems.append(f"length must be > 0 (got {d.length})")
    if d.step_interval <= 0:
        problems.append(f"step_interval must be > 0 (got {d.step_interval})")
    if d.slot_width <= 0:
        problems.append(f"slot_width must be > 0 (got {d.slot_width})")
    if d.total_height <= 0:
        problems.append(f"total_height must be > 0 (got {d.total_height})")
    if d.slot_depth <= 0:
        problems.append(f"slot_depth must be > 0 (got {d.slot_depth})")
    if d.base_height <= 0:
        problems.append(f"base_height must be > 0 (got {d.base_height})")
    if d.end_step_length < 0:
        problems.append(f"end_step_length can't be negative (got {d.end_step_length})")

    # A slot can't be wider than its own pitch — holds for all 13 active
    # dividers today (largest slot_width seen: 3.0mm, smallest step: 25mm).
    if d.slot_width > 0 and d.step_interval > 0 and d.slot_width >= d.step_interval:
        problems.append(
            f"slot_width ({d.slot_width}) must be less than step_interval ({d.step_interval})")

    # Structural invariant: the solid base below a cut slot plus the slot's
    # own depth should account for the panel's total height. Holds exactly
    # for all 13 active dividers today.
    if d.base_height > 0 and d.slot_depth > 0 and d.total_height > 0:
        calc = d.base_height + d.slot_depth
        if abs(calc - d.total_height) > GEOMETRY_TOLERANCE:
            problems.append(
                f"base_height + slot_depth ({calc:.1f}) does not match "
                f"total_height ({d.total_height:.1f})")

    return problems


def validate_layer_pad(p: LayerPad) -> list[str]:
    problems = []
    if p.thickness <= 0:
        problems.append(f"thickness must be > 0 (got {p.thickness})")
    # A half-known footprint isn't meaningfully "known" — either both
    # dimensions are set (so the optimizer can check fit) or neither is
    # (so it's correctly treated as unknown-fit and excluded from
    # auto-selection), never just one.
    has_len  = p.length is not None
    has_wid  = p.width is not None
    if has_len != has_wid:
        problems.append(
            "length and width must both be set or both be empty "
            f"(got length={p.length}, width={p.width})")
    if has_len and p.length <= 0:
        problems.append(f"length must be > 0 (got {p.length})")
    if has_wid and p.width <= 0:
        problems.append(f"width must be > 0 (got {p.width})")
    return problems


def validate_all(
    boxes: list[Box], dividers: list[Divider], layer_pads: list[LayerPad]
) -> dict[str, list[str]]:
    """
    Validate a whole batch at once. Returns {label: [problems]} for only
    the records that have at least one problem — an empty dict means
    everything's clean. Label format: "Box 73100529 REV-A0".
    """
    results: dict[str, list[str]] = {}
    for b in boxes:
        problems = validate_box(b)
        if problems:
            results[f"Box {b.item_code} {b.revision}"] = problems
    for d in dividers:
        problems = validate_divider(d)
        if problems:
            results[f"Divider {d.item_code} {d.revision} ({d.axis})"] = problems
    for p in layer_pads:
        problems = validate_layer_pad(p)
        if problems:
            results[f"Layer Pad {p.item_code} {p.revision}"] = problems
    return results