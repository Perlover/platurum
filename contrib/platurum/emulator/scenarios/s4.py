"""S4 harness-text-entry (inventory §4 А, P2; plan check E1, E16; critic §3.10): text typed on Gboard reaches the Qt
field whole, and the node search reacts while Gboard is still composing (BR-53).

Stand Ф10: a gossip db of invented nodes (stand/mkgossip.py ALIASES: «Big Kestrel», «Kestrel», «Kestrel Mountain», …).
Path: Channels → Open Channel → Yes → the search field; letters are TAPS on Gboard's keys, found by uiautomator in the
IME window (V2). Expected values: the word typed and the aliases the stand wrote.
Named checks (D3):
  s4.search.composing — three letters typed, no space, no Back: a suggestion naming «Kestrel» ← fault s4-br53
                         (OpenChannelDialog's search timer reads `text` instead of `displayText`);
  s4.search.text      — «kestrel» typed, Back: the field holds «kestrel» ← fault s4-keys-rotated (the harness taps the
                         keys in a rotated order: «estrelk», BR-59's scramble).
Diagnostics (measurements V2/V3 and the digits rule of inventory §2.5): s4.digits — «135791» through `adb input text`
arrives whole; s4.adb_letters — what `adb input text kestrel` leaves in the field (recorded, not judged).
"""
import re
import time

from emutest.device import ancestors, find, subtree
from emutest.runner import Check
from emutest.device import HarnessError

ID = 'S4'
TITLE = 'harness-text-entry'
FAULTS = {'s4-br53': 's4.search.composing', 's4-keys-rotated': 's4.search.text'}
STIMULI = ()
WORD = 'kestrel'
ALIAS = 'Kestrel'
DIGITS = '135791'
NAV = 'M3NavigationBar'
IME_PKG = 'com.google.android.inputmethod.latin'


def nav_tap(ctx, label):
    its = ctx.tree()
    for i in find(its, text=label):
        if any(NAV in a.get('class', '') for a in ancestors(its, i)):
            ctx.tap_item(its[i])
            time.sleep(1.5)
            return True
    return False


def search_field(its):
    """the text input under the item labelled «Search a node by name»"""
    fields = [i for i, it in enumerate(its) if 'TextField' in it.get('class', '') or 'TextInput' in it.get('class', '')]
    for i in fields:
        if its[i].get('placeholderText') == 'Search a node by name' or \
                any(x.get('text') == 'Search a node by name' for x in subtree(its, i)):
            # the innermost text input of that field
            inner = [j for j in fields if j > i and j <= i + len(subtree(its, i))]
            return inner[-1] if inner else i
    return None


def field_text(ctx):
    its = ctx.tree()
    i = search_field(its)
    if i is None:
        return None
    it = its[i]
    return it.get('displayText', it.get('text', ''))


def keys(ctx):
    """Gboard's keys from uiautomator: {letter: (x, y)} in physical pixels (V2)"""
    import os
    # V2: a plain `uiautomator dump` holds only the focused (app) window — measured in session 7; `--windows` asks for
    # every window, the IME's included
    plain = ctx.dev.uia_dump()
    ctx.dev.shell('rm -f /sdcard/uiaw.xml', check=False)
    wout = ctx.dev.shell('timeout 30 uiautomator dump --windows /sdcard/uiaw.xml', timeout=40, check=False)
    xml = ctx.dev.shell('cat /sdcard/uiaw.xml', check=False)
    ctx.measure['V2_dump_windows_output'] = wout.strip()[:300]
    ctx.measure['V2_plain_dump_ime_nodes'] = plain.count(f'package="{IME_PKG}"')
    ctx.measure['V2_windows_dump_ime_nodes'] = xml.count(f'package="{IME_PKG}"')
    for name, body in (('s4-uia-dump.xml', plain), ('s4-uia-dump-windows.xml', xml)):
        with open(os.path.join(ctx.evidence, name), 'w', encoding='utf-8') as f:
            f.write(body)   # V2's evidence (the app's Qt window gives uiautomator no text)
    shown = [l.strip() for l in ctx.dev.shell('dumpsys input_method', check=False).split('\n')
             if 'mInputShown' in l or 'mCurMethodId' in l or 'mServedView' in l][:4]
    ctx.measure['V2_input_method'] = shown
    ctx.dev.screenshot(os.path.join(ctx.evidence, 's4-keyboard.png'))
    tree = ctx.probe.tree()
    fi = search_field(tree['result']['items'])
    ctx.measure['V2_search_field'] = None if fi is None else {
        k: tree['result']['items'][fi].get(k) for k in ('class', 'rect', 'displayText', 'enabled')}
    out = {}
    # a key: a node of the IME window whose text or content-desc names it (a letter, «Delete», «Space»…), any attribute order
    for node in re.findall(r'<node [^>]*>', xml):
        if f'package="{IME_PKG}"' not in node:
            continue
        name = re.search(r'content-desc="([^"]{1,10})"', node) or re.search(r' text="([^"]{1,10})"', node)
        box = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        if name and box:
            x1, y1, x2, y2 = map(int, box.groups())
            out.setdefault(name.group(1), ((x1 + x2) / 2, (y1 + y2) / 2))
    ctx.measure['V2'] = {'gboard_letter_keys_seen_by_uiautomator': sum(1 for k in out if re.fullmatch('[a-z]', k)),
                         'delete_key': 'Delete' in out}
    return out


