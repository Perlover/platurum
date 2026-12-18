"""BR-654 (е) (track labels, plan v2 Р5 + E1 of the first check, E5 of the second): the label field of the REAL
TxDetailsPage.qml keeps what was typed on every way out — Enter saves as ✓ does, Back with the field open saves it,
the app leaving the screen (AppController.leftScreen: Home, Recents, an authentication over the app) saves it; ✕ alone
drops it — also when a way out follows it (leaving the screen, Back). ✓ (pressed by its objectName) saves. Each save
closes the field.

Behaviour (offscreen Qt in a subprocess, Material style): the scene of tests/qml/test_qml_close_first.py (the REAL
WalletMainView.qml with the REAL PaymentFlow.qml and the REAL routes; the REAL TxDetailsPage.qml opened as
M3HistoryDelegate opens it: app.pushPage(app.routes.txDetails, {txid})). Stand-ins: the scene's AppController gets the
signal leftScreen (the real QEAppController's, test_qml_labels_leave_br654 w6 measures that it is emitted); TxDetails is
close_first's REAL QETxDetails with its wallet and txid replaced, and here its label wallet replaced by a recorder of
`set_label(txid, label)` — so the page's REAL QETxDetails.setLabel runs, and what it hands the wallet is read.
Keys are real key events (QTest) into the focused field: Ctrl+A, then the letters (the field held the label).
What a cell reads: the labels handed to the wallet, in order; whether the field is still open; the page on top.
After Back the page is opened again from History (fix round 1, review B PROOF-1 and PROOF-2): ✓; then ✕ followed by
leaving the screen; then ✕ followed by Back — each of the last two reads what was handed since the step before it.
Expected values: literals written here (the typed words, the scene's txid; `[]` — nothing handed).
"""
import os
import unittest

from .test_qml_close_first import _CloseFirst, _driver as _close_first_driver, TXID

_LABEL_WALLET = r'''
class LabelWallet:  # the wallet the page's tx was loaded from (QETxDetails._label_wallet): records set_label
    handed = []

    def set_label(self, key, text=None, **kw):
        LabelWallet.handed.append([key, text])
        return True


class TxDetails(qeapp.QETxDetails):'''


def _driver():
    d = _close_first_driver()
    for old, new in (
            ("class AppController(QObject):\n", "class AppController(QObject):\n    leftScreen = pyqtSignal()\n"),
            ("\nclass TxDetails(qeapp.QETxDetails):", "\n" + _LABEL_WALLET),
            ("        TxDetails.made.append(self)\n",
             "        TxDetails.made.append(self)\n        self._label_wallet = LabelWallet()  # the page's real setLabel writes here\n"),
            ("    elif op == 'confirm':", r'''    elif op == 'type':  # Ctrl+A, then the letters, into the focused item
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt
        QTest.keyClick(w, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        for ch in arg:
            QTest.keyClick(w, Qt.Key(ord(ch.upper())))
        settle(0.3)
        out.append(None)
    elif op == 'enter':
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import Qt
        QTest.keyClick(w, Qt.Key.Key_Return)
        settle(0.3)
        out.append(None)
    elif op == 'leave':  # the app left the screen: what QEAppController's WalletFilesOnLeave emits first
        controller.leftScreen.emit()
        settle(0.3)
        out.append(None)
    elif op == 'handed':
        out.append(list(LabelWallet.handed))
    elif op == 'confirm':'''),
    ):
        assert d.count(old) == 1, old
        d = d.replace(old, new)
    return d


_SCENE_JS = r'''
    function _labelButton(name) { return _named(stackView.currentItem, name) }
    function labelOpen() { _labelButton('txLabelEditOpen').clicked(); return labelFieldState() }
    function labelCancel() { _labelButton('txLabelCancel').clicked(); return labelFieldState() }
    function labelSave() { _labelButton('txLabelSave').clicked(); return labelFieldState() }
    function labelBack() { stackView.pop(); return labelFieldState() }
    function labelFieldState() {
        var page = stackView.currentItem
        var field = _named(page, 'txLabelEdit')
        var open = false
        for (var it = field; it; it = it.parent) { open = true; if (!it.visible) { open = false; break } }
        return JSON.stringify({ top: _name(page), open: !!field && open, focus: !!field && field.field.activeFocus })
    }
}
'''


