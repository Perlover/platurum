import hashlib
import hmac
import io
import logging
import os
import pathlib
from unittest import mock

from electrum import logging as electrum_logging
from electrum.logging import (redact_log_text, read_recent_logs, set_file_logging, filter_log_for_sharing,
                              what_identifies_us_in_logs, log_sharing_key)
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase


def _line(logger: str, message: str, level: str = 'INFO') -> str:
    return f'20261116T015645.543541Z | {level:>8} | {logger} | {message}\n'


class TestFilterLogForSharing(ElectrumTestCase):

    def test_only_the_entries_about_lightning_payments_and_the_graph_are_kept(self):
        kept = [
            _line('lnworker.PaySession.[d9f3aa74-419e]', 'pay_to_node starting session'),
            _line('lnworker.LNWallet.[w]', 'sent htlc 1 over 800000x100x1: amount=1000 msat'),
            _line('lnrouter.LNPathFinder', 'found a path. cost=1'),
            _line('lnpeer.Peer.[w, 0322222222-1a2b3c4d]', 'Received INIT', 'DEBUG'),
            _line('channel_db.ChannelDB', 'Deleting 3 orphaned channels'),
            _line('gossip_catch_up', 'catch-up on gossip in the background every 120 minutes'),
            _line('lnworker.LNWallet.[w]', 'Exception in pay_to_node: PaymentFailure()', 'ERROR')
            + 'Traceback (most recent call last):\n  File "lnworker.py", line 1\nPaymentFailure\n',
        ]
        kept.append(_line('logging', 'Electrum version: 4.8.4 - https://electrum.org'))
        dropped = [
            _line('lnchannel.Channel.[w, 0x1x1]', "sign_next_commitment. psbt='cHNidP8BAN8CAAAAAVY'", 'DEBUG'),
            _line('interface.[myhome.example:50002]', 'connection established'),
            _line('gui.qml.qeinvoice', "outputs=[<TxOutput address=bc1q value=1>] message='rent'"),
            _line('wallet.Standard_Wallet.[w]', 'adding tx'),
            _line('lnwatcher.LNWatcher', 'sweeping'),
            _line('storage.WalletStorage', 'wallet path /data/wallets/w'),
        ]
        text = ''.join(kept[:3] + dropped[:3] + kept[3:] + dropped[3:])
        self.assertEqual(''.join(kept), filter_log_for_sharing(text))
        self.assertEqual('', filter_log_for_sharing('not a log line\n'))


KEY = bytes(range(32))


def label(kind: str, value: str, shown_as: str = None) -> str:
    """what the labels are: an HMAC-SHA256 of 'kind:value' with the key, the first 8 hex digits"""
    digest = hmac.new(KEY, f'{kind}:{value}'.encode(), hashlib.sha256).hexdigest()[:8]
    return f'<{shown_as or kind} {digest}>'


def redact(text: str, **kwargs) -> str:
    return redact_log_text(text, key=KEY, **kwargs)


