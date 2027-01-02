"""Platurum on a computer: the wide window - the navigation, the section and the right pane side by side.

The REAL app in a process of its own (the harness of test_qml_desktop_base: the real Daemon, ElectrumGui and main.qml over a
regtest wallet, offscreen Qt, no network), here with a history of incoming transactions made up in the process. The mouse and
the keys are Qt's own events. Stand-ins: the offer and the LNURL request reach the app by the signal of the parser that
resolves them (no service is asked); isAndroid() is made true for the wide phone.

- TestSizes, TestRest, TestCrossing, TestClosing, TestStarted, TestTwoInvoices, TestMoreLinks, TestPaymentWindow,
  TestSavedInvoices, TestPaidUnderAnotherPage, TestPlaces, TestMenu, TestWallets, TestAPasswordBesideSettings: a computer.
- TestAWideAndroid: the same window where isAndroid() is true: a phone.
- TestWords: every language of the catalog in the navigation; the window in Arabic, dark, with the text at 150 %, and in the
  languages with the widest words: the navigation and the two bars are not cut, no text of the sections and of what rests
  beside them stands outside of its pane. A text shortened with «…» inside a section, as on a phone of that width, is not
  looked for.
- TestTheMapOfPlaces: a linter (it reads the product's files as text): every screen has a place in a wide window.
Stand-ins besides: the core's answer about the state of a payment under way, or made by another device; «the wallet has an
open channel», for an offer; the server that takes a transaction.
Not measured here: a real mouse and keyboard on X11 and Wayland.
Expected values: written by hand, from the design of the window.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from tests.qml import test_qml_desktop_base as base

ROOT = base.ROOT
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

NAMES = ('Wallet', 'Channels', 'History', 'Settings')
# the four words of the navigation as the app shows them in each language (Electrum's catalog and the fork's), written down
# here: Electrum's catalog is a submodule that a tree of the tests does not have
WORDS = {
    'ar_SA': ['المحفظة', 'القنوات', 'السجل', 'إعدادات'],
    'bg_BG': ['Портфейл', 'Канали', 'История', 'Настройки'],
    'cs_CZ': ['Peněženka', 'Kanály', 'Historie', 'Nastavení'],
    'da_DK': ['Tegnebog', 'Kanaler', 'Historik', 'Opsætning'],
    'de_DE': ['Geldbörse', 'Kanäle', 'Transaktionen', 'Einstellungen'],
    'el_GR': ['Πορτοφόλι', 'Κανάλια', 'Ιστορικό', 'Ρυθμίσεις'],
    'eo_UY': ['Monujo', 'Kanaloj', 'Historio', 'Agordoj'],
    'es_ES': ['Cartera', 'Canales', 'Historial', 'Ajustes'],
    'fa_IR': ['کیف پول', 'کانال\u200cها', 'تاریخچه', 'تنظیمات'],
    'fr_FR': ['Portefeuille', 'Canaux', 'Historique', 'Paramètres'],
    'hu_HU': ['Pénztárca', 'Csatornák', 'Előzmények', 'Beállítások'],
    'hy_AM': ['Դրամապանակ', 'Ալիքներ', 'Պատմություն', 'Կարգավորումներ'],
    'id_ID': ['Dompet', 'Saluran', 'Riwayat', 'Pengaturan'],
    'it_IT': ['Portafogli', 'Canali', 'Cronologia', 'Impostazioni'],
    'ja_JP': ['ウォレット', 'チャネル', '履歴', '設定'],
    'ky_KG': ['Капчык', 'Каналдар', 'Тарых', 'Ырастоолор'],
    'lv_LV': ['Maciņš', 'Kanāli', 'Vēsture', 'Iestatījumi'],
    'nb_NO': ['Lommebok', 'Kanaler', 'Historie', 'Innstillinger'],
    'nl_NL': ['Portemonnee', 'Kanalen', 'Geschiedenis', 'Instellingen'],
    'pl_PL': ['Portfel', 'Kanały', 'Historia', 'Ustawienia'],
    'pt_BR': ['Carteira', 'Canais', 'Histórico', 'Configurações'],
    'pt_PT': ['Carteira', 'Canais', 'Histórico', 'Definições'],
    'ro_RO': ['Portofel', 'Canale', 'Istoric', 'Setări'],
    'ru_RU': ['Кошелёк', 'Каналы', 'История', 'Настройки'],
    'sk_SK': ['Peňaženka', 'Kanály', 'História', 'Nastavenia'],
    'sl_SI': ['Denarnica', 'Kanali', 'Zgodovina', 'Nastavitve'],
    'sv_SE': ['Plånbok', 'Kanaler', 'Historik', 'Inställningar'],
    'ta_IN': ['வாலட்', 'சேனல்கள்', 'வரலாறு', 'அமைப்புகள்'],
    'th_TH': ['กระเป๋าเงิน', 'ช่องทาง', 'ประวัติ', 'การตั้งค่า'],
    'tr_TR': ['Cüzdan', 'Kanallar', 'Geçmiş', 'Ayarlar'],
    'uk_UA': ['Гаманець', 'Канали', 'Історія', 'Налаштування'],
    'vi_VN': ['Ví', 'Kênh', 'Lịch sử', 'Cài đặt'],
    'zh_CN': ['钱包', '闪电网络通道', '历史', '设置'],
    'zh_TW': ['錢包', '通道', '歷史', '設定'],
}

_HARNESS, _rest = base._DRIVER.split('\nSCENE = """', 1)
assert _HARNESS.count("args['options']})\n") == 1 and _HARNESS.count('gui = ElectrumGui(') == 1

_LANGUAGE = r'''
if args.get('language'):
    from electrum import i18n
    from tests.i18n_fixtures import TOOL, po_text
    i18n.FORK_LOCALE_DIR = i18n.LOCALE_DIR = os.path.join(folder, 'words')
    po = os.path.join(root, 'contrib', 'platurum', 'locale', 'po', args['language'] + '.po')
    words = os.path.join(folder, 'electrum.po')
    with open(words, 'w', encoding='utf-8') as f:
        f.write(po_text([{'id': k, 'str': v} for k, v in args['words'].items()], lang=args['language']))
    for file, domain in ((po, 'platurum'), (words, 'electrum')):
        TOOL.compile_po(file, os.path.join(i18n.LOCALE_DIR, args['language'], 'LC_MESSAGES', domain + '.mo'))
    config.LOCALIZATION_LANGUAGE = args['language']
    i18n.set_language(args['language'])
if args.get('no wallet'):
    os.remove(path)
    config.CURRENT_WALLET = None
if args.get('android'):
    platform.is_android = lambda: True
    qeapp.systemSdkVersion = 35
gui = ElectrumGui('''