def _scene_text():
    from . import test_qml_close_first as cf
    assert cf._SCENE.endswith('}\n')
    return cf._SCENE[:-2] + _SCENE_JS


class TestTxPageLabelField(_CloseFirst):
    STEPS = [['q', ['open']], ['q', ['fromHistory', TXID]], ['settle', 0.6],                      # 0-2
             ['q', ['labelOpen']], ['type', 'rent'], ['enter', None], ['handed', None],           # 3-6 Enter
             ['q', ['labelFieldState']],                                                               # 7
             ['q', ['labelOpen']], ['type', 'xx'], ['q', ['labelCancel']], ['handed', None],     # 8-11 ✕
             ['q', ['labelOpen']], ['type', 'home'], ['leave', None], ['handed', None],          # 12-15 leave screen
             ['q', ['labelFieldState']],                                                               # 16
             ['q', ['labelOpen']], ['type', 'back'], ['q', ['labelBack']], ['handed', None],          # 17-20 Back
             ['q', ['fromHistory', TXID]], ['settle', 0.6],                                           # 21-22 again
             ['q', ['labelOpen']], ['type', 'ok'], ['q', ['labelSave']], ['handed', None],       # 23-26 ✓
             ['q', ['labelOpen']], ['type', 'xx'], ['q', ['labelCancel']], ['leave', None],      # 27-30 ✕, leave
             ['handed', None], ['q', ['labelFieldState']],                                            # 31-32
             ['q', ['labelOpen']], ['type', 'yy'], ['q', ['labelCancel']], ['q', ['labelBack']],  # 33-36 ✕, Back
             ['handed', None]]                                                                         # 37

    @classmethod
    def setUpClass(cls):
        super(_CloseFirst, cls).setUpClass()
        from . import test_qml_close_first as cf
        m3 = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'ReceivePage.qml'), 'w', encoding='utf-8') as f:
            f.write(cf._RECEIVE_PAGE)
        saved = cf._SCENE, cf._driver
        cf._SCENE, cf._driver = _scene_text(), _driver
        try:
            cls.r = cls._scene(cls.STEPS)
        finally:
            cf._SCENE, cf._driver = saved

    def test_e0_the_field_opens_focused(self):
        self.assertEqual({'top': 'On-chain Transaction', 'open': True, 'focus': True}, self.r[3])

    def test_e1_enter_saves_and_closes(self):
        self.assertEqual([[TXID, 'rent']], self.r[6])
        self.assertFalse(self.r[7]['open'])

    def test_e3_cancel_drops_what_was_typed(self):
        self.assertEqual([[TXID, 'rent']], self.r[11])
        self.assertFalse(self.r[10]['open'])

    def test_e4_leaving_the_screen_saves_and_closes(self):
        self.assertEqual([[TXID, 'rent'], [TXID, 'home']], self.r[15])
        self.assertFalse(self.r[16]['open'])

    def test_e2_back_with_the_field_open_saves(self):
        self.assertEqual([[TXID, 'rent'], [TXID, 'home'], [TXID, 'back']], self.r[20])
        self.assertEqual('M3WalletMainView', self.r[19]['top'])

    def test_e5_the_check_button_saves_and_closes(self):
        self.assertEqual([[TXID, 'rent'], [TXID, 'home'], [TXID, 'back'], [TXID, 'ok']], self.r[26])
        self.assertFalse(self.r[25]['open'])

    def test_e6_cancel_then_leaving_the_screen_saves_nothing(self):
        self.assertFalse(self.r[29]['open'])  # the premise: ✕ closed the field
        self.assertEqual([], self.r[31][len(self.r[26]):])
        self.assertFalse(self.r[32]['open'])

    def test_e7_cancel_then_back_saves_nothing(self):
        self.assertEqual('M3WalletMainView', self.r[36]['top'])  # the premise: Back left the page
        self.assertEqual([], self.r[37][len(self.r[31]):])

    def test_the_page_says_nothing(self):
        self.assertEqual([], [x for x in self.said if 'TxDetailsPage.qml' in x])
