from app.models.models import Divider

INTERLOCK_TOLERANCE = 5.0  # mm
SLOT_WIDTH_TOLERANCE = 0.5  # mm — much tighter than the height tolerance;
                             # this is a manufacturing/measurement allowance,
                             # not a design margin (see docstring below).


def dividers_interlock(div_x: Divider, div_y: Divider) -> bool:
    """
    Check whether two dividers can physically interlock.
    Either rotation is acceptable:
      - A.base_height ≈ B.slot_depth  AND  B.base_height ≈ A.slot_depth
    Tolerance: ±5mm

    Second-pass addition: also requires matching slot_width. Two
    interlocking dividers notch into each other along their slot_width —
    if that differs between the pair, the notches don't actually mesh.
    Checked against the full real divider catalog before adding this: all
    13 active dividers use exactly 3.0mm, so this rejects nothing that
    currently exists, only genuinely incompatible future pairings.
    """
    def compatible(a: Divider, b: Divider) -> bool:
        return (
            abs(a.base_height - b.slot_depth) <= INTERLOCK_TOLERANCE and
            abs(b.base_height - a.slot_depth) <= INTERLOCK_TOLERANCE
        )

    if abs(div_x.slot_width - div_y.slot_width) > SLOT_WIDTH_TOLERANCE:
        return False

    return compatible(div_x, div_y) or compatible(div_y, div_x)