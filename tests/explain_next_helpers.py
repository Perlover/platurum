"""Platurum (BR-164, track explain-next): real on-chain coins and real invoices for the cells of the sheet «Not enough
for this invoice» and of the "On-chain" window.

- coins: made-up transactions paying the wallet's own addresses (one input from outside, or a coinbase input), added
  through the address synchronizer exactly as the synchronizer adds them (receive_tx_callback, then add_verified_tx
  for a mined one); a spend of the wallet's own coin with change; a future-locked local transaction.
- bolt11: a real BOLT-11 invoice signed by a made-up node, with or without a fallback address, an amount in msat (or
  none), a date and an expiry.
"""
import os
import time
from decimal import Decimal

from electrum import bitcoin
from electrum.bitcoin import COIN
from electrum.lnutil import LnFeatures
from electrum.bolt11 import BOLT11Addr, encode_bolt11_invoice
from electrum.transaction import Transaction, PartialTxOutput
from electrum.fee_policy import FixedFeePolicy
from electrum.address_synchronizer import TX_HEIGHT_UNCONFIRMED
from electrum.util import TxMinedInfo

# a made-up outside P2WPKH script (no key of any test seed)
OUTSIDE_SPK = '0014' + '22' * 20


def outside_address() -> str:
    return bitcoin.script_to_address(bytes.fromhex(OUTSIDE_SPK))


def _le(n: int, size: int) -> str:
    return n.to_bytes(size, 'little').hex()


def _raw(inputs: list, outputs: list) -> str:
    """inputs: [(prevout txid hex (display order), index)]; outputs: [(value, address)]"""
    h = '02000000' + _le(len(inputs), 1)
    for txid, idx in inputs:
        h += bytes.fromhex(txid)[::-1].hex() + _le(idx, 4) + '00' + 'fdffffff'
    h += _le(len(outputs), 1)
    for v, a in outputs:
        spk = bitcoin.address_to_script(a)
        h += _le(v, 8) + _le(len(spk), 1) + spk.hex()
    return h + '00000000'


_seed = [0]


def _outside_prevout() -> str:
    _seed[0] += 1
    return (bytes([0x40 + _seed[0] % 160]) + os.urandom(31)).hex()


def mine(wallet, txid: str, height: int) -> None:
    wallet.adb.add_verified_tx(txid, TxMinedInfo(_height=height, timestamp=1700000001, txpos=7,
                                                 header_hash='01' * 32))


def receive(wallet, value: int, address: str, *, height: int = 0) -> Transaction:
    """an incoming coin from outside; height 0: unconfirmed, else mined at `height`"""
    tx = Transaction(_raw([(_outside_prevout(), 0)], [(value, address)]))
    wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
    if height:
        mine(wallet, tx.txid(), height)
    return tx


def coinbase(wallet, value: int, address: str, *, height: int) -> Transaction:
    """a coinbase output to the wallet, mined at `height`"""
    tx = Transaction(_raw([('00' * 32, 0xffffffff)], [(value, address)]))
    assert tx.is_coinbase_tx()
    wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
    mine(wallet, tx.txid(), height)
    return tx


def spend(wallet, coin_tx: Transaction, *, out_value: int, fee: int) -> Transaction:
    """an unconfirmed spend of output 0 of `coin_tx` (the wallet's coin), signed by the wallet: `out_value` to
    outside, the rest minus `fee` as change to the wallet's change address"""
    coin = [c for c in wallet.get_utxos() if c.prevout.txid.hex() == coin_tx.txid() and c.prevout.out_idx == 0]
    assert len(coin) == 1
    tx = wallet.make_unsigned_transaction(coins=coin, outputs=[PartialTxOutput.from_address_and_value(
        outside_address(), out_value)], fee_policy=FixedFeePolicy(fee), BIP69_sort=False)
    wallet.sign_transaction(tx, password=None)
    assert tx.is_complete()
    tx = Transaction(tx.serialize())
    wallet.adb.receive_tx_callback(tx, tx_height=TX_HEIGHT_UNCONFIRMED)
    return tx


def address(wallet, i: int) -> str:
    """the wallet's i-th receiving address (made when the wallet has fewer)"""
    while len(wallet.get_receiving_addresses()) <= i:
        wallet.create_new_address(False)
    return wallet.get_receiving_addresses()[i]


def future(wallet, value: int, address: str, *, wanted_height: int) -> Transaction:
    """a local transaction paying the wallet, encumbered until `wanted_height` (a "future" transaction)"""
    tx = Transaction(_raw([(_outside_prevout(), 0)], [(value, address)]))
    assert wallet.adb.add_transaction(tx, allow_unrelated=True)
    wallet.adb.set_future_tx(tx.txid(), wanted_height=wanted_height)
    return tx


def bolt11(*, amount_msat, fallback: str = None, date: int = None, expiry: int = 3600, mpp=True) -> str:
    """a real BOLT-11 invoice of a made-up node. `mpp` (invoice-can-send, plan v2 D7, F5): True — the payee takes a
    split payment (BASIC_MPP_OPT), 'req' — the same by the other bit of the pair (BASIC_MPP_REQ only), False — it does
    not (an invoice the core sends in one part over one channel)"""
    privkey = os.urandom(32)
    features = LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ
    if mpp == 'req':
        features |= LnFeatures.BASIC_MPP_REQ
    elif mpp:
        features |= LnFeatures.BASIC_MPP_OPT
    tags = [('d', 'explain-next'), ('c', 144), ('x', expiry), ('9', features)]
    if fallback:
        tags.append(('f', fallback))
    lnaddr = BOLT11Addr(paymenthash=os.urandom(32),
                        amount=Decimal(amount_msat) / (COIN * 1000) if amount_msat else None,
                        tags=tags, date=date if date is not None else int(time.time()),
                        payment_secret=os.urandom(32))
    return encode_bolt11_invoice(lnaddr, privkey)
