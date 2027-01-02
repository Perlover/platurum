"""Platurum on a computer: a signed transaction that is nowhere but on its page does not go without a question.

The REAL app in a process of its own (the harness of test_qml_desktop_panes). The transaction pays from a coin of the wallet, is
made outside of the app, pasted, and signed by the button of its page. The mouse and the keys are Qt's own events.
Stand-ins: the server that takes a transaction, or refuses it; a transaction made here over the page of another one is put
there as the dialog «Bump fee» does it.
- TestFromTheSection: the row, the menu, a chip, a page that opens by itself, the navigation: the page stays.
- TestClosing: every way to close it, a wide window and a narrow one; not signed: no question.
- TestKeptOrSent: saved, removed, taken by a server, opened from the History: no question, and it makes room.
- TestAnotherWallet, TestAnotherName: they close the page, too.
- TestThePhone: Back and the rest are as they were: no question.
Expected values: written by hand.
"""
import unittest
from unittest import mock

from tests.qml import test_qml_desktop_panes as panes

_SCENES = r'''
from electrum.bitcoin import hash160_to_p2pkh
from electrum.fee_policy import FixedFeePolicy
from electrum.interface import TxBroadcastUnknownError
from electrum.transaction import PartialTransaction, PartialTxInput, PartialTxOutput, TxOutpoint


class Taker(Server):
    """keeps the transactions; or takes none"""
    txs, refuses = (), False

    async def broadcast_transaction(self, tx, **k):
        await super().broadcast_transaction(tx, **k)
        if self.refuses:
            raise TxBroadcastUnknownError()
        self.txs = [*self.txs, tx]


def pasted(kind):
    """5000 to X from a coin of the wallet; COINS_OF_OTHERS: spent in it as well, or only they"""
    tx = wallet().make_unsigned_transaction(outputs=[PartialTxOutput.from_address_and_value(OTHERS_ADDRESS, 5000)],
                                            fee_policy=FixedFeePolicy(500))
    theirs = [coin_of_others(*coin) for coin in COINS_OF_OTHERS.get(kind, [])]
    if theirs:
        ours = [] if kind == 'not ours' else tx.inputs()
        tx = PartialTransaction.from_io([*ours, *theirs], [PartialTxOutput.from_address_and_value(OTHERS_ADDRESS, 5000)])
    return tx.serialize_as_bytes().hex()


# (an old one: with it a transaction has no id before all have signed; signed by its owner)
COINS_OF_OTHERS = {'partly': [(False, False)], 'partly, no id': [(True, False)], 'unsigned by us': [(False, True)],
                   'not ours': [(False, True), (True, False)]}
UNSIGNED = ('unsigned', 'unsigned by us', 'not ours')


def coin_of_others(old, signed):
    script = address_to_script(hash160_to_p2pkh(bytes(range(20))) if old else ANOTHER_ADDRESS)
    tx = Transaction((bytes.fromhex('02000000' '01') + b'\x07' * 32 + bytes(4) + b'\0' + b'\xff' * 4 + b'\x01'
                      + (3000).to_bytes(8, 'little') + bytes([len(script)]) + script + bytes(4)).hex())
    txin = PartialTxInput(prevout=TxOutpoint(bytes.fromhex(tx.txid()), 0))
    txin.utxo = tx
    if signed:   # (nobody checks it here)
        txin.script_sig, txin.witness = b'', bytes([2, 1, 1, 1, 2])
    return txin


def pressable(text):
    return shown(lambda i: i.property('text') == text and i.property('down') is not None and side(i) == 'pane')


def offers():
    return [text for text in ('Sign', 'Broadcast') if pressable(text)]


def sign():
    click(pressable('Sign')[0])
    assert pump(5, lambda: js('app.activeDialogs.length') == 1)   # «Sign on-chain transaction?»
    answer(True)
    assert pump(5, lambda: not pressable('Sign'))
    pump(0.2)


def begin(kind='signed', by_itself=False, over=False):
    """the page of a pasted transaction, signed unless it is one of UNSIGNED; `by_itself`: with the button «Close»; `over`: over
    the pages that are there"""
    over or home()
    wallet().network = None if kind == 'offline' else daemon.network
    js("app.shell && (app.shell.source = 'pane')")
    if by_itself:
        js("app.pushPage(app.routes.txDetails, { rawtx: '%s', openedByPayment: true })" % pasted(kind))
    else:
        js(FLOW + "dispatch('%s')" % pasted(kind))
    assert pump(10, lambda: cls(page()) == 'TxDetailsPage'), stack()
    pump(DOUBLE + 0.05)
    still()
    if kind not in UNSIGNED:
        sign()


def by_the_page(text):
    """an entry of the menu of the page"""
    click(button('more_vert', 'pane'))
    assert pump(5, lambda: menu_items() != [])
    pump(0.5)
    click(menu_item(text))
    pump(0.3)


def by_code():
    """a page that opens by itself while the person is in the section"""
    js("app.shell.source = 'list'")
    js('app.pushPage(app.routes.about)')
    still()
    pump(DOUBLE + 0.05)


FROM_THE_SECTION = {'a row': by_row, 'the menu': lambda: by_menu('Network'), 'a chip': by_chip, 'by itself': by_code,
                    'the navigation': lambda: click(entries()[1])}


def beside(kinds):
    """[no question, the pages; closed what came over it: the pages, what the page on top offers]"""
    out = {}
    coins(1024)
    for kind in kinds:
        for name, act in FROM_THE_SECTION.items():
            begin(kind)
            act()
            pump(0.3)
            seen = [titles(), stack()]
            if name != 'the navigation':
                key(ESC)
            out['%s: %s' % (kind, name)] = [*seen, stack(), offers()]
    home()
    return out


def replies(close):
    """[the question, the button in focus, the pages], «No»: [no window, the pages, what the page offers], again and «Yes»:
    [no window, the pages]"""
    close()
    seen = [[asked(), in_focus() if titles() else None, stack()]]
    if titles():
        answer(False)
        seen.append([titles(), stack(), offers()])
        close()
        asked()
        answer(True)
        seen.append([titles(), stack()])
    return seen


def closing_it(width):
    out = {}
    coins(width)
    esc = lambda: key(ESC)
    for name, close in {'Esc': esc, 'Alt+Left': lambda: key(LEFT, ALT), 'back': lambda: js('app.goBack()'),
                        'the arrow': lambda: click(button('arrow_back', 'pane')), 'the window': lambda: js('app.close()'),
                        '«Close»': lambda: click(pressable('Close')[0])}.items():
        begin(by_itself=name == '«Close»')
        out[name] = replies(close)
    for kind in ('partly', 'partly, no id', 'offline', *UNSIGNED):
        begin(kind)
        out[kind] = [offers(), replies(esc)]
    home()
    return out


def kept_or_sent():
    out = {}
    coins(1024, 5)   # (four are sent and not heard of)
    server = Taker()
    received = [t for t in wallet().db.list_transactions() if wallet().adb.get_tx_height(t).height() == 0][0]

    def view(txid):
        """as a row of the History opens it"""
        home()
        open_view('txDetails', "{ txid: '%s' }" % txid)

    def broadcast():
        begin()
        wallet().network = server
        sent = len(server.paid)
        click(pressable('Broadcast')[0])
        assert pump(5, lambda: len(server.paid) == sent + 1)
        pump(0.5)

    def makes_room(prepare):
        """a row, the navigation, Esc: [the question, the pages] after each"""
        seen = []
        for act in (by_row, lambda: click(entries()[1]), lambda: key(ESC)):
            prepare()
            act()
            pump(0.5)
            seen.append([titles(), stack()])
            close_dialogs()
        return seen
    # saved by the entry of its menu: the page closes; opened again, it is the wallet's own
    kept = {}
    for kind in ('signed', 'partly'):
        begin(kind)
        known = list(wallet().db.list_transactions())
        by_the_page('Save')
        told = asked()
        close_dialogs()
        still()
        kept[kind] = [txid for txid in wallet().db.list_transactions() if txid not in known][0]
        out['saved, ' + kind] = [told, stack()]
        out['kept, ' + kind] = makes_room(lambda: view(kept[kind]))
        if kind == 'partly':
            wallet().adb.remove_transaction(kept[kind])
            continue
        # removed by the entry of its menu
        view(kept[kind])
        by_the_page('Remove...')
        assert pump(3, lambda: js('app.activeDialogs.length') == 1)
        answer(True)
        seen = [kept[kind] in wallet().db.list_transactions(), offers()]
        key(ESC)
        pump(0.5)
        out['removed'] = [*seen, titles(), stack()]
    # one of the History, and over it a new one, as «Bump fee» makes it
    view(received)
    seen = [offers()]
    js_of(page(), "txdetails.rawtx = '%s'" % pasted('signed'))
    pump(0.3)
    seen += [offers()]
    by_row()
    seen += [stack()]
    key(ESC)
    sign() if pressable('Sign') else None   # (it is not there: see `seen`)
    out['made here'] = [*seen, replies(lambda: key(ESC))]
    # taken by a server: the wallet has not heard of it yet; then it has
    out['sent'] = makes_room(broadcast)
    broadcast()
    wallet().adb.add_transaction(server.txs[-1])
    util.trigger_callback('new_transaction', wallet(), server.txs[-1])
    pump(0.5)
    key(ESC)
    pump(0.5)
    out['sent, the wallet has it'] = [titles(), stack()]
    wallet().adb.remove_transaction(server.txs[-1].txid())
    # on its way; then the server has it
    server.may_answer.clear()
    broadcast()
    by_row()
    seen = [stack()]
    key(ESC)
    key(ESC)
    seen += [asked(), stack()]
    answer(False)
    server.may_answer.set()
    pump(0.8)
    key(ESC)
    pump(0.5)
    out['on its way, then sent'] = [*seen, titles(), stack()]
    # no server has taken it
    server.refuses = True
    broadcast()
    seen = [offers()]
    by_row()
    seen += [stack()]
    key(ESC)
    out['refused'] = [*seen, replies(lambda: key(ESC))]
    out['paid'] = [list(x) for x in {json.dumps(p): p for p in server.paid}.values()]
    home()
    return out


def wallet_name():
    return js('Daemon.currentWallet ? Daemon.currentWallet.name : null')


def second_wallet():
    second = os.path.join(os.path.dirname(path), 'wallet_2')
    restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=second,
                             config=config, gap_limit=2)['wallet'].save_db()
    js('Daemon.availableWallets.reload()')
    pump(0.3)
    return second


def loaded(name):
    assert pump(20, lambda: wallet_name() == name), wallet_name()
    pump(1)
    still()


def sent():
    """the server has taken it, the wallet has not heard of it"""
    begin()
    wallet().network = server = Server()
    click(pressable('Broadcast')[0])
    assert pump(5, lambda: server.paid != [])
    pump(0.5)
    wallet().network = daemon.network


def another_wallet():
    out = {}
    second_wallet()
    other = lambda: 'wallet_2' if wallet_name() == 'wallet_1' else 'wallet_1'

    def choose():
        by_menu('Wallets')
        click([i for i in shown(lambda i: i.property('headline') == other()) if side(i) == 'pane'][0])
    coins(1024)
    begin()
    here, there = wallet_name(), other()
    choose()
    out['asked'] = [asked(), in_focus() if titles() else None, wallet_name() == here, stack()]
    if titles():
        answer(False)
        seen = [titles(), wallet_name() == here, stack()]
        key(ESC)
        out['«No»'] = [*seen, stack(), offers()]
        choose()
        asked()
        answer(True)
    loaded(there)
    out['«Yes»'] = [titles(), stack()]
    # over a page with a label being typed: the words are true of both
    coins(1024)
    home()
    start('label')
    begin(over=True)
    choose()
    out['over a typed label'] = [stack(), asked()]
    close_dialogs()
    for name, prepare in {'unsigned': lambda: begin('unsigned'), 'sent': sent}.items():
        prepare()
        there = other()
        choose()
        pump(3, lambda: titles() != [] or wallet_name() == there)
        seen = titles()
        if seen:
            answer(True)
        loaded(there)
        out[name] = [seen, stack()]
        coins(1024)
    return out


def name_it(text):
    js("app.shell && (app.shell.source = 'pane')")
    js('app.pushPage(app.routes.walletDetails)')
    still()
    pump(DOUBLE + 0.05)
    edit(text)


def files():
    return sorted(f for f in os.listdir(os.path.dirname(path)) if f in ('wallet_1', 'wallet_2', 'first', 'second'))


def another_name():
    out = {}
    second = second_wallet()
    confirm = lambda: click(button('check', 'pane'))
    closed = lambda: pump(5, lambda: stack() == ['Wallets'])
    coins(1024)
    begin('unsigned')
    name_it('first')
    confirm()
    pump(3, lambda: titles() != [] or stack() == ['Wallets'])
    out['unsigned'] = [titles(), stack(), files()]
    close_dialogs()
    js("Daemon.loadWallet('%s')" % second)
    loaded('wallet_2')
    coins(1024)
    begin()
    name_it('second')
    confirm()
    out['asked'] = [asked(), in_focus() if titles() else None, wallet_name(), stack()]
    if titles():
        answer(False)
        out['«No»'] = [titles(), wallet_name(), stack(), field().property('text')]
        confirm()
        asked()
        answer(True)
    closed()
    out['«Yes»'] = [titles(), stack(), files()]
    return out


def on_a_phone():
    out = {}
    coins(480)
    for name, act in {'back': lambda: js('app.goBack()'), 'the close request': lambda: js('app.close()'),
                      'the arrow': lambda: click(button('arrow_back', 'pane')),
                      '«Close»': lambda: click(pressable('Close')[0]),
                      'a page of the menu': lambda: js('app.pushPageOnRoot(app.routes.networkOverview)')}.items():
        begin(by_itself=name == '«Close»')
        seen = [stack(), offers()]
        act()
        pump(0.6)
        still()
        out[name] = [*seen, titles(), stack()]
        close_dialogs()
    second_wallet()
    begin()
    js('app.pushPageOnRoot(app.routes.wallets)')
    still()
    pump(DOUBLE + 0.05)
    click([i for i in shown(lambda i: i.property('headline') == 'wallet_2')][0])
    pump(20, lambda: titles() != [] or wallet_name() == 'wallet_2')
    pump(1)
    still()
    out['another wallet'] = [titles(), wallet_name(), stack()]
    close_dialogs()
    coins(480)
    begin()
    name_it('second')
    click(button('check', 'pane'))
    pump(5, lambda: titles() != [] or stack() == ['Wallets'])
    out['another name'] = [titles(), stack(), files()]
    return out
'''
_AT = panes._DRIVER.index('\ndef run():\n    pump(60')
_DRIVER = panes._DRIVER[:_AT] + _SCENES + panes._DRIVER[_AT:]

