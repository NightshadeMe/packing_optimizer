from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
    QGroupBox, QLabel, QCheckBox, QComboBox, QDoubleSpinBox, QSpinBox,
    QPushButton, QScrollArea, QRadioButton, QButtonGroup,
    QMessageBox, QSplitter
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from app.database.db import get_session
from app.models.models import Box, Divider, LayerPad, PackagingSet, PackagingRule
from app.engine.optimizer import run_optimizer, run_optimizer_exact_units, Solution
from app.engine.pallet import compute_pallet_stack, PalletStack
from app.graphics.views import PackagingView, draw_solution, draw_pallet_stack
from app.ui.results_panel import ResultsPanel
from app.ui.rules_dialog import RulesDialog
from app.ui.sets_dialog import ManageSetsDialog, SaveSetDialog
from app.ui.materials_dialog import MaterialsDialog


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Packaging Optimization App")
        self.resize(1500, 820)
        self._current_solution: Solution | None = None
        self._solutions: list[Solution] = []
        self._current_pallet_stack: PalletStack | None = None
        self._build_ui()
        self._populate_combos()
        self._on_mode_changed()

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setSpacing(10)
        root.setContentsMargins(10, 10, 10, 10)

        # ── Left panel ────────────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(330)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        left_widget = QWidget()
        self._left = QVBoxLayout(left_widget)
        self._left.setSpacing(8)
        self._left.setContentsMargins(6, 6, 6, 6)

        self._build_mode_group()
        self._build_filters_group()
        self._build_dimensions_group()
        self._build_material_group()
        self._build_pallet_group()
        self._build_run_button()
        self._build_results_panel()
        self._build_action_buttons()
        self._left.addStretch()

        scroll.setWidget(left_widget)
        root.addWidget(scroll)

        # ── Right panel: 2 rows of 3 views ────────────────────────────────
        # Row 1: the packaging solution (box + dividers) — top/front/side
        # Row 2: pallet stacking of that box — top/front/side
        right = QWidget()
        views_layout = QVBoxLayout(right)
        views_layout.setContentsMargins(0, 0, 0, 0)
        views_layout.setSpacing(6)

        lbl_style = "font-weight:bold;color:#2c3e50;padding:2px 4px;"

        def _labeled_row(titles):
            labels = QHBoxLayout()
            for txt in titles:
                lbl = QLabel(txt)
                lbl.setStyleSheet(lbl_style)
                lbl.setAlignment(Qt.AlignCenter)
                labels.addWidget(lbl)
            return labels

        # Row 1 — packaging solution views, side by side
        views_layout.addLayout(
            _labeled_row(("Top View (XY)", "Front View (XZ)", "Side View (YZ)")))

        row1_views = QHBoxLayout()
        row1_views.setSpacing(8)
        self._view_top   = PackagingView("Top")
        self._view_front = PackagingView("Front")
        self._view_side  = PackagingView("Side")
        for v in (self._view_top, self._view_front, self._view_side):
            v.setMinimumHeight(220)
            row1_views.addWidget(v)
        views_layout.addLayout(row1_views, stretch=1)

        # Row 2 — pallet stacking views, side by side
        views_layout.addLayout(
            _labeled_row(("Pallet Top View (XY)", "Pallet Front View (XZ)",
                         "Pallet Side View (YZ)")))

        row2_views = QHBoxLayout()
        row2_views.setSpacing(8)
        self._view_pallet_top   = PackagingView("Pallet Top")
        self._view_pallet_front = PackagingView("Pallet Front")
        self._view_pallet_side  = PackagingView("Pallet Side")
        for v in (self._view_pallet_top, self._view_pallet_front, self._view_pallet_side):
            v.setMinimumHeight(220)
            row2_views.addWidget(v)
        views_layout.addLayout(row2_views, stretch=1)

        root.addWidget(right, stretch=1)

    def _build_mode_group(self):
        grp = QGroupBox("Calculation Mode")
        outer = QVBoxLayout(grp)

        row1 = QHBoxLayout()
        self._mode_auto   = QRadioButton("Auto")
        self._mode_manual = QRadioButton("Manual")
        self._mode_exact  = QRadioButton("Exact Units")
        self._mode_auto.setChecked(True)
        bg = QButtonGroup(self)
        for btn in (self._mode_auto, self._mode_manual, self._mode_exact):
            bg.addButton(btn)
            row1.addWidget(btn)
        outer.addLayout(row1)

        # Target units row — only visible in Exact Units mode
        self._exact_row = QWidget()
        exact_layout = QHBoxLayout(self._exact_row)
        exact_layout.setContentsMargins(0, 0, 0, 0)
        exact_layout.addWidget(QLabel("Target units:"))
        self._target_units_spin = QSpinBox()
        self._target_units_spin.setRange(1, 100000)
        self._target_units_spin.setValue(50)
        exact_layout.addWidget(self._target_units_spin)
        self._exact_row.setVisible(False)
        outer.addWidget(self._exact_row)

        self._mode_auto.clicked.connect(self._on_mode_changed)
        self._mode_manual.clicked.connect(self._on_mode_changed)
        self._mode_exact.clicked.connect(self._on_mode_changed)
        self._left.addWidget(grp)

    def _build_filters_group(self):
        # Note: a "Customer" exclusivity filter previously lived here but
        # was never wired up (the combo was never populated with real
        # customers and _run_optimizer never read it) — removed rather than
        # shipping non-functional UI. exclusive_customer remains a real
        # column on Box/Divider/LayerPad for future use if this is revisited.
        grp = QGroupBox("Business Filters")
        layout = QVBoxLayout(grp)
        self._esd_check = QCheckBox("Requires ESD Packaging")
        layout.addWidget(self._esd_check)
        self._left.addWidget(grp)

    def _build_dimensions_group(self):
        grp = QGroupBox("Product Dimensions")
        layout = QGridLayout(grp)
        layout.setSpacing(4)

        fields = [
            ("Length (mm):", "_dim_l", 50),
            ("Width (mm):",  "_dim_w", 40),
            ("Height (mm):", "_dim_h", 30),
        ]
        for row, (label, attr, default) in enumerate(fields):
            layout.addWidget(QLabel(label), row, 0)
            sp = QDoubleSpinBox()
            sp.setRange(1, 9999); sp.setDecimals(1); sp.setValue(default)
            setattr(self, attr, sp)
            layout.addWidget(sp, row, 1)

        layout.addWidget(QLabel("Weight (g, opt):"), 3, 0)
        self._weight_spin = QDoubleSpinBox()
        self._weight_spin.setRange(0, 99999)
        self._weight_spin.setDecimals(1)
        self._weight_spin.setSpecialValueText("Not set")
        layout.addWidget(self._weight_spin, 3, 1)

        self._left.addWidget(grp)

    def _build_material_group(self):
        grp = QGroupBox("Material Selection")
        layout = QGridLayout(grp)
        layout.setSpacing(4)

        layout.addWidget(QLabel("Box:"), 0, 0)
        self._box_combo = QComboBox()
        layout.addWidget(self._box_combo, 0, 1)

        self._left.addWidget(grp)

    def _build_pallet_group(self):
        grp = QGroupBox("Pallet Settings")
        layout = QGridLayout(grp)
        layout.setSpacing(4)

        layout.addWidget(QLabel("Pallet max. height (mm):"), 0, 0)
        self._pallet_height_spin = QDoubleSpinBox()
        self._pallet_height_spin.setRange(150, 3000)
        self._pallet_height_spin.setDecimals(0)
        self._pallet_height_spin.setValue(1050)
        self._pallet_height_spin.setToolTip(
            "Total stack height from the ground, including the ~144mm "
            "EUR-pallet deck. Standard EURO pallet: 1200×800mm footprint.")
        self._pallet_height_spin.valueChanged.connect(self._on_pallet_height_changed)
        layout.addWidget(self._pallet_height_spin, 0, 1)

        self._left.addWidget(grp)

    def _build_run_button(self):
        self._run_btn = QPushButton("▶  Run Optimizer")
        self._run_btn.setMinimumHeight(34)
        self._run_btn.setStyleSheet(
            "QPushButton{background:#2980b9;color:white;font-weight:bold;"
            "border-radius:4px;font-size:13px;}"
            "QPushButton:hover{background:#3498db;}"
            "QPushButton:pressed{background:#1a5276;}")
        self._run_btn.clicked.connect(self._run_optimizer)
        self._left.addWidget(self._run_btn)

    def _build_results_panel(self):
        self._results_panel = ResultsPanel()
        self._results_panel.solution_selected.connect(self._on_solution_selected)
        self._left.addWidget(self._results_panel)

    def _build_action_buttons(self):
        row1 = QHBoxLayout()
        self._save_set_btn = QPushButton("💾 Save as Set")
        self._save_set_btn.setEnabled(False)
        self._save_set_btn.clicked.connect(self._save_current_as_set)
        row1.addWidget(self._save_set_btn)

        sets_btn = QPushButton("📦 Sets")
        sets_btn.clicked.connect(self._open_sets_dialog)
        row1.addWidget(sets_btn)
        self._left.addLayout(row1)

        row2 = QHBoxLayout()
        mat_btn = QPushButton("🗄 Materials")
        mat_btn.clicked.connect(self._open_materials_dialog)
        row2.addWidget(mat_btn)

        rules_btn = QPushButton("⚙ Rules")
        rules_btn.clicked.connect(self._open_rules_dialog)
        row2.addWidget(rules_btn)
        self._left.addLayout(row2)

    # ── Populate combos ───────────────────────────────────────────────────────

    def _populate_combos(self):
        session = get_session()

        self._box_combo.clear()
        boxes = session.query(Box).filter_by(active=True).order_by(
            Box.item_code, Box.revision).all()
        for b in boxes:
            self._box_combo.addItem(
                f"{b.item_code} {b.revision} "
                f"({b.length:.0f}×{b.width:.0f}×{b.height:.0f})",
                (b.item_code, b.revision))

        session.close()

    def _on_mode_changed(self):
        self._box_combo.setEnabled(self._mode_manual.isChecked())
        self._exact_row.setVisible(self._mode_exact.isChecked())

    # ── Run optimizer ─────────────────────────────────────────────────────────

    def _run_optimizer(self):
        session = get_session()

        prod_l = self._dim_l.value()
        prod_w = self._dim_w.value()
        prod_h = self._dim_h.value()
        prod_weight = self._weight_spin.value()
        prod_weight_g = prod_weight if prod_weight > 0 else None

        esd_only = self._esd_check.isChecked()

        q = session.query(Box).filter_by(active=True)
        if esd_only:
            q = q.filter_by(is_esd=True)

        if self._mode_manual.isChecked():
            box_data = self._box_combo.currentData()
            if box_data:
                q = q.filter_by(item_code=box_data[0], revision=box_data[1])

        # Eager load lid relationship
        boxes = q.all()
        for b in boxes:
            _ = b.lid  # trigger lazy load while session is open

        dq = session.query(Divider).filter_by(active=True)
        if esd_only:
            dq = dq.filter_by(is_esd=True)
        x_dividers = dq.filter_by(axis="X").all()
        y_dividers = dq.filter_by(axis="Y").all()

        # Layer pads are selected automatically by the optimizer based on
        # footprint fit (Fix #4) — load all active (and, if ESD required,
        # ESD-rated) pads and let it choose.
        pq = session.query(LayerPad).filter_by(active=True)
        if esd_only:
            pq = pq.filter_by(is_esd=True)
        layer_pads = pq.all()

        saved_sets = session.query(PackagingSet).filter_by(active=True).all()
        rules = session.query(PackagingRule).filter_by(active=True).all()
        session.close()

        if not boxes:
            QMessageBox.warning(self, "No Boxes",
                                "No boxes match the current filters.")
            return

        if self._mode_exact.isChecked():
            target = self._target_units_spin.value()
            solutions = run_optimizer_exact_units(
                target_units=target,
                prod_l=prod_l, prod_w=prod_w, prod_h=prod_h,
                prod_weight_g=prod_weight_g,
                boxes=boxes,
                x_dividers=x_dividers, y_dividers=y_dividers,
                layer_pads=layer_pads,
                saved_sets=saved_sets, rules=rules,
            )
        else:
            solutions = run_optimizer(
                prod_l=prod_l, prod_w=prod_w, prod_h=prod_h,
                prod_weight_g=prod_weight_g,
                boxes=boxes,
                x_dividers=x_dividers, y_dividers=y_dividers,
                layer_pads=layer_pads,
                saved_sets=saved_sets, rules=rules,
            )

        self._solutions = solutions
        self._results_panel.update_results(solutions)

        if not solutions:
            QMessageBox.information(
                self, "No Solutions",
                "No valid packaging solutions found.")
            self._save_set_btn.setEnabled(False)

    # ── Solution selected → redraw views ──────────────────────────────────────

    def _on_solution_selected(self, sol: Solution):
        self._current_solution = sol
        self._save_set_btn.setEnabled(True)
        draw_solution(sol, self._view_top, self._view_front, self._view_side)
        self._update_pallet_views()

    def _on_pallet_height_changed(self):
        # Recompute the pallet stack for the CURRENTLY selected box only —
        # this does not re-run the packaging optimizer.
        self._update_pallet_views()

    def _update_pallet_views(self):
        if self._current_solution is None:
            for v in (self._view_pallet_top, self._view_pallet_front, self._view_pallet_side):
                v.clear_view()
            self._current_pallet_stack = None
            return

        pallet_max_height = self._pallet_height_spin.value()
        stack = compute_pallet_stack(self._current_solution.box, pallet_max_height)
        self._current_pallet_stack = stack

        if stack is None:
            # Box doesn't fit under the pallet height limit at all (e.g. box
            # taller than the usable stacking height). Clear the views rather
            # than showing stale or misleading geometry.
            for v in (self._view_pallet_top, self._view_pallet_front, self._view_pallet_side):
                v.clear_view()
            return

        # Note: no reset_zoom() call here. Like the box views, pallet views
        # only auto-fit once — on their very first ever draw (handled by
        # PackagingView's default _fit_on_next_draw=True). Re-fitting on
        # every solution change or every height-field tick reintroduces the
        # exact "zoom resets on every run" bug already fixed for box views.
        # clear_view() (called above when stack is None) does re-arm the
        # fit-once flag, so going from empty -> valid content still fits.
        draw_pallet_stack(stack, self._view_pallet_top, self._view_pallet_front,
                          self._view_pallet_side)

    # ── Dialogs ───────────────────────────────────────────────────────────────

    def _save_current_as_set(self):
        if not self._current_solution:
            return
        dlg = SaveSetDialog(self._current_solution, parent=self)
        if dlg.exec():
            QMessageBox.information(self, "Saved", "Set saved successfully.")

    def _open_sets_dialog(self):
        ManageSetsDialog(self).exec()

    def _open_materials_dialog(self):
        dlg = MaterialsDialog(self)
        dlg.exec()
        # Refresh combos in case materials changed
        self._populate_combos()

    def _open_rules_dialog(self):
        RulesDialog(self).exec()