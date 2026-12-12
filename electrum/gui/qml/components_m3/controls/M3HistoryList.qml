import QtQuick
import QtQuick.Controls

import org.electrum 1.0

// History list of the Material 3 GUI: M3HistoryDelegate rows of a transaction list model under date
// sections (today, then the months: BR-555), in a column of at most m3.maxContentWidth. Used by the History tab (the
// wallet history) and by the address history page (QEAddressDetails.historyModel).
// API: `model` (a QETransactionListModel), positionViewAtBeginning(). The owner initializes the
// model (initModel(), lazy), sizes the list and shows the empty state; the list only shows the rows.
// repeats: components/History.qml:51-75 (the section labels and the section delegate; the strings keep the
// translation context of the classic History).
Item {
    id: root

    property QtObject model

    function positionViewAtBeginning() {
        listview.positionViewAtBeginning()
    }

    ListView {
        id: listview
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: root.model
        topMargin: m3.space8
        bottomMargin: m3.space16

        readonly property int _columnWidth: Math.min(width, m3.maxContentWidth) - 2 * m3.screenMargin(width)

        // Platurum (BR-555): the sections are 'local', 'mempool', 'today' and then the months: the model names a month's
        // section by its header («Декабрь 2026», qetransactionlistmodel.get_section_by_timestamp)
        readonly property var sectionLabels: ({
            'local': qsTranslate('History', 'Local'),
            'mempool': qsTranslate('History', 'Mempool'),
            'today': qsTranslate('History', 'Today')
        })

        // Platurum (BR-555): the header of the top row's section stays at the top of the list while it is scrolled (the
        // next section's header pushes it out); its ground is the page's, so the rows under it do not show through
        section.property: 'section'
        section.criteria: ViewSection.FullString
        section.labelPositioning: ViewSection.InlineLabels | ViewSection.CurrentLabelAtStart
        section.delegate: Rectangle {
            required property string section
            width: ListView.view.width
            height: sectionHeader.implicitHeight
            color: m3.surface
            // the header takes a tap and a press-and-hold made on it: stuck at the top it covers the row under it, and
            // a tap there must not open (or light up) a transaction the person does not see. A swipe that starts on it
            // still scrolls the list: the view filters the presses of its children and takes the move past the drag
            // threshold (the area does not prevent stealing)
            MouseArea {
                anchors.fill: parent
            }
            M3SectionHeader {
                id: sectionHeader
                width: listview._columnWidth
                anchors.horizontalCenter: parent.horizontalCenter
                leftPadding: m3.space16
                text: section in listview.sectionLabels ? listview.sectionLabels[section] : section
            }
        }

        delegate: Item {
            width: ListView.view.width
            height: row.height
            M3HistoryDelegate {
                id: row
                width: listview._columnWidth
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }

        ScrollIndicator.vertical: ScrollIndicator { }

        // Platurum (BR-554): when the model gives rows new dates (a new day, another time zone: datesAboutToChange,
        // dataChanged, datesChanged) a section header may come or go above the rows in view (yesterday's «Сегодня»
        // joins its month); the top row in view stays where it was on the screen, by its own top
        property int _keptRow: -1
        property real _keptOffset: 0
        function _keepTopRow() {
            _keptRow = -1
            // (indexAt is -1 where the top of the view lies on a section header in the flow: the walk then starts at
            // row 0, and the rows above the view that the list has not made are skipped, not taken as the end)
            for (var i = Math.max(0, indexAt(width / 2, contentY)); i >= 0 && i < count; i++) {
                var it = itemAtIndex(i)
                if (!it)
                    continue
                if (it.y + it.height > contentY) {  // the first row whose bottom is in view
                    _keptRow = i
                    _keptOffset = it.y - contentY
                    return
                }
            }
        }
        function _restoreTopRow() {
            if (_keptRow < 0)
                return
            forceLayout()
            var it = itemAtIndex(_keptRow)
            if (it)
                contentY = it.y - _keptOffset
            _keptRow = -1
        }
        Connections {
            target: root.model
            ignoreUnknownSignals: true
            function onDatesAboutToChange() { listview._keepTopRow() }
            function onDatesChanged() { listview._restoreTopRow() }
        }
    }
}
