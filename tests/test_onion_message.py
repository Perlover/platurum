import asyncio
import io
import os
import time
import dataclasses
import json
import logging
from functools import partial
from unittest.mock import patch
from aiorpcx import NetAddress

import electrum_ecc as ecc
from electrum_ecc import ECPrivkey

from electrum import SimpleConfig
from electrum.lnmsg import decode_msg, encode_msg, OnionWireSerializer
from electrum.lnonion import (
    OnionHopsDataSingle, OnionPacket, process_onion_packet, get_bolt04_onion_key, encrypt_onionmsg_data_tlv,
    get_shared_secrets_along_route, new_onion_packet, ONION_MESSAGE_LARGE_SIZE, HOPS_DATA_SIZE, InvalidPayloadSize,
    encrypt_hops_recipient_data, blinding_privkey, decrypt_onionmsg_data_tlv, BlindedPath, BlindedPathHop,
    next_blinding_from_shared_secret)
from electrum.crypto import get_ecdh, privkey_to_pubkey
from electrum.lntransport import LNPeerAddr
from electrum.lnutil import (LnFeatures, Keypair, MIN_FINAL_CLTV_DELTA_ACCEPTED, REMOTE,
                             MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE, list_enabled_bits)
from electrum.lnworker import LNGOSSIP_FEATURES
from electrum.onion_message import (
    create_blinded_path, OnionMessageManager, NoRouteFound, Timeout,
    create_route_to_introduction_point, get_blinded_paths_to_me, NoOnionMessagePeers, send_onion_message_to,
    ReplyWait, Bolt12RequestError, Bolt12DirectConsentNeeded, RequestFailure,
)
from electrum import lnpeer
from electrum.lnpeer import ONION_MESSAGE_RATE_BURST
from electrum.lntransport import LNResponderTransport
from electrum.channel_db import NodeInfo, ChannelInfo
from electrum.bolt12 import BOLT12Offer
from electrum.lnutil import ShortChannelID
from electrum.util import bfh, read_json_file, OldTaskGroup, get_asyncio_loop
from electrum.lnrouter import PathEdge
from electrum.lnpeer import Peer
from electrum.logging import console_stderr_handler

from . import ElectrumTestCase
from .test_lnpeer import TestPeer, inject_chan_into_gossipdb
from .lnhelpers import PeerInTests, transport_pair


TIME_STEP = 0.01  # run tests 100 x faster
OnionMessageManager.SLEEP_DELAY *= TIME_STEP
OnionMessageManager.REQUEST_REPLY_TIMEOUT *= TIME_STEP
OnionMessageManager.REQUEST_REPLY_RETRY_DELAY *= TIME_STEP
OnionMessageManager.FORWARD_RETRY_TIMEOUT *= TIME_STEP
OnionMessageManager.FORWARD_RETRY_DELAY *= TIME_STEP

# test vectors https://github.com/lightning/bolts/pull/759/files
path = os.path.join(os.path.dirname(__file__), 'blinded-onion-message-onion-test.json')
test_vectors = read_json_file(path)
ONION_MESSAGE_PACKET = bfh(test_vectors['onionmessage']['onion_message_packet'])
HOPS = test_vectors['generate']['hops']
ALICE_TLVS = HOPS[0]['tlvs']
BOB_TLVS =   HOPS[1]['tlvs']
CAROL_TLVS = HOPS[2]['tlvs']
DAVE_TLVS =  HOPS[3]['tlvs']

ALICE_PUBKEY = bfh(test_vectors['route']['first_node_id'])
BOB_PUBKEY =   bfh(ALICE_TLVS['next_node_id'])
CAROL_PUBKEY = bfh(BOB_TLVS['next_node_id'])
DAVE_PUBKEY =  bfh(CAROL_TLVS['next_node_id'])

BLINDING_SECRET = bfh(HOPS[0]['path_key_secret'])
BLINDING_OVERRIDE_SECRET = bfh(ALICE_TLVS['path_key_override_secret'])

SESSION_KEY = bfh(test_vectors['generate']['session_key'])


