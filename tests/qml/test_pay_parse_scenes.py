"""Platurum, track pay-parse (BR-566), cell C3 of plan v1 (+ check E1, E3, go-ahead N11): the REAL PaymentFlow.qml over
the REAL resolver.

The scene of test_qml_whats_new_scenes.py (TestExternalLink's: the real WalletMainView.qml with the real PaymentFlow.qml,
the tabs, the invoice page and the LNURL dialogs replaced in the copy by plain stand-ins), with ONE difference: the
type PIResolver is the REAL QEPIResolver (electrum/gui/qml/qepiresolver.py) — its signals, its recipient setter, the real
PaymentIdentifier — and not the scene's stand-in; only its wallet is none (the rows here need none: a login link and a
web link end at the parse). So a signal of the real resolver that PaymentFlow does not know (a name, a number of
arguments) fails here, where the stand-in's scenes would stay green (check E3). The scene's message dialog records its
title, icon and text; the Send page is a stand-in with `restart()` counted (PaymentFlow.restartSendDialog calls it).
- A login link pasted (keyauth://, a web link carrying a login LNURL) and one from outside (app.pendingIntent): no
  message; the login window opens (BR-567, plan lnurl-auth v2 D6: a stand-in written here, which records the host of
  the link it was given, read by the real lnurl.ascii_host of the link's own URL) for the LNURL's own host; closing it
  does not restart the Send page; a link from outside is in progress while its window is open, over when it closes.
- A web link pasted: the «Error» dialog with the honest sentence; closing it restarts the Send page once.
Expected values: literals by hand (the sentences of the plan, tests/pay_parse_inputs.py; the title «Error» and the icon
`warning` of PaymentFlow's error dialog; the hosts of the links).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from ..pay_parse_inputs import lnurl_of, K1, LOGIN_URL, WEB_LINK
from .test_qml_whats_new_scenes import _Scenes, _DRIVER, _WALLET, UPDATE, ROOT


def _driver():
    d = _DRIVER
    start = d.index('class PIResolver(QObject):')
    end = d.index('\nclass ', start + 1)
    real = r'''
from electrum.gui.qml.qepiresolver import QEPIResolver as _RealResolver


class _NoWallet:
    wallet = None


class PIResolver(_RealResolver):
    """the REAL QEPIResolver (its signals, its recipient setter); the wallet of the scene's stand-in is not taken"""
    last = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._wallet = _NoWallet()
        PIResolver.last = self

    def _get_wallet(self):
        return None

    def _set_wallet(self, w):
        pass

    wallet = pyqtProperty(QVariant, _get_wallet, _set_wallet)


class LoginProbe(QObject):
    """BR-567: the host of the login link a login window was given (its PaymentIdentifier's own URL)"""

    @pyqtSlot(QVariant, result=str)
    def hostOf(self, pi):
        from electrum.lnurl import ascii_host, host_of_url
        return ascii_host(host_of_url(pi.lnurl))


qmlRegisterType(LoginProbe, 'org.electrum', 1, 0, 'LoginProbe')

'''
    return d[:start] + real + d[end:]


_MESSAGE = ("    property Component messageDialog: Component { Popup { property string title; property string iconName;\n"
            "                                                         property string text; objectName: 'stubMessage' } }\n")
assert _WALLET.count(_MESSAGE) == 1 and _WALLET.endswith('}\n')
_SCENE = _WALLET.replace(_MESSAGE, r'''
    property var shown: []
    property var lastMessage: null
    property Component messageDialog: Component { Popup { property string title; property string iconName
                                                         property string text; objectName: 'stubMessage'
                                                         Component.onCompleted: { app.shown.push([title, iconName, text])
                                                                                  app.lastMessage = this } } }
    QtObject { id: sendStub; property int restarts: 0; function restart() { restarts++ } }
    property var logins: []
    property var lastLogin: null
