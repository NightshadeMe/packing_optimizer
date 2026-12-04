from PySide6.QtWidgets import (
    QApplication,
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
    QGroupBox, QLabel, QCheckBox, QComboBox, QDoubleSpinBox, QSpinBox,
    QPushButton, QScrollArea, QRadioButton, QButtonGroup,
    QMessageBox, QSplitter, QFileDialog
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from app.database.db import get_session
from app.models.models import Box, Divider, LayerPad, PackagingRule
from app.engine.optimizer import run_optimizer, run_optimizer_exact_units, Solution
from app.engine.pallet import compute_pallet_stack, PalletStack
from app.engine.material_validation import validate_all
from app.graphics.views import PackagingView, draw_solution, draw_pallet_stack
from app.ui.results_panel import ResultsPanel
from app.ui.rules_dialog import RulesDialog
from app.ui.lock import materials_lock
from app.ui.materials_dialog import MaterialsDialog
from app.ui.pdf_export import export_solution_pdf
from app.ui.theme import BrandHeader, DARK_BLUE, FooterLogo, GPV_PALETTE

try:                                   # needs the PySide6 add-on module QtQuick3D
    from app.ui.preview3d import Preview3DWindow, render_export_views
    _3D_ERROR = ""
except Exception as _exc:              # the rest of the app must keep working without it
    Preview3DWindow = None
    render_export_views = None
    _3D_ERROR = str(_exc)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Packaging Optimization App")
        self.resize(1500, 820)
        self._current_solution: Solution | None = None
        self._solutions: list[Solution] = []
        self._current_pallet_stack: PalletStack | None = None
        self._preview = None            # 3D preview window, created on first use
        # Product inputs of the last optimizer run — the PDF must describe what
        # the shown solutions were calculated for, not whatever the spin boxes
        # have been changed to since.
        self._run_product: tuple[tuple[float, float, float], float | None] | None = None
        self._build_ui()
        self._populate_combos()
        self._on_mode_changed()

    # ── UI Construction ───────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(BrandHeader("Packaging Optimizer"))
        # Footer: the status bar (export messages on the left) carries the
        # "Accomplish more" logo on the right.
        self.statusBar().addPermanentWidget(FooterLogo())

        body = QWidget()
        outer.addWidget(body, stretch=1)
        root = QHBoxLayout(body)
        root.setSpacing(10)
        root.setContentsMargins(10, 10, 10, 10)

        # ── Left panel: scrolling settings/results + a FIXED action bar ───
        # The action bar (Materials / Rules / Export) lives outside the scroll
        # area on purpose: inside it, Export ended up below the result cards
        # and was off-screen unless the panel was scrolled all the way down.
        left_col = QWidget()
        left_col.setFixedWidth(380)
        left_col_layout = QVBoxLayout(left_col)
        left_col_layout.setContentsMargins(0, 0, 0, 0)
        left_col_layout.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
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
        self._left.addStretch()

        scroll.setWidget(left_widget)
        left_col_layout.addWidget(scroll, stretch=1)
        self._build_action_bar(left_col_layout)
        root.addWidget(left_col)

        # ── Right panel: 2 rows of 3 views ────────────────────────────────
        # Row 1: the packaging solution (box + dividers) — top/front/side
        # Row 2: pallet stacking of that box — top/front/side
        right = QWidget()
        views_layout = QVBoxLayout(right)
        views_layout.setContentsMargins(0, 0, 0, 0)
        views_layout.setSpacing(6)

        lbl_style = f"font-weight:bold;color:{DARK_BLUE.name()};padding:2px 4px;"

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
        self._view_top   = PackagingView("Top", palette=GPV_PALETTE)
        self._view_front = PackagingView("Front", palette=GPV_PALETTE)
        self._view_side  = PackagingView("Side", palette=GPV_PALETTE)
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
        self._view_pallet_top   = PackagingView("Pallet Top", palette=GPV_PALETTE)
        self._view_pallet_front = PackagingView("Pallet Front", palette=GPV_PALETTE)
        self._view_pallet_side  = PackagingView("Pallet Side", palette=GPV_PALETTE)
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

        # Layer-pad policy (see engine/optimizer.py):
        #   Auto    - no-pad and every covering pad compete on score
        #   Require - only solutions that use a pad that covers the grid
        #   No pad  - pads are never used
        layout.addWidget(QLabel("Layer pad:"), 1, 0)
        self._pad_mode_combo = QComboBox()
        self._pad_mode_combo.addItem("Auto (optimizer decides)", "auto")
        self._pad_mode_combo.addItem("Require pad", "require")
        self._pad_mode_combo.addItem("No pad", "none")
        self._pad_mode_combo.setToolTip(
            "Auto: no-pad and covering pads compete on score (no-pad is "
            "cheaper, so it usually wins).\nRequire pad: only solutions with "
            "a pad that covers the divider grid.\nNo pad: pads are never used.")
        layout.addWidget(self._pad_mode_combo, 1, 1)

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
        self._run_btn.setMinimumHeight(36)
        self._run_btn.setProperty("primary", True)    # styled in ui/theme.py
        self._run_btn.clicked.connect(self._run_optimizer)
        self._left.addWidget(self._run_btn)

    def _build_results_panel(self):
        self._results_panel = ResultsPanel()
        self._results_panel.solution_selected.connect(self._on_solution_selected)
        self._left.addWidget(self._results_panel)

    def _build_action_bar(self, parent_layout):
        """Always-visible bar under the scrolling panel."""
        top_row = QHBoxLayout()
        self._export_btn = QPushButton("📄  Export PDF")
        self._export_btn.setMinimumHeight(36)
        self._export_btn.setProperty("accent", "dark")      # styled in ui/theme.py
        self._export_btn.setToolTip(
            "Select a solution in the list first. The PDF contains the bill of "
            "material (parts, quantities, prices) and all six drawings "
            "(box + pallet, top/front/side).")
        self._export_btn.setEnabled(False)   # enabled once a solution is selected
        self._export_btn.clicked.connect(self._export_pdf)
        top_row.addWidget(self._export_btn, stretch=1)

        self._preview_btn = QPushButton("🧊  3D Preview")
        self._preview_btn.setMinimumHeight(36)
        self._preview_btn.setProperty("accent", "dark")
        if Preview3DWindow is None:
            self._preview_btn.setToolTip(
                "3D preview is unavailable: the PySide6 add-on module QtQuick3D "
                f"could not be loaded ({_3D_ERROR}).\nInstall the full package: "
                "pip install PySide6")
            self._preview_btn.setEnabled(False)
        else:
            self._preview_btn.setToolTip(
                "Open an interactive 3D view of the selected solution (box and pallet).")
            self._preview_btn.setEnabled(False)   # enabled once a solution is selected
        self._preview_btn.clicked.connect(self._open_preview)
        top_row.addWidget(self._preview_btn, stretch=1)
        parent_layout.addLayout(top_row)

        row = QHBoxLayout()
        self._materials_btn = QPushButton()
        self._materials_btn.clicked.connect(self._open_materials_dialog)
        self._update_materials_btn()
        row.addWidget(self._materials_btn)

        rules_btn = QPushButton("⚙  Rules")
        rules_btn.clicked.connect(self._open_rules_dialog)
        row.addWidget(rules_btn)
        parent_layout.addLayout(row)

    # ── Populate combos ───────────────────────────────────────────────────────

    def _populate_combos(self):
        previous = self._box_combo.currentData()   # keep selection across refreshes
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

        if previous is not None:
            for i in range(self._box_combo.count()):
                if tuple(self._box_combo.itemData(i)) == tuple(previous):
                    self._box_combo.setCurrentIndex(i)
                    break

    def _on_mode_changed(self):
        self._box_combo.setEnabled(self._mode_manual.isChecked())
        self._exact_row.setVisible(self._mode_exact.isChecked())

    # ── Run optimizer ─────────────────────────────────────────────────────────

    def _run_optimizer(self):
        prod_l = self._dim_l.value()
        prod_w = self._dim_w.value()
        prod_h = self._dim_h.value()
        prod_weight = self._weight_spin.value()
        prod_weight_g = prod_weight if prod_weight > 0 else None

        esd_only = self._esd_check.isChecked()
        pad_mode = self._pad_mode_combo.currentData()
        self._run_product = ((prod_l, prod_w, prod_h), prod_weight_g)

        # Manual mode needs a box. Previously an empty combo meant "no filter",
        # i.e. it silently ran over ALL boxes.
        manual_box = None
        if self._mode_manual.isChecked():
            manual_box = self._box_combo.currentData()
            if not manual_box:
                QMessageBox.warning(self, "No Box Selected",
                                    "Manual mode needs a box — none is available.")
                return

        # Note: boxes/dividers/pads are NOT pre-filtered by is_esd here even
        # when esd_only is checked. The requirement is that dividers (and the
        # pad, if used) are all ESD-rated — the box itself doesn't touch the
        # product. That's enforced per candidate in the optimizer.
        session = get_session()
        try:
            q = session.query(Box).filter_by(active=True)
            if manual_box:
                q = q.filter_by(item_code=manual_box[0], revision=manual_box[1])
            boxes = q.all()
            for b in boxes:
                _ = b.lid  # trigger lazy load while the session is open

            x_dividers = session.query(Divider).filter_by(active=True, axis="X").all()
            y_dividers = session.query(Divider).filter_by(active=True, axis="Y").all()
            layer_pads = session.query(LayerPad).filter_by(active=True).all()
            rules = session.query(PackagingRule).filter_by(active=True).all()
        finally:
            session.close()

        # Centralized geometry validation: anything already in the DB with
        # malformed dimensions is excluded from this run and reported, rather
        # than silently feeding a degenerate result into the slot-count math.
        # Records are identified by (item_code, revision): one bad revision
        # must not take the valid revisions of the same item down with it.
        problems = validate_all(boxes, x_dividers + y_dividers, layer_pads)
        if problems:
            bad_boxes    = {(b.item_code, b.revision) for b in boxes
                            if f"Box {b.item_code} {b.revision}" in problems}
            bad_dividers = {(d.item_code, d.revision) for d in x_dividers + y_dividers
                            if f"Divider {d.item_code} {d.revision} ({d.axis})" in problems}
            bad_pads     = {(p.item_code, p.revision) for p in layer_pads
                            if f"Layer Pad {p.item_code} {p.revision}" in problems}
            boxes       = [b for b in boxes if (b.item_code, b.revision) not in bad_boxes]
            x_dividers  = [d for d in x_dividers if (d.item_code, d.revision) not in bad_dividers]
            y_dividers  = [d for d in y_dividers if (d.item_code, d.revision) not in bad_dividers]
            layer_pads  = [p for p in layer_pads if (p.item_code, p.revision) not in bad_pads]

            details = "\n".join(f"• {label}: {'; '.join(msgs)}" for label, msgs in problems.items())
            QMessageBox.warning(
                self, "Excluded invalid materials",
                "The following records have invalid geometry and were "
                "excluded from this run:\n\n" + details +
                "\n\nFix them in Materials before relying on results that "
                "should have included them.")

        if not boxes:
            QMessageBox.warning(self, "No Boxes",
                                "No boxes match the current filters.")
            return

        common = dict(
            prod_l=prod_l, prod_w=prod_w, prod_h=prod_h,
            prod_weight_g=prod_weight_g,
            boxes=boxes, x_dividers=x_dividers, y_dividers=y_dividers,
            layer_pads=layer_pads, rules=rules,
            esd_required=esd_only, pad_mode=pad_mode,
        )
        if self._mode_exact.isChecked():
            solutions = run_optimizer_exact_units(
                target_units=self._target_units_spin.value(), **common)
        else:
            solutions = run_optimizer(**common)

        self._solutions = solutions
        self._results_panel.update_results(solutions)

        if not solutions:
            # Reset everything derived from the previous solution. Otherwise
            # the old drawings stay on screen and changing the pallet height
            # keeps redrawing a solution that is no longer in the results.
            self._current_solution = None
            self._export_btn.setEnabled(False)
            self._preview_btn.setEnabled(False)
            for v in (self._view_top, self._view_front, self._view_side):
                v.clear_view()
            self._update_pallet_views()   # clears the pallet views too

            hint = ""
            if pad_mode == "require":
                hint = ("\n\nLayer pad is set to 'Require pad' — no active pad "
                        "both fits the box and covers the divider grid. Try "
                        "'Auto', or check pad sizes in Materials.")
            QMessageBox.information(
                self, "No Solutions",
                "No valid packaging solutions found." + hint)

    # ── Solution selected → redraw views ──────────────────────────────────────

    def _on_solution_selected(self, sol: Solution):
        self._current_solution = sol
        self._export_btn.setEnabled(True)
        self._preview_btn.setEnabled(Preview3DWindow is not None)
        draw_solution(sol, self._view_top, self._view_front, self._view_side)
        self._update_pallet_views()

    # ── 3D preview ────────────────────────────────────────────────────────────

    def _open_preview(self):
        sol = self._current_solution
        if sol is None or Preview3DWindow is None:
            return
        if self._preview is None:
            try:
                self._preview = Preview3DWindow(self)
            except Exception as exc:       # e.g. no usable OpenGL/D3D on this machine
                QMessageBox.critical(
                    self, "3D preview unavailable",
                    f"The 3D view could not be started:\n\n{exc}")
                return
        self._preview.set_content(sol, self._current_pallet_stack)
        self._preview.show()
        self._preview.raise_()
        self._preview.activateWindow()

    def _refresh_preview(self):
        """If the 3D window is open, show the currently selected solution."""
        if self._preview is None or not self._preview.isVisible():
            return
        if self._current_solution is None:
            self._preview.close()
            return
        self._preview.set_content(self._current_solution, self._current_pallet_stack)

    def closeEvent(self, event):
        if self._preview is not None:
            self._preview.close()
        super().closeEvent(event)

    # ── PDF export ────────────────────────────────────────────────────────────

    def _export_pdf(self):
        sol = self._current_solution
        if sol is None:
            return
        default = f"package_{sol.box.item_code}_{sol.total_units}pcs.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export solution to PDF", default, "PDF files (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"

        product, weight = self._run_product

        # 3D page: needs the add-on module and a working graphics driver. If it
        # cannot be rendered the PDF is still written, just without that page.
        views_3d, note = [], ""
        if Preview3DWindow is not None:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                views_3d = render_export_views(sol, self._current_pallet_stack)
            except Exception as exc:
                note = f" (3D page skipped: {exc})"
            finally:
                QApplication.restoreOverrideCursor()

        try:
            export_solution_pdf(path, sol, self._current_pallet_stack,
                                product, weight, views_3d)
        except Exception as exc:   # e.g. file open in a viewer / no permission
            QMessageBox.critical(self, "PDF export failed",
                                 f"Could not write\n{path}\n\n{exc}")
            return
        self.statusBar().showMessage(f"Exported {path}{note}", 10000)

    def _on_pallet_height_changed(self):
        # Recompute the pallet stack for the CURRENTLY selected box only —
        # this does not re-run the packaging optimizer.
        self._update_pallet_views()

    def _update_pallet_views(self):
        self._draw_pallet_views()
        self._refresh_preview()            # keep an open 3D window in step

    def _draw_pallet_views(self):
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

    def _update_materials_btn(self):
        """🔒 until the password has been entered this session, then 🔓."""
        unlocked = materials_lock.unlocked
        self._materials_btn.setText("🔓  Materials" if unlocked else "🔒  Materials")
        self._materials_btn.setToolTip(
            "Unlocked for this session" if unlocked
            else "Password protected — you will be asked for the password")

    def _open_materials_dialog(self):
        # Password gate: asks once per session (see ui/lock.py). A wrong
        # password, Cancel or a missing .env keeps Materials closed.
        if not materials_lock.request_access(self):
            return
        self._update_materials_btn()
        dlg = MaterialsDialog(self)
        dlg.exec()
        # Refresh combos in case materials changed
        self._populate_combos()

    def _open_rules_dialog(self):
        RulesDialog(self).exec()