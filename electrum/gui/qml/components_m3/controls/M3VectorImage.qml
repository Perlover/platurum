import QtQuick

// A vector picture (an SVG file: the logo lockup, the mark in a QR code) fitted in the box the place gives it and
// shown SHARP. Qt draws an SVG for the density of the screen at the size asked for (`sourceSize`, in dp). Two things
// would soften or distort it, and are avoided here:
// - asked for both sides, Qt stretches the drawing to them; asked for one side, it keeps the proportions of the
//   picture. So only the side that limits the picture in the box is asked for (the proportions are read from the
//   picture as the file gives it);
// - a plain Image would fit or stretch that drawing into the item once more, by a fraction of a pixel. Here the
//   drawing is shown as it was made, one image pixel on one screen pixel: the inner Image has the size of the
//   drawing itself and is centred in the box on whole screen pixels.
// `fill` is the share of the box the picture may take (1: the whole box).
Item {
    id: root

    property url source
    property real fill: 1.0

    Image {
        id: natural
        visible: false
        source: root.source
    }
    readonly property bool _widthLimits: natural.implicitHeight > 0
        && width * natural.implicitHeight < height * natural.implicitWidth

    Image {
        readonly property real _density: Screen.devicePixelRatio
        source: natural.status === Image.Ready ? root.source : ''
        sourceSize.width: root._widthLimits ? root.width * root.fill : 0
        sourceSize.height: root._widthLimits ? 0 : root.height * root.fill
        x: Math.round((root.width - width) / 2 * _density) / _density
        y: Math.round((root.height - height) / 2 * _density) / _density
    }
}
