"""S41 swap-window (inventory §4, rows swap-reverse, swap-normal-leave, family Ф5; BR-836): the window «Lightning Swap» on the
phone, with a network that takes the swap's transaction and with one that refuses it.

Stand Ф1 + Ф5: B also serves swaps (Electrum's own plugin `swapserver`, HTTP on the namespace's 127.0.0.1:5455, the app:
10.0.2.2:5455; stand.sh turns it on for a session with S41 alone) and gets coins of the miner for the reverse swap. The app's
Electrum server is a relay of the runner in front of electrumx (Relay): while it refuses, a broadcast is answered as electrumx
answers a transaction its node rejects, and goes no further; everything else passes. S41 stands alone in its session: the server and
the swap provider are written into the app's config before its first unlock.
The steps, all in one run:
  1. Channels → Swap: the window ready, its slider moved, its four rows; Back (the key, then the gesture) closes it;
  2. on-chain → Lightning, the network takes it: Ok → «Confirm Lightning swap?» Yes → «Success!»; blocks; the money arrived;
  3. the same, refused: no «Success!», the note, left through Cancel alone (Back, the gesture, no X); a block under the refusal: the
     same transaction again, refused again; the refusal lifted, a block: the same transaction, «Success!», the money arrived;
  4. refused, then Cancel: the window says how it ended; the refusal lifted, blocks: nothing is sent any more; Back closes it; at the
     swap's locktime the held payment goes back, the channel is open, the balances are the ones of before;
  5. Lightning → on-chain, to the end; its «Success!» left with Back.
Expected values: B's side of its channel (B), W1's coins as bitcoind's watch-only wallet holds them, bitcoind's mempool, the bytes the
relay was given; the provider's terms as its /getpairs says them, the arithmetic by hand (expected_receive). The app's rows are read
as what the person was promised, and compared with what came.
Named checks (each fault proven alone, `prove ONLY=S41:<fault>`: the baseline and the run after the revert are whole runs; under a
fault the run ends at the red of its own check, what hangs then is brought to an end, `clear_away`):
  s41.refused   ← s41-success-though-refused [py]: the note, no «Success!», Cancel alone, nothing in the mempool;
  s41.held_open ← s41-back-closes [qml]: Back (key, gesture, key) changes nothing;
  s41.again     ← s41-never-again [py]: a block under the refusal: the same bytes once more, refused; the refusal lifted, a block:
                  the same transaction, «Success!»;
  s41.silent    ← s41-sent-after-cancel [py]: after Cancel, two blocks with a network that takes everything: nothing is sent;
  s41.arrived   ← s41-receive-without-server-fee [py] (s41.window is red under it too): what came is what the rows said;
  s41.reverse   ← s41-claim-fee-too-low [py]: the same of Lightning → on-chain.
No fault of their own: s41.window (but see s41.arrived), s41.back, s41.sent, s41.arrived2, s41.refused2, s41.cancelled,
s41.returned, s41.log, s41.qml — the judges' cells (tests/test_android_emulator_swap.py).
Diagnostics: s41.away — the app left with Home for 45 s while the window retries, a block meanwhile (step 3); s41.qml_tab.
Both notes are read word for word, in English, at a text size of 100 %.
Not measured: what the window does when the app is away longer than the step takes; a provider found through Nostr.
"""
import json
import math
import os
import re
import socket
import threading
import time
import urllib.request
from fractions import Fraction

from emutest import away, br31, daily, places, safety
from emutest.device import DATA_DIR, HarnessError, center, subtree
from emutest.runner import Check
from emutest.stand import RpcError, btc_to_sat, rpc, tx_fee_sat

ID = 'S41'
TITLE = 'swap-window'
BOOTS = True                # the scenario starts the app itself: its config names the relay before the first unlock
FAULTS = {'s41-success-though-refused': 's41.refused', 's41-back-closes': 's41.held_open', 's41-never-again': 's41.again',
          's41-sent-after-cancel': 's41.silent', 's41-receive-without-server-fee': 's41.arrived',
          's41-claim-fee-too-low': 's41.reverse'}
STIMULI = ()
SETTLES_B = True
NO_RETRY = ('s41.window', 's41.back', 's41.sent', 's41.arrived', 's41.refused', 's41.held_open', 's41.again', 's41.arrived2',
            's41.refused2', 's41.cancelled', 's41.silent', 's41.returned', 's41.reverse', 's41.log',
            's41.qml')     # money: one red is the defect

SWAP_PORT = 5455            # stand.sh
SERVER_PORT, RELAY_PORT = 51001, 51011
B_COINS_SAT = 3_000_000
# in regtest the provider's mining fee is 22 500 sat, the claim's as much: smaller swaps cost above a quarter, and the wallet refuses them
FORWARD_SAT, REVERSE_SAT = 120_000, 400_000
LOCKTIME_BLOCKS = 70        # LOCKTIME_DELTA_REFUND of the provider (submarine_swaps.py), typed here
WINDOW = 'Lightning Swap'
CONFIRM = 'Confirm Lightning swap?'
SUCCESS = 'Success!'
ROWS = ('You send', 'You receive', 'Server fee', 'Mining fee')
REFUSED = ('The network has not accepted the transaction yet. The wallet keeps trying while this window is open. Do not keep the app '
           'closed for more than a day: if the swap goes through meanwhile, you could lose the swap amount.')
ENDED = ('The network has not accepted the transaction. Most likely the swap did not take place, and your coins are still in the '
         'wallet. If the transaction does get through, the swap goes on as usual. Open the app again in a day or two and leave it open '
         'for a few minutes: until then your channel may receive less. Otherwise the server may close your channel, and you would lose '
         'the amount of a swap that did get through.')
