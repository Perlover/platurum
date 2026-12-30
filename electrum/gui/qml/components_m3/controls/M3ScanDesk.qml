import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import org.electrum 1.0

// The scanner of a computer (m3.desktop), the content of ScanDialog there; on a phone that is M3QRScan.
// Two views, never both. `looking`: the picture of the camera over all of the room, a code anywhere in it is read, and on
// it the button «Paste» (Ctrl+V does the same) and, with several cameras, the choice of one. Otherwise the field: a code is
// pasted or typed there; `why` says in one line why it is shown instead of the picture. The field comes by itself when there
// is no camera, it does not work or gives no picture, it is unplugged, or the QR library or QtMultimedia is not there (the
// camera is loaded by its URL for that); and when «Paste» finds no text. From it a button leads to the camera, if there is one,
// and another one to the choice, if there are several.
// What was scanned, pasted and typed leaves by the same foundText(). It may be a private key: nothing of it is logged.
// The camera is on only while its picture is looked at: not in the field, not after stop(), not while the window is
// minimised or another one is in front (Wayland does not tell a minimised window from one that lost the focus).
FocusScope {
    id: root

    property string hint
    property bool looking: false
    property string why: ''
    // how long the camera may give no frame before it is taken for one that does not work, ms
    property int patience: 8000

    readonly property bool cameraReady: qr.available && camera.item !== null && camera.item.cameras.length > 0
    readonly property bool severalCameras: cameraReady && camera.item.cameras.length > 1
    readonly property bool holdsInput: field.text !== ''
    property bool _ended: false
    // the choice of a camera, while it is open. Meanwhile no code is found, and a camera that says nothing or does not work
    // is not given up: the person is about to take another one. Its handlers live here, so it never stays open without this
    property QtObject _choice: null

    signal foundText(data: string)

    // the window closes: no camera, and nothing is found any more
    function stop() {
        _ended = true
        looking = false
        _closeChoice()
    }
    Component.onDestruction: stop()

    // puts the focus where the keys are wanted: the cursor into the field, or the frame on «Paste»
    function takeFocus() {
        if (looking)
            pasteOnPicture.forceActiveFocus(Qt.TabFocusReason)
        else
            field.textArea.forceActiveFocus(Qt.TabFocusReason)
    }

    function showCamera() {
        if (_ended || !cameraReady)
            return
        why = ''
        qr.reset()
        looking = true
        takeFocus()
    }

    function showField(reason) {
        if (_ended)
            return
        why = reason
        looking = false
        _closeChoice()
        takeFocus()
    }

    function paste() {
        var text = AppController.clipboardToText().trim()
        if (text !== '')
            _found(text)
        else
            showField(qsTranslate('SendDialog', 'Clipboard is empty'))
    }

    function submit() {
        var text = field.text.trim()
        if (text !== '')
            _found(text)
    }

    // (the window that hears it closes, stop(): nothing here is there to be pressed again while it goes away)
    function _found(text) {
        looking = false
        foundText(text)
    }

    function _chooseCamera() {
        _choice = camerasDialog.createObject(app, {
            title: qsTranslate('ScanDialog', 'Camera'),
            model: camera.item.cameras,
            currentValue: camera.item.current
        })
        _choice.open()
    }

    function _closeChoice() {
        if (_choice)
            _choice.doReject()
    }

    Component.onCompleted: {
        if (cameraReady)
            showCamera()
        else if (qr.available && camera.item)
            showField(qsTranslate('ScanDialog', 'No camera found. Paste the code instead.'))
        else
            showField(qsTranslate('ScanDialog', 'The camera cannot be used here. Paste the code instead.'))
    }

    // unplugged while it was looked at, or one was being chosen (with another one plugged in, M3ScanCamera goes on with that)
    onCameraReadyChanged: {
        if (!cameraReady && (looking || _choice))
            showField(qsTranslate('ScanDialog', 'The camera is disconnected. Paste the code instead.'))
    }

    Loader {
        id: camera
        anchors.fill: parent
        visible: root.looking
        source: 'M3ScanCamera.qml'
        onLoaded: {
            item.active = Qt.binding(() => root.looking
                                           && Qt.application.state === Qt.ApplicationActive
                                           && root.Window.visibility !== Window.Minimized)
            item.chosen = ''
        }
    }

    QRParser {
        id: qr
        wholeFrame: true
        videoSink: available && camera.item ? camera.item.videoSink : null
        onDataChanged: {
            // (a frame that was being decoded when the picture was left, or the choice opened, does not count)
            if (qr.data && root.looking && !root._choice)
                root._found(qr.data)
        }
    }

    function _cameraFailed() {
        if (looking && !_choice)
            showField(qsTranslate('ScanDialog', 'The camera does not work. Another program may be using it. Paste the code instead.'))
    }

    Connections {
        target: camera.item
        function onFrame() {
            if (silence.running)
                silence.restart()
        }
        // (later: it may say so while it is being switched on, inside the binding above)
        function onFailed() { Qt.callLater(root._cameraFailed) }
    }

    Timer {
        id: silence
        interval: root.patience
        running: camera.item !== null && camera.item.active && !root._choice
        onTriggered: root._cameraFailed()
    }

    Shortcut {
        sequences: [StandardKey.Paste]
        autoRepeat: false
        enabled: !root._ended && !field.textArea.activeFocus   // (in the field it is the field's own)
        onActivated: root.paste()
    }

    Component {
        id: camerasDialog
        M3OptionsDialog {
            onSelected: (value) => {
                camera.item.chosen = value
                if (!root.looking)   // (chosen over the field)
                    root.showCamera()
            }
            // (as it begins to close, not once it is gone: what the camera chosen says at once is heard)
            onAboutToHide: {
                root._choice = null
                qr.reset()   // a code found meanwhile is forgotten, or no other one would be looked for
            }
            onClosed: destroy()
        }
    }

    // --- the picture ---
    Item {
        anchors.fill: parent
        visible: root.looking

        M3BusyIndicator {
            objectName: 'waiting'
            anchors.centerIn: parent
            visible: camera.item !== null && camera.item.active && !camera.item.picture
            running: visible
        }

        Rectangle {
            objectName: 'hint'
            visible: root.hint !== ''
            anchors {
                top: parent.top
                topMargin: m3.space24
                horizontalCenter: parent.horizontalCenter
            }
            width: Math.min(hintText.implicitWidth, parent.width - 2 * m3.space24)
            height: hintText.implicitHeight
            radius: m3.radiusS
            color: m3.inverseSurface
            opacity: 0.9

            M3Text {
                id: hintText
                width: parent.width
                leftPadding: m3.space16
                rightPadding: m3.space16
                topPadding: m3.space12
                bottomPadding: m3.space12
                role: 'bodyMedium'
                color: m3.inverseSurfaceOn
                wrapMode: Text.Wrap
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                horizontalAlignment: Text.AlignHCenter
                text: root.hint
            }
        }

        // the buttons and the frame of the focus around them stand on a ground of their own: the picture has any colour
        Rectangle {
            anchors.fill: onPicture
            anchors.margins: -m3.space12
            radius: m3.radiusXL
            color: m3.surface
        }

        // (in the middle: a Flow has no alignment of its own, so it is as wide as its buttons in one row, if they fit)
        Flow {
            id: onPicture
            objectName: 'onPicture'
            anchors {
                bottom: parent.bottom
                bottomMargin: m3.space32
                horizontalCenter: parent.horizontalCenter
            }
            readonly property real _room: parent.width - 2 * m3.space32
            width: Math.min(_room, pasteOnPicture.width + (cameraChoice.visible ? spacing + cameraChoice.width : 0))
            spacing: m3.space8

            M3Button {
                id: pasteOnPicture
                objectName: 'pasteOnPicture'
                width: Math.min(Math.ceil(implicitWidth), onPicture._room)
                size: 56
                iconName: 'content_paste'
                text: qsTranslate('SendDialog', 'Paste')
                onClicked: root.paste()
            }
            M3Button {
                id: cameraChoice
                objectName: 'cameraChoice'
                width: Math.min(Math.ceil(implicitWidth), onPicture._room)
                visible: root.severalCameras
                size: 56
                variant: 'tonal'
                iconName: 'swap_horiz'
                text: qsTranslate('ScanDialog', 'Camera')
                onClicked: root._chooseCamera()
            }
        }
    }

    // --- the field ---
    Flickable {
        id: form
        anchors.fill: parent
        visible: !root.looking && !root._ended
        contentHeight: column.height + 2 * m3.space16
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        clip: true

        ColumnLayout {
            id: column
            x: (form.width - width) / 2
            y: m3.space16
            width: Math.min(form.width - 2 * m3.space16, m3.maxContentWidth)
            // (in a low window the field gives up some of its height, so that every button is seen; then the form scrolls)
            height: Math.max(implicitHeight - field.spare, Math.min(implicitHeight, form.height - 2 * m3.space16))
            spacing: m3.space16

            M3InfoText {
                objectName: 'why'
                Layout.fillWidth: true
                visible: root.why !== ''
                text: root.why
            }

            M3TextArea {
                id: field
                objectName: 'field'
                readonly property real spare: Math.max(0, implicitHeight - Math.max(64, placeholderHeight))
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: Math.max(implicitHeight, placeholderHeight)
                Layout.maximumHeight: Layout.preferredHeight
                placeholderText: qsTranslate('ScanDialog', 'Paste or type the code')
                inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                // Tab leaves the field, and Enter goes to the button that a second Enter presses; Shift+Enter is a new line
                // (there may be several keys, one on a line), Enter with any other key nothing
                textArea.Keys.onTabPressed: next.enabled ? next.forceActiveFocus(Qt.TabFocusReason)
                                                         : pasteInForm.forceActiveFocus(Qt.TabFocusReason)
                textArea.Keys.onReturnPressed: (event) => _enter(event)
                textArea.Keys.onEnterPressed: (event) => _enter(event)
                function _enter(event) {
                    var held = event.modifiers & ~Qt.KeypadModifier
                    if (held === Qt.ShiftModifier)
                        event.accepted = false   // the field's own
                    else if (held === Qt.NoModifier && next.enabled)
                        next.forceActiveFocus(Qt.TabFocusReason)
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: m3.space8

                M3Button {
                    id: next
                    objectName: 'next'
                    width: Math.min(Math.ceil(implicitWidth), parent.width)
                    enabled: field.text.trim() !== ''
                    text: qsTranslate('Wizard', 'Next')
                    onClicked: root.submit()
                }
                M3Button {
                    id: pasteInForm
                    objectName: 'pasteInForm'
                    width: Math.min(Math.ceil(implicitWidth), parent.width)
                    variant: 'tonal'
                    iconName: 'content_paste'
                    text: qsTranslate('SendDialog', 'Paste')
                    onClicked: root.paste()
                }
                M3Button {
                    objectName: 'toCamera'
                    width: Math.min(Math.ceil(implicitWidth), parent.width)
                    visible: root.cameraReady
                    variant: 'tonal'
                    iconName: 'qr_code_scanner'
                    text: qsTranslate('ScanDialog', 'Use the camera')
                    onClicked: root.showCamera()
                }
                // (here too: a camera that refuses at once leaves no time to press the one on the picture)
                M3Button {
                    objectName: 'cameraChoiceInForm'
                    width: Math.min(Math.ceil(implicitWidth), parent.width)
                    visible: root.severalCameras
                    variant: 'tonal'
                    iconName: 'swap_horiz'
                    text: qsTranslate('ScanDialog', 'Camera')
                    onClicked: root._chooseCamera()
                }
            }
        }
    }
}
