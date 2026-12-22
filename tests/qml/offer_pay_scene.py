"""Platurum, track bolt12-offer (BR-616): the stand-in of the offer page's object (QEOfferPay) for the scenes of the REAL
OfferPayPage.qml — what the page reads of it, set by a cell; what the page asks of it (pay, answerConsent, leave)
recorded in CALLS. It is added to the scene scripts of test_qml_max_switch_swipe (the scenes of the offer page,
test_offer_pay_scenes.py) and of test_qml_keyboard_tap (the tap, test_offer_pay_keyboard.py), whose fonts (PT Mono),
style and stand-ins of Config / Daemon they share; neither of those files is changed.
"""

STUB = r'''
STUBS = []


class OfferPayStub(QObject):  # the stand-in of QEOfferPay (qeofferpay.py): its properties as the page reads them
    changed = pyqtSignal()
    stateChanged = pyqtSignal()
    askingChanged = pyqtSignal()
    piChanged = pyqtSignal()
    walletChanged = pyqtSignal()
    VALUES = dict(valid=True, issuer='', description='', expiry=0, hasFixedAmount=False, uriAmountSat=0,
                  quantityShown=False, quantityMax=0, noteMax=64, noteLength=0, quantityValid=True, noteValid=True,
                  totalKnown=False, enterAmountText='Enter the amount you want to send', noLightningText='',
                  overCanSend=False, busyElsewhere=False, canPay=False, state='edit', paid=False, outcomeText='',
                  asking=False)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.v = dict(self.VALUES)
        self._amount = QEAmount(parent=self)
        self._fixed = QEAmount(parent=self)
        self._total = QEAmount(parent=self)
        self._no_amount = False
        self._qtext = ''
        self._note = ''
        self._pi = None
        self._wallet = None
        STUBS.append(self)

    @pyqtSlot('QVariantMap')
    def set(self, kw):
        for k, val in kw.items():
            if k == 'fixedMsat':
                self._fixed.msatsInt = val
                self._fixed.satsInt = val // 1000
            elif k == 'totalMsat':
                self._total.msatsInt = val
                self._total.satsInt = val // 1000
            else:
                self.v[k] = val
        self.piChanged.emit()
        self.changed.emit()
        self.stateChanged.emit()
        self.askingChanged.emit()

    @pyqtProperty(QObject, notify=walletChanged)
    def wallet(self): return self._wallet
    @wallet.setter
    def wallet(self, w): self._wallet = w
    @pyqtProperty('QVariant', notify=piChanged)
    def pi(self): return self._pi
    @pi.setter
    def pi(self, p): self._pi = p
    @pyqtProperty(QObject, notify=changed)
    def amount(self): return self._amount
    @amount.setter
    def amount(self, a):
        if a is not None:
            self._amount.satsInt = a.satsInt
            self._amount.msatsInt = a.msatsInt
        CALLS.append(('amount', self._amount.satsInt))
        self.changed.emit()
    @pyqtProperty(bool, notify=changed)
    def amountIsNoAmount(self): return self._no_amount
    @amountIsNoAmount.setter
    def amountIsNoAmount(self, v): self._no_amount = v
    @pyqtProperty(str, notify=changed)
    def quantityText(self): return self._qtext
    @quantityText.setter
    def quantityText(self, t): self._qtext = t
    @pyqtProperty(str, notify=changed)
    def note(self): return self._note
    @note.setter
    def note(self, t): self._note = t
    @pyqtProperty(QObject, notify=piChanged)
    def fixedAmount(self): return self._fixed
    @pyqtProperty(QObject, notify=changed)
    def total(self): return self._total
    @pyqtProperty(bool, notify=piChanged)
    def valid(self): return self.v['valid']
    @pyqtProperty(str, notify=piChanged)
    def issuer(self): return self.v['issuer']
    @pyqtProperty(str, notify=piChanged)
    def description(self): return self.v['description']
    @pyqtProperty('qint64', notify=piChanged)
    def expiry(self): return self.v['expiry']
    @pyqtProperty(bool, notify=piChanged)
    def hasFixedAmount(self): return self.v['hasFixedAmount']
    @pyqtProperty('qint64', notify=piChanged)
    def uriAmountSat(self): return self.v['uriAmountSat']
    @pyqtProperty(bool, notify=piChanged)
    def quantityShown(self): return self.v['quantityShown']
    @pyqtProperty('qint64', notify=piChanged)
    def quantityMax(self): return self.v['quantityMax']
    @pyqtProperty(int, constant=True)
    def noteMax(self): return 64
    @pyqtProperty(bool, notify=changed)
    def quantityValid(self): return self.v['quantityValid']
    @pyqtProperty(bool, notify=changed)
    def noteValid(self): return self.v['noteValid']
    @pyqtProperty(int, notify=changed)
    def noteLength(self): return self.v['noteLength']   # (fix round 1, A5) the counter reads the object
    @pyqtProperty(str, constant=True)
    def enterAmountText(self): return self.v['enterAmountText']
    @pyqtProperty(str, notify=changed)
    def noLightningText(self): return self.v['noLightningText']   # (BR-680 review round 1, A-F2)
    @pyqtProperty(bool, notify=changed)
    def totalKnown(self): return self.v['totalKnown']
    @pyqtProperty(bool, notify=changed)
    def overCanSend(self): return self.v['overCanSend']
    @pyqtProperty(bool, notify=changed)
    def busyElsewhere(self): return self.v['busyElsewhere']
    @pyqtProperty(bool, notify=changed)
    def canPay(self):
        return self.v['canPay'] if self.v['canPay'] != 'amount' else self._amount.satsInt > 0
    @pyqtProperty(str, notify=stateChanged)
    def state(self): return self.v['state']
    @pyqtProperty(bool, notify=stateChanged)
    def paid(self): return self.v['paid']
    @pyqtProperty(str, notify=stateChanged)
    def outcomeText(self): return self.v['outcomeText']
    @pyqtProperty(bool, notify=askingChanged)
    def asking(self): return self.v['asking']
    @pyqtSlot()
    def pay(self): CALLS.append(('pay', self._amount.satsInt))
    @pyqtSlot(bool)
    def answerConsent(self, c): CALLS.append(('answer', c))
    @pyqtSlot()
    def leave(self): CALLS.append(('leave',))


'''

REGISTER = "qmlRegisterType(OfferPayStub, 'org.electrum', 1, 0, 'OfferPay')\n"


def with_stub(script: str) -> str:
    """the scene script with the stand-in class and its registration (before the engine is made)"""
    anchor_class = 'class Daemon(QObject):'
    anchor_reg = "qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')\n"
    assert script.count(anchor_class) == 1 and script.count(anchor_reg) == 1
    script = script.replace(anchor_class, STUB + anchor_class, 1)
    return script.replace(anchor_reg, anchor_reg + REGISTER, 1)