PRESSED_AGAIN = 's41_ok_pressed_again'      # the verdict's measurements: how often in the session Ok took a second press (Run.start)
LOG_LINE = r'failed to broadcast swap funding transaction: TxBroadcastServerReturnedError'     # one for each refusal made here


# --- the door in front of electrumx ------------------------------------------------------------------------------------
class Relay:
    """the app's Electrum server: line for line electrumx's, both ways. While `refusing`, a broadcast is answered here with the
    error electrumx gives for a transaction its node does not take. `sent`: every broadcast of the app, in order: {'t', 'raw',
    'refused', 'answer': electrumx's result or error, None while it has not come}"""
    BROADCAST = 'blockchain.transaction.broadcast'

    def __init__(self, to_port: int, port: int):
        self.to_port, self.refusing, self.sent, self.strange, self.runs = to_port, False, [], [], 0
        self.sock = socket.create_server(('127.0.0.1', port))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                app, _ = self.sock.accept()
            except OSError:
                return
            try:
                server = socket.create_connection(('127.0.0.1', self.to_port), timeout=10)
                server.settimeout(None)
            except OSError:
                app.close()
                continue
            waiting, lock = {}, threading.Lock()       # the broadcasts that went on to electrumx, by their id; one writer at a time
            threading.Thread(target=self._pump, args=(app, server, lambda x: self._up(x, app, lock, waiting), None), daemon=True).start()
            threading.Thread(target=self._pump, args=(server, app, lambda x: self._down(x, waiting), lock), daemon=True).start()

    def _up(self, line: bytes, app, lock, waiting):
        """a line of the app: what goes on to electrumx, or None"""
        if self.BROADCAST.encode() not in line:
            return line
        msg = json.loads(line)
        if not isinstance(msg, dict) or msg.get('method') != self.BROADCAST:
            self.strange.append(line[:200].decode(errors='replace'))        # a batch or a package: not this scenario's
            return line
        refused = self.refusing
        entry = {'t': time.time(), 'raw': msg['params'][0], 'refused': refused, 'answer': None}
        if refused:
            entry['answer'] = error = {'code': 1, 'message': 'the transaction was rejected by network rules.\n\nmin relay fee not met'
                                       f'\n[{entry["raw"]}]'}
            self.sent.append(entry)
            with lock:
                app.sendall(json.dumps({'jsonrpc': '2.0', 'error': error, 'id': msg['id']}).encode() + b'\n')
            return None
        waiting[msg['id']] = entry
        self.sent.append(entry)
        return line

    @staticmethod
    def _down(line: bytes, waiting):
        if waiting:
            msg = json.loads(line)
            if isinstance(msg, dict) and msg.get('id') in waiting:
                waiting.pop(msg['id'])['answer'] = msg.get('error') or msg.get('result')
        return line

    @staticmethod
    def _pump(src, dst, through, lock):
        try:
            with src.makefile('rb') as f:
                for line in f:
                    line = through(line)
                    if line is None:
                        continue
                    if lock:
                        with lock:
                            dst.sendall(line)
                    else:
                        dst.sendall(line)
        except (OSError, ValueError):
            pass
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


# --- the provider --------------------------------------------------------------------------------------------------------
def provider(bound=60) -> dict:
    """the provider's terms as it says them: {'percent': Fraction, 'mining': sat, 'forward', 'reverse', 'min'}"""
    t0, last = time.time(), None
    while time.time() - t0 < bound:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{SWAP_PORT}/getpairs', timeout=10) as r:
                p = json.load(r)['pairs']['BTC/BTC']
            return {'percent': Fraction(str(p['fees']['percentage'])), 'mining': p['fees']['minerFees']['baseAsset']['mining_fee'],
                    'forward': p['limits']['max_forward_amount'], 'reverse': p['limits']['max_reverse_amount'],
                    'min': p['limits']['minimal']}
        except OSError as e:
            last = e
            time.sleep(1)
    raise HarnessError(f'{ID}: the swap provider does not answer in {bound} s: {last}')


def expected_receive(send: int, terms: dict) -> int:
    """on-chain → Lightning, by hand: the provider keeps its mining fee, and its percentage of what arrives, rounded up"""
    x = send - terms['mining']
    return x - math.ceil(Fraction(x) * terms['percent'] / (100 + terms['percent']))


# --- the window ----------------------------------------------------------------------------------------------------------
def window(its) -> list:
    """the items of the window «Lightning Swap», its popup first; [] when it is not open"""
    for i in reversed(range(len(its))):
        if 'QQuickPopupItem' in its[i].get('class', '') and its[i].get('opacity', 1) > 0.01:
            sub = [its[i]] + subtree(its, i)
            if any(x.get('text') == WINDOW for x in sub):
                return sub
    return []


def rows(sub) -> dict:
    """{label: the texts of its row}"""
    out, cur = {}, None
    for it in sub:
        if it.get('opacity', 1) <= 0.01:
            continue
        t = br31.normalize(it.get('text') or '')
        if 'Slider' in it.get('class', ''):
            cur = None
        elif t in ROWS:
            cur = t
            out[t] = []
        elif cur and t:
            out[cur].append(t)
    return out


def figures(sub) -> dict:
    return {k: next((n for n in map(daily.sat, v) if n is not None), None) for k, v in rows(sub).items()}


def slider(sub):
    """(the slider, its handle) or (None, None)"""
    at = [i for i, it in enumerate(sub) if 'Slider' in it.get('class', '') and 'Handle' not in it['class'] and 'Guard' not in it['class']]
    if not at:
        return None, None
    kids = subtree(sub, at[-1])
    named = [k for k in kids if 'SliderHandle' in k.get('class', '')]
    round_ = [k for k in kids if abs(k['rect'][2] - k['rect'][3]) < 1 and 8 <= k['rect'][2] <= 60]
    got = named or round_
    return sub[at[-1]], (got[0] if got else None)