class TestRedactLogText(ElectrumTestCase):

    NODE_ID = '03' + 'ab' * 32
    HASH = 'cd' * 32

    def test_what_identifies_the_user_is_replaced(self):
        invoice = 'lnbc1500n1pj9xyzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqdq'
        lnurl = ('LNURL1DP68GURN8GHJ7UM9WFMXJCM99E3K7MF0V9CXJ0M385EKVCENXC6R2C35XVUKXEFCV5MKVV34X5EKZD3EV56NYD3HXQ'
                 'URZEPEXEJXXEPNXSCRVWFNV9NXZCN9XQ6XYEFHVGCXXCMYXYMNSERXFQ5FNS')
        xpub = ('xpub661MyMwAqRbcFtXgS5sYJABqqG9YLmC4Q1Rdap9gSE8NqtwybGhePY2gZ29ESFjqJoCu1Rupje8YtGqsefD265TMg7us'
                'UDFdp6W1EGMcet8')
        psbt = 'cHNidP8BAN8CAAAAAVYaijTIyjVkVrTTgLtSyhbZ/qi9tGFAPpXdD2gtKKZ5AAAAAAD/////'
        for text, expected in (
            (f'pay_invoice {invoice} ok', f'pay_invoice {label("invoice", invoice)} ok'),
            (f'uri lightning:{invoice.upper()}', f'uri {label("invoice", "lightning:" + invoice.upper())}'),
            ('offer lno1qgsqvgnwgcg35z6ee2h3yczraddm72xrfua9uve2rlrm9deu7xyfzrc2qajx2enpw4k8g93pq',
             'offer ' + label('invoice', 'lno1qgsqvgnwgcg35z6ee2h3yczraddm72xrfua9uve2rlrm9deu7xyfzrc2qajx2enpw4k8g93pq')),
            (f'lnurl {lnurl}', f'lnurl {label("lnurl", lnurl)}'),
            ('to bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq.', f'to {label("address", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq")}.'),
            ('to bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080', f'to {label("address", "bcrt1qw508d6qejxtdg4y5r3zarvary0c5xw7kygt080")}'),
            ('to 3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy', f'to {label("address", "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")}'),
            (f'key {xpub}', f'key {label("key", xpub)}'),
            ('wif L1aW4aubDFB7yfras2S1mN3bqg9nwySY8nkoLmJebSLD5BWv3ENZ',
             f'wif {label("key", "L1aW4aubDFB7yfras2S1mN3bqg9nwySY8nkoLmJebSLD5BWv3ENZ")}'),
            (f'RHASH={self.HASH}. txid {self.HASH.upper()}:1', f'RHASH={label("hash", self.HASH)}. txid {label("hash", self.HASH)}:1'),
            (f"payment_key='{self.HASH}{'ef' * 32}'", f"payment_key='{label('hash', self.HASH + 'ef' * 32)}'"),
            ("payment_hash=b'\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd"
             "\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd\\xcd', cltv_abs=600147",
             f"payment_hash={label('hash', self.HASH)}, cltv_abs=600147"),  # the same label as in hex
            ("flags=b'\\x00\\x01'", f"flags={label('bytes', '0001')}"),
            ("odd=b'\\x9'", "odd=" + label('bytes', "b'\\x9'")),  # not a valid literal
            (f"psbt='{psbt}'", f"psbt='{label('data', psbt)}'"),
            ('<TxOutput script=0014e8df018c7e326cc253faac7e46cdc51e68542c42 value=1>',
             f'<TxOutput script={label("hash", "0014e8df018c7e326cc253faac7e46cdc51e68542c42")} value=1>'),
            ('peer 203.0.113.7:9735, 203.0.113.7. and [2001:db8::1]:9735 and ::ffff:192.0.2.1',
             f'peer {label("ip", "203.0.113.7")}:9735, {label("ip", "203.0.113.7")}. and [{label("ip", "2001:db8::1")}]:9735 '
             f'and {label("ip", "::ffff:192.0.2.1")}'),
            ('tor ' + 'A' * 56 + '.ONION:9735', f'tor {label("onion", "A" * 56 + ".ONION")}:9735'),
            ("channels_with_funds: {(b'\\xeaV', b'\\x03\\xb6'): (499980692000, 5)}, have_direct_channel=False",
             'channels_with_funds: <balances>, have_direct_channel=False'),
            (_line('lnworker.PaySession.[d9f3aa74-419e]', 'waiting'),
             _line(f'lnworker.PaySession.[{label("payment", "d9f3aa74-419e")}]', 'waiting')),
            ('interface.[myhome.example:50002] | connected', f'interface.[{label("server", "myhome.example:50002")}] | connected'),
            ("lnverifier.LNChannelVerifier | starting. interface.server='myhome.example:50002:s'",  # the same label
             f"lnverifier.LNChannelVerifier | starting. interface.server='{label('server', 'myhome.example:50002')}:s'"),
            ("server='203.0.113.7:50001:t'", f"server='{label('ip', '203.0.113.7')}:50001:t'"),
            ("server='umbrel.local:50001:t' 'my_node.lan:50002:s' 'myhome.example.:50002:s' 'mynode:50002:s'",
             f"server='{label('server', 'umbrel.local:50001')}:t' '{label('server', 'my_node.lan:50002')}:s' "
             f"'{label('server', 'myhome.example.:50002')}:s' '{label('server', 'mynode:50002')}:s'"),
            ("server='10-0-0-5:50002:s' '0.tcp.example.io:12345:t'",
             f"server='{label('server', '10-0-0-5:50002')}:s' '{label('server', '0.tcp.example.io:12345')}:t'"),
            # the nodes and channels of the network too: whom we pay and whom we have channels with
            (f'error reported by {self.NODE_ID}', f'error reported by {label("node", self.NODE_ID[:10])}'),
            ('route: 0322222222 -[700000x5x0 0+0ppm cltv 40]-> 0344444444',
             f'route: {label("node", "0322222222", "our node")} -[{label("channel", "700000x5x0", "our channel")} 0+0ppm cltv 40]-> '
             f'{label("node", "0344444444")}'),
            ('htlc failed at edge 3 of 4 (channel 700123x456x7)', f'htlc failed at edge 3 of 4 (channel {label("channel", "700123x456x7")})'),
            # the key of an htlc, with the short channel id in hex
            ("payment_key='0c35000000640001:0'", f"payment_key='{label('channel', '800000x100x1')}:0'"),
            # a peer, with a host name the user may have typed
            (f'handshake done for {self.NODE_ID}@myhome.duckdns.org:9735',
             f'handshake done for {label("node", self.NODE_ID[:10])}@{label("host", "myhome.duckdns.org")}:9735'),
            (f'adding peer {self.NODE_ID}@my_node.lan:9735',
             f'adding peer {label("node", self.NODE_ID[:10])}@{label("host", "my_node.lan")}:9735'),
            (f'handshake done for {self.NODE_ID}@mynode:9735',
             f'handshake done for {label("node", self.NODE_ID[:10])}@{label("host", "mynode")}:9735'),
            ('failed to connect lnd-700000x1x2.example.com TimeoutError()',
             f'failed to connect {label("host", "lnd-700000x1x2.example.com")} TimeoutError()'),
            (f'adding peer {self.NODE_ID}@203.0.113.7:9735 and later 203.0.113.7, failed to connect 2001:db8::1 x',
             f'adding peer {label("node", self.NODE_ID[:10])}@{label("ip", "203.0.113.7")}:9735 and later '
             f'{label("ip", "203.0.113.7")}, failed to connect {label("ip", "2001:db8::1")} x'),
            (f'handshake done for {self.NODE_ID}@myhome.example.:9735',
             f'handshake done for {label("node", self.NODE_ID[:10])}@{label("host", "myhome.example.")}:9735'),
            ('failed to connect node.example.com [Errno -2] Name or service not known',
             f'failed to connect {label("host", "node.example.com")} [Errno -2] Name or service not known'),
            ('catching up on gossip. peers (msgs/s, old updates): 03abcd 12 300 done, 02ef01 ? 0. unknown_ids=3',
             f'catching up on gossip. peers (msgs/s, old updates): {label("node", "03abcd")} 12 300 done, {label("node", "02ef01")} ? 0. '
             'unknown_ids=3'),
        ):
            with self.subTest(text=text):
                self.assertEqual(expected, redact(text))

    async def test_the_server_a_job_on_the_default_server_starts_with(self):
        # through the real path: the line util.NetworkJobOnDefaultServer writes, the filter, the labels
        from electrum.interface import ServerAddr
        from electrum.lnverifier import LNChannelVerifier
        written = io.StringIO()
        handler = logging.StreamHandler(written)
        handler.setFormatter(electrum_logging.file_formatter)
        electrum_logging.electrum_logger.addHandler(handler)
        self.addCleanup(electrum_logging.electrum_logger.removeHandler, handler)
        job = object.__new__(LNChannelVerifier)
        electrum_logging.Logger.__init__(job)
        job.taskgroup = None
        servers = (('electrum.example.org', 50002, 's'), ('umbrel.local', 50001, 't'), ('my_node.lan', 50002, 's'),
                   ('myhome.example.', 50002, 's'), ('mynode', 50002, 's'), ('203.0.113.7', 50002, 's'),
                   ('2001:db8::1', 50002, 's'), ('b' * 56 + '.onion', 50001, 't'))
        for host, port, protocol in servers:
            interface = mock.Mock(server=ServerAddr(host, port, protocol=protocol), taskgroup=mock.Mock(spawn=mock.AsyncMock()))
            await job._start(interface)
        shared = redact(filter_log_for_sharing(written.getvalue()))
        self.assertEqual(len(servers), shared.count('lnverifier.LNChannelVerifier | starting. interface.server='))
        for host, port, protocol in servers:
            self.assertNotIn(host.rstrip('.'), shared)
        self.assertIn(f"interface.server='{label('server', 'my_node.lan:50002')}:s'", shared)

    def test_the_same_value_gets_the_same_label_in_any_form(self):
        node_bytes = repr(bytes.fromhex(self.NODE_ID))
        scid_bytes = repr((800000).to_bytes(3, 'big') + (100).to_bytes(3, 'big') + (1).to_bytes(2, 'big'))
        text = f'{self.NODE_ID} {self.NODE_ID[:10]} {self.NODE_ID.upper()} node_id={node_bytes} 800000x100x1 scid={scid_bytes}'
        n, c = label('node', self.NODE_ID[:10]), label('channel', '800000x100x1')
        self.assertEqual(f'{n} {n} {n} node_id={n} {c} scid={c}', redact(text))

    def test_labels_depend_on_the_key(self):
        text = f'RHASH={self.HASH} route: 0211111111 -[800000x100x1 1+1ppm]-> 0322222222'
        self.assertEqual(redact(text), redact(text))
        self.assertNotEqual(redact(text), redact_log_text(text, key=bytes(32)))
        self.assertNotEqual(redact_log_text(text), redact_log_text(text))  # without a key, a new one each time
        self.assertEqual(redact(text), redact(redact(text)))  # labels are left as they are

    def test_what_is_about_the_payment_is_kept(self):
        for text in (
            'requesting channel graph since 2026-11-15T09:50:21, for 24915 seconds',
            _line('lnworker.LNGossip', 'amount_to_pay=164927000 msat. caught up on gossip in 90 seconds'),
            'Electrum version: 4.8.4. code=<OnionFailureCode.TEMPORARY_CHANNEL_FAILURE: 4103>',
            'gossip_db status. sync progress: (26556, 26556, 100). num_nodes=11496',
            'sent htlc 6: amount=1000 msat, fee=1 msat, cltv_abs=976054. fee 1000+1ppm cltv 144',
            _line('lnpeer.Peer.[LNGossip, ?-1a2b3c4d]', 'Received INIT'),
            'at 10:30:s, ratio 3:4:t, 2026-11-17T10:10:10:s, a:1:sat',  # not servers
        ):
            self.assertEqual(text, redact(text), msg=text)

    def test_our_node_channels_and_wallets(self):
        our_node_id = '02' + '11' * 32
        text = (f'nodeID={our_node_id}. route: {our_node_id[:10]} -[800000x100x1 1000+1ppm]-> 0322222222 '
                f'-[800000x100x12]-> 0344444444, again 800000x100x1 and 800000x100x2 of wallet a, not of "wallet ab"')
        us, c1, c2 = label('node', our_node_id[:10], 'our node'), label('channel', '800000x100x1', 'our channel'), \
            label('channel', '800000x100x2', 'our channel')
        self.assertEqual(
            f'nodeID={us}. route: {us} -[{c1} 1000+1ppm]-> {label("node", "0322222222")} '
            f'-[{label("channel", "800000x100x12")}]-> {label("node", "0344444444")}, again {c1} and {c2} of '
            f'{label("wallet", "wallet a")}, not of "wallet ab"',
            redact(text, our_node_ids=[our_node_id], our_channels=['800000x100x1', '800000x100x2'],
                   wallet_names=['wallet a', 'ab']))

    def test_our_node_channels_and_wallets_are_found_where_the_log_says_they_are_ours(self):
        # e.g. in the logs of a wallet that is not loaded when they get shared
        text = (_line('lnworker.LNWallet.[savings]', 'sent htlc 6 over 800000x100x1: amount=1000 msat. '
                      'route: 0211111111 -[800000x100x1 1000+1ppm, own channel]-> 0322222222')
                + _line('lnworker.LNWallet.[savings]', 'htlc succeeded. route: 0211111111 -[800000x200x0 1000+1ppm]-> 0355555555')
                + _line('lnpeer.Peer.[savings, 0322222222-1a2b3c4d]', 'loaded wallet savings; 0211111111' + '22' * 28)
                + _line('storage', 'wallet path /data/files/wallets/default_wallet')
                + _line('lnpeer.Peer.[savings, 0322222222-1a2b3c4d]', 'channel_reestablish (800000x300x2): replayed 0')
                + _line('lnworker.LNWallet.[savings]', "creating bolt11 invoice with routing_hints: [('r', "
                        "[('0322222222', '16000000x1x2', 1000, 1, 144)])]")
                + _line('lnpeer.Peer.[LNGossip, 0322222222-1a2b3c4d]', 'query 700000x1x1'))
        w, us = label('wallet', 'savings'), label('node', '0211111111', 'our node')
        c1, c2 = label('channel', '800000x100x1', 'our channel'), label('channel', '800000x200x0', 'our channel')
        self.assertEqual(
            _line(f'lnworker.LNWallet.[{w}]', f'sent htlc 6 over {c1}: amount=1000 msat. '
                  f'route: {us} -[{c1} 1000+1ppm, own channel]-> {label("node", "0322222222")}')
            + _line(f'lnworker.LNWallet.[{w}]', f'htlc succeeded. route: {us} -[{c2} 1000+1ppm]-> {label("node", "0355555555")}')
            + _line(f'lnpeer.Peer.[{w}, {label("node", "0322222222")}-1a2b3c4d]', f'loaded wallet {w}; {us}')
            + _line('storage', f'wallet path /data/files/wallets/{label("wallet", "default_wallet")}')
            + _line(f'lnpeer.Peer.[{w}, {label("node", "0322222222")}-1a2b3c4d]',
                    f'channel_reestablish ({label("channel", "800000x300x2", "our channel")}): replayed 0')
            + _line(f'lnworker.LNWallet.[{w}]', f"creating bolt11 invoice with routing_hints: [('r', "
                    f"[('{label('node', '0322222222')}', '{label('channel', '16000000x1x2', 'our channel')}', 1000, 1, 144)])]")
            + _line(f'lnpeer.Peer.[LNGossip, {label("node", "0322222222")}-1a2b3c4d]', f'query {label("channel", "700000x1x1")}'),
            redact(text))

    def test_wallet_names_whatever_they_are(self):
        text = (_line('lnworker.LNWallet.[AK]', 'paying AK from AK; peer 192.168.1.100 and node@myhome.example:9735')
                + _line('lnpeer.Peer.[AK, 0322222222-1a2b3c4d]', 'Received INIT'))
        ak = label('wallet', 'AK')
        expected = (_line(f'lnworker.LNWallet.[{ak}]', f'paying AK from AK; peer {label("ip", "192.168.1.100")} and '
                          f'node@{label("host", "myhome.example")}:9735')
                    + _line(f'lnpeer.Peer.[{ak}, {label("node", "0322222222")}-1a2b3c4d]', 'Received INIT'))
        # (a short name only in logger names, where it is a name for sure)
        self.assertEqual(expected, redact(text))
        self.assertEqual(redact(text), redact(redact(text)))
        # names that are numbers, or words of the labels, do not break the labels
        text += _line('lnworker.LNWallet.[AK]', 'route: 0211111111 -[800000x100x1 1+1ppm]-> 0322222222')
        odd = redact(text, wallet_names=['100', '9735', 'node', 'host', 'our', 'wallet'])
        self.assertIn(label('node', '0211111111', 'our node'), odd)
        self.assertIn(label('ip', '192.168.1.100'), odd)
        self.assertIn(label('host', 'myhome.example'), odd)
        self.assertIn(f'lnworker.LNWallet.[{ak}]', odd)
        self.assertNotRegex(odd, r'<[^<>]*<')  # no label within a label
        self.assertEqual(odd, redact(odd, wallet_names=['100', '9735', 'node', 'host', 'our', 'wallet']))

    def test_wallet_names_with_commas_spaces_and_other_letters(self):
        for name in ('Alexey, savings', 'Лена, личный', '<w>', 'my savings', 'ab]cd'):
            with self.subTest(name=name):
                text = (_line(f'lnworker.LNWallet.[{name}]', 'x')
                        + _line(f'lnpeer.Peer.[{name}, 0322222222-1a2b3c4d]', 'y')
                        + _line('lnworker', f'File "/data/wallets/{name}.tmp", line 1'))
                w = label('wallet', name)
                expected = (_line(f'lnworker.LNWallet.[{w}]', 'x')
                            + _line(f'lnpeer.Peer.[{w}, {label("node", "0322222222")}-1a2b3c4d]', 'y')
                            + _line('lnworker', f'File "/data/wallets/{w}.tmp", line 1'))
                self.assertEqual(expected, redact(text))  # one label, the whole name, also if it is not loaded
                self.assertEqual(expected, redact(text, wallet_names=[name]))
                # also where only the lines of its peers name it
                peer_line = _line(f'lnpeer.Peer.[{name}, 0322222222-1a2b3c4d]', 'y')
                self.assertEqual(expected.splitlines(keepends=True)[1], redact(peer_line))

    def test_what_a_peer_sends_does_not_teach_names_nor_take_long(self):
        import time
        # e.g. the text of a warning, which is logged in full
        text = (_line('lnpeer.Peer.[AK, 0322222222-1a2b3c4d]', 'warning: x lnworker.LNWallet.[LNWallet] | y '
                      + 'Peer.[a, ' * 7000 + 'LNWallet.[a] ' * 5000)
                + _line('lnworker.LNWallet.[AK]', 'paying'))
        t0 = time.monotonic()
        shared = redact(text)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertIn(f'lnworker.LNWallet.[{label("wallet", "AK")}] | paying', shared)

    def test_home_directory_is_replaced(self):
        home = os.path.expanduser('~')
        self.assertEqual('File "~/electrum/lnworker.py", line 1', redact(f'File "{home}/electrum/lnworker.py", line 1'))

    def test_large_text_is_redacted_in_reasonable_time(self):
        import time
        text = _line('lnworker.LNWallet.[w]', f'sent htlc 1 over 800000x100x1: RHASH={self.HASH} route: '
                     '0211111111 -[800000x100x1 1000+1ppm]-> 0322222222') * 20_000  # ~4 MB
        t0 = time.monotonic()
        redact(text)
        self.assertLess(time.monotonic() - t0, 30)