ROOT_PAGE, QUESTION = panes.ROOT_PAGE, 'Close? Changes will not be saved.'
PAGE = [ROOT_PAGE, 'TxDetailsPage']
BROADCAST = ['Broadcast']


def play(*plays):
    """several processes of the app, two at a time"""
    with mock.patch.object(panes, '_DRIVER', _DRIVER):
        return panes.together(*((what, dict({'timeout': 500}, **more)) for what, more in plays))


class TestFromTheSection(panes._Cell):

    def test_the_page_stays(self):
        """what the person opens beside it comes over it; closed, the page is there and offers what it did"""
        kinds = {'signed': BROADCAST, 'offline': [], 'partly': [], 'unsigned': ['Sign']}
        names = list(kinds)
        parts = play(*((['beside'], {'beside': [names[i:i + 2]]}) for i in (0, 2)))
        self.quiet(*parts)
        seen = {name: value for part in parts for name, value in part['beside'].items()}
        for kind, offered in kinds.items():
            for act, over in {'a row': ['TxDetailsPage'], 'the menu': ['NetworkPage'], 'a chip': ['NetworkPage'],
                              'by itself': ['AboutPage'], 'the navigation': []}.items():
                with self.subTest(kind, act=act):
                    self.assertEqual([[], [*PAGE, *over], PAGE, offered], seen['%s: %s' % (kind, act)])


