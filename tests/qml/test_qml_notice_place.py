"""Platurum, track notice-place (BR-715): the notice of the window (NotificationPopup: «New transaction: …») stands above what
the page on top keeps at its bottom, so a page's buttons take their first tap while it is shown.

Behaviour: the REAL app in a process of its own — the real Daemon, ElectrumGui, main.qml, NotificationPopup and every page
of the stack over a real regtest wallet with Lightning (offscreen Qt, no network). Stand-ins: the start of the network (a
recorder), the height of Android's bars (24 and 48 dp), the answer of the LNURL server, and the on-screen keyboard (the
zone's `keyboardTop`, as test_qml_keyboard_tap.py makes it), one Lightning payment in the wallet's history, a
channel's backup whose funding is seen, and an open channel for the page of an offer.

- TestEveryPage: every page is opened the way the app opens it and a notice is shown: at 360 x 640 and 100 % text, and with
  three lines at 150 %. No button that stays at the bottom of the page (outside its scrolling part) is under the notice,
  the notice is inside the page; on a page without such buttons it stands where it stood before the track (8 dp above the
  system navigation bar), on the wallet root 8 dp above the bottom navigation. In a window too low for both, the notice
  stays whole under the top bar. The page of a channel's backup with the card of the deadline (made visible by the cell).
  test_no_page_is_left_out: the list of pages here is the list of files that are pages (linter: it reads the QML files as
  text). A page added later is red here until it has a row, and its row is red when its buttons are under the notice.
- TestTheTap: a real incoming transaction reaches the real TxNotifier while «Send» holds an address: the notice is there,
  one tap on «Next» opens the next page, the notice stays; the same with the keyboard open: one tap, the button not moved.
  A tap on the notice hides it and presses nothing.
Expected values: written by hand from the brief (8 dp, the bars, the pages, the texts).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# every page of the app: does it keep buttons at its bottom in the state it is opened in here?
BOTTOM = {
    'AddressDetailsPage': True, 'AddressesPage': True, 'BalanceDetailsPage': True, 'ChannelDetailsPage': True,
    'InvoicePage': True, 'LnurlPayPage': True, 'OfferPayPage': True, 'ReceivePage': True, 'SendPage': True,
    'TxDetailsPage': True, 'WalletDetailsPage': True, 'Wallets': True, 'WalletMainView': True,
    'AboutPage': False, 'AddressHistoryPage': False, 'ChannelBackupPage': False, 'ChannelBackupRestorePage': False,
    'InvoicesPage': False, 'LightningPaymentPage': False, 'NetworkPage': False, 'RequestsPage': False,
    'SettingsPage': False,
}
GAP = 8          # dp between the notice and what is under it
NAVIGATION = 48  # dp: Android's navigation bar

_DRIVER = r'''
import asyncio, importlib.machinery, importlib.util, json, os, sys, time, traceback
root, folder, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, root)
sys.argv = ['run_electrum']
loader = importlib.machinery.SourceFileLoader('platurum_run_electrum_under_test', os.path.join(root, 'run_electrum'))
run_electrum = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(run_electrum)
from PyQt6.QtCore import QEventLoop, QPoint, QRectF, Qt
from PyQt6.QtQml import QQmlExpression
from PyQt6.QtTest import QTest
from electrum import constants, util
from electrum.bolt12 import BOLT12Offer
from electrum.daemon import Daemon
from electrum.lnurl import encode_lnurl
from electrum.lnchannel import ChannelState
from electrum.lnutil import ImportedChannelBackupStorage, ChannelType
from electrum.network import Network
from electrum.plugin import Plugins
from electrum.simple_config import SimpleConfig
from electrum.wallet import restore_wallet_from_text
from electrum.gui.qml import ElectrumGui, qeapp
from electrum.gui.qml.qeinvoice import QEInvoiceParser
from tests.qml.qt_util import receive_incoming_tx

constants.BitcoinRegtest.set_as_network()
config = run_electrum.read_config({
    'verbosity': '', 'cmd': 'gui', SimpleConfig.GUI_NAME.key(): 'qml', 'electrum_path': folder, 'regtest': True})
config.TERMS_OF_USE_ACCEPTED = 10 ** 6
config.NETWORK_AUTO_CONNECT = True
config.GUI_QML_M3_THEME = 'light'
config.GUI_QML_M3_TEXT_SCALE = args['scale']
util.create_and_start_event_loop()
path = os.path.join(config.path, 'wallets', 'wallet_1')
os.makedirs(os.path.dirname(path), exist_ok=True)
made = restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=path,
                                config=config, gap_limit=6)['wallet']
if not made.has_lightning():
    made.init_lightning(password=None)
made.save_db()
config.CURRENT_WALLET = path
daemon = Daemon(config, listen_jsonrpc=False, start_network=False)
daemon.start_network = lambda: None
qeapp.QEAppController._getSystemBarHeight = lambda self, bar: {'status': 24, 'navigation': 48}.get(bar, 0)

PAY_REQUEST = {'tag': 'payRequest', 'callback': 'https://pay.cb.example/cb', 'minSendable': 1000,
               'maxSendable': 1000000000, 'metadata': '[["text/plain","coffee"]]'}


async def http(method, url, **kwargs):
    return json.dumps(PAY_REQUEST).encode()

Network.async_send_http_on_proxy = http
QEInvoiceParser._has_open_channel = lambda self: True   # what the page of an offer asks for
gui = ElectrumGui(config=config, daemon=daemon, plugins=Plugins(config, 'qml'))
app = gui.app
window = app.engine.rootObjects()[0]
crashes = []
app.appController.showException.connect(lambda data: crashes.append(str(data)[:1500]))


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if until():
            return True
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.003)
    return until()


def js(code):
    e = QQmlExpression(app.engine.contextForObject(window), window, code)
    value, _undefined = e.evaluate()
    if e.hasError():
        raise Exception(code + ': ' + e.error().toString())
    return value.toVariant() if hasattr(value, 'toVariant') else value


def items(item):
    yield item
    for child in item.childItems():
        yield from items(child)


def rect(item):
    r = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
    return [round(x, 1) for x in (r.x(), r.y(), r.x() + r.width(), r.y() + r.height())]


def page():
    return window.property('stack').property('currentItem')


def name():
    return page().metaObject().className().split('_QML')[0] if page() is not None else ''


def scrolls(item, top):
    while item is not None and item is not top:
        if item.property('contentY') is not None and item.property('flicking') is not None:
            return True
        item = item.parentItem()
    return False


def buttons():
    """what a person can press at the bottom of the page: every visible button outside its scrolling parts, in the lower
    half; the bottom navigation's tabs are such buttons"""
    top, low = page(), window.height() / 2
    found = []
    for i in items(top):
        if i.isVisible() and i.width() > 0 and i.metaObject().indexOfSignal('clicked()') >= 0 and not scrolls(i, top):
            r = rect(i)
            if (r[1] + r[3]) / 2 > low:
                found.append([str(i.property('text') or i.metaObject().className().split('_QML')[0]), r])
    return found


