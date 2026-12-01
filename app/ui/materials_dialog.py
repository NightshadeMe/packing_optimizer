"""
Materials Manager
=================
Four tabs: Boxes | Dividers | Layer Pads | Lids
Add / Edit / Deactivate (marks active=False — records are never hard-deleted,
so history and revisions stay intact) per material type.
"""

from PySide6.QtWidgets import (
    QDialog, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QPushButton,
    QLabel, QLineEdit, QDoubleSpinBox, QCheckBox, QComboBox,
    QFormLayout, QMessageBox, QDialogButtonBox, QSizePolicy
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from app.database.db import get_session, safe_commit
from app.models.models import Box, BoxLid, Divider, LayerPad
from app.engine.material_validation import validate_box, validate_divider, validate_layer_pad


# ── Helpers ───────────────────────────────────────────────────────────────────

def _item(text: str) -> QTableWidgetItem:
    i = QTableWidgetItem(str(text))
    i.setFlags(i.flags() & ~Qt.ItemIsEditable)
    return i


def _boxes_using_lid(session, lid_code: str) -> list[str]:
    """Active boxes still pointing at this lid (for the deactivate warning)."""
    return [f"{b.item_code} {b.revision}" for b in
            session.query(Box).filter_by(lid_code=lid_code, active=True).all()]


def _blank_code_warning(parent, what: str, code: str, rev: str | None = "x") -> bool:
    """True (and a warning shown) if the item code (or revision, when the
    material has one) is empty. Pass rev=None for materials without revisions."""
    if code.strip() and (rev is None or rev.strip()):
        return False
    what_empty = "item code" if rev is None else "item code and revision"
    QMessageBox.warning(parent, "Save failed", f"{what} {what_empty} can't be empty.")
    return True


# ── Generic row action buttons ────────────────────────────────────────────────

def _make_btn(label: str, color: str, slot) -> QPushButton:
    btn = QPushButton(label)
    btn.setStyleSheet(f"background:{color};color:white;padding:2px 6px;border-radius:3px;")
    btn.clicked.connect(slot)
    return btn


def _block_if_invalid(parent, problems: list[str], what: str) -> bool:
    """
    Show a warning and return True (caller should abort the save) if
    `problems` is non-empty. Centralized so every material tab reports
    validation failures the same way.
    """
    if not problems:
        return False
    QMessageBox.warning(
        parent, "Invalid geometry",
        f"Can't save this {what} — problem(s) found:\n\n"
        + "\n".join(f"• {p}" for p in problems))
    return True


# ── Box tab ───────────────────────────────────────────────────────────────────

class BoxTab(QWidget):
    COLS = ["Item Code", "Description", "Rev", "L", "W", "H", "Cost €", "Weight g",
            "Supplier", "ESD", "Lid", "Active", "Edit", "Delete"]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        add_btn = QPushButton("+ Add Box")
        add_btn.clicked.connect(self._add)
        layout.addWidget(add_btn, alignment=Qt.AlignLeft)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.setColumnWidth(0, 90)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self):
        self._table.setRowCount(0)
        session = get_session()
        rows = session.query(Box).order_by(Box.item_code, Box.revision).all()
        for r in rows:
            self._add_row(r)
        session.close()

    def _add_row(self, b: Box):
        row = self._table.rowCount()
        self._table.insertRow(row)
        lid_code = b.lid_code or "—"
        for col, val in enumerate([
            b.item_code, b.description or "—", b.revision,
            f"{b.length:.0f}", f"{b.width:.0f}", f"{b.height:.0f}",
            f"{b.material_cost:.2f}", f"{b.material_weight:.0f}",
            b.supplier or "—", "✓" if b.is_esd else "✗",
            lid_code, "✓" if b.active else "✗"
        ]):
            self._table.setItem(row, col, _item(val))

        key = (b.item_code, b.revision)
        self._table.setCellWidget(row, 12,
            _make_btn("Edit", "#007858", lambda _, k=key: self._edit(k)))
        self._table.setCellWidget(row, 13,
            _make_btn("Del",  "#c0392b", lambda _, k=key: self._delete(k)))

    def _add(self):
        dlg = BoxEditDialog(None, parent=self)
        if dlg.exec():
            self.refresh()

    def _edit(self, key):
        session = get_session()
        b = session.get(Box, key)
        session.close()
        if b:
            dlg = BoxEditDialog(b, parent=self)
            if dlg.exec():
                self.refresh()

    def _delete(self, key):
        session = get_session()
        b = session.get(Box, key)
        session.close()
        if not b:
            return
        msg = (f"Mark box {key[0]} Rev {key[1]} as inactive?\n"
               "It is kept in the database and can be re-activated via Edit.")
        if QMessageBox.question(self, "Deactivate Box", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = get_session()
        b = session.get(Box, key)
        if b:
            b.active = False
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self.refresh()


class BoxEditDialog(QDialog):
    def __init__(self, box: Box | None, parent=None):
        super().__init__(parent)
        self._box = box
        self.setWindowTitle("Add Box" if box is None else "Edit Box")
        self.setMinimumWidth(380)
        self._build()

    def _build(self):
        form = QFormLayout(self)
        b = self._box

        self._code  = QLineEdit(b.item_code if b else "")
        self._rev   = QLineEdit(b.revision  if b else "REV-A")
        self._cost  = QDoubleSpinBox(); self._cost.setRange(0,99999); self._cost.setDecimals(2)
        self._cost.setValue(b.material_cost if b else 0)
        self._wt    = QDoubleSpinBox(); self._wt.setRange(0,99999); self._wt.setDecimals(0)
        self._wt.setValue(b.material_weight if b else 0)
        self._supp  = QLineEdit(b.supplier or "" if b else "")
        self._esd   = QCheckBox(); self._esd.setChecked(b.is_esd if b else False)
        self._active= QCheckBox(); self._active.setChecked(b.active if b else True)
        self._desc  = QLineEdit(b.description or "" if b else "")

        # Lid dropdown
        self._lid_combo = QComboBox()
        self._lid_combo.addItem("None", None)
        session = get_session()
        for lid in session.query(BoxLid).filter_by(active=True).all():
            self._lid_combo.addItem(f"{lid.item_code} — {lid.description or ''}", lid.item_code)
        session.close()
        if b and b.lid_code:
            idx = self._lid_combo.findData(b.lid_code)
            if idx < 0:
                # The box's lid has been deactivated, so it isn't in the list
                # above. Without this entry the combo falls back to "None" and
                # saving ANY edit would silently wipe the box's lid reference.
                self._lid_combo.addItem(f"{b.lid_code} — (inactive)", b.lid_code)
                idx = self._lid_combo.findData(b.lid_code)
            self._lid_combo.setCurrentIndex(idx)

        # Dimensions — readonly if editing
        self._l = QDoubleSpinBox(); self._l.setRange(1,9999); self._l.setDecimals(1)
        self._w = QDoubleSpinBox(); self._w.setRange(1,9999); self._w.setDecimals(1)
        self._h = QDoubleSpinBox(); self._h.setRange(1,9999); self._h.setDecimals(1)
        if b:
            self._l.setValue(b.length); self._l.setEnabled(False)
            self._w.setValue(b.width);  self._w.setEnabled(False)
            self._h.setValue(b.height); self._h.setEnabled(False)
            self._code.setEnabled(False)
            self._rev.setEnabled(False)

        form.addRow("Item Code:", self._code)
        form.addRow("Revision:",  self._rev)
        form.addRow("Length mm:", self._l)
        form.addRow("Width mm:",  self._w)
        form.addRow("Height mm:", self._h)
        form.addRow("Cost €:",    self._cost)
        form.addRow("Weight g:",  self._wt)
        form.addRow("Supplier:",  self._supp)
        form.addRow("ESD:",       self._esd)
        form.addRow("Lid:",       self._lid_combo)
        form.addRow("Active:",    self._active)
        form.addRow("Desc:",      self._desc)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _save(self):
        session = get_session()
        b = self._box
        is_new = b is None
        if is_new:
            code = self._code.text().strip()
            rev  = self._rev.text().strip()
            if _blank_code_warning(self, "Box", code, rev):
                session.close()
                return
            if session.get(Box, (code, rev)) is not None:
                session.close()
                QMessageBox.warning(self, "Save failed",
                    f"Box {code} Rev {rev} already exists.")
                return
            b = Box(item_code=code, revision=rev,
                    length=self._l.value(), width=self._w.value(),
                    height=self._h.value())
            session.add(b)
        else:
            b = session.get(Box, (b.item_code, b.revision))

        b.material_cost   = self._cost.value()
        b.material_weight = self._wt.value()
        b.supplier        = self._supp.text().strip() or None
        b.is_esd          = self._esd.isChecked()
        b.active          = self._active.isChecked()
        b.description     = self._desc.text().strip() or None
        b.lid_code        = self._lid_combo.currentData()

        if _block_if_invalid(self, validate_box(b), "box"):
            session.close()
            return
        if not safe_commit(session, self):
            return
        self.accept()


# ── Divider tab ───────────────────────────────────────────────────────────────

class DividerTab(QWidget):
    COLS = ["Code", "Description", "Rev", "Axis", "Len", "Step", "End", "SlotW",
            "TotH", "SlotD", "BaseH", "Cost €", "ESD", "Active", "Edit", "Del"]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        add_btn = QPushButton("+ Add Divider")
        add_btn.clicked.connect(self._add)
        layout.addWidget(add_btn, alignment=Qt.AlignLeft)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.setColumnWidth(0, 90)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self):
        self._table.setRowCount(0)
        session = get_session()
        rows = session.query(Divider).order_by(Divider.item_code, Divider.revision).all()
        for r in rows:
            self._add_row(r)
        session.close()

    def _add_row(self, d: Divider):
        row = self._table.rowCount()
        self._table.insertRow(row)
        for col, val in enumerate([
            d.item_code, d.description or "—", d.revision, d.axis,
            f"{d.length:.0f}", f"{d.step_interval:.0f}", f"{d.end_step_length:.1f}",
            f"{d.slot_width:.0f}", f"{d.total_height:.0f}", f"{d.slot_depth:.0f}",
            f"{d.base_height:.0f}", f"{d.material_cost:.2f}",
            "✓" if d.is_esd else "✗", "✓" if d.active else "✗"
        ]):
            self._table.setItem(row, col, _item(val))

        key = (d.item_code, d.revision)
        self._table.setCellWidget(row, 14,
            _make_btn("Edit", "#007858", lambda _, k=key: self._edit(k)))
        self._table.setCellWidget(row, 15,
            _make_btn("Del",  "#c0392b", lambda _, k=key: self._delete(k)))

    def _add(self):
        dlg = DividerEditDialog(None, parent=self)
        if dlg.exec():
            self.refresh()

    def _edit(self, key):
        session = get_session()
        d = session.get(Divider, key)
        session.close()
        if d:
            dlg = DividerEditDialog(d, parent=self)
            if dlg.exec():
                self.refresh()

    def _delete(self, key):
        msg = (f"Mark divider {key[0]} Rev {key[1]} as inactive?\n"
               "It is kept in the database and can be re-activated via Edit.")
        if QMessageBox.question(self, "Deactivate Divider", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = get_session()
        d = session.get(Divider, key)
        if d:
            d.active = False
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self.refresh()


class DividerEditDialog(QDialog):
    def __init__(self, div: Divider | None, parent=None):
        super().__init__(parent)
        self._div = div
        self.setWindowTitle("Add Divider" if div is None else "Edit Divider")
        self.setMinimumWidth(380)
        self._build()

    def _build(self):
        form = QFormLayout(self)
        d = self._div

        def spin(lo=0, hi=9999, dec=1, val=0):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(dec)
            s.setValue(val); return s

        self._code  = QLineEdit(d.item_code if d else "")
        self._rev   = QLineEdit(d.revision  if d else "REV-A")
        self._axis  = QComboBox()
        self._axis.addItems(["X", "Y"])
        if d:
            self._axis.setCurrentText(d.axis)

        self._len   = spin(val=d.length            if d else 260)
        self._step  = spin(val=d.step_interval     if d else 26)
        self._end   = spin(val=d.end_step_length   if d else 17.5)
        self._slot  = spin(val=d.slot_width        if d else 3)
        self._toth  = spin(val=d.total_height      if d else 102)
        self._slotd = spin(val=d.slot_depth        if d else 56)
        self._baseh = spin(val=d.base_height       if d else 46)
        self._cost  = spin(dec=2, val=d.material_cost   if d else 0)
        self._wt    = spin(dec=0, val=d.material_weight if d else 0)
        self._esd   = QCheckBox(); self._esd.setChecked(d.is_esd if d else False)
        self._active= QCheckBox(); self._active.setChecked(d.active if d else True)
        self._desc  = QLineEdit(d.description or "" if d else "")

        if d:
            self._code.setEnabled(False)
            self._rev.setEnabled(False)
            for w in (self._len, self._step, self._end, self._slot,
                      self._toth, self._slotd, self._baseh, self._axis):
                w.setEnabled(False)

        for label, widget in [
            ("Item Code:", self._code), ("Revision:", self._rev),
            ("Axis:", self._axis), ("Length mm:", self._len),
            ("Step mm:", self._step), ("End step:", self._end),
            ("Slot width:", self._slot), ("Total height:", self._toth),
            ("Slot depth:", self._slotd), ("Base height:", self._baseh),
            ("Cost €:", self._cost), ("Weight g:", self._wt),
            ("ESD:", self._esd), ("Active:", self._active), ("Desc:", self._desc)
        ]:
            form.addRow(label, widget)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _save(self):
        session = get_session()
        d = self._div
        is_new = d is None
        if is_new:
            code = self._code.text().strip()
            rev  = self._rev.text().strip()
            if _blank_code_warning(self, "Divider", code, rev):
                session.close()
                return
            if session.get(Divider, (code, rev)) is not None:
                session.close()
                QMessageBox.warning(self, "Save failed",
                    f"Divider {code} Rev {rev} already exists.")
                return
            d = Divider(
                item_code=code,
                revision=rev,
                axis=self._axis.currentText(),
                length=self._len.value(),
                step_interval=self._step.value(),
                end_step_length=self._end.value(),
                slot_width=self._slot.value(),
                total_height=self._toth.value(),
                slot_depth=self._slotd.value(),
                base_height=self._baseh.value(),
                slot_direction="top" if self._axis.currentText() == "X" else "bottom",
            )
            session.add(d)
        else:
            d = session.get(Divider, (d.item_code, d.revision))

        d.material_cost   = self._cost.value()
        d.material_weight = self._wt.value()
        d.is_esd          = self._esd.isChecked()
        d.active          = self._active.isChecked()
        d.description     = self._desc.text().strip() or None

        if _block_if_invalid(self, validate_divider(d), "divider"):
            session.close()
            return
        if not safe_commit(session, self):
            return
        self.accept()


# ── Layer Pad tab ─────────────────────────────────────────────────────────────

class LayerPadTab(QWidget):
    # Length/Width added (Fix #4 — footprint-aware pad selection needs
    # somewhere to record a pad's actual size). ESD added (second-pass fix
    # — the model already had is_esd via MaterialFlagsMixin and the
    # ESD-only run filter already checks it, but there was previously no
    # way to actually set it on a pad through the UI, which silently made
    # that filter return zero pads on every ESD-only run).
    COLS = ["Code", "Description", "Rev", "Thickness", "Length", "Width",
            "Cost €", "Weight g", "ESD", "Active", "Edit", "Del"]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        add_btn = QPushButton("+ Add Layer Pad")
        add_btn.clicked.connect(self._add)
        layout.addWidget(add_btn, alignment=Qt.AlignLeft)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.setColumnWidth(0, 90)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self):
        self._table.setRowCount(0)
        session = get_session()
        rows = session.query(LayerPad).order_by(LayerPad.item_code).all()
        for r in rows:
            self._add_row(r)
        session.close()

    def _add_row(self, p: LayerPad):
        row = self._table.rowCount()
        self._table.insertRow(row)
        length_str = f"{p.length:.0f}" if p.length is not None else "?"
        width_str  = f"{p.width:.0f}"  if p.width  is not None else "?"
        for col, val in enumerate([
            p.item_code, p.description or "—", p.revision, f"{p.thickness:.0f}mm",
            length_str, width_str,
            f"{p.material_cost:.2f}", f"{p.material_weight:.0f}",
            "✓" if p.is_esd else "✗", "✓" if p.active else "✗"
        ]):
            item = _item(val)
            if val in ("?",):
                item.setToolTip("Unknown — this pad will never be auto-selected "
                                 "by the optimizer until its size is set.")
            self._table.setItem(row, col, item)

        key = (p.item_code, p.revision)
        self._table.setCellWidget(row, 10,
            _make_btn("Edit", "#007858", lambda _, k=key: self._edit(k)))
        self._table.setCellWidget(row, 11,
            _make_btn("Del",  "#c0392b", lambda _, k=key: self._delete(k)))

    def _add(self):
        dlg = PadEditDialog(None, parent=self)
        if dlg.exec():
            self.refresh()

    def _edit(self, key):
        session = get_session()
        p = session.get(LayerPad, key)
        session.close()
        if p:
            dlg = PadEditDialog(p, parent=self)
            if dlg.exec():
                self.refresh()

    def _delete(self, key):
        msg = (f"Mark layer pad {key[0]} Rev {key[1]} as inactive?\n"
               "It is kept in the database and can be re-activated via Edit.")
        if QMessageBox.question(self, "Deactivate Layer Pad", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = get_session()
        p = session.get(LayerPad, key)
        if p:
            p.active = False
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self.refresh()


class PadEditDialog(QDialog):
    def __init__(self, pad: LayerPad | None, parent=None):
        super().__init__(parent)
        self._pad = pad
        self.setWindowTitle("Add Layer Pad" if pad is None else "Edit Layer Pad")
        self._build()

    def _build(self):
        form = QFormLayout(self)
        p = self._pad

        self._code  = QLineEdit(p.item_code if p else "")
        self._rev   = QLineEdit(p.revision  if p else "REV-A")
        self._thick = QDoubleSpinBox(); self._thick.setRange(0,99); self._thick.setDecimals(1)
        self._thick.setValue(p.thickness if p else 3)
        # Length/Width: left editable even when editing an existing pad
        # (unlike thickness) — many existing rows only got these values
        # via a best-effort text-description backfill (see database/db.py)
        # and need to be correctable without going through a whole new
        # revision.
        self._length = QDoubleSpinBox(); self._length.setRange(0,9999); self._length.setDecimals(1)
        self._length.setValue(p.length if (p and p.length is not None) else 0)
        self._width  = QDoubleSpinBox(); self._width.setRange(0,9999); self._width.setDecimals(1)
        self._width.setValue(p.width if (p and p.width is not None) else 0)
        self._cost  = QDoubleSpinBox(); self._cost.setRange(0,9999); self._cost.setDecimals(2)
        self._cost.setValue(p.material_cost if p else 0)
        self._wt    = QDoubleSpinBox(); self._wt.setRange(0,9999); self._wt.setDecimals(0)
        self._wt.setValue(p.material_weight if p else 0)
        self._esd   = QCheckBox(); self._esd.setChecked(p.is_esd if p else False)
        self._active= QCheckBox(); self._active.setChecked(p.active if p else True)
        self._desc  = QLineEdit(p.description or "" if p else "")

        if p:
            self._code.setEnabled(False)
            self._rev.setEnabled(False)
            self._thick.setEnabled(False)

        for label, widget in [
            ("Item Code:", self._code), ("Revision:", self._rev),
            ("Thickness mm:", self._thick),
            ("Length mm:", self._length), ("Width mm:", self._width),
            ("Cost €:", self._cost),
            ("Weight g:", self._wt), ("ESD:", self._esd),
            ("Active:", self._active), ("Desc:", self._desc)
        ]:
            form.addRow(label, widget)

        hint = QLabel("Length/Width of 0 means \"unknown\" — the optimizer will "
                       "never auto-select this pad until both are set.")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        form.addRow(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _save(self):
        session = get_session()
        p = self._pad
        is_new = p is None
        if is_new:
            code = self._code.text().strip()
            rev  = self._rev.text().strip()
            if _blank_code_warning(self, "Layer pad", code, rev):
                session.close()
                return
            if session.get(LayerPad, (code, rev)) is not None:
                session.close()
                QMessageBox.warning(self, "Save failed",
                    f"Layer pad {code} Rev {rev} already exists.")
                return
            p = LayerPad(item_code=code, revision=rev,
                         thickness=self._thick.value())
            session.add(p)
        else:
            p = session.get(LayerPad, (p.item_code, p.revision))

        p.length           = self._length.value() or None
        p.width             = self._width.value() or None
        p.material_cost     = self._cost.value()
        p.material_weight   = self._wt.value()
        p.is_esd             = self._esd.isChecked()
        p.active            = self._active.isChecked()
        p.description       = self._desc.text().strip() or None

        if _block_if_invalid(self, validate_layer_pad(p), "layer pad"):
            session.close()
            return
        if not safe_commit(session, self):
            return
        self.accept()


# ── Lid tab ───────────────────────────────────────────────────────────────────

class LidTab(QWidget):
    COLS = ["Item Code", "Description", "Cost €", "Active", "Edit", "Del"]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        add_btn = QPushButton("+ Add Lid")
        add_btn.clicked.connect(self._add)
        layout.addWidget(add_btn, alignment=Qt.AlignLeft)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self):
        self._table.setRowCount(0)
        session = get_session()
        rows = session.query(BoxLid).order_by(BoxLid.item_code).all()
        for r in rows:
            self._add_row(r)
        session.close()

    def _add_row(self, lid: BoxLid):
        row = self._table.rowCount()
        self._table.insertRow(row)
        for col, val in enumerate([
            lid.item_code, lid.description or "—",
            f"{lid.material_cost:.2f}", "✓" if lid.active else "✗"
        ]):
            self._table.setItem(row, col, _item(val))
        code = lid.item_code
        self._table.setCellWidget(row, 4,
            _make_btn("Edit", "#007858", lambda _, c=code: self._edit(c)))
        self._table.setCellWidget(row, 5,
            _make_btn("Del",  "#c0392b", lambda _, c=code: self._delete(c)))

    def _add(self):
        dlg = LidEditDialog(None, parent=self)
        if dlg.exec():
            self.refresh()

    def _edit(self, code):
        session = get_session()
        lid = session.get(BoxLid, code)
        session.close()
        if lid:
            dlg = LidEditDialog(lid, parent=self)
            if dlg.exec():
                self.refresh()

    def _delete(self, code):
        session = get_session()
        users = _boxes_using_lid(session, code)
        session.close()
        msg = f"Mark lid {code} as inactive?"
        if users:
            msg += ("\n\nThese active boxes use it and will be treated as "
                    "having NO lid (no lid cost, no +5 mm on pallets, an extra "
                    "bottom layer pad is counted):\n  " + ", ".join(users))
        if QMessageBox.question(self, "Deactivate Lid", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        session = get_session()
        lid = session.get(BoxLid, code)
        if lid:
            lid.active = False
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self.refresh()


class LidEditDialog(QDialog):
    def __init__(self, lid: BoxLid | None, parent=None):
        super().__init__(parent)
        self._lid = lid
        self.setWindowTitle("Add Lid" if lid is None else "Edit Lid")
        self._build()

    def _build(self):
        form = QFormLayout(self)
        l = self._lid
        self._code = QLineEdit(l.item_code if l else "")
        self._desc = QLineEdit(l.description or "" if l else "")
        self._cost = QDoubleSpinBox(); self._cost.setRange(0,9999); self._cost.setDecimals(2)
        self._cost.setValue(l.material_cost if l else 0)
        self._active = QCheckBox(); self._active.setChecked(l.active if l else True)

        if l:
            self._code.setEnabled(False)

        form.addRow("Item Code:", self._code)
        form.addRow("Description:", self._desc)
        form.addRow("Cost €:", self._cost)
        form.addRow("Active:", self._active)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _save(self):
        session = get_session()
        l = self._lid
        is_new = l is None
        if is_new:
            code = self._code.text().strip()
            if _blank_code_warning(self, "Lid", code, None):
                session.close()
                return
            if session.get(BoxLid, code) is not None:
                session.close()
                QMessageBox.warning(self, "Save failed", f"Lid {code} already exists.")
                return
            l = BoxLid(item_code=code)
            session.add(l)
        else:
            l = session.get(BoxLid, l.item_code)
        l.description  = self._desc.text().strip() or None
        l.material_cost = self._cost.value()
        l.active        = self._active.isChecked()
        if not safe_commit(session, self):
            return
        self.accept()


# ── Main dialog ───────────────────────────────────────────────────────────────

class MaterialsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Materials Manager")
        self.setMinimumSize(900, 500)
        layout = QVBoxLayout(self)

        tabs = QTabWidget()
        self._box_tab = BoxTab()
        self._div_tab = DividerTab()
        self._pad_tab = LayerPadTab()
        self._lid_tab = LidTab()
        tabs.addTab(self._box_tab, "Boxes")
        tabs.addTab(self._div_tab, "Dividers")
        tabs.addTab(self._pad_tab, "Layer Pads")
        tabs.addTab(self._lid_tab, "Lids")
        layout.addWidget(tabs)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)