"""S20 incoming-unprotected (inventory §4 В, P1, row incoming-unprotected; BR-259 Р-О; BR-553): another node's channel whose
backup could not be written — the app says so, in the shade and on the Channels tab. «Updated» there would be a lie that
costs the channel: such a channel cannot be found again from the wallet's words.

Stand Ф1; B paid coins by the miner. S19's steps with the only place's file moved out of Download before Connect (the
inventory says «deleted»: a move is the same «document gone» for the provider, and the file can come back). While the app
is away: the shade (≤ 30 s), the moved file. Three blocks; the app opened again; the Channels tab's row (≤ 60 s). Then the
file moved back and the app restarted (a place marked gone is written again only by a new process, S14).
Named check: s20.honest ← fault s20-says-saved [py] (IncomingChannelNotifier.text_for does not look at `saved` — the
inventory's fault) — B's open_channel accepted; one notification id 1 «… Its backup is not saved yet: open the wallet.»
posted after the clock; the new channel not in the moved file; the row «The channel from … is not protected yet» with
«Save manually» (safety.judge_unprotected).
Diagnostics: the row as read; the files back.
It leaves B money outside the stand's channel, as S19.
"""
import time

from emutest import places, safety
from emutest.runner import Check

ID = 'S20'
TITLE = 'incoming-unprotected'
FAULTS = {'s20-says-saved': 's20.honest'}
STIMULI = ()
MOVED = '/data/local/tmp/s20-places'


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    safety.fund_b(st, places.B_COINS_SAT)
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    names = places.move_out(ctx, MOVED)
    read = places.incoming(ctx, places.connect_and_leave(ctx))
    ids = places.read_backup(ctx, name, where=MOVED).get('ids') or []
    read['in_file'] = read['channel_id'] in ids
    safety.mine(3)
    places.reopen(ctx)
    places.nav(ctx, 'Channels')
    row = ctx.wait_for(lambda its: (lambda r: r if safety.UNPROTECTED_TITLE.match(r['title'] or '') else None)(
        places.state_row(its)), 60 if not read['error'] else 5) or places.state_row(ctx.tree())
    read.update(title=row['title'], buttons=row['buttons'])
    ok, msg = safety.judge_unprotected(read)
    c = Check('s20.honest', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s20-unprotected', screenshot=False)
    places.nav(ctx, 'Wallet')
    back = places.move_back(ctx, MOVED)
    ctx.boot()
    return [c, Check('s20.row', True, f'the row: {row}', diagnostic=True),
            Check('s20.files_back', back == names, f'{len(back)} of {len(names)} file(s) back', diagnostic=True)]
