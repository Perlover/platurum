"""What S30–S33 share (BR-732, track emu-close): a peer made silent and brought back, the close window of a channel, the
older wallet file put back, and bitcoind's reads of a closing with their judges.

Oracles: bitcoind (the spender of the channel's funding, its outputs, its inputs), the watch-only wallet `w1watch`, the Ci
peers (their own next commitment by `get_channel_ctx`, their balances) and the pinned decoder (the txid of the wallet's own
commitment in the place file's state record) — never a figure or a word of the app.

A peer is silent while its WALLET is closed (`close_wallet`): its daemon lives, its Lightning port refuses, no channel of it
acts; `load_wallet` brings the same channels back. `Peer.stop` (S23) has no way back.
"""
import re
import time

from . import away, places, restore, safety
from .device import DATA_DIR, HarnessError, find, subtree
from .peer import _port_open
from .runner import WALLET
from .stand import btc_to_sat, rpc, tx_fee_sat

COOP, REQUEST, LOCAL = 'Cooperative close', 'Request Force-close', 'Local Force-close'     # CloseChannelDialog's rows
CLOSE = 'Close channel'                                 # the page's button and the window's
WINDOW = 'Choose closing method'                        # the window's section header
SAVE_FIRST = 'Save channel backup and force close'      # the share window before a local force-close
QUESTION = 'Close Lightning channel?'                   # the confirmation (auth_protect, payment authentication off)
ANCHOR_SAT = 330


# --- the peer ---------------------------------------------------------------------------------------------------------
def silence(peer, port: int, bound=30.0) -> float:
    """the peer's wallet closed; its silence PROVED: the Lightning port refuses within `bound` s, its RPC still answers
    (a daemon that died has no way back). Returns the seconds"""
    t0 = time.time()
    if peer.call('close_wallet') is not True:
        raise HarnessError('the peer had no wallet to close')
    while _port_open(port):
        if time.time() - t0 > bound:
            raise HarnessError(f'the peer\'s Lightning port {port} still answers {bound:.0f} s after its `close_wallet`')
        time.sleep(0.5)
    peer.call('getinfo')
    return round(time.time() - t0, 1)


def wake(peer, port: int, bound=60.0) -> float:
    """the peer's wallet loaded again: its Lightning port answers and it lists its channel (never a lower ctn: Peer.channel)"""
    t0 = time.time()
    peer.call('load_wallet')
    while not _port_open(port):
        if time.time() - t0 > bound:
            raise HarnessError(f'the peer\'s Lightning port {port} still refuses {bound:.0f} s after its `load_wallet`')
        time.sleep(0.5)
    peer.channel()
    return round(time.time() - t0, 1)


def closes_alone(ctx, peer, port: int, point: str) -> dict:
    """a silent node closes the channel at `point` by itself and is silent again: its wallet loaded, its force-close, its
    wallet closed. The app must not run meanwhile (else a harness error): a node that speaks with a wallet that is behind
    proves it (channel_reestablish), and what S31 looks at is a close without that proof. Returns closing() of the funding"""
    if ctx.dev.pids():
        raise HarnessError('the app runs while the node is to close the channel unseen')
    wake(peer, port)
    peer.call('close_channel', channel_point=point, force=True)
    c = wait_closing(point, 30.0)
    silence(peer, port)
    if c is None:
        raise HarnessError('the node did not close the channel by itself')
    return c


def commitment(peer, point: str) -> str:
    """the txid of the peer's own latest commitment of the channel at `point` (what it publishes when it closes)"""
    return own_ctx(peer, point)['txid']


def commitment_fee(peer, e) -> int:
    """the network fee that commitment pays: the channel's capacity less its outputs, the anchors counted as outputs"""
    return e['capacity'] - sum(btc_to_sat(o['value']) for o in own_ctx(peer, e['channel_point'])['vout'])


def own_ctx(peer, point: str) -> dict:
    return rpc('decoderawtransaction', peer.call('get_channel_ctx', channel_point=point, iknowwhatimdoing=True))