def button(text):
    found = [i for i in items(page()) if i.isVisible() and i.property('text') == text
             and i.metaObject().indexOfSignal('clicked()') >= 0]
    return found[0] if len(found) == 1 else None


touch = [i for i in items(window.contentItem()) if i.objectName() == 'snackbarTouch']
assert len(touch) == 1, touch
notice = touch[0].parentItem()


def shown():
    return notice.isVisible() and touch[0].isEnabled()


def texts():
    return [i.property('text') for i in items(notice) if i.isVisible() and i.property('text')]


def still():
    """the stack and the notice are where they stay"""
    pump(20, lambda: not js('app.stack.busy'))
    last = [None]

    def same():
        pump(0.25)
        now, before = rect(notice) if notice.isVisible() else None, last[0]
        last[0] = now
        return now == before
    pump(20, same)


def tell(message):
    app.appController.userNotify.emit('wallet_1', message)
    pump(20, shown)
    still()


def hide():
    if notice.isVisible():
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(notice))
        pump(20, lambda: not notice.isVisible())


def middle(item):
    r = rect(item)
    return QPoint(round((r[0] + r[2]) / 2), round((r[1] + r[3]) / 2))


def home():
    js('app.stack.pop(null, 0)')
    pump(20, lambda: name() == 'WalletMainView')
    still()


