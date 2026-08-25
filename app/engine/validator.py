from app.models.models import Divider

INTERLOCK_TOLERANCE = 5.0  # mm


def dividers_interlock(div_x: Divider, div_y: Divider) -> bool:
    """
    Check whether two dividers can physically interlock.
    Either rotation is acceptable:
      - A.base_height ≈ B.slot_depth  AND  B.base_height ≈ A.slot_depth
    Tolerance: ±5mm
    """
    def compatible(a: Divider, b: Divider) -> bool:
        return (
            abs(a.base_height - b.slot_depth) <= INTERLOCK_TOLERANCE and
            abs(b.base_height - a.slot_depth) <= INTERLOCK_TOLERANCE
        )

    return compatible(div_x, div_y) or compatible(div_y, div_x)
