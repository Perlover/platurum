# Platurum: the shared messages (electrum/gui/messages.py) that name THIS app "Electrum" and that the mobile GUI
# shows, in Platurum wording. messages.py is shared with the desktop Qt GUI, so these are not edited there: the
# mobile layer (QEConfig.getTranslatedMessage, the channel models) asks here first. (One exception: the terms of
# use, MSG_TERMS_OF_USE, are Platurum's text in messages.py itself, for both GUIs: BR-16.) Only messages
# where "Electrum" is the app are reworded; the meaning of each is kept. A protocol or server name stays.
# The reworded strings are new source texts: they have no translations yet.
# Platurum (BR-214): also the words for a channel's state (channel_state_text), shown by the channel page and list.

from electrum.i18n import _
from electrum.gui import messages

# The channel backup speaks of the device it is on, and «Share» there is a file the person saves: a computer or a phone. Not
# platform.is_android(): the cells of the phone run on a computer. Set by the start of the window on a computer, and by nobody else;
# asked at every call, never kept (a module's constant, a `constant` property)
_on_computer = False


def on_computer() -> bool:
    return _on_computer


def set_on_computer(value: bool = True) -> None:
    global _on_computer
    _on_computer = bool(value)


def _platurum_texts() -> dict:
    # evaluated on each call, so a language set after import is used (as _() itself does)
    return {
        'MSG_CONNECTMODE_SERVER_HELP': _(
            "Platurum connects to a unique server in order to receive your transaction history. "
            "This server will learn your wallet addresses."
        ),
        'MSG_CONNECTMODE_NODES_HELP': _(
            "In addition to your history server, Platurum will try to maintain connections with ~10 extra servers, in order to download block headers and find out the longest blockchain. "
            "These servers are only used for block header notifications and fee estimates; they do not learn your wallet addresses. "
            "Getting block headers from multiple sources is useful to detect lagging servers and forks. "
            "Fork detection is security-critical for determining number of confirmations."
        ),
        'MSG_CONNECTMODE_AUTOCONNECT_HELP': _(
            "Platurum will always use a history server that is on the longest blockchain. "
            "If your current server is unresponsive or lagging, Platurum will switch to another server."
        ),
        'MSG_CONNECTMODE_MANUAL_HELP': _(
            "Platurum will stay with the server you selected. It will warn you if your server is lagging."
        ),
        'MSG_CONNECTMODE_ONESERVER_HELP': _(
            "Platurum will stay with the server you selected, and it will not connect to additional nodes. "
            "This will disable fork detection. "
            "This mode is only intended for connecting to your own fully trusted server. "
            "Using this option on a public server is a security risk and is discouraged."
        ),
        # BR-369 (track drive-account, plan v2 D6′ + check E4, E4′ of coord57, review round 1 A-F1): what the app does — the backup and its
        # states in the places the person ticks (qechannelbackup), the opening that waits for it (qechannelgate) unless the channel is
        # truly recoverable from the seed (lnworker.is_truly_recoverable: sent at once), closing alone from the backup (lnworker)
        'MSG_LIGHTNING_WARNING': _(
            "Your channels are backed up in the places you tick in Settings → Channel backup: the backup of your channels and of their latest state, updated by the wallet itself. A new channel's backup is written there when you open it: the opening waits until it is written, or until you confirm you saved it yourself, unless your seed words alone can find that channel. If you lose this computer, your seed words and the backup in a place outside it get your Lightning funds back: you can close a channel yourself, even if its node does not answer, as long as that backup is up to date. A backup you save yourself only lets you ask the node to close the channel."
        ) if on_computer() else _(
            "Your channels are backed up in the places you tick in Settings → Channel backup: the backup of your channels and of their latest state, updated by the wallet itself. A new channel's backup is written there when you open it: the opening waits until it is written, or until you confirm you saved it yourself, unless your seed words alone can find that channel. With “Share manually” only, the wallet asks you to send the backup right after the opening. If you lose this phone, your seed words and the backup in a place you ticked get your Lightning funds back: you can close a channel yourself, even if its node does not answer, as long as that backup is up to date. A backup you send yourself only lets you ask the node to close the channel."
        ),
    }


def message(key: str) -> str:
    """The text of messages.<key> as the mobile GUI shows it: the Platurum wording where messages.py names this
    app "Electrum", messages.py itself otherwise."""
    text = _platurum_texts().get(key)
    if text is not None:
        return text
    return getattr(messages, key)


def channel_state_text(gui_state: str) -> str:
    """Platurum (BR-214): the words the channel page and the channel list show for a channel's state, translated in
    the language of the moment. gui_state is the core's AbstractChannel.get_state_for_GUI(): a ChannelState name,
    'FORCE-CLOSING' (a closing transaction not mined yet) or, for an open channel whose peer is not GOOD, a PeerState
    name. The QML compares the raw value (state == 'OPEN'), never these words. An unknown value (a state a later
    Electrum adds) is shown as it comes. The English words are keys Electrum's catalog does not have (its "Funded" and
    "Disconnected" would show through the lookup without context: ru «Пополненые»)."""
    if gui_state == 'PREOPENING':
        return _('Negotiating', context='ChannelState')
    if gui_state == 'OPENING':
        return _('Opening', context='ChannelState')
    if gui_state == 'FUNDED':
        return _('Funding confirmed', context='ChannelState')
    if gui_state == 'OPEN':
        return _('Open', context='ChannelState')
    if gui_state == 'SHUTDOWN':
        return _('Shutting down', context='ChannelState')
    if gui_state == 'CLOSING':
        return _('Closing', context='ChannelState')
    if gui_state in ('FORCE_CLOSING', 'FORCE-CLOSING'):
        return _('Force-closing', context='ChannelState')
    if gui_state == 'REQUESTED_FCLOSE':
        return _('Force-close requested', context='ChannelState')
    if gui_state == 'WE_ARE_TOXIC':
        return _('Outdated state', context='ChannelState')
    if gui_state == 'CLOSED':
        return _('Closed', context='ChannelState')
    if gui_state == 'REDEEMED':
        return _('Redeemed', context='ChannelState')
    if gui_state == 'DISCONNECTED':
        return _('No connection', context='ChannelState')
    if gui_state == 'REESTABLISHING':
        return _('Reconnecting', context='ChannelState')
    if gui_state == 'BAD':
        return _('Connection error', context='ChannelState')
    return gui_state
