# Platurum: the shared messages (electrum/gui/messages.py) that name THIS app "Electrum" and that the mobile GUI
# shows, in Platurum wording. messages.py is shared with the desktop Qt GUI, so these are not edited there: the
# mobile layer (QEConfig.getTranslatedMessage, the channel models) asks here first. (One exception: the terms of
# use, MSG_TERMS_OF_USE, are Platurum's text in messages.py itself, for both GUIs: BR-16.) Only messages
# where "Electrum" is the app are reworded; the meaning of each is kept. A protocol or server name stays.
# The reworded strings are new source texts: they have no translations yet.

from electrum.i18n import _
from electrum.gui import messages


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
        'MSG_LIGHTNING_WARNING': _(
            "Platurum uses static channel backups. If you lose your wallet file, you will need to request your channel to be force-closed by the remote peer in order to recover your funds. This assumes that the remote peer is reachable, and has not lost its own data."
        ),
        # the same parts as upstream (their translations stay), only the sentence that names the app is new
        'MSG_LN_EXPLAIN_SCB_BACKUPS': "".join([
            _("Channel backups can be imported in another instance of the same wallet."), " ",
            _("In Platurum, use the 'Send' button to scan this QR code."), " ",
            "\n\n",
            _("Please note that channel backups cannot be used to restore your channels."), " ",
            _("If you lose your wallet file, the only thing you can do with a backup is to request your channel to be closed, so that your funds will be sent on-chain."),
        ]),
    }


def message(key: str) -> str:
    """The text of messages.<key> as the mobile GUI shows it: the Platurum wording where messages.py names this
    app "Electrum", messages.py itself otherwise."""
    text = _platurum_texts().get(key)
    if text is not None:
        return text
    return getattr(messages, key)
