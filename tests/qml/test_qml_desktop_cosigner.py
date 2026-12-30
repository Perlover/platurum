"""Platurum on a computer: a wallet of two signers, one of them here (as test_qml_desktop_leave; a scene of its own)"""
import unittest
from unittest import mock

from tests.qml import test_qml_desktop_leave as leave

_SCENE = r'''
def cosigner():
    """a wallet of two signers, one of them here: [what the page offers, the answers to Esc]"""
    from electrum import keystore
    from electrum.bip32 import BIP32Node
    from electrum.storage import WalletStorage
    from electrum.wallet import Multisig_Wallet
    from electrum.wallet_db import WalletDB
    file = os.path.join(os.path.dirname(path), 'two')
    db = WalletDB('', storage=WalletStorage(file), upgrade=True)
    for i in (1, 2):
        node = BIP32Node.from_rootseed(bytes([i]) * 32, xtype='p2wsh')
        db.put('x%d' % i, keystore.from_master_key(node.to_xprv() if i == 1 else node.to_xpub()).dump())
    db.put('wallet_type', '2of2')
    db.put('gap_limit', 2)
    w = Multisig_Wallet(db, config=config)
    w.synchronize()
    w.save_db()
    js("Daemon.loadWallet('%s')" % file)
    loaded('two')
    coins(1024)
    begin()
    return [offers(), replies(lambda: key(ESC))]
'''


class TestACosigner(leave.panes._Cell):

    def test_one_signature_of_two(self):
        at = leave._DRIVER.index('\ndef run():\n    pump(60')
        with mock.patch.object(leave, '_DRIVER', leave._DRIVER[:at] + _SCENE + leave._DRIVER[at:]):
            out, = leave.play((['cosigner'], {}))
        self.quiet(out)
        asked = [[[leave.QUESTION], 'No', leave.PAGE], [[], leave.PAGE, []], [[], [leave.ROOT_PAGE]]]
        self.assertEqual([[], asked], out['cosigner'])


if __name__ == '__main__':
    unittest.main()