def run():
    window.setProperty('width', args['width'])
    window.setProperty('height', args['height'])
    pump(60, lambda: name() == 'WalletMainView' and not js('app.stack.busy'))
    assert name() == 'WalletMainView', name()
    pump(1.5)
    js("""(function() { while (app.activeDialogs.length) app.activeDialogs[app.activeDialogs.length - 1].close() })()""")
    pump(1)
    qw = app.daemon.currentWallet
    wallet = qw.wallet
    loop = util.get_asyncio_loop()

    def on_loop(f):
        async def coro():
            return f()
        return asyncio.run_coroutine_threadsafe(coro(), loop).result(30)

    def synced():
        wallet.adb.is_up_to_date = lambda: True
        util.trigger_callback('adb_set_up_to_date', wallet.adb)
    on_loop(synced)
    pump(30, wallet.is_up_to_date)
    assert wallet.is_up_to_date()
    if args['what'] == 'tap':
        return tap(wallet, on_loop)
    address = wallet.get_receiving_addresses()[0]
    txid = on_loop(lambda: receive_incoming_tx(wallet, '21', [(address, 100_000)]))
    pump(30, shown)   # its own notice: the queue of the app is empty after it
    hide()
    request = wallet.create_request(1000, 'coffee', 3600, None)
    channel = backup(wallet)
    paid = util.LightningHistoryItem(payment_hash='ab' * 32, preimage='cd' * 32, amount_msat=-1_000_000, fee_msat=1000,
                                     type='payment', group_id=None, timestamp=1_700_000_000, label='coffee', direction=0)
    wallet.lnworker.get_lightning_history = lambda: {paid.payment_hash: paid}
    offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()],
                        offer_issuer_id=bytes.fromhex('02' + '79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798'))
    flow = 'app.stack.get(0).paymentFlow.'
    push = lambda route, props='{}': 'app.pushPage(app.routes.%s, %s)' % (route, props)
    history = """(function() { app.pushPage(app.routes.addressDetails, {address: '%s'})
                               app.stack.currentItem.showHistory() })()""" % address
    pages = [
        ('WalletMainView', None),
        ('SendPage', flow + 'openSendDialog()'),
        ('InvoicePage', flow + "dispatch('bitcoin:%s?amount=0.0001')" % address),
        ('LnurlPayPage', flow + "dispatch('%s')" % encode_lnurl('https://coffee.example/l')),
        ('OfferPayPage', flow + "dispatch('%s')" % offer.encode(as_bech32=True)),
        ('ReceivePage', flow + "openRequest('%s')" % request),
        ('TxDetailsPage', push('txDetails', "{txid: '%s', openedByPayment: true}" % txid)),
        ('ChannelDetailsPage', push('channelDetails', "{channelid: '%s'}" % channel)),
        ('AddressDetailsPage', push('addressDetails', "{address: '%s'}" % address)),
        ('AddressesPage', push('addresses')),
        ('BalanceDetailsPage', push('balanceDetails')),
        ('WalletDetailsPage', push('walletDetails')),
        ('Wallets', push('wallets')),
        ('AboutPage', push('about')),
        ('AddressHistoryPage', history),
        ('ChannelBackupPage', push('channelBackup')),
        ('ChannelBackupRestorePage', push('channelBackupRestore')),
        ('InvoicesPage', push('invoices')),
        ('LightningPaymentPage', push('lightningPaymentDetails', "{key: '%s'}" % ('ab' * 32))),
        ('NetworkPage', push('networkOverview')),
        ('RequestsPage', push('receiveRequests')),
        ('SettingsPage', push('preferences')),
    ]
    out = {}
    for wanted, how in pages:
        if args.get('only', wanted) != wanted:
            continue
        if how:
            js(how)
            pump(30, lambda: name() == wanted)
            still()
        if wanted == 'AddressesPage':   # its row of buttons belongs to a selection
            view = [i for i in items(page()) if i.property('selectMode') is not None]
            select(view[0])
            still()
        for card in args.get('cards', ()):   # shown by hand: their states need a node that does not answer
            [i for i in items(page()) if i.objectName() == card][0].setProperty('visible', True)
            still()
        tell(args['message'])
        out[wanted] = dict(page=name(), frame=rect(page()), notice=rect(notice), shown=shown(), lines=texts(),
                           buttons=buttons(), dialogs=js('app.activeDialogs.length'))
        hide()
        if how:
            home()
    return out


def select(view):
    """a long press on the first row that is an address: the selection begins"""
    rows = [i for i in items(view) if i.isVisible() and i.metaObject().indexOfSignal('pressAndHold()') >= 0 and i.height() > 0]
    at = middle(rows[0])
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(3, lambda: view.property('selectMode'))
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(3, lambda: view.property('selectMode'))


