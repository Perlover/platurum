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
- TestTheFieldInFocus (review F1): a recipient, an amount, a label or a message typed on «Send» and the pages of an
  invoice, a Lightning address and an offer, the keyboard open, two windows, 100 % and 150 %: the notice covers 0 dp of the
  field and nothing of «Next» / «Pay...», which takes its first tap; while the finger rests on it the notice does not move.
  A notice already shown follows the keyboard, the focus, a scroll and a row that changes its height, and stops looking
  when it hides or the keyboard closes. A notice that comes while a finger rests keeps off the field too; one of three
  lines keeps off «Pay...»; the line of the amount's badge is kept free with the field.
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

# every page of the app: where the notice's bottom edge stands at 360 x 640 and 100 % text (y from the window's top, typed by
# hand) on a page that keeps buttons at its bottom in the state it is opened in here; None: a page without them
BOTTOM = {
    'AddressDetailsPage': 432, 'AddressesPage': 496, 'BalanceDetailsPage': 432, 'ChannelDetailsPage': 496,
    'InvoicePage': 440, 'LnurlPayPage': 392, 'OfferPayPage': 392, 'ReceivePage': 496, 'SendPage': 504,
    'TxDetailsPage': 432, 'WalletDetailsPage': 496, 'Wallets': 504, 'WalletMainView': 504,
    'AboutPage': None, 'AddressHistoryPage': None, 'ChannelBackupPage': None, 'ChannelBackupRestorePage': None,
    'InvoicesPage': None, 'LightningPaymentPage': None, 'NetworkPage': None, 'RequestsPage': None,
    'SettingsPage': None,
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
from electrum.gui.qml.qewallet import QEWallet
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
               'maxSendable': 1000000000, 'commentAllowed': 50, 'metadata': '[["text/plain","coffee"]]'}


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
    if args['what'] in ('typing', 'moves', 'finger'):
        return {'typing': typing, 'moves': moves, 'finger': finger}[args['what']](wallet, on_loop)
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


def keyboard(open_):
    zone = window.property('keyboardFreeZone')
    zone.setProperty('screenHeight', float(args['height']))
    zone.setProperty('keyboardTop', float(args['keyboard']) if open_ else 0.0)
    pump(0.6)


def fields():
    return [i for i in items(page()) if i.isVisible() and i.isEnabled() and i.property('cursorRectangle') is not None
            and i.property('inputMethodHints') is not None and i.property('readOnly') is not True]


def close_dialogs():
    js("""(function() { while (app.activeDialogs.length) app.activeDialogs[app.activeDialogs.length - 1].close() })()""")
    pump(0.6)


def payments(wallet, on_loop):
    """the pages with a field and a main button: how each is opened, the button's text, a value for its first field"""
    QEWallet.lightning_can_send_msat = lambda self: 10 ** 9
    address = wallet.get_receiving_addresses()[0]
    on_loop(lambda: receive_incoming_tx(wallet, '21', [(address, 100_000)]))
    pump(30, shown)
    hide()
    flow = 'app.stack.get(0).paymentFlow.'
    offer = BOLT12Offer(offer_description='coffee', offer_chains=[constants.net.rev_genesis_bytes()],
                        offer_issuer_id=bytes.fromhex('0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798'))
    return [('SendPage', flow + 'openSendDialog()', 'Next', address),
            ('InvoicePage', flow + "dispatch('bitcoin:%s')" % address, 'Pay...', '1000'),
            ('LnurlPayPage', flow + "dispatch('%s')" % encode_lnurl('https://coffee.example/l'), 'Pay...', '1000'),
            ('OfferPayPage', flow + "dispatch('%s')" % offer.encode(as_bech32=True), 'Pay...', '1000')]


def opened(how, wanted):
    js(how)
    pump(30, lambda: name() == wanted)
    still()


def geometry(field, main):
    return dict(field=rect(field), notice=rect(notice), main=rect(main), frame=rect(page()), shown=shown(),
                focus=field.hasActiveFocus())


def typing(wallet, on_loop):
    """each field of each page typed into with the keyboard open, a notice arriving; then one tap on the main button"""
    out = {}
    for wanted, how, text, value in payments(wallet, on_loop):
        if args.get('only', wanted) != wanted:
            continue
        opened(how, wanted)
        main = button(text)
        fields()[0].forceActiveFocus()
        keyboard(True)
        fields()[0].setProperty('text', value)
        pump(0.5)
        seen = []
        for field in fields():
            field.forceActiveFocus()
            pump(0.6)
            tell(args['message'])
            seen.append(geometry(field, main))
            hide()
        first = fields()[0]
        first.forceActiveFocus()
        pump(0.6)
        tell(args['message'])
        clicks = []
        main.clicked.connect(lambda: clicks.append(1))
        at, was, button_was = middle(main), rect(notice), rect(main)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        pump(0.5)   # the finger rests: the field has lost the focus, the zone holds
        held = [window.property('keyboardFreeZone').property('held'), first.hasActiveFocus(), rect(notice) == was,
                rect(main) == button_was]
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        pump(0.5)
        out[wanted] = dict(fields=seen, held=held, clicks=len(clicks))
        close_dialogs()
        keyboard(False)
        hide()
        home()
    return out


