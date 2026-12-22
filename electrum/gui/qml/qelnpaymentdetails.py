from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QVariant

from electrum.logging import get_logger
from electrum.lnurl import clean_service_text, success_action_view
from electrum.lnworker import PaymentDirection
from electrum.util import bfh, format_time

from .qetypes import QEAmount
from .qewallet import QEWallet

# Platurum (BR-696): the most line breaks the page shows of the recipient's description, so that a text made of them does not
# push the payment hash and the preimage (the proof of payment), which stand under it, out of reach. (A text without breaks
# is wrapped in full: at most the 4096 characters of its record.)
DESCRIPTION_LINES = 40


def shown_description(text: str) -> str:
    """the recipient's text for its row: cleaned as the service's reply on this page is (a tab leaves a space, not
    nothing), at most DESCRIPTION_LINES of its lines, then a line «…»"""
    text = clean_service_text(text.replace('\t', ' '))
    breaks = [i for i, c in enumerate(text) if c in '\n\u2028']  # (where Qt breaks a plain text; not at U+2029)
    if len(breaks) >= DESCRIPTION_LINES:
        text = text[:breaks[DESCRIPTION_LINES - 1]] + '\n…'
    return text


class QELnPaymentDetails(QObject):
    _logger = get_logger(__name__)

    detailsChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self._wallet = None
        self._key = None
        self._label = ''
        self._recipient_description = ''
        self._payee = ('', '')
        self._date = None
        self._timestamp = 0
        self._fee = QEAmount()
        self._amount = QEAmount()
        self._status = ''
        self._phash = ''
        self._preimage = ''
        self._success_action = {}

    walletChanged = pyqtSignal()
    @pyqtProperty(QVariant, notify=walletChanged)
    def wallet(self) -> QEWallet:
        return self._wallet

    @wallet.setter
    def wallet(self, wallet: QEWallet):
        assert wallet is None or isinstance(wallet, QEWallet)
        if self._wallet != wallet:
            self._wallet = wallet
            self.walletChanged.emit()

    keyChanged = pyqtSignal()
    @pyqtProperty(str, notify=keyChanged)
    def key(self):
        return self._key

    @key.setter
    def key(self, key: str):
        if self._key != key:
            self._logger.debug(f'key set -> {key}')
            self._key = key
            self.keyChanged.emit()
            self.update()

    labelChanged = pyqtSignal()
    @pyqtProperty(str, notify=labelChanged)
    def label(self):
        return self._label

    @pyqtSlot(str)
    def setLabel(self, label: str):
        if label != self._label:
            self._wallet.wallet.set_label(self._key, label)
            self._label = label
            self.labelChanged.emit()

    # Platurum (BR-696, track pay-label plan v2 Р3): what the recipient of an outgoing payment said about it, '' when
    # nothing or for a payment made before this was kept
    @pyqtProperty(str, notify=detailsChanged)
    def recipientDescription(self):
        return self._recipient_description

    # Platurum (BR-696): whom the person paid through LNURL, the names as on the paying page (QELnurlPay): the typed
    # Lightning address; for a bare LNURL the host of its service
    @pyqtProperty(str, notify=detailsChanged)
    def recipient(self):
        return self._payee[0]

    @pyqtProperty(str, notify=detailsChanged)
    def provider(self):
        return self._payee[1]

    @pyqtProperty(str, notify=detailsChanged)
    def status(self):
        return self._status

    @pyqtProperty(str, notify=detailsChanged)
    def date(self):
        return self._date

    @pyqtProperty(int, notify=detailsChanged)
    def timestamp(self):
        return self._timestamp

    @pyqtProperty(str, notify=detailsChanged)
    def paymentHash(self):
        return self._phash

    @pyqtProperty(str, notify=detailsChanged)
    def preimage(self):
        return self._preimage

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def amount(self):
        return self._amount

    @pyqtProperty(QEAmount, notify=detailsChanged)
    def fee(self):
        return self._fee

    # Platurum (BR-193, plan lnurl-success D7): the service's reply of this (settled) payment, {} when there is none
    @pyqtProperty('QVariantMap', notify=detailsChanged)
    def successAction(self):
        return self._success_action

    def _update_success_action(self):
        self._success_action = {}
        try:
            wallet = self._wallet.wallet
            record = wallet.get_lnurl_record(self._key)
            if record:
                preimage = wallet.lnworker.get_preimage(bytes.fromhex(self._key)) if wallet.lnworker else None
                self._success_action = success_action_view(record, preimage)
        except Exception as e:
            self._logger.error(f'successAction: {type(e).__name__}')
            self._success_action = {}

    def update(self):
        if self._wallet is None:
            self._logger.error('wallet undefined')
            return

        # TODO this is horribly inefficient. need a payment getter/query method
        tx = self._wallet.wallet.lnworker.get_lightning_history()[self._key]

        self._fee.msatsInt = 0 if not tx.fee_msat else int(tx.fee_msat)
        self._amount.msatsInt = int(tx.amount_msat)
        self._label = tx.label
        self._recipient_description = ''
        # Platurum (BR-696, plan v2 Р3): with a record of the payment the label is the person's words alone, and the
        # recipient's are apart; without one (an older payment) as before. (No text of a payment goes to the log.)
        note = self._wallet.wallet.get_payment_note(self._key)
        if note is not None and tx.direction != PaymentDirection.RECEIVED:
            self._label = self._wallet.wallet.get_all_labels().get(self._key) or ''
            self._recipient_description = shown_description(note['description'] or note['service_text'])
        self._payee = self._wallet.wallet.get_lnurl_payee(self._key)
        if any(self._payee) and tx.direction == PaymentDirection.RECEIVED:
            self._payee = ('', '')
        self._date = format_time(tx.timestamp)
        self._timestamp = tx.timestamp
        self._status = 'settled'  # TODO: other states? get_lightning_history is deciding the filter for us :(
        self._phash = tx.payment_hash
        self._preimage = tx.preimage
        self._update_success_action()

        self.detailsChanged.emit()