def beyond(its, sub) -> list:
    """the texts of the window that lie past a side of the screen, or begin above it (the list may go on below)"""
    w = its[0]['rect'][2]
    out = []
    for it in sub:
        if it.get('text') and it.get('opacity', 1) > 0.01:
            x, y, iw, _ = it['rect']
            if x < -0.5 or x + iw > w + 0.5 or y < -0.5:
                out.append(f'{it["text"][:40]!r} {it["rect"]}')
    return out


def look(ctx) -> dict:
    """one look at the screen"""
    its = ctx.tree()
    sub = window(its)
    said = [br31.normalize(x.get('text')) for x in sub if x.get('text') and x.get('opacity', 1) > 0.01]
    every = daily.shown(its)
    return {'t': time.time(), 'open': bool(sub), 'said': said, 'refused': REFUSED in ' '.join(said), 'ended': ENDED in ' '.join(said),
            'success': any(SUCCESS in t for t in every), 'popup': SUCCESS in away.open_popups(its), 'quit': away.CLOSE_APP in every,
            'cancel': bool(daily.buttons(sub, 'Cancel')), 'ok': [on for _, on in daily.buttons(sub, 'Ok')],
            'x': any('M3IconButton' in x.get('class', '') and x.get('opacity', 1) > 0.01 for x in sub),
            'slides': bool((slider(sub)[0] or {}).get('enabled')), 'figures': figures(sub), 'beyond': beyond(its, sub) if sub else []}


def short(s: dict) -> str:
    # (short names of no BIP39 word: a run of three such words is masked in everything that reaches the disk)
    def sign(v):
        return '+' if v else '-'
    return (f'wnd{sign(s["open"])} noteRefused{sign(s["refused"])} noteEnded{sign(s["ended"])} saysSuccess{sign(s["success"])} '
            f'btnCancel{sign(s["cancel"])} btnOk{"".join(sign(v) for v in s["ok"]) or "(none)"} btnX{sign(s["x"])}')


class Enough(Exception):
    """the check of the fault this run is under is red: nothing of the rest is asked"""