class TestClosing(panes._Cell):

    def test_every_way_asks(self):
        widths = (1024, 700)
        for width, part in zip(widths, play(*((['closing_it'], {'closing_it': [w]}) for w in widths))):
            self.quiet(part)
            seen = part['closing_it']
            asks = lambda offered: [[[QUESTION], 'No', PAGE], [[], PAGE, offered], [[], [ROOT_PAGE]]]
            for way in ('Esc', 'Alt+Left', 'back', 'the arrow', 'the window', '«Close»'):
                with self.subTest(way, width=width):
                    self.assertEqual(asks(BROADCAST), seen[way])
            # signed by this wallet, which can do no more; signed in full, and no server to send it to
            for kind in ('partly', 'partly, no id', 'offline'):
                with self.subTest(kind, width=width):
                    self.assertEqual([[], asks([])], seen[kind])
            # no signature of this wallet: nothing is lost that cannot be pasted again
            for kind, offered in {'unsigned': ['Sign'], 'unsigned by us': ['Sign'], 'not ours': []}.items():
                with self.subTest(kind, width=width):
                    self.assertEqual([offered, [[[], None, [ROOT_PAGE]]]], seen[kind])


class TestKeptOrSent(panes._Cell):

    @classmethod
    def setUpClass(cls):
        cls.out, = play((['kept_or_sent'], {}))
        cls.seen = cls.out['kept_or_sent']

    # after a row (that one is open), the navigation, Esc: no question
    MAKES_ROOM = [[[], PAGE], [[], [ROOT_PAGE]], [[], [ROOT_PAGE]]]

    def test_the_wallet_has_it(self):
        self.quiet(self.out)
        for kind in ('signed', 'partly'):
            with self.subTest(kind):
                self.assertEqual([['Transaction added to wallet history.'], [ROOT_PAGE]], self.seen['saved, ' + kind])
                self.assertEqual(self.MAKES_ROOM, self.seen['kept, ' + kind])
        self.assertEqual([False, [], [], [ROOT_PAGE]], self.seen['removed'])

    def test_a_server_has_taken_it(self):
        self.assertEqual(self.MAKES_ROOM, self.seen['sent'])
        self.assertEqual([[], [ROOT_PAGE]], self.seen['sent, the wallet has it'])
        self.assertEqual([[['X', 5000]]], self.seen['paid'])

    def test_not_yet(self):
        asks = [[[QUESTION], 'No', PAGE], [[], PAGE, BROADCAST], [[], [ROOT_PAGE]]]
        over = [*PAGE, 'TxDetailsPage']
        with self.subTest('on its way'):   # then it is there: no question
            self.assertEqual([over, [QUESTION], PAGE, [], [ROOT_PAGE]], self.seen['on its way, then sent'])
        with self.subTest('refused'):
            self.assertEqual([BROADCAST, over, asks], self.seen['refused'])
        with self.subTest('made here over the page of another one'):
            self.assertEqual([[], ['Sign'], over, asks], self.seen['made here'])