# --- the app's channel page and close window -----------------------------------------------------------------------------
def open_channel(ctx, e):
    """Home → Channels → the row of Ci (its text is Ci's node id) → the page, checked by its funding outpoint"""
    places.nav(ctx, 'Channels')
    # the list makes only the rows near the window (measured: C2's, the sixth, was in no tree before a scroll), so it is
    # scrolled to the row, never waited for
    its, i = places.visible(ctx, index_of=lambda its: find(its, text=e['node']))
    ctx.tap_item(its[i])
    if not ctx.wait_for(lambda its: find(its, text=e['channel_point']) or None, 20):
        raise HarnessError(f'the channel page does not show the funding outpoint {e["channel_point"]}')


def open_close_window(ctx, e):
    open_channel(ctx, e)
    places.tap_button(ctx, CLOSE)
    if not ctx.wait_for(lambda its: find(its, text=WINDOW) or None, 20):
        raise HarnessError(f'no «{WINDOW}» after «{CLOSE}»')
    time.sleep(1)


def method(its, label):
    """the index of the close window's row `label`, or None"""
    idx = [i for i in find(its, text=label) if its[i].get('class', '').startswith('M3RadioRow')]
    return idx[-1] if idx else None


def methods(its) -> dict:
    """{label: (enabled, checked)} of the close window's three ways"""
    out = {}
    for label in (COOP, REQUEST, LOCAL):
        i = method(its, label)
        if i is not None:
            out[label] = (its[i].get('enabled'), its[i].get('checked'))
    return out


def press_method(ctx, label, tries=8):
    """a finger on the row `label` — enabled or not — once its centre lies inside the window's scrolled area"""
    for _ in range(tries):
        its = ctx.tree()
        i = method(its, label)
        if i is None:
            raise HarnessError(f'the close window has no row «{label}»')
        y = its[i]['rect'][1] + its[i]['rect'][3] / 2
        vp = restore.viewport(its, i)
        if vp is None or vp[1] < y < vp[1] + vp[3] - 8:
            ctx.tap_item(its[i])
            time.sleep(1)
            return
        ctx.dev.shell('input swipe 540 1500 540 900 400' if y >= vp[1] + vp[3] - 8 else 'input swipe 540 900 540 1500 400')
        time.sleep(1.2)
    raise HarnessError(f'the row «{label}» never came into the close window')


def answer_yes(ctx):
    if not ctx.wait_for(lambda its: find(its, text=QUESTION) or None, 20):
        raise HarnessError(f'no «{QUESTION}»')
    time.sleep(1)
    places.tap_button(ctx, 'Yes')


def message(ctx, starts: str, timeout=60):
    """the text of the window that starts with `starts`, or None"""
    def got(its):
        return [it['text'] for it in its if (it.get('text') or '').startswith(starts)] or None
    v = ctx.wait_for(got, timeout)
    return v[0] if v else None


# --- the older wallet file --------------------------------------------------------------------------------------------
WALLET_FILE = f'{DATA_DIR}/regtest/wallets/{WALLET}'
OLD_FILE = 'cache/pemu-w1-old'


def keep_wallet_file(ctx) -> str:
    """the app stopped, its wallet file copied aside; returns the copy's sha256"""
    ctx.dev.stop_all()
    ctx.dev.runas(f'cp {WALLET_FILE} {OLD_FILE}')
    return sha(ctx, OLD_FILE)


def put_wallet_file_back(ctx, want: str) -> str:
    """the app stopped, the older file in the wallet's place (the same file, its bytes replaced); returns the sha256 the
    newer one had"""
    ctx.dev.stop_all()
    newer = sha(ctx, WALLET_FILE)
    ctx.dev.runas(f'cat {OLD_FILE} > {WALLET_FILE}')
    if sha(ctx, WALLET_FILE) != want:
        raise HarnessError('the older wallet file is not back in its place')
    return newer


