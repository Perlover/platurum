"""Platurum (BR-290): the launcher of the Electrum daemons on the regtest MPP stand (the receiver R and the Electrum
sender). It runs `run_electrum` of the tree mounted at $STAND_TREE (default /tree) with three commands of the stand only,
added before the command line is parsed (the daemon and its CLI both start through this file, so both know them):

  stand_recv     what the wallet can receive, channel by channel: the rows of LNWallet.can_receive_breakdown() (the
                 rows of the «Can receive» window), the one-payment figure (num_sats_can_receive), and the product's
                 figure «in parts» when the tree has one (None on a tree without it). The stand computes its own M from
                 the rows (a second implementation) and compares.
  stand_decode   a bolt11 decoded by the tree's own parser: amount, the basic_mpp bits, the route hints.
  stand_lnurlw   BR-541: the request and invoice an LNURL-withdraw service is asked to pay, made by the product's own
                 code (electrum.gui.qml.qerequestdetails.lnurl_withdraw_invoice — what the dialog's Withdraw runs before
                 the HTTP callback); the stand's sender then plays the service.

Nothing here changes what the wallet does. The tree is read-only in the container."""
import os
import runpy
import sys

TREE = os.environ.get('STAND_TREE', '/tree')
sys.path.insert(0, TREE)

from electrum.commands import Commands, command  # noqa: E402


@command('wl')
async def stand_recv(self, wallet=None):
    """What this wallet can receive, channel by channel (regtest MPP stand)"""
    lw = wallet.lnworker
    bd = lw.can_receive_breakdown()
    rows = [dict(channel_id=r.channel_id.hex(), node_id=r.node_id.hex(), state=r.state.name,
                 gives_msat=r.gives_msat, counted=bool(r.counted), selected=bool(r.selected))
            for r in bd.rows]
    out = dict(rows=rows, one_payment_sat=int(lw.num_sats_can_receive()), product_parts_sat=None)
    parts = getattr(lw, 'can_receive_in_parts_sat', None)   # the product's M; absent on a tree without it
    if parts is not None:
        out['product_parts_sat'] = int(parts())
    return out


@command('')
async def stand_decode(self, invoice):
    """A bolt11 decoded by this tree's parser (regtest MPP stand)

    arg:str:invoice:Lightning invoice (bolt 11)
    """
    from electrum.bolt11 import decode_bolt11_invoice
    from electrum.lnutil import LnFeatures
    a = decode_bolt11_invoice(invoice)
    f = a.get_features()
    hints = [[dict(node_id=e[0].hex(), scid=e[1].hex(), fee_base_msat=e[2], fee_ppm=e[3], cltv_delta=e[4]) for e in path]
             for path in a.get_routing_info()]
    return dict(amount_msat=a.get_amount_msat(),
                basic_mpp=bool(f & (LnFeatures.BASIC_MPP_OPT | LnFeatures.BASIC_MPP_REQ)),
                features=int(f), hints=hints)


@command('wl')
async def stand_lnurlw(self, amount_sat, wallet=None):
    """The invoice of an LNURL-withdraw request, made as the app's dialog makes it (regtest MPP stand)

    arg:int:amount_sat:Amount in sat
    """
    from electrum.gui.qml.qerequestdetails import lnurl_withdraw_invoice
    from electrum.logging import get_logger
    key, bolt11 = lnurl_withdraw_invoice(wallet, int(amount_sat), 'stand lnurlw', get_logger('stand'))
    return dict(request_id=key, lightning_invoice=bolt11)


Commands.stand_recv = stand_recv
Commands.stand_decode = stand_decode
Commands.stand_lnurlw = stand_lnurlw

sys.argv[0] = os.path.join(TREE, 'run_electrum')
runpy.run_path(sys.argv[0], run_name='__main__')
