"""Platurum on a computer: the wide window - the navigation, the section and the right pane side by side.

The REAL app in a process of its own (the harness of test_qml_desktop_base: the real Daemon, ElectrumGui and main.qml over a
regtest wallet, offscreen Qt, no network), here with a history of incoming transactions made up in the process. The mouse and
the keys are Qt's own events. Stand-ins: the offer and the LNURL request reach the app by the signal of the parser that
resolves them (no service is asked); isAndroid() is made true for the wide phone.

- TestSizes, TestRest, TestCrossing, TestClosing, TestStarted, TestPlaces, TestMenu, TestWallets: a computer.
- TestAWideAndroid: the same window where isAndroid() is true: a phone.
- TestWords: every language of the catalog in the navigation; the window in Arabic, dark, with the text at 150 %, and in the
  languages with the widest words: nothing is cut.
- TestTheMapOfPlaces: a linter (it reads the product's files as text): every screen has a place in a wide window.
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
import faulthandler
import gc
from types import SimpleNamespace
from unittest import mock
if os.environ.get('CELL_DUMP'):
    faulthandler.dump_traceback_later(int(os.environ['CELL_DUMP']))
from electrum.bitcoin import address_to_script
from electrum.bolt12 import BOLT12Offer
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
    pump(0.3)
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


def receive_coins(count):
    """incoming transactions, 1000 sat and more each"""
    w = wallet()
    w.adb.is_up_to_date = lambda: True
    w.is_up_to_date = lambda: True
    for n in range(count):
        script = address_to_script(w.get_receiving_addresses()[0])
        tx = Transaction((bytes.fromhex('02000000' '01') + bytes([1, n]) * 16 + bytes(4) + b'\0' + b'\xff' * 4 + b'\x01'
                          + (1000 + n).to_bytes(8, 'little') + bytes([len(script)]) + script + bytes(4)).hex())
        assert w.adb.add_transaction(tx, allow_unrelated=False)
    app.daemon.currentWallet.historyModel.initModel(True)
    util.trigger_callback('wallet_updated', w)
    pump(1)
    return list(w.get_full_history().keys())


def open_view(route, props='{}', source='pane'):
    js("app.shell && (app.shell.source = '%s')" % source)
    js('app.pushPage(app.routes.%s, %s)' % (route, props))
    pump(0.1)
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


TYPED = {'send': 'bcrt1qab', 'lightning': '7000', 'offer': '7000', 'lnurl': '7000', 'name': 'other', 'label': 'coffee',
         'payment label': 'coffee'}


def start(kind):
    """something the person has not ended, in the right pane; what they typed is TYPED[kind]"""
    if kind == 'send':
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
    pump(0.3)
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


def started(kinds):
    out = {}
    receive_coins(5)
    size(1024)
    app.daemon.currentWallet.deleteExpiredRequests()
    for kind in kinds:
        for name, act in ACTIONS.items():
            home()
            start(kind)
            act()
            seen = [stack()]
            key(ESC)
            pump(0.2)
            seen += [stack(), page().objectName(), text_of(kind), titles()]
            out['%s: %s' % (kind, name)] = seen
        home()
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
    key(TAB)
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


def wallets():
    out = {}
    size(1024)
    second = os.path.join(os.path.dirname(path), 'wallet_2')
    restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=second,
                             config=config, gap_limit=2)['wallet'].save_db()
    js('Daemon.availableWallets.reload()')
    pump(0.3)
    name = lambda: js('Daemon.currentWallet.name')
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
    key(ESC)
    pump(0.4)
    start('send')
    js('app.goBack()')
    pump(0.6)
    still()
    out['typed, back'] = [titles(), stack()]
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


class TestRest(_Cell):

    @classmethod
    def setUpClass(cls):
        cls.seen, cls.none = together((['rest'], {}), (['no_wallet'], {'no wallet': True}))

    def test_what_rests_beside_each_section(self):
        seen = self.seen['rest']
        self.quiet(self.seen)
        history, balance = ['history', 'History', False, ['HistoryTab']], ['balance', 'Wallet balance', False, ['BalanceDetailsPage']]
        self.assertEqual([*balance, 0], seen['empty wallet'])   # no operations yet; no buttons under the balance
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
        self.assertEqual([[ROOT_PAGE, 'SendPage'], True], self.seen['«Send» twice'])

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
        self.assertEqual([ROOT_PAGE, 'NetworkPage'], seen['on the root'])   # in the place of the page above the root
        self.assertEqual([ROOT_PAGE, 'NetworkPage'], seen['esc'])           # nothing to a phone
        self.assertEqual(0, seen['settings'])                               # no overflow button there
        self.assertEqual(TestMenu.PHONE, seen['menu'])
        self.assertEqual([[], [ROOT_PAGE]], seen['typed, back'])            # and no question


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
# pane; 'window': in the middle; 'side': a sheet beside the pane it explains; 'at its button': a menu; 'whole window';
# '': no screen of its own (a part of others, or no picture at all); 'phone': never seen on a computer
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
        ReceiveRequestDialog ServerConnectWizard TermsOfUseWizard""",
    'side': 'BackupPlaceSheet ChannelBackupSheet CurrencySheet ExplainMoneySheet SavedStateChoiceSheet WhatsNewSheet',
    'whole window': 'ExceptionDialog StartupError main',
    'phone': 'FullLogConsentDialog ShareLogDialog UnusedAppCard',
    '': """ChannelBackupRestoreResult M3IconCatalogue M3Routes M3Theme PaymentFlow TxAmountRow TxDialogButtonBar
        TxIoSection""",
}
# the windows and menus written inside another file, in their order there
INSIDE = {
    'AddressDetailsPage': ['at its button'], 'ChannelDetailsPage': ['at its button'], 'TxDetailsPage': ['at its button'],
    'WalletDetailsPage': ['at its button'], 'ChannelBackupPage': ['window'], 'ChannelBackupRestorePage': ['window', 'window'],
    'ExceptionDialog': ['whole window'], 'OfferPayPage': ['window'], 'SettingsTab': ['window', 'window', 'window'],
    'main': ['at its button', 'window', 'window'], 'controls/M3SelectRow': ['window'],
}
WINDOW_TYPES = r'M3Dialog|M3FullScreenDialog|M3BottomSheet|M3Menu|M3OptionsDialog|HelpDialog|MessageDialog|Dialog|Menu|Popup'


class TestTheMapOfPlaces(unittest.TestCase):

    maxDiff = None

    def test_every_screen_has_a_place(self):
        """linter (reads the names of the product's files)"""
        placed = [name for names in PLACES.values() for name in names.split()]
        files = [os.path.basename(p)[:-4] for p in glob.glob(os.path.join(M3, '*.qml'))]
        self.assertGreater(len(files), 0)
        self.assertEqual(sorted(files), sorted(placed))

    def test_every_window_inside_a_file_has_a_place(self):
        """linter (reads the product's files as text): the windows that are not the root of their file"""
        found = {}
        for path in glob.glob(os.path.join(M3, '*.qml')) + glob.glob(os.path.join(M3, 'controls', '*.qml')) \
                + glob.glob(os.path.join(M3, 'desktop', '*.qml')):
            with open(path, encoding='utf-8') as f:
                inside = re.findall(r'^[ \t]+(?:%s) \{' % WINDOW_TYPES, f.read(), re.M)
            if inside:
                found[os.path.relpath(path, M3)[:-4]] = len(inside)
        self.assertEqual({name: len(places) for name, places in INSIDE.items()}, found)


if __name__ == '__main__':
    unittest.main()
