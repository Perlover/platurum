import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// Outlined text field (Material containerStyle Outlined, Qt 6.5+) with a floating label and a
// supporting or error text below.
ColumnLayout {
    id: root

    property alias field: textField
    property alias text: textField.text
    property alias label: textField.placeholderText
    property alias readOnly: textField.readOnly
    property alias inputMethodHints: textField.inputMethodHints
    property alias validator: textField.validator
    property string supportingText
    property string errorText
    // Platurum (BR-44): while the on-screen keyboard is open and this field has the focus, it is scrolled to the top
    // of the page or dialog (M3KeyboardFollower), not just into view: a search leaves its suggestions the room
    // between it and the keyboard
    property bool riseToTop: false
    // the text as shown: the typed text with the word the keyboard is still composing (preeditText) in it; `text`
    // gets that word only once the keyboard commits it (Gboard: a space or a suggestion)
    property alias displayText: textField.displayText
    // Platurum (BR-50, BR-53): optional text drawn pale right after the shown text, a hint and not the field's text
    // (e.g. the rest of a name the search would take on Enter); '' (the default) draws nothing. Plain text; shown
    // only while the field has the focus and the cursor is at the end of the shown text (completionOffered); it
    // stands after a word the keyboard is still composing (so the completion is meant for displayText), follows the
    // field's own horizontal scroll and is cut at the field's right padding, and is not drawn at all while less than
    // its first visible character fits
    property string completion: ''
    // Platurum (BR-57): opt-in (default off) ways to take the completion on a phone, which has no Tab or right arrow
    // key: an arrow button inside the field at its right edge, shown while a completion is offered (the field keeps
    // the button's room on its right while this is on), and, while the pale hint is drawn, a tap anywhere on the
    // field (it then places no cursor: erasing still works). Both emit completionAccepted()
    property bool completionAcceptable: false
    // the arrow button's name (its text, shown to accessibility, not drawn: the button shows the icon only)
    property string completionActionName: ''
    // Platurum (BR-57): opt-in (default off): the Search key (Qt.Key_Search: a phone keyboard may send it from its
    // magnifier action key) emits accepted() as Return and Enter do
    property bool searchKeyAccepts: false
    // a completion is offered: there is one, the field has the focus, the cursor is at the end of the shown text.
    // cursorPosition and length leave out a word the keyboard still composes, so alone they take a cursor inside that
    // word for "at the end" (Gboard composes the last word again when the cursor is put inside it, and the field's
    // text loses that word: 0 == 0). While a word is composed, the position at the cursor's own point is asked the
    // way the input method asks it (it counts the composed word; positionAt() folds that word into one position):
    // the end of the shown text is displayText.length. Scrolling does not matter: both sides carry the same scroll
    readonly property bool completionOffered: root.completion !== '' && textField.activeFocus
        && textField.cursorPosition === textField.length
        && (textField.preeditText === ''
            || textField.inputMethodQuery(Qt.ImCursorPosition, Qt.point(textField.cursorRectangle.x,
                   textField.cursorRectangle.y + textField.cursorRectangle.height / 2))
               === textField.displayText.length)
    signal accepted()
    signal completionAccepted()

    // Platurum (BR-138): a field that offers a completion (the node search: Latin names and ids) is not mirrored — its
    // hint follows the typed text to the right and its arrow takes the completion at the right edge, as in English;
    // every other field follows the app (mirrored in Arabic and Persian)
    LayoutMirroring.enabled: completionAcceptable ? false : (parent ? parent.LayoutMirroring.enabled : false)
    LayoutMirroring.childrenInherit: true

    spacing: m3.space4

    TextField {
        id: textField
        Layout.fillWidth: true
        // Platurum (BR-138): in the mirrored app the text starts at the right (Qt mirrors an explicit AlignLeft; the
        // field's floating label follows it); otherwise the implicit alignment as before
        horizontalAlignment: LayoutMirroring.enabled ? TextInput.AlignLeft : undefined
        Material.containerStyle: Material.Outlined
        Material.accent: root.errorText !== '' ? m3.error : m3.primary
        font.pixelSize: m3.textStyle('bodyLarge').size
        color: m3.surfaceOn
        onAccepted: root.accepted()
        Keys.onPressed: (event) => {
            if (root.searchKeyAccepts && event.key === Qt.Key_Search) {
                event.accepted = true
                root.accepted()
            }
        }

        Binding {
            target: textField
            property: 'rightPadding'
            when: root.completionAcceptable
            value: completionButton.width + m3.space4
        }

        // the hint up to its first visible character (leading spaces included): the hint is drawn, and a tap on the
        // field takes it, only while at least that much of it fits; a sliver of a letter is no visible hint
        TextMetrics {
            id: completionLead
            font: textField.font
            text: (root.completion.match(/^\s*(?:[\uD800-\uDBFF][\uDC00-\uDFFF]|\S)/) || [root.completion])[0]
        }

        Text {
            id: completionText
            objectName: 'completionHint'
            // the end of the typed text, where the cursor stands while this is shown: the field's coordinates, padding
            // and horizontal scroll included (cursorRectangle notifies on scrolling too)
            readonly property rect _end: textField.cursorRectangle
            visible: root.completionOffered && width > 0 && width >= completionLead.advanceWidth
            x: _end.x + _end.width
            y: _end.y
            width: Math.max(0, textField.width - textField.rightPadding - x)
            height: _end.height
            clip: true
            verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText
            font: textField.font
            color: m3.surfaceVariantOn
            opacity: 0.6
            text: root.completion
        }

        // Platurum (BR-57): while the hint is drawn, a tap on any part of the field takes the completion.
        // Platurum (BR-152): a swipe up or down that starts on the field takes nothing (the rule of M3SwipeGuard.qml,
        // BR-72: a window that cannot move that way leaves the finger here, and the release inside would be a click):
        // `_swiped` once the finger has moved farther up or down than Qt.styleHints.startDragDistance and more than
        // sideways since the press, measured in the window (the finger's own movement: a field that moves under a
        // still finger is a tap); cleared by the next press
        MouseArea {
            id: completionTap
            objectName: 'completionTap'
            property point _start
            property bool _swiped: false
            anchors.fill: parent
            enabled: root.completionAcceptable && completionText.visible
            onPressed: (mouse) => {
                completionTap._start = completionTap.mapToItem(null, mouse.x, mouse.y)
                completionTap._swiped = false
            }
            onPositionChanged: (mouse) => {
                var p = completionTap.mapToItem(null, mouse.x, mouse.y)
                var dy = Math.abs(p.y - completionTap._start.y)
                if (dy > Qt.styleHints.startDragDistance && dy > Math.abs(p.x - completionTap._start.x))
                    completionTap._swiped = true
            }
            onClicked: {
                if (!completionTap._swiped)
                    root.completionAccepted()
            }
        }

        // Platurum (BR-57): the arrow takes the completion; it takes no focus, so the field keeps the keyboard and one
        // tap is enough
        M3IconButton {
            id: completionButton
            objectName: 'completionButton'
            visible: root.completionAcceptable && root.completionOffered
            anchors.right: parent.right
            anchors.rightMargin: m3.space4
            anchors.verticalCenter: parent.verticalCenter
            focusPolicy: Qt.NoFocus
            // the button's name for accessibility (a ToolButton takes its text); not Accessible.name: the app's Qt for
            // Android is built without accessibility, there the attached type does not exist and the file fails to load
            text: root.completionActionName
            iconName: 'arrow_forward'
            // Platurum (BR-152): a swipe up or down that starts on the arrow takes nothing either, by the same rule as
            // the field's tap above, measured in the window: an arrow that moves under a still finger is a tap (on
            // the lift Qt measures the press point in the arrow's new place; M3SwipeGuard reads it in the button's
            // own coordinates and would take that for a swipe). `_swiped` stays true after the release (Qt emits
            // clicked after released) and is cleared by the next press (click() presses too) or a cancel
            property point _start
            property bool _swiped: false
            onPressed: {
                completionButton._start = completionButton.mapToItem(null, completionButton.pressX,
                                                                     completionButton.pressY)
                completionButton._swiped = false
            }
            onPressYChanged: {
                var p = completionButton.mapToItem(null, completionButton.pressX, completionButton.pressY)
                var dy = Math.abs(p.y - completionButton._start.y)
                if (completionButton.pressed && dy > Qt.styleHints.startDragDistance
                        && dy > Math.abs(p.x - completionButton._start.x))
                    completionButton._swiped = true
            }
            onCanceled: completionButton._swiped = false
            onClicked: {
                if (!completionButton._swiped)
                    root.completionAccepted()
            }
        }
    }

    M3Text {
        Layout.fillWidth: true
        Layout.leftMargin: m3.space16
        Layout.rightMargin: m3.space16
        visible: text !== ''
        role: 'bodySmall'
        wrapMode: Text.Wrap
        lineHeightMode: Text.ProportionalHeight
        lineHeight: 1.0
        color: root.errorText !== '' ? m3.error : m3.surfaceVariantOn
        text: root.errorText !== '' ? root.errorText : root.supportingText
    }
}