class Run:
    """the scenario's own hands: the relay, the looks, the story. `until`: the check whose red ends the run; `n`: which run of the
    session this is (each keeps its own files)"""

    def __init__(self, ctx, relay, until=None, n=1):
        self.ctx, self.story, self.t0, self.checks, self.until_red = ctx, [], time.time(), [], until
        self.relay, self.tag = relay, 's41' if n == 1 else f's41-run{n}'

    def tell(self, text: str):
        self.story.append(f'+{time.time() - self.t0:7.1f} s  {text}')
        self.ctx.write_text(f'{self.tag}-story.txt', '\n'.join(self.story) + '\n')

    def check(self, cid, bad: list, evidence=None, note=''):
        c = Check(cid, not bad, '; '.join(bad) or note)
        c.evidence = evidence
        self.checks.append(c)
        self.tell(f'{cid}: {"green" if c.ok else "RED"} {c.message}')
        if not c.ok and cid == self.until_red:
            raise Enough(cid)

    def shot(self, name) -> str:
        """the tree and the picture. The harness photographs no screen with a text its redaction masks, and it masks three common
        words in a row, as this window's own are; here the window is not secure and no word of the run's seed is on the screen"""
        reply = self.ctx.probe.tree()
        words = {w for it in reply['result']['items'] for k in ('text', 'title', 'displayText', 'placeholderText')
                 for w in re.findall('[a-z]+', (it.get(k) or '').lower())}
        base = self.ctx.save_evidence(f'{self.tag}-{name}', reply=reply, screenshot=False)
        if not reply.get('secure') and not words & {w.lower() for w in self.ctx.stand.seed_words}:
            self.ctx.dev.screenshot(os.path.join(self.ctx.evidence, base + '.png'))
        return base

    def look(self, why='') -> dict:
        s = look(self.ctx)
        if why:
            self.tell(f'{why}: {short(s)}')
        return s

    def until(self, pred, bound: float, seen: list = None, step=0.5):
        """looks until `pred(look)`; (that look, or None at the bound). Every look goes to `seen`"""
        t0 = time.time()
        while True:
            s = self.look()
            if seen is not None:
                seen.append(s)
            if pred(s):
                return s
            if time.time() - t0 > bound:
                return None
            time.sleep(step)

    # --- the hands ---
    def open(self) -> dict:
        ctx = self.ctx
        places.nav(ctx, 'Channels')
        its, i = places.visible(ctx, index_of=lambda its: places.buttons(its, 'Swap') or None)
        ctx.tap_item(its[i])
        seen = []
        s = self.until(lambda s: s['slides'] and 'Initializing...' not in s['said'], 40, seen, step=0.2)
        self.tell(f'the window: «Initializing...» in {sum("Initializing..." in x["said"] for x in seen)} of {len(seen)} looks, '
                  f'{"ready" if s else "NOT ready"}: {(s or seen[-1])["said"]}')
        if not s:
            self.shot('window-not-ready')
            raise HarnessError(f'{ID}: the window is not ready in 40 s: {seen[-1]["said"]}')
        time.sleep(1)
        return s

    def drag(self, dx_from, dx_to, y):
        a, b = self.ctx.mapper.physical(dx_from, y), self.ctx.mapper.physical(dx_to, y)
        self.ctx.dev.shell(f'input swipe {round(a[0])} {round(a[1])} {round(b[0])} {round(b[1])} 1200')
        time.sleep(1.5)

    def slide(self, want: int) -> dict:
        """the slider's handle drawn from the zero to about `want` sat (below 0: Lightning → on-chain): a first drag tells what
        a step is worth, the second one goes there; the rows as they stand then, Ok on. A fee event has them computed anew at any
        moment, and for a part of a second «Mining fee» is hidden and Ok off: the look taken is a good one that says what the good one
        a second before it said"""
        def at():
            s, h = slider(window(self.ctx.tree()))
            if h is None:
                raise HarnessError(f'{ID}: no slider with a handle in the window')
            return s, h
        s, h = at()
        zero, y = center(h)
        self.drag(zero, zero + (30 if want > 0 else -30), y)
        _, h = at()
        one = center(h)[0]
        first = self.look()['figures'].get('You send')
        if not first or abs(one - zero) < 1:
            self.shot('slider-stays')
            raise HarnessError(f'{ID}: the slider did not move by a drag of 30 px: handle {zero} → {one}, «You send» {first}')
        self.drag(one, zero + abs(want) * (one - zero) / first, y)
        good = [None]                           # the figures of each look, None of one that is not good

        def stand(s):
            good.append(s['figures'] if s['ok'] == [True] and s['figures'].get('Mining fee') else None)
            return good[-1] is not None and good[-1] == good[-2]
        got = self.until(stand, 20, step=1)
        if not got:
            self.shot('ok-off')
            raise HarnessError(f'{ID}: after the slider moved no rows stood for a second with Ok on: {short(self.look())}')
        self.tell(f'the slider {zero:.0f} → {one:.0f} ({first} sat) → {center(at()[1])[0]:.0f}: {got["figures"]}')
        return got

    def start(self):
        """Ok, once it is on (a fee event has it off for a part of a second, slide), then «Yes» of the question. The event may fall on the
        press itself: when no question came and the window's Ok is on, it is pressed once more, told in the story and counted in the
        verdict's measurements. So an app that loses the first press of Ok is noted, not red"""
        def asked(its):
            return CONFIRM in daily.shown(its) or None

        def decides(its):
            """one look for both: the question after all, or the window's own Ok, on"""
            sub = window(its)
            return asked(its) or next((sub[i] for i, on in daily.buttons(sub, 'Ok') if on), None)
        self.ctx.measure.setdefault(PRESSED_AGAIN, 0)
        t0 = time.time()
        while True:
            ok, on = daily.still_button(self.ctx, 'Ok')
            if on:
                break
            if time.time() - t0 > 20:
                raise HarnessError(f'{ID}: Ok is off for 20 s')
        self.ctx.tap_item(ok)
        got = self.ctx.wait_for(asked, 15, step=0.3) or self.ctx.wait_for(decides, 20, step=0.3)
        if got and got is not True:
            self.ctx.measure[PRESSED_AGAIN] += 1
            self.tell('the first press of Ok brought no question; pressed again')
            self.ctx.tap_item(got)
            got = self.ctx.wait_for(asked, 15, step=0.3)
        if not got:
            raise HarnessError(f'{ID}: no «{CONFIRM}» after Ok')
        yes, _ = daily.still_button(self.ctx, 'Yes')
        self.ctx.tap_item(yes)
        self.tell('Ok, Yes')

    def back(self, how: str):
        """Android's Back: the key, or the gesture from the left edge"""
        if how == 'key':
            self.ctx.dev.keyevent('4')
        else:
            self.ctx.dev.shell('input swipe 2 1300 620 1310 120')
        time.sleep(2)

    def close_with(self, how: str) -> bool:
        self.back(how)
        s = self.until(lambda s: not s['open'], 8)
        self.tell(f'Back ({how}): the window {"closed" if s else "STAYS"}')
        return bool(s) and not s['quit']

    def leave_success(self):
        """Ok of the message «Success!»: it closes, and the window with it"""
        time.sleep(1)
        places.tap_button(self.ctx, 'Ok')       # (the window's own Ok, under it, is off)
        return bool(self.until(lambda s: not s['open'] and not s['popup'], 10))

    # --- the money ---
    def money(self) -> dict:
        """B's side of the channel, settled, and W1's coins as bitcoind holds them"""
        return {'b': self.ctx.stand.b.balance_sat(), 'w1': coins()}

    def home(self) -> dict:
        places.nav(self.ctx, 'Wallet')
        got = {'ln': daily.still(self.ctx, daily.lightning), 'chain': daily.still(self.ctx, daily.onchain)}
        self.tell(f'Home: {got}')
        return got

    def arrived(self, cid, before, home, send, receive, fee, raw, blocks=6):
        """a swap the network took: blocks, then the money: B's side less by «You receive», W1's coins less by «You send» and the
        «Mining fee», Home's two balances so too"""
        for _ in range(blocks):
            safety.mine(1)
            t0 = time.time()
            while time.time() - t0 < 12 and self.ctx.stand.b.channel()['local_balance'] != before['b'] - receive:
                time.sleep(1)
            if self.ctx.stand.b.channel()['local_balance'] == before['b'] - receive:
                break
        after = self.money()
        want = {'ln': home['ln'] + receive, 'chain': home['chain'] - send - fee}
        places.nav(self.ctx, 'Wallet')
        now = {'ln': daily.wait_value(self.ctx, daily.lightning, want['ln']),
               'chain': daily.wait_value(self.ctx, daily.onchain, want['chain'])}
        self.check(cid, judge_arrived(before, after, home, now, send, receive, fee), self.shot(cid.split('.')[1]),
                   f'B −{before["b"] - after["b"]}, W1\'s coins −{before["w1"] - after["w1"]}, Home {home} → {now}; {txid(raw)}')


def coins() -> int:
    return sum(btc_to_sat(u['amount']) for u in rpc('listunspent', 0, wallet='w1watch'))


