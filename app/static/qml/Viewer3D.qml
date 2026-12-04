// 3D preview scene. Geometry/meshes come from Python (ui/preview3d.py, via the
// context object "bridge"); this file only owns camera, lights and picking.
//
// Scene axes: Quick3D is Y-up. World (X length, Y width, Z up) is mapped to
// scene (x, y, z) = (X, Z, -Y) by the Python side, so the box FRONT (Y = 0)
// faces a camera that sits on +z (yaw 0).
import QtQuick
import QtQuick3D

Item {
    id: root

    // ── camera state ──────────────────────────────────────────────────────
    property real yaw: 35            // degrees, around the vertical axis
    property real pitch: -28         // degrees, negative = looking down
    property real distance: 1500
    property vector3d focusPoint: Qt.vector3d(0, 0, 0)
    property real fov: 30

    function fit() {
        var r = Math.max(bridge.radius, 50)
        distance = r / Math.sin(fov * Math.PI / 360) * 1.08
        focusPoint = bridge.center
    }
    function setPreset(name) {
        if (name === "iso")        { yaw = 35;  pitch = -28 }
        else if (name === "front") { yaw = 0;   pitch = 0 }
        else if (name === "side")  { yaw = 90;  pitch = 0 }
        else if (name === "top")   { yaw = 0;   pitch = -89 }
        fit()
    }
    function pickAt(x, y) {
        // pickAll returns every hit along the ray, nearest first. Prefer the
        // nearest SOLID part, so clicking through the see-through walls / pads
        // selects what is inside; fall back to the nearest see-through one
        // (click on the wall's edge / empty box area selects the box itself).
        var hits = view.pickAll(x, y)
        var chosen = null
        for (var i = 0; i < hits.length; ++i) {
            var h = hits[i]
            if (!h.objectHit || h.objectHit.meshId < 0) continue
            if (chosen === null) chosen = h
            if (h.objectHit.solid) { chosen = h; break }
        }
        if (chosen !== null)
            bridge.picked(chosen.objectHit.meshId, chosen.scenePosition.x,
                          chosen.scenePosition.y, chosen.scenePosition.z)
        else
            bridge.clearPick()
    }

    Connections {
        target: bridge
        function onSceneChanged() { root.fit() }
    }

    View3D {
        id: view
        anchors.fill: parent

        environment: SceneEnvironment {
            clearColor: bridge.background
            backgroundMode: SceneEnvironment.Color
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
        }

        // yaw node -> pitch node -> camera, so the two angles never interact
        Node {
            id: focusNode
            position: root.focusPoint
            Node {
                id: yawNode
                eulerRotation.y: root.yaw
                Node {
                    id: pitchNode
                    eulerRotation.x: root.pitch
                    PerspectiveCamera {
                        id: cam
                        z: root.distance
                        fieldOfView: root.fov
                        clipNear: Math.max(1, root.distance * 0.02)
                        clipFar: root.distance * 6 + bridge.radius * 4
                    }
                }
            }
        }

        // key + fill + back light; ambientColor keeps unlit faces readable
        DirectionalLight { eulerRotation: Qt.vector3d(-38, 28, 0);  brightness: 1.15; ambientColor: "#5a6664" }
        DirectionalLight { eulerRotation: Qt.vector3d(-22, -135, 0); brightness: 0.55 }
        DirectionalLight { eulerRotation: Qt.vector3d(40, 60, 0);   brightness: 0.25 }

        Repeater3D {
            model: bridge.meshes
            delegate: Model {
                property int meshId: modelData.id
                property bool solid: modelData.opacity >= 1
                geometry: modelData.geometry
                pickable: true
                visible: bridge.hiddenKinds.indexOf(modelData.kind) < 0
                y: bridge.explode * bridge.explodeStep * modelData.group
                materials: PrincipledMaterial {
                    baseColor: modelData.color
                    opacity: modelData.opacity
                    alphaMode: modelData.opacity < 1 ? PrincipledMaterial.Blend
                                                      : PrincipledMaterial.Opaque
                    roughness: 0.55
                    metalness: 0.0
                }
            }
        }

        // the clicked object, drawn unlit in the bright brand "digital green"
        Model {
            visible: bridge.hasHighlight
            geometry: bridge.highlightGeometry
            y: bridge.explode * bridge.explodeStep * bridge.highlightGroup
            pickable: false
            materials: DefaultMaterial {
                lighting: DefaultMaterial.NoLighting
                diffuseColor: "#00ffc3"
            }
        }
    }

    // ── mouse / touchpad ─────────────────────────────────────────────────
    // left-drag: orbit · Shift+left-drag or right/middle-drag: pan · wheel: zoom
    // click (no drag): select the part under the cursor
    DragHandler {
        id: orbit
        target: null
        acceptedButtons: Qt.LeftButton
        acceptedModifiers: Qt.NoModifier
        property real lastX: 0
        property real lastY: 0
        onActiveChanged: if (active) { lastX = 0; lastY = 0 }
        onTranslationChanged: {
            root.yaw -= (translation.x - lastX) * 0.4
            root.pitch = Math.max(-89, Math.min(60, root.pitch - (translation.y - lastY) * 0.4))
            lastX = translation.x; lastY = translation.y
        }
    }
    DragHandler {
        id: panShift
        target: null
        acceptedButtons: Qt.LeftButton
        acceptedModifiers: Qt.ShiftModifier
        property real lastX: 0
        property real lastY: 0
        onActiveChanged: if (active) { lastX = 0; lastY = 0 }
        onTranslationChanged: {
            root.panBy(translation.x - lastX, translation.y - lastY)
            lastX = translation.x; lastY = translation.y
        }
    }
    DragHandler {
        id: panButtons
        target: null
        acceptedButtons: Qt.RightButton | Qt.MiddleButton
        property real lastX: 0
        property real lastY: 0
        onActiveChanged: if (active) { lastX = 0; lastY = 0 }
        onTranslationChanged: {
            root.panBy(translation.x - lastX, translation.y - lastY)
            lastX = translation.x; lastY = translation.y
        }
    }
    function panBy(dx, dy) {
        var k = 2 * distance * Math.tan(fov * Math.PI / 360) / Math.max(1, height)
        var right = cam.mapDirectionToScene(Qt.vector3d(1, 0, 0))
        var up = cam.mapDirectionToScene(Qt.vector3d(0, 1, 0))
        focusPoint = Qt.vector3d(focusPoint.x - right.x * dx * k + up.x * dy * k,
                                 focusPoint.y - right.y * dx * k + up.y * dy * k,
                                 focusPoint.z - right.z * dx * k + up.z * dy * k)
    }
    WheelHandler {
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: (event) => {
            var f = Math.pow(0.9985, event.angleDelta.y)
            root.distance = Math.max(bridge.radius * 0.25, Math.min(bridge.radius * 12, root.distance * f))
        }
    }
    TapHandler {
        acceptedButtons: Qt.LeftButton
        onTapped: (point) => root.pickAt(point.position.x, point.position.y)
    }
}
