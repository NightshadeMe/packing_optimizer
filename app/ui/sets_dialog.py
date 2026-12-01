"""
Sets Manager
============
- View all saved sets
- Add set manually (pick box + div_x + div_y + optional pad)
- Edit: name, description, expected quantities, layer pad
- Delete (hard delete — sets don't gate material deletion)
- Revision status badge: Current / Outdated / Unavailable
"""

import re

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QComboBox, QSpinBox,
    QDialogButtonBox, QWidget
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from app.database.db import get_session, safe_commit
from app.models.models import Box, Divider, LayerPad, PackagingSet
from app.engine.optimizer import Solution, max_layers
from app.engine.validator import dividers_interlock


# ── helpers ───────────────────────────────────────────────────────────────────

def _item(text: str) -> QTableWidgetItem:
    i = QTableWidgetItem(str(text))
    i.setFlags(i.flags() & ~Qt.ItemIsEditable)
    return i


def _natural_key(rev: str):
    """
    Fix #10: plain string sort ranks "REV-A9" above "REV-A10" (since '9' >
    '1' lexicographically). Split into alternating text/number runs and
    compare numeric runs as integers so "REV-A10" correctly sorts after
    "REV-A9".
    """
    return [int(tok) if tok.isdigit() else tok.lower()
            for tok in re.split(r'(\d+)', rev)]


def _latest_revision(session, model, item_code: str) -> str | None:
    """Return revision of newest active record for item_code, or None."""
    rows = (session.query(model)
            .filter_by(item_code=item_code, active=True)
            .all())
    if not rows:
        return None
    return sorted(rows, key=lambda r: _natural_key(r.revision))[-1].revision


def _material_status(session, ps: PackagingSet) -> str:
    """
    Fix #12: previously a fully-deactivated material (no active revision at
    all — not just an older one) was silently treated as "current" because
    _latest_revision returned None and the old check short-circuited past
    it. That's wrong: the optimizer only ever loads active=True materials,
    so a set referencing a retired part can never be matched again — it
    should read as unavailable, not current.

    Returns one of: "current" | "outdated" | "unavailable".
    "unavailable" wins over "outdated" if both apply to different parts.
    """
    def check(model, code, rev):
        if not code:
            return "current"   # nothing to check, e.g. no pad on this set
        latest = _latest_revision(session, model, code)
        if latest is None:
            return "unavailable"
        return "current" if latest == rev else "outdated"

    statuses = [
        check(Box, ps.box_code, ps.box_revision),
        check(Divider, ps.divider_x_code, ps.divider_x_revision),
        check(Divider, ps.divider_y_code, ps.divider_y_revision),
    ]
    if ps.layer_pad_code:
        statuses.append(check(LayerPad, ps.layer_pad_code, ps.layer_pad_revision))

    if "unavailable" in statuses:
        return "unavailable"
    if "outdated" in statuses:
        return "outdated"
    return "current"


_STATUS_LABEL = {
    "current":     "✓ Current",
    "outdated":    "⚠ Outdated",
    "unavailable": "⛔ Unavailable",
}
_STATUS_COLOR = {
    "current":     None,  # default
    "outdated":    Qt.darkYellow,
    "unavailable": QColor("#c0392b"),
}


# ── Manage Sets dialog ────────────────────────────────────────────────────────

