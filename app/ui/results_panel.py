from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QFrame, QSizePolicy, QComboBox
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont

from app.engine.optimizer import Solution

# ── Card colours ─────────────────────────────────────────────────────────────
_UNSEL  = "background:#ffffff;border:1px solid #cbd8d6;border-radius:6px;"
_SEL    = "background:#e3f2ed;border:2px solid #00a070;border-radius:6px;"
_HOVER  = "SolutionCard:hover{border:1px solid #007858;}"  # top-level rule, NOT nested in another

# All text inside cards must use explicit dark colours — never inherit from
# a light-blue selected background which makes default text invisible.
_TEXT       = "color:#00343a;"           # GPV dark blue for body text
_TEXT_MUTED = "color:#587a7e;"           # secondary text
_UNITS      = "color:#007858;font-weight:bold;"     # GPV dark green
_COST       = "color:#00343a;font-weight:bold;"
_SCORE      = "color:#587a7e;font-size:9px;"


class SolutionCard(QFrame):
    clicked = Signal(object)

    def __init__(self, sol: Solution, rank: int, parent=None):
        super().__init__(parent)
        self.sol = sol
        self._build(sol, rank)
        self.setCursor(Qt.PointingHandCursor)
        self._apply_style(selected=False)

    def _lbl(self, html: str, style: str = _TEXT) -> QLabel:
        """Create a label with explicit text colour."""
        w = QLabel(html)
        w.setStyleSheet(style)
        w.setWordWrap(False)
        return w

    def _build(self, sol: Solution, rank: int):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(3)

        # ── Header ────────────────────────────────────────────────────────
        header = QHBoxLayout()

        rank_lbl = QLabel(f"#{rank}")
        rank_lbl.setFont(QFont("Segoe UI", 11, QFont.Bold))
        rank_lbl.setStyleSheet("color:#00343a;")
        header.addWidget(rank_lbl)

        self._esd_badge = QLabel("  ⚡ Box not ESD-rated (dividers/pad are)  ")
        self._esd_badge.setToolTip(
            "The dividers (and layer pad, if used) are ESD-rated, so this is "
            "still a valid ESD match — the box's own ESD rating doesn't "
            "matter, since the box itself doesn't touch the product.")
        self._esd_badge.setStyleSheet(
            "background:#587a7e;color:#ffffff;border-radius:4px;"
            "padding:1px 5px;font-size:9px;font-weight:bold;")
        header.addWidget(self._esd_badge)

        if sol.unit_match == "exact":
            m_badge = QLabel("  ✓ Exact Match  ")
            m_badge.setStyleSheet(
                "background:#007858;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)
        elif sol.unit_match == "round_down":
            m_badge = QLabel("  ▼ Round Down  ")
            m_badge.setStyleSheet(
                "background:#00343a;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)
        elif sol.unit_match == "round_up":
            m_badge = QLabel("  ▲ Round Up  ")
            m_badge.setStyleSheet(
                "background:#00a070;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)

        header.addStretch()
        self._score_lbl = QLabel()
        self._score_lbl.setStyleSheet(_SCORE)
        header.addWidget(self._score_lbl)
        layout.addLayout(header)

        # ── Details ───────────────────────────────────────────────────────
        layout.addWidget(self._lbl(
            f"<b>Box:</b> {sol.box.item_code} "
            f"<span style='color:#555'>({sol.box.length:.0f}×"
            f"{sol.box.width:.0f}×{sol.box.height:.0f} mm)</span>"))

        layout.addWidget(self._lbl(
            f"<b>Div X:</b> {sol.div_x.item_code} &nbsp;&nbsp; "
            f"<b>Div Y:</b> {sol.div_y.item_code}"))

        # Layer pad: a drop-down when the layout has pad alternatives (best
        # first), a plain label otherwise.
        self._pad_combo = None
        self._pad_lbl = None
        if len(sol.pad_options) > 1:
            pad_row = QHBoxLayout()
            pad_row.addWidget(self._lbl("<b>Layer Pad:</b>"))
            self._pad_combo = QComboBox()
            self._pad_combo.setStyleSheet(_TEXT)
            self._pad_combo.setToolTip(
                "Best pad for this layout first, then the alternatives. "
                "Picking one updates the cost, drawings and PDF export.")
            for i, opt in enumerate(sol.pad_options):
                self._pad_combo.addItem(self._option_text(opt, i), opt)
            self._pad_combo.currentIndexChanged.connect(self._on_pad_picked)
            pad_row.addWidget(self._pad_combo, 1)
            layout.addLayout(pad_row)
        else:
            self._pad_lbl = self._lbl("")
            layout.addWidget(self._pad_lbl)

        layout.addWidget(self._lbl(
            f"<b>Orientation:</b> {sol.orientation_label} mm"))

        layout.addWidget(self._lbl(
            f"<b>Grid:</b> {sol.x_count} × {sol.y_count} × "
            f"{sol.layers} layer(s)"))

        # ── Key metrics ───────────────────────────────────────────────────
        metrics = QHBoxLayout()
        metrics.addWidget(self._lbl(
            f"Max units: {sol.total_units}", _UNITS))
        metrics.addStretch()
        self._cost_lbl = self._lbl("", _COST)
        metrics.addWidget(self._cost_lbl)
        layout.addLayout(metrics)

        self._refresh(sol)

    # ── pad variants ──────────────────────────────────────────────────────

    @staticmethod
    def _pad_text(sol: Solution) -> str:
        if not sol.layer_pad:
            return "None"
        return (f"{sol.layer_pad.item_code} "
                f"({sol.layer_pad.thickness:.0f} mm) × {sol.pad_count}")

    def _option_text(self, opt: Solution, index: int) -> str:
        name = (f"{opt.layer_pad.item_code} ({opt.layer_pad.thickness:.0f} mm)"
                if opt.layer_pad else "No pad")
        star = "★ " if index == 0 else "    "
        return f"{star}{name} — €{opt.cost_per_unit:.4f}/unit"

    def _refresh(self, sol: Solution):
        """Update everything that depends on which pad variant is shown."""
        self._score_lbl.setText(f"Score: {sol.score:.3f}")
        self._cost_lbl.setText(f"Cost/unit: €{sol.cost_per_unit:.4f}")
        self._esd_badge.setVisible(sol.esd_internals_rated and not sol.box.is_esd)
        if self._pad_lbl is not None:
            self._pad_lbl.setText(f"<b>Layer Pad:</b> {self._pad_text(sol)}")

    def _on_pad_picked(self, index: int):
        sol = self._pad_combo.itemData(index)
        if sol is None:
            return
        self.sol = sol
        self._refresh(sol)
        self.clicked.emit(sol)      # selecting a pad also selects this card

    def _apply_style(self, selected: bool):
        base = _SEL if selected else _UNSEL
        # Always force text colour on children so it survives background change
        self.setStyleSheet(f"SolutionCard{{{base}}}" +
                           (_HOVER if not selected else ""))
        # Re-apply explicit colour to every child label
        for lbl in self.findChildren(QLabel):
            existing = lbl.styleSheet()
            if "color:" not in existing:
                lbl.setStyleSheet(_TEXT)

    def mousePressEvent(self, event):
        self.clicked.emit(self.sol)

    def set_selected(self, selected: bool):
        self._apply_style(selected)


class ResultsPanel(QWidget):
    solution_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cards: list[SolutionCard] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)

        title = QLabel("Top Solutions")
        title.setFont(QFont("Segoe UI", 9, QFont.Bold))
        title.setStyleSheet("color:#007858;font-weight:bold;")
        self._layout.addWidget(title)

        self._empty_lbl = QLabel("Run optimizer to see results.")
        self._empty_lbl.setStyleSheet("color:#587a7e;font-style:italic;")
        self._layout.addWidget(self._empty_lbl)
        self._layout.addStretch()

    def update_results(self, solutions: list[Solution]):
        # Clear old cards
        for card in self._cards:
            self._layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()

        # Remove trailing stretch
        item = self._layout.itemAt(self._layout.count() - 1)
        if item and item.spacerItem():
            self._layout.removeItem(item)

        if not solutions:
            self._empty_lbl.setText("No valid solutions found.")
            self._empty_lbl.show()
            self._layout.addStretch()
            return

        self._empty_lbl.hide()

        for i, sol in enumerate(solutions):
            card = SolutionCard(sol, rank=i + 1)
            card.clicked.connect(self._on_card_clicked)
            self._cards.append(card)
            self._layout.addWidget(card)

        self._layout.addStretch()

        # Auto-select and draw first result
        if self._cards:
            self._on_card_clicked(solutions[0])

    def _on_card_clicked(self, sol: Solution):
        for card in self._cards:
            card.set_selected(card.sol is sol)
        self.solution_selected.emit(sol)