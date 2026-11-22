import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "../controls"

// Material 3 page: terms of use.
// repeats: components/wizard/WCTermsOfUseRequest.qml:7-47 (valid, last, the logo, the heading and
// wiz.termsOfUseText in a Flickable). Differences: the logo is the Platurum lockup (knot and word, light or dark
// with the theme), the text sits in a card.
// Platurum (BR-64): in a language the catalog translates the terms into, the page shows a note that the text is a
// translation for convenience and the English text applies (wiz.termsOfUseNote), the translation, and the English
// text below it under the language's own name (wiz.termsOfUseOriginal); in English, or a language without the
// translation, both are empty and the page is the English text alone, as before. Everything scrolls in one
// Flickable; "Next" (accept) stays at the bottom of the wizard, outside it. Every text wraps with Text.Wrap: at the
// largest text size a word of some languages is wider than a 360 dp phone, and is broken rather than cut.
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

            M3VectorImage {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: m3.space16
                Layout.preferredWidth: Math.min(parent.width, 200)
                Layout.preferredHeight: Layout.preferredWidth * 618 / 960  // the box of the lockup, as before
                // Platurum: the lockup of the logo, the vector master itself (contrib/platurum/make_icons.py copies
                // it), fitted in the box
                source: m3.dark ? Qt.resolvedUrl('../../../icons/platurum_lockup_dark.svg')
                                : Qt.resolvedUrl('../../../icons/platurum_lockup_light.svg')
            }

            M3Text {
                Layout.fillWidth: true
                role: 'headlineSmall'
                horizontalAlignment: Text.AlignHCenter
                // wraps at a large text size: "Условия использования" at the phone's font 2.0 x 150 % is wider
                // than a 360 dp phone (BR-64)
                wrapMode: Text.Wrap
                text: qsTranslate('WCTermsOfUseRequest', 'Terms of Use')
            }

            M3InfoText {
                Layout.fillWidth: true
                visible: wiz.termsOfUseNote !== ''
                textFormat: Text.PlainText
                text: wiz.termsOfUseNote
            }

            M3Card {
                Layout.fillWidth: true

                M3Text {
                    width: parent.width
                    role: 'bodyMedium'
                    wrapMode: Text.Wrap
                    lineHeightMode: Text.ProportionalHeight
                    lineHeight: 1.0
                    text: wiz.termsOfUseText
                }
            }

            M3Card {
                Layout.fillWidth: true
                visible: wiz.termsOfUseOriginal !== ''

                ColumnLayout {
                    width: parent.width
                    spacing: m3.space8

                    M3Text {
                        Layout.fillWidth: true
                        role: 'titleSmall'
                        wrapMode: Text.Wrap
                        // the language's own name, as the language list shows it: never translated
                        text: 'English'
                    }

                    M3Text {
                        Layout.fillWidth: true
                        role: 'bodyMedium'
                        wrapMode: Text.Wrap
                        lineHeightMode: Text.ProportionalHeight
                        lineHeight: 1.0
                        text: wiz.termsOfUseOriginal
                    }
                }
            }
        }
    }
}
