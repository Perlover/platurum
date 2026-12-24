import QtQuick
import QtQuick.Layouts

import "controls"

// Platurum (BR-539, 1.1.1, the owner's variant 2): the quiet card «Channel checks in the background» at the top of the
// Channels tab, instead of the window of 1.1.0 at the start. Shown while Android (12+) may pause the app when it is not
// opened for a few months, which stops the check of the channels (Network.unusedAppCard: 'ask'), until the person
// hides it. It names the switch as this phone's settings do (Samsung; the stock Android 15 and later, 12 to 14 —
// Network.unusedAppSwitchKind, measured on the emulator's Android 14 and 15), and its button opens the
// system screen nearest to that switch. On the way back from there the card itself says what happened: «Done» (the
// green card, gone once the tab is left) or «The switch is still on» with the same button.
// Every text is the app's language, as the rest of the card: a person reading the app in another language than the
// phone still reads the switch's name in the language they chose (the phone's own string is not available to the app).
// The Settings row (SettingsTab, unusedAppRow) stays as it was.
M3Card {
    id: card
    objectName: 'unusedAppCard'

    readonly property string cardState: typeof Network !== 'undefined' && Network !== null
        && typeof Network.unusedAppCard === 'string' ? Network.unusedAppCard : ''
    readonly property bool done: cardState === 'done'
    readonly property string switchKind: typeof Network !== 'undefined' && Network !== null
        && typeof Network.unusedAppSwitchKind === 'string' ? Network.unusedAppSwitchKind : 'pause'

    // BR-729: a button of the card pressed: the dot of its title goes out
    function _pressed() {
        if (typeof Network.unusedAppCardPressed === 'function')
            Network.unusedAppCardPressed()
    }

    visible: cardState !== ''
    color: done ? m3.successContainer : m3.surfaceContainerLow
    contentColor: done ? m3.successContainerOn : m3.surfaceOn

    ColumnLayout {
        width: parent.width
        spacing: m3.space8

        RowLayout {
            Layout.fillWidth: true
            spacing: m3.space8
            M3Icon {
                Layout.alignment: Qt.AlignTop
                iconName: card.done ? 'check_circle' : 'schedule'
                size: 20
                color: card.done ? m3.successContainerOn : m3.primary
                mono: true
            }
            M3Text {
                objectName: 'unusedAppCardTitle'
                Layout.fillWidth: true
                role: 'titleSmall'
                color: card.contentColor
                wrapMode: Text.Wrap
                text: card.done ? qsTr('Done: Platurum will keep checking your channels')
                                : qsTr('Channel checks in the background')

                // BR-729: the card lit the dot of the tab and was not pressed since
                M3Badge {
                    inRow: true
                    afterText: true
                    visible: typeof Network !== 'undefined' && Network !== null && Network.unusedAppCardTitleDot === true
                }
            }
        }

        M3Text {
            Layout.fillWidth: true
            visible: !card.done
            role: 'bodyMedium'
            color: m3.surfaceVariantOn
            wrapMode: Text.Wrap
            text: qsTr('If Platurum is not opened for a few months, Android may pause it, and the channel checks stop.')
        }

        // where the switch is and its exact name on this phone
        Rectangle {
            Layout.fillWidth: true
            visible: !card.done
            implicitHeight: hintColumn.implicitHeight + 2 * m3.space12
            radius: m3.radiusM
            color: m3.surfaceContainerHigh

            RowLayout {
                x: m3.space12
                y: m3.space12
                width: parent.width - 2 * m3.space12
                spacing: m3.space12
                M3Icon {
                    Layout.alignment: Qt.AlignTop
                    iconName: 'settings'
                    size: 20
                    color: m3.surfaceVariantOn
                    mono: true
                }
                ColumnLayout {
                    id: hintColumn
                    Layout.fillWidth: true
                    spacing: 2
                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodySmall'
                        color: m3.surfaceVariantOn
                        wrapMode: Text.Wrap
                        text: qsTr("In Platurum's settings, turn off:")
                    }
                    M3Text {
                        objectName: 'unusedAppCardSwitch'
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        color: m3.surfaceOn
                        wrapMode: Text.Wrap
                        text: card.switchKind === 'samsung' ? qsTr('“Remove permissions if app is unused”')
                            : card.switchKind === 'manage' ? qsTr('“Manage app if unused”')
                            : qsTr('“Pause app activity if unused”')
                    }
                }
            }
        }

        // back from the settings with the switch still on
        RowLayout {
            Layout.fillWidth: true
            visible: card.cardState === 'still'
            spacing: m3.space8
            M3Icon {
                Layout.alignment: Qt.AlignTop
                iconName: 'info'
                size: 18
                color: m3.tertiary
                mono: true
            }
            M3Text {
                objectName: 'unusedAppCardStill'
                Layout.fillWidth: true
                role: 'labelLarge'
                color: m3.tertiary
                wrapMode: Text.Wrap
                text: qsTr('The switch is still on')
            }
        }

        // the buttons side by side when they fit, else one above the other
        Flow {
            Layout.fillWidth: true
            visible: !card.done
            spacing: m3.space8
            CardButton {
                objectName: 'unusedAppCardOpen'
                variant: 'tonal'
                text: qsTranslate('Preferences', 'Open settings')
                onClicked: {
                    card._pressed()
                    Network.openUnusedAppSettingsFromCard()
                }
            }
            CardButton {
                objectName: 'unusedAppCardHide'
                variant: 'text'
                text: qsTr('Hide')
                onClicked: {
                    card._pressed()
                    Network.hideUnusedAppCard()
                }
            }
        }
    }

    // a button no wider than the card: a label longer than the card's width wraps inside it and the button grows
    // (as ChannelBackupRestorePage's: never a cut label, at a large text size too)
    component CardButton: M3Button {
        id: cardButton
        width: Math.min(implicitWidth, parent ? parent.width : implicitWidth)
        size: Math.max(40, cardButtonLabel.implicitHeight + 2 * m3.space8)
        contentItem: M3Text {
            id: cardButtonLabel
            role: 'labelLarge'
            color: cardButton._fg
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: cardButton.text
        }
    }
}