_PARTS = r'''
import asyncio
import faulthandler
import gc
import threading
from PyQt6.QtCore import QPointF
from types import SimpleNamespace
from unittest import mock
if os.environ.get('CELL_DUMP'):
    faulthandler.dump_traceback_later(int(os.environ['CELL_DUMP']))
from electrum.bitcoin import address_to_script
from electrum.invoices import PR_INFLIGHT, PR_ROUTING, PR_UNCONFIRMED
from electrum.segwit_addr import encode_segwit_address
from electrum.util import TxMinedInfo
from electrum.bolt12 import BOLT12Offer
from electrum.gui.qml.qelnurlpay import QELnurlPay
from electrum.gui.qml.qeofferpay import QEOfferPay
from electrum.lnurl import LNURL6Data
from electrum.lnworker import PaymentDirection
from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState, PaymentIdentifierType
from electrum_ecc import ECPrivkey
from electrum.transaction import Transaction
from tests.explain_next_helpers import bolt11
ESC, LEFT, ALT = Qt.Key.Key_Escape, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier
LEFT_BUTTON = Qt.MouseButton.LeftButton
DOUBLE = app.styleHints().mouseDoubleClickInterval() / 1000
FLOW = 'app.stack.get(0).paymentFlow.'


def cls(item):
    return item.metaObject().className().split('_QML')[0] if item is not None else None


def rect(item):
    r = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
    return [round(r.x()), round(r.y()), round(r.width()), round(r.height())]


def beside_the_app():
    """the address of a file next to components_m3, for the imports of a scene"""
    return js('String(Qt.resolvedUrl(".."))').rstrip('/') + '/scene.qml'


def everything():
    top = window.contentItem()
    while top.parentItem():
        top = top.parentItem()
    return top


def shown(test, top=None):
    return [i for i in items(top or everything()) if i.isVisible() and i.width() > 0 and i.height() > 0 and test(i)]


def named(name):
    found = [i for i in items(everything()) if i.objectName() == name]
    assert len(found) == 1, (name, found)
    return found[0]


def stack():
    return [cls(js('app.stack.get(%d)' % i)) for i in range(js('app.stack.depth'))]


def size(width, height=700):
    window.setProperty('width', width)
    window.setProperty('height', height)
    still()
    pump(0.3)


def center(item):
    x, y, w, h = rect(item)
    return QPoint(x + w // 2, y + h // 2)


def click(item, double=False):
    at = item if isinstance(item, QPoint) else center(item)
    for _ in range(2 if double else 1):
        QTest.mousePress(window, LEFT_BUTTON, NONE, at)
        QTest.mouseRelease(window, LEFT_BUTTON, NONE, at)
        if double:
            app.processEvents()
    pump(0.1)
    still()
    if not double:
        pump(DOUBLE + 0.05)   # the next click is not the second one of a double click


def write(text):
    for c in text:
        QTest.keyClick(window, c)
    pump(0.1)


def key(k, modifiers=NONE):
    press(k, modifiers)
    pump(0.15)
    still()
    if k in (ESC, LEFT):
        pump(DOUBLE)   # (what has just come in view takes no click yet)


def home():
    close_dialogs()
    js('app.stack.pop(null, 0)')
    js('app.stack.get(0).currentTab = 0')
    still()
    pump(DOUBLE + 0.05)


def titles():
    return js('app.activeDialogs.map(function(d) { return String(d.title) })')


def asked():
    """the titles of the windows that are open once one is"""
    pump(3, lambda: titles() != [])
    return titles()


def answer(yes):
    if yes:
        js('app.activeDialogs[app.activeDialogs.length - 1].doAccept()')
    else:
        press(RETURN)   # the button in focus
    pump(3, lambda: titles() == [])
    pump(DOUBLE + 0.05)   # as after a click: the next one is not the second of a double one
    still()


def side(item):
    """which pane the item stands in"""
    pane = js('app.pane')
    at = center(item)
    return 'pane' if pane.x() <= at.x() < pane.x() + pane.width() else 'list'


def side_of_focus():
    item = window.activeFocusItem()
    if in_focus() == 'No':
        return 'the window'
    return side(item)


def rows(where):
    found = [i for i in shown(lambda i: cls(i) == 'M3HistoryDelegate') if side(i) == where]
    return sorted((r for r in found if 64 < center(r).y() < window.height() - 90), key=lambda i: rect(i)[1])


def field(where='pane'):
    found = [i for i in shown(lambda i: i.property('cursorRectangle') is not None and i.property('readOnly') is False)
             if side(i) == where]
    assert len(found) >= 1, where
    return found[0]


def button(icon, where):
    found = [i for i in shown(lambda i: i.property('iconName') == icon and i.property('down') is not None)
             if side(i) == where]
    assert len(found) == 1, (icon, where, len(found))
    return found[0]


def entries():
    """the navigation, in its order"""
    rail = named('shellNavigation')
    return sorted(shown(lambda i: i.property('entry') is not None, rail), key=lambda i: rect(i)[1])


def wallet():
    return app.daemon.currentWallet.wallet


def receive(n, sat, address=None):
    w = wallet()
    w.adb.is_up_to_date = lambda: True
    w.is_up_to_date = lambda: True
    script = address_to_script(address or w.get_receiving_addresses()[0])
    tx = Transaction((bytes.fromhex('02000000' '01') + bytes([1, n]) * 16 + bytes(4) + b'\0' + b'\xff' * 4 + b'\x01'
                      + sat.to_bytes(8, 'little') + bytes([len(script)]) + script + bytes(4)).hex())
    assert w.adb.add_transaction(tx, allow_unrelated=False)
    return tx


def receive_coins(count):
    """incoming transactions, 1000 sat and more each"""
    w = wallet()
    for n in range(count):
        receive(n, 1000 + n)
    app.daemon.currentWallet.historyModel.initModel(True)
    util.trigger_callback('wallet_updated', w)
    pump(1)
    return list(w.get_full_history().keys())


def open_view(route, props='{}', source='pane'):
    js("app.shell && (app.shell.source = '%s')" % source)
    js('app.pushPage(app.routes.%s, %s)' % (route, props))
    pump(DOUBLE + 0.05)   # (a page that has just come takes no click yet)
    still()


def parser():
    return js(FLOW + 'invoiceParser')


def lnurl_request():
    pi = PaymentIdentifier(None, 'pay@coffee.example')
    pi._type = PaymentIdentifierType.LNADDR
    pi.lnurl_data = LNURL6Data(callback_url='https://coffee.example/cb', max_sendable_sat=100_000, min_sendable_sat=100,
                               metadata_plaintext='coffee', comment_allowed=10)
    pi.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
    return pi


def edit(text):
    """the label or the name of the page on top is being edited"""
    click(sorted([i for i in shown(lambda i: i.property('iconName') == 'edit' and i.property('down') is not None)
                  if side(i) == 'pane'], key=lambda i: rect(i)[1])[0])
    field().setProperty('text', '')
    write(text)


def answers_with(status):
    """the core's answer about every invoice, and its word that the one shown has changed"""
    wallet().get_invoice_status = lambda invoice: status
    util.trigger_callback('invoice_status', wallet(), page().property('invoice').property('key'), status)
    pump(0.3)


TYPED = {'send': 'bcrt1qab', 'lightning': '7000', 'offer': '7000', 'lnurl': '7000', 'name': 'other', 'label': 'coffee',
         'payment label': 'coffee'}


def start(kind):
    """something the person has not ended, in the right pane; what they typed is TYPED[kind]"""
    if kind in ('in flight', 'routing'):
        start('lightning')
        answers_with(PR_INFLIGHT if kind == 'in flight' else PR_ROUTING)
    elif kind == 'broadcast':
        start('on-chain')
        page().setProperty('broadcastTxid', 32 * 'ab')   # as PaymentFlow does when it sends
    elif kind == 'send':
        js(FLOW + 'openSendDialog()')
    elif kind == 'on-chain':
        js(FLOW + "dispatch('bitcoin:%s?amount=0.0002')" % OTHERS_ADDRESS)
    elif kind == 'lightning':
        js(FLOW + "dispatch('%s')" % bolt11(amount_msat=None))
        assert asked() == ['Message']   # (the wallet has no channels)
        close_dialogs()
    elif kind == 'offer':
        parser().offerResolved.emit(PaymentIdentifier(None, OFFER))
    elif kind == 'lnurl':
        parser().lnurlPayResolved.emit(lnurl_request())
    elif kind == 'restore':
        js('app.pushPage(app.routes.channelBackupRestore)')
    elif kind == 'name':
        js('app.pushPage(app.routes.walletDetails)')
    elif kind == 'label':
        js("app.pushPage(app.routes.addressDetails, {address: '%s'})" % wallet().get_receiving_addresses()[1])
    elif kind == 'payment label':
        # a payment of long ago, told by a stand-in of the list of payments
        payment = SimpleNamespace(fee_msat=0, amount_msat=5000, label='', direction=PaymentDirection.RECEIVED,
                                  timestamp=1_700_000_000, payment_hash=32 * 'ab', preimage=32 * 'cd')
        with mock.patch.object(wallet().lnworker, 'get_lightning_history', lambda: {payment.payment_hash: payment}):
            js("app.pushPage(app.routes.lightningPaymentDetails, {key: '%s'})" % payment.payment_hash)
    assert pump(10, lambda: js('app.stack.depth') > 1), kind
    pump(DOUBLE + 0.05)
    still()
    if kind in ('name', 'label', 'payment label'):
        edit(TYPED[kind])
    elif kind in TYPED:
        field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
        field().setProperty('text', '')
        write(TYPED[kind])
    page().setProperty('objectName', 'started ' + kind)


OFFER = BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([5]) * 32).get_public_key_bytes(), offer_description='tips',
                    offer_chains=[constants.net.rev_genesis_bytes()]).encode(as_bech32=True)
OTHERS_ADDRESS = 'bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080'
ANOTHER_ADDRESS = encode_segwit_address('bcrt', 0, bytes(range(1, 21)))
THIRD_ADDRESS = encode_segwit_address('bcrt', 0, bytes(range(2, 22)))
OTHER_NETWORK = encode_segwit_address('bc', 0, bytes(range(1, 21)))
NAMED = {OTHERS_ADDRESS: 'X', ANOTHER_ADDRESS: 'Y', THIRD_ADDRESS: 'Z'}


def text_of(kind):
    return field().property('text') if kind in TYPED else None


# ---------------------------------------------------------------------------------------------------------- the parts

def geometry():
    r = js('app.pane')
    rail, listed = named('shellNavigation'), named('shellList')
    bar = js('app.header')
    return [rect(rail)[:3] if rail.isVisible() else None, rect(listed)[:3] if listed.isVisible() else None,
            [round(v) for v in (r.x(), r.y(), r.width(), r.height())], rect(bar)[:3], rect(js('app.stack'))[:3]]


def sizes():
    out = {}
    for width, height in ((839, 700), (840, 700), (853, 533), (1024, 700), (1093, 614), (1280, 800), (1366, 768), (1439, 900),
                          (1440, 900), (1920, 1080), (2560, 1440)):
        size(width, height)
        out[str(width)] = geometry()
    js('Config.m3TextScale = 150')
    for width in (1259, 1260):
        size(width)
        out['150 %d' % width] = geometry()
    js('Config.m3TextScale = 100')
    return out


def resting():
    bar = js('app.header')
    return [js('app.shell.rest'), bar.property('title'), bool(bar.property('showBack')),
            sorted({cls(i) for i in shown(lambda i: cls(i) in ('HistoryTab', 'BalanceDetailsPage', 'AboutPage'))
                    if side(i) == 'pane'})]


def balance_buttons():
    return len([i for i in shown(lambda i: i.property('iconName') in ('swap_horiz', 'bolt') and i.property('down') is not None)
                if side(i) == 'pane'])


def recent():
    return len([i for i in shown(lambda i: i.property('text') == 'Recent')])


def rest():
    out = {}
    size(1024)
    out['empty wallet'] = [*resting(), balance_buttons()]
    tx = receive(200, 1000)
    util.trigger_callback('wallet_updated', wallet())
    util.trigger_callback('new_transaction', wallet(), tx)
    pump(1)
    out['the first operation'] = resting()
    receive_coins(40)
    for n, name in enumerate(('Wallet', 'Channels', 'History', 'Settings')):
        click(entries()[n])
        out[name] = [js('app.stack.get(0).currentTab'), named('shellListBar').property('title'),
                     bool(button('more_vert', 'list')), *resting()]
    click(entries()[0])
    out['recent at rest'] = recent()
    # the History at rest is where it was once what covered it is closed
    view = [i for i in shown(lambda i: i.property('contentY') is not None and i.property('section') is not None)
            if side(i) == 'pane'][0]
    view.setProperty('contentY', view.property('contentY') + 700)
    pump(0.3)
    before = view.property('contentY')
    click(rows('pane')[2])
    out['a row of it'] = [stack(), js('app.stack.get(0).currentTab'), js('app.shell.resting'), recent()]
    key(ESC)
    out['closed'] = [stack(), view.property('contentY') - before, *resting()]
    click(named('homeBalanceCard'))
    out['the card'] = [stack(), balance_buttons()]
    home()
    return out


def no_wallet():
    size(1024)
    out = {'at rest': [stack(), named('shellListBar').property('title'), *resting()],
           'navigation': [i.property('text') for i in entries()]}
    named_field = field('list')
    named_field.forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    write('abc')
    named_field.setProperty('cursorPosition', 1)
    seen = lambda: [js('m3.wide'), window.activeFocusItem() is named_field, named_field.property('text'),
                    named_field.property('cursorPosition')]
    out['crossing'] = [seen(), size(700) or seen(), size(1024) or seen()]
    click(entries()[1])
    out['settings'] = stack()
    click(entries()[0])
    out['back'] = stack()
    return out


def crossing():
    out = {}
    receive_coins(40)
    size(1024)
    click(entries()[2])
    view = [i for i in shown(lambda i: i.property('contentY') is not None and i.property('section') is not None)
            if side(i) == 'list'][0]
    view.setProperty('contentY', view.property('contentY') + 700)
    pump(0.3)
    scroll = view.property('contentY')
    start('send')
    typed = field()
    typed.setProperty('cursorPosition', 3)
    seen = lambda: [js('[m3.wide, app.pane.width]'), stack(), window.activeFocusItem() is typed, typed.property('text'),
                    typed.property('cursorPosition'), typed.isVisible(), view.isVisible(), view.property('contentY') - scroll,
                    len(shown(lambda i: cls(i) == 'M3NavigationBar'))]
    out['wide'] = seen()
    size(700)
    out['narrow'] = seen()
    write('X')
    size(1024)
    out['wide again'] = seen()
    size(700)
    key(ESC)
    out['asked'] = asked()
    answer(True)
    out['the section, narrow'] = [stack(), view.isVisible(), view.property('contentY') - scroll,
                                  js('app.stack.get(0).currentTab'), len(shown(lambda i: cls(i) == 'M3NavigationBar'))]
    size(1024)
    return out


PRESSED = """
import QtQuick
import "components_m3/controls"
Component {
    M3Page {
        id: scene
        property int presses: 0
        property var next: null
        MouseArea {
            anchors.fill: parent
            onPressed: scene.presses++
            onClicked: if (scene.next) app.stackPage(scene.next, {})
        }
    }
}
"""


def closing(width):
    out = {}
    receive_coins(3)
    ways = {'esc': lambda: key(ESC), 'alt left': lambda: key(LEFT, ALT), 'back': lambda: js('app.goBack()'),
            'arrow': lambda: click(button('arrow_back', 'pane'))}
    size(width)
    for name, close in ways.items():
        seen = []
        home()
        open_view('about')
        open_view('networkOverview')
        for _ in range(2):
            close()
            still()
            pump(0.1)
            seen.append(stack())
        start('send')
        close()
        seen.append([asked(), in_focus(), stack()])
        answer(False)
        seen.append([titles(), stack(), text_of('send')])
        close()
        asked()
        answer(True)
        seen.append([titles(), stack()])
        out[name] = seen
    home()
    open_view('about')
    open_view('networkOverview')
    press(ESC, repeats=6)
    still()
    out['held'] = stack()
    js("app.messageDialog.createObject(app, { title: 'over' }).open()")
    asked()
    key(ESC)
    pump(3, lambda: titles() == [])
    pump(0.5)
    out['a window over it'] = [titles(), stack()]
    js('app.openM3Menu()')
    quit_ = lambda: len([i for i in menu_items() if i.property('text') == 'Quit'])
    pump(3, lambda: quit_() == 1)
    pump(0.4)
    key(ESC)
    pump(3, lambda: quit_() == 0)
    out['the menu over it'] = [quit_(), stack()]
    home()
    key(ESC)
    pump(0.5)
    out['nothing open'] = [titles(), stack()]
    # the second click of a double one
    js('(function() { var c = Qt.createQmlObject(%s, app, %s); app.stackPage(c, { next: c }) })()'
       % (json.dumps(PRESSED), json.dumps(beside_the_app())))
    still()
    pump(DOUBLE + 0.1)
    at = center(js('app.stack'))
    click(at, double=True)
    first = [js('app.stack.depth'), page().property('presses')]
    pump(DOUBLE + 0.3)
    page().setProperty('next', None)
    click(at)
    out['double click'] = [first, [js('app.stack.depth'), page().property('presses')]]
    home()
    open_view('about')
    open_view('networkOverview')
    pump(DOUBLE + 0.3)
    click(button('arrow_back', 'pane'), double=True)
    pump(DOUBLE + 0.3)
    out['double click on the arrow'] = stack()
    return out


def twice(first, second, delay):
    """a click on `first`, and `delay` seconds after it one at the same place or on `second`: on what is there by then"""
    at, clicked = first if isinstance(first, QPoint) else center(first), None
    for spot in (at, second or at):
        QTest.mousePress(window, LEFT_BUTTON, NONE, spot)
        QTest.mouseRelease(window, LEFT_BUTTON, NONE, spot)
        done = time.monotonic()
        if spot is at and clicked is None:
            clicked = done
            pump(delay)
    pump(DOUBLE + 0.3)
    still()
    return done - clicked


def second_clicks():
    """after a window or a menu has closed under the first click of a double one"""
    out = {}
    receive_coins(40)
    size(1024)

    def reply(text):
        home()
        start('send')
        key(ESC)
        asked()
        pump(0.5)
        return shown(lambda i: i.property('text') == text and i.property('down') is not None)[0]
    yes = lambda: reply('Yes')

    def entry(text, tab):
        home()
        click(entries()[tab])
        open_menu()
        return menu_item(text)

    # a double click is two clicks within DOUBLE of each other; the slow machine that made it longer tries again
    def double(make, second=None, part=0.75):
        for _ in range(8):
            took = twice(make(), second() if second else None, part * DOUBLE)
            if took < DOUBLE - 0.02:
                return stack()
        raise Exception('no double click in time')
    tab = lambda: js('app.stack.get(0).currentTab')
    at_channels = lambda: center(entries()[1])
    out['«Yes», the pane under it'] = double(yes)
    out['«Yes», the section'] = [*double(yes, at_channels), tab()]
    out['«No», the section'] = [*double(lambda: reply('No'), at_channels), tab()]
    out['the menu, a row under it'] = double(lambda: entry('About', 2))
    out['the menu, a button under it'] = double(lambda: entry('Network', 0))
    out['the menu, the section'] = [*double(lambda: entry('Settings', 0), at_channels), tab()]
    # a fast one, while a menu of a phone would still be there, shrinking
    for text in ('Network', 'Settings', 'About'):
        out['«%s», at once' % text] = [double(lambda: entry(text, 0), part=0.25), tab(), titles()]
        close_dialogs()
    # what comes later than a double click works
    for name, make in (('«Yes»', yes), ('the menu', lambda: entry('About', 2))):
        at = center(make())
        twice(at, at, DOUBLE + 0.15)
        out[name + ', later'] = stack()
    # and a double click where nothing changes: it takes the word
    home()
    js(FLOW + 'openSendDialog()')
    still()
    pump(DOUBLE + 0.1)
    field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
    write('coffee beans')
    x, y, w, h = rect(field())
    r = js_of(field(), 'Qt.rect(positionToRectangle(9).x, positionToRectangle(9).y, 1, positionToRectangle(9).height)')
    r = r.toVariant() if hasattr(r, 'toVariant') else r
    QTest.mouseDClick(window, LEFT_BUTTON, NONE, QPoint(round(x + r.x()), round(y + r.y() + r.height() / 2)))
    pump(0.2)
    out['the word'] = field().property('selectedText')
    home()
    return out


def menu_items():
    """the entries of the menu that is open"""
    return sorted(shown(lambda i: i.inherits('QQuickMenuItem')), key=lambda i: i.y())


def menu_view():
    view = menu_items()[0]
    while view.property('contentY') is None:
        view = view.parentItem()
    return view


def menu_item(text):
    return [i for i in menu_items() if i.property('text') == text][0]


def open_menu():
    click(button('more_vert', 'list'))
    assert pump(5, lambda: menu_items() and menu_items()[-1].property('activeFocus') is not None)
    pump(0.3)


def by_menu(text):
    open_menu()
    click(menu_item(text))
    pump(0.3)


def by_row():
    click(entries()[2])
    click(rows('list')[1])


def by_chip():
    click(entries()[0])
    click(shown(lambda i: cls(i) == 'M3Chip')[0])


def by_request():
    click(entries()[0])
    js(FLOW + 'createRequest(true, false)')
    pump(5, lambda: cls(page()) == 'ReceivePage')
    pump(0.2)


ACTIONS = {'row': by_row, 'menu': lambda: by_menu('Addresses/Coins'), 'menu, network': lambda: by_menu('Network'),
           'chip': by_chip, 'request': by_request}


def started(kinds, actions=None):
    out = {}
    receive_coins(5)
    size(1024)
    app.daemon.currentWallet.deleteExpiredRequests()
    for kind in kinds:
        for name, act in ACTIONS.items():
            if name not in (actions or ACTIONS):
                continue
            home()
            vars(wallet()).pop('get_invoice_status', None)
            start(kind)
            act()
            seen = [stack()]
            key(ESC)
            pump(0.2)
            seen += [stack(), page().objectName(), text_of(kind), titles()]
            out['%s: %s' % (kind, name)] = seen
        home()
        vars(wallet()).pop('get_invoice_status', None)
        start(kind)
        open_view('about')
        click(entries()[1])
        out['%s: navigation' % kind] = [js('app.stack.get(0).currentTab'), stack(), page().objectName(), text_of(kind)]
    if 'send' in kinds:
        # a page that came over the recipient's leaves it to PaymentFlow when it is on top again
        home()
        start('send')
        by_request()
        key(ESC)
        field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
        field().setProperty('text', 'bitcoin:%s?amount=0.0002' % OTHERS_ADDRESS)
        key(RETURN)
        pump(10, lambda: cls(page()) == 'InvoicePage')
        out['the recipient goes on'] = stack()
    home()
    return out


def words_of(item):
    return list(dict.fromkeys(str(i.property('text')) for i in shown(lambda i: i.property('text'), item)))


def offered():
    """the page on top as the person has it: whom it pays, how much; and pressed, what «Pay...» asks to confirm"""
    top = page()
    if cls(top) not in ('InvoicePage', 'OfferPayPage', 'LnurlPayPage'):
        return cls(top)
    seen = words_of(top)
    whom = [name for text, name in {**NAMED, 'explain-next': 'an invoice', 'pay@coffee.example': 'the service',
                                    'tips': 'the offer'}.items() if text in seen]
    amounts = [''.join(t.split()) for t in seen if ''.join(t.split()).isdigit()]
    pay = top.property('mainButton')
    if not pay.isVisible() or not pay.isEnabled():
        return [whom, amounts, None]
    pump(DOUBLE + 0.05)   # (a page that has just come takes no click yet)
    click(pay)
    assert pump(5, lambda: titles() == ['Confirm Payment']), titles()
    asks = js('(function(d) { return [String(d.address), d.satoshis.satsInt] })(app.activeDialogs[0])')
    close_dialogs()
    return [whom, amounts, [NAMED[asks[0]], round(asks[1])]]


def back_to_the_section():
    """each page on the way, as it is offered"""
    seen = [offered()]
    while js('app.stack.depth') > 1:
        assert len(seen) < 9, seen
        key(ESC)
        pump(0.5)
        if titles():
            answer(True)   # an amount was typed
        seen.append(offered())
    return seen


def coins(width, count=1):
    """something to pay with, in a window of this width. The coin of a payment the wallet has not heard of yet is held for it
    (BR-882): `count` coins, each on an address of its own (those of one address are spent together)"""
    receive_coins(5)
    for n in range(count):
        coin = receive(100 + n, 100_000, wallet().create_new_address() if n else None)
        wallet().adb.add_verified_tx(coin.txid(), TxMinedInfo(_height=100, timestamp=1, txpos=1, header_hash=32 * '00'))
    config.FEE_POLICY = 'feerate:5000'
    size(width)


def invoice_of_x(amount='700'):
    """a payment to X is begun, the amount typed, the cursor still in its field"""
    home()
    js(FLOW + "dispatch('bitcoin:%s')" % OTHERS_ADDRESS)
    assert pump(10, lambda: cls(page()) == 'InvoicePage')
    pump(0.3)
    field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
    write(amount)


def comes(way):
    """one page more"""
    depth = js('app.stack.depth')
    way()
    assert pump(10, lambda: js('app.stack.depth') == depth + 1), stack()
    pump(0.3)
    still()


def link(address, amount=None):
    """a link from outside"""
    js("app.pendingIntent = 'bitcoin:%s'" % (address if amount is None else address + '?amount=%.8f' % (amount / 10 ** 8)))


def y_of_300():
    link(ANOTHER_ADDRESS, 300)


def paid_already():
    """the page of an invoice with nothing to finish: to an address of the wallet, which has more than it asks for"""
    comes(lambda: link(wallet().get_receiving_addresses()[0], 1000))


def two_invoices(width):
    """a payment to X is begun, the amount typed; then another one comes, by every way there is"""
    out = {}
    coins(width)
    other = {1024: 700, 700: 1024}[width]
    resolved = lambda pi: parser().fromResolvedPaymentIdentifier(pi)

    def of_lightning():
        js(FLOW + "dispatch('%s')" % bolt11(amount_msat=None))
        assert asked() == ['Message']   # (the wallet has no channels)
        close_dialogs()

    def of_offer():
        with mock.patch.object(type(parser()), '_has_open_channel', lambda self: True):
            resolved(PaymentIdentifier(None, OFFER))
    ways = {'a link': lambda: link(ANOTHER_ADDRESS), 'a scan': lambda: js(FLOW + "dispatch('%s')" % ANOTHER_ADDRESS),
            'a Lightning invoice': of_lightning, 'an LNURL': lambda: resolved(lnurl_request()), 'an offer': of_offer}
    invoice_of_x()
    out['X'] = offered()
    for name, way in ways.items():
        invoice_of_x()
        open_view('about')
        comes(way)
        out[name] = [stack(), back_to_the_section()]
    # Y comes with its amount: what is typed for X is never sent to it
    invoice_of_x()
    open_view('about')
    comes(y_of_300)
    seen = [offered()]
    for w in (other, width):
        size(w)   # (the field of X, under it, is laid out anew)
        seen.append(offered())
    out['of 300, the window resized'] = [seen, back_to_the_section()]
    invoice_of_x()
    assert window.activeFocusItem() is field()   # the cursor is in the amount of X when the page of Y takes its place
    y_of_300()
    assert pump(10, lambda: ANOTHER_ADDRESS in words_of(page()))
    still()
    out['of 300, over the field of X'] = back_to_the_section()
    home()
    start('broadcast')
    open_view('about')
    comes(y_of_300)
    out['of 300, X is being sent'] = back_to_the_section()
    # the pages of an offer and of an LNURL request keep their own
    for kind in ('offer', 'lnurl'):
        home()
        start(kind)
        open_view('about')
        comes(ways['a link'])
        out['a link over the ' + kind] = back_to_the_section()
    # two saved ones, from their list
    keys_ = []
    for address, amount in ((OTHERS_ADDRESS, '0.000005'), (ANOTHER_ADDRESS, '0.000009')):
        home()
        js(FLOW + "dispatch('bitcoin:%s?amount=%s')" % (address, amount))
        assert pump(10, lambda: cls(page()) == 'InvoicePage')
        assert page().property('invoice').saveInvoice()
        keys_ += [i.get_id() for i in wallet().get_invoices() if i.get_id() not in keys_]
    home()
    js('Daemon.currentWallet.invoiceModel.initModel()')
    for k in keys_:
        open_view('invoices')   # (from the section it would take the place of the one that was looked at)
        js("app.stack.get(0).openInvoice('%s')" % k)
        pump(0.3)
        still()
    out['two saved ones'] = [stack(), back_to_the_section()]
    # one of a link, over it a saved one from the list when Y comes
    invoice_of_x()
    open_view('invoices')
    js("app.stack.get(0).openInvoice('%s')" % keys_[0])
    assert pump(5, lambda: js('app.stack.depth') == 4), stack()
    pump(0.3)
    still()
    comes(y_of_300)
    seen = [stack(), offered()]
    for w in (other, width):
        size(w)
        seen.append(offered())
    out['of 300, over a saved one'] = [seen, back_to_the_section()]
    if js('m3.wide'):
        invoice_of_x()
        by_row()
        click(entries()[0])   # (it closes the operation)
        open_view('about')
        click(named('homeSend'))
        out['«Send»'] = [stack(), back_to_the_section()]
    home()
    return out


def more_links(width):
    """what comes over the invoice of X, 7000 typed, is refused; then three invoices, one over another"""
    out = {}
    coins(width)
    other = {1024: 700, 700: 1024}[width]
    refused = {'another network': OTHER_NETWORK, 'no address': 'nonsense'}
    for name, address in refused.items():
        for over in (False, True):
            invoice_of_x('7000')
            open_view('about') if over else None
            link(address)
            told = asked()
            close_dialogs()
            out[name + (', a page over X' if over else '')] = [told, stack(), back_to_the_section()]
    # X with 700 typed, Y with 400 typed, Z with its own 300: each is looked at, the window resized, over the next one's page
    def three():
        invoice_of_x()
        open_view('about')
        comes(lambda: link(ANOTHER_ADDRESS))
        field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
        write('400')
        open_view('networkOverview')
    three()
    comes(lambda: link(THIRD_ADDRESS, 300))
    seen = [stack(), offered()]
    for w in (other, width):
        size(w)
        seen.append(offered())
    out['three'] = [seen, back_to_the_section()]
    # «Send»: the uppermost one that was started, the others stay under it
    three()
    js('app.shell.openSend(app.stack.get(0).paymentFlow)')
    pump(DOUBLE + 0.05)
    out['three, «Send»'] = [stack(), back_to_the_section()]
    three()
    if js('m3.wide'):
        click(entries()[1])
        out['three, the navigation'] = [stack(), back_to_the_section()]
    home()
    return out


class Server:
    """a stand-in: it takes a transaction, keeps what it pays to others, and answers when it is told to. The wallet does not
    hear of the transaction: to it the invoice is still unpaid"""

    def __init__(self):
        self.paid, self.may_answer = [], threading.Event()
        self.may_answer.set()

    def __getattr__(self, name):
        return None   # (what it does not know: its fees, a proxy)

    def is_connected(self):
        return True

    def has_fee_mempool(self):
        return False

    def get_server_height(self):
        return 100

    def blockchain(self):
        return SimpleNamespace(is_tip_stale=lambda: True, height=lambda: 100)

    async def broadcast_transaction(self, tx, **k):
        self.paid.append([[NAMED.get(o.address, o.address), o.value] for o in tx.outputs() if not wallet().is_mine(o.address)])
        while not self.may_answer.is_set():
            await asyncio.sleep(0.02)


def pages():
    """as stack(); «*»: a page that closes when it is reached"""
    marks = js('(function() { var r = []; for (var i = 0; i < app.stack.depth; i++) r.push(app.stack.get(i).superseded === true);'
               ' return r })()')
    return [name + '*' * mark for name, mark in zip(stack(), marks)]


def windows():
    """the windows over the pages; of «Confirm Payment» also whom it pays and how much"""
    seen = js('app.activeDialogs.map(function(d) { return d.finalizer ? [String(d.title), String(d.finalizer.address), '
              'd.finalizer.amount.satsInt] : [String(d.title)] })')
    return [[d[0], NAMED.get(d[1], d[1]), round(d[2])] if len(d) > 1 else d for d in seen]


def press_pay(until_open=True):
    """«Pay...» of the page on top; not until_open: the window has only begun to open"""
    at = center(page().property('mainButton'))
    for _ in range(8):
        pump(DOUBLE + 0.05)
        QTest.mouseClick(window, LEFT_BUTTON, NONE, at)
        if until_open:
            assert pump(5, lambda: titles() == ['Confirm Payment']), titles()
            pump(0.3)
            return
        pump(0.03)
        assert js('app.stack.currentItem.paymentWindow.visible')
        if titles() == []:
            return
        close_dialogs()   # a slow machine: it has opened already
    raise Exception('the window was never seen opening')


def send_it():
    """«Pay...» of the payment window, and «Yes»"""
    pay = [i for i in shown(lambda i: i.property('text') == 'Pay...' and i.property('down') is not None and i.isEnabled())]
    click(pay[-1])
    assert pump(5, lambda: len(titles()) == 2), titles()
    pump(0.3)
    click(shown(lambda i: i.property('text') == 'Yes' and i.property('down') is not None)[0])
    pump(0.3)


def payment_windows(width):
    """the payment window of X, 700 typed, is there, and the shell does what it does; then: is X there, with its 700"""
    out = {}
    coins(width)
    other = {1024: 700, 700: 1024}[width]
    wide = js('m3.wide')
    send_, section = "app.shell.openSend(app.stack.get(0).paymentFlow)", 'app.shell.openSection(1)'
    acts = {'«Send»': lambda: js(send_), 'the window resized': lambda: (size(other), size(width))}
    if wide:
        acts.update({'the navigation': lambda: js(section),
                     'a page of the menu': lambda: js('app.pushPageOnRoot(app.routes.about)'),
                     'a page of the menu, the navigation': lambda: (js('app.pushPageOnRoot(app.routes.about)'), js(section))})

    def after(act):
        act()
        pump(1)
        still()
        return [windows(), pages()]

    for opened in (True, False):
        for name, act in acts.items():
            invoice_of_x()
            press_pay(opened)
            seen = after(act)
            close_dialogs()
            while cls(page()) not in ('InvoicePage', 'WalletMainView'):
                key(ESC)
            out[name + ('' if opened else ', it is opening')] = [seen, offered()]
    # back while it is opening
    for name, act in {'back': lambda: js('app.goBack()'), 'Esc': lambda: press(ESC),
                      'Alt+Left': lambda: press(LEFT, ALT)}.items():
        invoice_of_x()
        press_pay(False)
        out[name + ', it is opening'] = after(act)
        close_dialogs()
        out[name + ', it is opening'].append(offered())
    # and with the page of Y over X already
    for _ in range(8):
        invoice_of_x()
        press_pay(False)
        y_of_300()
        is_opening = js('app.stack.get(1).paymentWindow.visible') and titles() == [] and js('app.stack.depth') == 3
        seen = after(lambda: js('app.goBack()'))
        if is_opening:   # (on a slow machine it has opened by then: again)
            break
    out['back, it is opening, Y over X'] = [is_opening, *seen, back_to_the_section()]
    # the same seed on another device pays X meanwhile: nothing is left to finish, but the window is there
    home()
    comes(lambda: link(OTHERS_ADDRESS, 700))
    press_pay()
    answers = wallet().get_invoice_status
    wallet().get_invoice_status = lambda invoice: PR_UNCONFIRMED
    page().property('invoice').statusChanged.emit()
    seen = [js('app.stack.get(1).invoice.status == Invoice.Unconfirmed'), js('app.shell.isStarted(app.stack.get(1))')]
    out['paid elsewhere'] = [*seen, after(acts['the navigation' if wide else 'the window resized'])]
    wallet().get_invoice_status = answers
    # a page with nothing to finish came over X
    for name in ('the navigation', 'a page of the menu') if wide else ('the window resized',):
        invoice_of_x()
        press_pay()
        paid_already()
        out[name + ', a paid one over X'] = [[windows(), pages()], after(acts[name])]
        close_dialogs()
        out[name + ', a paid one over X'].append(back_to_the_section())
    # another wallet is there: neither the page nor its window stays
    second = os.path.join(os.path.dirname(path), 'wallet_2')
    restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=second,
                             config=config, gap_limit=2)['wallet'].save_db()
    name = lambda: js('Daemon.currentWallet ? Daemon.currentWallet.name : null')
    invoice_of_x()
    press_pay()

    def loaded():
        js("Daemon.loadWallet('%s')" % second)
        assert pump(20, lambda: name() == 'wallet_2')
    out['another wallet'] = after(loaded)
    home()
    return out


def saved_ones():
    """the invoices of «Invoices»: one that is only looked at, and one that something was begun with"""
    out = {}
    coins(1024, 2)   # (one is sent)
    server = wallet().network = Server()
    navigate = lambda: click(entries()[1])

    def opened(name='InvoicePage'):
        assert pump(10, lambda: cls(page()) == name), stack()
        pump(DOUBLE + 0.05)
        still()

    def saved(address, amount=None, label=''):
        """its key"""
        known = [i.get_id() for i in wallet().get_invoices()]
        home()
        link(address, amount)
        opened()
        assert page().property('invoice').saveInvoiceWithLabel(label)
        home()
        return [i.get_id() for i in wallet().get_invoices() if i.get_id() not in known][0]

    def look_at(key_):
        by_menu('Invoices')
        opened('InvoicesPage')
        js("app.stack.get(0).openInvoice('%s')" % key_)
        opened()
    label = lambda: named('invoiceLabelField').property('text')
    x, y, z = saved(OTHERS_ADDRESS, 500, 'beans'), saved(ANOTHER_ADDRESS, 900), saved(THIRD_ADDRESS, 300)
    for k in (x, y, z):
        look_at(k)
    out['three looked at'] = [stack(), offered()]
    click(named('homeSend'))
    out['«Send»'] = stack()
    navigate()
    out['the navigation'] = stack()
    click(entries()[2])
    look_at(x)
    click(rows('list')[1])
    out['a row'] = stack()
    home()
    look_at(y)
    press_pay()
    close_dialogs()
    navigate()
    out['its payment window closed again'] = stack()
    # a label typed on its page
    home()
    look_at(x)
    before = label()
    field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
    field().setProperty('text', '')
    write('coffee')
    navigate()
    seen = [stack(), before, label()]
    open_view('about')   # (what is under a page is not on the screen)
    click(entries()[0])
    seen += [stack(), label()]
    click(named('homeSend'))
    out['a label typed'] = [*seen, stack(), label()]
    # an amount typed: it was saved without one
    look_at(saved(OTHERS_ADDRESS))
    field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
    write('700')
    open_view('about')
    navigate()
    out['an amount typed'] = [stack(), offered()]
    # its payment window, and its payment
    home()
    look_at(y)
    press_pay()
    js('app.shell.openSection(1)')
    pump(1)
    out['its payment window'] = [windows(), stack()]
    server.may_answer.clear()
    send_it()
    js('app.activeDialogs[0].doClose()')
    pump(0.6)
    navigate()
    seen = [windows(), stack()]
    server.may_answer.set()
    pump(1)
    still()
    out['being sent, then sent'] = [*seen, stack(), server.paid]
    # one of a link, kept by the button «Save»: the amount typed is kept with it
    invoice_of_x()
    click(shown(lambda i: i.property('text') == 'Save' and i.property('down') is not None)[0])
    opened('InvoicesPage')
    seen = [stack()]
    look_at([i.get_id() for i in wallet().get_invoices() if i.get_amount_sat() == 700][0])
    out['«Save»'] = [*seen, offered()]
    # a Lightning invoice that is kept there comes by a link
    text = bolt11(amount_msat=1_000_000)
    for _ in range(2):
        home()
        js(FLOW + "dispatch('%s')" % text)
        assert asked() == ['Message']   # (the wallet has no channels)
        close_dialogs()
        opened()
        kept = page().property('invoice').property('isSaved')
        kept or page().property('invoice').saveInvoice()
    navigate()
    out['kept there, by a link'] = [kept, stack()]
    home()
    return out


def paid_under(width):
    """X, 700 typed, is paid for while another page is over it: it is not offered again"""
    out = {}
    coins(width, 7)   # (six are sent)
    server = wallet().network = Server()
    send_ = lambda: js('app.shell.openSend(app.stack.get(0).paymentFlow)')

    def looked_over(view):
        """[the windows, the pages] while it is sent and after that, a page being looked at over it"""
        server.may_answer.clear()
        invoice_of_x()
        press_pay()
        send_it()
        js('app.activeDialogs[0].doClose()')
        pump(0.6)
        view()
        seen = [[windows(), pages()], js('app.shell.isStarted(app.stack.get(1))')]
        server.may_answer.set()
        assert pump(5, lambda: js('app.stack.get(1).superseded'))
        pump(0.3)
        return [*seen, [windows(), pages()], js('app.shell.isStarted(app.stack.get(1))')]
    about = lambda: open_view('about')
    seen = looked_over(about)
    send_()
    pump(DOUBLE + 0.05)
    out['«Send»'] = [seen, stack(), back_to_the_section()]
    looked_over(about)
    out['back'] = back_to_the_section()
    if js('m3.wide'):
        looked_over(about)
        click(entries()[1])
        out['the navigation'] = pages()
        looked_over(about)
        by_row()
        out['a row'] = pages()
        # its page goes while it is being sent: the payment does not
        server.may_answer.clear()
        invoice_of_x()
        press_pay()
        send_it()
        paid_already()
        js('app.activeDialogs[0].doClose()')
        pump(0.6)
        seen = [windows(), pages()]
        click(entries()[1])
        seen += [pages()]
        server.may_answer.set()
        pump(1)
        out['the navigation, while it is being sent'] = [*seen, windows(), pages()]
    # a link comes while X is being sent, its window open
    server.may_answer.clear()
    invoice_of_x()
    press_pay()
    send_it()
    comes(y_of_300)
    seen = [[windows(), pages()]]
    server.may_answer.set()
    pump(1)
    seen.append([windows(), pages()])
    close_dialogs()
    send_()
    pump(DOUBLE + 0.05)
    out['Y over it'] = [*seen, pages(), back_to_the_section()]
    out['sent'] = server.paid
    # Lightning, still on its way when Y comes
    home()
    start('lightning')
    answers = wallet().get_invoice_status
    wallet().get_invoice_status = lambda invoice: PR_INFLIGHT if invoice.is_lightning() else answers(invoice)
    page().property('invoice').statusChanged.emit()
    comes(y_of_300)
    seen = [pages()]
    send_()
    pump(DOUBLE + 0.05)
    out['Lightning, Y over it'] = [*seen, pages(), back_to_the_section()]
    wallet().get_invoice_status = answers
    home()
    return out


def places():
    out = {}
    txids = receive_coins(5)
    size(1024)
    js('Daemon.currentWallet.deleteExpiredRequests()')
    home()
    # what was only looked at makes room for the next from the section, and goes with it
    by_row()
    one = page()
    one.setProperty('objectName', 'first')
    click(rows('list')[2])
    out['row, row'] = [stack(), page().objectName()]
    by_chip()
    out['row, chip'] = stack()
    by_menu('About')
    out['row, menu'] = stack()
    click(entries()[1])
    out['row, navigation'] = stack()
    click(entries()[0])
    open_view('about')
    click(shown(lambda i: i.property('text') == 'All' and i.property('down') is not None)[0])
    out['«All»'] = [js('app.stack.get(0).currentTab'), stack()]
    # from the pane itself: over it
    home()
    open_view('addresses')
    open_view('addressDetails', "{address: '%s'}" % wallet().get_receiving_addresses()[0])
    out['from the pane'] = stack()
    by_row()
    out['then from the section'] = stack()
    # an unfinished page under, looked at pages over it
    home()
    start('send')
    by_row()
    click(rows('list')[2])
    out['over a started one, twice'] = stack()
    # requests: one page, whoever asks
    home()
    for _ in range(4):
        by_request()
    out['four requests'] = stack()
    keys_ = [r.get_id() for r in wallet().get_unpaid_requests()]
    home()
    open_view('receiveRequests')
    for k in keys_[:3]:
        js("app.shell.source = 'pane'")
        js("app.stack.get(0).openRequest('%s')" % k)
        pump(0.3)
    out['three from their list'] = [stack(), page().property('key') == keys_[2]]
    home()
    js("app.stack.get(0).openRequest('%s')" % keys_[0])
    pump(0.3)
    start('send')
    by_request()
    out['a request, a started page, a request'] = stack()
    # the pages of a payment open as on a phone: over what is there
    home()
    by_row()
    click(entries()[2])
    by_row()
    js(FLOW + "dispatch('bitcoin:%s?amount=0.0002')" % OTHERS_ADDRESS)
    pump(10, lambda: cls(page()) == 'InvoicePage')
    pump(0.3)
    out['an invoice over a transaction'] = stack()
    # paid already: nothing is started there
    home()
    js(FLOW + "dispatch('bitcoin:%s?amount=0.00001')" % wallet().get_receiving_addresses()[0])
    pump(10, lambda: cls(page()) == 'InvoicePage')
    pump(0.3)
    out['a paid invoice'] = js('app.shell.isStarted(app.stack.currentItem)')
    by_row()
    out['a paid invoice, a row'] = stack()
    home()
    start('offer')
    before = js('app.shell.isStarted(app.stack.currentItem)')
    [o for o in gc.get_objects() if isinstance(o, QEOfferPay)][0]._show_outcome(True, 'paid')
    pump(0.2)
    out['a paid offer'] = [before, page().property('finished'), js('app.shell.isStarted(app.stack.currentItem)')]
    # «Send» again, on the page itself: no second page
    home()
    click(named('homeSend'))
    click(named('homeSend'))
    out['«Send» twice'] = [stack(), window.activeFocusItem() is field()]
    # and under a page that is looked at
    open_view('about')
    click(named('homeSend'))
    out['«Send», nothing typed'] = [stack(), window.activeFocusItem() is field()]
    write('bcrt1qab')
    page().setProperty('objectName', 'the one')
    open_view('about')
    open_view('networkOverview')
    click(named('homeSend'))
    out['«Send», a recipient typed'] = [stack(), page().objectName(), text_of('send'), window.activeFocusItem() is field()]
    start('name')
    open_view('about')
    click(named('homeSend'))
    out['«Send», more started over it'] = [stack(), page().objectName(), text_of('name'), titles()]
    # an invoice that was paid is no payment under way; one is, whatever link was refused over it
    home()
    js(FLOW + "dispatch('bitcoin:%s?amount=0.00001')" % wallet().get_receiving_addresses()[0])
    pump(10, lambda: cls(page()) == 'InvoicePage')
    pump(DOUBLE + 0.05)
    click(named('homeSend'))
    out['«Send», an invoice paid'] = stack()
    home()
    start('on-chain')
    parser().fromResolvedPaymentIdentifier(PaymentIdentifier(None, OFFER))
    out['a link refused'] = asked()
    close_dialogs()
    click(named('homeSend'))
    out['«Send» after it'] = stack()
    # a window over the panes is no pane: what is opened after it comes from where it was opened
    home()
    open_view('about')
    click(named('homeReceive'))
    pump(0.6)
    opened = titles() != []
    at = js('app.pane')
    click(QPoint(round(at.x() + at.width() / 2), 350))
    out['a window opened from the section'] = [opened, js('app.shell.source')]
    close_dialogs()
    out['and closed'] = js('app.shell.source')
    # the focus was in the pane: it comes back there when a window closes, but the person pressed in the section
    home()
    start('send')
    click(named('shellListBar'))   # (no button there)
    js("app.messageDialog.createObject(app, { title: 'over', yesno: true }).open()")
    asked()
    during = side_of_focus()
    answer(False)
    pump(0.5)
    out['the focus comes back'] = [during, side_of_focus(), js('app.shell.source')]
    home()
    # each place a press may fall on
    home()
    open_view('walletDetails')
    at = {}
    for what, item in (('the bar of the page', button('more_vert', 'pane')), ('the page', js('app.stack')),
                       ('the section', named('shellList')), ('the bar of the section', button('more_vert', 'list')),
                       ('the navigation', entries()[0])):
        js("app.shell.source = '%s'" % ('list' if what.endswith('page') else 'pane'))
        QTest.mousePress(window, LEFT_BUTTON, NONE, center(item))
        at[what] = js('app.shell.source')
        QTest.mouseRelease(window, LEFT_BUTTON, NONE, QPoint(2, 690))
        pump(DOUBLE)
        key(ESC) if menu_items() else None
    out['a press'] = at
    home()
    js("app.shell.source = 'list'")
    start('send')
    seen = [js('app.shell.source')]
    entries()[0].forceActiveFocus(Qt.FocusReason.TabFocusReason)
    out['the focus'] = [*seen, js('app.shell.source')]
    home()
    # the Tab key in the field of the recipient
    start('send')
    QTest.keyClick(window, TAB)   # (with its character, as a keyboard sends it: without one the field lets it go)
    out['tab'] = [in_focus(), field().property('text')]
    key(TAB, SHIFT)
    out['tab back'] = window.activeFocusItem() is field()
    home()
    return out


def menu():
    out = {}
    size(1024)
    open_menu()
    out['items'] = [[i.property('text'), i.isEnabled()] for i in menu_items()]
    x, y, w, h = rect(menu_view())
    out['place'] = [named('shellListBar').property('width'), x + w, y]
    click(menu_item('Channel backup'))
    out['backup'] = stack()
    by_menu('Settings')
    out['settings'] = [js('app.stack.get(0).currentTab'), stack()]
    by_menu('Quit')
    out['quit'] = [asked(), in_focus()]
    close_dialogs()
    # all of it under its button, in a low window and with a large text
    for name, scale, width, height in (('853', 100, 853, 533), ('150', 150, 1366, 768)):
        js('Config.m3TextScale = %d' % scale)
        size(width, height)
        open_menu()
        tops = [rect(i) for i in menu_items()]
        out['the menu at ' + name] = [tops[0][1] >= named('shellListBar').height() - 8, tops[-1][1] + tops[-1][3] <= height,
                                      len(tops), all(i.property('font').pixelSize() * 1.2 <= i.height() for i in menu_items())]
        key(ESC)
        pump(0.4)
    js('Config.m3TextScale = 100')
    size(700)
    js('app.stack.get(0).currentTab = 3')
    pump(0.3)
    out['narrow, settings'] = len(shown(lambda i: i.property('iconName') == 'more_vert' and i.property('down') is not None))
    js('app.stack.get(0).currentTab = 0')
    return out


def typed():
    """an amount or a note typed on the pages that pay an offer and an LNURL request, and their closing"""
    out = {}
    size(1024)
    fixed_offer = BOLT12Offer(offer_issuer_id=ECPrivkey(bytes([5]) * 32).get_public_key_bytes(), offer_description='tips',
                              offer_amount=5000, offer_chains=[constants.net.rev_genesis_bytes()]).encode(as_bech32=True)
    fixed_request = lnurl_request()
    fixed_request.lnurl_data = fixed_request.lnurl_data._replace(min_sendable_sat=100, max_sendable_sat=100)
    objects = {'offer': QEOfferPay, 'lnurl': QELnurlPay}

    def pays():
        return [o for o in page().findChildren(objects[kind])][0]

    def closes():
        key(ESC)
        pump(0.5)
        seen = [titles(), stack()[1:]]
        close_dialogs()
        home()
        return seen
    for kind, page_, fixed in (('offer', 'OfferPayPage', fixed_offer), ('lnurl', 'LnurlPayPage', fixed_request)):
        fresh = lambda pi=None: (parser().offerResolved if kind == 'offer' else parser().lnurlPayResolved).emit(
            pi or (PaymentIdentifier(None, OFFER) if kind == 'offer' else lnurl_request()))
        seen = {}
        for name, prepare in {
                'nothing': fresh,
                'the amount': lambda: start(kind),
                'its own amount': lambda: fresh(PaymentIdentifier(None, fixed) if kind == 'offer' else fixed),
                'a note': lambda: (fresh(), pump(0.5), named(kind + ('Note' if kind == 'offer' else 'Comment')).setProperty(
                    'text', 'thanks')),
                'sent': lambda: (start(kind), pays()._set_state('requesting')),
                'refused': lambda: (start(kind), pays()._show_outcome(False, 'no way')),
                'paid': lambda: (start(kind), pays()._show_outcome(True, 'paid'))}.items():
            home()
            prepare()
            assert pump(5, lambda: cls(page()) == page_)
            pump(0.4)
            seen[name] = closes()
        # «No»: as it was
        start(kind)
        key(ESC)
        asked()
        answer(False)
        seen['declined'] = [stack()[1:], page().objectName(), text_of(kind)]
        out[kind] = seen
        home()
    return out


def password():
    """a password set beside «Settings»"""
    size(1024)
    click(entries()[3])
    js('app.pushPage(app.routes.walletDetails)')
    still()
    pump(DOUBLE + 0.1)
    row = [i for i in items(everything()) if i.property('noWalletPassword') is not None and i.isVisible()][0]
    seen = lambda: [row.isEnabled(), row.property('checked'), stack()[1:]]
    out = [seen()]
    js('Daemon.startChangePassword()')
    assert asked() == ['Enter new password']
    js('app.activeDialogs[0]').passwordEntered.emit('secret')
    assert pump(5, lambda: titles() == ['Success']), titles()
    answer(True)
    out.append(seen())
    # taken away while no window tells of it: when the page closes
    wallet().update_password('secret', None, encrypt_storage=False)
    out.append(seen())
    key(ESC)
    out.append(seen())
    return out


def sides():
    """the system keeps 48 at the left of the window and 24 at the right for itself"""
    js('app.SafeArea.additionalMargins.left = 48')
    js('app.SafeArea.additionalMargins.right = 24')
    out = {}
    for width in (800, 1024):
        size(width)
        notice = [i for i in items(everything()) if cls(i) == 'NotificationPopup'][0]
        across = lambda item: [round(item.mapToScene(QPointF(0, 0)).x()), round(item.width())]
        out[str(width)] = [[across(i) for i in shown(lambda i: cls(i) == 'M3NavigationBar')], across(js('app.stack')),
                           across(notice)]
        if js('m3.wide'):
            out[str(width)] += [across(js('app.header')), *(across(named(n)) for n in ('shellRest', 'shellList',
                                                                                       'shellNavigation'))]
    return out


def wallets():
    out = {}
    size(1024)
    receive_coins(5)
    second = os.path.join(os.path.dirname(path), 'wallet_2')
    restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=second,
                             config=config, gap_limit=2)['wallet'].save_db()
    js('Daemon.availableWallets.reload()')
    pump(0.3)
    name = lambda: js('Daemon.currentWallet ? Daemon.currentWallet.name : null')
    row = lambda text: [i for i in shown(lambda i: i.property('headline') == text) if side(i) == 'pane'][0]
    click(entries()[1])
    start('send')
    by_menu('Wallets')
    click(row('wallet_1'))
    out['the one that is open'] = [name(), js('app.stack.get(0).currentTab'), stack(), text_of('send')]
    by_menu('Wallets')
    click(row('wallet_2'))
    out['another: asked'] = [asked(), in_focus(), name()]
    answer(False)
    out['declined'] = [titles(), name(), stack()]
    key(ESC)
    out['still there'] = text_of('send')
    by_menu('Wallets')
    click(row('wallet_2'))
    asked()
    answer(True)
    pump(20, lambda: name() == 'wallet_2')
    pump(1)
    still()
    out['taken'] = [name(), stack(), js('app.stack.get(0).currentTab'), named('shellListBar').property('title')]
    # nothing typed: no question; an invoice of the other wallet does not stay
    start('on-chain')
    by_menu('Wallets')
    click(row('wallet_1'))
    pump(20, lambda: name() == 'wallet_1')
    pump(1)
    still()
    out['nothing typed'] = [titles(), name(), stack()]
    # loaded while another page is on top of all
    start('on-chain')
    open_view('about')
    js("Daemon.loadWallet('%s')" % second)
    pump(20, lambda: name() == 'wallet_2')
    pump(1)
    still()
    out['under other pages'] = [name(), stack()]
    # another name closes the wallet, and what was typed on its other pages with it
    start('send')
    start('name')
    confirm = lambda: click(button('check', 'pane'))
    confirm()
    out['a new name: asked'] = [asked(), in_focus(), name()]
    answer(False)
    out['a new name: declined'] = [titles(), name(), stack(), field().property('text')]
    confirm()
    asked()
    answer(True)
    pump(5, lambda: stack() == ['Wallets'])
    here = lambda: sorted(f for f in os.listdir(os.path.dirname(path)) if not f.startswith('.'))
    out['a new name'] = [titles(), stack(), [f in here() for f in ('wallet_2', 'other')]]
    js("Daemon.loadWallet('%s')" % path)
    pump(20, lambda: name() == 'wallet_1')
    pump(1)
    still()
    start('name')
    write('s')
    confirm()
    pump(5, lambda: stack() == ['Wallets'])
    out['only the name typed'] = [titles(), stack(), 'others' in here()]
    return out


def phone():
    receive_coins(5)
    out = {}
    for width in (480, 1000):
        size(width)
        bar = js('app.header')
        out[str(width)] = [js('AppController.isAndroid()'), js('[m3.desktop, m3.wide, app.shell === null]'), rect(bar)[:3],
                           rect(js('app.stack'))[:3], len(shown(lambda i: cls(i) == 'M3NavigationBar')),
                           len(shown(lambda i: cls(i) == 'M3NavigationRail')), recent()]
    # the bar below, pressed
    bar = shown(lambda i: cls(i) == 'M3NavigationBar')[0]
    x, y, w, h = rect(bar)
    tabs = []
    for n in (1, 2, 3, 0):
        QTest.mouseClick(window, LEFT_BUTTON, NONE, QPoint(x + round((n + 0.5) * w / 4), y + h // 2))
        pump(0.3)
        tabs.append(js('app.stack.get(0).currentTab'))
    out['the bar'] = tabs
    js('app.pushPage(app.routes.about)')
    js('app.pushPageOnRoot(app.routes.networkOverview)')
    still()
    out['on the root'] = stack()
    key(ESC)
    out['esc'] = stack()
    js('app.goBack()')
    still()
    js('app.stack.get(0).currentTab = 3')
    pump(0.3)
    out['settings'] = len(shown(lambda i: i.property('iconName') == 'more_vert' and i.property('down') is not None))
    js('app.stack.get(0).currentTab = 0')
    js('app.openM3Menu()')
    pump(0.6)
    out['menu'] = [i.property('text') for i in menu_items()]
    press(ESC)
    app.processEvents()
    out['the menu shrinks away'] = [len(menu_items()), pump(1, lambda: not menu_items())]
    pump(0.4)
    start('send')
    js('app.goBack()')
    pump(0.6)
    still()
    out['typed, back'] = [titles(), stack()]
    # another name for the wallet: at once, whatever other pages hold
    start('send')
    start('name')
    click(button('check', 'pane'))   # (the pane is all of the window)
    pump(5, lambda: stack() == ['Wallets'])
    out['a new name'] = [titles(), stack(), sorted(f for f in os.listdir(os.path.dirname(path)) if f in ('wallet_1', 'other'))]
    return out


def words_of_the_rail():
    """the words of every language in the rail and in the panel, at 100 and 150 %"""
    languages = args['words']
    rail = js('Qt.createQmlObject(%s, app.contentItem, %s)' % (json.dumps(
        'import QtQuick\nimport "components_m3/controls"\nM3NavigationRail { height: 900; z: 200; property string words\n'
        "onWordsChanged: model = JSON.parse(words).map(function(w) { return { iconName: 'hub', text: w } }) }"),
        json.dumps(beside_the_app())))
    out = {'languages': len(languages)}
    for scale in (100, 150):
        js('Config.m3TextScale = %d' % scale)
        for expanded in (False, True):
            rail.setProperty('expanded', expanded)
            rail.setProperty('width', 240 if expanded else 80)
            for language, words in languages.items():
                rail.setProperty('words', json.dumps(words))
                pump(0.02)
                labels = [i for i in items(rail) if i.objectName() == 'navigationLabel' and i.property('text')
                          and i.isVisible()]
                assert len(labels) == 4, (language, len(labels))
                for i in labels:
                    if i.property('truncated') or i.property('font').pixelSize() < 11 or i.width() > rail.width() - 8 \
                            or i.y() + i.height() > i.parentItem().height():
                        out['%s %d %s' % (language, scale, expanded)] = [i.property('text'), i.property('truncated'), i.property('font').pixelSize(), rect(i), i.property('lineCount')]
    js('Config.m3TextScale = 100')
    rail.setProperty('visible', False)
    return out


def fits():
    """what is cut or stands outside of its pane, in each size of the window"""
    out = {'mirrored': js('m3.rtl'), 'dark': js('m3.dark')}
    receive_coins(8)
    bad = []
    seen = set()
    for scale in (100, 150):
        js('Config.m3TextScale = %d' % scale)
        for width, height in ((853, 533), (1024, 700), (1366, 768), (1920, 1080)):
            size(width, height)
            wide = js('m3.wide')
            out['%d %d' % (scale, width)] = wide
            if not wide:
                continue
            for tab in range(4):
                js('app.shell.openSection(%d)' % tab)
                pump(0.25)
                out.setdefault('geometry', {})['%d %d' % (scale, width)] = geometry()
                parts = {'navigation': named('shellNavigation'), 'section': named('shellList'), 'bar': js('app.header'),
                         'rest': named('shellRest')}
                for name, part in parts.items():
                    left, top, w, h = rect(part)
                    for i in shown(lambda i: i.property('truncated') is not None and i.property('text'), part):
                        seen.add(name)
                        x, y, iw, ih = rect(i)
                        if iw and (x < left - 1 or x + iw > left + w + 1):
                            bad.append([scale, width, tab, name, 'outside', i.property('text')])
                        if i.property('truncated') and name in ('navigation', 'bar') or i.property('truncated') and \
                                i.parentItem() is not None and part is parts['section'] and y < 64:
                            bad.append([scale, width, tab, name, 'cut', i.property('text')])
                out.setdefault('label size', {})['%d %d' % (scale, width)] = sorted({
                    i.property('font').pixelSize() for i in shown(lambda i: i.objectName() == 'navigationLabel')})
                # the last entry of the navigation is in the window, below the others
                e = entries()
                if rect(e[3])[1] + rect(e[3])[3] > height or rect(e[2])[1] + rect(e[2])[3] > rect(e[3])[1]:
                    bad.append([scale, width, tab, 'navigation', 'no room', ''])
    js('Config.m3TextScale = 100')
    return dict(out, bad=bad, seen=sorted(seen))


def run():
    pump(60, lambda: page() is not None and js('app.stack.depth') == 1 and not js('app.stack.busy')
         and (args.get('no wallet') or js('app.stack.get(0).m3WalletRoot === true')))
    pump(1)
    close_dialogs()
    if args.get('no wallet'):
        for _ in range(3):
            js('app.activeDialogs.slice().forEach(function(d) { d.close() })')
            pump(0.5)
    window.requestActivate()
    assert pump(5, window.isActive)
    # a click that loads a page for the first time would hold the process
    window.kept = [js('app.loadPage(app.routes.%s)' % r) for r in (
        'wallets invoices receiveRequests txDetails walletDetails addresses addressDetails balanceDetails channelBackup '
        'channelBackupRestore lightningPaymentDetails networkOverview about preferences').split()]
    window.kept += [js("app.loadPage(Qt.resolvedUrl('%s.qml'))" % r) for r in (
        'SendPage', 'InvoicePage', 'ReceivePage', 'OfferPayPage', 'LnurlPayPage')]
    if args.get('dark'):
        js("Config.m3Theme = 'dark'")
    out, stopped = {}, ''
    for what in args['what']:
        try:
            out[what] = globals()[what](*args.get(what, []))
        except Exception:
            stopped += what + ': ' + traceback.format_exc()
        close_dialogs()
    said_ = [s for s in said if 'TypeError' in s or 'ReferenceError' in s or 'Binding loop' in s or 'Unable to assign' in s]
    return dict(out, said=said_, **({'stopped': stopped} if stopped else {}))


said = []
_warning = app.logger.warning
app.logger.warning = lambda *a, **k: said.append(str(a[0])[:300])
'''

