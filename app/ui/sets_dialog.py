"""
Sets Manager
============
- View all saved sets
- Add set manually (pick box + div_x + div_y + optional pad)
- Edit: name, description, expected quantities, layer pad
- Delete (hard delete — sets don't gate material deletion)
- Revision-outdated badge when a newer active revision exists
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QComboBox, QSpinBox,
    QDialogButtonBox, QWidget
)
from PySide6.QtCore import Qt

from app.database.db import get_session
from app.models.models import Box, Divider, LayerPad, PackagingSet
from app.engine.optimizer import Solution


# ── helpers ───────────────────────────────────────────────────────────────────

def _item(text: str) -> QTableWidgetItem:
    i = QTableWidgetItem(str(text))
    i.setFlags(i.flags() & ~Qt.ItemIsEditable)
    return i


def _latest_revision(session, model, item_code: str) -> str | None:
    """Return revision of newest active record for item_code, or None."""
    rows = (session.query(model)
            .filter_by(item_code=item_code, active=True)
            .all())
    if not rows:
        return None
    return sorted(rows, key=lambda r: r.revision)[-1].revision


def _is_outdated(session, ps: PackagingSet) -> bool:
    """True if any material in the set has a newer active revision."""
    latest_box = _latest_revision(session, Box, ps.box_code)
    latest_dx  = _latest_revision(session, Divider, ps.divider_x_code)
    latest_dy  = _latest_revision(session, Divider, ps.divider_y_code)
    outdated = False
    if latest_box and latest_box != ps.box_revision:
        outdated = True
    if latest_dx and latest_dx != ps.divider_x_revision:
        outdated = True
    if latest_dy and latest_dy != ps.divider_y_revision:
        outdated = True
    if ps.layer_pad_code and ps.layer_pad_revision:
        latest_pad = _latest_revision(session, LayerPad, ps.layer_pad_code)
        if latest_pad and latest_pad != ps.layer_pad_revision:
            outdated = True
    return outdated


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
            outdated = _is_outdated(session, s)
            self._add_row(s, outdated)
        session.close()

    def _add_row(self, s: PackagingSet, outdated: bool):
        row = self._table.rowCount()
        self._table.insertRow(row)
        status = "⚠ Outdated" if outdated else "✓ Current"
        for col, val in enumerate([
            s.name, s.box_code, s.box_revision,
            s.divider_x_code, s.divider_y_code,
            s.layer_pad_code or "—",
            str(s.total_units or "—"), str(s.vertical_layers or "—"),
            str(s.expected_x_dividers or "—"),
            str(s.expected_y_dividers or "—"),
            str(s.expected_pads or "—"),
            status,
        ]):
            item = _item(val)
            if outdated and col == 11:
                item.setForeground(Qt.darkYellow)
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
            session.commit()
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
            ps.name        = self._name.text().strip()
            ps.description = self._desc.text().strip() or None
            ps.layer_pad_code     = pad_code
            ps.layer_pad_revision = pad_rev

        ps.vertical_layers     = self._layers.value() or None
        ps.total_units         = self._units.value() or None
        ps.expected_x_dividers = self._exp_x.value() or None
        ps.expected_y_dividers = self._exp_y.value() or None
        ps.expected_pads       = self._exp_p.value() or None
        session.commit()
        session.close()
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

        self._name = QLineEdit()
        self._name.setPlaceholderText("e.g. Standard small box config")
        self._desc = QLineEdit()
        self._exp_x = QSpinBox(); self._exp_x.setRange(0,9999)
        self._exp_x.setValue(sol.y_count)   # num x-dividers = y_count rows
        self._exp_y = QSpinBox(); self._exp_y.setRange(0,9999)
        self._exp_y.setValue(sol.x_count)   # num y-dividers = x_count cols
        self._exp_p = QSpinBox(); self._exp_p.setRange(0,9999)
        self._exp_p.setValue(sol.layers + 1)  # one pad per layer + top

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
        session.commit()
        session.close()
        self.accept()