def backup(wallet):
    from electrum.lnworker import ChannelBackupSourcePackage
    pub = bytes.fromhex('0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798')
    storage = ImportedChannelBackupStorage(
        funding_txid='21' * 32, funding_index=0, funding_address=wallet.get_receiving_addresses()[1], is_initiator=True,
        node_id=pub, privkey=b'\x01' * 32, host='198.51.100.1', port=9735, channel_seed=b'\x02' * 32,
        channel_type=ChannelType.OPTION_STATIC_REMOTEKEY | ChannelType.OPTION_ANCHORS, local_delay=144, remote_delay=144,
        remote_payment_pubkey=pub, remote_revocation_pubkey=pub, local_payment_basepoint=b'\x03' * 32,
        multisig_funding_privkey=b'\x04' * 32)
    wallet.lnworker._import_packages([ChannelBackupSourcePackage(records=(storage.to_bytes(),), legacy=True)],
                                     tombstones=frozenset())
    (channel_id, channel), = wallet.lnworker.channel_backups.items()
    channel.set_state(ChannelState.FUNDED)   # its funding is seen: «Close channel» is offered
    return channel_id.hex()


def send_page(address):
    js('app.stack.get(0).paymentFlow.openSendDialog()')
    pump(30, lambda: name() == 'SendPage')
    still()
    field = [i for i in items(page()) if i.property('placeholderText') == 'Recipient'][0]
    field.forceActiveFocus()
    pump(0.2)
    field.setProperty('text', address)
    pump(0.3)
    return field


def tap(wallet, on_loop):
    address = wallet.get_receiving_addresses()[0]
    out = {}
    # 1: the keyboard hidden, a transaction arrives, one tap
    send_page(address)
    on_loop(lambda: receive_incoming_tx(wallet, '21', [(address, 100_000)]))
    pump(30, shown)
    still()
    out['told'] = texts()
    out['before'] = [name(), shown(), rect(notice), rect(button('Next'))]
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(button('Next')))
    out['at_once'] = shown()
    pump(10, lambda: name() == 'InvoicePage')
    out['after'] = [name(), shown(), texts() == out['told']]
    hide()
    home()
    # 2: the keyboard open (its top at 400 dp of the screen), the press held while it closes
    send_page(address)
    zone = window.property('keyboardFreeZone')
    zone.setProperty('screenHeight', float(args['height']))
    zone.setProperty('keyboardTop', 400.0)
    pump(0.6)
    tell('New transaction: received 100 000 sat')
    next_ = button('Next')
    out['keyboard'] = [zone.property('state'), zone.height(), rect(notice), rect(next_)]
    at, was, clicks = middle(next_), rect(next_), []
    next_.clicked.connect(lambda: clicks.append(rect(next_)))
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(0.03)
    zone.setProperty('keyboardTop', 0.0)     # the press took the focus: the keyboard closes under the finger
    pump(0.5)
    out['held'] = [zone.property('held'), rect(next_) == was]
    QTest.mouseMove(window, at + QPoint(1, 0))
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at + QPoint(1, 0))
    pump(10, lambda: name() == 'InvoicePage')
    out['keyboard_tap'] = [len(clicks), clicks == [was], name()]
    pump(1)
    out['keyboard_gone'] = [zone.height(), shown(), rect(notice)[3] <= min(r[1] for _t, r in buttons()) - 8]
    hide()
    home()
    # 3: a tap on the notice itself
    send_page(address)
    tell('New transaction: received 100 000 sat')
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(notice))
    pump(1)
    out['on_the_notice'] = [name(), shown()]
    return out


try:
    result = run()
except Exception:
    result = {'stopped': traceback.format_exc(), 'on': name(), 'dialogs': js('app.activeDialogs.length')}