def txid(raw: str) -> str:
    return rpc('decoderawtransaction', raw)['txid']


def pays(raw: str) -> list:
    return [btc_to_sat(o['value']) for o in rpc('decoderawtransaction', raw)['vout']]


def known(tx: str) -> bool:
    """bitcoind has the transaction, in its mempool or in a block"""
    try:
        rpc('getrawtransaction', tx, True)
        return True
    except RpcError:
        return False


def own_config(ctx):
    """the app's server is the relay, its swap provider is B (before the first unlock: the app reads them at its start)"""
    for rel in (f'{DATA_DIR}/config', f'{DATA_DIR}/regtest/config'):
        c = json.loads(ctx.dev.get(rel))
        c.update({'server': f'10.0.2.2:{RELAY_PORT}:t', 'swapserver_url': f'http://10.0.2.2:{SWAP_PORT}'})
        ctx.dev.put(rel, json.dumps(c).encode())
        ctx.dev.runas(f'chmod 600 {rel}')


# --- the judges: what was wrong, [] when nothing ---------------------------------------------------------------------------
def judge_rows(f: dict, terms: dict) -> list:
    """the four rows after the slider moved, by the provider's terms"""
    want = {'You receive': expected_receive(f['You send'], terms) if f['You send'] else None, 'Server fee': terms['mining']}
    bad = [f'«{k}» says {f[k]}, expected {v} by the provider\'s terms {terms}' for k, v in want.items() if f[k] != v]
    return bad + ([] if f['You send'] and f['Mining fee'] else [f'a row is empty: {f}'])


def judge_arrived(before: dict, after: dict, home: dict, now: dict, send: int, receive: int, fee: int) -> list:
    bad = []
    if before['b'] - after['b'] != receive:
        bad.append(f'B\'s side of the channel {before["b"]} → {after["b"]}: {before["b"] - after["b"]} came, «You receive» said {receive}')
    if before['w1'] - after['w1'] != send + fee:
        bad.append(f'W1\'s coins {before["w1"]} → {after["w1"]}, expected less by {send} + {fee}')
    want = {'ln': home['ln'] + receive, 'chain': home['chain'] - send - fee}
    if now != want:
        bad.append(f'Home {home} → {now}, expected {want}')
    return bad


def judge_taken(shown: bool, new: list, pool: list, tx, send: int, first=None) -> list:
    """`new`: the broadcasts since Ok or since the refusal was lifted; `tx`: {'txid', 'pays'} of the last one, by bitcoind;
    `first`: the bytes that were refused before"""
    bad = [] if shown else [f'no «{SUCCESS}» in 60 s']
    ok = [e for e in new if not e['refused']]
    if len(ok) != 1:
        bad.append(f'{len(ok)} broadcasts went through, expected 1')
    if tx is None:
        return bad
    if ok and ok[-1]['answer'] != tx['txid']:
        bad.append(f'electrumx answered {ok[-1]["answer"]!r}')
    if pool != [tx['txid']]:
        bad.append(f'the mempool holds {pool}, expected {[tx["txid"]]}')
    if tx['pays'].count(send) != 1:
        bad.append(f'the transaction pays {tx["pays"]}, «You send» was {send}')
    if first and (ok or new)[-1]['raw'] != first:
        bad.append('another transaction than the one that was refused')
    return bad


def judge_refused(last: dict, seen: list, new: list, pool: list) -> list:
    bad = []
    if not last['refused']:
        bad.append(f'the note is not there: {last["said"][:3]}')
    if any(x['success'] for x in seen + [last]):
        bad.append(f'«{SUCCESS}» on the screen while the network has nothing')
    if last['beyond']:
        bad.append(f'past the edge of the screen: {last["beyond"][:4]}')
    if (last['cancel'], last['ok'], last['x']) != (True, [], False):
        bad.append(f'the buttons: {short(last)}, expected Cancel alone')
    if not new or not all(e['refused'] for e in new):
        bad.append(f'{len(new)} broadcasts, refused {[e["refused"] for e in new]}')
    if pool:
        bad.append(f'the mempool holds {pool}')
    return bad


def judge_held(looks: list) -> list:
    """looks: [(how Back was pressed, the look after it)]"""
    bad = [] if looks else ['Back was not pressed: nothing was looked at']
    for how, s in looks:
        if not s['open']:
            bad.append(f'after Back ({how}) the window is gone, its swap unsent: {short(s)}')
        elif not (s['refused'] and s['cancel']) or s['x'] or s['quit']:
            bad.append(f'after Back ({how}): {short(s)}, «{away.CLOSE_APP}» {s["quit"]}')
    return bad


def judge_block_refused(again: list, raw: str, seen: list, in_bitcoind: bool) -> list:
    """a block came, the network refuses still: the same bytes once more, the window as it was"""
    bad, got = [], [(e['refused'], e['raw'] == raw) for e in again]
    if got != [(True, True)]:
        bad.append(f'after a block under the refusal: {got}, expected the same transaction once, refused')
    if not seen[-1]['refused'] or any(x['success'] for x in seen):
        bad.append(f'after the second refusal: {short(seen[-1])}')
    return bad + (['bitcoind has the refused transaction'] if in_bitcoind else [])


def judge_cancelled(last: dict, seen: list, pool: list) -> list:
    bad = [] if last['ended'] else [f'the window does not say how it ended: {last["said"][:3]}']
    if any(x['success'] for x in seen + [last]):
        bad.append(f'«{SUCCESS}» on the screen')
    if last['refused'] or last['cancel'] or True in last['ok'] or not last['x']:
        bad.append(f'the buttons after Cancel: {short(last)}, expected the X, Ok off')
    if last['beyond']:
        bad.append(f'past the edge of the screen: {last["beyond"][:4]}')
    return bad + ([f'the mempool holds {pool}'] if pool else [])