def sha(ctx, rel: str) -> str:
    out = ctx.dev.runas(f'sha256sum {rel}').decode(errors='replace').split()
    if not out or len(out[0]) != 64:
        raise HarnessError(f'no sha256 of {rel} on the device')
    return out[0]


# --- who spoke first (S31: that the node proved nothing) --------------------------------------------------------------------------------
PROVED = 'remote is ahead of us (with proof)'


def reestablish_order(lines: list, scid: str) -> dict:
    """the app's log of the channel `scid` (its short id, as the log names it) after its node came back: 'first' — whose
    channel_reestablish came first ('wallet', 'node', None: neither), 'proved' — the node proved that the wallet is behind"""
    said = [l for l in lines if f'channel_reestablish ({scid}): ' in l]
    first = next(('wallet' if ': sent channel_reestablish' in l else 'node' for l in said
                  if ': sent channel_reestablish' in l or ': received channel_reestablish' in l), None)
    return {'first': first, 'proved': any(PROVED in l for l in said)}


# --- the chain --------------------------------------------------------------------------------------------------------
def closing(point: str) -> dict:
    """the transaction bitcoind holds spending the channel's funding: {'txid', 'outs': [{'n', 'sat', 'type', 'address', 'w1'}],
    'sequence', 'locktime'}; None: unspent"""
    txid = restore.spender(point)
    if txid is None:
        return None
    tx = rpc('getrawtransaction', txid, True)
    fund, n = point.split(':')
    vin = [i for i in tx['vin'] if i.get('txid') == fund and i.get('vout') == int(n)]
    outs = []
    for o in tx['vout']:
        a = o['scriptPubKey'].get('address')
        outs.append({'n': o['n'], 'sat': btc_to_sat(o['value']), 'type': o['scriptPubKey'].get('type'), 'address': a,
                     'w1': bool(a) and bool(rpc('getaddressinfo', a, wallet='w1watch')['ismine'])})
    return {'txid': txid, 'outs': outs, 'sequence': vin[0]['sequence'], 'locktime': tx['locktime']}


def wait_closing(point: str, bound: float):
    t0 = time.time()
    while True:
        c = closing(point)
        if c is not None or time.time() - t0 > bound:
            return c
        time.sleep(1)


def paid_part(c: dict, peer_sat: int):
    """the wallet's own output of a commitment (either side's): the anchors and the peer's balance out, exactly one left:
    'txid:n', or None"""
    n = safety.commitment_to_local([(o['n'], o['sat']) for o in c['outs']], peer_sat)
    return None if n is None else f'{c["txid"]}:{n}'


def wait_swept(outpoint: str, bound: float) -> dict:
    """the sweep of `outpoint` awaited in the mempool, one block, then bitcoind's read of it (restore.sweep_read) with 'fee',
    the network fee it pays (None: unswept)"""
    t0 = time.time()
    while restore.spender(outpoint) is None and time.time() - t0 < bound:
        time.sleep(2)
    restore.mine(1)
    s = restore.sweep_read(outpoint)
    return {**s, 'fee': tx_fee_sat(s['spender']['txid']) if s['spender'] else None}


# --- the judges (pure: the cells of tests/test_android_emulator_closing.py show each red on its own) ---------------------
KEYHASH = 'witness_v0_keyhash'


