import QtQuick
import QtQuick.Controls.impl

// The waiting indicator of the Material 3 GUI: the knot of the Platurum mark (BR-89). Every place that waits shows
// this one control where Qt's ring (BusyIndicator) stood; the place says when it waits (`running`), as it did.
//
// The box and the knot. The control takes the box the place gives it (60 x 60 when the place gives none: the box of
// Qt's ring, so no layout moves). The knot is drawn in the largest square that fits in the box, in its middle: the
// square is the 240 field of the brand's drawing, the knot itself is five sixths of it wide and sits in it as the
// brand placed it. A knot narrower than 32 (a square under 38.4) is drawn with the thin drawing of the brand
// (knot-small), a wider one with the master.
//
// The animation: the knot stands still and an amber band travels along its ribbon, a -> b -> c, one lap in `period`
// ms; the band is a fifth of the ribbon long and passes under another strand wherever the ribbon does.
// Colours: the strands in m3.primary, the band in m3.markAmber. On a coloured container the place says `mono` and
// gives `color`: the whole knot is drawn in that one colour and the band is shown by brightness (the band is full,
// the strands dimmed).
//
// What moves the band. The band is drawn by a fragment shader over the three pictures of the strands
// (M3BusyIndicatorBand.frag.qsb, baked by contrib/platurum/make_icons.py from
// contrib/platurum/shaders/M3BusyIndicatorBand.frag). The item that shader draws is TURNED, a whole turn to a lap,
// by a RotationAnimator; the shader reads how far the item is turned, takes that as the place of the band's head,
// and draws the knot as if the item were not turned: the knot stands still, the band travels. Qt runs such an
// animator on the thread that draws, so the band keeps travelling while the app's main thread is busy (a large
// wallet being loaded), as Qt's ring did; a timer or an animation of a property stands still there. And the
// animator touches nothing but the item's place in the scene, which Qt keeps for it until the next picture is
// drawn - unlike a UniformAnimator, which hands the shader a number by reaching into the item itself from the
// drawing thread: a place that went away while its band ran could crash the app (seen with that form: 7 of 48
// processes died in a stress of knots that come and go).
// If the shader cannot be used (Qt's software renderer draws none; a device may refuse it) the knot is still
// drawn, without the band.
// The animation runs only while the knot can be seen: the place waits (`running`), the control is visible (itself
// and everything it is in) and the app is the active one. `animating` tells whether it runs. Not running, the
// control shows nothing, holds no picture and no item of its own, and keeps its box, as Qt's ring does.
//
// `paused` holds the band, and `phase` (0..1) says where the head of a held band is: the fraction of the ribbon's
// length counted from the crossing where strand a comes out from under strand b (for a still picture; the cells use
// the two). A band that runs starts from `phase`, and `phase` does not follow it: where a running band is, only the
// thread that draws knows.
Item {
    id: root

    property bool running: true
    property bool mono: false
    property color color: m3.primary

    property real phase: 0
    property bool paused: false
    readonly property bool animating: knot.item !== null && knot.item.moving

    implicitWidth: 60
    implicitHeight: 60

    // the side of the square of the knot, and which drawing is shown in it
    readonly property real side: Math.max(0, Math.min(width, height))
    readonly property string drawing: side * 200 / 240 < 32 ? 'small' : 'regular'

    // the time of one lap of the band, ms
    readonly property int period: 2000

    // one strand: its picture in one colour, as large as the square (Qt draws an SVG for the density of the screen
    // at the size asked for); with one colour for the whole knot the strands are dimmed and the band is not
    component Strand: IconImage {
        width: root.side
        height: root.side
        sourceSize.width: root.side
        sourceSize.height: root.side
        color: root.mono ? root.color : m3.primary
        opacity: root.mono ? 0.38 : 1
    }

    // The knot: made only while the place waits. A control that does not run holds no picture and no item of its
    // own, and shows nothing. (The longest wait of the app ends into a busy main thread: "Loading wallet" says it
    // no longer waits, and the thread then finishes the wallet for a second or more without coming round. The
    // screen keeps showing the knot all that time, and the band goes on travelling: what the animator turns stays
    // in the scene until the main thread next hands the scene over, as with Qt's ring.)
    Loader {
        id: knot

        active: root.running

        sourceComponent: Item {
            id: drawn

            readonly property alias moving: mover.running
            readonly property real _density: Screen.devicePixelRatio

            // the square of the knot: in the middle of the box, on whole pixels of the screen
            width: root.side
            height: root.side
            x: Math.round((root.width - width) / 2 * _density) / _density
            y: Math.round((root.height - height) / 2 * _density) / _density

            readonly property var _files: ({
                'regular': [Qt.resolvedUrl('../../../icons/platurum_knot_a.svg'),
                            Qt.resolvedUrl('../../../icons/platurum_knot_b.svg'),
                            Qt.resolvedUrl('../../../icons/platurum_knot_c.svg')],
                'small': [Qt.resolvedUrl('../../../icons/platurum_knot_small_a.svg'),
                          Qt.resolvedUrl('../../../icons/platurum_knot_small_b.svg'),
                          Qt.resolvedUrl('../../../icons/platurum_knot_small_c.svg')]
            })
            // --- the geometry of the knot: written by contrib/platurum/make_icons.py from the brand's drawings; do not edit
            // the shader of the band: baked 012694e3578b8ae192f2c1a8fe73db1515ced762c7abf44729d5725df5a1edbc,
            // from the source 621578f24bd3274b8fe55681d3ee9f684a6d122e610f6e906268b2ba293fc885
            readonly property var _knots: ({
                'regular': { centre: [120, 128.11], unit: 30.7034 },
                'small': { centre: [120, 128.5], unit: 32.1654 },
            })
            // --- end of the geometry of the knot
            readonly property var _knot: _knots[root.drawing]

            Strand { id: pictureA; source: drawn._files[root.drawing][0] }
            Strand { id: pictureB; source: drawn._files[root.drawing][1] }
            Strand { id: pictureC; source: drawn._files[root.drawing][2] }

            // The band: every pixel of a strand whose place along the ribbon lies between the tail and the head of
            // the band, in the band's colour. The shader takes the outline of each strand from its picture, so the
            // band has the strand's own edges and ends and is not drawn where the ribbon runs under another strand;
            // each strand owns a third of the ribbon, from the crossing it comes out of to the crossing it dives
            // under. The names below are the names the shader knows its inputs by. The item is as large as the
            // square and turns about its middle; the knot lies wholly inside the circle that stays covered.
            ShaderEffect {
                id: band

                anchors.fill: parent
                fragmentShader: 'M3BusyIndicatorBand.frag.qsb'

                property var strandA: pictureA
                property var strandB: pictureB
                property var strandC: pictureC
                // where the head of the band is while the item is not turned, laps of the ribbon; every turn of
                // the item by the animator below moves the head one lap on
                property real phase: root.phase
                // the length of the band, laps
                property real span: 0.2
                property color ink: root.mono ? root.color : m3.markAmber
                // the centre of the knot and one unit of the formula of the ribbon, in sides of the square
                property vector4d shape: Qt.vector4d(drawn._knot.centre[0] / 240, drawn._knot.centre[1] / 240,
                                                     drawn._knot.unit / 240, 0)
            }
            // one lap after another, on the thread that draws; stopped, the item is turned back, so that a held
            // band is where `phase` says
            RotationAnimator {
                id: mover

                target: band
                from: 0
                to: 360
                duration: root.period
                loops: Animation.Infinite
                running: root.running && root.visible && !root.paused
                         && Application.state === Qt.ApplicationActive
                onRunningChanged: {
                    if (!running)
                        band.rotation = 0
                }
            }
        }
    }
}
