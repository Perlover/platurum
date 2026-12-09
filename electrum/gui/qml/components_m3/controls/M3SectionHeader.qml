import QtQuick

// Header of a group of settings or list items: titleSmall in primary, padding 16 / 8
// Platurum (BR-380): a header too long for its line wraps onto the next ones, never cut (the phone's font ×3 on 360 dp)
M3Text {
    role: 'titleSmall'
    color: m3.primary
    // flushStart: no padding at the start (the header lines up with a content that has its own margin); the start is
    // the left, or the right in the mirrored app (BR-138: Qt does not mirror a text's padding)
    property bool flushStart: false
    leftPadding: flushStart && !LayoutMirroring.enabled ? 0 : m3.space16
    rightPadding: flushStart && LayoutMirroring.enabled ? 0 : m3.space16
    topPadding: m3.space16
    bottomPadding: m3.space8
    wrapMode: Text.Wrap
}
