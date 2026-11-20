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
    property int headlineMaxLines: 1  // > 1: a long headline wraps instead of being elided
    property Component leading
    property Component trailing
    property url leadingIcon       // shortcut for a 24 dp icon in onSurfaceVariant

    readonly property Item trailingItem: trailingLoader.item

    Layout.fillWidth: true
    // the supporting text takes two lines when it has a line break or is wider than its column; measured with
    // TextMetrics, not with supportingText.lineCount (that one is updated inside the layout pass that reads
    // implicitHeight: binding loop). TextMetrics measures a text with '\n' as one line, so the break is checked apart.
    readonly property bool _supportingWraps: supporting !== '' && supportingMaxLines > 1
        && (supporting.indexOf('\n') >= 0 || supportingMetrics.advanceWidth > supportingText.width)
    implicitHeight: Math.max(supporting === '' ? 56 : (_supportingWraps ? 88 : 72),
                             layout.implicitHeight + 2 * 8)
    leftPadding: m3.space16
    rightPadding: m3.space16 + (trailing ? -4 : 0)
    topPadding: 8
    bottomPadding: 8
    text: headline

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
            active: root.leading || root.leadingIcon != ''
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
                onWidthChanged: root._fitHeadlineLater()
                onFontChanged: root._fitHeadlineLater()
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
                text: root.supporting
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
    // as it is.
    property string _headlineShown: headline
    onHeadlineChanged: _fitHeadlineLater()
    onHeadlineMaxLinesChanged: _fitHeadlineLater()
    Component.onCompleted: _fitHeadline()

    function _fitHeadlineLater() {
        Qt.callLater(root._fitHeadline)
    }

    function _fitHeadline() {
        var full = root.headline
        var lines = root.headlineMaxLines
        if (lines <= 1 || full === '' || headlineText.width <= 0) {
            root._headlineShown = full
            return
        }
        headlineProbe.text = full
        if (headlineProbe.lineCount <= lines) {
            root._headlineShown = full
            return
        }
        var chars = Array.from(full)  // by code points: a pair of surrogates is never cut
        var shortened = function(n) { return chars.slice(0, n).join('').replace(/\s+$/, '') + '…' }
        var lo = 0
        var hi = chars.length - 1
        while (lo < hi) {  // the largest n whose shortened text fits
            var mid = Math.ceil((lo + hi) / 2)
            headlineProbe.text = shortened(mid)
            if (headlineProbe.lineCount <= lines)
                lo = mid
            else
                hi = mid - 1
        }
        root._headlineShown = shortened(lo)
    }

    Text {
        id: headlineProbe
        visible: false
        width: headlineText.width
        font: headlineText.font
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }

    TextMetrics {
        id: supportingMetrics
        font: supportingText.font
        text: root.supporting
    }

    Component {
        id: leadingIconComponent
        M3Icon {
            source: root.leadingIcon
            color: m3.surfaceVariantOn
        }
    }
}
