import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Controls.Material

import org.electrum 1.0

// Fee picker of the Material 3 GUI, same API as the classic FeePicker: `finalizer` (a TxFeeSlider: TxFinalizer,
// TxRbfFeeBumper, TxCanceller, TxCpfpFeeBumper, SweepFinalizer), the labels, the show/allow switches and extra
// rows as children (the default property: pairs of label + value, laid out in two columns after the fee rows).
// repeats: components/controls/FeePicker.qml:8-197 (the fee and fee rate rows, the target, the
// slider and its bindings to finalizer.sliderPos/sliderSteps, the manual fee rate and absolute fee fields with
// their validators and colors) and components/controls/FeeMethodComboBox.qml:6-27 (the four methods,
// set on user choice only).
// Differences: Material 3 look; the method is a segmented button instead of the combo box (the same model and
// the same "only on user action" rule: M3SegmentedButton.activated); the value rows are label (left) and value
// (right) rows; the manual fields are outlined text fields with the unit beside them; a vertical swipe started on the
// slider writes no fee (M3SliderSwipeGuard, BR-80; the classic slider takes it as a tap on the track).
// Strings keep the translation context of the classic files (qsTranslate('FeePicker' / 'FeeMethodComboBox', ...)).
Item {
    id: root

    required property QtObject finalizer

    default property alias additionalItems: extraLayout.data

    property string targetLabel: qsTranslate('FeePicker', 'Target')
    property string feeLabel: qsTranslate('FeePicker', 'Mining fee')
    property string feeRateLabel: qsTranslate('FeePicker', 'Fee rate')

    property bool showTxInfo: true
    property bool showPicker: true
    property bool allowPickerAbsFees: true
    property bool allowPickerFeeRates: true

    property bool manualFeeEntry: finalizer.method == FeeSlider.FSMethod.MANUAL

    implicitHeight: rootLayout.implicitHeight
    implicitWidth: rootLayout.implicitWidth
    Layout.fillWidth: true

    ColumnLayout {
        id: rootLayout
        width: parent.width
        spacing: m3.space8

        // fee and fee rate; with a text size above 100 % an amount wider than half the row goes below its label
        GridLayout {
            id: feeRow
            Layout.fillWidth: true
            visible: root.showTxInfo
            columns: m3.textScale > 1 && feeAmount.oneLineWidth > rootLayout.width / 2 ? 1 : 2
            columnSpacing: m3.space8
            rowSpacing: 0
            M3Text {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root.feeLabel
            }
            M3Amount {
                id: feeAmount
                Layout.alignment: Qt.AlignTop | Qt.AlignRight
                Layout.fillWidth: false
                Layout.preferredWidth: Math.min(oneLineWidth, rootLayout.width)
                visible: root.finalizer.valid
                amount: root.finalizer.fee
                fiatRole: 'bodySmall'
            }
        }

        // the fee rate and its unit, as the fee above: below the label when wider than half the row (a text size above
        // 100 %), never over the label nor out of the row (M3AmountText)
        GridLayout {
            Layout.fillWidth: true
            visible: root.showTxInfo
            columns: m3.textScale > 1 && feeRate.implicitWidth > rootLayout.width / 2 ? 1 : 2
            columnSpacing: m3.space8
            rowSpacing: 0
            M3Text {
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root.feeRateLabel
            }
            M3AmountText {
                id: feeRate
                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                Layout.fillWidth: false
                Layout.preferredWidth: Math.min(implicitWidth, rootLayout.width)
                horizontalAlignment: Qt.AlignRight
                fit: true
                role: 'bodyLarge'
                spacing: m3.space8
                // Platurum (BR-102): the shown form ("12", "12.5") in the one unit of the phone; feeRate is data
                amountText: root.finalizer.valid ? root.finalizer.feeRateText : ''
                unitText: root.finalizer.valid ? UI_UNIT_NAME.FEERATE_SAT_PER_VB : ''
                showUnit: true
            }
        }

        // extra rows of the caller (e.g. "Extra fee" of ConfirmTxDialog)
        GridLayout {
            id: extraLayout
            Layout.fillWidth: true
            visible: children.length > 0
            columns: 2
            columnSpacing: m3.space8
            rowSpacing: m3.space8
        }

        // target of the slider
        // (with a text size above 100 % a target wider than half the row goes below its label; it wraps, never wider
        // than the row)
        GridLayout {
            Layout.fillWidth: true
            Layout.topMargin: root.showTxInfo ? m3.space8 : 0
            visible: root.showPicker && !root.manualFeeEntry
            columns: m3.textScale > 1 && targetValue.implicitWidth > rootLayout.width / 2 ? 1 : 2
            columnSpacing: m3.space8
            rowSpacing: 0
            M3Text {
                Layout.fillWidth: true
                role: 'bodyMedium'
                color: m3.surfaceVariantOn
                wrapMode: Text.Wrap
                text: root.targetLabel
            }
            M3Text {
                id: targetValue
                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                Layout.maximumWidth: rootLayout.width
                role: 'labelLarge'
                color: m3.primary
                wrapMode: Text.Wrap
                text: root.finalizer.target
            }
        }

        Slider {
            id: feeslider
            Layout.fillWidth: true
            visible: root.showPicker
            enabled: !root.manualFeeEntry

            snapMode: Slider.SnapOnRelease
            stepSize: 1
            from: 0
            to: root.finalizer.sliderSteps

            // Platurum (BR-80): a vertical swipe started on the slider (M3SliderSwipeGuard) writes no fee: Qt sets the
            // value where the finger is released, the fee is not written and the value is put back (on moved, after
            // that valueChanged); the fee policy the finalizer saves for later sends stays as it was
            onValueChanged: {
                if (activeFocus && !swipeGuard.swiped)
                    root.finalizer.sliderPos = value
            }
            onMoved: {
                if (swipeGuard.swiped)
                    feeslider.value = root.finalizer.sliderPos
            }
            M3SliderSwipeGuard {
                id: swipeGuard
            }
            Component.onCompleted: {
                value = root.finalizer.sliderPos
            }
            Connections {
                target: root.finalizer
                function onSliderPosChanged() {
                    feeslider.value = root.finalizer.sliderPos
                }
            }
        }

        // FeeMethodComboBox.qml:14-26
        M3SegmentedButton {
            id: target
            Layout.fillWidth: true
            visible: root.showPicker
            model: [
                { text: qsTranslate('FeeMethodComboBox', 'ETA'), value: FeeSlider.FSMethod.ETA },
                { text: qsTranslate('FeeMethodComboBox', 'Mempool'), value: FeeSlider.FSMethod.MEMPOOL },
                { text: qsTranslate('FeeMethodComboBox', 'Feerate'), value: FeeSlider.FSMethod.FEERATE },
                { text: qsTranslate('FeeMethodComboBox', 'Manual'), value: FeeSlider.FSMethod.MANUAL }
            ]
            currentValue: root.finalizer.method
            onActivated: (value) => {
                root.finalizer.method = value
            }
        }

        // manual fee rate
        // Platurum (BR-537, the rule of BR-138): mirrored (Arabic, Persian), the unit still stands after the field
        // ("Rate | sat/vB", as in English): the row's own order is reversed back, its children stay mirrored (the text
        // in the field and its floating label keep their alignment)
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: m3.space8
            visible: root.showPicker && root.manualFeeEntry && root.allowPickerFeeRates
            spacing: m3.space8
            layoutDirection: LayoutMirroring.enabled ? Qt.RightToLeft : Qt.LeftToRight

            M3TextField {
                id: rate
                Layout.fillWidth: true
                label: qsTranslate('FeePicker', 'Rate')
                text: root.finalizer.userFeerate
                field.color: root.finalizer.isUserFeerateLast ? m3.surfaceOn : m3.primary
                inputMethodHints: Qt.ImhDigitsOnly
                validator: RegularExpressionValidator {
                    regularExpression: /^[0-9]*\.[0-9]?$/
                }
                Connections {
                    target: rate.field
                    function onTextEdited() {
                        root.finalizer.userFeerate = rate.text
                    }
                }
            }

            M3Text {
                role: 'bodyLarge'
                color: m3.surfaceVariantOn
                text: UI_UNIT_NAME.FEERATE_SAT_PER_VB
            }
        }

        // manual absolute fee (BR-537: the unit after the field when mirrored, as the manual rate above)
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: m3.space8
            visible: root.showPicker && root.manualFeeEntry && root.allowPickerAbsFees
            spacing: m3.space8
            layoutDirection: LayoutMirroring.enabled ? Qt.RightToLeft : Qt.LeftToRight

            M3TextField {
                id: absolute
                Layout.fillWidth: true
                label: qsTranslate('FeePicker', 'Total')
                text: root.finalizer.userFee
                field.color: root.finalizer.isUserFeerateLast ? m3.primary : m3.surfaceOn
                inputMethodHints: Qt.ImhDigitsOnly
                // Platurum (BR-99): a pasted "20 000" (a space, a no-break, narrow no-break or thin space between
                // digits) is accepted; only the digits go to the fee. (A string, not a regex literal: the string's \u
                // escapes become the characters; in a literal they reach the validator as "\u", which it refuses.)
                validator: RegularExpressionValidator {
                    regularExpression: new RegExp('^(?:[0-9](?:[ \u00a0\u202f\u2009](?=[0-9]))?)*$')
                }
                Connections {
                    target: absolute.field
                    function onTextEdited() {
                        root.finalizer.userFee = absolute.text.replace(/[^0-9]/g, '')
                    }
                }
            }

            M3Text {
                role: 'bodyLarge'
                color: m3.surfaceVariantOn
                text: UI_UNIT_NAME.FIXED_SAT
            }
        }
    }
}
