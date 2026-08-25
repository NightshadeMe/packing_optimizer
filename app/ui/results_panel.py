from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QFrame, QSizePolicy
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont

from app.engine.optimizer import Solution

# ── Card colours ─────────────────────────────────────────────────────────────
_UNSEL  = "background:#ffffff;border:1px solid #bdc3c7;border-radius:6px;"
_SEL    = "background:#eaf4ff;border:2px solid #2471a3;border-radius:6px;"
_HOVER  = "SolutionCard:hover{border:1px solid #2980b9;}"

# All text inside cards must use explicit dark colours — never inherit from
# a light-blue selected background which makes default text invisible.
_TEXT       = "color:#1a252f;"           # near-black for body text
_TEXT_MUTED = "color:#555555;"           # secondary text
_UNITS      = "color:#1a5276;font-weight:bold;"
_COST       = "color:#6c3483;font-weight:bold;"
_SCORE      = "color:#555555;font-size:9px;"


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
        rank_lbl.setStyleSheet("color:#1a252f;")
        header.addWidget(rank_lbl)

        if sol.from_set:
            badge = QLabel("  ★ Saved Set  ")
            badge.setStyleSheet(
                "background:#1e8449;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(badge)

        if sol.unit_match == "exact":
            m_badge = QLabel("  ✓ Exact Match  ")
            m_badge.setStyleSheet(
                "background:#1a5276;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)
        elif sol.unit_match == "round_down":
            m_badge = QLabel("  ▼ Round Down  ")
            m_badge.setStyleSheet(
                "background:#784212;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)
        elif sol.unit_match == "round_up":
            m_badge = QLabel("  ▲ Round Up  ")
            m_badge.setStyleSheet(
                "background:#1d6a39;color:#ffffff;border-radius:4px;"
                "padding:1px 5px;font-size:9px;font-weight:bold;")
            header.addWidget(m_badge)

        header.addStretch()
        score = QLabel(f"Score: {sol.score:.3f}")
        score.setStyleSheet(_SCORE)
        header.addWidget(score)
        layout.addLayout(header)

        # ── Details ───────────────────────────────────────────────────────
        layout.addWidget(self._lbl(
            f"<b>Box:</b> {sol.box.item_code} "
            f"<span style='color:#555'>({sol.box.length:.0f}×"
            f"{sol.box.width:.0f}×{sol.box.height:.0f} mm)</span>"))

        layout.addWidget(self._lbl(
            f"<b>Div X:</b> {sol.div_x.item_code} &nbsp;&nbsp; "
            f"<b>Div Y:</b> {sol.div_y.item_code}"))

        pad_text = (
            f"{sol.layer_pad.item_code} ({sol.layer_pad.thickness:.0f} mm) "
            f"× {sol.layers + 1}"
            if sol.layer_pad else "None"
        )
        layout.addWidget(self._lbl(
            f"<b>Layer Pad:</b> {pad_text}"))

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
        metrics.addWidget(self._lbl(
            f"Cost/unit: €{sol.cost_per_unit:.4f}", _COST))
        layout.addLayout(metrics)

        if sol.set_name:
            layout.addWidget(self._lbl(
                f"<i>Set: {sol.set_name}</i>", _TEXT_MUTED))

    def _apply_style(self, selected: bool):
        base = _SEL if selected else _UNSEL
        # Always force text colour on children so it survives background change
        self.setStyleSheet(f"SolutionCard{{{base}}}" +
                           (f"SolutionCard{{{_HOVER}}}" if not selected else ""))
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
        title.setStyleSheet("color:#1a252f;")
        self._layout.addWidget(title)

        self._empty_lbl = QLabel("Run optimizer to see results.")
        self._empty_lbl.setStyleSheet("color:#7f8c8d;font-style:italic;")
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