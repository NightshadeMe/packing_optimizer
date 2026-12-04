"""
3D preview window (Qt Quick 3D).

  engine/scene3d.py   what is where, in mm (pure geometry, tested against the 2D views)
  this module         turns the parts into GPU meshes, owns the controls and
                      the bridge object the QML scene talks to
  static/qml/Viewer3D.qml   camera, lights, mouse handling

The window is non-modal and follows the solution selected in the main window.
Controls: orbit (left-drag), pan (Shift+left-drag or right/middle-drag), zoom
(wheel); preset views; show/hide parts; explode layers; cut-away; click a part
for its details; export a PNG.

Requires the PySide6 add-on modules (QtQuick3D) — included in the normal
`pip install PySide6`. main_window imports this module defensively and simply
disables the button if it is unavailable.
"""

import os
from array import array
from collections import deque

from PySide6.QtCore import (
    Property, QEventLoop, QObject, Qt, QTimer, QUrl, Signal, Slot,
)
from PySide6.QtGui import QColor, QImage, QVector3D
from PySide6.QtQuick3D import QQuick3DGeometry
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from app.engine import scene3d as S3
from app.ui import theme

QML_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "static", "qml", "Viewer3D.qml"))

# kind -> (colour, opacity). Brand palette; walls/lid are see-through so the
# contents stay visible without having to hide anything.
STYLE = {
    S3.WALL:    ("#484705", 0.30),
    S3.LID:     ("#4f7f86", 0.32),
    S3.DIV_X:   ("#DAAC07", 1.0),     # light green
    S3.DIV_Y:   ("#423F18", 1.0),     # dark green
    S3.PAD:     ("#5e4008", 0.75),   # foam: see-through so the layer below shows
    S3.PRODUCT: ("#295b04", 1.0),     # tint of the brand dark blue (the pure colour is lost in shaded cells)
    S3.DECK:    ("#c9a36b", 1.0),     # wood
    S3.PBOX:    ("#987607", 1.0),
}

# check-box label -> the part kinds it controls, per tab
TOGGLES = {
    "package": [("Box", [S3.WALL]), ("Lid", [S3.LID]),
                ("Dividers", [S3.DIV_X, S3.DIV_Y]), ("Pads", [S3.PAD]),
                ("Products", [S3.PRODUCT])],
    "pallet":  [("Pallet", [S3.DECK]), ("Boxes", [S3.PBOX])],
}

# 12 triangles per cuboid: (outward normal, 4 corner offsets), CCW from outside
_FACES = (
    ((1, 0, 0),  ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
    ((0, 1, 0),  ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))),
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
    ((0, 0, 1),  ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ((0, 0, -1), ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0))),
)


def to_scene(x: float, y: float, z: float) -> tuple:
    """World (X length, Y width, Z up) -> Quick3D scene (x, y-up, z)."""
    return (x, z, -y)


class MeshGeometry(QQuick3DGeometry):
    """One merged triangle mesh for a list of cuboid Parts.
    `parts` is kept so a click position can be mapped back to the exact part."""

    def __init__(self, parts: list, inflate: float = 0.0):
        super().__init__()
        self.parts = parts
        verts = array("f")
        idx = array("I")
        n = 0
        for part in parts:
            x0, y0, z0, x1, y1, z1 = part.box
            x0, y0, z0, x1, y1, z1 = (x0 - inflate, y0 - inflate, z0 - inflate,
                                      x1 + inflate, y1 + inflate, z1 + inflate)
            for normal, corners in _FACES:
                nx, ny, nz = to_scene(*normal)
                for cx, cy, cz in corners:
                    px, py, pz = to_scene(x1 if cx else x0, y1 if cy else y0, z1 if cz else z0)
                    verts.extend((px, py, pz, nx, ny, nz))
                idx.extend((n, n + 1, n + 2, n, n + 2, n + 3))
                n += 4

        self.setStride(24)
        self.setPrimitiveType(QQuick3DGeometry.PrimitiveType.Triangles)
        attr = QQuick3DGeometry.Attribute
        self.addAttribute(attr.Semantic.PositionSemantic, 0, attr.ComponentType.F32Type)
        self.addAttribute(attr.Semantic.NormalSemantic, 12, attr.ComponentType.F32Type)
        self.addAttribute(attr.Semantic.IndexSemantic, 0, attr.ComponentType.U32Type)
        self.setVertexData(verts.tobytes())
        self.setIndexData(idx.tobytes())
        if parts:
            lo = [min(p.box[i] for p in parts) - inflate for i in range(3)]
            hi = [max(p.box[i + 3] for p in parts) + inflate for i in range(3)]
            a, b = to_scene(*lo), to_scene(*hi)
            self.setBounds(QVector3D(min(a[0], b[0]), min(a[1], b[1]), min(a[2], b[2])),
                           QVector3D(max(a[0], b[0]), max(a[1], b[1]), max(a[2], b[2])))
        self.update()