_DRIVER = (_HARNESS.replace('gui = ElectrumGui(', _LANGUAGE.strip('\n'), 1) + _PARTS
           + base._DRIVER[base._DRIVER.index('\ntry:\n    result = run()'):])


def play(*what, desktop=True, timeout=280, **more):
    folder = tempfile.mkdtemp()
    args = dict(what=what, options={'desktop': True} if desktop else {}, **more)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', LANGUAGE='en', LANG='C.UTF-8', HOME=folder)
    try:
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, folder, json.dumps(args)], cwd=ROOT,
                              capture_output=True, text=True, timeout=timeout, env=env)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'the app failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'stopped' in out['result'] or out['crashes']:
        raise AssertionError(json.dumps(out, indent=1)[:6000].replace('\\n', '\n') + proc.stderr[-3000:])
    return out['result']


ROOT_PAGE = 'WalletMainView'
QUESTION = 'Close? Changes will not be saved.'


def together(*plays):
    """several processes of the app, two at a time"""
    with ThreadPoolExecutor(2) as pool:
        return [f.result() for f in [pool.submit(play, *what, **more) for what, more in plays]]


class _Cell(unittest.TestCase):

    maxDiff = None

    def quiet(self, *seen):
        for part in seen:
            self.assertEqual([], part['said'])   # no error of a binding or a handler