class TestAnotherWallet(panes._Cell):

    def test_asked_first(self):
        out, = play((['another_wallet'], {}))
        self.quiet(out)
        seen, over = out['another_wallet'], [*PAGE, 'Wallets']
        # not «What you typed will be lost»: nothing was
        self.assertEqual([[QUESTION], 'No', True, over], seen['asked'])
        self.assertEqual([[], True, over, PAGE, BROADCAST], seen['«No»'])
        self.assertEqual([[], [ROOT_PAGE]], seen['«Yes»'])
        self.assertEqual([[ROOT_PAGE, 'AddressDetailsPage', 'TxDetailsPage', 'Wallets'], [QUESTION]], seen['over a typed label'])
        for name in ('unsigned', 'sent'):
            with self.subTest(name):
                self.assertEqual([[], [ROOT_PAGE]], seen[name])


class TestAnotherName(panes._Cell):

    def test_asked_first(self):
        out, = play((['another_name'], {}))
        self.quiet(out)
        seen, over = out['another_name'], [*PAGE, 'WalletDetailsPage']
        self.assertEqual([[], ['Wallets'], ['first', 'wallet_2']], seen['unsigned'])
        self.assertEqual([[QUESTION], 'No', 'wallet_2', over], seen['asked'])
        self.assertEqual([[], 'wallet_2', over, 'second'], seen['«No»'])
        self.assertEqual([[], ['Wallets'], ['first', 'second']], seen['«Yes»'])


class TestThePhone(panes._Cell):

    def test_no_question(self):
        """as before the two panes: this cell is green on a87afdba6, too"""
        out, = play((['on_a_phone'], {'desktop': False}))
        self.quiet(out)
        seen = out['on_a_phone']
        for name in ('back', 'the close request', 'the arrow', '«Close»'):
            with self.subTest(name):
                self.assertEqual([PAGE, BROADCAST, [], [ROOT_PAGE]], seen[name])
        self.assertEqual([PAGE, BROADCAST, [], [ROOT_PAGE, 'NetworkPage']], seen['a page of the menu'])
        self.assertEqual([[], 'wallet_2', [ROOT_PAGE]], seen['another wallet'])
        self.assertEqual([[], ['Wallets'], ['second', 'wallet_1']], seen['another name'])


if __name__ == '__main__':
    unittest.main()
