import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material

// Platurum (BR-375, design v2 §3): a list row with a checkbox on the right where the row and the box do DIFFERENT
// things — a backup place («Where to keep it» on the Channel backup page and in the sheet of places).
// - A tap on the row of a TICKED row emits opened() (the page shows where the backup lives); it never unticks.
// - A tap on the row of an UNTICKED row emits userToggled(true) (adding is safe; also «tick it again»).
// - Only the box unticks: userToggled(false) comes from the box alone. THE ROW NEVER EMITS userToggled(false).
// This is a deliberate departure from a Material list row with a checkbox (where the whole row is the box's target, as
// M3CheckRow): the owner lost a backup place to a tap on its card («a very dangerous click», BR-375). Do not «fix» it
// back to a row that toggles. A long press is a tap (no menu). (No `Accessible` here: the app's Qt for Android has no such type
// and a file that uses it does not load — tests/qml/test_qml_node_search.py, TestNoAccessibleAttachedType.)
// `checked` is meant to be BOUND to the model; the box goes back to that binding after a tap (the handler writes the
// model, the binding updates the row). Built as M3SwitchRow is (trailing, a guard on the row and one on the box, the
// row's guard cleared when the finger is lifted): a swipe up or down that starts on the row or on the box only scrolls.
// `iconName` (24 dp, at the left) turns into a `warning` icon in m3.tertiary when `trouble` is set (design v2 §4.2).
M3ListItem {
    id: root

    property string iconName
    property bool trouble: false
    // BR-729: the red dot after the headline, for what lit the dot of the Channels tab. Not M3ListItem's `badge`: that one
    // narrows the headline while it is shown, which can add a line to a name that fills its column
    property bool dot: false
    signal userToggled(bool checked)
    signal opened()

    // the headline and the reasons are never cut (design v2 §3, §9: no practical limit)
    headlineMaxLines: 100
    supportingMaxLines: 100

    checkable: false
    onClicked: {
        if (rowGuard.swiped)
            return
        if (root.checked)
            root.opened()
        else
            root.userToggled(true)
    }

    M3SwipeGuard {
        id: rowGuard
        button: root
    }
    on_FingerDownChanged: rowGuard.swiped = false

    M3Badge {
        parent: root.badgeItem.parent  // the headline
        inRow: true
        afterText: true
        visible: root.dot
    }

    leading: Component {
        M3Icon {
            objectName: 'checkOpenRowIcon'
            iconName: root.trouble ? 'warning' : root.iconName
            color: root.trouble ? m3.tertiary : m3.surfaceVariantOn
            mono: root.trouble  // a colour with a meaning: the one-colour mode (as every warning icon)
        }
    }

    trailing: Component {
        CheckBox {
            id: box
            objectName: 'checkOpenRowBox'
            // the touch target of the box is at least 48 x 48 dp (design v2 §3)
            implicitWidth: Math.max(48, implicitContentWidth + leftPadding + rightPadding, implicitIndicatorWidth)
            implicitHeight: Math.max(48, implicitIndicatorHeight)
            checked: root.checked
            enabled: root.enabled
            checkable: !boxGuard.swiped
            M3SwipeGuard {
                id: boxGuard
                button: box
            }
            onToggled: {
                var value = box.checked
                box.checked = Qt.binding(function() { return root.checked })
                if (!boxGuard.swiped)
                    root.userToggled(value)
            }
        }
    }
}
