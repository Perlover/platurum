import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import "controls"

// Platurum (BR-313, track fiat-home plan v2 D8): the sheet of the fiat currency, opened by the ▼ of the home card's fiat
// line. First the currency of the country «where now» (the mobile network's; on the desktop the system's region) and of
// the «home» country (the SIM's), each with its country's name as the OS gives it — one row when they are one currency,
// none when unknown or not offered by the rate provider; a divider; then every other currency of the Settings list, by
// code. The current currency is checked. A pick is the person's (Daemon.fx.pickCurrency, as the Settings row): the
// home screen shows it at once; the sheet closes. No text of its own: the title is the Settings row's «Currency».
M3BottomSheet {
    id: root
    objectName: 'currencySheet'

    title: qsTranslate('SettingsTab', 'Currency')

    // read once, when the sheet is made (the countries through the OS, on the GUI thread)
    readonly property var rows: Daemon.fx.currencyRows()
    readonly property string current: Daemon.fx.fiatCurrency

    property bool _picked: false

    onClosed: destroy()
    // fix1 (review B2): the checked row is brought into view once the sheet has its final size (made, the list has
    // no height yet): when it has opened, and while it slides in as the list gets its height
    onOpened: list.showCurrent()

    contentItem: ListView {
        id: list
        objectName: 'currencySheetList'
        implicitHeight: contentHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}
        model: root.rows

        delegate: ColumnLayout {
            id: row
            required property var modelData
            required property int index
            width: ListView.view.width
            spacing: 0

            // the divider between the currencies of the countries and the rest
            Rectangle {
                objectName: 'currencySheetDivider'
                Layout.fillWidth: true
                Layout.leftMargin: m3.space16
                Layout.rightMargin: m3.space16
                Layout.topMargin: m3.space8
                Layout.bottomMargin: m3.space8
                implicitHeight: 1
                color: m3.outlineVariant
                visible: row.index > 0 && row.modelData.group === 'rest' && root.rows[row.index - 1].group !== 'rest'
            }
            M3RadioRow {
                objectName: 'currencyRow_' + row.modelData.code
                Layout.fillWidth: true
                headline: row.modelData.code
                supporting: row.modelData.name
                checked: row.modelData.code === root.current
                onToggled: {
                    if (!checked)
                        return
                    root._picked = true
                    Daemon.fx.pickCurrency(row.modelData.code)
                    root.doClose()
                }
                // fix1 (review B3): a tap on the checked row closes the sheet, nothing changed (as the Settings list
                // does); a swipe that starts on it closes nothing (Qt emits clicked after a swipe too)
                onClicked: {
                    if (!swiped && !root._picked && row.modelData.code === root.current)
                        root.doClose()
                }
            }
        }

        function showCurrent() {
            for (var i = 0; i < root.rows.length; i++)
                if (root.rows[i].code === root.current) {
                    positionViewAtIndex(i, ListView.Contain)
                    break
                }
        }
        onHeightChanged: {
            if (!root.opened)
                Qt.callLater(list.showCurrent)
        }
    }
}
