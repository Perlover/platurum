import QtQuick
import QtQuick.Controls.impl

// One icon of the Material 3 GUI, asked by its NAME (`iconName`, a name of the catalogue `m3.icons`:
// components_m3/M3IconCatalogue.qml). This file is the only place that knows where the drawings are and how one
// is shown; every control and page shows an icon through it.
//
// Which drawing: icons come in SETS (one style of drawing each), and `m3.iconSet` is the current one (the "Icon
// theme" setting). An icon is drawn from the current set: `iconSet` follows it, and only the choice of the icon
// theme gives an icon another set (it shows every theme in its own drawings). A name is drawn from the icon's set;
// a name that set lacks, from the default set; a name the default set lacks too has no drawing (there is no other
// drawing of an icon: the old one-colour PNG icons are gone, BR-83). A change of the set re-draws the icon at once.
// A drawing of a set is a two-colour master, laid out as two layers (contrib/platurum/make_m3_icons.py), and has
// two modes; the PLACE chooses with `mono`:
//   two colours - the base in m3.primary, the amber part in m3.iconAmber: on neutral ground (`mono: false`);
//   one colour  - the whole drawing in `color`, the colour the place gives: `mono: true` (a coloured container,
//                 a colour that carries a meaning). Also, whatever `mono` says: a disabled icon, and an icon
//                 smaller than 18 (the amber part is lost there).
// A name that has no drawing at all shows nothing and is reported (console.warn), once.
// The name and the set may change while the icon is on the screen: the icon then shows the other drawing.
Item {
    id: root

    property string iconName
    // the set the icon is drawn from: the current one, unless the place shows the icons of another theme
    property string iconSet: m3.iconSet
    property int size: 24
    property color color: m3.surfaceVariantOn
    property bool mono: false

    // Where the drawing of `name` comes from while `set` is the current set: the name of the set that draws it, ''
    // for a name without a drawing (and for no name).
    // Everything below that depends on the drawing asks this function with the three inputs of the icon (iconName,
    // iconSet, m3.icons) in one binding of its own. A binding put together from two properties derived from them
    // (the set in one, the form in another) sees, for a moment after the name or the set has changed, one of them
    // new and the other old, and asks Qt for a file that does not exist.
    function _origin(name, set, icons) {
        if (name === '')
            return ''
        var sets = icons.sets
        if (sets[set] !== undefined && sets[set][name] === true)
            return set
        var fallback = icons.defaultSet
        if (sets[fallback] !== undefined && sets[fallback][name] === true)
            return fallback
        return ''
    }
    // the file of one layer of that drawing ('base' or 'accent'); '' when there is none
    function _file(name, set, icons, layer) {
        var origin = _origin(name, set, icons)
        if (origin === '')
            return ''
        return Qt.resolvedUrl(_dir + origin + '/' + name + '.' + layer + '.svg')
    }

    // the set the icon is drawn from ('' when no set draws the name), and the kind of drawing: 'duo' (the two
    // layers of a set's master) or '' (nothing to show)
    readonly property string drawnSet: _origin(iconName, iconSet, m3.icons)
    readonly property string form: drawnSet === '' ? '' : 'duo'
    readonly property bool twoColour: form === 'duo' && !mono && enabled && size >= 18

    implicitWidth: form !== '' ? size : 0
    implicitHeight: form !== '' ? size : 0
    width: size
    height: size

    // The report of a name without a drawing. It is made when the bindings have settled (Qt.callLater), not at
    // the moment the name changes: a place may pass through a name it does not keep. The same name is not
    // reported twice in a row, whatever happens to the set meanwhile.
    readonly property string _missing: iconName !== '' && _origin(iconName, iconSet, m3.icons) === '' ? iconName : ''
    property string _reported
    on_MissingChanged: {
        if (_missing !== '')
            Qt.callLater(_report)
    }
    function _report() {
        if (_missing === '' || _missing === _reported)
            return
        _reported = _missing
        console.warn('M3Icon: no icon named "' + _missing + '" in the catalogue')
    }

    readonly property string _dir: '../../../icons/m3/'

    // Platurum (BR-138): the icons that point a way (back, forward, open, send, receive, a list, the question mark of
    // Arabic and Persian) are drawn mirrored in the mirrored app (Arabic, Persian: LayoutMirroring, set by main.qml);
    // every other icon (check, copy, info, QR, the logo's bolt…) never. The names Material mirrors for a right-to-left
    // language, among those of the catalogue (M3IconCatalogue.qml)
    readonly property var mirroredInRtl: ({ 'arrow_back': true, 'arrow_forward': true, 'chevron_right': true,
                                            'send': true, 'open_in_new': true, 'help': true, 'list': true,
                                            'north_east': true, 'south_west': true, 'backspace': true })
    readonly property bool drawnMirrored: LayoutMirroring.enabled && mirroredInRtl[iconName] === true
    transform: Scale {
        origin.x: root.width / 2
        xScale: root.drawnMirrored ? -1 : 1
    }

    // one layer: an image tinted in one colour, centred in the icon. Sharpness: for an SVG Qt multiplies
    // `sourceSize` by the density of the screen itself, so a layer is asked for at the size of the icon in dp
    component Layer: IconImage {
        x: (root.width - implicitWidth) / 2
        y: (root.height - implicitHeight) / 2
        sourceSize.width: root.size
        sourceSize.height: root.size
    }

    // A layer that has no file is hidden, not only left without a source: Qt's IconImage keeps the picture it has
    // when its source becomes empty, so an icon whose name went away (or lost its drawing) would go on showing the
    // drawing it had.
    Layer {
        visible: root.form === 'duo'
        source: root._file(root.iconName, root.iconSet, m3.icons, 'base')
        color: root.twoColour ? m3.primary : root.color
    }

    Layer {
        visible: root.form === 'duo'
        source: root._file(root.iconName, root.iconSet, m3.icons, 'accent')
        color: root.twoColour ? m3.iconAmber : root.color
    }
}
