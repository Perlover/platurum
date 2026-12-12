import QtQuick
import QtQuick.Controls

import org.electrum 1.0

// History list of the Material 3 GUI: M3HistoryDelegate rows of a transaction list model under date
// sections (today, then the months: BR-555), in a column of at most m3.maxContentWidth. Used by the History tab (the
// wallet history) and by the address history page (QEAddressDetails.historyModel).
// A long list has a scrubber at its end edge (BR-556, controls/M3HistoryScrubber).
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
        // Platurum (BR-556): while the scrubber's handle is dragged, the rows that leave the view are kept for the rows
        // that come (each move puts other rows in view: made anew, they cost the frame); off again at the release (Qt
        // then destroys the kept ones), so the list scrolled by a finger makes its rows as before
        reuseItems: scrubber.dragging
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
            // Platurum (BR-556): a row handed on to another (reuseItems, above) shows its new label and state at once:
            // M3ListItem fits them later (Qt.callLater), and until then they would be the former row's
            ListView.onReused: row._fit()
            M3HistoryDelegate {
                id: row
                width: listview._columnWidth
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }

        // Platurum (BR-556): a long list shows the scrubber's handle at the same edge instead (one marker, not two)
        ScrollIndicator.vertical: ScrollIndicator { visible: !scrubber.isLong }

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

    // Platurum (BR-556): the scrubber of a long list, at the end edge over the list (controls/M3HistoryScrubber); its
    // bubble says what the sticky header says. (The ListView stays the first child: the history scenes reach it so.)
    M3HistoryScrubber {
        id: scrubber
        anchors.fill: listview
        view: listview
        sectionLabel: function (section) {
            return section in listview.sectionLabels ? listview.sectionLabels[section] : section
        }
        headerHeight: function (section) {
            headerProbe.text = scrubber.sectionLabel(section)
            return headerProbe.implicitHeight
        }
    }
    // the sticky header's height for a label (as the section delegate's header: same width and padding)
    M3SectionHeader {
        id: headerProbe
        visible: false
        width: listview._columnWidth
        leftPadding: m3.space16
    }
}