class TestSizes(_Cell):

    def test_the_panes(self):
        """[the navigation, the section, the right pane, its bar, the stack]: x, y, width of each, the pane with its height"""
        seen = play('sizes')
        self.quiet(seen)
        # window: navigation, section, right pane
        table = {'840': (80, 360, 400, 700), '853': (80, 360, 413, 533), '1024': (80, 415, 529, 700), '1093': (80, 440, 573, 614),
                 '1280': (80, 528, 672, 800), '1366': (80, 566, 720, 768), '1439': (80, 598, 761, 900),
                 '1440': (240, 528, 672, 900), '1920': (240, 800, 880, 1080), '2560': (240, 1440, 880, 1440),
                 '150 1260': (80, 519, 661, 700)}
        for name, (nav, listed, pane, height) in table.items():
            with self.subTest(window=name):
                x = nav + listed
                self.assertEqual([[0, 0, nav], [nav, 0, listed], [x, 0, pane, height], [x, 0, pane], [x, 64, pane]],
                                 seen['sizes'][name])
        # one pane: the window of a phone (its bar is higher with the large text)
        self.assertEqual([None, None, [0, 0, 839, 700], [0, 0, 839], [0, 64, 839]], seen['sizes']['839'])
        self.assertEqual([None, None, [0, 0, 1259, 700], [0, 0, 1259]], seen['sizes']['150 1259'][:4])

    def test_what_the_system_keeps_at_the_sides(self):
        """48 at the left, 24 at the right; [x, width]"""
        words = dict(zip(NAMES, WORDS['ar_SA']))
        wide, mirrored, phone = together((['sides'], {}), (['sides'], {'language': 'ar_SA', 'words': words}),
                                         (['sides'], {'desktop': False, 'android': True}))
        self.quiet(wide, mirrored, phone)
        # one pane: the navigation below, the stack, the notice
        for name, seen, window in (('computer', wide, 800), ('phone', phone, 800), ('phone', phone, 1024)):
            with self.subTest(name, window=window):
                between = [48, window - 48 - 24]
                self.assertEqual([[between], between, between], seen['sides'][str(window)])
        # wide: 1024 - 48 - 24 = 952, without the navigation 872; the pane 0.56 of that = 488
        pane = [48 + 80 + 384, 488]
        self.assertEqual([[], pane, pane, pane, pane, [48 + 80, 384], [48, 80]], wide['sides']['1024'])
        pane = [48, 488]
        self.assertEqual([[], pane, pane, pane, pane, [48 + 488, 384], [48 + 488 + 384, 80]], mirrored['sides']['1024'])


