import QtQuick

// Platurum (BR-256): the small Material 3 badge, a dot that marks something new (design whats-new v2 4.8): a circle in
// the role m3.badge; 6 dp on an icon (icons do not grow with the text size); in a list row (after the headline) 6 dp at
// the text size 100 % and 8 dp when the text is larger (inRow). It says nothing to TalkBack: the Android build of Qt
// has no accessibility (controls/M3TextField.qml).
Rectangle {
    property bool inRow: false
    readonly property int size: inRow && m3.textScale > 1 ? 8 : 6
    objectName: 'm3Badge'
    width: size
    height: size
    radius: size / 2
    color: m3.badge
}
