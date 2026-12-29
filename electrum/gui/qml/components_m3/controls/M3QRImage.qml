import QtQuick
import QtQuick.Controls

// QR code of the Material 3 GUI.
// repeats: components/controls/QRImage.qml:1-92 (qrdata, render, enableToggleText, isTextState,
// clicked(), QRIP dimensions, the logo in the middle, the encoded text on tap, max screen brightness while
// visible). The QR stays black on white in both themes (scanners need it); Material 3 adds only a white
// rounded frame (radius M, quiet zone of m3.space8 around the code), so on a dark surface the code keeps its
// edge. The size of the item is the size of the code plus the frame.
Item {
    id: root
    property string qrdata
    property bool render: true // init to false, then set true if render needs delay
    property bool enableToggleText: false  // if true, clicking the QR code shows the encoded text
    property bool isTextState: false    // internal state, if the above is enabled
    // Platurum (BR-193, plan lnurl-success D8″): a text that must be drawn exactly as it is (a service's reply: «%2F», «%»,
    // a line break, «#») goes encoded to the exact provider 'qrexact', which decodes it once (Qt passes an image URL
    // nearly as written, re-encoding a line break and a lone «%»); the size is computed from `qrdata` itself, the string
    // drawn. Off (every other caller): 'image://qrgen/' + qrdata as before.
    property bool encodeData: false

    signal clicked()

    property var _qrprops: QRIP.getDimensions(qrdata)

    width: frame.width
    height: frame.height

    Rectangle {
        id: frame
        width: r.width + 2 * m3.space8
        height: width
        radius: m3.radiusM
        color: 'white'
    }

    Rectangle {
        id: r
        x: m3.space8
        y: m3.space8
        width: _qrprops.qr_pixelsize
        height: width
        color: 'white'
    }

    Image {
        x: r.x
        y: r.y
        source: qrdata && render
            ? (root.encodeData ? 'image://qrexact/' + encodeURIComponent(qrdata) : 'image://qrgen/' + qrdata)
            : ''
        visible: !isTextState

        Rectangle {  // container for logo inside qr code
            visible: root.render && _qrprops.valid
            color: 'white'
            x: (parent.width - width) / 2
            y: (parent.height - height) / 2
            width: _qrprops.icon_pixelsize
            height: _qrprops.icon_pixelsize

            M3VectorImage {
                visible: _qrprops.valid
                // Platurum: the knot of the logo, the vector master itself (contrib/platurum/make_icons.py copies
                // it); a brand picture, not an icon of the set. It takes 0.9 of its box, as before
                source: Qt.resolvedUrl('../../../icons/platurum_qr_mark.svg')
                x: 1
                y: 1
                width: parent.width - 2
                height: parent.height - 2
                fill: 0.9
            }
        }
        M3Text {
            visible: !_qrprops.valid
            text: qsTranslate('QRImage', 'Data too big for QR')
            role: 'bodyMedium'
            color: 'black'
            anchors.centerIn: parent
        }
    }

    Label {
        visible: isTextState
        text: qrdata
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
        elide: Text.ElideRight
        x: r.x
        y: r.y
        horizontalAlignment: Qt.AlignHCenter
        verticalAlignment: Qt.AlignVCenter
        color: 'black'
        font.family: FixedFont
        font.pixelSize: text.length < 64
            ? m3.textStyle('titleLarge').size
            : m3.textStyle('bodyMedium').size
        width: r.width
        height: r.height
    }

    // Platurum (BR-152): a swipe up or down that starts on the code toggles nothing and emits no clicked (the rule of
    // M3SwipeGuard.qml, BR-72: a window that cannot move that way leaves the finger here, and the release inside would
    // be a click; the 2FA window's QR copies its secret on clicked): `_swiped` once the finger has moved farther up or
    // down than Qt.styleHints.startDragDistance and more than sideways since the press, measured in the window (a
    // scaled QR — ReceivePage — counts the finger's pixels, and a QR that moves under a still finger is a tap);
    // cleared by the next press
    MouseArea {
        id: tapArea
        property point _start
        property bool _swiped: false
        anchors.fill: parent
        onPressed: (mouse) => {
            tapArea._start = tapArea.mapToItem(null, mouse.x, mouse.y)
            tapArea._swiped = false
        }
        onPositionChanged: (mouse) => {
            var p = tapArea.mapToItem(null, mouse.x, mouse.y)
            var dy = Math.abs(p.y - tapArea._start.y)
            if (dy > Qt.styleHints.startDragDistance && dy > Math.abs(p.x - tapArea._start.x))
                tapArea._swiped = true
        }
        onClicked: {
            if (tapArea._swiped)
                return
            if (enableToggleText) {
                root.isTextState = !root.isTextState
            } else {
                root.clicked()
            }
        }
    }

    onVisibleChanged: {
        if (root.visible) {
            // set max brightness to make qr code easier to scan
            if (AppController.isMaxBrightnessOnQrDisplayEnabled()) {
                AppController.setMaxScreenBrightness()
            }
        } else {
            AppController.resetScreenBrightness()
        }
    }
}
