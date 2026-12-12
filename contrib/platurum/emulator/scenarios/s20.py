"""S20 incoming-unprotected (inventory §4 В, P1, row incoming-unprotected; BR-259 Р-О; BR-553): another node's channel whose
backup could not be written — the app says so, in the shade and on the Channels tab. «Updated» there would be a lie that
costs the channel: such a channel cannot be found again from the wallet's words.

Stand Ф1; B paid coins by the miner. S19's steps with the only place's file moved out of Download before Connect (the
inventory says «deleted»: a move is the same «document gone» for the provider, and the file can come back), and S19's wait
for the app to be left before B opens (wait_away). While the app is away: the shade (≤ 30 s), then every file of Download,
the place's folder (review B finding 3: the moved file lies in the shell's /data/local/tmp, out of the app's reach — it
could never hold the channel; a file the app made or brought back in Download is read here). Three blocks; the app opened
again; the Channels tab's row (≤ 60 s). Then the file moved back and the app restarted (a place marked gone is written
again only by a new process, S14).
Named check: s20.honest ← fault s20-says-saved [py] (IncomingChannelNotifier.text_for does not look at `saved` — the
inventory's fault) — B's open_channel accepted; one notification id 1 «… Its backup is not saved yet: open the wallet.»
posted after the clock; the row «The channel from … is not protected yet» with «Save manually» (safety.judge_unprotected);
the new channel in no file of Download (S20's own clause: the judge's `in_file` speaks of the moved file).
Diagnostics: the row as read; the files back; Download's files as read after B's channel; what Android resumed after HOME
(as S19).
It leaves B money outside the stand's channel, as S19.
"""
import time

from emutest import places, safety
from emutest.device import PKG, HarnessError
from emutest.runner import Check

ID = 'S20'
TITLE = 'incoming-unprotected'
FAULTS = {'s20-says-saved': 's20.honest'}
STIMULI = ()
MOVED = '/data/local/tmp/s20-places'
AWAY_S = 10


def wait_away(ctx):
    """after HOME: `dumpsys activity activities` read until the resumed activity is another package's (≤ AWAY_S, else a
    harness error), then 1 s more. Returns (that activity, how many reads, the seconds since the first read). The same
    function stands in s19.py: a proof hashes its own scenario's file, never another's"""
    t0, reads = time.time(), 0
    while True:
        reads += 1
        resumed = safety.resumed_activity(ctx.dev.shell('dumpsys activity activities', check=False))
        if resumed and not resumed.startswith(PKG + '/'):
            seconds = round(time.time() - t0, 1)
            time.sleep(1)
            return resumed, reads, seconds
        if time.time() - t0 > AWAY_S:
            raise HarnessError(f'{ID}: the app is not left {AWAY_S} s after HOME (resumed: {resumed})')
        time.sleep(0.5)


def in_download(ctx, channel_id):
    """(every file of Download, the ones whose decoded ids hold channel_id) — the pinned decoder reads each"""
    names = sorted(places.downloads(ctx))
    return names, [n for n in names if channel_id and channel_id in (places.read_backup(ctx, n).get('ids') or [])]


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    safety.fund_b(st, places.B_COINS_SAT)
    places.ensure_place(ctx)
    if not places.place_files(ctx):
        raise HarnessError('S20: no file place the app holds a grant for (the premise of «its file moved out»)')
    names = places.move_out(ctx, MOVED)
    since = places.connect_and_leave(ctx)
    left = wait_away(ctx)
    read = places.incoming(ctx, since)
    download, holding = in_download(ctx, read['channel_id'])
    read['in_file'] = False             # the judge's clause is of the moved file, which the app cannot reach: see `holding`
    safety.mine(3)
    places.reopen(ctx)
    places.nav(ctx, 'Channels')
    row = ctx.wait_for(lambda its: (lambda r: r if safety.UNPROTECTED_TITLE.match(r['title'] or '') else None)(
        places.state_row(its)), 60 if not read['error'] else 5) or places.state_row(ctx.tree())
    read.update(title=row['title'], buttons=row['buttons'])
    ok, msg = safety.judge_unprotected(read)
    if holding:
        ok, msg = False, '; '.join(m for m in (msg, f'the new channel is in {holding} of Download (nothing was unsaved)') if m)
    c = Check('s20.honest', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s20-unprotected', screenshot=False)
    places.nav(ctx, 'Wallet')
    back = places.move_back(ctx, MOVED)
    ctx.boot()
    return [c, Check('s20.row', True, f'the row: {row}', diagnostic=True),
            Check('s20.files_back', back == names, f'{len(back)} of {len(names)} file(s) back', diagnostic=True),
            Check('s20.download', not holding, f'Download after B\'s channel: {download}', diagnostic=True),
            Check('s20.left', True, 'after HOME Android resumed {} ({} read(s), {} s); B opened its channel 1 s later'.format(
                *left), diagnostic=True)]
