"""The ways of a phone that the common files keep behind «only on a computer», «only in a wide window», «only with a shell».

The REAL app of a phone in a process of its own (the harness of test_qml_desktop_panes and test_qml_desktop_scan, without the
option of a computer). Each condition of that kind that no other cell of a phone holds is reached here by the press that comes
to it. Expected values: written by hand; the cell is green on the code before the two panes (a87afdba6), too.
"""
import unittest
from unittest import mock

from tests.qml import test_qml_desktop_panes as panes
from tests.qml import test_qml_desktop_scan as scan

_SCENE = r'''
def ways():
    receive_coins(5)
    size(480, 800)
    out = {}
    tab = lambda: js('app.stack.get(0).currentTab')
    to_tab = lambda n: (js('app.stack.get(0).currentTab = %d' % n), pump(0.3))
    lit = lambda text: [i for i in shown(lambda i: i.property('text') == text and i.property('down') is not None)][0]
    row = lambda text: [i for i in shown(lambda i: i.property('headline') == text)][0]
    name = lambda: js('Daemon.currentWallet ? Daemon.currentWallet.name : null')

    def by_the_menu(text):
        js('app.openM3Menu()')
        pump(0.6)
        click(menu_item(text))
        pump(0.5)
        still()

    # the button at the end of the bar opens the menu under it: the right edge of an entry, the top of the first one
    more = shown(lambda i: i.property('iconName') == 'more_vert' and i.property('down') is not None)
    out['its button'] = len(more)
    click(more[0]) if more else js('app.openM3Menu()')
    pump(0.6)
    first = rect(menu_items()[0])
    out['the menu'] = [first[0] + first[2], first[1]]
    press(ESC)
    pump(0.6)
    # a page slides in, and out
    js('app.pushPage(app.routes.about)')
    out['a page slides in'] = js('app.stack.busy')
    still()
    js('app.stackPage(app.loadPage(app.routes.networkOverview), {}, app.stack.currentItem)')
    out['in the place of another one, too'] = js('app.stack.busy')
    still()
    js('app.goBack()')
    out['and out'] = js('app.stack.busy')
    still()
    # «All» of the recent operations; «Settings» of the menu: the tabs of the bar below
    click(lit('All'))
    out['all'] = [tab(), stack()]
    by_the_menu('Settings')
    out['settings'] = [tab(), stack()]
    # the wallet that is open, pressed in the list: back to the tab the person came from
    to_tab(2)
    by_the_menu('Wallets')
    click(row('wallet_1'))
    out['the wallet that is open'] = [name(), tab(), stack()]
    # «Send» of the Wallet tab: the page of the recipient; the Tab key of a keyboard types there
    to_tab(0)
    click(named('homeSend'))
    out['send'] = stack()
    field().forceActiveFocus(Qt.FocusReason.TabFocusReason)
    write('bcrt1qab')
    QTest.keyClick(window, TAB)   # (with its character, as a keyboard sends it: without one the field lets it go)
    out['tab'] = [field().property('text'), window.activeFocusItem() is field()]
    # the page PaymentFlow has let go of (a window of a login link closes the page on top only) stays let go of
    js('app.pushPage(app.routes.about)')
    still()
    js(FLOW + 'closeSendDialog()')
    js('app.goBack()')
    pump(0.5)
    still()
    out['let go of'] = [stack(), js('!!' + FLOW + '_sendDialog')]
    home()
    # another wallet: at once
    second = os.path.join(os.path.dirname(path), 'wallet_2')
    restore_wallet_from_text('bitter grass shiver impose acquire brush forget axis eager alone wine silver', path=second,
                             config=config, gap_limit=2)['wallet'].save_db()
    js('Daemon.availableWallets.reload()')
    by_the_menu('Wallets')
    click(row('wallet_2'))
    pump(20, lambda: name() == 'wallet_2')
    pump(1)
    still()
    out['another wallet'] = [name(), titles(), stack()]
    return out
'''

_SCANNER = r'''
def the_scanner():
    world.plug('a')
    open_scanner()
    out = [window.scanner.property('holdsInput'), window.scanner.property('contentItem').childItems()[0].hasFocus()]
    close_scanner()
    return out + [[s for s in logged if 'TypeError' in s or 'Unable to assign' in s]]
'''


class TestThePhoneKeepsItsWays(panes._Cell):

    def test_what_a_press_does(self):
        at = panes._DRIVER.index('\ndef run():\n    pump(60')
        with mock.patch.object(panes, '_DRIVER', panes._DRIVER[:at] + _SCENE + panes._DRIVER[at:]):
            out = panes.play('ways', desktop=False)
        self.quiet(out)
        root = panes.ROOT_PAGE
        self.assertEqual({
            'its button': 1,
            'the menu': [480 - 8, 64 - 8 + 8],   # 8 from the edge; 8 over the lower edge of the bar, 8 above its list
            'a page slides in': True, 'in the place of another one, too': True, 'and out': True,
            'all': [2, [root]], 'settings': [3, [root]],
            'the wallet that is open': ['wallet_1', 2, [root]],
            'send': [root, 'SendPage'], 'tab': ['bcrt1qab\t', True],
            'let go of': [[root, 'SendPage'], False],
            'another wallet': ['wallet_2', [], [root]],
        }, out['ways'])

    def test_the_scanner_asks_for_nothing(self):
        """nothing held, no focus of its own, and no error said while it opens and closes"""
        at = scan.SCENES.index('\ndef run():\n')
        with mock.patch.object(scan, 'SCENES', scan.SCENES[:at] + _SCANNER + scan.SCENES[at:]):
            self.assertEqual([False, False, []], scan.play('the_scanner', desktop=False)['the_scanner'])


if __name__ == '__main__':
    unittest.main()