def moves(wallet, on_loop):
    """one notice on the page of a Lightning address while everything under it moves"""
    looks = [i for i in notice.parentItem().children() if i.metaObject().className() == 'QQuickFrameAnimation']
    assert len(looks) == 1, looks
    looking = lambda: looks[0].property('running')
    wanted, how, text, value = payments(wallet, on_loop)[2]
    opened(how, wanted)
    main, (amount, message) = button(text), fields()
    scrolled = [i for i in items(page()) if i.property('contentY') is not None and i.property('flicking') is not None][0]
    out = {'looking': [looking()]}
    tell(args['message'])
    out['rest'] = rect(notice)[3]
    out['looking'].append(looking())        # shown, no keyboard
    amount.forceActiveFocus()
    keyboard(True)
    still()
    out['opens'] = geometry(amount, main)
    out['looking'].append(looking())        # shown, the keyboard open
    tell(args['message'])                   # (each step has its own 5 s; nothing tells the notice of the step)
    message.forceActiveFocus()
    pump(1)
    out['focus'] = geometry(message, main)
    for step, by in (('scroll up', 50.0), ('scroll back', -50.0)):
        tell(args['message'])
        scrolled.setProperty('contentY', scrolled.property('contentY') + by)
        pump(0.6)
        out[step] = geometry(message, main)
    tell(args['message'])
    [i for i in items(page()) if i.objectName() == 'paySlot'][0].setProperty('visible', False)
    pump(0.6)
    out['row'] = geometry(message, main)
    tell(args['message'])
    keyboard(False)
    still()
    out['closes'] = shown()
    out['looking'].append(looking())        # shown, the keyboard closed
    keyboard(True)
    tell(args['message'])
    hide()
    out['looking'].append(looking())        # hidden, the keyboard open
    return out


def finger(wallet, on_loop):
    """a notice that comes while a finger rests: beside the fields, then on the main button; one with the badge's line"""
    out = {}
    wanted, how, text, value = payments(wallet, on_loop)[2]
    opened(how, wanted)
    main, amount = button(text), fields()[0]
    amount.forceActiveFocus()
    keyboard(True)
    amount.setProperty('text', value)
    pump(0.5)
    clicks = []
    main.clicked.connect(lambda: clicks.append(1))
    for where, at in (('content', QPoint(5, middle(amount).y())), ('button', middle(main))):
        amount.forceActiveFocus()
        pump(0.5)
        QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        pump(0.2)
        app.appController.userNotify.emit('wallet_1', args['message'])
        pump(0.6)
        came = geometry(amount, main)
        pump(0.6)
        out[where] = dict(came, held=window.property('keyboardFreeZone').property('held'),
                          still=rect(notice) == came['notice'])
        QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        pump(0.5)
        out[where]['clicks'] = len(clicks)
        close_dialogs()
        hide()
    # bitcoins typed into the amount: the line of the badge («= 12 345 sat») comes under the field. The field ends above the
    # notice's place over the row (196..276), so only that line is in its way
    # (on a page opened anew: the press above has paid from the other one)
    keyboard(False)
    home()
    opened(how, wanted)
    main, amount = button(text), fields()[0]
    amount.forceActiveFocus()
    keyboard(True)
    scrolled = [i for i in items(page()) if i.property('contentY') is not None and i.property('flicking') is not None][0]
    amount.setProperty('text', '0.00012345')
    pump(0.8)
    line = [i for i in items(page()) if i.property('badgeRowShown')][0].property('badgeRow')
    scrolled.setProperty('contentY', scrolled.property('contentY') + rect(amount)[3] - 194)
    pump(0.3)
    tell(args['message'])
    out['badge'] = dict(geometry(amount, main), line=rect(line))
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
                self.assertEqual(BOTTOM[name] is not None, bool(r['buttons']), r['buttons'])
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
        self.assertEqual({k: v for k, v in BOTTOM.items() if v is not None},
                         {k: v['notice'][3] for k, v in seen.items() if BOTTOM[k] is not None})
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


def covered(r) -> float:
    """how many dp of the field (of its part on the page) are under the notice"""
    top, bottom = max(r['field'][1], r['frame'][1]), min(r['field'][3], r['frame'][3])
    return max(0, min(bottom, r['notice'][3]) - max(top, r['notice'][1]))