def judge_cooperative(read: dict):
    """S30's named check `s30.chain.close`. read: 'closing' — closing() of the channel's funding, after a block;
    'capacity', 'peer_sat', 'w1_sat' — the channel's capacity and the two balances the PEER held settled before the close;
    'fee_max' — the fee of the commitment the peer held then: an agreed close costs no more (its transaction is smaller, at the
    same rate); 'confirmed' — the closing transaction is in a block"""
    c = read['closing']
    if c is None:
        return False, 'the funding is unspent: the channel is not closed'
    bad = []
    fee = read['capacity'] - sum(o['sat'] for o in c['outs'])
    if [o['type'] for o in c['outs']] != [KEYHASH, KEYHASH]:
        bad.append(f'the outputs {[(o["sat"], o["type"]) for o in c["outs"]]} are not the two sides\' plain ones '
                   f'(a commitment has anchors and a CSV output)')
    peer = [o['sat'] for o in c['outs'] if not o['w1']]
    w1 = [o['sat'] for o in c['outs'] if o['w1']]
    if peer != [read['peer_sat']]:
        bad.append(f'the peer is paid {peer}, its balance was {read["peer_sat"]}')
    if w1 != [read['w1_sat'] - fee]:
        bad.append(f'W1 (w1watch) is paid {w1}, its balance less the fee is {read["w1_sat"]} - {fee}')
    if not 0 < fee <= read['fee_max']:
        bad.append(f'the fee is {fee} sat, expected 1 to {read["fee_max"]}, the commitment\'s')
    if c['locktime'] != 0:
        bad.append(f'the locktime is {c["locktime"]}, a cooperative close has 0')
    if not read['confirmed']:
        bad.append(f'{c["txid"]} is not in a block')
    return (not bad), '; '.join(bad)


def judge_no_local_close(read: dict):
    """S31's named check `s31.no_local`: a wallet that is behind cannot publish its revoked commitment, and still has the way
    its card advises. read: 'node' — the id of the channel's node; 'card' — the texts of the backup's row on the Channels tab,
    one of them about that node; 'before', 'after' — methods() before and after a finger on «Local Force-close»: that one
    off, «Request Force-close» on; 'closing' — closing() after it and after what it opened was answered (None: unspent);
    'at_end' — the txid of the funding's spender when the run ends, the node back meanwhile and asked to close (None: unspent);
    'revoked' — the txid of the wallet's older commitment (the pinned decoder)"""
    bad = []
    ahead = f'{AHEAD} {read["node"][:16]} '
    if not any(ahead in (t or '') and (t or '').endswith(ASK_NODE) for t in read['card']):
        bad.append(f'no «… {ahead}… {ASK_NODE}» on the Channels tab ({read["card"]})')
    for when in ('before', 'after'):
        got = read[when].get(LOCAL)
        if got != (False, False):
            bad.append(f'«{LOCAL}» {when} the press: (enabled, chosen) {got}, expected it there, off and not chosen')
        if not (read[when].get(REQUEST) or (False,))[0]:
            bad.append(f'«{REQUEST}» {when} the press: (enabled, chosen) {read[when].get(REQUEST)}, expected it on: no way to '
                       f'close is left')
    c = read['closing']
    if c is not None:
        ours = ' — the wallet\'s REVOKED commitment' if c['txid'] == read['revoked'] else ''
        bad.append(f'the funding is spent by {c["txid"]}{ours}')
    else:
        ok, msg = judge_not_lost(read['at_end'], read['revoked'])
        if not ok:
            bad.append(msg)
    return (not bad), '; '.join(bad)


def judge_not_lost(spender, revoked: str):
    """the loss alone, whatever else of the run was read: the funding's spender (its txid, None: unspent) at the end is not the
    wallet's older commitment"""
    if spender != revoked:
        return True, ''
    return False, f'at the end of the run the funding is spent by {spender} — the wallet\'s REVOKED commitment'


# the card's words (the inventory's row behind-no-local-force-close says «this wallet is behind»; the wording is BR-328's
# [card.state_ahead], typed by hand)
AHEAD = 'holds a newer state of the channel with'
ASK_NODE = 'Do not force-close the channel from this phone: ask the node to close it.'


