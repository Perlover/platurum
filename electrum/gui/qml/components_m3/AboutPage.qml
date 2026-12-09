import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// "About Platurum" of the Material 3 GUI (route app.routes.about, from the overflow menu and the Settings tab;
// replaces the classic About).
// repeats: components/About.qml:6-97: the versions BUILD.electrum_version, protocol_version, qt_version,
// pyqt_version, the license and the developers, the homepage opened by Qt.openUrlExternally. Only the look differs.
// Platurum (BR-136): the row "Version" is the app's own version (BUILD.app_version, PLATURUM_VERSION of
// electrum/version.py); Electrum's number (BUILD.electrum_version) is named in the "Based on Electrum" group.
// Platurum: the Platurum lockup (light or dark with the theme), the developer and the homepage of Platurum; the group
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

    // BR-256: the news (the context property News, qenews.py); absent in a scene without it
    readonly property bool _hasNotes: typeof News !== 'undefined' && News !== null && News.hasNotes

    // BR-256: the sheet "What's new" with the versions News.notes() gives; the notes count as seen only once the sheet
    // was made without an error and starts to show (aboutToShow): if it cannot be made, the dots stay lit. One sheet
    // at a time. The sheet is never opened by anything but a tap on the version row.
    property var _whatsNewSheet: null
    function openWhatsNew() {
        if (root._whatsNewSheet || !root._hasNotes)
            return null
        var notes = News.notes()
        if (notes.length === 0) {
            console.log('M3: no readable release notes')
            return null
        }
        var component = Qt.createComponent(Qt.resolvedUrl('WhatsNewSheet.qml'))
        if (component.status !== Component.Ready) {
            console.log('M3: cannot load WhatsNewSheet.qml')
            return null
        }
        var sheet = component.createObject(app, { notes: notes })
        if (!sheet) {
            console.log('M3: cannot create WhatsNewSheet')
            return null
        }
        root._whatsNewSheet = sheet
        sheet.aboutToShow.connect(function() { News.markSeen('whatsnew') })
        sheet.closed.connect(function() {
            if (root._whatsNewSheet === sheet)
                root._whatsNewSheet = null
            sheet.destroy()
        })
        sheet.open()
        return sheet
    }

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

            M3ListGroup {
                Layout.fillWidth: true

                // Platurum (BR-256): the version row opens "What's new" (WhatsNewSheet) whenever the app holds notes of
                // a version up to its own; it is the deepest item of the dots (settings/about/version, qenews.py). A
                // long press, in a debug build only, erases the record of the news: the dots come back (a test can be
                // repeated without wiping the app's data). Without notes it stays the plain details row.
                M3ListItem {
                    objectName: 'versionRow'
                    visible: root._hasNotes
                    headline: qsTranslate('WhatsNew', 'Version %1').arg(BUILD.app_version)
                    headlineMaxLines: 2
                    supporting: qsTranslate('WhatsNew', "What's new")
                    badge: root._hasNotes && News.lit.indexOf('settings/about/version') >= 0
                    trailing: Component {
                        M3Icon {
                            iconName: 'chevron_right'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: root.openWhatsNew()
                    onPressAndHold: {
                        if (News.canResetForTest)
                            News.resetForTest()
                    }
                }
                M3DetailRow {
                    visible: !root._hasNotes
                    label: qsTranslate('About', 'Version')
                    text: BUILD.app_version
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
                // Platurum (BR-203): one row names the developer and publisher, the company (no separate author row)
                M3DetailRow {
                    label: qsTranslate('About', 'Developer')
                    text: 'Perlover Traffic s.r.o.'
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
                // Platurum (BR-472, the owner's word of 08.12.2026): the app's own source code and where to report a
                // problem — the repository's issues, and a security problem privately, as SECURITY.md of the repository
                // says (its «Report a vulnerability» flow). Each row shows the address a tap opens; at a large text size
                // its headline and its address take the lines they need (never cut with «…»)
                M3ListItem {
                    objectName: 'sourceCodeRow'
                    headline: qsTranslate('About', 'Source code')
                    headlineMaxLines: 10
                    supportingMaxLines: 8
                    supporting: 'https://github.com/Perlover/platurum'
                    leadingIconName: 'account_tree'
                    trailing: Component {
                        M3Icon {
                            iconName: 'open_in_new'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: Qt.openUrlExternally('https://github.com/Perlover/platurum')
                }
                M3ListItem {
                    objectName: 'reportProblemRow'
                    headline: qsTranslate('About', 'Report a problem')
                    headlineMaxLines: 10
                    supportingMaxLines: 8
                    supporting: 'https://github.com/Perlover/platurum/issues'
                    leadingIconName: 'bug_report'
                    trailing: Component {
                        M3Icon {
                            iconName: 'open_in_new'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: Qt.openUrlExternally('https://github.com/Perlover/platurum/issues')
                }
                M3ListItem {
                    objectName: 'reportVulnerabilityRow'
                    headline: qsTranslate('About', 'Report a security problem privately')
                    headlineMaxLines: 10
                    supportingMaxLines: 8
                    supporting: 'https://github.com/Perlover/platurum/security/advisories/new'
                    leadingIconName: 'verified_user'
                    trailing: Component {
                        M3Icon {
                            iconName: 'open_in_new'
                            color: m3.surfaceVariantOn
                        }
                    }
                    onClicked: Qt.openUrlExternally('https://github.com/Perlover/platurum/security/advisories/new')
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
                    headline: 'Electrum %1'.arg(BUILD.electrum_version)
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
