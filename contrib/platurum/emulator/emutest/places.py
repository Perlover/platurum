"""The channel backup's places on the device (BR-462, track emu-safety-1, plan v2 D4 + check E6; measured P1, P2, P8): the
page Settings → Channel backup, a file place created through Android's own window (DocumentsUI), the places cleared.

Measured on API 34 (report, P1): «Save to» opens in «Downloads»; «Show roots» lists `Downloads` and the device's storage
(titled with `ro.product.model`); the device storage → `Download` → SAVE keeps the app's suggested name (`… (1).txt` when
taken). The app then asks «This file is in the phone’s memory…» on the page (`channelBackupPageLocalYes` / `…No`), which
applies at once. A place's row (`channelBackupPagePlace`) carries a checkbox (`checkOpenRowBox`); unticked rows stay for
the visit, and leaving the page (Back) applies the untick and releases the documents' grants (P8).
The device storage's documents have path ids, so their URIs are known from the file name alone (safety.download_uri).
"""
import re
import time

from .device import HarnessError, find, subtree

DOWNLOAD = '/sdcard/Download'
NAV = 'M3NavigationBar'
WINDOW_TOP, WINDOW_BOTTOM = 70, 780          # scene px: a tap outside misses (the page scrolls under the bars)


def nav(ctx, label, tries=3):
    """a tab of the navigation bar (its text, the last match: the bar is drawn last), pressed until the top bar names
    it (measured in smoke 07.12: a press right after a page closed did not switch the tab); Wallet's bar shows the
    wallet's name, so it is checked by Home's part"""
    def there(its):
        if label == 'Wallet':
            return find(its, name='homePartOnchain')
        return [i for i, it in enumerate(its) if 'M3TopAppBar' in it.get('class', '') and it.get('title') == label]
    for _ in range(tries):
        its = ctx.tree()
        if there(its):
            return
        idx = find(its, text=label)
        if not idx:
            raise HarnessError(f'no «{label}» in the navigation bar')
        ctx.tap_item(its[idx[-1]])
        if ctx.wait_for(there, 5, step=0.5):
            time.sleep(1)
            return
    raise HarnessError(f'the tab «{label}» did not open after {tries} presses')


def visible(ctx, name=None, index_of=None, tries=8):
    """scrolls until the item (by objectName, or a function of the tree) lies inside the window; returns (items, index)"""
    for _ in range(tries):
        its = ctx.tree()
        idx = find(its, name=name) if name else index_of(its)
        if idx:
            i = idx[0] if isinstance(idx, list) else idx
            x, y, w, h = its[i]['rect']
            mid = y + h / 2
            if WINDOW_TOP < mid < WINDOW_BOTTOM:
                return its, i
            ctx.dev.shell('input swipe 540 1500 540 900 400' if mid > WINDOW_BOTTOM else 'input swipe 540 900 540 1500 400')
        else:
            ctx.dev.shell('input swipe 540 1700 540 700 500')
        time.sleep(1.2)
    raise HarnessError(f'{name or "an item"} never came into the window')


def open_page(ctx):
    ctx.ensure_home()
    nav(ctx, 'Settings')
    its, i = visible(ctx, 'channelBackupSettingsItem')
    ctx.tap_item(its[i])
    if not ctx.wait_for(lambda its: find(its, name='channelBackupPage'), 15):
        raise HarnessError('the Channel backup page did not open')
    time.sleep(1)


def leave_page(ctx):
    """Back to Home: the page's edits apply when it closes"""
    for _ in range(3):
        if find(ctx.tree(), name='homePartOnchain'):
            return
        ctx.dev.keyevent('4')
        time.sleep(1.5)
    nav(ctx, 'Wallet')


def downloads(ctx) -> dict:
    """{file name: sha256} of the Download folder, as the shell reads it"""
    out = ctx.dev.shell(f'cd {DOWNLOAD} && for f in *; do [ -f "$f" ] && sha256sum "$f"; done', check=False)
    got = {}
    for line in out.split('\n'):
        m = re.match(r'^([0-9a-f]{64})\s+(.+)$', line.strip())
        if m:
            got[m.group(2)] = m.group(1)
    return got


def clear(ctx) -> int:
    """E6: no place before S10 — every ticked place unticked on the page, the page left (the untick applies, the grants
    are released), then the Download folder emptied. Returns how many places were unticked"""
    open_page(ctx)
    n = 0
    for _ in range(12):
        its = ctx.tree()
        rows = [i for i in find(its, name='channelBackupPagePlace') if its[i].get('checked')]
        if not rows:
            break
        its, r = visible(ctx, index_of=lambda its: [i for i in find(its, name='channelBackupPagePlace')
                                                     if its[i].get('checked')])
        box = [j for j in range(r, r + 1 + len(subtree(its, r))) if its[j].get('name') == 'checkOpenRowBox']
        if not box:
            raise HarnessError('a place row without its checkbox')
        ctx.tap_item(its[box[0]])
        n += 1
        time.sleep(1.5)
    leave_page(ctx)
    ctx.dev.shell(f'rm -f {DOWNLOAD}/*', check=False)
    return n


