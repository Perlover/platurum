"""S2 harness-tap-navigation (inventory §4 А, P1): a real `adb input tap` at the centre the probe reported reaches the
item: bottom navigation → History.

Expected: after the tap the History tab is current — a title «History» outside the navigation bar (the tab's name in
the navigation model, WalletMainView: Wallet / Channels / History / Settings).
Named check (D3): s2.nav.history.current ← fault s2-nav-noop. Diagnostic: s2.tap.inside — the probe's tap log puts the
press inside the navigation item (a red here is the harness's, not the product's).
"""
import time

from emutest.device import ancestors, find
from emutest.runner import Check

ID = 'S2'
TITLE = 'harness-tap-navigation'
FAULTS = {'s2-nav-noop': 's2.nav.history.current'}
STIMULI = ()
NAV = 'M3NavigationBar'


def nav_item(its, label):
    for i in find(its, text=label):
        if any(NAV in a.get('class', '') for a in ancestors(its, i)):
            return i
    return None


def titles_outside_nav(its, label):
    return [i for i in find(its, text=label) if not any(NAV in a.get('class', '') for a in ancestors(its, i))]


def run(ctx):
    ctx.ensure_home()
    its = ctx.tree()
    i = nav_item(its, 'History')
    if i is None:
        return [Check('s2.nav.history.current', False, 'no «History» item in the navigation bar', kind='missing')]
    target = its[i]
    before = ctx.probe.call('taps', since=0)['result']['count']
    ctx.tap_item(target)
    ok = False
    t0 = time.time()
    while time.time() - t0 < 10:
        its = ctx.tree()
        if titles_outside_nav(its, 'History'):
            ok = True
            break
        time.sleep(1)
    top = [it.get('text') for it in its if it.get('text') and it['rect'][1] < 200 and NAV not in it.get('class', '')]
    c = Check('s2.nav.history.current', ok, '' if ok else f"expected the History tab current (a title 'History'), "
                                                          f"got the texts at the top: {top[:6]}")
    if not ok:
        c.evidence = ctx.save_evidence('s2-nav')
    taps = ctx.probe.call('taps', since=before)['result']['taps']
    x, y, w, h = target['rect']
    inside = bool(taps) and (x - 24 <= taps[0]['x'] <= x + w + 24) and (y - 24 <= taps[0]['y'] <= y + h + 24)
    tap = Check('s2.tap.inside', inside, '' if inside else f'the press landed at {taps[:1]}, the item is at {target["rect"]}',
                diagnostic=True)
    # back to the Wallet tab for the next scenario
    its = ctx.tree()
    w_i = nav_item(its, 'Wallet')
    if w_i is not None:
        ctx.tap_item(its[w_i])
        time.sleep(1)
    return [c, tap]