class TestLogSharingKey(ElectrumTestCase):

    def test_created_once_and_kept(self):
        config = SimpleConfig({'electrum_path': self.electrum_path})
        self.assertIsNone(config.LOGS_SHARING_KEY)
        key = log_sharing_key(config)
        self.assertEqual(32, len(key))
        self.assertEqual(key.hex(), config.LOGS_SHARING_KEY)
        self.assertEqual(key, log_sharing_key(SimpleConfig({'electrum_path': self.electrum_path})))
        config.LOGS_SHARING_KEY = 'garbage'
        self.assertNotEqual(key, log_sharing_key(config))


class TestWhatIdentifiesUs(ElectrumTestCase):

    def test_what_identifies_us_in_the_logs_comes_from_the_wallets(self):
        from electrum.lnutil import ShortChannelID
        chan = mock.Mock(short_channel_id=ShortChannelID.from_components(800000, 100, 1))
        chan.get_local_scid_alias.return_value = ShortChannelID.from_components(16000000, 1, 2)
        chan.get_remote_scid_alias.return_value = None
        backup = mock.Mock(short_channel_id=None)
        backup.get_local_scid_alias.return_value = None
        backup.get_remote_scid_alias.return_value = ShortChannelID.from_components(16000000, 3, 4)
        with_lightning = mock.Mock()
        with_lightning.basename.return_value = 'savings'
        with_lightning.lnworker.node_keypair.pubkey = bytes.fromhex('02' + '11' * 32)
        with_lightning.lnworker.channels = {b'1': chan}
        with_lightning.lnworker.channel_backups = {b'2': backup}
        without_lightning = mock.Mock(lnworker=None)
        without_lightning.basename.return_value = 'cold'
        self.assertEqual(
            {'our_node_ids': ['02' + '11' * 32], 'our_channels': ['800000x100x1', '16000000x1x2', '16000000x3x4'],
             'wallet_names': ['savings', 'cold']},
            what_identifies_us_in_logs([with_lightning, without_lightning]))
        self.assertEqual({'our_node_ids': [], 'our_channels': [], 'wallet_names': []}, what_identifies_us_in_logs([]))