class TestTheFieldInFocus(unittest.TestCase):
    """review F1: with the keyboard open the notice covers neither the field being typed into nor the main button"""
    SIZES = [(640, 400, 100), (640, 400, 150), (800, 500, 100), (800, 500, 150)]   # the window, the keyboard's top, the text
    # the one page where a notice of two lines (80 dp) has no place: 76 dp above the field, 48 between it and «Pay...», 76
    # below: the lowest 4 dp of «Pay...» are under it
    NO_PLACE = {(640, 150, 'InvoicePage'): 4}

    def test_every_field_of_the_payments_pages(self):
        for height, top, scale in self.SIZES:
            seen = play('typing', height=height, keyboard=top, scale=scale)
            self.assertEqual({'SendPage': 1, 'InvoicePage': 2, 'LnurlPayPage': 2, 'OfferPayPage': 2},
                             {page: len(r['fields']) for page, r in seen.items()})
            for page, r in seen.items():
                for i, g in enumerate(r['fields']):
                    with self.subTest(height=height, scale=scale, page=page, field=i):
                        self.assertEqual((True, True, 0), (g['shown'], g['focus'], covered(g)), g)
                        self.assertEqual(self.NO_PLACE.get((height, scale, page), 0),
                                         max(0, min(g['notice'][3], g['main'][3]) - max(g['notice'][1], g['main'][1])), g)
                        self.assertGreaterEqual(g['notice'][1], g['frame'][1] + GAP)
                        self.assertLessEqual(g['notice'][3], top)
                with self.subTest(height=height, scale=scale, page=page):
                    # a finger rests on the button: held, the field without the focus, the notice and the button still
                    self.assertEqual(([True, False, True, True], 1), (r['held'], r['clicks']))

    def test_a_long_message_leaves_the_field_free_too(self):
        # higher than any place on the page: it may cover the buttons and reach behind the keyboard, never the field
        for page, r in play('typing', height=640, keyboard=400, scale=150, message=TestEveryPage.LONG).items():
            for i, g in enumerate(r['fields']):
                with self.subTest(page=page, field=i):
                    self.assertEqual((True, True, 0), (g['shown'], g['focus'], covered(g)), g)

    def test_a_notice_of_three_lines_keeps_off_the_button(self):
        # 108 dp on the invoice page: 118 above the field, so its gaps shrink to 5; at the bottom it would lie on «Pay...»
        r = play('typing', height=800, keyboard=500, scale=150, only='InvoicePage',
                 message='New transaction:\nreceived\n100 000 sat')['InvoicePage']
        g = r['fields'][0]
        self.assertEqual((108, 0), (g['notice'][3] - g['notice'][1], covered(g)), g)
        self.assertEqual((g['frame'][1] + 5, g['field'][1] - 5), (g['notice'][1], g['notice'][3]), g)
        self.assertEqual(1, r['clicks'])

    def test_a_notice_that_comes_under_a_resting_finger_and_the_badge(self):
        r = play('finger', height=800, keyboard=500, scale=150)
        g = r['content']   # the finger beside the field: the focus stays in it, and the notice comes off the field
        self.assertEqual((True, True, True, 0), (g['held'], g['shown'], g['focus'], covered(g)), g)
        self.assertEqual((True, 0), (g['still'], g['clicks']))
        g = r['button']    # the finger on «Pay...» took the focus: no field is typed into, the notice comes above the row
        self.assertEqual((True, True, False), (g['held'], g['shown'], g['focus']), g)
        self.assertLessEqual(g['notice'][3], g['main'][1] - GAP)
        self.assertEqual((True, 1), (g['still'], g['clicks']))
        g = r['badge']     # the line of the amount's badge belongs to the field: the notice stands between it and «Pay...»
        self.assertEqual((194, True), (g['field'][3], 196 < g['line'][3] <= g['notice'][1]), g)
        self.assertEqual((True, True, g['main'][1] - GAP), (g['shown'], g['focus'], g['notice'][3]), g)

    def test_what_moves_under_a_notice_is_followed(self):
        r = play('moves', height=800, keyboard=500)
        for step in ('opens', 'focus', 'scroll up', 'scroll back', 'row'):
            with self.subTest(step=step):
                g = r[step]
                self.assertEqual((True, True, 0), (g['shown'], g['focus'], covered(g)), g)
                # 8 dp above the field; the field scrolled up leaves room above the row again (the row begins at 308)
                self.assertEqual((308 if step == 'scroll up' else g['field'][1]) - GAP, g['notice'][3], g)
        self.assertEqual([-50, 50], [r[b]['field'][1] - r[a]['field'][1]
                                     for a, b in (('focus', 'scroll up'), ('scroll up', 'scroll back'))])
        # it looks at every frame only while it is shown over an open keyboard
        self.assertEqual([False, False, True, False, False], r['looking'])
        self.assertTrue(r['closes'])


if __name__ == '__main__':
    unittest.main()
