"""Platurum, track privacy-send (board items BR-276, BR-249): on Android the app sends nothing to Electrum's label
server and makes no DNS query for a recipient.

- TestLabelSyncAtStartup (BR-276, acceptance 1): a data directory whose earlier build had «Synchronize labels» on
  (`plugins.labels.enabled = true`, the write of the old switch: Plugins.enable -> SimpleConfig.enable_plugin). The
  new build starts as daemon.run_gui starts it: a new SimpleConfig read from the disk, the real Plugins of the QML GUI
  (they load the labels plugin, which sends nothing as it loads), then the REAL ElectrumGui.__init__, with stand-ins
  only for the parts of Qt's application it builds (ElectrumQmlApplication, the translator, the crash hook, the load
  of main.qml). Then a wallet is opened (the load_wallet hook, as QEDaemon.loadWallet runs it) and a label is written
  (Abstract_Wallet.set_label: the set_label hook). On Android: the plugin is off and out of the GUI's init_qml, the
  config on the disk says so, and not one request reaches the label server or any other aiohttp session; off Android
  (the control of the counters): the same steps reach the label server with the plugin's two requests. A data
  directory where the plugin was never on is not written.
- TestTheSwitchSlot (BR-276): QEAppController.setPluginEnabled, the one slot of the QML that enables a plugin, called
  as the old Settings switch called it, on a stand-in `self` carrying the real Plugins: refused on Android (nothing
  loaded, nothing written, nothing sent), as before off Android (loaded, written, the plugin asks the server for the
  open wallet's labels).
- TestTheSettingsTab (BR-276): the real SettingsTab (the scene of tests/qml/test_qml_full_log.py), on the phone and
  off it: no row «Synchronize labels» anywhere in the tab, while its neighbour in the group is found (the control of
  the search); the rows of the Advanced section are those of the base 354780333 (its SettingsTab.qml, read there by
  hand) without it.
- TestTheResolver (BR-249 and its F2): the app's resolver of the «Send» field (QEPIResolver), real, over a real
  wallet with real Contacts; the network of LNURL and every way to DNS replaced and counted, also while the loop runs
  on after the resolution has ended (tests/privacy_send_helpers.py). On Android `pay@coffee.example` goes to its
  LNURL-pay server only and a bare domain asks nobody; a server that answers the first request with an error gives
  the «Error» dialog its reason (the text components_m3/PaymentFlow.qml, PIResolver.onResolveError, shows). Off
  Android (the desktop's way, the control of the DNS counter) the OpenAlias query goes out, and an error of the first
  step stays «Could not resolve address».
Expected values: literals by hand (the URLs of the label server's API, of LUD-16 and of the OA standard; the rows
of the tab; the sentences of tests/test_lnurl_error.py).
"""
import asyncio
import contextlib
import json
import os
import re
from types import SimpleNamespace
from unittest import mock

import aiohttp
from dns.rdatatype import TXT
from PyQt6.QtCore import QObject, QLocale

import electrum.plugins.labels.labels as labels_core
from electrum.logging import get_logger
from electrum.plugin import Plugins, run_hook
from electrum.simple_config import SimpleConfig
from electrum.gui import qml as qml_gui
from electrum.gui.qml import qeapp
from electrum.gui.qml.qepiresolver import QEPIResolver
from electrum.gui.qml.qewallet import QEWallet
from electrum.payment_identifier import PaymentIdentifierState, PaymentIdentifierType

from .. import ElectrumTestCase
from ..privacy_send_helpers import Dns, NetHttp, HttpStatus, run_what_was_started
from ..test_lnurl_error import (PAY_REQUEST, FIRST_STEP_URL, PAY_ERROR, RECORDED_SHOWN, NO_REASON)
from .qt_util import create_qcoreapplication, delete_qobject
from .test_qml_full_log import _Scenes

ANDROID = {'ANDROID_DATA': '/data'}  # what electrum.platform.is_android() reads
LABEL_ROW = 'Synchronize labels'
# the label server's API as the plugin calls it (labels.py): the labels since a nonce (a new wallet: since 0) for the
# wallet's id (a sha256 in hex, written here as <id>), and a new label
PULL = ('get', 'https://labels.electrum.org/labels/since/0/for/<id>')
PUSH = ('post', 'https://labels.electrum.org/label')
NOT_RESOLVED = 'Could not resolve address'


