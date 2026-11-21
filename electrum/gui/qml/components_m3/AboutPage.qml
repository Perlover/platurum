import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// "About Platurum" of the Material 3 GUI (route app.routes.about, from the overflow menu and the Settings tab;
// replaces the classic About).
// repeats: components/About.qml:6-97: the versions BUILD.electrum_version, protocol_version, qt_version,
// pyqt_version, the license and the developers, the homepage opened by Qt.openUrlExternally. Only the look differs.
// Platurum: the Platurum lockup (light or dark with the theme), the author and the homepage of Platurum; the group
// "Based on Electrum" credits the upstream project (its homepage and developers), and the MIT notice of LICENCE is
// shown in full at the end, as the license requires for copies of the software.
// Layout: the details are M3DetailRow rows; links are list rows with the open_in_new glyph (Material 3 labels are
// plain text, no links).
// Strings keep the translation context of the classic file (qsTranslate('About', ...)).
M3Page {
    id: root
    objectName: 'About'

    title: qsTranslate('About', 'About Platurum')

    // literal copy of the file LICENCE of the source tree (the MIT notice of Electrum, which Platurum is based on)
    readonly property string _licenceNotice:
        'The MIT License (MIT)\n\n'
        + 'Copyright (c) 2011-2024 The Electrum developers\n'
        + 'Copyright (c) 2011-2024 Thomas Voegtlin\n\n'
        + 'Permission is hereby granted, free of charge, to any person obtaining a copy of this software and '
        + 'associated documentation files (the "Software"), to deal in the Software without restriction, including '
        + 'without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell '
        + 'copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the '
        + 'following conditions:\n\n'
        + 'The above copyright notice and this permission notice shall be included in all copies or substantial '
        + 'portions of the Software.\n\n'
        + 'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT '
        + 'LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO '
        + 'EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN '
        + 'AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE '
        + 'OR OTHER DEALINGS IN THE SOFTWARE.'

    Flickable {
        id: flickable
        anchors.fill: parent
        clip: true
        contentHeight: content.implicitHeight + 2 * m3.space16
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds

        ColumnLayout {
            id: content
            readonly property int margin: m3.screenMargin(root.width)
            x: Math.max(margin, (flickable.width - width) / 2)
            y: m3.space16
            width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
            spacing: m3.space16

            M3VectorImage {
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: Math.min(parent.width, 240)
                Layout.preferredHeight: Layout.preferredWidth * 618 / 960  // the box of the lockup, as before
                // the lockup of the logo, the vector master itself (contrib/platurum/make_icons.py copies it), fitted
                // in the box, as wizard/WCTermsOfUseRequest.qml
                source: m3.dark ? Qt.resolvedUrl('../../icons/platurum_lockup_dark.svg')
                                : Qt.resolvedUrl('../../icons/platurum_lockup_light.svg')
            }

            // TEMPORARY (BR-89): the three animations of the waiting indicator side by side, each at the size of a
            // dialog (48) and of a line of text (24), for the owner to choose one. The digits are labels, not text to
            // translate: 1 - the knot turns, 2 - the strands light in turn, 3 - a band travels along the ribbon. The
            // strip and the two animations he drops are removed once he has chosen.
            RowLayout {
                objectName: 'busyMarkStrip'
                Layout.alignment: Qt.AlignHCenter
                spacing: m3.space24

                Repeater {
                    model: [{ label: '1', variant: '1' }, { label: '2', variant: '2a' }, { label: '3', variant: '2b' }]

                    ColumnLayout {
                        id: sample
                        required property var modelData
                        spacing: m3.space8

                        RowLayout {
                            Layout.alignment: Qt.AlignHCenter
                            spacing: m3.space12

                            M3BusyIndicator {
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 48
                                variant: sample.modelData.variant
                            }
                            M3BusyIndicator {
                                Layout.preferredWidth: 24
                                Layout.preferredHeight: 24
                                variant: sample.modelData.variant
                            }
                        }
                        M3Text {
                            Layout.alignment: Qt.AlignHCenter
                            role: 'titleMedium'
                            text: sample.modelData.label
                        }
                    }
                }
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3DetailRow {
                    label: qsTranslate('About', 'Version')
                    text: BUILD.electrum_version
                }
                M3DetailRow {
                    label: qsTranslate('About', 'Protocol version')
                    text: BUILD.protocol_version
                }
                M3DetailRow {
                    label: qsTranslate('About', 'Qt Version')
                    text: BUILD.qt_version
                }
                M3DetailRow {
                    label: qsTranslate('About', 'PyQt Version')
                    text: BUILD.pyqt_version
                }
                M3DetailRow {
                    label: qsTranslate('About', 'License')
                    text: qsTranslate('About', 'MIT License')
                }
                M3DetailRow {
                    label: qsTranslate('About', 'Author')
                    text: 'Perlover'
                }
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3ListItem {
                    headline: qsTranslate('About', 'Homepage')
                    supporting: 'https://platurum.app'
                    leadingIconName: 'public'
                    trailing: Component {
                        M3Icon {
                            iconName: 'open_in_new'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: Qt.openUrlExternally('https://platurum.app')
                }
            }

            M3SectionHeader {
                Layout.fillWidth: true
                Layout.bottomMargin: -m3.space16  // the header belongs to the group below
                text: qsTranslate('About', 'Based on Electrum')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3ListItem {
                    headline: 'Electrum'
                    supporting: 'https://electrum.org'
                    leadingIconName: 'public'
                    trailing: Component {
                        M3Icon {
                            iconName: 'open_in_new'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: Qt.openUrlExternally('https://electrum.org')
                }
                M3DetailRow {
                    label: qsTranslate('About', 'Electrum developers')
                    text: 'Thomas Voegtlin\nSomberNight\nSander van Grieken\nFelix B.'
                }
            }

            M3Text {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                role: 'bodySmall'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root._licenceNotice
            }
        }
    }
}
