import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "../controls"

// Material 3 page: terms of use.
// repeats: components/wizard/WCTermsOfUseRequest.qml:7-47 (valid, last, the logo, the heading and
// wiz.termsOfUseText in a Flickable). Differences: the logo is the Platurum lockup (knot and word, light or dark
// with the theme), the text sits in a card.
WizardComponent {
    valid: true
    last: true

    Flickable {
        anchors.fill: parent
        contentHeight: mainLayout.height + m3.space16
        clip: true
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: mainLayout
            width: parent.width
            spacing: m3.space16

            Image {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: m3.space16
                Layout.preferredWidth: Math.min(parent.width, 200)
                Layout.preferredHeight: Layout.preferredWidth * 618 / 960  // the 960x618 lockup images
                fillMode: Image.PreserveAspectFit
                // Platurum: the lockup of the logo (contrib/platurum/make_icons.py)
                source: m3.dark ? Qt.resolvedUrl('../../../icons/platurum_lockup_dark.png')
                                : Qt.resolvedUrl('../../../icons/platurum_lockup_light.png')
            }

            M3Text {
                Layout.fillWidth: true
                role: 'headlineSmall'
                horizontalAlignment: Text.AlignHCenter
                text: qsTranslate('WCTermsOfUseRequest', 'Terms of Use')
            }

            M3Card {
                Layout.fillWidth: true

                M3Text {
                    width: parent.width
                    role: 'bodyMedium'
                    wrapMode: Text.WordWrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: wiz.termsOfUseText
                }
            }
        }
    }
}