def uia_nodes(ctx) -> list:
    """every node of every window (uiautomator --windows, V2): [{'text', 'desc', 'rid', 'pkg', 'center'}]"""
    ctx.dev.shell('rm -f /sdcard/uiaw.xml', check=False)
    ctx.dev.shell('timeout 30 uiautomator dump --windows /sdcard/uiaw.xml', timeout=40, check=False)
    xml = ctx.dev.shell('cat /sdcard/uiaw.xml', check=False)
    out = []
    for m in re.finditer(r'<node ([^>]*)>', xml):
        a = dict(re.findall(r'(\S+?)="([^"]*)"', m.group(1)))
        b = re.match(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', a.get('bounds', ''))
        if not b:
            continue
        x1, y1, x2, y2 = map(int, b.groups())
        out.append({'text': a.get('text', ''), 'desc': a.get('content-desc', ''), 'rid': a.get('resource-id', ''),
                    'pkg': a.get('package', ''), 'center': ((x1 + x2) / 2, (y1 + y2) / 2)})
    return out


def _docs(nodes):
    return [n for n in nodes if 'documentsui' in n['pkg']]


def _tap_node(ctx, nodes, pred, what):
    hit = [n for n in nodes if pred(n)]
    if not hit:
        raise HarnessError(f'DocumentsUI: no {what}')
    ctx.dev.tap(*hit[0]['center'])


def save_in_download(ctx):
    """the system window «Save to»: the device storage → Download → SAVE (P1)"""
    nodes = []
    for _ in range(15):
        nodes = _docs(uia_nodes(ctx))
        if any(n['text'] == 'SAVE' for n in nodes):
            break
        time.sleep(1)
    else:
        raise HarnessError('DocumentsUI\'s «Save to» did not open')
    crumbs = [n['text'] for n in nodes if n['rid'].endswith('breadcrumb_text')]
    if crumbs[-1:] != ['Download'] or len(crumbs) < 2:
        model = ctx.dev.shell('getprop ro.product.model', check=False).strip()
        _tap_node(ctx, nodes, lambda n: n['desc'] == 'Show roots', '«Show roots»')
        time.sleep(1.5)
        nodes = _docs(uia_nodes(ctx))
        _tap_node(ctx, nodes, lambda n: n['text'] == model and n['rid'] == 'android:id/title', f'root «{model}»')
        time.sleep(2)
        nodes = _docs(uia_nodes(ctx))
        _tap_node(ctx, nodes, lambda n: n['text'] == 'Download' and n['rid'] == 'android:id/title', 'folder Download')
        time.sleep(2)
        nodes = _docs(uia_nodes(ctx))
        crumbs = [n['text'] for n in nodes if n['rid'].endswith('breadcrumb_text')]
        if crumbs[-1:] != ['Download']:
            raise HarnessError(f'DocumentsUI: not in the device storage\'s Download ({crumbs})')
    _tap_node(ctx, nodes, lambda n: n['text'] == 'SAVE', 'SAVE')


def add_file(ctx, synced: bool) -> str:
    """a new file place, created by DocumentsUI in Download; the sync question answered; returns the file's name (the one
    the folder gained — from the shell, not from the app)"""
    before = set(downloads(ctx))
    its = ctx.tree()
    row = 'channelBackupPageFileRow' if find(its, name='channelBackupPageFileRow') else 'channelBackupPageAddFile'
    its, i = visible(ctx, row)
    ctx.tap_item(its[i])
    time.sleep(2)
    save_in_download(ctx)
    new = []
    for _ in range(15):
        time.sleep(1)
        new = sorted(set(downloads(ctx)) - before)
        if new:
            break
    if len(new) != 1:
        raise HarnessError(f'DocumentsUI made {len(new)} new files in Download: {new}')
    answer = 'channelBackupPageLocalYes' if synced else 'channelBackupPageLocalNo'
    if not ctx.wait_for(lambda its: find(its, name=answer), 15):
        raise HarnessError('no «phone’s memory» question after the new file')
    its, i = visible(ctx, answer)
    ctx.tap_item(its[i])
    time.sleep(2)
    return new[0]


# --- typing a connect string (plan v2, S11 row; measured: 80 of 80 characters arrived) ---
IME_PKG = 'com.google.android.inputmethod.latin'


def gboard_keys(ctx) -> dict:
    """Gboard's keys as uiautomator sees them in the IME window (V2): {label: (x, y)} in physical pixels"""
    out = {}
    for n in uia_nodes(ctx):
        if n['pkg'] != IME_PKG:
            continue
        label = n['desc'] if 0 < len(n['desc']) <= 10 else n['text'] if 0 < len(n['text']) <= 10 else None
        if label:
            out.setdefault(label, n['center'])
    return out


def type_mixed(ctx, kmap, text):
    """digits by `adb input text` (they arrive whole, V3), the letters a–f by taps on Gboard's keys (BR-59's scramble is
    of letters), `@`, `:` and `.` by `adb input text` one at a time"""
    if ''.join(re.findall(r'[0-9]+|[a-f]+|[@:.]', text)) != text:
        raise HarnessError('type_mixed: a character outside 0-9 a-f @ : .')
    for run in re.findall(r'[0-9]+|[a-f]+|[@:.]', text):
        if run[0] in '0123456789' or run in '@:.':
            ctx.dev.shell(f"input text '{run}'")
        else:
            for ch in run:
                if ch not in kmap:
                    raise HarnessError(f'Gboard key «{ch}» not found by uiautomator')
                ctx.dev.tap(*kmap[ch])
                time.sleep(0.35)
        time.sleep(0.3)
