"""Platurum, track backup-format (BR-258): lightning workers over wallets of every type that can hold channels, for the
channel backup cells (tests/test_channel_backup_format.py, tests/qml/test_qml_channel_backup_format.py).

Test helpers only. They import nothing this track added, so the same helpers ran on the base revision 4026af52b to
record how that code imports the legacy strings (the expected values of the cells "as today").
"""
import os
import tempfile
from typing import Optional

import electrum.wallet
from electrum import keystore
from electrum.bip32 import BIP32Node
from electrum.simple_config import SimpleConfig
from electrum.wallet import Standard_Wallet
from electrum.wallet_db import WalletDB

from . import restore_wallet_from_text__for_unittest
from .lnhelpers import MockLNWallet, MockNetwork, create_test_channels

ELECTRUM_WORDS = '9dk'  # a valid Electrum (segwit) seed, as the test suite's other wallets
BIP39_WORDS = ' '.join(['abandon'] * 11 + ['about'])
BIP39_PATH = "m/84'/1'/0'"
CHANNEL_SEED = b'\x07' * 32  # create_test_channels' random_seed: the funding txid, hence the channel id, follows from it


class AnyKeystoreWallet(Standard_Wallet):
    """a Standard_Wallet whose lightning worker is the suite's MockLNWallet whatever its keystore: a wallet without
    a deterministic lightning key gets a random one, as Abstract_Wallet.init_lightning does (bip39, xprv, and the
    lnworker a watching-only wallet has in a file from an older version)"""

    def _init_lnworker(self):
        if not (self.db.get('lightning_xprv') or self.db.get('lightning_privkey2')):
            node = BIP32Node.from_rootseed(os.urandom(32), xtype='standard')
            self.db.put('lightning_privkey2', node.to_xprv())
        ln_xprv = self.db.get('lightning_xprv') or self.db.get('lightning_privkey2')
        self.lnworker = MockLNWallet(self, ln_xprv)

    def basename(self):
        return self.db.get('test_name', None) or 'wallet'


class AnyKeystoreFactory(electrum.wallet.Wallet):
    @staticmethod
    def wallet_class(wallet_type):
        if wallet_type == 'standard':
            return AnyKeystoreWallet
        return electrum.wallet.Wallet.wallet_class(wallet_type)


def _finish(case, wallet, config, password) -> MockLNWallet:
    network = MockNetwork(config=config)
    wallet.is_up_to_date = lambda: True
    wallet.adb.network = wallet.network = network
    lnworker = wallet.lnworker
    assert isinstance(lnworker, MockLNWallet), f"{lnworker=!r}"
    lnworker.lnpeermgr.network = network
    case._lnworkers_created.append(lnworker)
    if password:
        wallet.unlock(password)  # as the QML GUI does with every wallet it loads
    return lnworker


def _config(case, has_anchors: bool) -> SimpleConfig:
    data_dir = tempfile.mkdtemp(prefix="lnwallet-", dir=case.unittest_base_path)
    config = SimpleConfig({}, read_user_dir_function=lambda: data_dir)
    config.TEST_LN_OPEN_SRK_CHANNELS = not has_anchors
    config.INITIAL_TRAMPOLINE_FEE_LEVEL = 0
    return config


def wallet_from_text(case, text: str, *, passphrase: Optional[str] = None, password: Optional[str] = None,
                     has_anchors: Optional[bool] = None) -> MockLNWallet:
    """Electrum words (+ passphrase), a master private key or a master public key, on a fresh data dir"""
    config = _config(case, case.TEST_ANCHOR_CHANNELS if has_anchors is None else has_anchors)
    wallet = restore_wallet_from_text__for_unittest(
        text, path=None, passphrase=passphrase, password=password, config=config,
        wallet_factory=AnyKeystoreFactory)['wallet']
    return _finish(case, wallet, config, password)


def wallet_from_bip39(case, words: str = BIP39_WORDS, *, passphrase: str = '', path: str = BIP39_PATH,
                      password: Optional[str] = None) -> MockLNWallet:
    """BIP39 words (+ passphrase) at an account path, as the wizard keeps them: the account xprv only"""
    config = _config(case, case.TEST_ANCHOR_CHANNELS)
    root_seed = keystore.bip39_to_seed(words, passphrase=passphrase)  # as wizard.py does for 'bip39'
    k = keystore.from_bip43_rootseed(root_seed, derivation=path, xtype='p2wpkh')
    db = WalletDB('', storage=None, upgrade=True)
    db.set_keystore_encryption(bool(password))
    k.update_password(None, password)
    db.put('keystore', k.dump())
    db.put('wallet_type', 'standard')
    db.put('gap_limit', 2)
    db.put('gap_limit_for_change', 1)
    wallet = AnyKeystoreWallet(db, config=config)
    wallet.synchronize()
    return _finish(case, wallet, config, password)


def open_channel(case, lnworker: MockLNWallet, *, seed: bytes = CHANNEL_SEED):
    """a channel between `lnworker` and a peer of its own, stored in `lnworker`; returns lnworker's side"""
    peer = case.create_mock_lnwallet(name='peer')
    if peer.config.TEST_LN_OPEN_SRK_CHANNELS != lnworker.config.TEST_LN_OPEN_SRK_CHANNELS:
        peer.config.TEST_LN_OPEN_SRK_CHANNELS = lnworker.config.TEST_LN_OPEN_SRK_CHANNELS
    _peer_side, mine = create_test_channels(alice_lnwallet=peer, bob_lnwallet=lnworker, random_seed=seed)
    lnworker._add_channel(mine)
    return mine