class TestOnionMessage(ElectrumTestCase):

    def test_path_pubkeys_blinded_path_appended(self):

        hop_shared_secrets1, blinded_node_ids1 = get_shared_secrets_along_route([ALICE_PUBKEY], BLINDING_SECRET)
        hop_shared_secrets2, blinded_node_ids2 = get_shared_secrets_along_route([BOB_PUBKEY, CAROL_PUBKEY, DAVE_PUBKEY], BLINDING_OVERRIDE_SECRET)
        hop_shared_secrets = hop_shared_secrets1 + hop_shared_secrets2
        blinded_node_ids = blinded_node_ids1 + blinded_node_ids2

        for i, ss in enumerate(hop_shared_secrets):
            self.assertEqual(ss, bfh(HOPS[i]['ss']))
        for i, ss in enumerate(blinded_node_ids):
            self.assertEqual(ss, bfh(HOPS[i]['blinded_node_id']))

        hops_data = [
            OnionHopsDataSingle(
                tlv_stream_name='onionmsg_tlv',
                blind_fields={
                    'next_node_id': {'node_id': bfh(ALICE_TLVS['next_node_id'])},
                    'next_path_key_override': {'path_key': bfh(ALICE_TLVS['next_path_key_override'])},
                },
            ),
            OnionHopsDataSingle(
                tlv_stream_name='onionmsg_tlv',
                blind_fields={
                    'next_node_id': {'node_id': bfh(BOB_TLVS['next_node_id'])},
                    'unknown_tag_561': {'data': bfh(BOB_TLVS['unknown_tag_561'])},
                },
            ),
            OnionHopsDataSingle(
                tlv_stream_name='onionmsg_tlv',
                blind_fields={
                    'padding': {'padding': bfh(CAROL_TLVS['padding'])},
                    'next_node_id': {'node_id': bfh(CAROL_TLVS['next_node_id'])},
                },
            ),
            OnionHopsDataSingle(
                tlv_stream_name='onionmsg_tlv',
                payload={'message': {'text': bfh(test_vectors['onionmessage']['unknown_tag_1'])}},
                blind_fields={
                    'padding': {'padding': bfh(DAVE_TLVS['padding'])},
                    'path_id': {'data': bfh(DAVE_TLVS['path_id'])},
                    'unknown_tag_65535': {'data': bfh(DAVE_TLVS['unknown_tag_65535'])},
                },
            )
        ]

        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)
        packet = new_onion_packet(blinded_node_ids, SESSION_KEY, hops_data, onion_message=True)
        self.assertEqual(packet.to_bytes(), ONION_MESSAGE_PACKET)

    def test_onion_message_payload_size(self):
        # Note: payload size is not _strictly_ limited to (1300+66, 32768+66), but Electrum only generates these sizes
        # However, the spec allows for other payload sizes.
        # https://github.com/lightning/bolts/blob/master/04-onion-routing.md
        # "SHOULD set onion_message_packet len to 1366 or 32834."
        hop_shared_secrets, blinded_node_ids = get_shared_secrets_along_route([DAVE_PUBKEY], SESSION_KEY)

        def hops_data_for_message(message):
            return [
                OnionHopsDataSingle(
                    tlv_stream_name='onionmsg_tlv',
                    payload={'message': {'text': message.encode('utf-8')}},
                    blind_fields={
                        'path_id': {'data': bfh('deadbeefbadc0ffeedeadbeefbadc0ffeedeadbeefbadc0ffeedeadbeefbadc0')},
                    },
                ),
            ]
        hops_data = hops_data_for_message('short_message')  # fit in HOPS_DATA_SIZE
        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)
        packet = new_onion_packet(blinded_node_ids, SESSION_KEY, hops_data, onion_message=True)
        self.assertEqual(len(packet.to_bytes()), HOPS_DATA_SIZE + 66)

        hops_data = hops_data_for_message('A' * HOPS_DATA_SIZE)  # fit in ONION_MESSAGE_LARGE_SIZE
        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)
        packet = new_onion_packet(blinded_node_ids, SESSION_KEY, hops_data, onion_message=True)

        self.assertEqual(len(packet.to_bytes()), ONION_MESSAGE_LARGE_SIZE + 66)

        hops_data = hops_data_for_message('A' * ONION_MESSAGE_LARGE_SIZE)  # does not fit in ONION_MESSAGE_LARGE_SIZE
        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)

        with self.assertRaises(InvalidPayloadSize):
            new_onion_packet(blinded_node_ids, SESSION_KEY, hops_data, onion_message=True)

    def test_decode_onion_message_packet(self):
        op = OnionPacket.from_bytes(ONION_MESSAGE_PACKET)
        self.assertEqual(op.hmac, bfh('8e7fc7590ff05a9e991de03f023d0aaf8688ed6170def5091c66576a424ac1cb'))
        self.assertEqual(op.public_key, bfh('02531fe6068134503d2723133227c867ac8fa6c83c537e9a44c3c5bdbdcb1fe337'))
        self.assertEqual(op.hops_data, bfh('93b828776d70aabbd8cef1a5b52d5a397ae1a20f20435ff6057cd8be339d5aee226660ef73b64afa45dbf2e6e8e26eb96a259b2db5aeecda1ce2e768bbc35d389d7f320ca3d2bd14e2689bef2f5ac0307eaaabc1924eb972c1563d4646ae131accd39da766257ed35ea36e4222527d1db4fa7b2000aab9eafcceed45e28b5560312d4e2299bd8d1e7fe27d10925966c28d497aec400b4630485e82efbabc00550996bdad5d6a9a8c75952f126d14ad2cff91e16198691a7ef2937de83209285f1fb90944b4e46bca7c856a9ce3da10cdf2a7d00dc2bf4f114bc4d3ed67b91cbde558ce9af86dc81fbdc37f8e301b29e23c1466659c62bdbf8cff5d4c20f0fb0851ec72f5e9385dd40fdd2e3ed67ca4517117825665e50a3e26f73c66998daf18e418e8aef9ce2d20da33c3629db2933640e03e7b44c2edf49e9b482db7b475cfd4c617ae1d46d5c24d697846f9f08561eac2b065f9b382501f6eabf07343ed6c602f61eab99cdb52adf63fd44a8db2d3016387ea708fc1c08591e19b4d9984ebe31edbd684c2ea86526dd8c7732b1d8d9117511dc1b643976d356258fce8313b1cb92682f41ab72dedd766f06de375f9edacbcd0ca8c99b865ea2b7952318ea1fd20775a28028b5cf59dece5de14f615b8df254eee63493a5111ea987224bea006d8f1b60d565eef06ac0da194dba2a6d02e79b2f2f34e9ca6e1984a507319d86e9d4fcaeea41b4b9144e0b1826304d4cc1da61cfc5f8b9850697df8adc5e9d6f3acb3219b02764b4909f2b2b22e799fd66c383414a84a7d791b899d4aa663770009eb122f90282c8cb9cda16aba6897edcf9b32951d0080c0f52be3ca011fbec3fb16423deb47744645c3b05fdbd932edf54ba6efd26e65340a8e9b1d1216582e1b30d64524f8ca2d6c5ba63a38f7120a3ed71bed8960bcac2feee2dd41c90be48e3c11ec518eb3d872779e4765a6cc28c6b0fa71ab57ced73ae963cc630edae4258cba2bf25821a6ae049fec2fca28b5dd1bb004d92924b65701b06dcf37f0ccd147a13a03f9bc0f98b7d78fe9058089756931e2cd0e0ed92ec6759d07b248069526c67e9e6ce095118fd3501ba0f858ef030b76c6f6beb11a09317b5ad25343f4b31aef02bc555951bc7791c2c289ecf94d5544dcd6ad3021ed8e8e3db34b2a73e1eedb57b578b068a5401836d6e382110b73690a94328c404af25e85a8d6b808893d1b71af6a31fadd8a8cc6e31ecc0d9ff7e6b91fd03c274a5c1f1ccd25b61150220a3fddb04c91012f5f7a83a5c90deb2470089d6e38cd5914b9c946eca6e9d31bbf8667d36cf87effc3f3ff283c21dd4137bd569fe7cf758feac94053e4baf7338bb592c8b7c291667fadf4a9bf9a2a154a18f612cbc7f851b3f8f2070e0a9d180622ee4f8e81b0ab250d504cef24116a3ff188cc829fcd8610b56343569e8dc997629410d1967ca9dd1d27eec5e01e4375aad16c46faba268524b154850d0d6fe3a76af2c6aa3e97647c51036049ac565370028d6a439a2672b6face56e1b171496c0722cfa22d9da631be359661617c5d5a2d286c5e19db9452c1e21a0107b6400debda2decb0c838f342dd017cdb2dccdf1fe97e3df3f881856b546997a3fed9e279c720145101567dd56be21688fed66bf9759e432a9aa89cbbd225d13cdea4ca05f7a45cfb6a682a3d5b1e18f7e6cf934fae5098108bae9058d05c3387a01d8d02a656d2bfff67e9f46b2d8a6aac28129e52efddf6e552214c3f8a45bc7a912cca9a7fec1d7d06412c6972cb9e3dc518983f56530b8bffe7f92c4b6eb47d4aef59fb513c4653a42de61bc17ad772'))

    def test_decode_onion_message(self):
        msg = test_vectors['decrypt']['hops'][0]['onion_message']
        msgtype, data = decode_msg(bfh(msg))
        self.assertEqual(msgtype, 'onion_message')
        self.assertEqual(data, {
            'path_key': bfh(test_vectors['route']['first_path_key']),
            'len': 1366,
            'onion_message_packet': ONION_MESSAGE_PACKET,
        })

    def test_decrypt_onion_message(self):
        o = OnionPacket.from_bytes(ONION_MESSAGE_PACKET)
        our_privkey = bfh(test_vectors['decrypt']['hops'][0]['privkey'])
        blinding = bfh(test_vectors['route']['first_path_key'])

        shared_secret = get_ecdh(our_privkey, blinding)
        b_hmac = get_bolt04_onion_key(b'blinded_node_id', shared_secret)
        b_hmac_int = int.from_bytes(b_hmac, byteorder="big")

        our_privkey_int = int.from_bytes(our_privkey, byteorder="big")
        our_privkey_int = our_privkey_int * b_hmac_int % ecc.CURVE_ORDER
        our_privkey = our_privkey_int.to_bytes(32, byteorder="big")

        p = process_onion_packet(o, our_privkey, tlv_stream_name='onionmsg_tlv')

        self.assertEqual(p.hop_data.blind_fields, {})
        self.assertEqual(p.hop_data.hmac, bfh('a5296325ba478ba1e1a9d1f30a2d5052b2e2889bbd64f72c72bc71d8817288a2'))
        self.assertEqual(p.hop_data.payload, {'encrypted_recipient_data': {'encrypted_recipient_data': bfh('49531cf38d3280b7f4af6d6461a2b32e3df50acfd35176fc61422a1096eed4dfc3806f29bf74320f712a61c766e7f7caac0c42f86040125fbaeec0c7613202b206dbdd31fda56394367b66a711bfd7d5bedbe20bed1b')}})
        self.assertEqual(p.hop_data.tlv_stream_name, 'onionmsg_tlv')

        onion_message_bob = test_vectors['decrypt']['hops'][1]['onion_message']
        msgtype, data = decode_msg(bfh(onion_message_bob))
        self.assertEqual(msgtype, 'onion_message')
        self.assertEqual(data, {
            'path_key': bfh(ALICE_TLVS['next_path_key_override']),
            'len': 1366,
            'onion_message_packet': p.next_packet.to_bytes(),
        })

    def test_blinding_privkey(self):
        a = blinding_privkey(bfh('4141414141414141414141414141414141414141414141414141414141414141'),
                             bfh('031b84c5567b126440995d3ed5aaba0565d71e1834604819ff9c17f5e9d5dd078f'))
        self.assertEqual(a, bfh('7e959bf6bdd3a98caf26cbbee7b69678381d5fa2882c6c12eb2042c2367264b0'))

    def test_create_blinded_path(self):
        pubkey = ALICE_PUBKEY
        session_key = bfh('3030303030303030303030303030303030303030303030303030303030303030') # typo?
        final_recipient_data = {'path_id': {'data': bfh('0102')}}
        rp = create_blinded_path(session_key, [pubkey], final_recipient_data)

        self.assertEqual(pubkey, rp.first_node_id)
        self.assertEqual(bfh('022ed557f5ad336b31a49857e4e9664954ac33385aa20a93e2d64bfe7f08f51277'), rp.first_path_key)
        self.assertEqual(b"\x01", rp.num_hops)
        self.assertEqual([{
            'blinded_node_id': bfh('031e5d91e6c417f6e8c16d1086db1887edef7be9334f5e744d04edb8da7507481e'),
            'enclen': 20,
            'encrypted_recipient_data': bfh('2dbaa54a819775aa0548ab85db68c5099e7b1180')
        }], [dataclasses.asdict(p) for p in rp.path])

        # TODO: serialization test to test_lnmsg.py
        with io.BytesIO() as blinded_path_fd:
            OnionWireSerializer.write_field(
                fd=blinded_path_fd,
                field_type='blinded_path',
                count=1,
                value=dataclasses.asdict(rp))
            blinded_path = blinded_path_fd.getvalue()
        self.assertEqual(blinded_path, bfh('02eec7245d6b7d2ccb30380bfbe2a3648cd7a942653f5aa340edcea1f283686619022ed557f5ad336b31a49857e4e9664954ac33385aa20a93e2d64bfe7f08f5127701031e5d91e6c417f6e8c16d1086db1887edef7be9334f5e744d04edb8da7507481e00142dbaa54a819775aa0548ab85db68c5099e7b1180'))

    def prepare_blinded_path_bob_to_dave(self):
        final_recipient_data = {
            'padding': {'padding': bfh(DAVE_TLVS['padding'])},
            'path_id': {'data': bfh(DAVE_TLVS['path_id'])},
            'unknown_tag_65535': {'data': bfh(DAVE_TLVS['unknown_tag_65535'])}
        }
        hop_extras = [
            {'unknown_tag_561': {'data': bfh(BOB_TLVS['unknown_tag_561'])}},
            {'padding': {'padding': bfh(CAROL_TLVS['padding'])}}
        ]
        return create_blinded_path(BLINDING_OVERRIDE_SECRET, [BOB_PUBKEY, CAROL_PUBKEY, DAVE_PUBKEY], final_recipient_data, hop_extras=hop_extras)

    def test_create_onionmessage_to_blinded_path_via_alice(self):
        blinded_path_to_dave = self.prepare_blinded_path_bob_to_dave()
        hop_shared_secrets, blinded_node_ids = get_shared_secrets_along_route([ALICE_PUBKEY], BLINDING_SECRET)
        hops_data = [
            OnionHopsDataSingle(
                tlv_stream_name='onionmsg_tlv',
                blind_fields={
                    'next_node_id': {'node_id': BOB_PUBKEY},
                    'next_path_key_override': {'path_key': bfh(ALICE_TLVS['next_path_key_override'])},
                },
            ),
        ]
        # encrypt encrypted_data_tlv here
        encrypt_hops_recipient_data(hops_data, hop_shared_secrets)

        blinded_path_blinded_ids = []
        for i, x in enumerate(blinded_path_to_dave.path):
            blinded_path_blinded_ids.append(x.blinded_node_id)
            payload = {'encrypted_recipient_data': {'encrypted_recipient_data': x.encrypted_recipient_data}}
            if i == len(blinded_path_to_dave.path) - 1:
                # add final recipient payload
                payload['message'] = {'text': bfh(test_vectors['onionmessage']['unknown_tag_1'])}
            hops_data.append(
                OnionHopsDataSingle(
                    tlv_stream_name='onionmsg_tlv',
                    payload=payload),
            )
        payment_path_pubkeys = blinded_node_ids + blinded_path_blinded_ids
        packet = new_onion_packet(payment_path_pubkeys, SESSION_KEY, hops_data, onion_message=True)
        self.assertEqual(packet.to_bytes(), ONION_MESSAGE_PACKET)


class MockNetwork:
    def __init__(self, *, config: SimpleConfig):
        self.asyncio_loop = get_asyncio_loop()
        self.taskgroup = OldTaskGroup()
        self.config = config
        self.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True


ONION_MESSAGE_CAPABLE_PEER_FEATURES = LnFeatures(LnFeatures.OPTION_ONION_MESSAGE_OPT)

class MockPeer:
    def __init__(self, pubkey, on_send_message=None, their_features=ONION_MESSAGE_CAPABLE_PEER_FEATURES):
        self.pubkey = pubkey
        self.on_send_message = on_send_message
        self.their_features = their_features
        self.closed = False
        try:
            self.initialized = asyncio.get_running_loop().create_future()
            self.initialized.set_result(True)
        except RuntimeError:  # made outside the event loop
            self.initialized = None

    def close_and_cleanup(self):
        self.closed = True

    async def wait_one_htlc_switch_iteration(self, *args):
        pass

    def is_initialized(self):
        return True

    def send_message(self, *args, **kwargs):
        if self.on_send_message:
            self.on_send_message(*args, **kwargs)