class Viewer3DBridge(QObject):
    """State shared with the QML scene."""

    meshesChanged = Signal()
    hiddenKindsChanged = Signal()
    explodeChanged = Signal()
    sceneChanged = Signal()
    highlightChanged = Signal()
    backgroundChanged = Signal()
    infoChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._meshes: list = []
        self._geoms: dict = {}          # mesh id -> MeshGeometry
        self._groups: dict = {}         # mesh id -> explode group
        self._hidden: list = []
        self._explode = 0.0
        self._explode_step = 60.0
        self._background = "#f1f4f3"
        self._hl_geom = None
        self._hl_group = 0
        self._scene = None
        self._owner_parts: dict = {}
        # QML may still be using the previous meshes for a moment after they are
        # swapped; keep the last generation alive so Python never frees a
        # geometry the scene graph is about to read.
        self._retired: deque = deque(maxlen=32)     # bounded: oldest are freed

    # ── QML properties ────────────────────────────────────────────────────
    @Property("QVariantList", notify=meshesChanged)
    def meshes(self):
        return self._meshes

    @Property("QStringList", notify=hiddenKindsChanged)
    def hiddenKinds(self):
        return self._hidden

    @Property(float, notify=explodeChanged)
    def explode(self):
        return self._explode

    @Property(float, notify=explodeChanged)
    def explodeStep(self):
        return self._explode_step

    @Property(QVector3D, notify=sceneChanged)
    def center(self):
        return self._extent()[0]

    @Property(float, notify=sceneChanged)
    def radius(self):
        return self._extent()[1]

    @Property(str, notify=backgroundChanged)
    def background(self):
        return self._background

    @Property(bool, notify=highlightChanged)
    def hasHighlight(self):
        return self._hl_geom is not None

    @Property(QObject, notify=highlightChanged)
    def highlightGeometry(self):
        return self._hl_geom

    @Property(int, notify=highlightChanged)
    def highlightGroup(self):
        return self._hl_group

    def _extent(self):
        """(centre, radius) in scene units of everything shown INCLUDING the
        current explode, so Fit / the presets always frame the exploded stack."""
        sc = self._scene
        if sc is None:
            return QVector3D(0, 0, 0), 500.0
        lo, hi = list(sc.min_corner), list(sc.max_corner)
        hi[2] += self._explode * sc.explode_step * (sc.groups - 1)
        c = to_scene(*[(a + b) / 2 for a, b in zip(lo, hi)])
        r = 0.5 * sum((b - a) ** 2 for a, b in zip(lo, hi)) ** 0.5
        return QVector3D(*c), r

    # ── python API ────────────────────────────────────────────────────────
    def set_background(self, colour: str):
        self._background = colour
        self.backgroundChanged.emit()

    def set_scene(self, scene: S3.Scene3D):
        self._scene = scene
        self._owner_parts = {}
        for p in scene.parts:
            self._owner_parts.setdefault(p.owner, []).append(p)
        self._explode_step = scene.explode_step
        self.clear_highlight()
        self.sceneChanged.emit()
        self.explodeChanged.emit()

    def set_meshes(self, parts: list):
        """Build one mesh per (explode group, kind) from the visible parts."""
        buckets: dict = {}
        for p in parts:
            buckets.setdefault((p.group, p.kind), []).append(p)
        meshes, geoms, groups = [], {}, {}
        for mid, ((group, kind), plist) in enumerate(sorted(buckets.items())):
            geo = MeshGeometry(plist)
            colour, opacity = STYLE[kind]
            geoms[mid] = geo
            groups[mid] = group
            meshes.append({"id": mid, "geometry": geo, "kind": kind, "group": group,
                           "color": colour, "opacity": opacity})
        self._retired.append(list(self._geoms.values()))
        self._geoms, self._groups, self._meshes = geoms, groups, meshes
        self.meshesChanged.emit()

    def set_hidden_kinds(self, kinds: list):
        self._hidden = list(kinds)
        self.hiddenKindsChanged.emit()

    def set_explode(self, value: float):
        self._explode = float(value)
        self.explodeChanged.emit()

    def clear_highlight(self):
        if self._hl_geom is not None:
            self._retired.append(self._hl_geom)
            self._hl_geom = None
            self.highlightChanged.emit()

    # ── picking ───────────────────────────────────────────────────────────
    @Slot()
    def clearPick(self):
        self.clear_highlight()
        self.infoChanged.emit("")

    @Slot(int, float, float, float)
    def picked(self, mesh_id: int, sx: float, sy: float, sz: float):
        """A click hit mesh `mesh_id` at scene point (sx, sy, sz). Convert back to
        world mm (undoing the explode offset), find the exact cuboid and select
        its whole owner (e.g. all boxes of one divider)."""
        geo = self._geoms.get(mesh_id)
        if geo is None or self._scene is None:
            return
        group = self._groups[mesh_id]
        wx, wy = sx, -sz
        wz = sy - self._explode * self._explode_step * group

        def distance(p):
            b = p.box
            dx = max(b[0] - wx, 0.0, wx - b[3])
            dy = max(b[1] - wy, 0.0, wy - b[4])
            dz = max(b[2] - wz, 0.0, wz - b[5])
            return (dx * dx + dy * dy + dz * dz, (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2]))

        part = min(geo.parts, key=distance)     # contains the point, else nearest; ties -> smallest
        owner = self._scene.owners[part.owner]
        if self._hl_geom is not None:
            self._retired.append(self._hl_geom)
        self._hl_geom = MeshGeometry(self._owner_parts[part.owner], inflate=0.4)
        self._hl_group = part.group
        self.highlightChanged.emit()
        self.infoChanged.emit(f"<b>{owner.title}</b> &nbsp;·&nbsp; {owner.detail}")