''')[:-2] + r'''
    function pp() {
        return JSON.stringify({ shown: app.shown, logins: app.logins, restarts: sendStub.restarts,
                                flag: view.paymentFlow.externalLinkInProgress, pending: app.pendingIntent })
    }
    function withSend() { view.paymentFlow._sendDialog = sendStub; return pp() }
    function give(text) { app.shown = []; app.logins = []; view.paymentFlow.dispatch(text); return pp() }
    function fromOutside(text) { app.shown = []; app.logins = []; app.pendingIntent = text; return pp() }
    function closeMessage() { app.lastMessage.close(); app.lastMessage = null; return pp() }
    function closeLogin() { app.lastLogin.close(); app.lastLogin = null; return pp() }
}
'''


# BR-567: the login window's stand-in in this scene's copy: it records the host of the link it was given
_LOGIN_WINDOW = ('import QtQuick\nimport QtQuick.Controls\nimport org.electrum 1.0\n'
                 'Popup { objectName: "stubLoginWindow"; property var pi; LoginProbe { id: probe }\n'
                 '        Component.onCompleted: { app.logins.push(probe.hostOf(pi)); app.lastLogin = this } }\n')


class TestTheRealResolverInTheFlow(_Scenes):
    """behaviour: the real PaymentFlow over the real QEPIResolver"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        m3 = os.path.join(cls.tmp, 'wallet', 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'LnurlAuthDialog.qml'), 'w', encoding='utf-8') as f:
            f.write(_LOGIN_WINDOW)

    def play(self, scene, steps, copy='wallet', **args):
        m3 = os.path.join(self.tmp, copy, 'electrum', 'gui', 'qml', 'components_m3')
        with open(os.path.join(m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(scene)
        data = tempfile.mkdtemp(prefix='pay-parse-data-')
        self.addCleanup(shutil.rmtree, data)
        args = dict({'notes': self.notes}, **args, steps=steps, data=data)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _driver(), m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results']

    def setUp(self):
        if not hasattr(type(self), 'r'):
            type(self).r = self.play(_SCENE, [
                ['q', ['open']], ['q', ['withSend']],                                           # 0, 1
                ['q', ['give', f'keyauth://site.example?tag=login&k1={K1}']], ['q', ['closeLogin']],
                ['settle', 0.5], ['q', ['pp']],                                                 # 2-5
                ['q', ['give', f'https://shop.example/r?lightning={lnurl_of(LOGIN_URL)}']], ['q', ['closeLogin']],
                ['settle', 0.5], ['q', ['pp']],                                                 # 6-9
                ['q', ['withSend']],                                                            # 10 (check E5)
                ['q', ['give', 'https://shop.example/landing']], ['q', ['closeMessage']],
                ['settle', 0.5], ['q', ['pp']],                                                 # 11-14
                ['q', ['fromOutside', 'lightning:' + lnurl_of(LOGIN_URL)]], ['q', ['closeLogin']],
                ['settle', 0.5], ['q', ['pp']],                                                 # 15-18
            ], keys=UPDATE)

    def test_a_pasted_login_link(self):
        # BR-567 (plan lnurl-auth v2 D6): the login window, no message; its close does not restart the Send page
        self.assertEqual({'shown': [], 'logins': ['site.example'], 'restarts': 0, 'flag': False, 'pending': ''},
                         self.r[2])
        self.assertEqual(0, self.r[5]['restarts'])

    def test_a_login_lnurl_inside_a_web_link_names_its_own_host(self):
        self.assertEqual(([], ['auth.other.example']), (self.r[6]['shown'], self.r[6]['logins']))
        self.assertEqual(0, self.r[9]['restarts'])

    def test_a_web_link(self):
        self.assertEqual([['Error', 'warning', WEB_LINK]], self.r[11]['shown'])
        self.assertEqual(1, self.r[14]['restarts'])   # check E5: its own close, once

    def test_a_login_link_from_outside_ends_the_link(self):
        # the window is the external link's page: in progress while it is open, over when it closes (BR-256)
        self.assertEqual({'shown': [], 'logins': ['auth.other.example'], 'restarts': 1, 'flag': True, 'pending': ''},
                         self.r[15])
        self.assertEqual((1, False), (self.r[18]['restarts'], self.r[18]['flag']))
