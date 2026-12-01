from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QDoubleSpinBox, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QWidget
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from app.database.db import get_session, safe_commit
from app.models.models import PackagingRule

RULE_LABELS = {
    "max_weight": "Max Weight (g)",
    "max_pcs":    "Max Units",
    "min_pcs":    "Min Units",
}


def _minmax_conflict(rules) -> str | None:
    """Message if the active min_pcs/max_pcs rules in `rules` can never both
    be satisfied (highest min > lowest max), else None."""
    mins = [r.threshold for r in rules if r.active and r.rule_type == "min_pcs"]
    maxs = [r.threshold for r in rules if r.active and r.rule_type == "max_pcs"]
    if mins and maxs and max(mins) > min(maxs):
        return (f"Min units ({max(mins):g}) would be greater than max units "
                f"({min(maxs):g}) — no solution could ever pass. "
                "Deactivate or delete the conflicting rule first.")
    return None


class RulesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Packaging Rules")
        self.setMinimumWidth(500)
        self._build_ui()
        self._load_rules()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # ── Add rule row ──────────────────────────────────────────────────
        add_row = QHBoxLayout()
        add_row.addWidget(QLabel("Rule:"))

        self._type_combo = QComboBox()
        for key, label in RULE_LABELS.items():
            self._type_combo.addItem(label, key)
        add_row.addWidget(self._type_combo)

        add_row.addWidget(QLabel("Threshold:"))
        self._threshold_spin = QDoubleSpinBox()
        self._threshold_spin.setRange(0, 1_000_000)
        self._threshold_spin.setDecimals(1)
        self._threshold_spin.setSingleStep(1)
        add_row.addWidget(self._threshold_spin)

        add_btn = QPushButton("Add Rule")
        add_btn.clicked.connect(self._add_rule)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        # ── Rules table ───────────────────────────────────────────────────
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Rule", "Threshold", "Active", "Delete"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self._table)

        # ── Close ─────────────────────────────────────────────────────────
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

    def _load_rules(self):
        self._table.setRowCount(0)
        session = get_session()
        rules = session.query(PackagingRule).all()
        for rule in rules:
            self._add_table_row(rule)
        session.close()

    def _add_table_row(self, rule: PackagingRule):
        row = self._table.rowCount()
        self._table.insertRow(row)

        label = RULE_LABELS.get(rule.rule_type, rule.rule_type)
        self._table.setItem(row, 0, QTableWidgetItem(label))

        unit = "g" if rule.rule_type == "max_weight" else "pcs"
        self._table.setItem(row, 1, QTableWidgetItem(f"{rule.threshold:.1f} {unit}"))

        # Active toggle
        active_btn = QPushButton("✓ Active" if rule.active else "✗ Inactive")
        active_btn.setStyleSheet(
            "background:#007858;color:white;" if rule.active
            else "background:#8a9a9c;color:white;")
        active_btn.clicked.connect(lambda _, rid=rule.rule_id: self._toggle_rule(rid))
        self._table.setCellWidget(row, 2, active_btn)

        # Delete button
        del_btn = QPushButton("Delete")
        del_btn.setStyleSheet("background:#e74c3c;color:white;")
        del_btn.clicked.connect(lambda _, rid=rule.rule_id: self._delete_rule(rid))
        self._table.setCellWidget(row, 3, del_btn)

    def _add_rule(self):
        rule_type = self._type_combo.currentData()
        threshold = self._threshold_spin.value()

        # A zero threshold is never meaningful: max_* = 0 rejects every
        # solution, min_pcs = 0 does nothing.
        if threshold <= 0:
            QMessageBox.warning(self, "Invalid rule",
                                "Threshold must be greater than 0.")
            return

        # Reject a min/max pair that no solution could ever satisfy.
        session = get_session()
        new_rule = PackagingRule(rule_type=rule_type, threshold=threshold, active=True)
        problem = _minmax_conflict(
            session.query(PackagingRule).filter_by(active=True).all() + [new_rule])
        if problem:
            session.close()
            QMessageBox.warning(self, "Conflicting rules", problem)
            return

        session.add(new_rule)
        if not safe_commit(session, self):
            return
        self._load_rules()

    def _toggle_rule(self, rule_id: int):
        session = get_session()
        rule = session.get(PackagingRule, rule_id)
        if rule:
            if not rule.active:   # about to be switched ON — check for conflicts
                others = session.query(PackagingRule).filter_by(active=True).all()
                rule.active = True
                problem = _minmax_conflict(others + [rule])
                rule.active = False
                if problem:
                    session.close()
                    QMessageBox.warning(self, "Conflicting rules", problem)
                    return
            rule.active = not rule.active
            if not safe_commit(session, self):
                return
        else:
            session.close()
        self._load_rules()

    def _delete_rule(self, rule_id: int):
        reply = QMessageBox.question(
            self, "Delete Rule", "Delete this rule?",
            QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            session = get_session()
            rule = session.get(PackagingRule, rule_id)
            if rule:
                session.delete(rule)
                if not safe_commit(session, self):
                    return
            else:
                session.close()
            self._load_rules()