def judge_stale(records: dict, behind: str, ctn: int, others: list):
    """S31's named check `s31.place`: `records` — {channel id: (ctn, kind)} of the place added to the wallet that is behind
    (the pinned decoder); the channel `behind` is `stale` at the wallet's older `ctn`; `others` — the ids of the other channels bitcoind
    holds open — are each `clean` (a channel closed earlier in the session is `final` there: not looked at)"""
    got = records.get(behind)
    unclean = {k[:16]: records.get(k) for k in others if (records.get(k) or (None, None))[1] != 'clean'}
    bad = []
    if got != (ctn, 'stale'):
        bad.append(f'the new place holds {got} of the channel that is behind, expected ({ctn}, stale)')
    if not others or unclean:
        bad.append(f'the other open channels of the new place are not all clean: {unclean or "there is none"}')
    return (not bad), '; '.join(bad)


def judge_closed_by(read: dict, whose: str):
    """the funding is spent by exactly the commitment `whose` side held. read: 'closing', 'want' — its txid"""
    c = read['closing']
    if c is None:
        return False, f'the funding is unspent: {whose} commitment {read["want"]} was not published'
    if c['txid'] != read['want']:
        return False, f'the funding is spent by {c["txid"]}, not by {whose} commitment {read["want"]}'
    return True, ''


def judge_returned(read: dict, whose: str):
    """the channel closed by `whose` commitment and the wallet's part swept to W1, whole but for a network fee that is not above
    the one of the commitment itself (larger, at the same rate). read also 'capacity' — the channel's; 'sweep' — wait_swept
    of the wallet's output, None: there was none to look at"""
    ok, msg = judge_closed_by(read, whose)
    if not ok:
        return ok, msg
    s = read['sweep']
    if s is None:
        return False, f'{whose} commitment has no single output of the wallet'
    ok, msg = safety.judge_penalty(s['spender'], s['outputs_ismine'], s['outpoint'])
    if not ok:
        return ok, 'the wallet\'s part did not come back: ' + msg.replace("Ci's to_local", "the wallet's output")
    part, back, most = came_back(read)
    if part - back > most:
        return False, (f'only {back} sat of the wallet\'s part of {part} came back: the sweep {s["spender"]["txid"]} pays a fee of '
                       f'{s["fee"]}, the commitment itself paid {most}')
    return True, ''


def came_back(read: dict) -> tuple:
    """(the wallet's part of the commitment, what of it came to W1 after the sweep's whole fee, the fee the commitment itself
    paid), in sat, all bitcoind's"""
    outs, n = read['closing']['outs'], int(read['sweep']['outpoint'].split(':')[1])
    part = next(o['sat'] for o in outs if o['n'] == n)
    return part, part - read['sweep']['fee'], read['capacity'] - sum(o['sat'] for o in outs)


def judge_saved_first(read: dict):
    """S32's named check `s32.saved_first`. read: 'window' — the share window «Save channel backup and force close» stood after
    «Close channel»; 'qr' — with its QR code; 'left' — Back closed it; 'question' — the confirmation stood over or instead of it; 'closing' —
    closing() while it stood; 'question_after' — the confirmation came once the window was closed"""
    bad = []
    if not read['window']:
        bad.append(f'no «{SAVE_FIRST}» before the force-close')
    elif not read['qr']:
        bad.append(f'«{SAVE_FIRST}» shows no QR code')
    if read['question']:
        bad.append(f'«{QUESTION}» asked before the backup was offered')
    if read['closing'] is not None:
        bad.append(f'the commitment {read["closing"]["txid"]} is out before the person confirmed')
    if read['window'] and not read['left']:
        bad.append(f'«{SAVE_FIRST}» did not close by Back')
    elif read['window'] and not read['question_after']:
        bad.append(f'no «{QUESTION}» after the window was closed')
    return (not bad), '; '.join(bad)