def judge_silent(sent: int, in_bitcoind: bool, closed: bool, home: dict, now: dict, w1: tuple, pids: tuple) -> list:
    """`sent`: broadcasts since Cancel; `w1`, `pids`: before and now"""
    bad = [] if closed else ['Back does not close the window after Cancel']
    if sent:
        bad.append(f'{sent} broadcasts after Cancel')
    if in_bitcoind:
        bad.append('bitcoind has the cancelled swap\'s transaction')
    if now != home or w1[0] != w1[1]:
        bad.append(f'Home {home} → {now}, W1\'s coins {w1[0]} → {w1[1]}, expected the same')
    return bad + ([] if pids[0] == pids[1] else [f'the process {pids[0]} → {pids[1]}'])


def judge_returned(held: int, c: dict, b_before: int, sent: int, in_bitcoind: bool, home: dict, now: dict) -> list:
    bad = [] if held else ['the provider\'s payment was not held after Cancel']
    if (c['state'], c['local_balance'], c['local_unsettled_sent']) != ('OPEN', b_before, 0):
        bad.append(f'after the locktime B\'s channel: {c["state"]}, its side {c["local_balance"]}, on its way {c["local_unsettled_sent"]}; '
                   f'expected OPEN, {b_before}, 0')
    if sent or in_bitcoind:
        bad.append(f'{sent} broadcasts after Cancel, the transaction known to bitcoind: {in_bitcoind}')
    return bad + ([] if now == home else [f'Home {home} → {now}, expected the same'])


def judge_reverse(before: dict, after: dict, f: dict, paid, home: dict, now: dict) -> list:
    """`paid`: the claim's own fee as bitcoind reads it, None when there was not one claim. «Mining fee» is an estimate of it (150 vB):
    what the claim does not spend of it is the person's, what it spends above it is not taken from «You receive»"""
    bad, got = [], after['w1'] - before['w1']
    if after['b'] - before['b'] != f['You send']:
        bad.append(f'B\'s side of the channel {before["b"]} → {after["b"]}, expected more by {f["You send"]} («You send»)')
    if paid is None or got != f['You receive'] + f['Mining fee'] - paid or got < f['You receive']:
        bad.append(f'W1\'s coins grew by {got}, «You receive» was {f["You receive"]}, the claim paid {paid} of the {f["Mining fee"]}')
    want = {'ln': home['ln'] - f['You send'], 'chain': home['chain'] + got}
    return bad + ([] if now == want else [f'Home {home} → {now}, expected {want}'])


# --- the steps -----------------------------------------------------------------------------------------------------------
def step_window(r: Run):
    s = r.open()
    r.shot('1-window')
    bad = []
    if s['refused'] or s['ended'] or s['success'] or not s['x']:
        bad.append(f'a new window: {short(s)}')
    got = r.slide(FORWARD_SAT)
    ev = r.shot('1-slider')
    terms, f = provider(), got['figures']
    bad += judge_rows(f, terms)
    percent = f'+ {float(terms["percent"]):.2f}%'
    if percent not in rows(window(r.ctx.tree())).get('Server fee', []):
        bad.append(f'«Server fee» does not say «{percent}»')
    if got['beyond'] or s['beyond']:
        bad.append(f'past the edge of the screen: {(got["beyond"] or s["beyond"])[:4]}')
    r.check('s41.window', bad, ev, f'{f}, {percent}')
    bad = [] if r.close_with('key') else ['the key Back did not close the ready window']
    r.open()
    if not r.close_with('gesture'):
        bad.append('the gesture Back did not close the ready window')
        if r.look()['open']:
            r.close_with('key')
    r.check('s41.back', bad)


def begin(r: Run, want: int):
    """the provider's claim of the swap before mined, so that the mempool is empty; Home and the money read, the window opened, the
    slider set, Ok and Yes: (money, home, rows, broadcasts before)"""
    safety.quiet_mempool()
    home, before = r.home(), r.money()
    r.open()
    f = r.slide(want)['figures']
    n = len(r.relay.sent)
    r.start()
    return before, home, f, n


def taken(r: Run, cid: str, n: int, f: dict, name: str, first: str = None, bad: list = ()):
    """«Success!» awaited; the last broadcast is in the mempool and pays «You send»; `first` — it is this very transaction; `bad` —
    what was wrong on the way here; then Ok of «Success!» closes the window"""
    s = r.until(lambda s: s['popup'], 60)
    ev = r.shot(name)
    new, pool = r.relay.sent[n:], rpc('getrawmempool')
    raw = ([e for e in new if not e['refused']] or new or [{'raw': None}])[-1]['raw']
    bad = list(bad) + judge_taken(bool(s), new, pool, {'txid': txid(raw), 'pays': pays(raw)} if raw else None, f['You send'], first)
    if s and not r.leave_success():
        bad.append('the window did not close with Ok of «Success!»')
    r.check(cid, bad, ev, f'the mempool: {raw and txid(raw)}, it pays {f["You send"]}')
    return raw


def step_taken(r: Run):
    before, home, f, n = begin(r, FORWARD_SAT)
    raw = taken(r, 's41.sent', n, f, '2-success')
    r.arrived('s41.arrived', before, home, f['You send'], f['You receive'], f['Mining fee'], raw)


def refused(r: Run, cid: str, n: int, name: str, seen: list) -> str:
    """the note awaited; no «Success!», nothing in the mempool: the refused bytes"""
    r.until(lambda s: s['refused'] or s['popup'] or s['ended'], 60, seen)
    time.sleep(1)
    last = r.look('refused')
    seen.append(last)
    ev = r.shot(name)
    new, pool = r.relay.sent[n:], rpc('getrawmempool')
    r.check(cid, judge_refused(last, seen, new, pool), ev, f'{len(new)} broadcast refused, the note is there, the mempool is empty')
    if not new:
        raise HarnessError(f'{ID}: the app sent nothing: there is nothing to refuse')
    return new[0]['raw']


