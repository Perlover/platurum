import QtQuick
import QtQuick.Controls.impl

// One icon of the Material 3 GUI, asked by its NAME (`iconName`, a name of the catalogue `m3.icons`:
// components_m3/M3IconCatalogue.qml). This file is the only place that knows where the drawings are and how one
// is shown; every control and page shows an icon through it.
//
// Which drawing: icons come in SETS (one style of drawing each), and `m3.iconSet` is the current one. A name is
// drawn from the current set; a name that set lacks, from the default set; a name the default set lacks too keeps
// its old one-colour PNG (72x72 px). A change of `m3.iconSet` re-draws the icon at once.
// A drawing of a set is a two-colour master, laid out as two layers (contrib/platurum/make_m3_icons.py), and has
// two modes; the PLACE chooses with `mono`:
//   two colours - the base in m3.primary, the amber part in m3.markAmber: on neutral ground (`mono: false`);
//   one colour  - the whole drawing in `color`, the colour the place gives: `mono: true` (a coloured container,
//                 a colour that carries a meaning). Also, whatever `mono` says: a disabled icon, and an icon
//                 smaller than 18 (the amber part is lost there).
// An old PNG drawing is always drawn in `color`.
// A name that has no drawing at all shows nothing and is reported (console.warn).
Item {
    id: root

    property string iconName
    property int size: 24
    property color color: m3.surfaceVariantOn
    property bool mono: false

    // the set the icon is drawn from ('' when no set draws the name), and the kind of drawing: 'duo' (the two
    // layers of a set's master), 'png' (the old drawing) or '' (nothing to show)
    readonly property string drawnSet: {
        if (iconName === '')
            return ''
        var sets = m3.icons.sets
        if (sets[m3.iconSet] !== undefined && sets[m3.iconSet][iconName] === true)
            return m3.iconSet
        var fallback = m3.icons.defaultSet
        return sets[fallback] !== undefined && sets[fallback][iconName] === true ? fallback : ''
    }
    readonly property string form: drawnSet !== '' ? 'duo'
        : iconName !== '' && m3.icons.png[iconName] === true ? 'png' : ''
    readonly property bool twoColour: form === 'duo' && !mono && enabled && size >= 18

    implicitWidth: form !== '' ? size : 0
    implicitHeight: form !== '' ? size : 0
    width: size
    height: size

    property bool _ready: false
    onIconNameChanged: _report()
    Component.onCompleted: {
        _ready = true
        _report()
    }
    function _report() {
        if (_ready && iconName !== '' && form === '')
            console.warn('M3Icon: no icon named "' + iconName + '" in the catalogue')
    }

    // Sharpness. For an SVG Qt multiplies `sourceSize` by the density of the screen itself. For a PNG it does not:
    // `sourceSize` is in image pixels, so a 72 px file asked for at 24 was scaled down to 24 px when it was loaded
    // and then stretched over the 24 dp of a dense screen (blurred at any density above 1). So a PNG is asked
    // for in screen pixels (`_side`) and the loaded image, which is that many pixels, is scaled back by the density:
    // one image pixel on one screen pixel. Qt never enlarges a PNG when it loads it: where the icon needs more
    // pixels than the file has, the whole file comes back and is stretched over the icon. At a density of 1 this
    // is the same request and the same geometry as before.
    readonly property bool _png: form === 'png'
    readonly property real _density: _png ? Screen.devicePixelRatio : 1
    readonly property int _side: Math.round(size * _density)
    readonly property string _dir: '../../../icons/m3/'
    readonly property string _layers: _dir + drawnSet + '/' + iconName

    // one layer: an image tinted in one colour, centred in the icon
    component Layer: IconImage {
        // (only a PNG can come back smaller than asked; an SVG is drawn as large as asked)
        readonly property real _k: !root._png || implicitWidth <= 0 || implicitWidth >= root._side
            ? 1 / root._density : root.size / implicitWidth
        x: (root.width - implicitWidth * _k) / 2
        y: (root.height - implicitHeight * _k) / 2
        transformOrigin: Item.TopLeft
        scale: _k
        sourceSize.width: root._side
        sourceSize.height: root._side
    }

    Layer {
        source: root.form === 'png' ? Qt.resolvedUrl(root._dir + root.iconName + '.png')
            : root.form === 'duo' ? Qt.resolvedUrl(root._layers + '.base.svg')
            : ''
        color: root.twoColour ? m3.primary : root.color
    }

    Layer {
        visible: root.form === 'duo'
        source: root.form === 'duo' ? Qt.resolvedUrl(root._layers + '.accent.svg') : ''
        color: root.twoColour ? m3.markAmber : root.color
    }
}