print('JSON ' + json.dumps({'result': result, 'crashes': crashes}), flush=True)
os._exit(0)
'''


def play(what, *, scale=100, message='New transaction: received 100 000 sat', width=360, height=640, **more):
    folder = tempfile.mkdtemp(prefix='electrum-unittest-base-')
    try:
        args = dict(more, what=what, scale=scale, message=message, width=width, height=height)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, folder, json.dumps(args)], cwd=ROOT,
                              capture_output=True, text=True, timeout=600, env=env)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'the app failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'stopped' in out['result'] or out['crashes']:
        raise AssertionError(json.dumps(out, indent=1)[:4000].replace('\\n', '\n') + proc.stderr[-4000:])
    return out['result']


class TestEveryPage(unittest.TestCase):
    LONG = ('3 new transactions:\nTotal amount sent 1 234 567 sat\nTotal amount received 765 432 sat\n'
            'Total balance change: -469 135 sat')

    def check(self, seen, *, lines):
        self.assertEqual(sorted(BOTTOM), sorted(seen))
        for name, r in seen.items():
            with self.subTest(page=name):
                self.assertEqual((name, True, 0, lines), (r['page'], r['shown'], r['dialogs'], r['lines']))
                left, top, right, bottom = r['notice']
                self.assertEqual((16, 344), (left, right))
                self.assertGreaterEqual(top, r['frame'][1] + GAP)       # under the top bar
                self.assertEqual(BOTTOM[name], bool(r['buttons']), r['buttons'])
                if BOTTOM[name]:
                    # the highest button of the row
                    self.assertLessEqual(bottom, min(rect[1] for _text, rect in r['buttons']) - GAP, r)
                    self.assertGreaterEqual(bottom, r['frame'][1] + 100)
                else:
                    self.assertEqual(640 - NAVIGATION - GAP, bottom)

    def test_one_line(self):
        message = 'New transaction: received 100 000 sat'
        seen = play('pages', message=message)
        print('NOTICE-PLACE ' + json.dumps({k: [v['notice'], v['buttons']] for k, v in seen.items()}))
        self.check(seen, lines=[message])
        # the bottom navigation is 80 dp high (Material 3): the root as before the track
        self.assertEqual(640 - NAVIGATION - 80 - GAP, seen['WalletMainView']['notice'][3])

    def test_a_long_message_at_150_percent(self):
        seen = play('pages', scale=150, message=self.LONG)
        self.check(seen, lines=[self.LONG])

    def test_the_cards_of_a_channels_backup(self):
        # they stand below the page's scrolling part too, with buttons of their own, above «Close channel»
        r = play('pages', height=740, only='ChannelDetailsPage', cards=['channelDetailsDeadline'])['ChannelDetailsPage']
        self.assertEqual(['Close channel', 'Close now', 'Do not close by itself'], sorted(text for text, _rect in r['buttons']))
        self.assertLessEqual(r['notice'][3], min(rect[1] for _text, rect in r['buttons']) - GAP)

    def test_where_both_do_not_fit(self):
        # a window as low as half a screen: the notice stays under the top bar, whole, and covers a part of the buttons
        r = play('pages', scale=150, message=self.LONG, height=400, only='InvoicePage')['InvoicePage']
        height = r['notice'][3] - r['notice'][1]
        self.assertGreater(height + GAP, min(rect[1] for _text, rect in r['buttons']) - r['frame'][1] - GAP)   # they do not fit
        self.assertEqual(r['frame'][1] + GAP, r['notice'][1])
        self.assertLessEqual(r['notice'][3], 400)

    def test_no_page_is_left_out(self):
        """linter: reads the QML files as text — the files whose root is a page"""
        pages = set()
        for file in os.listdir(M3):
            if file.endswith('.qml'):
                with open(os.path.join(M3, file), encoding='utf-8') as f:
                    if re.search(r'^M3Page \{', f.read(), re.M):
                        pages.add(file[:-4])
        self.assertEqual(sorted(BOTTOM), sorted(pages))


class TestTheTap(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.r = play('tap')

    def test_one_tap_on_next(self):
        r = self.r
        self.assertEqual(['New transaction: received 100\u00a0000 sat'], r['told'])
        self.assertEqual(['SendPage', True], r['before'][:2])
        self.assertLessEqual(r['before'][2][3], r['before'][3][1] - GAP)
        self.assertEqual((True, ['InvoicePage', True, True]), (r['at_once'], r['after']))

    def test_one_tap_with_the_keyboard_open(self):
        r = self.r
        self.assertEqual(['visible', 400], r['keyboard'][:2])
        self.assertLessEqual(r['keyboard'][2][3], r['keyboard'][3][1] - GAP)
        self.assertEqual(([True, True], [1, True, 'InvoicePage']), (r['held'], r['keyboard_tap']))
        self.assertEqual([640, True, True], r['keyboard_gone'])

    def test_a_tap_on_the_notice_hides_it_only(self):
        self.assertEqual(['SendPage', False], self.r['on_the_notice'])


if __name__ == '__main__':
    unittest.main()