class ManageSetsDialog(QDialog):
    COLS = ["Name", "Box", "Rev", "Div X", "Div Y", "Pad",
            "Units", "Layers", "Exp X-Div", "Exp Y-Div", "Exp Pads",
            "Status", "Edit", "Del"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Manage Packaging Sets")
        self.setMinimumSize(1100, 450)
        self._build_ui()
        self._load()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        add_btn = QPushButton("+ Add Set Manually")
        add_btn.clicked.connect(self._add)
        layout.addWidget(add_btn, alignment=Qt.AlignLeft)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self._table)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

    def _load(self):
        self._table.setRowCount(0)
        session = get_session()
        sets = session.query(PackagingSet).filter_by(active=True).all()
        for s in sets:
            status = _material_status(session, s)
            self._add_row(s, status)
        session.close()

    def _add_row(self, s: PackagingSet, status: str):
        row = self._table.rowCount()
        self._table.insertRow(row)
        for col, val in enumerate([
            s.name, s.box_code, s.box_revision,
            s.divider_x_code, s.divider_y_code,
            s.layer_pad_code or "—",
            str(s.total_units or "—"), str(s.vertical_layers or "—"),
            str(s.expected_x_dividers or "—"),
            str(s.expected_y_dividers or "—"),
            str(s.expected_pads or "—"),
            _STATUS_LABEL[status],
        ]):
            item = _item(val)
            if col == 11 and _STATUS_COLOR[status] is not None:
                item.setForeground(_STATUS_COLOR[status])
            self._table.setItem(row, col, item)

        sid = s.set_id
        self._table.setCellWidget(row, 12,
            self._btn("Edit", "#2980b9", lambda _, i=sid: self._edit(i)))
        self._table.setCellWidget(row, 13,
            self._btn("Del",  "#c0392b", lambda _, i=sid: self._delete(i)))

    def _btn(self, label, color, slot):
        b = QPushButton(label)
        b.setStyleSheet(f"background:{color};color:white;padding:2px 6px;border-radius:3px;")
        b.clicked.connect(slot)
        return b

    def _add(self):
        dlg = SetEditDialog(None, parent=self)
        if dlg.exec():
            self._load()

    def _edit(self, set_id: int):
        session = get_session()
        s = session.get(PackagingSet, set_id)
        session.close()
        if s:
            dlg = SetEditDialog(s, parent=self)
            if dlg.exec():
                self._load()

    def _delete(self, set_id: int):
        if QMessageBox.question(self, "Delete Set", "Delete this set permanently?",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = get_session()
        s = session.get(PackagingSet, set_id)
        if s:
            session.delete(s)
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self._load()


# ── Set edit / create dialog ──────────────────────────────────────────────────

class SetEditDialog(QDialog):
    def __init__(self, ps: PackagingSet | None, parent=None):
        super().__init__(parent)
        self._ps = ps
        self.setWindowTitle("Add Set" if ps is None else "Edit Set")
        self.setMinimumWidth(420)
        self._build()

    def _build(self):
        form = QFormLayout(self)
        ps = self._ps

        self._name = QLineEdit(ps.name if ps else "")
        self._desc = QLineEdit(ps.description or "" if ps else "")
        form.addRow("Name:", self._name)
        form.addRow("Description:", self._desc)

        # Material dropdowns — only shown when creating new; locked when editing
        session = get_session()

        self._box_combo = QComboBox()
        for b in session.query(Box).filter_by(active=True).order_by(Box.item_code).all():
            self._box_combo.addItem(
                f"{b.item_code} {b.revision} ({b.length:.0f}×{b.width:.0f}×{b.height:.0f})",
                (b.item_code, b.revision))

        self._dx_combo = QComboBox()
        for d in session.query(Divider).filter_by(axis="X", active=True).order_by(Divider.item_code).all():
            self._dx_combo.addItem(
                f"{d.item_code} {d.revision} L={d.length:.0f}",
                (d.item_code, d.revision))

        self._dy_combo = QComboBox()
        for d in session.query(Divider).filter_by(axis="Y", active=True).order_by(Divider.item_code).all():
            self._dy_combo.addItem(
                f"{d.item_code} {d.revision} L={d.length:.0f}",
                (d.item_code, d.revision))

        self._pad_combo = QComboBox()
        self._pad_combo.addItem("None", None)
        for p in session.query(LayerPad).filter_by(active=True).all():
            self._pad_combo.addItem(
                f"{p.item_code} {p.revision} {p.thickness:.0f}mm",
                (p.item_code, p.revision))
        session.close()

        if ps:
            # Lock material combos in edit mode, pre-select current
            for combo in (self._box_combo, self._dx_combo, self._dy_combo):
                combo.setEnabled(False)
            # Pre-select pad
            if ps.layer_pad_code:
                idx = self._pad_combo.findData(
                    (ps.layer_pad_code, ps.layer_pad_revision))
                if idx >= 0:
                    self._pad_combo.setCurrentIndex(idx)
        else:
            form.addRow("Box:", self._box_combo)
            form.addRow("Div X:", self._dx_combo)
            form.addRow("Div Y:", self._dy_combo)

        form.addRow("Layer Pad:", self._pad_combo)

        # Layers + units
        self._layers = QSpinBox(); self._layers.setRange(0, 99)
        self._units  = QSpinBox(); self._units.setRange(0, 99999)

        # Expected quantities
        self._exp_x = QSpinBox(); self._exp_x.setRange(0, 9999)
        self._exp_y = QSpinBox(); self._exp_y.setRange(0, 9999)
        self._exp_p = QSpinBox(); self._exp_p.setRange(0, 9999)
        if ps:
            self._layers.setValue(ps.vertical_layers or 0)
            self._units.setValue(ps.total_units or 0)
            self._exp_x.setValue(ps.expected_x_dividers or 0)
            self._exp_y.setValue(ps.expected_y_dividers or 0)
            self._exp_p.setValue(ps.expected_pads or 0)

        form.addRow("Layers:", self._layers)
        form.addRow("Total units:", self._units)
        form.addRow("Expected X dividers:", self._exp_x)
        form.addRow("Expected Y dividers:", self._exp_y)
        form.addRow("Expected pads:", self._exp_p)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _sanity_check_set(self, box: Box, dx: Divider, dy: Divider) -> bool:
        """
        A saved set has no product dimensions recorded, so we can't
        recompute an achievable grid the way the optimizer would (that
        needs a product L/W to pick a slot multiplier). What we CAN check
        without a product:
          - the two dividers actually interlock at all;
          - the entered layer count doesn't exceed what's physically
            possible given box height, divider height(s), pad thickness,
            and the lid rule (max_layers — the same formula the optimizer
            itself uses);
          - the entered "Expected pads" matches what the lid rule implies
            for the entered layer count.
        These are warnings, not hard blocks — returns False only if the
        user chooses not to proceed after seeing them. Second-pass fix:
        this used to only run when creating a new set — layers/pad/
        Expected-pads could be edited on an existing set with zero
        re-validation. Now called from both the create and edit paths.
        """
        problems = []

        if not dividers_interlock(dx, dy):
            problems.append(
                f"Divider {dx.item_code} (X) and {dy.item_code} (Y) do not "
                f"interlock (base_height/slot_depth/slot_width mismatch beyond tolerance).")

        pad_data = self._pad_combo.currentData()
        pad = None
        if pad_data:
            session = get_session()
            pad = session.get(LayerPad, pad_data)
            session.close()

        has_lid = box.active_lid is not None
        layer_pitch = max(dx.total_height, dy.total_height)
        pad_thickness = pad.thickness if pad else 0.0
        possible = max_layers(box.height, layer_pitch, pad_thickness, has_lid)
        entered_layers = self._layers.value()
        if entered_layers and entered_layers > possible:
            problems.append(
                f"{entered_layers} layers entered, but box height "
                f"({box.height:.0f}mm), divider height ({layer_pitch:.0f}mm) "
                f"and pad thickness ({pad_thickness:.0f}mm{' — has lid' if has_lid else ''}) "
                f"only physically allow up to {possible}.")

        if entered_layers:
            expected_pad_count = (entered_layers if has_lid else entered_layers + 1) if pad else 0
            if self._exp_p.value() and self._exp_p.value() != expected_pad_count:
                problems.append(
                    f"Expected pads = {self._exp_p.value()}, but for "
                    f"{entered_layers} layers {'with' if pad else 'without'} a pad and "
                    f"{'a lid' if has_lid else 'no lid'}, it should be {expected_pad_count}.")

        if not problems:
            return True

        msg = "This set looks physically inconsistent:\n\n" + "\n".join(f"• {p}" for p in problems)
        msg += "\n\nSave anyway?"
        return QMessageBox.warning(
            self, "Check set", msg,
            QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes

    def _save(self):
        session = get_session()
        ps = self._ps

        pad_data = self._pad_combo.currentData()
        pad_code = pad_data[0] if pad_data else None
        pad_rev  = pad_data[1] if pad_data else None

        if ps is None:
            box_data = self._box_combo.currentData()
            dx_data  = self._dx_combo.currentData()
            dy_data  = self._dy_combo.currentData()
            box = session.get(Box, box_data)
            dx  = session.get(Divider, dx_data)
            dy  = session.get(Divider, dy_data)
            if not self._sanity_check_set(box, dx, dy):
                session.close()
                return
            ps = PackagingSet(
                name=self._name.text().strip(),
                description=self._desc.text().strip() or None,
                box_code=box_data[0], box_revision=box_data[1],
                divider_x_code=dx_data[0], divider_x_revision=dx_data[1],
                divider_y_code=dy_data[0], divider_y_revision=dy_data[1],
                layer_pad_code=pad_code, layer_pad_revision=pad_rev,
            )
            session.add(ps)
        else:
            ps = session.get(PackagingSet, ps.set_id)
            # Box/dividers aren't editable here, but the sanity check still
            # needs them — resolve from the set's own stored references
            # (NOT from _box_combo/_dx_combo/_dy_combo, which are hidden
            # and unselected in edit mode, not tied to this set).
            box = session.get(Box, (ps.box_code, ps.box_revision))
            dx  = session.get(Divider, (ps.divider_x_code, ps.divider_x_revision))
            dy  = session.get(Divider, (ps.divider_y_code, ps.divider_y_revision))
            if box and dx and dy and not self._sanity_check_set(box, dx, dy):
                session.close()
                return
            ps.name        = self._name.text().strip()
            ps.description = self._desc.text().strip() or None
            ps.layer_pad_code     = pad_code
            ps.layer_pad_revision = pad_rev

        ps.vertical_layers     = self._layers.value() or None
        ps.total_units         = self._units.value() or None
        ps.expected_x_dividers = self._exp_x.value() or None
        ps.expected_y_dividers = self._exp_y.value() or None
        ps.expected_pads       = self._exp_p.value() or None
        if not safe_commit(session, self):
            return
        self.accept()


# ── Save-from-solution dialog ─────────────────────────────────────────────────

class SaveSetDialog(QDialog):
    """Save an optimizer result as a named set."""

    def __init__(self, sol: Solution, parent=None):
        super().__init__(parent)
        self.sol = sol
        self.setWindowTitle("Save as Set")
        self._build()

    def _build(self):
        form = QFormLayout(self)
        sol = self.sol

        # Read-only solution summary
        def _ro(text):
            l = QLabel(text)
            l.setStyleSheet("color:#aaa;")
            return l
        form.addRow("Box:",         _ro(f"{sol.box.item_code}  "
                                         f"({sol.box.length:.0f}×{sol.box.width:.0f}×{sol.box.height:.0f} mm)"))
        form.addRow("Div X:",       _ro(sol.div_x.item_code))
        form.addRow("Div Y:",       _ro(sol.div_y.item_code))
        form.addRow("Orientation:", _ro(sol.orientation_label))
        form.addRow("Grid:",        _ro(f"{sol.x_count} × {sol.y_count} × {sol.layers} layers"))
        form.addRow("Total units:", _ro(str(sol.total_units)))
        form.addRow("Layer pad:",   _ro(sol.layer_pad.item_code if sol.layer_pad else "None"))

        self._name = QLineEdit()
        self._name.setPlaceholderText("e.g. Standard small box config")
        self._desc = QLineEdit()
        self._exp_x = QSpinBox(); self._exp_x.setRange(0,9999)
        self._exp_x.setValue(sol.y_count)   # num x-dividers = y_count rows
        self._exp_y = QSpinBox(); self._exp_y.setRange(0,9999)
        self._exp_y.setValue(sol.x_count)   # num y-dividers = x_count cols
        self._exp_p = QSpinBox(); self._exp_p.setRange(0,9999)
        # Fix (lid rule): sol.pad_count already accounts for "no bottom pad
        # when the box has a lid" — was previously hard-coded sol.layers+1
        # regardless of lid.
        self._exp_p.setValue(sol.pad_count)

        form.addRow("Name:", self._name)
        form.addRow("Description:", self._desc)
        form.addRow("Expected X dividers:", self._exp_x)
        form.addRow("Expected Y dividers:", self._exp_y)
        form.addRow("Expected pads:", self._exp_p)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _save(self):
        name = self._name.text().strip()
        if not name:
            return
        sol = self.sol
        session = get_session()
        ps = PackagingSet(
            name=name,
            description=self._desc.text().strip() or None,
            box_code=sol.box.item_code,
            box_revision=sol.box_revision,
            divider_x_code=sol.div_x.item_code,
            divider_x_revision=sol.div_x_revision,
            divider_y_code=sol.div_y.item_code,
            divider_y_revision=sol.div_y_revision,
            layer_pad_code=sol.layer_pad.item_code if sol.layer_pad else None,
            layer_pad_revision=sol.layer_pad_revision,
            orientation=sol.orientation_label,
            x_multiplier=sol.x_multiplier,
            y_multiplier=sol.y_multiplier,
            total_units=sol.total_units,
            vertical_layers=sol.layers,
            expected_x_dividers=self._exp_x.value() or None,
            expected_y_dividers=self._exp_y.value() or None,
            expected_pads=self._exp_p.value() or None,
        )
        session.add(ps)
        if not safe_commit(session, self):
            return
        self.accept()