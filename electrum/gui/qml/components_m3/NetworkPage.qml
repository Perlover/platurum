import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

import org.electrum 1.0

import "controls"

// "Network" of the Material 3 GUI (route app.routes.networkOverview: the overflow menu, the Settings tab and the
// network chips of the Wallet tab; replaces the classic NetworkOverview). Opens without a wallet too (the menu of
// the Wallets root).
// repeats: components/NetworkOverview.qml:8-338: the title; _getFeerateColor() (the colors of the
// fee histogram are data, kept as they are); on-chain: Network.networkName, status, serverWithStatus,
// height, the server height with "(lagging)" / "(syncing...)" when it differs, the chain tips when more than one
// (fading in); the mempool fee histogram of Network.feeHistogram (bars by share of the total, tooltips, a tick per
// MB, max / min fee); Lightning: Gossip (peers, channels to fetch, nodes and channels, only from
// Network.gossipInfo; Platurum, BR-192: the map of the network always, no row of the other mode), the channel peers
// of a Lightning wallet; the proxy (enabled, server, type with TOR); the Server / Proxy / Nostr settings dialogs, each created on a tap and
// destroyed when closed.
// Differences: the details are M3DetailRow rows in groups; the chain tips show the account_tree glyph instead of
// the classic status indicator (OnchainNetworkStatusIndicator); TOR is a word with the vpn_lock glyph
// instead of the Tor logo; the three settings are list rows at the end of the page, not bottom buttons;
// Nostr without its brand icon; the wallet values are read only while a wallet is open (the
// classic page reads Daemon.currentWallet unguarded); the histogram ticks are drawn in m3.surfaceVariantOn
// instead of white, so they show in the light theme.
// Strings keep the translation context of the classic file (qsTranslate('NetworkOverview', ...)); the classic
// labels that end with ':' are shown without it.
// repeats: components/NetworkOverview.qml:220-223 (when the graph was last updated in the background, as a fourth
// line of Gossip, only when there is a value) @ 88c6ff1bd.
M3Page {
    id: root
    objectName: 'NetworkOverview'

    title: qsTranslate('NetworkOverview', 'Network')

    // NetworkOverview.qml:16-30
    function _getFeerateColor(sat_per_vbyte) {
        // To display a nice quickly graspable view of the mempool fee histogram, we map
        // feerates to fixed colors. E.g. when the histogram is full of red, the user can
        // instantly see fees are high.
        // In the 1-600 s/b range, play with hue:
        var hsv_hue = (2/3-(2/3*(
            Math.log(
                Math.min(600, Math.max(sat_per_vbyte, 1))
            )
            /Math.log(600))
        ))
        // In the 0-1 s/b range, play with value:
        var hsv_value = Math.min(sat_per_vbyte, 1)
        return Qt.hsva(hsv_hue, 0.8, hsv_value, 1)
    }

    // a classic label without its trailing colon ('Local Height:' -> 'Local Height'), also when translated
    function _label(text) {
        return text.replace(/\s*[:\uFF1A]\s*$/, '')
    }

    readonly property bool _lightningWallet: Daemon.currentWallet != null && Daemon.currentWallet.isLightning

    Flickable {
        id: flickable
        anchors.fill: parent
        clip: true
        contentHeight: content.implicitHeight + 2 * m3.space16
        interactive: height < contentHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollIndicator.vertical: ScrollIndicator {}

        ColumnLayout {
            id: content
            readonly property int margin: m3.screenMargin(root.width)
            x: Math.max(margin, (flickable.width - width) / 2)
            y: m3.space8
            width: Math.min(m3.maxContentWidth, flickable.width - 2 * margin)
            spacing: 0

            // ---------------------------------------------------------------- On-chain (:51-113)
            M3SectionHeader {
                Layout.fillWidth: true
                text: qsTranslate('NetworkOverview', 'On-chain')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3DetailRow {
                    label: qsTranslate('NetworkOverview', 'Network')
                    text: Network.networkName
                }
                M3DetailRow {
                    label: qsTranslate('NetworkOverview', 'Status')
                    text: Network.status
                }
                M3DetailRow {
                    label: qsTranslate('NetworkOverview', 'Server')
                    // (BR-138) the server's address is left-to-right data inside a sentence that reads right to left in
                    // Arabic and Persian: an isolate keeps «10.0.2.2:51001:t» whole (the emulator showed «t:10.0.2.2:51001»)
                    text: Network.serverWithStatus.replace(Network.server, m3.isolated(Network.server))
                }
                M3DetailRow {
                    label: root._label(qsTranslate('NetworkOverview', 'Local Height:'))
                    text: Network.height
                }
                M3DetailRow {
                    visible: Network.serverHeight != 0 && Network.serverHeight != Network.height
                    label: root._label(qsTranslate('NetworkOverview', 'Server Height:'))
                    text: Network.serverHeight + " " + (Network.serverHeight < Network.height ? "(lagging)" : "(syncing...)")
                }
                M3DetailRow {
                    visible: opacity > 0
                    opacity: Network.chaintips > 1 ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: 1000 } }
                    label: root._label(qsTranslate('NetworkOverview', 'Chain tips:'))
                    text: Network.chaintips
                    valueColor: m3.error
                    actions: [
                        M3Icon {
                            iconName: 'account_tree'
                            color: m3.error
                            // the colour carries the meaning: one colour
                            mono: true
                        }
                    ]
                }
            }

            // ---------------------------------------------------------------- Mempool fees (:114-200)
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('NetworkOverview', 'Mempool fees')
            }

            M3ListGroup {
                Layout.fillWidth: true

                Item {
                    id: histogramRoot
                    Layout.fillWidth: true
                    implicitHeight: histogramLayout.height + 2 * m3.space16

                    ColumnLayout {
                        id: histogramLayout
                        x: m3.space16
                        y: m3.space16
                        width: parent.width - 2 * m3.space16
                        spacing: 0
                        M3Text {
                            // M3: no histogram (not connected, or none from the server) — a line instead of an empty card
                            visible: !(Network.feeHistogram.total > 0)
                            Layout.fillWidth: true
                            color: m3.surfaceVariantOn
                            text: qsTr('No fee data')
                        }
                        RowLayout {
                            visible: Network.feeHistogram.total > 0
                            Layout.fillWidth: true
                            Layout.preferredHeight: 28
                            spacing: 0
                            Repeater {
                                model: Network.feeHistogram.histogram
                                Rectangle {
                                    Layout.preferredWidth: 300 * (modelData[1] / Network.feeHistogram.total)
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    color: root._getFeerateColor(modelData[0])
                                    ToolTip.text: (qsTranslate('NetworkOverview', "%1 around depth %2")
                                        .arg(m3.isolated(modelData[0] + " " + UI_UNIT_NAME.FEERATE_SAT_PER_VB))
                                        .arg(m3.isolated((modelData[2]/1000000).toFixed(2) + " " + UI_UNIT_NAME.MEMPOOL_MB))
                                    )
                                    ToolTip.visible: ma.containsMouse
                                    MouseArea {
                                        id: ma
                                        anchors.fill: parent
                                        hoverEnabled: true
                                    }
                                }
                            }
                        }
                        // a tick per MB of the mempool
                        RowLayout {
                            // M3: ticks and fee labels only with a histogram (the classic page shows "NaN sat/vB")
                            visible: Network.feeHistogram.total > 0
                            Layout.fillWidth: true
                            Layout.preferredHeight: 3
                            spacing: 0

                            Repeater {
                                model: Network.feeHistogram.total / 1000000
                                RowLayout {
                                    Layout.fillHeight: true
                                    spacing: 0
                                    Rectangle {
                                        Layout.preferredWidth: 1
                                        Layout.fillWidth: false
                                        Layout.fillHeight: true
                                        color: m3.surfaceVariantOn
                                    }
                                    Item {
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                    }
                                }
                            }
                            Rectangle {
                                Layout.preferredWidth: 1
                                Layout.fillWidth: false
                                Layout.fillHeight: true
                                color: m3.surfaceVariantOn
                            }
                        }
                        RowLayout {
                            visible: Network.feeHistogram.total > 0
                            Layout.fillWidth: true
                            Layout.topMargin: m3.space4
                            M3Text {
                                role: 'labelSmall'
                                color: m3.surfaceVariantOn
                                // (BR-138: mirrored, the histogram's high fees are at the right — the arrow points there)
                                text: LayoutMirroring.enabled
                                    ? Math.ceil(Network.feeHistogram.max_fee) + " " + UI_UNIT_NAME.FEERATE_SAT_PER_VB + ' -->'
                                    : '<-- ' + Math.ceil(Network.feeHistogram.max_fee) + " " + UI_UNIT_NAME.FEERATE_SAT_PER_VB
                            }
                            M3Text {
                                Layout.fillWidth: true
                                role: 'labelSmall'
                                color: m3.surfaceVariantOn
                                horizontalAlignment: Text.AlignRight
                                text: LayoutMirroring.enabled
                                    ? '<-- ' + Math.floor(Network.feeHistogram.min_fee) + " " + UI_UNIT_NAME.FEERATE_SAT_PER_VB
                                    : Math.floor(Network.feeHistogram.min_fee) + " " + UI_UNIT_NAME.FEERATE_SAT_PER_VB + ' -->'
                            }
                        }
                    }
                }
            }

            // ---------------------------------------------------------------- Lightning (:202-234)
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('NetworkOverview', 'Lightning')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3DetailRow {
                    visible: Config.useGossip
                    label: qsTranslate('NetworkOverview', 'Gossip')
                    // Platurum (BR-17): the map's sync from the core's estimate, first; no line when it has none (-1)
                    text: (Network.gossipSyncProgress >= 0
                        ? [qsTranslate('NetworkOverview', 'network map %1%').arg(Network.gossipSyncProgress)]
                        : []).concat([
                        qsTranslate('NetworkOverview', '%1 peer', '%1 peers', Network.gossipInfo.peers).arg(Network.gossipInfo.peers),
                        qsTranslate('NetworkOverview', '%1 channel to fetch', '%1 channels to fetch', Network.gossipInfo.unknown_channels).arg(Network.gossipInfo.unknown_channels),
                        qsTranslate('NetworkOverview', '%1, %2')
                            .arg(qsTranslate('NetworkOverview', '%1 node', '%1 nodes', Network.gossipInfo.db_nodes).arg(Network.gossipInfo.db_nodes))
                            .arg(qsTranslate('NetworkOverview', '%1 channel', '%1 channels', Network.gossipInfo.db_channels).arg(Network.gossipInfo.db_channels))
                    ]).concat(Network.gossipInfo.last_background_catch_up != ''
                        ? [qsTranslate('NetworkOverview', 'updated in the background %1').arg(Network.gossipInfo.last_background_catch_up)]
                        : []).join('\n')
                }
                M3DetailRow {
                    visible: root._lightningWallet
                    label: root._label(qsTranslate('NetworkOverview', 'Channel peers:'))
                    text: root._lightningWallet ? Daemon.currentWallet.lightningNumPeers : ''
                }
            }

            // ---------------------------------------------------------------- Proxy (:236-277)
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('NetworkOverview', 'Proxy')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3DetailRow {
                    label: qsTranslate('NetworkOverview', 'Proxy')
                    text: Network.proxy.enabled ? qsTranslate('NetworkOverview', 'enabled') : qsTranslate('NetworkOverview', 'disabled')
                }
                M3DetailRow {
                    visible: Network.proxy.enabled
                    label: root._label(qsTranslate('NetworkOverview', 'Proxy server:'))
                    text: Network.proxy.host ? Network.proxy.host + ':' + Network.proxy.port : ''
                }
                M3DetailRow {
                    visible: Network.proxy.enabled
                    label: root._label(qsTranslate('NetworkOverview', 'Proxy type:'))
                    text: Network.isProxyTor ? 'TOR' : (Network.proxy.mode || '')
                    actions: [
                        M3Icon {
                            visible: Network.isProxyTor
                            iconName: 'vpn_lock'
                            color: m3.surfaceVariantOn
                        }
                    ]
                }
            }

            // ---------------------------------------------------------------- Settings (:281-315)
            M3SectionHeader {
                Layout.fillWidth: true
                Layout.topMargin: m3.space8
                text: qsTranslate('WalletMainView', 'Settings')
            }

            M3ListGroup {
                Layout.fillWidth: true

                M3ListItem {
                    headline: qsTranslate('NetworkOverview', 'Server Settings')
                    leadingIconName: 'dns'
                    trailing: chevron
                    onClicked: {
                        var dialog = serverConfig.createObject(root)
                        dialog.open()
                    }
                }
                M3ListItem {
                    headline: qsTranslate('NetworkOverview', 'Proxy Settings')
                    leadingIconName: 'vpn_lock'
                    trailing: chevron
                    onClicked: {
                        var dialog = proxyConfig.createObject(root)
                        dialog.open()
                    }
                }
                M3ListItem {
                    headline: qsTranslate('NetworkOverview', 'Nostr Settings')
                    leadingIconName: 'key'
                    trailing: chevron
                    onClicked: {
                        var dialog = nostrConfig.createObject(root)
                        dialog.open()
                    }
                }
            }
        }
    }

    Component {
        id: chevron
        M3Icon {
            iconName: 'chevron_right'
            color: m3.surfaceVariantOn
        }
    }

    // NetworkOverview.qml:319-338
    Component {
        id: serverConfig
        ServerConfigDialog {
            onClosed: destroy()
        }
    }

    Component {
        id: proxyConfig
        ProxyConfigDialog {
            onClosed: destroy()
        }
    }

    Component {
        id: nostrConfig
        NostrConfigDialog {
            onClosed: destroy()
        }
    }
}