def judge_requested(read: dict, whose="the live peer's"):
    """S33's named check `s33.closed`: read: 'closing', 'want' — the one live peer's commitment; 'silent' — {label: the
    spender of that channel's funding, None: unspent}; 'windows' — the node of every window «… does not answer» that came (sheet_node; two of one node are
    two), 'nodes' — the silent nodes"""
    bad = []
    ok, msg = judge_closed_by(read, whose)
    if not ok:
        bad.append(msg)
    spent = {k: v for k, v in read['silent'].items() if v}
    if not read['silent'] or spent:
        bad.append(f'a silent node\'s channel is closed: {spent or "no silent channel to look at"}')
    if sorted(read['windows']) != sorted(n[:16] for n in read['nodes']):
        bad.append(f'the windows about a node that does not answer: {sorted(read["windows"])}, expected one of each of '
                   f'{sorted(n[:16] for n in read["nodes"])}')
    return (not bad), '; '.join(bad)


# --- the run's channel ------------------------------------------------------------------------------------------------
GOOD_S = 120


def next_ci(ctx, sid: str):
    """one Ci a run: the first whose funding is unspent and whose daemon answers, its app connection GOOD; returns (its f6
    entry, its Peer, its channel read settled). A wallet an earlier run left closed is loaded first"""
    st = ctx.stand
    e = safety.choose_ci(st.f6, restore.funding_unspent, alive=restore.ci_alive(ctx))
    if e is None:
        raise HarnessError(f'{sid}: no Ф6 channel left with its funding unspent and its node alive (five runs per session)')
    p = st.c[e['i']]
    if not _port_open(e['port']):
        wake(p, e['port'])
    t0 = time.time()
    while p.channel()['peer_state'] != 'GOOD':
        if time.time() - t0 > GOOD_S:
            raise HarnessError(f'{sid}: C{e["i"]} has no live connection with the app after {GOOD_S} s')
        time.sleep(1)
    return e, p, p.settled()


def records(ctx, name: str) -> dict:
    """{channel id: (ctn, kind)} of the place file `name` by the pinned decoder"""
    return {s['id']: (s['ctn'], s['kind']) for s in places.read_backup(ctx, name).get('states') or []}


def wait_record(ctx, name: str, cid: str, want=None, bound=60.0):
    """the file's record of the channel `cid` once it is `want` (None: once there is one), or what it last was"""
    t0 = time.time()
    while True:
        got = records(ctx, name).get(cid)
        if (got is not None and want is None) or (want is not None and got == want) or time.time() - t0 > bound:
            return got
        time.sleep(1)


def fresh_place(ctx, cid: str, ctn: int) -> str:
    """the name of a place file the wallet writes and that holds the channel `cid` clean at `ctn` (the peer's): the one
    there is, else — none, or stopped by an earlier run of S31 — every place removed and a new one made"""
    have = places.place_files(ctx)
    if len(have) == 1 and wait_record(ctx, have[0], cid, (ctn, 'clean'), bound=20.0) == (ctn, 'clean'):
        return have[0]
    if have:
        places.clear(ctx)
    name = new_place(ctx)
    got = wait_record(ctx, name, cid, (ctn, 'clean'))
    if got != (ctn, 'clean'):
        raise HarnessError(f'the new place holds {got} of the channel, its peer is at ctn {ctn}')
    return name


def new_place(ctx) -> str:
    places.open_page(ctx)
    name = places.add_file(ctx, synced=True)
    places.leave_page(ctx)
    return name


def own_commitment(ctx, name: str, cid: str):
    """(the txid of the wallet's own commitment in the file's clean record of `cid`, the channel's CSV of our output)"""
    a = places.read_backup(ctx, name)
    txid = next((s['txid'] for s in a['states'] if s['id'] == cid), None)
    if not txid or cid not in a['delays']:
        raise HarnessError(f'the place file holds no clean record of the channel ({cid[:16]})')
    return txid, int(a['delays'][cid])


def close_message(ctx):
    """the outcome window's «Ok», if one is there, and Home"""
    if places.buttons(ctx.tree(), 'Ok'):
        places.tap_button(ctx, 'Ok')
        time.sleep(1)
    away.back_home(ctx, tries=6)


def mine_blocks(n: int):
    while n > 0:
        restore.mine(min(200, n))
        n -= min(200, n)


