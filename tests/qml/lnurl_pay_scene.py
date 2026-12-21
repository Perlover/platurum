"""Platurum, track lnurl-pay-page (BR-676): the stand-in of the LNURL-pay page's object (QELnurlPay) for the scenes of the
REAL LnurlPayPage.qml — what the page reads of it, set by a cell; what the page asks of it (pay, leave) recorded in
CALLS. Added to the scene scripts of test_qml_max_switch_swipe (the page's scenes, test_lnurl_pay_page.py) and of
test_qml_keyboard_tap (the tap: test_lnurl_pay_keyboard.py, the badge line), as offer_pay_scene does for the offer page;
neither of those files' scripts is changed by it.

fresh_registry() is for the cells that make the REAL object in the test process: called in their setUp.
"""


def fresh_registry() -> None:
    """the module state of qelnurlpay as a process that has just started has it: no session, no listener, no hub. Called
    in the setUp of every test class that makes a QELnurlPay in this process. The app has one QApplication for its whole
    life and so one hub; a test class deletes its QCoreApplication when it ends (qt_util.create_qcoreapplication), which
    deletes the hub with it — the next class in the process would find a deleted one (fix round 1, review I2)"""
    from electrum.gui.qml import qelnurlpay
    qelnurlpay._sessions.clear()
    qelnurlpay._releasing.clear()
    qelnurlpay._listeners.clear()
    qelnurlpay._the_hub = None

STUB = r'''
STUBS = []


class LnurlPayStub(QObject):  # the stand-in of QELnurlPay (qelnurlpay.py): its properties as the page reads them
    changed = pyqtSignal()
    stateChanged = pyqtSignal()
    piChanged = pyqtSignal()
    walletChanged = pyqtSignal()
    authRequired = pyqtSignal(str, str, arguments=['method', 'authMessage'])
    VALUES = dict(valid=True, recipient='pay@coffee.example', provider='pay.cb.example', description='coffee',
                  minSat=1, maxSat=100000, hasFixedAmount=False, commentAllowed=0, amountValid=True,
                  commentLength=0, commentValid=True, overCanSend=False, noLightningText='', busyElsewhere=False,
                  canPay=False, state='edit', paid=False, outcomeText='', successAction={})

    def __init__(self, parent=None):
        super().__init__(parent)
        self.v = dict(self.VALUES)
        self._amount = QEAmount(parent=self)
        self._fixed = QEAmount(parent=self)
        self._no_amount = False
        self._comment = ''
        self._pi = None
        self._wallet = None
        STUBS.append(self)

    @pyqtSlot('QVariantMap')
    def set(self, kw):
        for k, val in kw.items():
            if k == 'fixedSat':
                self._fixed.satsInt = val
                self._fixed.msatsInt = val * 1000
            else:
                self.v[k] = val
        self.piChanged.emit()
        self.changed.emit()
        self.stateChanged.emit()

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
        self.changed.emit()
    @pyqtProperty(bool, notify=changed)
    def amountIsNoAmount(self): return self._no_amount
    @amountIsNoAmount.setter
    def amountIsNoAmount(self, v): self._no_amount = v
    @pyqtProperty(str, notify=changed)
    def comment(self): return self._comment
    @comment.setter
    def comment(self, t): self._comment = t
    @pyqtProperty(QObject, notify=piChanged)
    def fixedAmount(self): return self._fixed
    @pyqtProperty(bool, notify=piChanged)
    def valid(self): return self.v['valid']
    @pyqtProperty(str, notify=piChanged)
    def recipient(self): return self.v['recipient']
    @pyqtProperty(str, notify=piChanged)
    def provider(self): return self.v['provider']
    @pyqtProperty(str, notify=piChanged)
    def description(self): return self.v['description']
    @pyqtProperty('qint64', notify=piChanged)
    def minSat(self): return self.v['minSat']
    @pyqtProperty('qint64', notify=piChanged)
    def maxSat(self): return self.v['maxSat']
    @pyqtProperty(bool, notify=piChanged)
    def hasFixedAmount(self): return self.v['hasFixedAmount']
    @pyqtProperty(int, notify=piChanged)
    def commentAllowed(self): return self.v['commentAllowed']
    @pyqtProperty(bool, notify=changed)
    def amountValid(self): return self.v['amountValid']
    @pyqtProperty(int, notify=changed)
    def commentLength(self): return self.v['commentLength']
    @pyqtProperty(bool, notify=changed)
    def commentValid(self): return self.v['commentValid']
    @pyqtProperty(bool, notify=changed)
    def overCanSend(self): return self.v['overCanSend']
    @pyqtProperty(str, notify=changed)
    def noLightningText(self): return self.v['noLightningText']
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
    @pyqtProperty('QVariantMap', notify=stateChanged)
    def successAction(self): return self.v['successAction']
    @pyqtSlot()
    def pay(self): CALLS.append(('pay', self._amount.satsInt))
    @pyqtSlot(str, result=bool)
    def paysKey(self, key): return key == 'aa' * 32
    @pyqtSlot()
    def leave(self): CALLS.append(('leave',))
    @pyqtSlot()
    def authProceed(self): CALLS.append(('authProceed',))
    @pyqtSlot()
    def authCancel(self): CALLS.append(('authCancel',))


'''

REGISTER = "qmlRegisterType(LnurlPayStub, 'org.electrum', 1, 0, 'LnurlPay')\n"


def with_stub(script: str) -> str:
    """the scene script with the stand-in class and its registration (before the engine is made)"""
    anchor_class = 'class Daemon(QObject):'
    anchor_reg = "qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')\n"
    assert script.count(anchor_class) == 1 and script.count(anchor_reg) == 1
    script = script.replace(anchor_class, STUB + anchor_class, 1)
    return script.replace(anchor_reg, anchor_reg + REGISTER, 1)
