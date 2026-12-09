import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

// Material 3 list item: optional leading item (avatar 40 or icon 24), headline (bodyLarge),
// supporting text (bodyMedium, onSurfaceVariant, wraps), optional trailing item.
// Height 56 / 72 / 88 by the number of lines. Disabled rows show content at 0.38 opacity.
ItemDelegate {
    id: root

    property string headline
    property string supporting
    property int supportingMaxLines: 2
    // true: a supporting text cut by supportingMaxLines (more than one line) ends with "…", shortened as a headline
    // (below); false (the default): the supporting text as before
    property bool supportingEllipsis: false
    // Text.StyledText (BR-111): `supporting` is markup — a line with one amount, m3.satsMarkupLine (the whole bitcoins
    // bold), everything else escaped by its author; measured for the row's height by its characters as drawn (tags
    // dropped, entities read). supportingEllipsis shortens a plain text only. Default: the plain text as before
    property int supportingTextFormat: Text.PlainText
    property int headlineMaxLines: 1  // > 1: a long headline wraps instead of being elided
    property Component leading
    property Component trailing
    property string leadingIconName  // shortcut for a 24 dp icon, by name (M3Icon), on the neutral ground of the row
    // Platurum (BR-256): a red dot right after the headline (M3Badge, 6 dp at the text size 100 %, 8 dp above it): 4 dp
    // after the last letter of the last line, its top at the top of the capitals; after the "…" of a shortened
    // headline (the headline's column is narrower by the dot + 4 while it is shown); mirrored for a headline written
    // right to left (it ends on the left)
    property bool badge: false
    readonly property Item badgeItem: badgeDot

    readonly property Item trailingItem: trailingLoader.item

    Layout.fillWidth: true
    // the supporting text takes two lines when it has a line break or is wider than its column; measured with
    // TextMetrics, not with supportingText.lineCount (that one is updated inside the layout pass that reads
    // implicitHeight: binding loop). TextMetrics measures a text with '\n' as one line, so the break is checked apart.
    readonly property bool _supportingStyled: supportingTextFormat === Text.StyledText
    readonly property string _supportingPlain: _supportingStyled
        ? supporting.replace(/<br>/g, '\n').replace(/<[^>]*>/g, '').replace(/&nbsp;/g, '\u00a0').replace(/&lt;/g, '<')
            .replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&amp;/g, '&')
        : supporting
    readonly property bool _supportingWraps: supporting !== '' && supportingMaxLines > 1
        && (_supportingPlain.indexOf('\n') >= 0 || supportingMetrics.advanceWidth > supportingText.width)
    implicitHeight: Math.max(supporting === '' ? 56 : (_supportingWraps ? 88 : 72),
                             layout.implicitHeight + 2 * 8)
    // Platurum (BR-138): the paddings at the start and the end of the row (a consumer indents with startPadding); Qt does
    // not mirror a control's padding, so in the mirrored app (Arabic, Persian) the start is the right
    property real startPadding: m3.space16
    property real endPadding: m3.space16 + (trailing ? -4 : 0)
    leftPadding: LayoutMirroring.enabled ? endPadding : startPadding
    rightPadding: LayoutMirroring.enabled ? startPadding : endPadding
    topPadding: 8
    bottomPadding: 8
    text: headline

    // Platurum (BR-76): a swipe up or down that starts on the row opens, navigates and chooses nothing, whatever the
    // consumer's onClicked does (M3SelectRow's dialog, a page, a value). Once M3SwipeGuard sees the swipe, the row's
    // containment mask shrinks to nothing while the finger stays down (fingerDown, a passive PointHandler): Qt then
    // takes the row as left by the finger (it is no longer pressed, its tint goes off) and ends the press with canceled
    // instead of clicked, also when the finger comes back into the row before it is released. The mask is whole again
    // once the finger is lifted (or the window took the swipe) whatever `swiped` is then, and `swiped` is cleared at
    // every press and lift, so the next press always hits the row. A row that moves under a finger that stays still
    // (a row inserted above it, a layout change) is a tap: on the lift Qt measures the press point in the row's new
    // place, which may set `swiped` after the finger is up, and the row emits clicked as it did before this guard.
    // A tap (also one whose finger moves less than Qt.styleHints.startDragDistance), a mouse click and a drag more
    // sideways than up or down are not affected.
    // A row built on this one reads _fingerDown and declares no PointHandler of its own on the row: Qt gives a press
    // to one PointHandler of an item only, and fingerDown would see no finger.
    readonly property bool _fingerDown: fingerDown.active
    M3SwipeGuard {
        id: swipeGuard
        button: root
    }
    containmentMask: Item {
        width: swipeGuard.swiped && fingerDown.active ? 0 : root.width
        height: swipeGuard.swiped && fingerDown.active ? 0 : root.height
    }
    PointHandler {
        id: fingerDown
        onActiveChanged: swipeGuard.swiped = false
    }

    background: Rectangle {
        color: root.down
            ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.statePressed)
            : root.hovered || root.visualFocus
                ? Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, m3.stateHover)
                : 'transparent'
    }

    contentItem: RowLayout {
        id: layout
        spacing: m3.space16
        opacity: root.enabled ? 1 : m3.disabledContentOpacity

        Loader {
            Layout.alignment: Qt.AlignVCenter
            active: root.leading || root.leadingIconName !== ''
            visible: active
            sourceComponent: root.leading ? root.leading : leadingIconComponent
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            M3Text {
                id: headlineText
                Layout.fillWidth: true
                role: 'bodyLarge'
                text: root._headlineShown
                elide: Text.ElideRight
                wrapMode: root.headlineMaxLines > 1 ? Text.Wrap : Text.NoWrap
                maximumLineCount: root.headlineMaxLines
                onWidthChanged: root._fitLater()
                onFontChanged: root._fitLater()

                // (BR-256) the room of the dot, on the side where the headline ends: the left for a text laid out from
                // the right — and every headline of the mirrored app (BR-138: Arabic, Persian), keyed on the mirroring
                // itself (the effective alignment read alone may still hold its value from before the mirroring)
                readonly property bool _mirrored: LayoutMirroring.enabled
                readonly property bool _rtl: _mirrored || effectiveHorizontalAlignment === Text.AlignRight
                readonly property int _badgeRoom: root.badge ? badgeDot.size + 4 : 0
                // Qt mirrors a Layout margin in the mirrored app (its right margin is drawn at the left), so the room at
                // the left is the right margin there
                Layout.rightMargin: _rtl === _mirrored ? _badgeRoom : 0
                Layout.leftMargin: _rtl === _mirrored ? 0 : _badgeRoom
                // the width of the last line as drawn: one line, the drawn text (with its "…" when Qt cut it);
                // more lines, the last line of headlineProbe laid out with the shown headline (_fit leaves it so;
                // this text itself never connects lineLaidOut: Qt does not elide a text whose lineLaidOut is
                // connected)
                readonly property real _lastLineWidth: Math.min(lineCount > 1 ? headlineProbe.lastLineWidth
                                                                              : contentWidth, width)

                M3Badge {
                    id: badgeDot
                    inRow: true
                    visible: root.badge
                    x: headlineText._rtl ? headlineText.width - headlineText._lastLineWidth - 4 - width
                                         : headlineText._lastLineWidth + 4
                    // the top of the capitals: the baseline of the last line minus the height of a capital; M3Text's
                    // lines have a fixed height, and Qt draws the letters in the middle of it (the leading split above
                    // and below), which baselineOffset does not count
                    y: headlineText.baselineOffset + (headlineText.lineHeight - headlineMetrics.height) / 2
                       + Math.max(0, headlineText.lineCount - 1) * headlineText.lineHeight
                       + headlineMetrics.tightBoundingRect('H').y
                }
                FontMetrics {
                    id: headlineMetrics
                    font: headlineText.font
                }
            }
            M3Text {
                id: supportingText
                Layout.fillWidth: true
                visible: root.supporting !== ''
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                maximumLineCount: root.supportingMaxLines
                elide: Text.ElideRight
                lineHeightMode: Text.ProportionalHeight
                lineHeight: 1.0
                textFormat: root._supportingStyled ? Text.StyledText : Text.PlainText
                text: root.supportingEllipsis && !root._supportingStyled ? root._supportingShown : root.supporting
                onWidthChanged: root._fitSupportingLater()
                onFontChanged: root._fitSupportingLater()
            }
        }

        Loader {
            id: trailingLoader
            Layout.alignment: Qt.AlignVCenter
            active: root.trailing
            visible: active
            sourceComponent: root.trailing
        }
    }

    // Platurum (BR-60): a headline of more than one line that does not fit its lines ends with "…". Qt drops that "…"
    // of a wrapped text cut by maximumLineCount when the font has a letter spacing (the tracking of the type scale):
    // such a headline is shortened here instead, to the longest beginning that fits its lines with "…" after it,
    // measured by headlineProbe (the font and the width of the headline, no line limit). A headline that fits is shown
    // as it is. With supportingEllipsis (BR-70) the supporting text of more than one line is shortened the same way,
    // measured by supportingProbe.
    property string _headlineShown: headline
    property int _probedLines: 0  // (BR-256: read to lay the probe out with the shown headline at once)
    property string _supportingShown: supporting
    onHeadlineChanged: _fitLater()
    onHeadlineMaxLinesChanged: _fitLater()
    onBadgeChanged: _fitLater()
    onSupportingChanged: _fitSupportingLater()
    onSupportingMaxLinesChanged: _fitSupportingLater()
    onSupportingEllipsisChanged: _fitSupportingLater()
    Component.onCompleted: _fit()

    function _fitLater() {
        Qt.callLater(root._fit)
    }

    function _fitSupportingLater() {
        if (root.supportingEllipsis)
            Qt.callLater(root._fit)
    }

    // (one function that calls no other method of the item: a call deferred past the release of a view's delegate runs
    // in a context where calling a method of the item fails)
    function _fit() {
        // `full` as it is when it fits `lines` lines of `probe`, else the longest beginning of it that fits with "…"
        var fitted = function(full, lines, width, probe) {
            if (lines <= 1 || full === '' || width <= 0)
                return full
            probe.text = full
            if (probe.lineCount <= lines)
                return full
            var chars = Array.from(full)  // by code points: a pair of surrogates is never cut
            var shortened = function(n) { return chars.slice(0, n).join('').replace(/\s+$/, '') + '…' }
            var lo = 0
            var hi = chars.length - 1
            while (lo < hi) {  // the largest n whose shortened text fits
                var mid = Math.ceil((lo + hi) / 2)
                probe.text = shortened(mid)
                if (probe.lineCount <= lines)
                    lo = mid
                else
                    hi = mid - 1
            }
            return shortened(lo)
        }
        root._headlineShown = fitted(root.headline, root.headlineMaxLines, headlineText.width, headlineProbe)
        if (root.badge && root.headlineMaxLines > 1) {
            // BR-256: the probe laid out with the shown headline (its last line: where the dot goes)
            headlineProbe.text = root._headlineShown
            root._probedLines = headlineProbe.lineCount
        }
        if (root.supportingEllipsis && !root._supportingStyled)
            root._supportingShown = fitted(root.supporting, root.supportingMaxLines, supportingText.width,
                                           supportingProbe)
    }

    Text {
        id: headlineProbe
        visible: false
        width: headlineText.width
        font: headlineText.font
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        // (BR-256) the natural width of its last line: with the shown headline, that of the dot's line
        property real lastLineWidth: 0
        onLineLaidOut: (line) => {
            if (line.isLast)
                lastLineWidth = line.implicitWidth
        }
    }

    Text {
        id: supportingProbe
        visible: false
        width: supportingText.width
        font: supportingText.font
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }

    TextMetrics {
        id: supportingMetrics
        font: supportingText.font
        text: root._supportingPlain
    }

    Component {
        id: leadingIconComponent
        M3Icon {
            iconName: root.leadingIconName
            color: m3.surfaceVariantOn
        }
    }
}