class OnionNet:
    """Platurum (BR-614): a small onion message network around the wallet under test. Its nodes have keys chosen by the
    cell; a relay is a MockPeer of the wallet that peels the layer handed to it and passes the rest on (to another node
    of the net, or back to the wallet through `deliver_to_us`); a destination records what it got and, when the cell
    gave it an `answer`, answers on the message's reply path, as a BOLT12 recipient does. Everything happens inside
    the wallet's send, synchronously, unless an answer is deferred by the cell."""

    def __init__(self, lnw, deliver_to_us):
        self.lnw = lnw
        self.deliver_to_us = deliver_to_us
        self.keys = {}  # node_id -> privkey
        self.handed = []  # (relay node id, what our wallet handed it: decoded onion layers) in order
        self.received = []  # (destination node id, recipient_data, payload)
        self.silent = set()  # relays that drop everything
        self.answer = None  # (node_id, payload) -> reply payload or None

    def add_node(self, seed: int) -> bytes:
        priv = bytes([seed]) * 32
        node_id = privkey_to_pubkey(priv)
        self.keys[node_id] = priv
        return node_id

    def add_peer(self, seed: int, *, features=ONION_MESSAGE_CAPABLE_PEER_FEATURES, connect=True) -> MockPeer:
        node_id = self.add_node(seed)
        peer = MockPeer(node_id, on_send_message=lambda *args, _n=node_id, **kw: self.hand_from_us(_n, kw),
                        their_features=features)
        if connect:
            self.lnw.lnpeermgr._peers[node_id] = peer
        return peer

    def hand_from_us(self, node_id: bytes, kwargs: dict):
        self.handed.append(node_id)
        self.hand(node_id, kwargs['path_key'], kwargs['onion_message_packet'])

    @staticmethod
    def peel(privkey: bytes, path_key: bytes, packet: bytes):
        processed = process_onion_packet(
            OnionPacket.from_bytes(packet), blinding_privkey(privkey, path_key), tlv_stream_name='onionmsg_tlv')
        shared_secret = get_ecdh(privkey, path_key)
        recipient_data = decrypt_onionmsg_data_tlv(
            shared_secret=shared_secret,
            encrypted_recipient_data=processed.hop_data.payload['encrypted_recipient_data']['encrypted_recipient_data'])
        if 'next_path_key_override' in recipient_data:
            next_path_key = recipient_data['next_path_key_override']['path_key']
        else:
            next_path_key = next_blinding_from_shared_secret(path_key, shared_secret)
        return processed, recipient_data, next_path_key

    def hand(self, node_id: bytes, path_key: bytes, packet: bytes):
        if node_id in self.silent:
            return
        processed, recipient_data, next_path_key = self.peel(self.keys[node_id], path_key, packet)
        if processed.are_we_final:
            payload = processed.hop_data.payload
            self.received.append((node_id, recipient_data, payload))
            if self.answer and 'reply_path' in payload:
                reply = self.answer(node_id, payload)
                if reply is not None:
                    self.send_on_reply_path(payload['reply_path']['path'], reply)
            return
        next_node = recipient_data['next_node_id']['node_id']
        next_packet = processed.next_packet.to_bytes()
        if next_node == self.lnw.node_keypair.pubkey:
            self.deliver_to_us({'path_key': next_path_key, 'len': len(next_packet), 'onion_message_packet': next_packet})
        elif next_node in self.keys:
            self.hand(next_node, next_path_key, next_packet)

    def onion_on_reply_path(self, reply_path: dict, reply_payload: dict) -> tuple:
        """(first node, path key, packet) of an answer sent on the reply path"""
        path = BlindedPath.from_dict(dict(reply_path))
        hops_data = []
        for i, hop in enumerate(path.path):
            payload = {'encrypted_recipient_data': {'encrypted_recipient_data': hop.encrypted_recipient_data}}
            if i == len(path.path) - 1:
                payload.update(reply_payload)
            hops_data.append(OnionHopsDataSingle(tlv_stream_name='onionmsg_tlv', payload=payload))
        packet = new_onion_packet([h.blinded_node_id for h in path.path], os.urandom(32), hops_data, onion_message=True)
        return path.first_node_id, path.first_path_key, packet.to_bytes()

    def send_on_reply_path(self, reply_path: dict, reply_payload: dict):
        first, path_key, packet = self.onion_on_reply_path(reply_path, reply_payload)
        self.hand(first, path_key, packet)


class TestSendOnionMessageToBlindedPath(ElectrumTestCase):
    """Platurum (BR-614, the first cell of BOLT12 part 2): the blinded-path branch of send_onion_message_to, measured
    against the BOLT4 onion message vector (blinded-onion-message-onion-test.json). Expected values are the vector's:
    the wire message the sender hands to Alice, the path keys, and the private keys of the hops that peel the layers."""

    ROUTE = test_vectors['route']
    DECRYPT_HOPS = test_vectors['decrypt']['hops']
    TEXT = bfh(test_vectors['onionmessage']['unknown_tag_1'])

    def _route_as_blinded_path(self) -> BlindedPath:
        return BlindedPath(
            first_node_id=bfh(self.ROUTE['first_node_id']),
            first_path_key=bfh(self.ROUTE['first_path_key']),
            num_hops=bytes([len(self.ROUTE['hops'])]),
            path=[BlindedPathHop(
                blinded_node_id=bfh(h['blinded_node_id']),
                enclen=len(bfh(h['encrypted_recipient_data'])),
                encrypted_recipient_data=bfh(h['encrypted_recipient_data']),
            ) for h in self.ROUTE['hops']],
        )

    def _wallet_with_peers(self, name: str, *pubkeys: bytes):
        lnw = self.create_mock_lnwallet(name=name)
        sent = []
        for pubkey in pubkeys:
            lnw.lnpeermgr._peers[pubkey] = MockPeer(
                pubkey, on_send_message=lambda *args, _to=pubkey, **kwargs: sent.append((_to, args, kwargs)))
        return lnw, sent

    @staticmethod
    def _peel(path_key: bytes, packet: bytes, privkeys: list) -> tuple:
        """peel the onion hop by hop with the given private keys, as each hop's node would;
        returns (the decrypted recipient data of every hop, the final hop's payload)"""
        onion = OnionPacket.from_bytes(packet)
        recipient_datas = []
        for i, privkey in enumerate(privkeys):
            processed = process_onion_packet(onion, blinding_privkey(privkey, path_key), tlv_stream_name='onionmsg_tlv')
            shared_secret = get_ecdh(privkey, path_key)
            recipient_data = decrypt_onionmsg_data_tlv(
                shared_secret=shared_secret,
                encrypted_recipient_data=processed.hop_data.payload['encrypted_recipient_data']['encrypted_recipient_data'])
            recipient_datas.append(recipient_data)
            if i == len(privkeys) - 1:
                assert processed.are_we_final
                return recipient_datas, processed.hop_data.payload
            assert not processed.are_we_final
            if 'next_path_key_override' in recipient_data:
                path_key = recipient_data['next_path_key_override']['path_key']
            else:
                path_key = next_blinding_from_shared_secret(path_key, shared_secret)
            onion = processed.next_packet

    async def test_introduction_node_is_our_peer_byte_for_byte(self):
        """intro node (Alice) is our peer: the message to Alice equals the vector's, byte for byte"""
        alice = bfh(self.ROUTE['first_node_id'])
        lnw, sent = self._wallet_with_peers('sender', alice)
        send_onion_message_to(lnw, self._route_as_blinded_path(), {'message': {'text': self.TEXT}}, session_key=SESSION_KEY)
        self.assertEqual(1, len(sent))
        to, args, kwargs = sent[0]
        self.assertEqual(alice, to)
        self.assertEqual(('onion_message',), args)
        self.assertEqual(bfh(self.DECRYPT_HOPS[0]['onion_message']), encode_msg('onion_message', **kwargs))
        await lnw.stop()

    async def test_route_to_introduction_node_peeled(self):
        """intro node (Alice) is not our peer: the message goes to our peer P on a route to Alice, and P, Alice, Bob,
        Carol, Dave peel it with their keys (P's chosen here, the rest the vector's) down to Dave's text"""
        p_priv = b'\x50' * 32
        p_pub = privkey_to_pubkey(p_priv)
        alice = bfh(self.ROUTE['first_node_id'])
        lnw, sent = self._wallet_with_peers('sender', p_pub)
        route = [PathEdge(short_channel_id=None, start_node=None, end_node=p_pub),
                 PathEdge(short_channel_id=None, start_node=p_pub, end_node=alice)]
        with patch('electrum.onion_message.create_onion_message_route_to', return_value=route):
            send_onion_message_to(lnw, self._route_as_blinded_path(), {'message': {'text': self.TEXT}})
        self.assertEqual(1, len(sent))
        to, _args, kwargs = sent[0]
        self.assertEqual(p_pub, to)
        privkeys = [p_priv] + [bfh(h['privkey']) for h in self.DECRYPT_HOPS]
        datas, final_payload = self._peel(kwargs['path_key'], kwargs['onion_message_packet'], privkeys)
        self.assertEqual(alice, datas[0]['next_node_id']['node_id'])
        self.assertEqual(bfh(self.ROUTE['first_path_key']), datas[0]['next_path_key_override']['path_key'])
        self.assertEqual([bfh(h['next_node_id']) for h in self.DECRYPT_HOPS[:3]],
                         [d['next_node_id']['node_id'] for d in datas[1:4]])
        self.assertEqual(bfh(DAVE_TLVS['path_id']), datas[4]['path_id']['data'])
        self.assertEqual(self.TEXT, final_payload['message']['text'])
        await lnw.stop()

    async def test_introduction_node_is_us_peeled(self):
        """we are the intro node (Alice): our hop is decrypted locally, the message goes to Bob with the vector's
        override path key, and Bob, Carol, Dave peel it with the vector's keys down to Dave's text"""
        alice_priv = bfh(self.DECRYPT_HOPS[0]['privkey'])
        bob = bfh(self.DECRYPT_HOPS[0]['next_node_id'])
        lnw, sent = self._wallet_with_peers('alice', bob)
        lnw.node_keypair = Keypair(pubkey=privkey_to_pubkey(alice_priv), privkey=alice_priv)
        send_onion_message_to(lnw, self._route_as_blinded_path(), {'message': {'text': self.TEXT}})
        self.assertEqual(1, len(sent))
        to, _args, kwargs = sent[0]
        self.assertEqual(bob, to)
        self.assertEqual(decode_msg(bfh(self.DECRYPT_HOPS[1]['onion_message']))[1]['path_key'], kwargs['path_key'])
        privkeys = [bfh(h['privkey']) for h in self.DECRYPT_HOPS[1:]]
        datas, final_payload = self._peel(kwargs['path_key'], kwargs['onion_message_packet'], privkeys)
        self.assertEqual([bfh(h['next_node_id']) for h in self.DECRYPT_HOPS[1:3]],
                         [d['next_node_id']['node_id'] for d in datas[0:2]])
        self.assertEqual(bfh(DAVE_TLVS['path_id']), datas[2]['path_id']['data'])
        self.assertEqual(self.TEXT, final_payload['message']['text'])
        await lnw.stop()