class TestReadRecentLogs(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.log_dir = pathlib.Path(self.config.path) / 'logs'
        self.log_dir.mkdir()

    def _write(self, name: str, lines):
        with open(self.log_dir / name, 'w', encoding='utf-8') as f:
            f.write(''.join(line + '\n' for line in lines))

    def test_newest_files_come_last_and_the_text_starts_at_a_whole_line(self):
        self._write('electrum_log_20261114T000000Z_1.log', ['old-1', 'old-2'])
        self._write('electrum_log_20261115T000000Z_2.log.1', ['mid-1', 'mid-2'])  # rotated: older than .log
        self._write('electrum_log_20261115T000000Z_2.log', ['new-1', 'new-2'])
        self._write('something-else.txt', ['not a log'])
        self.assertEqual('old-1\nold-2\nmid-1\nmid-2\nnew-1\nnew-2\n', read_recent_logs(self.config, max_size=1000))
        self.assertEqual('mid-2\nnew-1\nnew-2\n', read_recent_logs(self.config, max_size=20))
        self.assertEqual('new-2\n', read_recent_logs(self.config, max_size=7))
        self.assertEqual('new-1\nnew-2\n', read_recent_logs(self.config, max_size=12))  # a whole file
        self.assertEqual('new-2\n', read_recent_logs(self.config, max_size=6))  # starts right at a line

    def test_a_file_cut_in_the_middle_of_a_line_does_not_continue_in_the_next_one(self):
        with open(self.log_dir / 'electrum_log_20261114T000000Z_1.log', 'w', encoding='utf-8') as f:
            f.write('old-1\nold-2 cut')
        self._write('electrum_log_20261115T000000Z_2.log', ['new-1'])
        self.assertEqual('old-1\nold-2 cut\nnew-1\n', read_recent_logs(self.config, max_size=1000))

    def test_no_logs(self):
        self.assertEqual('', read_recent_logs(self.config, max_size=1000))
        os.rmdir(self.log_dir)
        self.assertEqual('', read_recent_logs(self.config, max_size=1000))


class TestSetFileLogging(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        if electrum_logging.get_logfile_path() is not None:
            self.skipTest('the test process writes logs to a file already')
        self.addCleanup(set_file_logging, self.config, False)

    def test_file_logging_starts_and_stops_while_running(self):
        set_file_logging(self.config, True)
        path = electrum_logging.get_logfile_path()
        self.assertEqual(pathlib.Path(self.config.path) / 'logs', path.parent)
        logger = electrum_logging.get_logger('test_file_logging')
        logger.warning('written to the file')
        self.assertIn('Electrum version', path.read_text(encoding='utf-8'))  # (what the developers want to know)
        # the build of the app, next to the number of Electrum (BR-142)
        header = [line.split(' | ', 3)[3] for line in path.read_text(encoding='utf-8').splitlines()
                  if ' | logging | ' in line and 'version' in line]
        self.assertEqual('Platurum version: 1.4.11', header[0])
        self.assertTrue(header[1].startswith('Electrum version: 4.9.0 - https://electrum.org - '), header[1])
        set_file_logging(self.config, True)  # again: nothing changes
        self.assertEqual(path, electrum_logging.get_logfile_path())
        set_file_logging(self.config, False)
        self.assertIsNone(electrum_logging.get_logfile_path())
        logger.warning('not written any more')
        with open(path, encoding='utf-8') as f:
            content = f.read()
        self.assertIn('written to the file', content)
        self.assertNotIn('not written any more', content)
        set_file_logging(self.config, False)  # again: nothing changes
        # switched on again within the same second: a new file, the first one is kept
        set_file_logging(self.config, True)
        self.assertNotEqual(path, electrum_logging.get_logfile_path())
        with open(path, encoding='utf-8') as f:
            self.assertEqual(content, f.read())

    def test_a_debug_build_always_writes_logs(self):
        set_file_logging(self.config, True)
        with mock.patch('electrum.util.is_android_debug_apk', return_value=True):
            set_file_logging(self.config, False)
        self.assertIsNotNone(electrum_logging.get_logfile_path())

    def test_the_header_names_the_package(self):
        """BR-226 (track invoice-test-label): the test build and the release say the same version; the header line
        after it names the package of the build (on a phone: Android's package name, given here by a stand-in), so a
        log shared from a test build is told from one of the release. Literals: the two package ids of BR-20."""
        for package in ('app.platurum.test.electrum', 'app.platurum.wallet'):
            with self.subTest(package=package):
                with mock.patch('electrum.platform.is_android', return_value=True), \
                        mock.patch('electrum.util.get_android_package_name', return_value=package), \
                        mock.patch('electrum.logging.describe_os_version', return_value='Android 15 on a phone'):
                    set_file_logging(self.config, True)
                path = electrum_logging.get_logfile_path()
                set_file_logging(self.config, False)
                header = [line.split(' | ', 3)[3] for line in path.read_text(encoding='utf-8').splitlines()
                          if ' | logging | ' in line and line.split(' | ', 3)[3].startswith('Platurum ')]
                self.assertEqual(['Platurum version: 1.4.11', f'Platurum package: {package}'], header)


class TestDescribeAppPackage(ElectrumTestCase):
    """BR-226: describe_app_package, the build named in the log header and in the shown error report"""

    def test_on_a_phone_the_package(self):
        with mock.patch('electrum.platform.is_android', return_value=True), \
                mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'):
            self.assertEqual('app.platurum.test.electrum', electrum_logging.describe_app_package())

    def test_elsewhere_not_android(self):
        with mock.patch('electrum.platform.is_android', return_value=False):
            self.assertEqual('not Android', electrum_logging.describe_app_package())

    def test_never_raises(self):
        # the header and the report must not fail on it: the package unreadable (jnius failing) is said so
        with mock.patch('electrum.platform.is_android', return_value=True), \
                mock.patch('electrum.util.get_android_package_name', side_effect=RuntimeError('no context')):
            self.assertEqual('unknown (RuntimeError)', electrum_logging.describe_app_package())


# ---------------------------------------------------------------------------------------------------------------------
# Platurum (BR-95): what "Share full log file" still cuts out of the log it otherwise keeps as it is.
# The keys are public test vectors: the master key of BIP32 test vector 1, and the WIF of the private key
# 0C28FCA3...2AEDB8D1D (uncompressed and compressed), as the Bitcoin wiki gives them.
XPRV = ('xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJxWUtg6LnF5kejMRNNU3TGtRBeJgk33yuGBxrMPHi')
XPUB = ('xpub661MyMwAqRbcFtXgS5sYJABqqG9YLmC4Q1Rdap9gSE8NqtwybGhePY2gZ29ESFjqJoCu1Rupje8YtGqsefD265TMg7usUDFdp6W1EGMcet8')
WIF = '5HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTLvyTJ'
WIF_COMPRESSED = 'KwdMAjGmerYanjeui5SHS7JkmpZvVipYvB2LJGU1ZxJwYvP98617'
LNURL = ('LNURL1DP68GURN8GHJ7UM9WFMXJCM99E3K7MF0V9CXJ0M385EKVCENXC6R2C35XVUKXEFCV5MKVV34X5EKZD3EV56NYD3HXQURZEPEXEJXXEPNX'
         'SCRVWFNV9NXZCN9XQ6XYEFHVGCXXCMYXYMNSERXFQ5FNS')
SWEPT = ("txins ([<electrum.transaction.PartialTxInput object at 0x7f10>], {b'\\x03O5[\\xd1': b'"
         + '\\x11' * 32 + "'})")


def full(text: str) -> str:
    return electrum_logging.mark_secrets_in_full_log(text)


class TestMarkSecretsInFullLog(ElectrumTestCase):

    def test_private_keys_are_cut_out_by_their_shape(self):
        for secret in (XPRV, 'zprv' + XPRV[4:], WIF, WIF_COMPRESSED, 'p2wpkh:' + WIF_COMPRESSED):
            with self.subTest(secret=secret):
                key = secret.split(':')[-1]
                self.assertEqual(
                    _line('keystore', f'loaded {secret.replace(key, "<private key removed>")}, next')
                    + f'  continued: "{secret.replace(key, "<private key removed>")}"\n',
                    full(_line('keystore', f'loaded {secret}, next') + f'  continued: "{secret}"\n'))

    def test_extended_private_keys_of_every_script_type_and_network_are_cut_out(self):
        # (fix round 1, B-F6) the master key of BIP32 test vector 1 (seed 000102...0f) with each of the prefixes of
        # SLIP-132 that Electrum writes: mainnet x, y, Y, z, Z and testnet t, u, U, v, V
        from electrum import constants
        from electrum.bip32 import BIP32Node
        keys = [BIP32Node.from_rootseed(bytes(range(16)), xtype=xtype).to_xprv(net=net)
                for net in (constants.BitcoinMainnet, constants.BitcoinTestnet)
                for xtype in ('standard', 'p2wpkh-p2sh', 'p2wsh-p2sh', 'p2wpkh', 'p2wsh')]
        self.assertEqual(['xprv', 'yprv', 'Yprv', 'zprv', 'Zprv', 'tprv', 'uprv', 'Uprv', 'vprv', 'Vprv'],
                         [key[:4] for key in keys])
        self.assertEqual(XPRV, keys[0])  # (the vector itself)
        for key in keys:
            with self.subTest(key=key[:4]):
                self.assertEqual(_line('keystore', 'loaded <private key removed>, next'),
                                 full(_line('keystore', f'loaded {key}, next')))

    def test_what_the_sweep_of_older_builds_logged_is_cut_out_and_its_neighbours_are_not(self):
        text = (_line('gui.qml.qetxfinalizer', SWEPT, 'DEBUG')
                + _line('gui.qml.qetxfinalizer', 'txins not set, ignoring update()', 'DEBUG')
                + _line('gui.qml.qetxfinalizer', 'sweep: 2 inputs found', 'DEBUG')
                + _line('gui.qml.qetxfinalizer', 'fee: 141, inputs: 2, outputs: 1', 'DEBUG')
                + _line('lnworker.LNWallet.[w]', SWEPT, 'DEBUG'))  # (another logger: not that writer)
        marked = full(text)
        self.assertEqual(
            _line('gui.qml.qetxfinalizer', 'txins <private keys removed>', 'DEBUG')
            + _line('gui.qml.qetxfinalizer', 'txins not set, ignoring update()', 'DEBUG')
            + _line('gui.qml.qetxfinalizer', 'sweep: 2 inputs found', 'DEBUG')
            + _line('gui.qml.qetxfinalizer', 'fee: 141, inputs: 2, outputs: 1', 'DEBUG')
            + _line('lnworker.LNWallet.[w]', SWEPT, 'DEBUG'), marked)

    def test_lnurl_links_and_the_secret_of_a_withdrawal_are_cut_out(self):
        cases = [
            (_line('gui.qml.qeapp', f"received intent: 'lightning:{LNURL}'", 'DEBUG'),
             _line('gui.qml.qeapp', "received intent: '<lnurl removed>'", 'DEBUG')),
            (_line('gui.qml.qeapp', f'uri received (main): {LNURL.lower()}', 'WARNING'),
             _line('gui.qml.qeapp', 'uri received (main): <lnurl removed>', 'WARNING')),
            (_line('gui.qml.qeapp', "received intent: 'lnurlw://service.example/w/9f3a?t=77'", 'DEBUG'),
             _line('gui.qml.qeapp', "received intent: '<lnurl removed>'", 'DEBUG')),
            # BR-567 (plan lnurl-auth v2 D8): a login link (LUD-17), whose k1 is the site's challenge; in capitals too,
            # and as main.qml logs a link (the line test_qml_full_log.py's list says is cut)
            (_line('gui.qml.qeapp', "received intent: 'keyauth://site.example/l?tag=login&k1=5a5a'", 'DEBUG'),
             _line('gui.qml.qeapp', "received intent: '<lnurl removed>'", 'DEBUG')),
            (_line('gui.qml.qeapp', "received intent: 'KEYAUTH://site.example?tag=login&k1=5a5a'", 'DEBUG'),
             _line('gui.qml.qeapp', "received intent: '<lnurl removed>'", 'DEBUG')),
            (_line('gui.qml.qeapp', 'uri received (main): keyauth://site.example/l?tag=login&k1=5a5a', 'WARNING'),
             _line('gui.qml.qeapp', 'uri received (main): <lnurl removed>', 'WARNING')),
            # (fix round 1, A-F5) the scheme in capitals: qeapp.py lowers it only to compare it, and logs the link
            # as it came
            (_line('gui.qml.qeapp', "received intent: 'LNURLW://service.example/w/9f3a?t=77'", 'DEBUG'),
             _line('gui.qml.qeapp', "received intent: '<lnurl removed>'", 'DEBUG')),
            # payment_identifier.py:359
            (_line('payment_identifier.PaymentIdentifier',
                   "LNURL data: LNURL3Data(callback_url='https://service.example/w/cb/9f3a?t=77', k1='0f1e2d3c', "
                   "default_description='gift', min_withdrawable_sat=1, max_withdrawable_sat=1000)", 'DEBUG'),
             _line('payment_identifier.PaymentIdentifier',
                   "LNURL data: LNURL3Data(callback_url='https://service.example/<lnurl removed>', "
                   "k1=<lnurl secret removed>, "
                   "default_description='gift', min_withdrawable_sat=1, max_withdrawable_sat=1000)", 'DEBUG')),
            # qerequestdetails.py:233
            (_line('gui.qml.qerequestdetails',
                   "requesting lnurlw: {'domain': 'service.example', 'callback_url': "
                   "'https://service.example:8443/w/cb/9f3a', 'max_withdrawable_sat': 1000, 'k1': '0f1e2d3c'}", 'DEBUG'),
             _line('gui.qml.qerequestdetails',
                   "requesting lnurlw: {'domain': 'service.example', 'callback_url': "
                   "'https://service.example:8443/<lnurl removed>', 'max_withdrawable_sat': 1000, "
                   "'k1': <lnurl secret removed>}", 'DEBUG')),
            # payment_identifier.py:365: the link of the voucher as plain https, in the error of the first request
            (_line('payment_identifier.PaymentIdentifier',
                   '_do_resolve() got error: LNURLError("Client error: 503, message=\'Service Unavailable\', '
                   'url=\'https://service.example/w/9f3a?secret=77\'")', 'ERROR'),
             _line('payment_identifier.PaymentIdentifier',
                   '_do_resolve() got error: LNURLError("Client error: 503, message=\'Service Unavailable\', '
                   'url=\'https://service.example/<lnurl removed>\'")', 'ERROR')),
            (_line('lnurl', 'lnurl response: {"status": "OK", "k1": "0f1e2d3c", "callback": "http://s.example/cb"}'),
             _line('lnurl', 'lnurl response: {"status": "OK", "k1": <lnurl secret removed>, '
                            '"callback": "http://s.example/<lnurl removed>"}')),
            # k1 as a parameter of a query, whoever logs it
            (_line('network.Network', 'request failed: https://service.example/cb?k1=0f1e2d3c&pr=lnbc1'),
             _line('network.Network', 'request failed: https://service.example/cb?k1=<lnurl secret removed>&pr=lnbc1')),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(expected, full(text))

    def test_the_password_of_a_proxy_is_cut_out_whatever_its_characters(self):
        def proxy(password):
            return {'enabled': True, 'mode': 'socks5', 'host': 'proxy.example', 'port': '9050', 'user': 'bob',
                    'password': password}
        passwords = ['hunter2', "it's", 'say "hi"', 'both \' and "', 'back\\slash', 'a, b', 'x}y', "'", '\\']
        for message in ('configuring proxy: {!r}', "configuring server: {{'server': 's.example:50002:s', 'proxy': {!r}}}",
                        "enabling autoconnect: {{'autoconnect': True, 'proxy': {!r}, 'want_proxy': True}}"):
            for password in passwords:
                with self.subTest(message=message, password=password):
                    line = _line('wizard.ServerConnectWizard', message.format(proxy(password)), 'DEBUG')
                    self.assertIn(repr(password), line)  # (the fixture holds the password as Python prints it)
                    marked = full(line)
                    self.assertEqual(line.replace(repr(password), "'<password removed>'"), marked)
                    self.assertIn("'user': 'bob', 'password': '<password removed>'}", marked)
            for nothing in (None, ''):  # no password: nothing to cut
                line = _line('wizard.ServerConnectWizard', message.format(proxy(nothing)), 'DEBUG')
                self.assertEqual(line, full(line))
        # the same dict from another writer is not that of the wizard
        other = _line('network.Network', f'settings {proxy("hunter2")!r}')
        self.assertEqual(other, full(other))

    def test_what_the_developer_needs_is_kept_as_it_is(self):
        kept = (
            _line('keystore', f'xpub {XPUB}')
            + _line('wallet.Standard_Wallet.[savings]', 'adding tx for bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4 '
                                                        'and 1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2')
            + _line('lnworker.LNWallet.[savings]', 'error reported by 03' + 'ab' * 32 + '. channel 812345x1200x1')
            + _line('gui.qml.qeinvoice', "invoice lnbc2500u1pvjluezpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzq "
                                         "'paying the rent'", 'DEBUG')
            + _line('gui.qml.qeapp', "received intent: 'bitcoin:bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4?amount=1'")
            + _line('gui.qml.qeapp', "received intent: 'lnurlp://service.example/pay/bob'", 'DEBUG')
            + _line('interface.[electrum.example:50002]', 'connection established, see https://electrum.example/a?b=c')
            + _line('network.Network', "setting proxy self.enabled=True self.mode='socks5' self.host='proxy.example' "
                                       "self.port='9050' self.user='bob'")
            + _line('lnworker.LNWallet.[savings]', 'saving preimage for ' + 'cd' * 32, 'DEBUG')
            + 'Traceback (most recent call last):\n  File "electrum/lnworker.py", line 1, in pay\n')
        self.assertEqual(kept, full(kept))

    def test_every_rule_works_inside_one_line(self):
        # the text may be given in parts that end at a line: the parts give what the whole gives
        text = (_line('gui.qml.qetxfinalizer', SWEPT, 'DEBUG') + _line('keystore', XPRV) + _line('keystore', WIF)
                + _line('gui.qml.qeapp', LNURL) + _line('lnurl', "url='https://s.example/w?x=1' 'k1': 'aa'")
                + _line('wizard.ServerConnectWizard', "configuring proxy: {'password': 'hunter2'}"))
        lines = text.splitlines(keepends=True)
        self.assertEqual(6, len(lines))
        self.assertEqual(full(text), ''.join(full(line) for line in lines))
        marks = sorted(set(m for m in electrum_logging.FULL_LOG_MARKS if m in full(text)))
        self.assertEqual(['<lnurl removed>', '<lnurl secret removed>', '<password removed>',
                          '<private key removed>', '<private keys removed>'], marks)
        # a line that only looks like the head of an entry in its second half does not join the line before it
        self.assertEqual('20261116T015645.543541Z |\nDEBUG | gui.qml.qetxfinalizer | txins (1)\n',
                         full('20261116T015645.543541Z |\nDEBUG | gui.qml.qetxfinalizer | txins (1)\n'))

    def test_marking_logs_nothing(self):
        # (the logger of this module is one of the sources of the anonymised file)
        with self.assertNoLogs('electrum', level='DEBUG'):
            full(_line('keystore', XPRV) + _line('lnurl', "k1='aa'"))
        with self.assertLogs('electrum', level='DEBUG') as control:  # the capture sees what this module logs
            electrum_logging.get_logger('electrum.logging').info('control')
        self.assertEqual(1, len(control.records))


class TestTheSharedLogIsMadeInParts(ElectrumTestCase):
    """BR-733: "Share log file" replaces the values part by part (log_for_sharing), so that no rule keeps the other
    threads waiting while it goes over megabytes. What it returns is, character for character, what the two functions
    that take the text whole return, wherever the parts end; a work that is broken off returns nothing.

    The expected text is that of redact_log_text(filter_log_for_sharing(...)): the same rules, with no parts; what the
    rules themselves do is told by the cells above and by the recorded file of tests/qml/test_qml_share_log.py."""

    NODE_A, NODE_B = '03' + 'ab' * 32, '02' + 'cd' * 32
    # one line at least for every rule; an entry of a module that is shared before every line that continues one
    LINES = [
        _line('lnworker.LNWallet.[w]', 'a channel that only the last line says is ours: 812345x1200x1'),
        _line('lnworker.LNWallet.[w]', 'a name that only a later logger name says is one: holiday money'),
        _line('gui.qml.qeinvoice', 'an entry that is not shared'),
        'and its second line\n',
        _line('lnworker.LNWallet.[holiday money]', 'pay lightning:lnbc2500u1' + 'qpzry9x8' * 5),
        _line('lnworker.LNWallet.[w]', 'pay lno1' + 'qpzry9x8' * 5 + ' and LNURL1' + 'QPZRY9X8' * 5),
        _line('lnworker.LNWallet.[w]', 'to bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4 or 1BoatSLRHtKNngkdXEeobR76b53LETtpyT'),
        _line('lnworker.LNWallet.[w]', 'xpub' + 'A1' * 53 + ' and L' + '1a' * 25 + 'b'),
        _line('lnpeer.Peer.[w, 02cdcdcdcd-1a2b3c4d]', 'at ' + 'ab2' * 18 + 'cd.onion', 'DEBUG'),
        _line('lnworker.LNWallet.[w]', "htlcs {'0c6539" + '0004b0' + "0001:7': 1}"),
        _line('lnpeer.Peer.[LNGossip, 03abababab-1a2b3c4d]', f'connected to {NODE_A}@peer.example.org:9735', 'DEBUG'),
        _line('lnworker.LNWallet.[w]', 'failed to connect 03abababab@host_1.example. again, 700123x456x7'),
        _line('lnpeer.Peer.[holiday money, 02cdcdcdcd-1a2b3c4d]', 'Received 700123x456x7', 'DEBUG'),
        _line('lnworker.LNWallet.[w]', 'hash ' + '5e' * 32 + ' data ' + 'cHNidP8BAN8CAAAAAVY' * 3 + '=='),
        _line('lnrouter.LNPathFinder', f'route: {NODE_B[:10]} -[700124x456x7 fee=1000msat]-> {NODE_A[:10]}'),
        _line('gossip_catch_up', 'peers (msgs/s, old updates): 03abab 1 2, 02cdcd 3 4'),
        _line('lnworker.LNWallet.[w]', 'ips 2001:db8:0:0:0:0:0:1, fe80::1 and 10.1.2.3'),
        _line('lnworker.LNWallet.[w]', "job of interface.[myhome.example] and electrum.example.org:50002:s, b'\\x03\\x04'"),
        _line('lnworker.PaySession.[d9f3aa74-419e]', "channels_with_funds: {(b'\\x01', 5): [7]}, have_direct_channel"),
        _line('lnworker.LNWallet.[w]', 'Exception in PaySession.[d9f3aa74-419e]: PaymentFailure()', 'ERROR'),
        'Traceback (most recent call last):\n',
        '  File "/data/wallets/holiday money", line 2938, in pay_to_node\n',
        f'PaymentFailure: Giving up at {NODE_A}\n',
        '\n',
        # the one rule that goes over the end of a line: a name of a server that is cut by line ends, once with a "]"
        # that another rule takes away before it, and a second such name right after the first
        _line('lnworker.LNWallet.[w]', 'job of interface.[half a name'),
        'and more of the name\n',
        "with b'bytes ] of' it\n",
        'to its end] and interface.[another\n',
        'name], done\n',
        # ends of lines that are not line feeds: "^" does not match after them
        'cut\r20261116T015645.543541Z |     INFO | lnworker.LNWallet.[after a return] | x\n',
        'cut\u202820261116T015645.543541Z |     INFO | lnworker.LNWallet.[after a separator] | x\n',
        _line('lnworker.LNWallet.[w]', 'sent htlc 7 over 812345x1200x1: amount=250000 msat'),
        _line('lnworker.LNWallet.[w]', 'and a server whose name never ends: interface.[abc'),
        'the last line, without an end',
    ]

    def _whole(self, text: str) -> str:
        return redact_log_text(filter_log_for_sharing(text), key=KEY, wallet_names=['savings'])

    def _in_parts(self, text: str, size: int, **kwargs) -> str:
        with mock.patch.object(electrum_logging, 'SHARED_LOG_PART_SIZE', size):
            return electrum_logging.log_for_sharing(text, key=KEY, wallet_names=['savings'], **kwargs)

    def test_the_lines_of_this_cell_have_a_match_for_every_rule(self):
        text = ''.join(self.LINES)
        shared = self._whole(text)
        redactor = electrum_logging._LogRedactor
        for kind, pattern, _group in redactor._RULES:
            self.assertRegex(text, pattern, kind)
        for pattern in (redactor._BYTES, redactor._CHANNELS_WITH_FUNDS, *redactor._WALLET_NAMES, redactor._WALLET_PATH,
                        redactor._OUR_CHANNEL, redactor._ABOUT_OUR_CHANNELS, redactor._OUR_FIRST_HOP):
            self.assertRegex(text, pattern)
        # by hand: what is said only later in the log is known in its first lines
        first, second = shared.splitlines()[:2]
        self.assertTrue(first.endswith('is ours: ' + label('channel', '812345x1200x1', 'our channel')), first)
        self.assertTrue(second.endswith('is one: ' + label('wallet', 'holiday money')), second)
        # ... and the name of a server is replaced over the ends of its lines
        server = "half a name\nand more of the name\nwith " + label('bytes', b'bytes ] of'.hex()) + ' it\nto its end'
        self.assertIn('interface.[' + label('server', server) + ']', shared)

    def test_the_text_is_the_same_wherever_the_parts_end(self):
        text = ''.join(self.LINES)
        whole = self._whole(text)
        for size in (*range(1, len(text), 5), len(text), len(text) + 1):  # (1: every line is a part of its own)
            self.assertEqual(whole, self._in_parts(text, size), size)

    def test_the_text_is_the_same_whichever_line_a_log_ends_or_starts_with(self):
        for n in range(1, len(self.LINES)):
            for text in (''.join(self.LINES[:n]), ''.join(self.LINES[n:]), ''.join(self.LINES[n:] + self.LINES[:n])):
                whole = self._whole(text)
                for size in (1, 90, 700):
                    self.assertEqual(whole, self._in_parts(text, size), (n, size))

    def test_the_text_of_a_big_log_is_the_same_with_the_parts_of_the_product(self):
        lines = self.LINES[:-1]
        text = ''.join(line.replace('5e5e', f'{n:04x}') for n in range(450) for line in lines) + self.LINES[-1]
        self.assertGreater(len(filter_log_for_sharing(text)), 5 * electrum_logging.SHARED_LOG_PART_SIZE)
        parts = []
        shared = electrum_logging.log_for_sharing(text, key=KEY, wallet_names=['savings'],
                                                  between_parts=lambda: parts.append(1))
        self.assertTrue(self._whole(text) == shared, 'the text made in parts is another one')
        self.assertGreater(len(parts), 15)  # three goes over the text, more than five parts each

    def test_a_name_with_a_line_feed_in_it_is_replaced_whole(self):
        text = _line('lnworker.LNWallet.[w]', 'the wallet two\nlines is open') * 3
        with mock.patch.object(electrum_logging, 'SHARED_LOG_PART_SIZE', 1):
            shared = electrum_logging.log_for_sharing(text, key=KEY, wallet_names=['two\nlines'])
        self.assertEqual(redact_log_text(text, key=KEY, wallet_names=['two\nlines']), shared)
        self.assertEqual(3, shared.count('the wallet ' + label('wallet', 'two\nlines') + ' is open'))

    def test_a_work_that_is_broken_off_returns_nothing(self):
        class BrokenOff(Exception):
            pass

        text = ''.join(self.LINES)
        calls = []
        self._in_parts(text, 1, between_parts=lambda: calls.append(1))
        self.assertGreater(len(calls), 60)
        for n in range(len(calls)):  # at every occasion
            left = [None] * n

            def between_parts():
                if not left:
                    raise BrokenOff()
                left.pop()
            with self.assertRaises(BrokenOff):
                self._in_parts(text, 1, between_parts=between_parts)

    def test_an_error_in_the_middle_of_the_parts_is_not_a_shorter_log(self):
        replace, done = electrum_logging._LogRedactor._replace, []

        def failing(redactor, *args, **kwargs):
            done.append(1)
            if len(done) == 5:
                raise MemoryError()
            return replace(redactor, *args, **kwargs)
        with mock.patch.object(electrum_logging._LogRedactor, '_replace', failing):
            with self.assertRaises(MemoryError):
                self._in_parts(''.join(self.LINES), 1)
        self.assertEqual(5, len(done))
