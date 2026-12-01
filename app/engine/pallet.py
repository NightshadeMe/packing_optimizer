"""
Pallet stacking calculation
============================
Computes how many outer boxes (from a selected packaging Solution) fit on a
standard EURO pallet, given a maximum total stack height.

Rules:
- Pallet footprint is fixed: 1200 x 800 mm (standard EUR-pallet).
- Pallet deck height is fixed: 144 mm (standard EUR-pallet total height).
- pallet_max_height is the TOTAL height from the ground, including the
  144mm deck. Usable height for boxes = pallet_max_height - 144.
- The box may only be rotated flat (choose whether its length or its width
  faces the pallet's 1200mm side) — it always sits on its original bottom
  face, upright, exactly as packed. It can never be tipped onto a
  front/side/top face, since that could crush or damage the goods inside.
  This means box.height always stays vertical; only the box's horizontal
  footprint (length vs width) can be swapped.
- A single, uniform orientation is used for the whole pallet (the one that
  fits more boxes; ties keep the box's original — unrotated — footprint).
"""

from dataclasses import dataclass
from typing import Optional

from app.models.models import Box

EURO_PALLET_LENGTH = 1200.0   # mm — long side
EURO_PALLET_WIDTH  = 800.0    # mm — short side
EURO_PALLET_DECK_HEIGHT = 144.0  # mm — standard EUR-pallet total height

# Fixed lid height, applied ONLY when computing how boxes stack on a
# pallet — a box with a lid physically sits taller once the lid is on, so
# it takes up more vertical stacking room and fewer layers may fit under
# pallet_max_height. This has no bearing on the box's own internal
# packing calculations (product/divider/pad fit) in optimizer.py — those
# still use box.height exactly as recorded.
LID_HEIGHT_MM = 5.0


@dataclass
class PalletStack:
    box: Box
    pallet_length: float          # 1200
    pallet_width: float           # 800
    deck_height: float            # 144
    pallet_max_height: float      # user input, total incl. deck
    usable_height: float          # pallet_max_height - deck_height

    rotated: bool                 # True if box footprint was swapped (L<->W)
    box_x_dim: float              # box footprint dimension along pallet length (1200 side)
    box_y_dim: float              # box footprint dimension along pallet width  (800 side)
    box_height: float             # box.height, PLUS LID_HEIGHT_MM if box.active_lid is set
                                   # (never rotated) — this is the per-layer stacking pitch
                                   # used for `layers`/`stack_height` below, not box.height itself.
    lid_height_included: float    # 0.0 or LID_HEIGHT_MM — how much of box_height above is lid

    count_x: int                  # boxes across the 1200mm side
    count_y: int                  # boxes across the 800mm side
    layers: int                   # stacked layers of boxes
    total_boxes: int              # count_x * count_y * layers

    stack_height: float           # deck_height + layers * box_height (actual, may be < pallet_max_height)


def _footprint_count(box_x_dim: float, box_y_dim: float) -> tuple[int, int]:
    count_x = int(EURO_PALLET_LENGTH // box_x_dim) if box_x_dim > 0 else 0
    count_y = int(EURO_PALLET_WIDTH  // box_y_dim) if box_y_dim > 0 else 0
    return count_x, count_y


def compute_pallet_stack(box: Box, pallet_max_height: float) -> Optional[PalletStack]:
    """
    Returns the best-fit PalletStack for the given box and max height, or
    None if the box doesn't fit on the pallet footprint or under the deck
    at all (e.g. box taller than usable_height, or wider than 1200mm both ways).
    """
    usable_height = pallet_max_height - EURO_PALLET_DECK_HEIGHT
    if usable_height <= 0 or box.height <= 0:
        return None

    lid_height_included = LID_HEIGHT_MM if box.active_lid is not None else 0.0
    effective_box_height = box.height + lid_height_included

    layers = int(usable_height // effective_box_height)
    if layers <= 0:
        return None

    # Orientation A: box.length along pallet length, box.width along pallet width
    cx_a, cy_a = _footprint_count(box.length, box.width)
    total_a = cx_a * cy_a

    # Orientation B: box.width along pallet length, box.length along pallet width
    cx_b, cy_b = _footprint_count(box.width, box.length)
    total_b = cx_b * cy_b

    if total_b > total_a:
        rotated = True
        box_x_dim, box_y_dim = box.width, box.length
        count_x, count_y = cx_b, cy_b
    else:
        # Tie or A wins: keep the box's original (unrotated) footprint
        rotated = False
        box_x_dim, box_y_dim = box.length, box.width
        count_x, count_y = cx_a, cy_a

    if count_x <= 0 or count_y <= 0:
        return None

    total_boxes = count_x * count_y * layers
    stack_height = EURO_PALLET_DECK_HEIGHT + layers * effective_box_height

    return PalletStack(
        box=box,
        pallet_length=EURO_PALLET_LENGTH,
        pallet_width=EURO_PALLET_WIDTH,
        deck_height=EURO_PALLET_DECK_HEIGHT,
        pallet_max_height=pallet_max_height,
        usable_height=usable_height,
        rotated=rotated,
        box_x_dim=box_x_dim,
        box_y_dim=box_y_dim,
        box_height=effective_box_height,
        lid_height_included=lid_height_included,
        count_x=count_x,
        count_y=count_y,
        layers=layers,
        total_boxes=total_boxes,
        stack_height=stack_height,
    )