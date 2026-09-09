from sqlalchemy import String, Float, Integer, Boolean, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from typing import Optional


class Base(DeclarativeBase):
    pass


class MaterialFlagsMixin:
    is_esd: Mapped[bool] = mapped_column(Boolean, default=False)
    exclusive_customer: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ── Box Lid ───────────────────────────────────────────────────────────────────

class BoxLid(Base):
    __tablename__ = "box_lids"
    item_code: Mapped[str] = mapped_column(String(50), primary_key=True)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    material_cost: Mapped[float] = mapped_column(Float, default=0.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ── Box ───────────────────────────────────────────────────────────────────────

class Box(Base, MaterialFlagsMixin):
    __tablename__ = "boxes"

    # Composite PK: same item_code can exist in multiple revisions
    item_code: Mapped[str] = mapped_column(String(50), primary_key=True)
    revision: Mapped[str] = mapped_column(String(20), primary_key=True, default="REV-A")

    length: Mapped[float] = mapped_column(Float)
    width: Mapped[float] = mapped_column(Float)
    height: Mapped[float] = mapped_column(Float)
    material_cost: Mapped[float] = mapped_column(Float, default=0.0)
    material_weight: Mapped[float] = mapped_column(Float, default=0.0)
    supplier: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)

    lid_code: Mapped[Optional[str]] = mapped_column(
        ForeignKey("box_lids.item_code"), nullable=True)
    lid: Mapped[Optional["BoxLid"]] = relationship("BoxLid", foreign_keys=[lid_code])


# ── Divider ───────────────────────────────────────────────────────────────────

class Divider(Base, MaterialFlagsMixin):
    __tablename__ = "dividers"

    item_code: Mapped[str] = mapped_column(String(50), primary_key=True)
    revision: Mapped[str] = mapped_column(String(20), primary_key=True, default="REV-A")

    axis: Mapped[str] = mapped_column(String(1))        # "X" or "Y"
    length: Mapped[float] = mapped_column(Float)
    step_interval: Mapped[float] = mapped_column(Float)
    end_step_length: Mapped[float] = mapped_column(Float)
    slot_width: Mapped[float] = mapped_column(Float)
    total_height: Mapped[float] = mapped_column(Float)
    slot_direction: Mapped[str] = mapped_column(String(10))  # "top" / "bottom"
    slot_depth: Mapped[float] = mapped_column(Float)
    base_height: Mapped[float] = mapped_column(Float)
    material_cost: Mapped[float] = mapped_column(Float, default=0.0)
    material_weight: Mapped[float] = mapped_column(Float, default=0.0)
    supplier: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


# ── Layer Pad ─────────────────────────────────────────────────────────────────

class LayerPad(Base, MaterialFlagsMixin):
    __tablename__ = "layer_pads"

    item_code: Mapped[str] = mapped_column(String(50), primary_key=True)
    revision: Mapped[str] = mapped_column(String(20), primary_key=True, default="REV-A")

    thickness: Mapped[float] = mapped_column(Float)

    # Footprint of the pad itself. Nullable — existing/legacy rows may not
    # have this populated yet (see database/db.py::_migrate_layer_pad_dims
    # for the one-time backfill against existing DBs). A pad with either
    # dimension unset is treated by the optimizer as "unknown fit" and is
    # excluded from auto-selection (Fix #4) rather than guessed at.
    length: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    width: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    material_cost: Mapped[float] = mapped_column(Float, default=0.0)
    material_weight: Mapped[float] = mapped_column(Float, default=0.0)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


# ── Packaging Set ─────────────────────────────────────────────────────────────

class PackagingSet(Base):
    __tablename__ = "packaging_sets"

    set_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Snapshot: store both item_code and revision at save time
    box_code: Mapped[str] = mapped_column(String(50))
    box_revision: Mapped[str] = mapped_column(String(20), default="REV-A")
    divider_x_code: Mapped[str] = mapped_column(String(50))
    divider_x_revision: Mapped[str] = mapped_column(String(20), default="REV-A")
    divider_y_code: Mapped[str] = mapped_column(String(50))
    divider_y_revision: Mapped[str] = mapped_column(String(20), default="REV-A")
    layer_pad_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    layer_pad_revision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # Optimizer results
    orientation: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    x_multiplier: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    y_multiplier: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_units: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    vertical_layers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Expected quantities (editable)
    expected_x_dividers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expected_y_dividers: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expected_pads: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


# ── Packaging Rule ────────────────────────────────────────────────────────────

class PackagingRule(Base):
    __tablename__ = "packaging_rules"

    rule_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_type: Mapped[str] = mapped_column(String(50))
    threshold: Mapped[float] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)