def type_keys(ctx, kmap, letters):
    for ch in letters:
        if ch not in kmap:
            raise HarnessError(f'S4: Gboard key «{ch}» not found by uiautomator (V2)')
        ctx.dev.tap(*kmap[ch])
        time.sleep(0.4)


def suggestions(ctx):
    its = ctx.tree()
    fi = search_field(its)
    return [it.get('text') for j, it in enumerate(its) if j != fi and ALIAS in (it.get('text') or '')]


def clear_field(ctx, kmap, n=16):
    """Gboard's Delete key, tapped (measured in session 8: `input keyevent 67` does not reach the Qt field)"""
    if 'Delete' not in kmap:
        raise HarnessError('S4: no Delete key on Gboard (V2)')
    for _ in range(n):
        ctx.dev.tap(*kmap['Delete'])
        time.sleep(0.1)


def open_search(ctx):
    ctx.ensure_home()
    if not nav_tap(ctx, 'Channels'):
        raise HarnessError('S4: no «Channels» in the navigation bar')
    its = ctx.tree()
    b = find(its, text='Open Channel')
    if not b:
        raise HarnessError('S4: no «Open Channel» button')
    ctx.tap_item(its[b[0]])
    yes = ctx.wait_for(lambda its: find(its, text='Yes'), 10)
    if yes:
        its = ctx.tree()
        ctx.tap_item(its[find(its, text='Yes')[-1]])
    found = ctx.wait_for(lambda its: search_field(its) is not None and find(its, text='Search a node by name'), 15)
    if not found:
        raise HarnessError('S4: the Open Channel dialog\'s search field did not appear')
    its = ctx.tree()
    ctx.tap_item(its[search_field(its)])
    time.sleep(2)


def close_search(ctx):
    for _ in range(3):
        ctx.dev.keyevent('4')
        time.sleep(0.8)
    nav_tap(ctx, 'Wallet')


def run(ctx):
    open_search(ctx)
    checks = []
    try:
        kmap = keys(ctx)
        order = WORD[1:] + WORD[0] if ctx.options.get('typing') == 'rotated' else WORD
        type_keys(ctx, kmap, order[:3])
        time.sleep(2)
        sugg = []
        t0 = time.time()
        while time.time() - t0 < 6:
            sugg = suggestions(ctx)
            if sugg:
                break
            time.sleep(1)
        c = Check('s4.search.composing', bool(sugg), '' if sugg else
                  f"expected a suggestion naming '{ALIAS}' after '{order[:3]}' typed (no space, no Back), got none "
                  f"(field shows {field_text(ctx)!r})")
        if not c.ok:
            c.evidence = ctx.save_evidence('s4-composing')
        checks.append(c)
        type_keys(ctx, kmap, order[3:])
        ctx.dev.keyevent('4')            # Back: the keyboard closes, the word is committed
        time.sleep(1.5)
        got = field_text(ctx)
        c = Check('s4.search.text', got == WORD, '' if got == WORD else f"expected '{WORD}', got '{got}'")
        if not c.ok:
            c.evidence = ctx.save_evidence('s4-text')
        checks.append(c)
        # diagnostics: digits and letters through adb (inventory §2.5 rule 6, V3)
        its = ctx.tree()
        ctx.tap_item(its[search_field(its)])
        time.sleep(1)
        clear_field(ctx, kmap)
        ctx.dev.input_text(DIGITS)
        time.sleep(1.5)
        got = field_text(ctx)
        checks.append(Check('s4.digits', got == DIGITS, '' if got == DIGITS else f"expected '{DIGITS}', got '{got}'",
                            diagnostic=True))
        clear_field(ctx, kmap)
        ctx.dev.input_text(WORD)
        time.sleep(1.5)
        got = field_text(ctx)
        ctx.measure['V3'] = {'adb_input_text_kestrel_gives': got}
        checks.append(Check('s4.adb_letters', True, f"adb input text '{WORD}' left {got!r}", diagnostic=True))
    finally:
        close_search(ctx)
    return checks