@contextlib.contextmanager
def _android(on: bool):
    """the environment of the phone (on) or of a computer (off); restored after"""
    with mock.patch.dict(os.environ, ANDROID if on else {}):
        if not on:
            os.environ.pop('ANDROID_DATA', None)
        yield


class _LabelServer:
    """the session of the labels plugin replaced (labels.make_aiohttp_session): every request recorded (the wallet's
    id cut out of the URL), the answers the server gives a wallet it knows nothing of; and any other aiohttp request
    (aiohttp.ClientSession._request) counted and refused"""

    def __init__(self):
        self.calls = []
        self.other = []

    def __enter__(self):
        server = self

        class Reply:
            def __init__(self, data):
                self.data = data

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def json(self):
                return self.data

            @property
            def content(self):  # the labels plugin reads the body with read_http_body (upstream #11396)
                body = json.dumps(self.data).encode('utf-8')

                class Content:
                    async def iter_any(self):
                        yield body
                return Content()

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            def get(self, url, **kwargs):
                server.calls.append(('get', re.sub(r'/[0-9a-f]{64}$', '/<id>', url)))
                return Reply({'labels': [], 'nonce': 0})

            def post(self, url, **kwargs):
                server.calls.append(('post', url))
                return Reply({})

        async def any_request(session, method, url, *args, **kwargs):
            server.other.append((method, str(url)))
            raise aiohttp.ClientConnectionError('no network in a cell')
        self._patches = [mock.patch.object(labels_core, 'make_aiohttp_session', new=lambda *a, **kw: Session()),
                         mock.patch.object(aiohttp.ClientSession, '_request', new=any_request)]
        for p in self._patches:
            p.__enter__()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.__exit__(*exc)
        return False


class _App(QObject):
    """what ElectrumGui.__init__ and the labels plugin's init_qml use of ElectrumQmlApplication: installTranslator,
    appController.crash, daemon.daemon._wallets (the wallets open: none at the start, as in the app)"""

    def __init__(self):
        super().__init__()
        self.appController = SimpleNamespace(crash=lambda *args: None)
        self.daemon = SimpleNamespace(daemon=SimpleNamespace(_wallets={}))

    def installTranslator(self, translator):
        pass