class TestOnionMessageManager(ElectrumTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        console_stderr_handler.setLevel(logging.DEBUG)

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

        def keypair(privkey: ECPrivkey):
            priv = privkey.get_secret_bytes()
            return Keypair(pubkey=privkey_to_pubkey(priv), privkey=priv)

        self.alice = keypair(ECPrivkey(privkey_bytes=b'\x41'*32))
        self.bob = keypair(ECPrivkey(privkey_bytes=b'\x42'*32))
        self.carol = keypair(ECPrivkey(privkey_bytes=b'\x43'*32))
        self.dave = keypair(ECPrivkey(privkey_bytes=b'\x44'*32))
        self.eve = keypair(ECPrivkey(privkey_bytes=b'\x45'*32))
        self.fred = keypair(ECPrivkey(privkey_bytes=b'\x46'*32))

    async def run_test1(self, t):
        t1 = t.submit_send(
            payload={'message': {'text': 'alice_timeout'.encode('utf-8')}},
            node_id_or_blinded_paths=self.alice.pubkey)

        with self.assertRaises(Timeout):
            await t1

    async def run_test2(self, t):
        t2 = t.submit_send(
            payload={'message': {'text': 'bob_slow_timeout'.encode('utf-8')}},
            node_id_or_blinded_paths=self.bob.pubkey)

        with self.assertRaises(Timeout):
            await t2

    async def run_test3(self, t, rkey):
        t3 = t.submit_send(
            payload={'message': {'text': 'carol_with_immediate_reply'.encode('utf-8')}},
            node_id_or_blinded_paths=self.carol.pubkey,
            key=rkey)

        t3_result = await t3
        self.assertEqual(t3_result, ({'path_id': {'data': b'electrum' + rkey}}, {}))

    async def run_test4(self, t, rkey):
        t4 = t.submit_send(
            payload={'message': {'text': 'dave_with_slow_reply'.encode('utf-8')}},
            node_id_or_blinded_paths=self.dave.pubkey,
            key=rkey)

        t4_result = await t4
        self.assertEqual(t4_result, ({'path_id': {'data': b'electrum' + rkey}}, {}))

    async def run_test5(self, t):
        t5 = t.submit_send(
            payload={'message': {'text': 'no_peer'.encode('utf-8')}},
            node_id_or_blinded_paths=self.eve.pubkey)

        # will not find route to eve, but has eve's address, but we are configured to not direct connect
        with self.assertRaises(NoRouteFound) as c:
            await t5
        self.assertEqual(c.exception.peer_address, LNPeerAddr('localhost', 1234, self.eve.pubkey))

    async def run_test6(self, t, rkey):
        # bob will not reply, fred will
        t6 = t.submit_send(
            payload={'message': {'text': 'send_dest_roundrobin'.encode('utf-8')}},
            node_id_or_blinded_paths=[self.bob.pubkey, self.fred.pubkey],
            key=rkey
        )

        t6_result = await t6
        self.assertEqual(t6_result, ({'path_id': {'data': b'electrum' + rkey}}, {}))

    async def test_request_and_reply(self):
        n = MockNetwork(config=self.config)
        lnw = self.create_mock_lnwallet(name='test_request_and_reply')

        # mock add_peer: a direct connection to the destination would be made here (Platurum, BR-614: it must not be,
        # without the person's consent; the calls are recorded and checked below)
        connect_attempts = []

        async def mock__add_peer(host, port, node_id):
            connect_attempts.append(node_id)
            mock_peer = MockPeer(pubkey=node_id)
            # lnw.lnpeermgr._peers[node_id] = mock_peer
            return mock_peer
        lnw.lnpeermgr._add_peer = mock__add_peer

        def slow(*args, **kwargs):
            time.sleep(2*TIME_STEP)

        def withreply(key, *args, **kwargs):
            t.on_onion_message_received({'path_id': {'data': b'electrum' + key}}, {})

        def slowwithreply(key, *args, **kwargs):
            time.sleep(2*TIME_STEP)
            t.on_onion_message_received({'path_id': {'data': b'electrum' + key}}, {})

        rkey1 = bfh('0102030405060708')
        rkey2 = bfh('0102030405060709')
        rkey3 = bfh('010203040506070a')

        lnw.lnpeermgr._peers[self.alice.pubkey] = MockPeer(self.alice.pubkey)
        lnw.lnpeermgr._peers[self.bob.pubkey] = MockPeer(self.bob.pubkey, on_send_message=slow)
        lnw.lnpeermgr._peers[self.carol.pubkey] = MockPeer(self.carol.pubkey, on_send_message=partial(withreply, rkey1))
        lnw.lnpeermgr._peers[self.dave.pubkey] = MockPeer(self.dave.pubkey, on_send_message=partial(slowwithreply, rkey2))
        lnw.channel_db._addresses[self.eve.pubkey] = {NetAddress('localhost', '1234'): int(time.time())}
        lnw.lnpeermgr._peers[self.fred.pubkey] = MockPeer(self.fred.pubkey, on_send_message=partial(withreply, rkey3))
        t = OnionMessageManager(lnw)
        t.start_network(network=n)

        try:
            await asyncio.sleep(TIME_STEP)
            self.logger.debug('tests in sequence')
            await self.run_test1(t)
            await self.run_test2(t)
            await self.run_test3(t, rkey1)
            await self.run_test4(t, rkey2)
            await self.run_test5(t)
            await asyncio.sleep(2 * TIME_STEP)
            self.assertEqual([], connect_attempts)  # eve's address is known, but no connection without consent
            await self.run_test6(t, rkey3)
            self.logger.debug('tests in parallel')
            async with OldTaskGroup() as group:
                await group.spawn(self.run_test1(t))
                await group.spawn(self.run_test2(t))
                await group.spawn(self.run_test3(t, rkey1))
                await group.spawn(self.run_test4(t, rkey2))
                await group.spawn(self.run_test5(t))
                await group.spawn(self.run_test6(t, rkey3))
            await asyncio.sleep(2 * TIME_STEP)
            self.assertEqual([], connect_attempts)
        finally:
            await asyncio.sleep(TIME_STEP)

            self.logger.debug('stopping manager')
            await t.stop()
            await lnw.stop()

    async def test_forward(self):
        n = MockNetwork(config=self.config)
        lnw = self.create_mock_lnwallet(name='alice')
        lnw.node_keypair = self.alice

        self.was_sent = False

        def on_send(to: str, *args, **kwargs):
            self.assertEqual(to, 'bob')
            self.was_sent = True
            # validate what's sent to bob
            self.assertEqual(bfh(HOPS[1]['E']), kwargs['blinding'])
            message_type, payload = decode_msg(bfh(test_vectors['decrypt']['hops'][1]['onion_message']))
            self.assertEqual(message_type, 'onion_message')
            self.assertEqual(payload['onion_message_packet'], kwargs['onion_message_packet'])

        lnw.lnpeermgr._peers[self.bob.pubkey] = MockPeer(self.bob.pubkey, on_send_message=partial(on_send, 'bob'))
        lnw.lnpeermgr._peers[self.carol.pubkey] = MockPeer(self.carol.pubkey, on_send_message=partial(on_send, 'carol'))
        t = OnionMessageManager(lnw)
        t.start_network(network=n)

        onionmsg = bfh(test_vectors['onionmessage']['onion_message_packet'])
        try:
            t.on_onion_message({
                'path_key': bfh(test_vectors['route']['first_path_key']),
                'len': len(onionmsg),
                'onion_message_packet': onionmsg
            })
        finally:
            await asyncio.sleep(2*TIME_STEP)

            self.logger.debug('stopping manager')
            await t.stop()
            await lnw.stop()

        self.assertTrue(self.was_sent)

    async def test_receive_unsolicited(self):
        n = MockNetwork(config=self.config)
        lnw = self.create_mock_lnwallet(name='dave')
        lnw.node_keypair = self.dave

        t = OnionMessageManager(lnw)
        t.start_network(network=n)

        self.received_unsolicited = False

        def my_on_onion_message_received_unsolicited(*args, **kwargs):
            self.received_unsolicited = True

        t.on_onion_message_received_unsolicited = my_on_onion_message_received_unsolicited
        packet = bfh(test_vectors['decrypt']['hops'][3]['onion_message'])
        message_type, payload = decode_msg(packet)
        try:
            t.on_onion_message(payload)
            self.assertTrue(self.received_unsolicited)
        finally:
            await asyncio.sleep(TIME_STEP)

            self.logger.debug('stopping manager')
            await t.stop()
            await lnw.stop()

    async def _receive_mutated_onion_message(self, mutate) -> list:
        """feed a (possibly mutated) onion_message to dave, return received unsolicited messages.
        on_onion_message must not raise, as that would disconnect the peer relaying the message."""
        n = MockNetwork(config=self.config)
        lnw = self.create_mock_lnwallet(name='dave')
        lnw.node_keypair = self.dave

        t = OnionMessageManager(lnw)
        t.start_network(network=n)

        received = []
        t.on_onion_message_received_unsolicited = lambda *args, **kwargs: received.append(args)
        packet = bfh(test_vectors['decrypt']['hops'][3]['onion_message'])
        message_type, payload = decode_msg(packet)
        try:
            t.on_onion_message(mutate(dict(payload)))
        finally:
            await asyncio.sleep(TIME_STEP)

            self.logger.debug('stopping manager')
            await t.stop()
            await lnw.stop()
        return received

    async def test_receive_valid(self):
        received = await self._receive_mutated_onion_message(lambda payload: payload)
        self.assertEqual(1, len(received))

    async def test_receive_bad_mac_is_dropped(self):
        def flip_last_byte(payload):
            packet = bytearray(payload['onion_message_packet'])
            packet[-1] ^= 1
            payload['onion_message_packet'] = bytes(packet)
            return payload
        received = await self._receive_mutated_onion_message(flip_last_byte)
        self.assertEqual([], received)

    async def test_receive_short_packet_is_dropped(self):
        def truncate(payload):
            payload['onion_message_packet'] = b'\x00' * 10
            payload['len'] = 10
            return payload
        received = await self._receive_mutated_onion_message(truncate)
        self.assertEqual([], received)

    def _onion_message_to_dave_with_dummy_hops(self, dummy_hops: int) -> dict:
        session_key = os.urandom(32)
        blinded_path = create_blinded_path(
            session_key, [self.dave.pubkey] * (dummy_hops + 1), {'path_id': {'data': b'dummy_hops_test'}})
        hops_data = []
        for i, hop in enumerate(blinded_path.path):
            payload = {'encrypted_recipient_data': {'encrypted_recipient_data': hop.encrypted_recipient_data}}
            if i == len(blinded_path.path) - 1:
                payload['message'] = {'text': b'hello'}
            hops_data.append(OnionHopsDataSingle(tlv_stream_name='onionmsg_tlv', payload=payload))
        blinded_node_ids = [hop.blinded_node_id for hop in blinded_path.path]
        packet = new_onion_packet(blinded_node_ids, os.urandom(32), hops_data, onion_message=True).to_bytes()
        return {
            'path_key': blinded_path.first_path_key,
            'len': len(packet),
            'onion_message_packet': packet,
        }

    async def test_receive_dummy_hops(self):
        payload = self._onion_message_to_dave_with_dummy_hops(OnionMessageManager.MAX_DUMMY_HOPS)
        received = await self._receive_mutated_onion_message(lambda _: payload)
        self.assertEqual(1, len(received))

    async def test_receive_too_many_dummy_hops_is_dropped(self):
        payload = self._onion_message_to_dave_with_dummy_hops(OnionMessageManager.MAX_DUMMY_HOPS + 1)
        received = await self._receive_mutated_onion_message(lambda _: payload)
        self.assertEqual([], received)


class TestOnionMessageUtils(TestPeer):

    async def test_get_blinded_paths_to_me_payment(self):
        # A <- B (alice generates blinded path from bob to herself)
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        alice, bob = graph.workers.values()

        # store bobs channel_update in alice
        alice_chan = graph.channels[('alice', 'bob')][0]
        bob_chan = graph.channels[('bob', 'alice')][0]
        bob_update_raw = bob_chan.get_outgoing_gossip_channel_update()
        bob_update = decode_msg(bob_update_raw)[1]
        bob_update['raw'] = bob_update_raw
        alice_chan.set_remote_update(bob_update)
        alice.lnpeermgr.get_peer_by_pubkey(bob.node_keypair.pubkey).their_features |= LnFeatures.OPTION_ROUTE_BLINDING_OPT

        final_recipient_data = {'path_id': {'data': os.urandom(32)}}
        blinded_path_infos = get_blinded_paths_to_me(alice, final_recipient_data, onion_message=False)

        self.assertEqual(len(blinded_path_infos), 1)

        self.assertEqual(blinded_path_infos[0].payinfo.to_dict(), {
            'fee_base_msat': bob_chan.forwarding_fee_base_msat,
            'fee_proportional_millionths': bob_chan.forwarding_fee_proportional_millionths,
            'cltv_expiry_delta': bob_chan.forwarding_cltv_delta + MIN_FINAL_CLTV_DELTA_ACCEPTED + MIN_FINAL_CLTV_DELTA_BUFFER_INVOICE,
            'htlc_minimum_msat': bob_chan.config[REMOTE].htlc_minimum_msat,
            'htlc_maximum_msat': min(bob_chan.config[REMOTE].max_htlc_value_in_flight_msat, 1000 * bob_chan.constraints.capacity),
            'flen': 0,
            'features': bytes(0),
        })

        blinded_path = blinded_path_infos[0].path
        self.assertEqual(len(blinded_path.path), 2)
        self.assertEqual(blinded_path.first_node_id, bob.node_keypair.pubkey)
        self.assertEqual(len(blinded_path.first_path_key), 33)
        self.assertEqual(blinded_path.num_hops, len(blinded_path.path).to_bytes(length=1, byteorder='big'))
        self.assertIsNotNone(blinded_path.path[0].blinded_node_id)
        self.assertIsNotNone(blinded_path.path[0].encrypted_recipient_data)

    async def test_create_route_to_introduction_point(self):
        # A -- B -- C -- D -- E
        # Alice constructs route to Edward as introduction point to some blinded path
        line_graph = self.GRAPH_DEFINITIONS['line_graph']
        graph = self.prepare_chans_and_peers_in_graph(line_graph)
        alice, bob, carol, dave, edward = graph.workers.values()

        session_key = os.urandom(32)
        introduction_point = edward.node_keypair.pubkey
        first_path_key = ecc.ECPrivkey.generate_random_key().get_public_key_bytes()
        # disable sanity checks for this one object only: a class-wide override would outlive the
        # test and make every later BlindedPath in the same process skip its checks
        with patch.object(BlindedPath, '__post_init__', lambda _: None):
            blinded_path = BlindedPath(
                first_path_key=first_path_key,
                first_node_id=None,
                num_hops=None,
                path=None,
            )
        # the checks are back once the override's scope ends: a path with 0 hops is refused
        with self.assertRaises(ValueError):
            BlindedPath(first_node_id=introduction_point, first_path_key=first_path_key, num_hops=b'\x00', path=[])
        with self.assertRaises(NoRouteFound):
            create_route_to_introduction_point(alice, blinded_path, introduction_point, session_key)

        for name, definition in line_graph.items():
            for channel_partner in definition.get('channels', {}):
                inject_chan_into_gossipdb(
                    channel_db=alice.channel_db,
                    chanAB=graph.channels[(name, channel_partner)][0],
                    chanBA=graph.channels[(channel_partner, name)][0],
                )

        # patch is_onion_message_node so we don't have to inject node announcements
        with patch('electrum.onion_message.is_onion_message_node', return_value=True):
            r = create_route_to_introduction_point(alice, blinded_path, introduction_point, session_key)
        peer, path_key, hops_data, blinded_node_ids = r
        # alice hands the onion over to bob
        self.assertEqual(peer.pubkey, bob.lnpeermgr.node_keypair.pubkey)

        self.assertEqual(path_key, ecc.ECPrivkey(session_key).get_public_key_bytes())
        self.assertEqual(len(hops_data), 3)
        self.assertEqual(len(hops_data), len(blinded_node_ids))

        # bob unwraps the first layer, sees the next peer, next peer should be carol
        self.assertEqual(hops_data[0].blind_fields['next_node_id']['node_id'], carol.lnpeermgr.node_keypair.pubkey)
        self.assertEqual(hops_data[1].blind_fields['next_node_id']['node_id'], dave.lnpeermgr.node_keypair.pubkey)
        self.assertEqual(hops_data[2].blind_fields['next_node_id']['node_id'], edward.lnpeermgr.node_keypair.pubkey)
        self.assertEqual(hops_data[2].blind_fields['next_path_key_override']['path_key'], first_path_key)

        # verify that the recipient data is encrypted to the correct node
        hop_shared_secrets, blinded_node_ids = get_shared_secrets_along_route(
            (bob.node_keypair.pubkey, carol.node_keypair.pubkey, dave.node_keypair.pubkey),
            session_key)
        for hop, ss in zip(hops_data, hop_shared_secrets):
            encrypted_recipient_data = hop.payload['encrypted_recipient_data']['encrypted_recipient_data']
            decrypt_onionmsg_data_tlv(
                shared_secret=ss,
                encrypted_recipient_data=encrypted_recipient_data,
            )

        # now Bob is IP, Alice is directly connected to IP
        introduction_point = bob.node_keypair.pubkey
        r = create_route_to_introduction_point(alice, blinded_path, introduction_point, session_key)
        peer, path_key, hops_data, blinded_node_ids = r
        self.assertEqual(path_key, first_path_key)
        self.assertEqual(len(hops_data), 0)
        self.assertEqual(len(blinded_node_ids), 0)
        alice_bob_peer = alice.lnpeermgr.get_peer_by_pubkey(bob.node_keypair.pubkey)
        self.assertIsNotNone(alice_bob_peer)
        self.assertEqual(peer, alice_bob_peer)


class _OpenChannel:
    """a channel of ours with the peer, as far as the relay choice asks"""
    def is_open(self):
        return True

    def is_closed(self):
        return False


class _RequestCase(ElectrumTestCase):
    """Platurum (BR-614): a wallet, its onion message net, and a request of its manager (request_with_reply) whose
    answer is any `invoice` payload: the order of attempts, measured on what the net's nodes saw."""

    REPLY = {'invoice': {'invoice': b'an answer'}}

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.lnw = self.create_mock_lnwallet(name='payer')
        self.mgr = self.lnw.onion_message_manager
        self.mgr.RELAY_WAIT = 5 * TIME_STEP
        self.mgr.REQUEST_DEADLINE = 50 * TIME_STEP
        self.mgr.SEND_GAP = TIME_STEP
        self.net = OnionNet(self.lnw, lambda payload: self.mgr.on_onion_message(payload, reply_only=True))
        self.channel_peers = set()
        self.lnw.channels_for_peer = lambda node_id: {b'c': _OpenChannel()} if node_id in self.channel_peers else {}
        self.windows = []
        orig_wait = self.mgr._wait_for_reply

        async def counted_wait(future, timeout):
            self.windows.append(timeout)
            await orig_wait(future, timeout)
        self.mgr._wait_for_reply = counted_wait
        self.connects = []
        self.connectable = {}  # node_id -> MockPeer that a connection to it gives

        async def mock_add_peer(host, port, node_id):
            self.connects.append(node_id)
            peer = self.connectable.get(node_id)
            if peer is None:
                raise ConnectionRefusedError
            self.lnw.lnpeermgr._peers[node_id] = peer
            return peer
        self.lnw.lnpeermgr._add_peer = mock_add_peer
        self.recipient = self.net.add_node(0x61)
        self.net.answer = lambda node_id, payload: self.REPLY if node_id == self.recipient else None

    def on_reply(self, wait):
        def handler(recipient_data, payload):
            if not wait.future.done():
                wait.future.set_result({'invoice': dict(payload['invoice'])})
        return handler

    async def request(self, *, destinations=None, path_id=None, **kwargs):
        wait = ReplyWait()
        path_id = path_id or os.urandom(32)

        def make_payload(reply_path):
            return {'invoice_request': {'invoice_request': b'please'},
                    'reply_path': {'path': dataclasses.asdict(reply_path)}}
        await self.mgr.request_with_reply(
            make_payload=make_payload, destinations=destinations or [self.recipient], path_id=path_id,
            on_reply=self.on_reply(wait), wait=wait, **kwargs)
        return wait.future.result()

    def map_node(self, node_id: bytes, *, features=LnFeatures.OPTION_ONION_MESSAGE_OPT, address=('10.0.0.1', 9735)):
        db = self.lnw.channel_db
        db._nodes[node_id] = NodeInfo(node_id=node_id, features=int(features), timestamp=int(time.time()),
                                      alias='n', raw=None)
        if address:
            db._addresses[node_id] = {NetAddress(address[0], str(address[1])): int(time.time())}

    def reply_path_first_nodes(self):
        out = []
        for _node, _rd, payload in self.net.received:
            out.append(BlindedPath.from_dict(dict(payload['reply_path']['path'])).first_node_id)
        return out


class TestRequestWithReply(_RequestCase):
    """Platurum (BR-614): the owner's order of attempts (BR-605): who is tried, when the next one, where the consent
    stops it. Expected values: the node ids the cell made, what its net's nodes saw."""

    async def test_step1_channel_peer_with_39_relays_and_reply_path_through_it(self):
        """O1, G7b: a channel peer without 39 is skipped; the one with 39 relays; the reply path starts at it; its answer
        (given inside our send) resolves the request"""
        no39 = self.net.add_peer(0x51, features=LnFeatures(0))
        relay = self.net.add_peer(0x52)
        self.channel_peers |= {no39.pubkey, relay.pubkey}
        self.assertEqual(self.REPLY, await self.request())
        self.assertEqual([relay.pubkey], self.net.handed)
        self.assertEqual([relay.pubkey], self.reply_path_first_nodes())
        self.assertEqual([], self.windows)  # answered at once: no window waited

    async def test_step1_incoming_channelless_peer_not_taken(self):
        """O1b (R4): an incoming connection without a channel is not a relay; our own outgoing one is"""
        incoming = self.net.add_peer(0x53)
        incoming.transport = LNResponderTransport.__new__(LNResponderTransport)
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request()
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.net.handed)
        outgoing = self.net.add_peer(0x54)
        self.assertEqual(self.REPLY, await self.request())
        self.assertEqual([outgoing.pubkey], self.net.handed)

    async def test_silent_relay_then_next(self):
        """O2, O3: the first relay is silent for its window; the next one gets the request with a reply path through
        itself"""
        first = self.net.add_peer(0x55)
        second = self.net.add_peer(0x56)
        self.channel_peers |= {first.pubkey, second.pubkey}
        self.net.silent.add(first.pubkey)
        self.mgr._relays_step1 = lambda: [first, second]
        self.assertEqual(self.REPLY, await self.request())
        self.assertEqual([first.pubkey, second.pubkey], self.net.handed)
        self.assertEqual([second.pubkey], self.reply_path_first_nodes())
        self.assertEqual([self.mgr.RELAY_WAIT], self.windows)

    async def test_step3_connects_relay_from_map_and_closes_it(self):
        """O4, N13: no peer: a node of the map with 39 and an address is connected, relays, and is closed after"""
        relay = self.net.add_peer(0x57, connect=False)
        self.map_node(relay.pubkey)
        self.connectable[relay.pubkey] = relay
        self.assertEqual(self.REPLY, await self.request())
        self.assertEqual([relay.pubkey], self.connects)
        self.assertEqual([relay.pubkey], self.net.handed)
        self.assertTrue(relay.closed)

    async def test_temporary_connection_closed_without_answer(self):
        """N13 (review 1 A-F2): the connection step 3 opened is closed also when the request ends without an answer
        (NO_ANSWER), and when it is cancelled from outside inside the relay's window"""
        with self.subTest('no answer'):
            relay = self.net.add_peer(0x79, connect=False)
            self.map_node(relay.pubkey)
            self.connectable[relay.pubkey] = relay
            self.net.silent.add(relay.pubkey)
            with self.assertRaises(Bolt12RequestError) as c:
                await self.request()
            self.assertEqual(RequestFailure.NO_ANSWER, c.exception.kind)
            self.assertEqual([relay.pubkey], self.connects)
            self.assertTrue(relay.closed)
        with self.subTest('cancel'):
            self.lnw.lnpeermgr._peers.clear()
            self.lnw.channel_db._nodes.clear()
            self.lnw.channel_db._addresses.clear()
            self.connects.clear()
            self.net.handed.clear()
            relay = self.net.add_peer(0x7a, connect=False)
            self.map_node(relay.pubkey)
            self.connectable[relay.pubkey] = relay
            self.net.silent.add(relay.pubkey)
            self.mgr.RELAY_WAIT = self.mgr.REQUEST_DEADLINE = 1000 * TIME_STEP  # the cancel comes inside the window
            task = asyncio.ensure_future(self.request())
            for _ in range(1000):
                if self.net.handed:
                    break
                await asyncio.sleep(0)
            self.assertEqual([relay.pubkey], self.net.handed)
            self.assertFalse(relay.closed)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(relay.closed)

    async def test_step3_skips_66_67_and_non_39(self):
        """a map node announcing only-channels (67) or no 39 is not connected"""
        only_channels = self.net.add_peer(0x58, connect=False)
        self.map_node(only_channels.pubkey, features=LnFeatures.OPTION_ONION_MESSAGE_OPT
                      | LnFeatures.OPTION_ONION_MESSAGE_ONLY_CHANNELS_OPT)
        no39 = self.net.add_peer(0x59, connect=False)
        self.map_node(no39.pubkey, features=LnFeatures(0))
        self.connectable.update({only_channels.pubkey: only_channels, no39.pubkey: no39})
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request()
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.connects)

    async def test_step3_never_the_recipient(self):
        """O10 (E1): the only map node with 39 and an address is the recipient itself: step 3 does not take it, step 4
        asks for consent"""
        self.map_node(self.recipient)
        with self.assertRaises(Bolt12DirectConsentNeeded) as c:
            await self.request()
        self.assertEqual(self.recipient, c.exception.node_id)
        self.assertEqual(LNPeerAddr('10.0.0.1', 9735, self.recipient), c.exception.address)
        self.assertEqual([], self.connects)

    async def test_step3_never_a_node_of_the_offer(self):
        """O10b (E1, review 1 A-F1): through request_bolt12_invoice, step 3 connects to no node the offer names, each
        in the map with 39 and an address, nobody our peer: (a) the issuer of an offer with a blinded path (step 4 then
        asks for the introduction node); (b) the introduction node of the fourth path, past the three the request is
        sent to"""
        def offer_path(entry: bytes) -> BlindedPath:
            return create_blinded_path(os.urandom(32), [entry, self.recipient], {'path_id': {'data': b'offer'}})

        with self.subTest('issuer of an offer with a path'):
            entry = self.net.add_node(0x74)
            self.map_node(self.recipient)
            self.map_node(entry, features=LnFeatures(0))
            offer = BOLT12Offer(offer_description='coffee', offer_issuer_id=self.recipient,
                                offer_paths=(offer_path(entry),))
            with self.assertRaises(Bolt12DirectConsentNeeded) as c:
                await self.lnw.request_bolt12_invoice(offer, amount_msat=21_000)
            self.assertEqual([], self.connects)
            self.assertEqual(entry, c.exception.node_id)
        with self.subTest('introduction node of the fourth path'):
            self.lnw.channel_db._nodes.clear()
            self.lnw.channel_db._addresses.clear()
            self.connects.clear()
            self.assertEqual(3, self.mgr.MAX_DESTINATIONS)  # the fourth path is past the ones the request is sent to
            entries = [self.net.add_node(seed) for seed in (0x75, 0x76, 0x77, 0x78)]
            self.map_node(entries[3])
            offer = BOLT12Offer(offer_description='coffee', offer_paths=tuple(offer_path(e) for e in entries))
            with self.assertRaises(Bolt12RequestError) as c:
                await self.lnw.request_bolt12_invoice(offer, amount_msat=21_000)
            self.assertEqual([], self.connects)
            self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)

    async def test_step4_consent_without_proxy(self):
        """O5 (N3): a proxy configured but disabled: the consent is asked; without a callback, the distinct exception"""
        self.map_node(self.recipient, features=LnFeatures(0))
        proxy = self.lnw.network.proxy
        proxy.mode, proxy.host, proxy.port, proxy.enabled = 'socks5', '127.0.0.1', '9050', False
        with self.assertRaises(Bolt12DirectConsentNeeded):
            await self.request()
        asked = []

        async def no(node_id, address):
            asked.append(node_id)
            return False
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request(direct_consent=no)
        self.assertEqual([self.recipient], asked)
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.connects)

    async def test_step4_under_proxy_without_asking(self):
        """O6 (N3): with the proxy enabled, the direct connection is made without asking"""
        self.map_node(self.recipient, features=LnFeatures(0))
        self.lnw.network.proxy.enabled = True
        recipient_peer = MockPeer(self.recipient, on_send_message=lambda *a, **kw: self.net.hand_from_us(self.recipient, kw))
        self.connectable[self.recipient] = recipient_peer
        self.assertEqual(self.REPLY, await self.request())
        self.assertEqual([self.recipient], self.connects)
        self.assertTrue(recipient_peer.closed)

    async def test_consent_after_budget_exhausted(self):
        """O11 (E2, N13): the relays use up the network budget in silence; the person says yes later: step 4 runs in its
        own window and the answer comes; the connection is closed after"""
        silent = self.net.add_peer(0x5a)
        self.channel_peers.add(silent.pubkey)
        self.net.silent.add(silent.pubkey)
        self.mgr.REQUEST_DEADLINE = self.mgr.RELAY_WAIT
        self.map_node(self.recipient, features=LnFeatures(0))
        recipient_peer = MockPeer(self.recipient, on_send_message=lambda *a, **kw: self.net.hand_from_us(self.recipient, kw))
        self.connectable[self.recipient] = recipient_peer

        async def yes_later(node_id, address):
            await asyncio.sleep(3 * self.mgr.REQUEST_DEADLINE)
            return True
        self.assertEqual(self.REPLY, await self.request(direct_consent=yes_later))
        self.assertEqual([silent.pubkey, self.recipient], self.net.handed)
        self.assertTrue(recipient_peer.closed)

    async def test_answer_during_consent_no_connection(self):
        """O11b (R3): the answer through a relay comes while the person is asked: no direct connection"""
        late = self.net.add_peer(0x5b)
        self.channel_peers.add(late.pubkey)
        self.map_node(self.recipient, features=LnFeatures(0))
        self.connectable[self.recipient] = MockPeer(self.recipient)
        deferred = []
        self.net.answer = lambda node_id, payload: deferred.append(payload) and None

        async def yes_after_answer(node_id, address):
            reply_path = deferred[0]['reply_path']['path']
            self.net.send_on_reply_path(reply_path, self.REPLY)
            return True
        self.assertEqual(self.REPLY, await self.request(direct_consent=yes_after_answer))
        self.assertEqual([], self.connects)

    async def test_connection_someone_else_made_left_open(self):
        """review 1 A-F4: while the person is asked, a connection with the recipient comes up that this request did not
        make (the recipient connects to us, or the person connects by hand): the request uses it and leaves it open"""
        self.map_node(self.recipient, features=LnFeatures(0))
        theirs = MockPeer(self.recipient, on_send_message=lambda *a, **kw: self.net.hand_from_us(self.recipient, kw))
        peers = self.lnw.lnpeermgr._peers

        async def add_peer(host, port, node_id):  # as LNPeerManager._add_peer: a connected node's peer is returned
            if node_id in peers:
                return peers[node_id]
            self.connects.append(node_id)
            raise ConnectionRefusedError
        self.lnw.lnpeermgr._add_peer = add_peer

        async def yes_and_connected_meanwhile(node_id, address):
            peers[node_id] = theirs
            return True
        self.assertEqual(self.REPLY, await self.request(direct_consent=yes_and_connected_meanwhile))
        self.assertFalse(theirs.closed)
        self.assertEqual(([], {}), (self.connects, self.mgr._temporary_peers))

    async def test_direct_target_skips_steps_1_and_3(self):
        """O12 (E2): repeated after consent with direct_target: no relay of steps 1 and 3 is tried"""
        relay = self.net.add_peer(0x5c)
        self.channel_peers.add(relay.pubkey)
        self.map_node(self.recipient, features=LnFeatures(0))
        recipient_peer = MockPeer(self.recipient, on_send_message=lambda *a, **kw: self.net.hand_from_us(self.recipient, kw))
        self.connectable[self.recipient] = recipient_peer
        self.assertEqual(self.REPLY, await self.request(direct_target=self.recipient))
        self.assertEqual([self.recipient], self.net.handed)
        self.assertEqual([self.recipient], self.connects)

    async def test_direct_target_connects_to_it_alone(self):
        """O12b (E2, review 1 A-F3): two paths whose introduction nodes X and Y both have an address, Y sorting first;
        repeated after the consent for X (direct_target=X): step 4 connects to X alone; X is silent: NO_ANSWER"""
        a, b = self.net.add_peer(0x7b, connect=False), self.net.add_peer(0x7c, connect=False)
        x, y = (a, b) if b.pubkey < a.pubkey else (b, a)
        self.assertLess(y.pubkey, x.pubkey)
        for node in (x, y):
            self.map_node(node.pubkey, features=LnFeatures(0))
            self.connectable[node.pubkey] = node
            self.net.silent.add(node.pubkey)
        paths = [create_blinded_path(os.urandom(32), [n.pubkey, self.recipient], {'path_id': {'data': b'offer'}})
                 for n in (x, y)]
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request(destinations=paths, direct_target=x.pubkey)
        self.assertEqual([x.pubkey], self.connects)
        self.assertEqual(RequestFailure.NO_ANSWER, c.exception.kind)

    async def test_no_relay_at_once(self):
        """O7 (N2): no peer, no map node, no address of the recipient: NO_RELAY without any reply window"""
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request()
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.windows)

    async def test_unreachable_destination_at_once(self):
        """O8 (N2, R5): a sciddir introduction node the map does not know: UNREACHABLE before any relay, no window"""
        relay = self.net.add_peer(0x5d)
        self.channel_peers.add(relay.pubkey)
        path = create_blinded_path(os.urandom(32), [self.recipient], {'path_id': {'data': b'x'}})
        sciddir_path = dataclasses.replace(path, first_node_id=bytes([0]) + bytes(ShortChannelID.from_components(1, 2, 3)))
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request(destinations=[sciddir_path])
        self.assertEqual(RequestFailure.UNREACHABLE, c.exception.kind)
        self.assertEqual(([], []), (self.net.handed, self.windows))

    async def test_every_send_fails_unreachable(self):
        """O8b (R5): relays exist but no message could be sent through any: UNREACHABLE, no window"""
        relay = self.net.add_peer(0x5e)
        self.channel_peers.add(relay.pubkey)

        def failing_send(*args, **kwargs):
            raise NoRouteFound('no route')
        with patch('electrum.onion_message.send_onion_message_to', failing_send):
            with self.assertRaises(Bolt12RequestError) as c:
                await self.request()
        self.assertEqual(RequestFailure.UNREACHABLE, c.exception.kind)
        self.assertEqual([], self.windows)

    async def test_sciddir_direction(self):
        """O13 (E6): the introduction node of a sciddir path is node_id_1 of the channel for direction 0, node_id_2 for
        direction 1 (BOLT1); the sciddir paths are those of the offers vectors 15 and 17"""
        vectors = {v['description']: v for v in json.load(open(os.path.join(os.path.dirname(__file__), 'bolt12_offers_test.json')))}
        from electrum.bolt12 import BOLT12Offer
        dir0 = BOLT12Offer.decode(vectors['same, with blinded path first_node_id using sciddir']['bolt12']).offer_paths[0]
        dir1 = BOLT12Offer.decode(vectors['... and with second blinded path via 1x2x3 (direction 1), path_key 020202...']['bolt12']).offer_paths[1]
        self.assertEqual(bytes.fromhex('00' + '000000000000002a'), dir0.first_node_id)  # 0x0x42, direction 0
        self.assertEqual(bytes.fromhex('01' + '0000010000020003'), dir1.first_node_id)  # 1x2x3, direction 1
        n1, n2 = sorted([self.net.add_node(0x62), self.net.add_node(0x63)])
        for scid in (ShortChannelID.from_components(0, 0, 42), ShortChannelID.from_components(1, 2, 3)):
            self.lnw.channel_db._channels[scid] = ChannelInfo(short_channel_id=scid, node1_id=n1, node2_id=n2,
                                                              capacity_sat=None)
        relay = self.net.add_peer(0x64)
        self.channel_peers.add(relay.pubkey)
        self.net.silent.add(relay.pubkey)
        routes = []
        orig = self.mgr._route_via
        self.mgr._route_via = lambda r, target: routes.append(target) or orig(r, target)
        for path, expected in ((dir0, n1), (dir1, n2)):
            routes.clear()
            with self.assertRaises(Bolt12RequestError):
                await self.request(destinations=[path])
            self.assertEqual([expected], routes)

    async def test_send_gap_between_destinations(self):
        """O14 (N5): two destinations through one relay: send, pause, send — in this order"""
        relay = self.net.add_peer(0x65)
        self.channel_peers.add(relay.pubkey)
        self.net.silent.add(relay.pubkey)
        other = self.net.add_node(0x66)
        calls = []
        orig_gap = self.mgr._send_gap

        async def gap():
            calls.append('gap')
            await orig_gap()
        self.mgr._send_gap = gap
        orig_send = send_onion_message_to

        def send(*args, **kwargs):
            calls.append('send')
            return orig_send(*args, **kwargs)
        with patch('electrum.onion_message.send_onion_message_to', send):
            with self.assertRaises(Bolt12RequestError):
                await self.request(destinations=[self.recipient, other])
        self.assertEqual(['send', 'gap', 'send'], calls)

    async def test_answer_stops_further_sends(self):
        """O14b (R6): the first destination answers: the second is not sent to"""
        relay = self.net.add_peer(0x67)
        self.channel_peers.add(relay.pubkey)
        other = self.net.add_node(0x68)
        self.assertEqual(self.REPLY, await self.request(destinations=[self.recipient, other]))
        self.assertEqual([self.recipient], [node for node, _rd, _p in self.net.received])

    async def test_temporary_connection_of_another_request_not_taken(self):
        """O15 (R4): a connection another request opened for itself is not a step 1 relay here"""
        busy = self.net.add_peer(0x69)
        self.mgr._temporary_peers[busy.pubkey] = 1
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request()
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.net.handed)

    async def test_paused_peers_no_new_connection(self):
        """O16 (R1): while the peers are paused (the app is away) neither step 3 nor step 4 connects"""
        relay = self.net.add_peer(0x6a, connect=False)
        self.map_node(relay.pubkey)
        self.connectable[relay.pubkey] = relay
        self.map_node(self.recipient, features=LnFeatures(0))

        async def yes(node_id, address):
            return True
        self.lnw.lnpeermgr.paused = True
        with self.assertRaises(Bolt12RequestError) as c:
            await self.request(direct_consent=yes)
        self.assertEqual(RequestFailure.NO_RELAY, c.exception.kind)
        self.assertEqual([], self.connects)

    async def test_registry_cleared_on_every_exit(self):
        """G5b (N6): the reply path's path_id is unregistered after success, NO_RELAY, the consent exception, a cancel
        and the budget's end; a late answer then reaches no handler"""
        async def outcome(kind):
            path_id = os.urandom(32)
            if kind == 'cancel':
                relay = self.net.add_peer(0x6b)
                self.net.silent.add(relay.pubkey)
                task = asyncio.ensure_future(self.request(path_id=path_id))
                await asyncio.sleep(TIME_STEP)
                self.assertIn(path_id, self.mgr._reply_handlers)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            else:
                with self.assertRaises((Bolt12RequestError, Bolt12DirectConsentNeeded)):
                    await self.request(path_id=path_id)
            return path_id

        for kind in ('no relay', 'consent', 'budget', 'cancel'):
            with self.subTest(kind):
                self.lnw.lnpeermgr._peers.clear()
                self.net.silent.clear()
                self.lnw.channel_db._nodes.clear()
                self.lnw.channel_db._addresses.clear()
                if kind == 'consent':
                    self.map_node(self.recipient, features=LnFeatures(0))
                if kind == 'budget':
                    relay = self.net.add_peer(0x6c)
                    self.net.silent.add(relay.pubkey)
                await outcome(kind)
                self.assertEqual({}, self.mgr._reply_handlers)
        with self.subTest('success'):
            self.lnw.lnpeermgr._peers.clear()
            self.lnw.channel_db._nodes.clear()
            self.lnw.channel_db._addresses.clear()
            self.net.silent.clear()
            relay = self.net.add_peer(0x6d)
            path_id = os.urandom(32)
            await self.request(path_id=path_id)
            self.assertEqual({}, self.mgr._reply_handlers)
            # the recipient answers again on the same reply path: nobody takes it
            late_handler_calls = []
            self.mgr.register_reply_path_id(b'other' * 7, lambda *a: late_handler_calls.append(a))
            _node, _rd, payload = self.net.received[-1]
            self.net.send_on_reply_path(payload['reply_path']['path'], self.REPLY)
            self.assertEqual([], late_handler_calls)

    async def test_two_requests_answer_one(self):
        """G11 (N8): two requests at once; the recipient answers only the first: the second does not take its answer"""
        relay = self.net.add_peer(0x6e)
        self.channel_peers.add(relay.pubkey)
        answered = []

        def answer(node_id, payload):
            if not answered:
                answered.append(payload)
                return {'invoice': {'invoice': b'for the first'}}
            return None
        self.net.answer = answer
        results = await asyncio.gather(self.request(), self.request(), return_exceptions=True)
        self.assertEqual({'invoice': {'invoice': b'for the first'}}, results[0])
        self.assertIsInstance(results[1], Bolt12RequestError)
        self.assertEqual(RequestFailure.NO_ANSWER, results[1].kind)