# --- the share window before a local force-close (S32; S31 only when a fault opened the way) --------------------------------
def share_window(its) -> bool:
    return any(it.get('title') == SAVE_FIRST or it.get('text') == SAVE_FIRST for it in its)


def save_window(ctx, point: str) -> dict:
    """what stood after «Close channel» with «Local Force-close» chosen, for judge_saved_first; the window left by Back"""
    ctx.wait_for(lambda its: share_window(its) or find(its, text=QUESTION) or None, 20, step=0.5)
    # the QR code is drawn once the window has opened: waited for, not slept for; a question over the window has 2 s to come
    ctx.wait_for(lambda its: find(its, cls='M3QRImage') or not share_window(its) or None, 15, step=0.5)
    time.sleep(2)
    its = ctx.tree()
    read = {'window': share_window(its), 'qr': bool(find(its, cls='M3QRImage')), 'question': bool(find(its, text=QUESTION)),
            'closing': closing(point), 'left': False, 'question_after': False}
    if read['window']:
        read['left'] = leave_save_window(ctx)
        read['question_after'] = bool(read['left'] and ctx.wait_for(lambda its: find(its, text=QUESTION) or None, 10, step=0.5))
    return read


def leave_save_window(ctx) -> bool:
    """Back once closes the share window: whether it is gone"""
    if not ctx.wait_for(lambda its: share_window(its) or None, 10, step=0.5):
        return True
    time.sleep(1)
    ctx.dev.keyevent('4')
    return bool(ctx.wait_for(lambda its: not share_window(its) or None, 10, step=0.5))


# --- S33: every node of an open channel, and the request from the restore step ------------------------------------------------
def nodes(st) -> list:
    """every peer of the stand: [{'label', 'peer', 'port', 'point', 'node', 'cid'}], B first"""
    out = [{'label': 'B', 'peer': st.b, 'port': st.f1['b_ln_port'], 'point': st.f1['channel_point'],
            'node': st.f1['b_node'], 'cid': st.f1['channel_id']}]
    return out + [{'label': f'C{e["i"]}', 'peer': st.c[e['i']], 'port': e['port'], 'point': e['channel_point'],
                   'node': e['node'], 'cid': e['channel_id']} for e in st.f6]


def open_nodes(st, but: int) -> list:
    """the nodes whose channel bitcoind still holds open, the live one (`but`: Ci's number) aside"""
    return [n for n in nodes(st) if n['label'] != f'C{but}' and restore.funding_unspent(n['point'])]


def silence_if_alive(n: dict):
    """the node silent; one whose daemon S23 stopped is silent already"""
    if _port_open(n['port']):
        silence(n['peer'], n['port'])


def wake_if_silent(peer, port: int):
    if not _port_open(port):
        wake(peer, port)


def wake_all(st):
    """every node whose daemon lives has its wallet loaded (the way out of a run, and into one after a cut one)"""
    for n in nodes(st):
        try:
            n['peer'].call('getinfo', timeout=10)
        except HarnessError:                        # stopped for good by S23
            continue
        wake_if_silent(n['peer'], n['port'])


BATCH_S = 420
LATER = 'savedStateChoiceLater'


def button_text(n: int) -> str:
    return 'Close 1 channel and get the funds back…' if n == 1 else f'Close {n} channels and get the funds back…'


