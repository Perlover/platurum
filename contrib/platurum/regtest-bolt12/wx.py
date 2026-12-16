"""Platurum (BR-614): the launcher of the tree's Electrum daemon W on the regtest BOLT12 stand (request.py). It runs
`run_electrum` of the tree mounted at $STAND_TREE (default /tree) with commands of the stand only, added before the
command line is parsed (the daemon and its CLI both start through this file, so both know them):

  stand_bolt12_request  the product's LNWallet.request_bolt12_invoice for an offer: the invoice it returns (or the kind of
                        its error), and every onion message the request handed to a peer (to whom, the route, the reply
                        path's first node). Optional: one relay forced (the stand's measurement of a relay without a
                        channel), the consent to a direct connection, addresses of nodes (the stand's nodes announce none).
  stand_om_state        the wallet's own features and, per peer, their init features and the negotiated ones.
  stand_om_map          the nodes of the gossip map with their announced features.

The lightning key of W is derived from STAND_LN_ROOTSEED below (a synthetic constant, not a seed phrase), so the
invoices the stand records can be checked by a cell with the same key (tests/test_lnwallet.py). Nothing here changes
what the wallet does except that key and, when asked, the choice of the relay. The tree is read-only in the container."""
import os
import runpy
import sys

TREE = os.environ.get('STAND_TREE', '/tree')
sys.path.insert(0, TREE)

from electrum.commands import Commands, command  # noqa: E402
import electrum.lnworker  # noqa: E402

# synthetic: sha256(b'platurum regtest bolt12 stand') — the same constant is in tests/test_lnwallet.py
STAND_LN_ROOTSEED = bytes.fromhex('bfd92c242d702291d25c20e37479ea0a454b9094930692f13a6c71fb430d023f')

_orig_lnwallet_init = electrum.lnworker.LNWallet.__init__


def _lnwallet_init_with_stand_key(self, wallet, xprv, *args, **kwargs):
    from electrum.bip32 import BIP32Node
    xprv = BIP32Node.from_rootseed(STAND_LN_ROOTSEED, xtype='standard').to_xprv()
    _orig_lnwallet_init(self, wallet, xprv, *args, **kwargs)


electrum.lnworker.LNWallet.__init__ = _lnwallet_init_with_stand_key


@command('wl')
async def stand_bolt12_request(self, spec, wallet=None):
    """Request an invoice for a BOLT12 offer with the product's code (regtest BOLT12 stand)

    arg:str:spec:JSON: offer, amount_msat; optional relay (node id), relay_address (host:port), consent (bool),
    addresses ({node id: host:port})
    """
    import json
    if isinstance(spec, str):  # the CLI hands JSON over already parsed
        spec = json.loads(spec)
    offer, amount_msat = spec['offer'], spec['amount_msat']
    relay, relay_address = spec.get('relay'), spec.get('relay_address')
    consent, addresses = bool(spec.get('consent')), spec.get('addresses')
    import time
    from electrum import onion_message
    from electrum.bolt12 import BOLT12Offer
    from electrum.lntransport import LNPeerAddr
    from electrum.lnworker import Bolt12RequestError, Bolt12DirectConsentNeeded
    from electrum.bolt12 import bolt12_tlv_bytes_to_bech32, BOLT12Invoice
    lw = wallet.lnworker
    mgr = lw.onion_message_manager
    sent = []
    orig_send = onion_message.send_onion_message_to
    restore = []

    def recording_send(lnwallet, dest, payload, session_key=None, *, via=None):
        reply = payload.get('reply_path', {}).get('path', {})
        sent.append(dict(via=[n.hex() for n in (via or [])],
                         destination=dest.hex() if isinstance(dest, bytes) else dest.first_node_id.hex(),
                         reply_path_first_node=reply.get('first_node_id', b'').hex(),
                         at=time.time()))
        return orig_send(lnwallet, dest, payload, session_key, via=via)
    onion_message.send_onion_message_to = recording_send
    restore.append(lambda: setattr(onion_message, 'send_onion_message_to', orig_send))
    if addresses:
        addr_map = addresses
        orig_addr = mgr._node_address

        def node_address(node_id):
            if node_id.hex() in addr_map:
                host, port = addr_map[node_id.hex()].rsplit(':', 1)
                return LNPeerAddr(host, int(port), node_id)
            return orig_addr(node_id)
        mgr._node_address = node_address
        restore.append(lambda: mgr.__dict__.pop('_node_address', None))
    if relay:
        relay_id = bytes.fromhex(relay)
        mgr._relays_step1 = lambda: [p for p in type(mgr)._relays_step1(mgr) if p.pubkey == relay_id]
        restore.append(lambda: mgr.__dict__.pop('_relays_step1', None))
        if relay_address:
            host, port = relay_address.rsplit(':', 1)
            mgr._relays_step3 = lambda exclude: [LNPeerAddr(host, int(port), relay_id)]
        else:
            mgr._relays_step3 = lambda exclude: []
        restore.append(lambda: mgr.__dict__.pop('_relays_step3', None))

    async def yes(node_id, address):
        return True
    t0 = time.time()
    out = dict(sent=sent)
    try:
        invoice, invoice_tlv = await lw.request_bolt12_invoice(
            BOLT12Offer.decode(offer), amount_msat=int(amount_msat), direct_consent=yes if consent else None)
        out.update(ok=True, received_at=int(time.time()),
                   invoice=bolt12_tlv_bytes_to_bech32(invoice_tlv, BOLT12Invoice),
                   invoice_amount_msat=invoice.invoice_amount, invoice_node_id=invoice.invoice_node_id.hex(),
                   invoice_paths=[p.first_node_id.hex() for p in invoice.invoice_paths],
                   invoice_payment_hash=invoice.invoice_payment_hash.hex())
    except Bolt12RequestError as e:
        out.update(ok=False, kind=e.kind.name, detail=e.detail)
    except Bolt12DirectConsentNeeded as e:
        out.update(ok=False, kind='CONSENT_NEEDED', node_id=e.node_id.hex(), address=str(e.address))
    finally:
        for r in reversed(restore):
            r()
    out['seconds'] = round(time.time() - t0, 2)
    out['peers_after'] = [p.hex() for p in lw.lnpeermgr.peers.keys()]
    return out


@command('wl')
async def stand_om_state(self, wallet=None):
    """The wallet's features, its peers' init features and the negotiated ones (regtest BOLT12 stand)"""
    lw = wallet.lnworker
    peers = {}
    for node_id, p in lw.lnpeermgr.peers.items():
        peers[node_id.hex()] = dict(initialized=p.is_initialized(), their_features=int(p.their_features),
                                    negotiated=int(p.features),
                                    channels=len(lw.channels_for_peer(node_id)))
    return dict(node_id=lw.node_keypair.pubkey.hex(), features=int(lw.features), peers=peers)


@command('wl')
async def stand_om_map(self, wallet=None):
    """The nodes of the gossip map with their announced features (regtest BOLT12 stand)"""
    db = wallet.lnworker.channel_db
    if db is None:
        return dict(nodes={}, channels=0)
    nodes = {}
    for node_id, info in list(db._nodes.items()):
        nodes[node_id.hex()] = dict(features=int(info.features), alias=info.alias)
    return dict(nodes=nodes, channels=db.num_channels)


Commands.stand_bolt12_request = stand_bolt12_request
Commands.stand_om_state = stand_om_state
Commands.stand_om_map = stand_om_map

sys.argv[0] = os.path.join(TREE, 'run_electrum')
runpy.run_path(sys.argv[0], run_name='__main__')