class TestOnionMessageGate(ElectrumTestCase):
    """Platurum (BR-614): what Peer.on_onion_message accepts while the wallet does not forward: only answers on its own
    reply paths, as the final recipient, rate-limited per peer before any decryption."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.lnw = self.create_mock_lnwallet(name='payer')
        self.mgr = self.lnw.onion_message_manager
        self.calls = []
        orig = self.mgr.on_onion_message

        def counted(payload, **kwargs):
            self.calls.append(kwargs)
            return orig(payload, **kwargs)
        self.mgr.on_onion_message = counted
        self.handled = []
        self.relay_priv = b'\x71' * 32
        self.relay = privkey_to_pubkey(self.relay_priv)

    def make_peer(self, remote_priv: bytes, *, negotiated=LnFeatures(0)) -> Peer:
        remote = Keypair(pubkey=privkey_to_pubkey(remote_priv), privkey=remote_priv)
        transport, _remote_transport = transport_pair(self.lnw.node_keypair, remote, 'us->them', 'them->us')
        peer = PeerInTests(self.lnw, remote.pubkey, transport)
        peer.features = negotiated
        return peer

    def our_reply_path(self, path_id: bytes, *, dummy_hops: int = 0) -> dict:
        path = create_blinded_path(os.urandom(32), [self.relay, self.lnw.node_keypair.pubkey], {'path_id': {'data': path_id}},
                                   dummy_hops=dummy_hops)
        return dataclasses.asdict(path)

    def answer_through_relay(self, reply_path: dict, reply_payload: dict) -> dict:
        """what the relay hands us when the recipient answers on the reply path"""
        net = OnionNet(self.lnw, deliver_to_us=None)
        net.keys[self.relay] = self.relay_priv
        delivered = []
        net.deliver_to_us = delivered.append
        net.send_on_reply_path(reply_path, reply_payload)
        assert len(delivered) == 1
        return delivered[0]

    def register(self, path_id):
        self.mgr.register_reply_path_id(path_id, lambda rd, payload: self.handled.append(
            {k: dict(payload[k]) for k in payload if k != 'encrypted_recipient_data'}))

    INVOICE = {'invoice': {'invoice': b'an invoice'}}

    async def test_default_wallet_announces_39_not_38(self):
        """G0 (BR-630): a wallet with the default config sets 39 (onion messages, optional), not 38 (required)"""
        self.assertEqual(1 << 39, int(self.lnw.features) & ((1 << 38) | (1 << 39)))

    async def test_answer_on_our_reply_path_accepted(self):
        """G7: our pending path_id, final, an invoice: handled once"""
        path_id = os.urandom(32)
        self.register(path_id)
        self.make_peer(self.relay_priv).on_onion_message(self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE))
        self.assertEqual([self.INVOICE], self.handled)
        self.assertEqual([{'reply_only': True}], self.calls)

    async def test_nothing_pending_not_even_decrypted(self):
        """G1: nothing of ours awaits an answer: the manager is not called at all"""
        path_id = os.urandom(32)
        payload = self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE)
        self.make_peer(self.relay_priv).on_onion_message(payload)
        self.assertEqual(([], []), (self.calls, self.handled))

    async def test_foreign_path_id_dropped(self):
        """G2: a path_id we did not give out, while another request is pending: dropped"""
        self.register(os.urandom(32))
        payload = self.answer_through_relay(self.our_reply_path(os.urandom(32)), self.INVOICE)
        self.make_peer(self.relay_priv).on_onion_message(payload)
        self.assertEqual([], self.handled)

    async def test_not_an_invoice_on_our_path_dropped(self):
        """G2b (N9): a text message on our own reply path is not an answer: dropped"""
        path_id = os.urandom(32)
        self.register(path_id)
        payload = self.answer_through_relay(self.our_reply_path(path_id), {'message': {'text': b'hello'}})
        unsolicited = []
        self.mgr.on_onion_message_received_unsolicited = lambda *a: unsolicited.append(a)
        self.make_peer(self.relay_priv).on_onion_message(payload)
        self.assertEqual(([], []), (self.handled, unsolicited))

    async def test_forward_dropped(self):
        """G3: a message for another node, while a request is pending: not forwarded, not handled"""
        self.register(os.urandom(32))
        other = privkey_to_pubkey(b'\x72' * 32)
        path = create_blinded_path(os.urandom(32), [self.lnw.node_keypair.pubkey, other], {'path_id': {'data': b'p'}})
        payloads = [{'encrypted_recipient_data': {'encrypted_recipient_data': h.encrypted_recipient_data}}
                    for h in path.path]
        payloads[-1]['message'] = {'text': b'pass it on'}
        hops = [OnionHopsDataSingle(tlv_stream_name='onionmsg_tlv', payload=p) for p in payloads]
        packet = new_onion_packet([h.blinded_node_id for h in path.path], os.urandom(32), hops, onion_message=True).to_bytes()
        self.lnw.lnpeermgr._peers[other] = MockPeer(other, on_send_message=lambda *a, **kw: self.handled.append(kw))
        self.make_peer(self.relay_priv).on_onion_message(
            {'path_key': path.first_path_key, 'len': len(packet), 'onion_message_packet': packet})
        self.assertEqual(0, self.mgr.forward_queue.qsize())
        self.assertEqual([], self.handled)

    async def test_dummy_hops_dropped(self):
        """G4: our path_id behind a dummy hop: dropped (our reply paths have none)"""
        path_id = os.urandom(32)
        self.register(path_id)
        payload = self.answer_through_relay(self.our_reply_path(path_id, dummy_hops=1), self.INVOICE)
        self.make_peer(self.relay_priv).on_onion_message(payload)
        self.assertEqual([], self.handled)

    async def test_rate_limit_per_peer(self):
        """G6 (E4): the clock stands still; peer A sends 11, peer B 1: A reaches the manager 10 times, B once"""
        path_id = os.urandom(32)
        self.register(path_id)
        payload = self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE)
        with patch.object(lnpeer, 'onion_message_clock', lambda: 1000.0):
            peer_a = self.make_peer(self.relay_priv)
            peer_b = self.make_peer(b'\x73' * 32)
            for _ in range(11):
                peer_a.on_onion_message(payload)
            self.assertEqual(10, len(self.calls))
            peer_b.on_onion_message(payload)
            self.assertEqual(11, len(self.calls))
        self.assertEqual(10, ONION_MESSAGE_RATE_BURST)

    async def test_handler_error_does_not_reach_peer(self):
        """G8: the answer's handler raises: Peer.on_onion_message does not"""
        path_id = os.urandom(32)

        def raising(rd, payload):
            raise ValueError('broken handler')
        self.mgr.register_reply_path_id(path_id, raising)
        payload = self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE)
        self.make_peer(self.relay_priv).on_onion_message(payload)  # must not raise
        self.assertEqual([{'reply_only': True}], self.calls)

    async def test_forwarding_wallet_keeps_the_full_path(self):
        """G9 (N1): a wallet that forwards payments, with 39 negotiated: the manager's full path (not reply_only)"""
        self.lnw.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True
        peer = self.make_peer(self.relay_priv, negotiated=LnFeatures.OPTION_ONION_MESSAGE_OPT)
        payload = self.answer_through_relay(self.our_reply_path(os.urandom(32)), self.INVOICE)
        peer.on_onion_message(payload)
        self.assertEqual([{}], self.calls)

    async def test_forwarding_wallet_ignores_not_an_answer_on_our_path(self):
        """G2c (N9, review 1 A-F5): a wallet that forwards, 39 negotiated (the full path): a text message on our own
        reply path is not an answer: ignored (BOLT4: MUST ignore), not taken as an unsolicited message; an invoice on
        that path is handled"""
        self.lnw.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True
        path_id = os.urandom(32)
        self.register(path_id)
        unsolicited = []
        self.mgr.on_onion_message_received_unsolicited = lambda *a: unsolicited.append(a)
        peer = self.make_peer(self.relay_priv, negotiated=LnFeatures.OPTION_ONION_MESSAGE_OPT)
        peer.on_onion_message(self.answer_through_relay(self.our_reply_path(path_id), {'message': {'text': b'hello'}}))
        self.assertEqual([{}], self.calls)
        self.assertEqual(([], []), (self.handled, unsolicited))
        peer.on_onion_message(self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE))
        self.assertEqual([{}, {}], self.calls)
        self.assertEqual(([self.INVOICE], []), (self.handled, unsolicited))

    async def test_39_negotiated_without_forwarding_is_reply_only(self):
        """G9b (N1, R8): 39 negotiated (set on Peer.features) but forwarding off: reply_only, and an unsolicited text on
        a foreign path is dropped"""
        self.register(os.urandom(32))
        peer = self.make_peer(self.relay_priv, negotiated=LnFeatures.OPTION_ONION_MESSAGE_OPT)
        unsolicited = []
        self.mgr.on_onion_message_received_unsolicited = lambda *a: unsolicited.append(a)
        payload = self.answer_through_relay(self.our_reply_path(os.urandom(32)), {'message': {'text': b'hi'}})
        peer.on_onion_message(payload)
        self.assertEqual([{'reply_only': True}], self.calls)
        self.assertEqual([], unsolicited)

    async def test_lnworker_without_manager(self):
        """G10 (E3): a peer of a lnworker without an onion message manager (as LNGossip): no exception"""
        peer = self.make_peer(self.relay_priv)
        manager = self.lnw.onion_message_manager
        del self.lnw.onion_message_manager
        try:
            peer.on_onion_message({'path_key': b'\x02' * 33, 'len': 0, 'onion_message_packet': b''})  # must not raise
        finally:
            self.lnw.onion_message_manager = manager

    async def test_path_id_not_logged(self):
        """G12 (N12, R2): receiving an answer logs no form of the path_id (a secret: the key of an invoice_request)"""
        path_id = os.urandom(32)
        self.register(path_id)
        payload = self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE)
        with self.assertLogs('electrum', level='DEBUG') as logs:
            self.make_peer(self.relay_priv).on_onion_message(payload)
        text = '\n'.join(logs.output)
        self.assertNotIn(path_id.hex(), text)
        self.assertNotIn(repr(path_id)[2:-1], text)
        self.assertEqual([self.INVOICE], self.handled)

    # --- Platurum (BR-630): the wallet announces onion messages (39) in init, and still answers only its own requests --

    # The init feature bits of the stand's wallet W as its peers decoded them on the wire, recorded by the regtest BOLT12
    # stand on 43893f7c8 (request mode, M7: CLN r's listpeers 0x800000000000000000000000009000084a5121 and LND l's listpeers,
    # the same bits; a pair sets only its even bit in init), without 17 (MockLNWallet turns basic_mpp off,
    # tests/lnhelpers.py MockLNWallet.__init__) and with 39 (BR-630).
    INIT_BITS_DEFAULT_WALLET = [0, 5, 8, 12, 14, 19, 22, 27, 39, 44, 47, 151]

    async def connect_to_wallet(self, group: OldTaskGroup) -> tuple[Peer, Peer]:
        """our Peer and the remote's, after init was exchanged over the transport: the features are negotiated by
        Peer.on_init, as in production (the remote: another wallet with the default config)"""
        remote = self.create_mock_lnwallet(name='remote')
        transport, remote_transport = transport_pair(self.lnw.node_keypair, remote.node_keypair, 'us->them', 'them->us')
        ours = PeerInTests(self.lnw, remote.node_keypair.pubkey, transport)
        theirs = PeerInTests(remote, self.lnw.node_keypair.pubkey, remote_transport)
        await group.spawn(ours._message_loop())
        await group.spawn(theirs._message_loop())
        await ours.initialized
        await theirs.initialized
        return ours, theirs

    def foreign_forward_payload(self) -> dict:
        """an onion message for which we are a hop, to be passed on to another node (not ours to answer)"""
        other = privkey_to_pubkey(b'\x72' * 32)
        path = create_blinded_path(os.urandom(32), [self.lnw.node_keypair.pubkey, other], {'path_id': {'data': b'p'}})
        payloads = [{'encrypted_recipient_data': {'encrypted_recipient_data': h.encrypted_recipient_data}}
                    for h in path.path]
        payloads[-1]['message'] = {'text': b'pass it on'}
        hops = [OnionHopsDataSingle(tlv_stream_name='onionmsg_tlv', payload=p) for p in payloads]
        packet = new_onion_packet([h.blinded_node_id for h in path.path], os.urandom(32), hops, onion_message=True).to_bytes()
        self.lnw.lnpeermgr._peers[other] = MockPeer(other, on_send_message=lambda *a, **kw: self.handled.append(kw))
        return {'path_key': path.first_path_key, 'len': len(packet), 'onion_message_packet': packet}

    async def test_init_as_sent_carries_39(self):
        """G14 (BR-630, acceptance 1): the init a default wallet sends, as the remote decoded it: exactly the recorded bits
        and 39 — not 38, not 24/25, not 66/67"""
        async with OldTaskGroup() as group:
            ours, theirs = await self.connect_to_wallet(group)
            self.assertEqual(self.INIT_BITS_DEFAULT_WALLET, list(list_enabled_bits(theirs.their_features)))
            await group.cancel_remaining()

    async def test_lngossip_features_unchanged(self):
        """G15 (BR-630, acceptance 1): LNGossip's init features stay without onion messages (step 2 is BR-620). Expected:
        BOLT 9 numbers of data_loss_protect 1, upfront_shutdown_script 5, gossip_queries 6 (set as required: its 7 is
        not sent), var_onion 9, static_remotekey 13, payment_secret 15, anchors 23, channel_type 45"""
        self.assertEqual([1, 5, 6, 9, 13, 15, 23, 45], list(list_enabled_bits(LNGOSSIP_FEATURES.for_init_message())))

    async def test_39_negotiated_foreign_forward_not_forwarded(self):
        """G13a (BR-630, acceptance 3): 39 negotiated by init, a request pending: a message to pass on to another node is
        not forwarded and goes the reply_only way"""
        self.register(os.urandom(32))
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))
            ours.on_onion_message(self.foreign_forward_payload())
            self.assertEqual([{'reply_only': True}], self.calls)
            self.assertEqual(0, self.mgr.forward_queue.qsize())
            self.assertEqual([], self.handled)
            await group.cancel_remaining()

    async def test_39_negotiated_foreign_final_not_processed(self):
        """G13b (BR-630, acceptance 3): 39 negotiated by init, a request pending: a text for us on a path_id we did not give
        out is not processed (no unsolicited handling), and goes the reply_only way"""
        self.register(os.urandom(32))
        unsolicited = []
        self.mgr.on_onion_message_received_unsolicited = lambda *a: unsolicited.append(a)
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))
            ours.on_onion_message(self.answer_through_relay(self.our_reply_path(os.urandom(32)), {'message': {'text': b'hi'}}))
            self.assertEqual([{'reply_only': True}], self.calls)
            self.assertEqual(([], []), (self.handled, unsolicited))
            await group.cancel_remaining()

    async def test_39_negotiated_nothing_pending_not_decrypted(self):
        """G13c (BR-630, acceptance 3): 39 negotiated by init, nothing of ours pending: the manager is not called at all"""
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))
            ours.on_onion_message(self.answer_through_relay(self.our_reply_path(os.urandom(32)), self.INVOICE))
            self.assertEqual(([], []), (self.calls, self.handled))
            await group.cancel_remaining()

    async def test_39_negotiated_foreign_messages_rate_limited(self):
        """G13d (BR-630, acceptance 3): 39 negotiated by init, the clock stands still: 11 foreign messages, 10 reach the
        manager"""
        self.register(os.urandom(32))
        payload = self.answer_through_relay(self.our_reply_path(os.urandom(32)), {'message': {'text': b'hi'}})
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))
            with patch.object(lnpeer, 'onion_message_clock', lambda: 1000.0):
                for _ in range(11):
                    ours.on_onion_message(payload)
            self.assertEqual([{'reply_only': True}] * 10, self.calls)
            await group.cancel_remaining()

    async def test_39_negotiated_our_answer_accepted(self):
        """G13e (BR-630, acceptance 3): 39 negotiated by init: the answer on our own reply path is handled once"""
        path_id = os.urandom(32)
        self.register(path_id)
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))
            ours.on_onion_message(self.answer_through_relay(self.our_reply_path(path_id), self.INVOICE))
            self.assertEqual([{'reply_only': True}], self.calls)
            self.assertEqual([self.INVOICE], self.handled)
            await group.cancel_remaining()

    async def _node_announcement_features(self) -> int:
        sent = []
        async with OldTaskGroup() as group:
            ours, _ = await self.connect_to_wallet(group)
            self.assertEqual(1 << 39, int(ours.features) & (1 << 39))  # negotiated: only the announcement may drop it
            ours.transport.send_bytes = sent.append
            ours.send_node_announcement('w', '000000')
            await group.cancel_remaining()
        self.assertEqual(1, len(sent))
        name, payload = decode_msg(sent[0])
        self.assertEqual('node_announcement', name)
        return int.from_bytes(payload['features'], 'big')

    async def test_node_announcement_without_39(self):
        """G16a (BR-630, D4): a wallet that does not forward keeps 39 out of its node announcement, as on base, though 39
        is negotiated with the peer"""
        self.assertEqual(0, await self._node_announcement_features() & (1 << 39))

    async def test_forwarding_wallet_node_announcement_with_39(self):
        """G16b (BR-630, D4): a wallet that forwards payments announces 39 in its node announcement, as on base"""
        self.lnw.config.EXPERIMENTAL_LN_FORWARD_PAYMENTS = True
        self.assertEqual(1 << 39, await self._node_announcement_features() & (1 << 39))