def away_and_back(r: Run, raw: str):
    """the app left with Home while the window retries, a block under the refusal, the app opened again: what was seen, no verdict"""
    m = len(r.relay.sent)
    r.ctx.dev.keyevent('3')
    time.sleep(30)
    safety.mine(1)
    time.sleep(15)
    sent, notes = r.relay.sent[m:], [n['text'] for n in away.shade(r.ctx) if n['id'] == away.HOLD_ID]
    state = away.process(r.ctx)
    away.come_back(r.ctx)
    s = r.until(lambda s: s['open'], 20) or r.look()
    r.checks.append(Check('s41.away', s['refused'], f'45 s away, a block after 30: {len(sent)} broadcast, the bytes unchanged: '
                          f'{all(e["raw"] == raw for e in sent)}; notification {notes}, process {state}; returned: {short(s)}',
                          diagnostic=True))
    r.tell(r.checks[-1].message)
    r.shot('3-back-from-home')


def step_refused(r: Run):
    r.relay.refusing = True
    before, home, f, n = begin(r, FORWARD_SAT)
    seen = []
    raw = refused(r, 's41.refused', n, '3-refused', seen)
    looks = []
    for how in ('key', 'gesture', 'key'):
        r.back(how)
        looks.append((how, r.look(f'after Back ({how})')))
        if not looks[-1][1]['open']:
            break                               # the next Back would be the page's under it
    seen += [s for _, s in looks]
    r.check('s41.held_open', judge_held(looks), r.shot('3-after-back'), 'Back by the key, by the gesture: unchanged; no X')
    m = len(r.relay.sent)
    safety.mine(1)
    t0 = time.time()
    while len(r.relay.sent) == m and time.time() - t0 < 45:
        seen.append(r.look())
    time.sleep(2)
    seen.append(r.look('a block under the refusal'))
    bad = judge_block_refused(r.relay.sent[m:], raw, seen, bool(rpc('getrawmempool')) or known(txid(raw)))
    away_and_back(r, raw)
    k = len(r.relay.sent)
    r.relay.refusing = False
    time.sleep(5)
    r.tell(f'the refusal is lifted; sent before the next block: {len(r.relay.sent) - k}')
    safety.mine(1)
    got = taken(r, 's41.again', k, f, '3-success', raw, bad)
    r.arrived('s41.arrived2', before, home, f['You send'], f['You receive'], f['Mining fee'], got or raw)


def step_cancelled(r: Run):
    ctx, b = r.ctx, r.ctx.stand.b
    r.relay.refusing = True
    pid = ctx.dev.pid()
    before, home, f, n = begin(r, FORWARD_SAT)
    top = rpc('getblockcount')
    seen = []
    raw = refused(r, 's41.refused2', n, '4-refused', seen)
    cancel, _ = daily.still_button(ctx, 'Cancel')
    ctx.tap_item(cancel)
    r.tell('Cancel')
    r.until(lambda s: s['ended'] or s['popup'], 25, seen)
    time.sleep(1)
    last = r.look('cancelled')
    ev = r.shot('4-cancelled')
    r.check('s41.cancelled', judge_cancelled(last, seen, rpc('getrawmempool')), ev, 'the window says how it ended, the mempool is empty')
    # the network takes transactions again, blocks come, first with the window open, then closed: nothing is sent
    r.relay.refusing = False
    m = len(r.relay.sent)
    safety.mine(1)
    time.sleep(10)
    closed = r.close_with('gesture') or r.close_with('key')
    safety.mine(1)
    time.sleep(10)
    now = r.home()
    bad = judge_silent(len(r.relay.sent) - m, bool(rpc('getrawmempool')) or known(txid(raw)), closed, home, now,
                       (before['w1'], coins()), (pid, ctx.dev.pid()))
    r.check('s41.silent', bad, r.shot('4-home'), 'two blocks later nothing is sent; the window is closed; Home as before')
    # the provider's payment is held until the swap's locktime, then it goes back
    held = b.channel()
    left = top + LOCKTIME_BLOCKS + 2 - rpc('getblockcount')
    r.tell(f'B has {held["local_unsettled_sent"]} sat on its way (held); {left} blocks to the locktime')
    to_the_locktime(b, left)
    c, now = b.channel(), r.home()
    bad = judge_returned(held['local_unsettled_sent'], c, before['b'], len(r.relay.sent) - m, known(txid(raw)), home, now)
    r.check('s41.returned', bad, None, f'held {held["local_unsettled_sent"]} sat until the locktime, then back at B; the channel is open')


def to_the_locktime(b, left: int):
    """`left` blocks, in tens: the app and B follow them; then up to 60 s for a payment held until then to go back"""
    while left > 0:
        safety.mine(min(10, left))
        left -= 10
        time.sleep(4)
    t0 = time.time()
    while b.channel()['local_unsettled_sent'] and time.time() - t0 < 60:
        time.sleep(2)


def clear_away(r: Run):
    """after a run that ended at the red of its fault: a swap may hang, the provider's payment held. The network takes everything; two
    blocks for a swap that did get through, else the locktime: B's channel is at rest for the next run, or a harness error"""
    b = r.ctx.stand.b
    r.relay.refusing = False
    for _ in range(2):
        safety.mine(1)
        time.sleep(8)
    hangs = b.channel()['local_unsettled_sent']
    if hangs:
        to_the_locktime(b, LOCKTIME_BLOCKS + 2)
    c = b.settled()
    safety.quiet_mempool()
    r.tell(f'cleared away: {hangs} sat of B\'s were on their way; now {c["state"]}, its side {c["local_balance"]}')