class _Labels(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    def setUp(self):
        super().setUp()
        self._made = []

    async def asyncTearDown(self):
        # (here: the thread of Plugins tells the asyncio loop that it stopped, and the loop is gone after tearDown)
        for plugins in self._made:
            for p in list(plugins.plugins.values()):
                p.close()  # out of every hook: no later cell runs this plugin
            plugins.stop()
            await asyncio.get_running_loop().run_in_executor(None, plugins.stopped_event.wait)
        await super().asyncTearDown()

    def plugins(self) -> Plugins:
        """the Plugins of the QML GUI over the data directory, as daemon.run_gui makes them (a new SimpleConfig, read
        from the disk)"""
        plugins = Plugins(SimpleConfig({'electrum_path': self.electrum_path}), gui_name='qml')
        self._made.append(plugins)
        return plugins

    def on_disk(self) -> dict:
        """the user's config file as it is on the disk"""
        path = os.path.join(SimpleConfig({'electrum_path': self.electrum_path}).path, 'config')
        if not os.path.exists(path):
            return {}
        with open(path, encoding='utf-8') as f:
            return json.load(f)

    def app(self) -> _App:
        app = _App()
        self.addCleanup(delete_qobject, app)
        return app

    def wallet(self):
        return self.create_mock_lnwallet(name='me').wallet

    @staticmethod
    async def settle():
        """the coroutines the hooks handed to the loop (asyncio.run_coroutine_threadsafe) run to their end"""
        for _ in range(50):
            await asyncio.sleep(0)


class TestLabelSyncAtStartup(_Labels):

    def earlier_build_had_it_on(self):
        SimpleConfig({'electrum_path': self.electrum_path}).enable_plugin('labels')
        self.assertEqual({'enabled': True}, self.on_disk()['plugins']['labels'])

    async def start_and_use(self, *, android: bool):
        plugins = self.plugins()
        before = plugins.get('labels')
        apps = []

        def make_app(*args, **kwargs):
            apps.append(self.app())
            return apps[-1]
        saved_locale = QLocale()
        wallet = self.wallet()
        with _LabelServer() as server:
            with _android(android), \
                    mock.patch.object(qml_gui, 'ElectrumQmlApplication', new=make_app), \
                    mock.patch.object(qml_gui, 'ElectrumTranslator', new=lambda: None), \
                    mock.patch.object(qml_gui.Exception_Hook, 'maybe_setup'), \
                    mock.patch.object(qml_gui.ElectrumGui, '_load_main_qml', new=lambda gui: None):
                gui = qml_gui.ElectrumGui(config=plugins.config, daemon=None, plugins=plugins)
                QLocale.setDefault(saved_locale)  # (ElectrumGui sets en_GB for the whole process)
                await self.settle()
                run_hook('load_wallet', wallet)  # the wallet is open (QEDaemon.loadWallet)
                await self.settle()
                self.assertTrue(wallet.set_label(wallet.get_receiving_addresses()[0], 'coffee'))
                await self.settle()
        self.assertEqual(1, len(apps))
        self.assertIs(apps[0], gui.app)
        return plugins, before, apps[0], server

    async def test_on_android_it_is_off_and_nothing_is_sent(self):
        self.earlier_build_had_it_on()
        plugins, before, app, server = await self.start_and_use(android=True)
        self.assertIsNotNone(before)  # the earlier build's state: the plugin is loaded when the GUI starts
        self.assertEqual((None, False, None, None), (plugins.get('labels'), plugins.config.is_plugin_enabled('labels'),
                                                     before._app, before.so))  # init_qml never reached it
        self.assertEqual({'enabled': False}, self.on_disk()['plugins']['labels'])
        self.assertEqual(([], []), (server.calls, server.other))

    async def test_off_android_the_same_steps_reach_the_server(self):
        self.earlier_build_had_it_on()
        plugins, before, app, server = await self.start_and_use(android=False)
        self.assertEqual((before, True, app), (plugins.get('labels'), plugins.config.is_plugin_enabled('labels'),
                                               before._app))
        self.assertEqual({'enabled': True}, self.on_disk()['plugins']['labels'])
        self.assertEqual(([PULL, PUSH], []), (server.calls, server.other))

    async def test_a_config_that_never_had_it_is_not_written(self):
        plugins, before, app, server = await self.start_and_use(android=True)
        self.assertEqual((None, None, None), (before, plugins.get('labels'), self.on_disk().get('plugins')))
        self.assertEqual(([], []), (server.calls, server.other))


class TestTheSwitchSlot(_Labels):

    async def switch_on(self, *, android: bool):
        plugins = self.plugins()
        app = self.app()
        app.daemon.daemon._wallets = {'me': self.wallet()}  # a wallet is open
        controller = SimpleNamespace(_plugins=plugins, _app=app, logger=get_logger('test_qml_privacy_send'))
        with _LabelServer() as server:
            with _android(android):
                qeapp.QEAppController.setPluginEnabled(controller, 'labels', True)  # the old switch, on
            await self.settle()
        return plugins, app, server

    async def test_on_android_it_is_refused(self):
        plugins, app, server = await self.switch_on(android=True)
        self.assertEqual((None, None, [], []), (plugins.get('labels'), self.on_disk().get('plugins'), server.calls,
                                                server.other))

    async def test_off_android_as_before(self):
        plugins, app, server = await self.switch_on(android=False)
        self.assertEqual((app, {'enabled': True}, [PULL], []),
                         (plugins.get('labels')._app, self.on_disk()['plugins']['labels'], server.calls, server.other))


# the rows of the Advanced section of the base 354780333 (its SettingsTab.qml, read there by hand), in their order,
# without «Synchronize labels»: shown or not (the log rows depend on the phone and on the log file switch)
ADVANCED_ROWS = ['Nostr Cosigner', 'Enable debug logs (for developers)',
                 'Write a log file, to send it to the developers if something goes wrong', 'Share log file',
                 'Share full log file']


class TestTheSettingsTab(_Scenes):

    def test_no_label_sync_row_on_the_phone_or_off_it(self):
        for android in (True, False):
            with self.subTest(android=android):
                found, advanced = self.play([['q', ['rows', json.dumps([LABEL_ROW, 'Nostr Cosigner'])]],
                                             ['q', ['sectionRows', 'Advanced']]], logs=False, android=android)
                self.assertEqual([(LABEL_ROW, None), ('Nostr Cosigner', True)],
                                 [(r['headline'], r['visible']) for r in found])
                self.assertEqual(ADVANCED_ROWS, [r['headline'] for r in advanced])


class TestTheResolver(_Labels):

    async def resolve(self, text, net, *, android: bool):
        """the «Send» field given `text`: what the resolver signalled, the DNS queries and the LNURL requests"""
        qw = QEWallet(self.wallet())
        self.addCleanup(delete_qobject, qw)
        self.addCleanup(qw.unregister_callbacks)
        resolver = QEPIResolver()
        self.addCleanup(delete_qobject, resolver)
        resolver.wallet = qw
        errors, invoices = [], []
        resolver.resolveError.connect(lambda code, message: errors.append((code, message)))
        resolver.invoiceResolved.connect(lambda pi: invoices.append((pi.type, pi.state, pi.lnurl)))
        with _android(android), Dns() as dns_, net:
            resolver.recipient = text
            for _ in range(200):
                if not resolver.busy:
                    break
                await asyncio.sleep(0)
            await run_what_was_started()  # a lookup started and not awaited is counted too
        self.assertFalse(resolver.busy)  # the resolution has ended
        return errors, invoices, dns_.calls, net.calls

    async def test_on_android_a_lightning_address_goes_to_its_lnurl_server_only(self):
        self.assertEqual(([], [(PaymentIdentifierType.LNADDR, PaymentIdentifierState.LNURLP_FINALIZE, FIRST_STEP_URL)],
                          [], [('get', FIRST_STEP_URL, None)]),
                         await self.resolve('pay@coffee.example', NetHttp(PAY_REQUEST), android=True))

    async def test_on_android_a_bare_domain_asks_nobody(self):
        self.assertEqual(([('resolve', NOT_RESOLVED)], [], [], []),
                         await self.resolve('coffee.example', NetHttp(PAY_REQUEST), android=True))

    async def test_on_android_the_servers_error_reaches_the_dialog(self):
        for net, text in ((NetHttp({'status': 'ERROR', 'reason': "Couldn't create invoice."}),
                           PAY_ERROR + '\n' + RECORDED_SHOWN),
                          (NetHttp({'status': 'error'}), NO_REASON),
                          (HttpStatus(404, 'Not Found'), PAY_ERROR + "\n'HTTP 404'"),
                          (NetHttp({'tag': 'withdrawRequest'}), NOT_RESOLVED)):
            with self.subTest(text=text):
                self.assertEqual(([('resolve', text)], [], [], [('get', FIRST_STEP_URL, None)]),
                                 await self.resolve('pay@coffee.example', net, android=True))

    async def test_off_android_the_openalias_query_goes_out_as_in_electrum(self):
        self.assertEqual(([], [(PaymentIdentifierType.LNADDR, PaymentIdentifierState.LNURLP_FINALIZE, FIRST_STEP_URL)],
                          [('dnssec.query', 'pay.coffee.example', TXT)], [('get', FIRST_STEP_URL, None)]),
                         await self.resolve('pay@coffee.example', NetHttp(PAY_REQUEST), android=False))
        self.assertEqual(([('resolve', NOT_RESOLVED)], [], [('dnssec.query', 'pay.coffee.example', TXT)],
                          [('get', FIRST_STEP_URL, None)]),
                         await self.resolve('pay@coffee.example',
                                            NetHttp({'status': 'ERROR', 'reason': "Couldn't create invoice."}),
                                            android=False))
