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

    @property
    def active_lid(self) -> Optional["BoxLid"]:
        """
        box.lid, but only if that lid hasn't since been deactivated.
        Second-pass fix: previously every lid-aware calculation
        (optimizer.py's has_lid/pad-count/cost, pallet.py's stacking
        height) checked `lid_code is not None` directly, so deactivating a
        lid in Materials never actually stopped it from being treated as
        present on any box still pointing at it. Centralizing the "is it
        still really there" check here means every call site gets the fix
        automatically instead of needing the same guard repeated everywhere.
        """
        if self.lid is not None and self.lid.active:
            return self.lid
        return None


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
    # have this populated yet (see database/db.py::_backfill_layer_pad_dims
    # for the one-time backfill against existing DBs). A pad with either
    # dimension unset is treated by the optimizer as "unknown fit" and is
    # never selected rather than guessed at.
    length: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    width: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    material_cost: Mapped[float] = mapped_column(Float, default=0.0)
    material_weight: Mapped[float] = mapped_column(Float, default=0.0)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


# ── Packaging Rule ────────────────────────────────────────────────────────────

class PackagingRule(Base):
    __tablename__ = "packaging_rules"

    rule_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_type: Mapped[str] = mapped_column(String(50))
    threshold: Mapped[float] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)