def step_reverse(r: Run):
    before, home, f, n = begin(r, -REVERSE_SAT)
    s = r.until(lambda s: s['popup'], 90)
    ev = r.shot('5-success')
    bad = [] if s else [f'no «{SUCCESS}» in 90 s: {r.look()["said"][:3]}']
    r.back('key')
    s1 = r.look('Back over «Success!»')
    if s1['popup']:
        bad.append('Back does not close «Success!»')
    if s1['open'] and not r.close_with('key'):
        bad.append('Back does not close the window after «Success!»')
    for _ in range(4):
        safety.mine(1)
        time.sleep(8)
        if coins() > before['w1'] and not rpc('getrawmempool'):
            break
    after = r.money()
    got = after['w1'] - before['w1']
    claims = {txid(e['raw']) for e in r.relay.sent[n:]}
    paid = tx_fee_sat(claims.pop()) if len(claims) == 1 else None      # the claim's own fee, as bitcoind reads it
    want = {'ln': home['ln'] - f['You send'], 'chain': home['chain'] + got}
    places.nav(r.ctx, 'Wallet')
    now = {'ln': daily.wait_value(r.ctx, daily.lightning, want['ln']), 'chain': daily.wait_value(r.ctx, daily.onchain, want['chain'])}
    bad += judge_reverse(before, after, f, paid, home, now)
    r.check('s41.reverse', bad, ev, f'{f}, the claim paid {paid}; B +{after["b"] - before["b"]}, W1\'s coins +{got}, Home {home} → {now}')


def judge_log(r: Run, lines: list):
    refusals = sum(e['refused'] for e in r.relay.sent)
    told = [x for x in lines if LOG_LINE in x]
    qml = [x for x in lines if '.qml:' in x and ' | D | ' not in x and ' | DEBUG | ' not in x]
    bad = [] if len(told) == refusals else [f'{len(told)} lines of a refused broadcast in the app\'s log, {refusals} refusals']
    if r.relay.strange:
        bad.append(f'a broadcast of another kind: {r.relay.strange[:2]}')
    r.check('s41.log', bad, None, f'{refusals} refusals, as many lines of them')
    tab = [x for x in qml if '/ChannelsTab.qml:' in x]      # the tab under the window: its binding loops are older than S41
    rest = [x for x in qml if x not in tab]
    r.check('s41.qml', [f'{len(rest)} QML lines above debug: {rest[:3]}'] if rest else [], None, 'no QML line above debug but the tab\'s')
    r.checks.append(Check('s41.qml_tab', not tab, f'{len(tab)} lines of ChannelsTab.qml: {sorted({x.split("| ")[-1][-90:] for x in tab})[:4]}',
                          diagnostic=True))


RELAYS = []                 # the session's relay: the app is its client from the first run to the last, between two runs too


def run(ctx):
    if not RELAYS:
        if ctx.unlocked:
            raise HarnessError(f'{ID} stands alone in its session: the app runs with another server already')
        RELAYS.append(Relay(SERVER_PORT, RELAY_PORT))
        own_config(ctx)
    relay = RELAYS[0]
    relay.refusing, relay.sent, relay.strange, relay.runs = False, [], [], relay.runs + 1
    ctx.options['allowlist_append'] = LOG_LINE         # s41.log counts them: one for each refusal, no more
    overlaid = ctx.options.get('overlaid', [])
    safety.fund_b(ctx.stand, B_COINS_SAT)
    r = Run(ctx, relay, until=FAULTS[overlaid[0]] if overlaid else None, n=relay.runs)
    r.tell(f'run {relay.runs}, {overlaid or "no fault"}; the provider: {provider()}')
    mode = ctx.dev.shell('settings get secure navigation_mode', check=False).strip()
    if mode != '2':                                     # Back by the gesture as well as by the key
        ctx.dev.shell('cmd overlay enable-exclusive --category com.android.internal.systemui.navbar.gestural', check=False)
        time.sleep(5)
    r.tell(f'navigation mode {mode} → {ctx.dev.shell("settings get secure navigation_mode", check=False).strip()} (2: gestures)')
    sizes = ctx.dev.app_log_sizes()
    try:
        ctx.boot(py_targets=[ctx.faults[f]['target'] for f in overlaid if ctx.faults[f]['layer'] == 'py'])
        ctx.ln_gate()
        try:
            for step in (step_window, step_taken, step_refused, step_cancelled, step_reverse):
                r.tell(f'--- {step.__name__}')
                step(r)
            away.back_home(ctx)
            judge_log(r, ctx.dev.app_log_since(sizes))
        except Enough as e:
            r.tell(f'{e} is red: the fault of this run is seen, the rest is not run')
            clear_away(r)
    except Exception as e:
        e.checks = r.checks                 # first, and whatever failed: what was judged stays in the verdict (runner.run_scenario)
        r.tell(f'ERROR {type(e).__name__}: {e}')
        try:
            r.shot('error')
        except Exception as x:
            r.tell(f'no picture of it: {type(x).__name__}: {x}')
        raise
    finally:
        relay.refusing = False
        try:                                # what is kept for a reader: never in the place of the scenario's own error
            ctx.write_text(f'{r.tag}-broadcasts.json', json.dumps([{**e, 'txid': txid(e['raw']), 't': round(e['t'] - r.t0, 1)}
                                                                   for e in relay.sent], indent=1))
            ctx.write_text(f'{r.tag}-app.log', '\n'.join(ctx.dev.app_log_since(sizes)))
        except Exception as e:
            r.tell(f'not kept: {type(e).__name__}: {e}')
    return r.checks