def request_from_file(ctx, key: str, silent: int) -> dict:
    """the restore step on screen: the copy `key` opened, the closing of its open channels asked for, each window of a silent
    node answered «Later»; returns {'title', 'button', 'windows': [(node, its window's title)], 'seconds'}; ends on Home"""
    names = restore.put_copies(ctx, [key])
    if not ctx.wait_for(lambda its: restore.restore_page(its) is not None or None, 30):
        raise HarnessError('no restore step to open the copy on')
    restore.open_file(ctx, names[0], adding=False)
    if not ctx.wait_for(lambda its: find(its, name='channelBackupRestoreFound') or None, 60):
        raise HarnessError(f'no «… channels in the backup» after {names[0]}')
    want = button_text(silent + 1)                  # the wallet finds each channel's state by the chain first
    request = 'channelBackupRestoreRequest'

    def button(its):
        return [its[i].get('text') for i in find(its, name=request)]
    ctx.wait_for(lambda its: button(its) == [want] or None, 120, step=2)
    its = ctx.tree()
    shown = button(its)
    if not shown:
        raise HarnessError('the restore step offers no closing')
    found = [its[i].get('text') for i in find(its, name='channelBackupRestoreFound')]
    restore.tap_named(ctx, request)
    go = 'channelBackupRestoreConfirmGo'
    if not ctx.wait_for(lambda its: find(its, name=go) or None, 20, step=0.5):
        raise HarnessError('no «Request closing» after the button')
    time.sleep(1)
    its = ctx.tree()
    ctx.tap_item(its[find(its, name=go)[-1]])
    windows, seconds = answer_later(ctx)
    restore.tap_named(ctx, restore.LATER)
    if not ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, 30):
        raise HarnessError('Home did not come back after the restore step')
    return {'title': found[0] if found else None, 'button': shown[0], 'windows': windows, 'seconds': seconds}


def sheet_title(its):
    """the title of the sheet about a silent node («Later» is in it) — the title of the popup that holds it — or None"""
    for i in reversed(find(its, name=LATER)):
        for a in range(i - 1, -1, -1):
            if 'QQuickPopupItem' in its[a].get('class', '') and its[a]['depth'] < its[i]['depth']:
                return its[a].get('title') or ''
    return None


_NODE = re.compile(r'\b[0-9a-f]{16}\b')


def sheet_node(title: str) -> str:
    """the node a sheet's title names (16 hex of its id; the app knows no alias of the stand's nodes), or the title itself"""
    m = _NODE.search(title)
    return m.group(0) if m else title


def answer_later(ctx):
    """the sheets come one after another once the whole batch of requests ended; each is answered «Later»: ([(node, title)] in
    the order they came, the seconds to the last). A sheet that still stands after a tap is the same one (a tap that was lost); one
    that comes when the sheet before it had gone is another, of the same node too. Ends after 10 s of a page neither busy nor under a sheet, so one sheet more than
    expected is counted and a batch with none ends too; or at BATCH_S"""
    seen, t0, last, idle, same = [], time.time(), 0.0, None, None
    while time.time() - t0 < BATCH_S:
        its = ctx.tree()
        title = sheet_title(its)
        if title is not None:
            idle = None
            if title != same:
                seen.append((sheet_node(title), title))
                last = round(time.time() - t0, 1)
            restore.tap_named(ctx, LATER)
            gone = ctx.wait_for(lambda its: sheet_title(its) != title or None, 8, step=0.5)
            same = None if gone else title
            continue
        same = None
        busy = any('BusyIndicator' in it.get('class', '') for it in its)
        idle = None if busy else (idle or time.time())
        if idle is not None and time.time() - idle > 10:
            break
        time.sleep(1)
    return seen, last


def finish(peer, point: str):
    """a channel a run left open is closed by its node, by force: the wallet is behind on it, so no later run may take it"""
    if restore.spender(point) is None:
        peer.call('close_channel', channel_point=point, force=True)
        if wait_closing(point, 30.0) is None:
            raise HarnessError('the node did not close the channel the run left open')
    restore.mine(1)


def settle_home(ctx, bound=60.0):
    """Home shown on two looks 2 s apart (≤ `bound` s): the blocks a run mined make the wallet synchronize, and Home has no
    on-chain part meanwhile — the next scenario would take that for a closed app and start it again (measured). No error:
    the next scenario starts the app then"""
    t0, seen = time.time(), 0
    while time.time() - t0 < bound and seen < 2:
        seen = seen + 1 if find(ctx.tree(), name='homePartOnchain') else 0
        time.sleep(2)