class TestRest(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.seen, cls.none = together((['rest'], {}), (['no_wallet'], {'no wallet': True}))

    def test_what_rests_beside_each_section(self):
        seen = self.seen['rest']
        self.quiet(self.seen)
        history, balance = ['history', 'History', False, ['HistoryTab']], ['balance', 'Wallet balance', False, ['BalanceDetailsPage']]
        self.assertEqual([*balance, 0], seen['empty wallet'])   # no operations yet; no buttons under the balance
        self.assertEqual(history, seen['the first operation'])
        # the tab, the title of its bar, the overflow button, what rests
        self.assertEqual([0, 'wallet_1', True, *history], seen['Wallet'])
        self.assertEqual([1, 'Channels', True, *history], seen['Channels'])
        self.assertEqual([2, 'History', True, *balance], seen['History'])
        self.assertEqual([3, 'Settings', True, *history], seen['Settings'])

    def test_an_operation_over_the_history(self):
        seen = self.seen['rest']
        self.assertEqual(0, seen['recent at rest'])
        # the section stays, and shows its last operations now
        self.assertEqual([[ROOT_PAGE, 'TxDetailsPage'], 0, False, 1], seen['a row of it'])
        # closed: the same history at the same place
        self.assertEqual([[ROOT_PAGE], 0, 'history', 'History', False, ['HistoryTab']], seen['closed'])

    def test_the_balance_opened_has_its_buttons(self):
        self.assertEqual([[ROOT_PAGE, 'BalanceDetailsPage'], 2], self.seen['rest']['the card'])

    def test_no_wallet(self):
        seen = self.none['no_wallet']
        self.quiet(self.none)
        self.assertEqual([['Wallets'], 'Wallets', 'about', 'About Platurum', False, ['AboutPage']], seen['at rest'])
        self.assertEqual(['Wallets', 'Settings'], seen['navigation'])
        self.assertEqual(['Wallets', 'SettingsPage'], seen['settings'])
        self.assertEqual(['Wallets'], seen['back'])
        # the field of the section, over the threshold and back: the focus, the text, the cursor
        self.assertEqual([[True, True, 'abc', 1], [False, True, 'abc', 1], [True, True, 'abc', 1]], seen['crossing'])


class TestCrossing(_Cell):

    def test_nothing_is_made_anew(self):
        out = play('crossing')
        self.quiet(out)
        seen, pages = out['crossing'], [ROOT_PAGE, 'SendPage']
        # wide or not and the pane; the pages; the same field: focus, text, cursor, seen; the section: seen, scrolled by; bars
        self.assertEqual([[True, 529], pages, True, 'bcrt1qab', 3, True, True, 0, 0], seen['wide'])
        self.assertEqual([[False, 700], pages, True, 'bcrt1qab', 3, True, False, 0, 0], seen['narrow'])
        self.assertEqual([[True, 529], pages, True, 'bcrXt1qab', 4, True, True, 0, 0], seen['wide again'])
        self.assertEqual([QUESTION], seen['asked'])
        # the page closed in the narrow window: the History as it stood, with the bar of a phone under it
        self.assertEqual([[ROOT_PAGE], True, 0, 2, 1], seen['the section, narrow'])


class TestClosing(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.widths = dict(zip((1024, 700), together(*((['closing'], {'closing': [w]}) for w in (1024, 700)))))

    def test_every_way_does_the_same(self):
        about, send = [ROOT_PAGE, 'AboutPage'], [ROOT_PAGE, 'SendPage']
        for width, seen in self.widths.items():
            self.quiet(seen)
            for way in ('esc', 'alt left', 'back', 'arrow'):
                with self.subTest(width=width, way=way):
                    self.assertEqual([about, [ROOT_PAGE],                      # the page on top, one at a time
                                      [[QUESTION], 'No', send],                # something is typed: asked first
                                      [[], send, 'bcrt1qab'],                  # «No»: as it was
                                      [[], [ROOT_PAGE]]], seen['closing'][way])

    def test_esc(self):
        about = [ROOT_PAGE, 'AboutPage']
        for width, seen in self.widths.items():
            with self.subTest(width=width):
                self.assertEqual(about, seen['closing']['held'])               # one of two pages, however long it is held
                self.assertEqual([[], about], seen['closing']['a window over it'])
                self.assertEqual([0, about], seen['closing']['the menu over it'])
                self.assertEqual([[], [ROOT_PAGE]], seen['closing']['nothing open'])

    def test_the_second_click(self):
        for width, seen in self.widths.items():
            with self.subTest(width=width):
                # the first opens a page, the second does not reach it; a click later does
                self.assertEqual([[3, 0], [3, 1]], seen['closing']['double click'])
                self.assertEqual([ROOT_PAGE, 'AboutPage'], seen['closing']['double click on the arrow'])

    def test_the_second_click_after_a_window_or_a_menu(self):
        out = play('second_clicks')
        self.quiet(out)
        about, network, operation = ([ROOT_PAGE, p] for p in ('AboutPage', 'NetworkPage', 'TxDetailsPage'))
        self.assertEqual({
            '«Yes», the pane under it': [ROOT_PAGE],           # an operation of the History is under it
            '«Yes», the section': [ROOT_PAGE, 0],              # the navigation, pressed as fast: the tab stays
            '«No», the section': [ROOT_PAGE, 'SendPage', 0],   # (no page changes)
            'the menu, a row under it': about,                 # an operation, too
            'the menu, a button under it': network,            # «Send»
            'the menu, the section': [ROOT_PAGE, 3],           # the tab it opened; no page changes
            # the entry that was pressed, not the next one
            '«Network», at once': [network, 0, []], '«Settings», at once': [[ROOT_PAGE], 3, []],
            '«About», at once': [about, 0, []],
            '«Yes», later': operation, 'the menu, later': operation,
            'the word': 'beans',
        }, out['second_clicks'])

    def test_what_was_typed_to_pay_an_offer_or_a_request(self):
        """[the question, the page that is there]"""
        out = play('typed')
        self.quiet(out)
        for kind, page in (('offer', 'OfferPayPage'), ('lnurl', 'LnurlPayPage')):
            closed, asked = [[], []], [[QUESTION], [page]]
            with self.subTest(kind):
                self.assertEqual({
                    'nothing': closed, 'the amount': asked, 'its own amount': closed, 'a note': asked,
                    'sent': closed, 'refused': asked, 'paid': closed,
                    'declined': [[page], 'started ' + kind, '7000'],   # the field has the focus again: no groups of digits
                }, out['typed'][kind])


class TestStarted(_Cell):

    def test_an_action_from_elsewhere_takes_nothing_away(self):
        amount = '7\u00a0000'   # typed as 7000; the field groups the digits
        kinds = {'send': ('SendPage', 'bcrt1qab'), 'on-chain': ('InvoicePage', None), 'lightning': ('InvoicePage', amount),
                 'offer': ('OfferPayPage', amount), 'lnurl': ('LnurlPayPage', amount),
                 'restore': ('ChannelBackupRestorePage', None), 'name': ('WalletDetailsPage', 'other'),
                 'label': ('AddressDetailsPage', 'coffee'), 'payment label': ('LightningPaymentPage', 'coffee')}
        opens = {'row': 'TxDetailsPage', 'menu': 'AddressesPage', 'menu, network': 'NetworkPage', 'chip': 'NetworkPage',
                 'request': 'ReceivePage'}
        names = list(kinds)
        parts = together(*((['started'], {'started': [names[i:i + 2]]}) for i in range(0, len(names), 2)))
        self.quiet(*parts)
        seen = {k: v for part in parts for k, v in part['started'].items()}
        for kind, (page, text) in kinds.items():
            for action, opened in opens.items():
                with self.subTest(started=kind, action=action):
                    # over it; closed: the very page, with its text, and no question was asked
                    self.assertEqual([[ROOT_PAGE, page, opened], [ROOT_PAGE, page], 'started ' + kind, text, []],
                                     seen['%s: %s' % (kind, action)])
            with self.subTest(started=kind, action='navigation'):
                self.assertEqual([1, [ROOT_PAGE, page], 'started ' + kind, text], seen[kind + ': navigation'])
        # the page of the recipient under another one is PaymentFlow's again: the invoice takes its place
        self.assertEqual([ROOT_PAGE, 'InvoicePage'], seen['the recipient goes on'])

    def test_nor_a_payment_that_is_under_way(self):
        kinds, actions = ['in flight', 'routing', 'broadcast'], {'row': 'TxDetailsPage', 'menu': 'AddressesPage'}
        parts = together(*((['started'], {'started': [[kind], list(actions)]}) for kind in kinds))
        self.quiet(*parts)
        for kind, part in zip(kinds, parts):
            for action, opened in actions.items():
                with self.subTest(started=kind, action=action):
                    self.assertEqual([[ROOT_PAGE, 'InvoicePage', opened], [ROOT_PAGE, 'InvoicePage'], 'started ' + kind, None,
                                      []], part['started']['%s: %s' % (kind, action)])
            with self.subTest(started=kind, action='navigation'):
                self.assertEqual([1, [ROOT_PAGE, 'InvoicePage'], 'started ' + kind, None],
                                 part['started'][kind + ': navigation'])


def in_both(scene, timeout=280):
    """[(the width of the window, what the scene saw there)]: a wide one and a narrow one"""
    widths = (1024, 700)
    return list(zip(widths, together(*(([scene], {scene: [w], 'timeout': timeout}) for w in widths))))


# a page of an invoice: [whom it pays, the amounts on it, what the window of «Pay...» asks to confirm]
X_700, X_7000, Y_300 = [['X'], ['700'], ['X', 700]], [['X'], ['7000'], ['X', 7000]], [['Y'], ['300'], ['Y', 300]]


class TestTwoInvoices(_Cell):

    def test_never_the_recipient_of_one_with_the_amount_of_the_other(self):
        """700 is typed for X, then another payment comes, over a page that is looked at or over X itself; then each page on
        the way back: the invoice of a page is its own, X comes back with its 700"""
        no_amount = [['Y'], [], None]
        # an offer and a request ask for an amount: nothing, and the smallest one
        invoice, offer, service = [['an invoice'], [], None], [['the offer'], [], None], [['the service'], ['100'], None]
        listed = 'InvoicesPage'
        for width, part in in_both('two_invoices', timeout=500):
            self.quiet(part)
            seen = part['two_invoices']
            with self.subTest(width=width):
                self.assertEqual(X_700, seen['X'])
            for name, page, new in (('a link', 'InvoicePage', no_amount), ('a scan', 'InvoicePage', no_amount),
                                    ('a Lightning invoice', 'InvoicePage', invoice), ('an LNURL', 'LnurlPayPage', service),
                                    ('an offer', 'OfferPayPage', offer)):
                with self.subTest(width=width, second=name):
                    self.assertEqual([[ROOT_PAGE, 'InvoicePage', 'AboutPage', page], [new, 'AboutPage', X_700, ROOT_PAGE]],
                                     seen[name])
            # Y with an amount of its own, 300: that is what the window asks to confirm, never the 700 of X
            with self.subTest(width=width, second='of 300, the window resized and back'):
                self.assertEqual([[Y_300, Y_300, Y_300], [Y_300, 'AboutPage', X_700, ROOT_PAGE]],
                                 seen['of 300, the window resized'])
            with self.subTest(width=width, second='of 300, the cursor is in the amount of X'):   # it takes the place of X
                self.assertEqual([Y_300, ROOT_PAGE], seen['of 300, over the field of X'])
            with self.subTest(width=width, second='of 300, X is being sent'):   # (a stand-in: nothing was sent)
                self.assertEqual([Y_300, 'AboutPage', [['X'], ['20000'], ['X', 20000]], ROOT_PAGE],
                                 seen['of 300, X is being sent'])
            for name, first in (('offer', [['the offer'], ['7000'], None]), ('lnurl', [['the service'], ['7000'], None])):
                with self.subTest(width=width, first=name):
                    self.assertEqual([no_amount, 'AboutPage', first, ROOT_PAGE], seen['a link over the ' + name])
            saved_x = [['X'], ['500'], ['X', 500]]
            with self.subTest(width=width, second='from the list'):
                self.assertEqual([[ROOT_PAGE, listed, 'InvoicePage', listed, 'InvoicePage'],
                                  [[['Y'], ['900'], ['Y', 900]], listed, saved_x, listed, ROOT_PAGE]], seen['two saved ones'])
            with self.subTest(width=width, second='of 300, over a saved one'):
                self.assertEqual([[[ROOT_PAGE, 'InvoicePage', listed, 'InvoicePage', 'InvoicePage'], Y_300, Y_300, Y_300],
                                  [Y_300, saved_x, listed, X_700, ROOT_PAGE]], seen['of 300, over a saved one'])
            if width == 1024:
                with self.subTest(second='the button «Send»'):   # no second one: X is shown
                    self.assertEqual([[ROOT_PAGE, 'InvoicePage'], [X_700, ROOT_PAGE]], seen['«Send»'])


class TestMoreLinks(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.widths = in_both('more_links')

    def test_a_refused_link_changes_nothing(self):
        for width, part in self.widths:
            self.quiet(part)
            for link in ('another network', 'no address'):
                with self.subTest(width=width, link=link):
                    self.assertEqual([['Error'], [ROOT_PAGE, 'InvoicePage'], [X_7000, ROOT_PAGE]], part['more_links'][link])
                with self.subTest(width=width, link=link, over_x='a page'):
                    self.assertEqual([['Error'], [ROOT_PAGE, 'InvoicePage', 'AboutPage'], ['AboutPage', X_7000, ROOT_PAGE]],
                                     part['more_links'][link + ', a page over X'])

    def test_three_invoices(self):
        """700 typed for X, 400 for Y, and Z asks for 300"""
        y, z = [['Y'], ['400'], ['Y', 400]], [['Z'], ['300'], ['Z', 300]]
        two = [ROOT_PAGE, 'InvoicePage', 'AboutPage', 'InvoicePage']
        for width, part in self.widths:
            seen = part['more_links']
            with self.subTest(width=width):
                self.assertEqual([[[*two, 'NetworkPage', 'InvoicePage'], z, z, z],
                                  [z, 'NetworkPage', y, 'AboutPage', X_700, ROOT_PAGE]], seen['three'])
            # a page is looked at over Y: it goes, Y is shown, X stays under it
            for name in ('three, «Send»', 'three, the navigation') if width == 1024 else ('three, «Send»',):
                with self.subTest(name, width=width):
                    self.assertEqual([two, [y, 'AboutPage', X_700, ROOT_PAGE]], seen[name])


class TestPaymentWindow(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.widths = in_both('payment_windows')

    def test_the_window_and_its_page_stay(self):
        """«Confirm Payment» of X is open, or has only begun to open"""
        window, x = [['Confirm Payment', 'X', 700]], [ROOT_PAGE, 'InvoicePage']
        for width, part in self.widths:
            self.quiet(part)
            acts = {'«Send»': x, 'the window resized': x}
            if width == 1024:
                acts.update({'the navigation': x, 'a page of the menu': [*x, 'AboutPage'],
                             'a page of the menu, the navigation': x})
            for name, there in acts.items():
                for when in ('', ', it is opening'):
                    with self.subTest(name + when, width=width):
                        self.assertEqual([[window, there], X_700], part['payment_windows'][name + when])

    def test_back_closes_the_window_that_is_opening(self):
        """not the page under it. Alt+Left does nothing while a window is there"""
        for width, part in self.widths:
            for way, windows in (('back', []), ('Esc', []), ('Alt+Left', [['Confirm Payment', 'X', 700]])):
                with self.subTest(way, width=width):
                    self.assertEqual([windows, [ROOT_PAGE, 'InvoicePage'], X_700],
                                     part['payment_windows'][way + ', it is opening'])

    def test_nor_the_page_that_came_over_it(self):
        for width, part in self.widths:
            with self.subTest(width=width):
                self.assertEqual([True, [], [ROOT_PAGE, 'InvoicePage*', 'InvoicePage'], [Y_300, ROOT_PAGE]],
                                 part['payment_windows']['back, it is opening, Y over X'])

    def test_when_nothing_is_left_to_finish(self):
        window = [['Confirm Payment', 'X', 700]]
        x_and_paid = [ROOT_PAGE, 'InvoicePage*', 'InvoicePage']
        for width, part in self.widths:
            seen = part['payment_windows']
            with self.subTest('X was paid by another device', width=width):   # [so says its status, started all the same]
                self.assertEqual([True, True, [window, [ROOT_PAGE, 'InvoicePage']]], seen['paid elsewhere'])
            # the page of X closes when it is reached: the one over it stays, or another one takes its place
            paid = [[], ['1000'], None]
            for name, there, back in (
                    ('the navigation', x_and_paid, [paid, ROOT_PAGE]),
                    ('a page of the menu', [ROOT_PAGE, 'InvoicePage*', 'AboutPage'], ['AboutPage', ROOT_PAGE])
                    ) if width == 1024 else (('the window resized', x_and_paid, [paid, ROOT_PAGE]),):
                with self.subTest(name, width=width, over_x='an invoice that is paid'):
                    self.assertEqual([[window, x_and_paid], [window, there], back], seen[name + ', a paid one over X'])

    def test_another_wallet(self):
        for width, part in self.widths:
            with self.subTest(width=width):
                self.assertEqual([[], [ROOT_PAGE]], part['payment_windows']['another wallet'])   # neither of them


class TestSavedInvoices(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.out = play('saved_ones', timeout=500)
        cls.seen = cls.out['saved_ones']

    def test_one_that_is_looked_at_is_not_started(self):
        self.quiet(self.out)
        page = [ROOT_PAGE, 'InvoicesPage', 'InvoicePage']
        for name, there in {
                'three looked at': [page, [['Z'], ['300'], ['Z', 300]]],   # each takes the place of the one before
                '«Send»': [*page, 'SendPage'],
                'the navigation': [ROOT_PAGE],
                'a row': [ROOT_PAGE, 'TxDetailsPage'],
                'its payment window closed again': [ROOT_PAGE]}.items():
            with self.subTest(name):
                self.assertEqual(there, self.seen[name])

    def test_what_was_typed_or_is_being_paid_stays(self):
        page = [ROOT_PAGE, 'InvoicesPage', 'InvoicePage']
        for name, there in {
                'a label typed': [page, 'beans', 'coffee', page, 'coffee', page, 'coffee'],
                'an amount typed': [page, X_700],
                'its payment window': [[['Confirm Payment', 'Y', 900]], page],
                # sent: the page of the invoice closes
                'being sent, then sent': [[], page, page[:2], [[['Y', 900]]]],
                '«Save»': [page[:2], X_700],
                'kept there, by a link': [True, [ROOT_PAGE, 'InvoicePage']]}.items():
            with self.subTest(name):
                self.assertEqual(there, self.seen[name])


class TestPaidUnderAnotherPage(_Cell):

    def test_it_is_not_offered_again(self):
        """the wallet has not heard of the transaction yet: to it X is unpaid"""
        about = [ROOT_PAGE, 'InvoicePage', 'AboutPage']
        x_and_y = [ROOT_PAGE, 'InvoicePage*', 'InvoicePage']
        window = [['Confirm Payment', 'X', 700]]
        for width, part in in_both('paid_under'):
            self.quiet(part)
            seen = part['paid_under']
            with self.subTest('«Send»', width=width):
                self.assertEqual([[[[], about], True,                                        # being sent: X is there
                                   [[], [ROOT_PAGE, 'InvoicePage*', 'AboutPage']], False],   # sent
                                  [*about, 'SendPage'], ['SendPage', 'AboutPage', ROOT_PAGE]], seen['«Send»'])
            with self.subTest('back', width=width):
                self.assertEqual(['AboutPage', ROOT_PAGE], seen['back'])
            if width == 1024:
                with self.subTest('the navigation'):
                    self.assertEqual([ROOT_PAGE], seen['the navigation'])
                with self.subTest('a row'):
                    self.assertEqual([ROOT_PAGE, 'TxDetailsPage'], seen['a row'])
                with self.subTest('the navigation, while it is being sent'):
                    self.assertEqual([[], x_and_y, [ROOT_PAGE], [], [ROOT_PAGE]],
                                     seen['the navigation, while it is being sent'])
            # and once it was sent; the window closed, «Send»; the way back
            with self.subTest('a link while it is being sent', width=width):
                self.assertEqual([[window, x_and_y], [window, x_and_y], x_and_y, [Y_300, ROOT_PAGE]], seen['Y over it'])
            with self.subTest('a link while Lightning is on its way', width=width):
                self.assertEqual([x_and_y, x_and_y, [Y_300, ROOT_PAGE]], seen['Lightning, Y over it'])
            with self.subTest('what was sent', width=width):
                self.assertEqual([[['X', 700]]] * (6 if width == 1024 else 3), seen['sent'])


class TestPlaces(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.out = play('places')
        cls.seen = cls.out['places']

    def test_from_the_section(self):
        self.quiet(self.out)
        self.assertEqual([[ROOT_PAGE, 'TxDetailsPage'], ''], self.seen['row, row'])   # another page, in its place
        self.assertEqual([ROOT_PAGE, 'NetworkPage'], self.seen['row, chip'])
        self.assertEqual([ROOT_PAGE, 'AboutPage'], self.seen['row, menu'])
        self.assertEqual([ROOT_PAGE], self.seen['row, navigation'])
        self.assertEqual([2, [ROOT_PAGE]], self.seen['«All»'])   # the History by the button of the «Wallet»
        self.assertEqual([ROOT_PAGE, 'SendPage', 'TxDetailsPage'], self.seen['over a started one, twice'])

    def test_from_the_pane(self):
        self.assertEqual([ROOT_PAGE, 'AddressesPage', 'AddressDetailsPage'], self.seen['from the pane'])
        self.assertEqual([ROOT_PAGE, 'TxDetailsPage'], self.seen['then from the section'])

    def test_one_page_of_a_request(self):
        self.assertEqual([ROOT_PAGE, 'ReceivePage'], self.seen['four requests'])
        self.assertEqual([[ROOT_PAGE, 'RequestsPage', 'ReceivePage'], True], self.seen['three from their list'])
        # never at the cost of what was started over the first one
        self.assertEqual([ROOT_PAGE, 'ReceivePage', 'SendPage', 'ReceivePage'], self.seen['a request, a started page, a request'])

    def test_payments(self):
        # PaymentFlow puts its pages where it does on a phone
        self.assertEqual([ROOT_PAGE, 'TxDetailsPage', 'InvoicePage'], self.seen['an invoice over a transaction'])
        # paid: nothing is left to finish
        self.assertEqual(False, self.seen['a paid invoice'])
        self.assertEqual([ROOT_PAGE, 'TxDetailsPage'], self.seen['a paid invoice, a row'])
        self.assertEqual([True, True, False], self.seen['a paid offer'])

    def test_the_button_that_sends(self):
        """one payment at a time: the one that is there is shown"""
        send = [ROOT_PAGE, 'SendPage']
        self.assertEqual([send, True], self.seen['«Send» twice'])
        self.assertEqual([send, True], self.seen['«Send», nothing typed'])
        self.assertEqual([send, 'the one', 'bcrt1qab', True], self.seen['«Send», a recipient typed'])
        # the name of the wallet typed over it is not thrown away either
        self.assertEqual([[*send, 'WalletDetailsPage'], 'started name', 'other', []], self.seen['«Send», more started over it'])
        # nothing is under way there: a new one
        self.assertEqual([ROOT_PAGE, 'InvoicePage', 'SendPage'], self.seen['«Send», an invoice paid'])
        # a refused link changes nothing of the invoice under it: that is still to be paid
        self.assertEqual(['Error'], self.seen['a link refused'])
        self.assertEqual([ROOT_PAGE, 'InvoicePage'], self.seen['«Send» after it'])

    def test_where_the_person_acts(self):
        self.assertEqual({'the bar of the page': 'pane', 'the page': 'pane', 'the section': 'list',
                          'the bar of the section': 'list', 'the navigation': 'list'}, self.seen['a press'])
        # a press in a window over the pane is none in the pane, nor is the focus that comes back
        self.assertEqual([True, 'list'], self.seen['a window opened from the section'])
        self.assertEqual('list', self.seen['and closed'])
        self.assertEqual(['the window', 'pane', 'list'], self.seen['the focus comes back'])
        # the focus moved by the keys
        self.assertEqual(['pane', 'list'], self.seen['the focus'])

    def test_tab_leaves_the_field_of_the_recipient(self):
        self.assertEqual(['Paste', 'bcrt1qab'], self.seen['tab'])
        self.assertEqual(True, self.seen['tab back'])


class TestMenu(_Cell):

    PHONE = ['Wallets', 'Wallet details', 'Addresses/Coins', 'Invoices', 'Requests', 'Sign/Verify Message', 'Sweep key(s)',
             'Network', 'Settings', 'About']

    def test_on_a_computer(self):
        out = play('menu')
        self.quiet(out)
        seen = out['menu']
        self.assertEqual([[text, True] for text in self.PHONE[:5] + ['Channel backup'] + self.PHONE[5:] + ['Quit']], seen['items'])
        # 8 from the end of the section, which ends at 80 + 415, and 8 over the lower edge of its bar, 64; 8 above its list
        self.assertEqual([415, 80 + 415 - 8, 64 - 8 + 8], seen['place'])
        self.assertEqual([ROOT_PAGE, 'ChannelBackupPage'], seen['backup'])
        self.assertEqual([3, [ROOT_PAGE]], seen['settings'])
        self.assertEqual([['Close Platurum?'], 'No'], seen['quit'])
        # under the bar, not below the window, all of them, none lower than its text
        self.assertEqual([True, True, 12, True], seen['the menu at 853'])
        self.assertEqual([True, True, 12, True], seen['the menu at 150'])
        self.assertEqual(1, seen['narrow, settings'])


class TestAWideAndroid(_Cell):

    def test_it_is_a_phone(self):
        out = play('phone', desktop=False, android=True)
        self.quiet(out)
        seen = out['phone']
        for width in (480, 1000):
            with self.subTest(width=width):
                # isAndroid(); neither a computer nor wide, no shell; the bar, the stack; one navigation, below; «Recent»
                self.assertEqual([True, [False, False, True], [0, 0, width], [0, 64, width], 1, 0, 1], seen[str(width)])
        self.assertEqual([1, 2, 3, 0], seen['the bar'])                     # each tab by its button
        self.assertEqual([ROOT_PAGE, 'NetworkPage'], seen['on the root'])   # in the place of the page above the root
        self.assertEqual([ROOT_PAGE, 'NetworkPage'], seen['esc'])           # nothing to a phone
        self.assertEqual(0, seen['settings'])                               # no overflow button there
        self.assertEqual(TestMenu.PHONE, seen['menu'])
        self.assertEqual([10, True], seen['the menu shrinks away'])         # (on a computer it is gone at once)
        self.assertEqual([[], [ROOT_PAGE]], seen['typed, back'])            # and no question
        self.assertEqual([[], ['Wallets'], ['other']], seen['a new name'])  # the same, and the file of the wallet has it


class TestWallets(_Cell):

    def test_another_wallet(self):
        out = play('wallets')
        self.quiet(out)
        seen, send = out['wallets'], [ROOT_PAGE, 'SendPage']
        self.assertEqual(['wallet_1', 0, send, 'bcrt1qab'], seen['the one that is open'])
        self.assertEqual([['Open another wallet? What you typed will be lost.'], 'No', 'wallet_1'], seen['another: asked'])
        self.assertEqual([[], 'wallet_1', [*send, 'Wallets']], seen['declined'])
        self.assertEqual('bcrt1qab', seen['still there'])
        self.assertEqual(['wallet_2', [ROOT_PAGE], 0, 'wallet_2'], seen['taken'])
        self.assertEqual([[], 'wallet_1', [ROOT_PAGE]], seen['nothing typed'])
        self.assertEqual(['wallet_2', [ROOT_PAGE]], seen['under other pages'])
        # another name
        details = [*send, 'WalletDetailsPage']
        self.assertEqual([['Rename the wallet? What you typed on other pages will be lost.'], 'No', 'wallet_2'],
                         seen['a new name: asked'])
        self.assertEqual([[], 'wallet_2', details, 'other'], seen['a new name: declined'])
        self.assertEqual([[], ['Wallets'], [False, True]], seen['a new name'])       # the file of the wallet, too
        self.assertEqual([[], ['Wallets'], True], seen['only the name typed'])       # no question


class TestAPasswordBesideSettings(_Cell):

    def test_the_row_follows(self):
        """«Request authentication for payments»: [may it be pressed, is it on, the pages]: only with a password"""
        out = play('password')
        self.quiet(out)
        details = ['WalletDetailsPage']
        # none; set; taken away, nothing told of it yet; the page closed
        self.assertEqual([[False, False, details], [True, False, details], [True, False, details], [False, False, []]],
                         out['password'])


class TestWords(_Cell):

    def test_the_navigation_in_every_language(self):
        """each word whole, not smaller than 11, inside its entry; Tamil is left out: the machine of the tests has no letters
        of it, and the boxes drawn instead are wider"""
        languages = {k: v for k, v in WORDS.items() if k != 'ta_IN'}
        seen = play('words_of_the_rail', words=languages)
        self.quiet(seen)
        self.assertEqual({'languages': 33}, seen['words_of_the_rail'])

    def test_the_whole_window(self):
        """Arabic: mirrored, in the dark theme; Armenian and Chinese: the longest words"""
        runs = [('ar_SA', True), ('hy_AM', False), ('zh_CN', False)]
        parts = together(*((['fits'], {'language': language, 'dark': dark, 'words': dict(zip(NAMES, WORDS[language]))})
                           for language, dark in runs))
        self.quiet(*parts)
        for (language, dark), part in zip(runs, parts):
            seen = part['fits']
            with self.subTest(language=language):
                self.assertEqual((language == 'ar_SA', dark), (seen['mirrored'], seen['dark']))
                self.assertEqual([True, True, True, True, False, False, True, True],
                                 [seen['%d %d' % (s, w)] for s in (100, 150) for w in (853, 1024, 1366, 1920)])
                self.assertEqual(['bar', 'navigation', 'rest', 'section'], seen['seen'])
                self.assertEqual([], seen['bad'])
        # the mirrored window: the pane at the left, the section, the navigation at the right
        self.assertEqual([[944, 0, 80], [529, 0, 415], [0, 0, 529, 700], [0, 0, 529], [0, 64, 529]],
                         parts[0]['fits']['geometry']['100 1024'])


# Where each screen stands in a wide window. 'section': at the left; 'pane': a page of the stack; 'form': over the whole right
# pane; 'window': in the middle; 'in the wizard': a page of that window; 'side': a sheet beside the pane it explains; 'at its
# button': a menu; 'whole window'; '': no screen of its own (a part of others, what windows are made of, no picture at all);
# 'phone': never seen on a computer
PLACES = {
    'section': 'HomeTab ChannelsTab HistoryTab SettingsTab WalletMainView Wallets',
    'pane': """AboutPage AddressDetailsPage AddressHistoryPage AddressesPage BalanceDetailsPage ChannelBackupPage
        ChannelBackupRestorePage ChannelDetailsPage InvoicePage InvoicesPage LightningPaymentPage LnurlPayPage NetworkPage
        OfferPayPage ReceivePage RequestsPage SendPage SettingsPage TxDetailsPage WalletDetailsPage NotificationPopup""",
    'form': """BumpFeeDialog CancelTxDialog CloseChannelDialog ConfirmTxDialog CpfpDialog ExportTxDialog
        ImportAddressesKeysDialog LnurlAuthWordsDialog NostrConfigDialog NostrSwapServersDialog OpenChannelDialog
        ProxyConfigDialog ScanDialog ServerConfigDialog ShareDialog SignVerifyMessageDialog SwapDialog SweepDialog""",
    'window': """BIP39RecoveryDialog ChannelBackupRestoreDialog ChannelOpenProgressDialog HelpDialog LnurlAuthDialog
        LnurlWithdrawDialog LoadingWalletDialog MessageDialog NewWalletWizard OpenWalletDialog OtpDialog PasswordDialog
        ReceiveRequestDialog ServerConnectWizard TermsOfUseWizard wizard/Wizard controls/M3IconThemeDialog
        controls/M3OptionsDialog psbt_nostr/PsbtReceiveDialog""",
    'in the wizard': """wizard/CosignerHeader wizard/WCConfirmExt wizard/WCConfirmSeed wizard/WCCosignerKeystore
        wizard/WCCreateSeed wizard/WCEnterExt wizard/WCHaveMasterKey wizard/WCHaveSeed wizard/WCImport wizard/WCKeystoreType
        wizard/WCMultisig wizard/WCProxyConfig wizard/WCScriptAndDerivation wizard/WCServerConfig wizard/WCTermsOfUseRequest
        wizard/WCWalletName wizard/WCWalletPassword wizard/WCWalletType wizard/WCWelcome wizard/WizardComponent
        trustedcoin/ChooseSeed trustedcoin/Disclaimer trustedcoin/KeepDisable trustedcoin/ShowConfirmOTP trustedcoin/Terms""",
    'side': 'BackupPlaceSheet ChannelBackupSheet CurrencySheet ExplainMoneySheet SavedStateChoiceSheet WhatsNewSheet',
    'whole window': 'ExceptionDialog StartupError main',
    'phone': 'FullLogConsentDialog ShareLogDialog UnusedAppCard',
    '': """ChannelBackupRestoreResult M3IconCatalogue M3Routes M3Theme PaymentFlow TxAmountRow TxDialogButtonBar TxIoSection
        psbt_nostr/main controls/M3BottomSheet controls/M3Dialog controls/M3DialogBase controls/M3FullScreenDialog
        controls/M3Menu""",
}
# the windows and menus written inside another file with what windows are made of, in their order there
INSIDE = {
    'AddressDetailsPage': ['at its button'], 'ChannelDetailsPage': ['at its button'], 'TxDetailsPage': ['at its button'],
    'WalletDetailsPage': ['at its button'], 'ChannelBackupPage': ['window'], 'ChannelBackupRestorePage': ['window', 'window'],
    'ExceptionDialog': ['whole window'], 'OfferPayPage': ['window'], 'SettingsTab': ['window', 'window', 'window'],
    'main': ['at its button'],
}
WINDOWS_OF_QT = {'ApplicationWindow', 'Dialog', 'Drawer', 'FileDialog', 'FolderDialog', 'Menu', 'Popup', 'Window'}


class TestTheMapOfPlaces(unittest.TestCase):

    maxDiff = None

    def test_every_screen_has_a_place(self):
        """linter (reads the product's files as text): every page, every file that is a window, every window inside a file"""
        texts = {}
        for path in glob.glob(os.path.join(M3, '**', '*.qml'), recursive=True):
            texts[os.path.relpath(path, M3)[:-4]] = path
        for path in glob.glob(os.path.join(ROOT, 'electrum', 'plugins', '*', 'qml_m3', '*.qml')):
            texts[path.split(os.sep)[-3] + '/' + os.path.basename(path)[:-4]] = path
        for name, path in texts.items():
            with open(path, encoding='utf-8') as f:
                texts[name] = re.sub(r'//.*', '', re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S))
        roots = {name: re.search(r'^(\w+)\s*\{', text, re.M)[1] for name, text in texts.items()}
        last = lambda name: name.split('/')[-1]
        # a file with a window for its root is a type of windows, and so on
        windows, more = set(), set(WINDOWS_OF_QT)
        while more != windows:
            windows = set(more)
            more |= {last(name) for name, root in roots.items() if root in windows}
        placed = {name: place for place, names in PLACES.items() for name in names.split()}
        # of the parts that pages are made of, only the windows and what is a page all the same
        screens = [name for name in texts if not name.startswith(('controls/', 'desktop/')) or last(name) in windows
                   or roots[name] == 'M3Page' or re.search('Dialog|Sheet', name)]
        self.assertEqual(sorted(placed), sorted(screens))
        bare = windows - {last(name) for name, place in placed.items() if place}
        inside = {}
        for name, text in texts.items():
            count = len(re.findall(r'\b(?:%s)\s*\{' % '|'.join(sorted(bare)), text)) - (roots[name] in bare)
            if count:
                inside[name] = count
        self.assertEqual({name: len(places) for name, places in INSIDE.items()}, inside)


if __name__ == '__main__':
    unittest.main()
