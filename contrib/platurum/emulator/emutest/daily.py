"""What S36–S40 share (track emu-daily, BR-819, BR-820): Home's Lightning balance read as a person reads it, a page of the
app as its words and figures, one press of a button that held still. Nothing here is an expected value: those are the
scenarios' own literals, or B's answers."""
import re
import time

from . import br31, places, update
from .device import HarnessError, find, subtree

_SAT = re.compile(r'\d[\d ]*')


def sat(text):
    """a figure as the app prints it («1 500 000») as a number; None for a text that is no whole figure"""
    t = br31.normalize(text or '')
    return int(t.replace(' ', '')) if _SAT.fullmatch(t) else None


def home_part(its, name):
    """the balance of a part of Home: the first text of it that is a figure; None when the part is not on screen"""
    idx = find(its, name=name)
    if not idx:
        return None
    return next((n for n in (sat(x.get('text')) for x in subtree(its, idx[0])) if n is not None), None)


def lightning(its):
    return home_part(its, 'homePartLightning')


def onchain(its):
    return home_part(its, 'homePartOnchain')


def still(ctx, read, bound=45.0, gap=3.0):
    """`read` of the tree once it gave the same value on two looks `gap` s apart; none within the bound: a harness error"""
    t0, prev = time.time(), None
    while time.time() - t0 < bound:
        got = read(ctx.tree())
        if got is not None and got == prev:
            return got
        prev = got
        time.sleep(gap)
    raise HarnessError(f'Home shows no balance that stands still in {bound:.0f} s (the last read: {prev})')


def wait_value(ctx, read, want, bound=30.0):
    """`read` of the tree once it is `want`, else what it last was at the bound: the caller judges it"""
    t0 = time.time()
    while True:
        got = read(ctx.tree())
        if got == want or time.time() - t0 > bound:
            return got
        time.sleep(1)


def shown(its) -> list:
    """the visible words and figures of the window, every kind of space made one"""
    return [br31.normalize(it.get('text')) for it in its if it.get('text') and it.get('opacity', 1) > 0.01]


def buttons(its, label) -> list:
    """[(index, enabled)] of the buttons with this text (the M3Button alone: a bar repeats its text)"""
    return [(i, its[i].get('enabled', True)) for i in find(its, text=label) if 'M3Button' in its[i].get('class', '')]


def still_button(ctx, label, bound=10.0):
    """the topmost button `label`, on or off, once it stands at the same place on two looks: (its item, enabled)"""
    t0, prev = time.time(), None
    while time.time() - t0 < bound:
        its = ctx.tree()
        got = buttons(its, label)
        if got:
            it, on = its[got[-1][0]], got[-1][1]
            if prev == it['rect']:
                return it, on
            prev = it['rect']
        time.sleep(0.5)
    raise HarnessError(f'no button «{label}» that stands still')


def empty_field(ctx, n=12):
    """the focused field emptied: all of it chosen and deleted, then Delete from its end for what was left"""
    ctx.dev.shell('input keycombination 113 29', check=False)      # Ctrl+A
    ctx.dev.keyevent('67')
    ctx.dev.shell('input keyevent 123 ' + ' '.join(['67'] * n), check=False)
    time.sleep(0.5)


def keyboard_up(ctx) -> bool:
    """Android's own word: the on-screen keyboard is shown"""
    return 'mInputShown=true' in ctx.dev.shell('dumpsys input_method', check=False)


def channel_rows(ctx, count=6) -> list:
    """the rows of the Channels tab, scrolled through (the list makes only those near the window), each as its texts, by the
    channel's short id; then back to Home"""
    places.nav(ctx, 'Channels')
    rows, n = {}, 0
    for n in range(6):
        for r in update.channel_rows(ctx.tree()):
            rows[next((t for t in r if re.fullmatch(r'\d+x\d+x\d+', t)), r[0] if r else '')] = ' | '.join(r)
        if len(rows) >= count and n:
            break
        ctx.dev.shell('input swipe 540 1700 540 900 500')
        time.sleep(1.2)
    for _ in range(n):
        ctx.dev.shell('input swipe 540 900 540 1700 300')
        time.sleep(0.5)
    places.nav(ctx, 'Wallet')
    return sorted(rows.values())