def _is_blank(img: QImage) -> bool:
    """True if the image has (almost) a single colour — i.e. nothing rendered."""
    step_x, step_y = max(1, img.width() // 24), max(1, img.height() // 24)
    colours = {img.pixel(x, y) for x in range(0, img.width(), step_x)
               for y in range(0, img.height(), step_y)}
    return len(colours) <= 2


class Preview3DWindow(QWidget):
    """Separate, non-modal window with the interactive 3D view."""

    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle("3D Preview — GPV Packaging Optimizer")
        self.resize(1100, 760)

        self._sol = None
        self._stack = None
        self._scenes = {}
        self._tab = "package"

        self._quick = QQuickWidget()
        # The bridge is parented to the QQuickWidget on purpose: Qt destroys the
        # QML scene first and the bridge after it, so bindings never see a
        # deleted bridge during shutdown.
        self._bridge = Viewer3DBridge(self._quick)
        self._bridge.infoChanged.connect(self._on_info)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)
        root.addLayout(self._build_toolbar())
        root.addLayout(self._build_options())

        self._quick.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self._quick.setClearColor(QColor("#f1f4f3"))
        self._quick.rootContext().setContextProperty("bridge", self._bridge)
        self._quick.setSource(QUrl.fromLocalFile(QML_PATH))
        if self._quick.status() == QQuickWidget.Error:
            msg = "\n".join(e.toString() for e in self._quick.errors())
            raise RuntimeError(f"3D view could not be loaded:\n{msg}")
        root.addWidget(self._quick, stretch=1)

        self._info = QLabel("Click a part for details.")
        self._info.setWordWrap(True)
        self._info.setStyleSheet(
            f"background:#ffffff;border:1px solid {theme.RULE.name()};border-radius:4px;"
            "padding:6px 10px;")
        self._info.setMinimumHeight(34)
        root.addWidget(self._info)

        hint = QLabel("Left-drag: rotate  ·  Shift+drag or right-drag: pan  ·  "
                      "Wheel: zoom  ·  Click: select a part")
        hint.setStyleSheet(f"color:{theme.MUTED.name()};font-size:11px;")
        root.addWidget(hint)

        self._cut_timer = QTimer(self)
        self._cut_timer.setSingleShot(True)
        self._cut_timer.setInterval(60)
        self._cut_timer.timeout.connect(self._rebuild_meshes)

        self._unchecked: set = set()        # labels the user has switched off
        self._toggle_checks: list = []
        self._rebuild_toggles()

    # ── ui construction ───────────────────────────────────────────────────
    def _build_toolbar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self._tab_group = QButtonGroup(self)
        self._tab_btns = {}
        for key, text in (("package", "📦  Package"), ("pallet", "🧱  Pallet")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("tab", True)
            self._tab_group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self._set_tab(k))
            self._tab_btns[key] = b
            row.addWidget(b)
        self._tab_btns["package"].setChecked(True)
        row.addSpacing(16)

        for text, preset in (("Isometric", "iso"), ("Front", "front"),
                             ("Side", "side"), ("Top", "top")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, p=preset: self._call_qml("setPreset", p))
            row.addWidget(b)
        fit = QPushButton("Fit")
        fit.clicked.connect(lambda: self._call_qml("fit"))
        row.addWidget(fit)
        row.addStretch(1)

        png = QPushButton("🖼  Export PNG")
        png.clicked.connect(self._export_png)
        row.addWidget(png)
        return row

    def _build_options(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self._toggle_box = QHBoxLayout()
        self._toggle_box.setSpacing(8)
        row.addLayout(self._toggle_box)
        row.addSpacing(10)

        row.addWidget(QLabel("Explode:"))
        self._explode = QSlider(Qt.Horizontal)
        self._explode.setRange(0, 100)
        self._explode.setFixedWidth(130)
        self._explode.setToolTip("Pull the layers apart to see inside")
        self._explode.valueChanged.connect(lambda v: self._bridge.set_explode(v / 100.0))
        row.addWidget(self._explode)
        row.addSpacing(10)

        row.addWidget(QLabel("Cut-away:"))
        self._cut_axis = QComboBox()
        self._cut_axis.addItems(["Off", "X", "Y", "Z"])
        self._cut_axis.setToolTip("Hide everything that lies beyond a plane through the scene")
        self._cut_axis.currentIndexChanged.connect(self._on_cut_changed)
        row.addWidget(self._cut_axis)
        self._cut_pos = QSlider(Qt.Horizontal)
        self._cut_pos.setRange(0, 100)
        self._cut_pos.setValue(100)
        self._cut_pos.setFixedWidth(130)
        self._cut_pos.setEnabled(False)
        self._cut_pos.valueChanged.connect(lambda _: self._cut_timer.start())
        row.addWidget(self._cut_pos)
        row.addStretch(1)
        return row

    def _rebuild_toggles(self, present_kinds=None):
        """One check box per kind of part that exists in the current scene
        (e.g. no "Lid" box for a box without a lid). The user's choices are
        remembered across solutions and tabs."""
        while self._toggle_box.count():
            item = self._toggle_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._toggle_checks = []
        self._toggle_box.addWidget(QLabel("Show:"))
        for label, kinds in TOGGLES[self._tab]:
            if present_kinds is not None and not (set(kinds) & present_kinds):
                continue
            cb = QCheckBox(label)
            cb.setChecked(label not in self._unchecked)
            cb.setProperty("kinds", kinds)
            cb.toggled.connect(lambda on, lb=label: self._on_toggle(lb, on))
            self._toggle_checks.append(cb)
            self._toggle_box.addWidget(cb)

    def _on_toggle(self, label: str, on: bool):
        (self._unchecked.discard if on else self._unchecked.add)(label)
        self._apply_hidden()

    # ── content ───────────────────────────────────────────────────────────
    def set_content(self, sol, stack):
        """Show `sol` (and its pallet `stack`, may be None)."""
        self._sol, self._stack = sol, stack
        self._scenes = {}
        has_pallet = stack is not None
        self._tab_btns["pallet"].setEnabled(has_pallet)
        if not has_pallet and self._tab == "pallet":
            self._tab_btns["package"].setChecked(True)
            self._tab = "package"
        self._load_scene(refit=True)

    def _scene(self):
        if self._tab not in self._scenes:
            self._scenes[self._tab] = (S3.build_package_scene(self._sol)
                                       if self._tab == "package"
                                       else S3.build_pallet_scene(self._stack))
        return self._scenes[self._tab]

    def _load_scene(self, refit: bool):
        if self._sol is None:
            return
        scene = self._scene()
        self.setWindowTitle(f"3D Preview — {scene.title}")
        self._bridge.set_scene(scene)
        self._bridge.set_explode(self._explode.value() / 100.0)
        self._rebuild_toggles({p.kind for p in scene.parts})
        self._rebuild_meshes()
        self._apply_hidden()
        self._on_info("")

    def _set_tab(self, key: str):
        if key == self._tab or (key == "pallet" and self._stack is None):
            return
        self._tab = key
        self._load_scene(refit=True)

    # ── controls ──────────────────────────────────────────────────────────
    def _apply_hidden(self):
        hidden = []
        for label, kinds in TOGGLES[self._tab]:
            if label in self._unchecked:
                hidden += kinds
        self._bridge.set_hidden_kinds(hidden)

    def _on_cut_changed(self):
        self._cut_pos.setEnabled(self._cut_axis.currentIndex() > 0)
        self._cut_timer.start()

    def _rebuild_meshes(self):
        scene = self._scene() if self._sol is not None else None
        if scene is None:
            return
        axis = self._cut_axis.currentIndex() - 1          # -1 off, 0 X, 1 Y, 2 Z
        parts = scene.parts
        if axis >= 0:
            lo, hi = scene.min_corner[axis], scene.max_corner[axis]
            cut = lo + (hi - lo) * self._cut_pos.value() / 100.0
            # hide parts lying entirely beyond the plane; parts it passes
            # through stay whole (this is a cut-away, not a boolean section)
            parts = [p for p in parts if p.box[axis] < cut - 1e-6]
        self._bridge.set_meshes(parts)
        self._bridge.clear_highlight()

    def _on_info(self, text: str):
        self._info.setText(text or "Click a part for details.")

    def _call_qml(self, name: str, *args):
        root = self._quick.rootObject()
        if root is None:
            return
        from PySide6.QtCore import QMetaObject, Q_ARG
        if args:
            QMetaObject.invokeMethod(root, name, Qt.DirectConnection, Q_ARG("QVariant", args[0]))
        else:
            QMetaObject.invokeMethod(root, name, Qt.DirectConnection)

    # ── snapshots (used by the PDF export) ────────────────────────────────
    def set_background(self, colour: str):
        self._bridge.set_background(colour)
        self._quick.setClearColor(QColor(colour))

    def snapshot(self, tab: str, explode_pct: int, cut_axis: str, cut_pct: int) -> QImage:
        """Render the current content as an isometric image with the given
        tab / explode % / cut-away (axis "Off", "X", "Y" or "Z", plane at
        cut_pct % of that axis). The window must already be shown."""
        self._tab_btns[tab].setChecked(True)
        self._set_tab(tab)
        self._explode.setValue(explode_pct)
        self._cut_axis.setCurrentIndex(["Off", "X", "Y", "Z"].index(cut_axis))
        self._cut_pos.setValue(cut_pct)
        self._cut_timer.stop()
        self._rebuild_meshes()
        self._bridge.clear_highlight()
        self._call_qml("setPreset", "iso")        # iso angle + fit incl. the explode
        return self._settled_grab()

    def _settled_grab(self, timeout_ms: int = 10000, blank_limit_ms: int = 4000) -> QImage:
        """Grab the framebuffer once rendering has settled: two consecutive
        grabs 250 ms apart are identical and not blank (works whatever the GPU).
        Gives up early (returns the blank image) if nothing but blank frames
        arrive for `blank_limit_ms` — i.e. 3D rendering is not working here."""
        previous, waited, blank_ms = None, 0, 0
        while waited < timeout_ms:
            loop = QEventLoop()
            QTimer.singleShot(250, loop.quit)
            loop.exec()
            waited += 250
            img = self._quick.grabFramebuffer()
            blank = img.isNull() or _is_blank(img)
            blank_ms = blank_ms + 250 if blank else 0
            if not blank and previous is not None and img == previous:
                return img
            if blank_ms >= blank_limit_ms:
                return img
            previous = img
        return previous if previous is not None else QImage()

    def _export_png(self):
        if self._sol is None:
            return
        default = f"3d_{self._tab}_{self._sol.box.item_code}.png"
        path, _ = QFileDialog.getSaveFileName(self, "Export 3D view as PNG", default,
                                              "PNG image (*.png)")
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if not self._quick.grabFramebuffer().save(path):
            QMessageBox.critical(self, "Export failed", f"Could not write\n{path}")

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# (title, tab, explode %, cut-away axis, cut-away %) — the 3D page of the PDF
EXPORT_VIEWS = (
    ("Package — isometric · explode 100 % · cut-away Z 40 %", "package", 100, "Z", 40),
    ("Pallet — isometric · explode 75 % · no cut-away",       "pallet",   75, "Off", 100),
)
EXPORT_SIZE = (1500, 950)


def render_export_views(sol, stack) -> list:
    """Isometric renderings for the PDF: [(caption, QImage), ...].

    A temporary, fully transparent window is shown for the duration (a Qt Quick
    3D view cannot be captured while it is hidden); nothing appears on screen.
    Raises on failure so the caller can fall back to a PDF without this page.
    """
    win = Preview3DWindow(None)
    win.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
    win.setWindowOpacity(0.0)
    win.set_background("#ffffff")
    win._quick.setFixedSize(*EXPORT_SIZE)
    win.show()
    try:
        win.set_content(sol, stack)
        out = []
        for title, tab, explode, axis, cut in EXPORT_VIEWS:
            if tab == "pallet" and stack is None:
                continue
            img = win.snapshot(tab, explode, axis, cut)
            if img.isNull() or _is_blank(img):
                raise RuntimeError("the 3D view did not render (no usable graphics driver?)")
            if img.width() > EXPORT_SIZE[0] * 1.2:        # high-DPI screens: keep the PDF small
                img = img.scaledToWidth(EXPORT_SIZE[0], Qt.SmoothTransformation)
            out.append((title, img))
        return out
    finally:
        win.close()
        win.deleteLater()
