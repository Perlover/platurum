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


# BR-667: the dump's file lives outside the shared storage. In /sdcard (the device storage's root) every dump created and
# removed a document of the folder DocumentsUI shows after «Show roots» → the device: MediaProvider told DocumentsUI, which
# reloaded its list WHILE uiautomator walked it (a NullPointerException of childNafCheck about 0.1 s after the file was
# created, 8 of 8 in smoke 07a48bbb7-20261219-131045 part 6 and its repeat), and the list never held still long enough
# for «Download». /data/local/tmp is the shell's own directory: no provider sees it.
UIA_XML = '/data/local/tmp/uiaw.xml'


def uia_nodes(ctx) -> list:
    """every node of every window (uiautomator --windows, V2): [{'text', 'desc', 'rid', 'pkg', 'center'}]. The tool itself dies
    now and then while the windows change (G8; 11.12.2026: a NullPointerException of its childNafCheck) and leaves no
    whole dump: taken again, three times at most, each repeat counted (`uia_dump_repeated`); three dead ones give [] and
    are counted once more (`uia_dump_dead`: the callers' words when what they wait for never shows)"""
    for attempt in range(3):
        ctx.dev.shell(f'rm -f {UIA_XML}', check=False)
        ctx.dev.shell(f'timeout 30 uiautomator dump --windows {UIA_XML}', timeout=40, check=False)
        xml = ctx.dev.shell(f'cat {UIA_XML} 2>/dev/null', check=False)
        if '<node ' in xml and xml.rstrip().endswith('>'):
            break
        ctx.measure['uia_dump_repeated'] = ctx.measure.get('uia_dump_repeated', 0) + 1
        time.sleep(1)
    else:
        ctx.measure['uia_dump_dead'] = ctx.measure.get('uia_dump_dead', 0) + 1
        return []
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


def _tap_node(ctx, pred, what, timeout=10.0, still=False):
    """BR-564: the first DocumentsUI node `pred` takes, dumped again until it is there (≤ `timeout` s: a whole dump of a
    list still filling has no such node yet), each repeat counted (`docsui_redumps`); `still` (plan v3 Р1 п. 9): only
    once two dumps in a row show it at the same place. Tapped; returns the nodes of the dump it was found in"""
    t0, prev, dead0 = time.time(), None, ctx.measure.get('uia_dump_dead', 0)
    while True:
        nodes = _docs(uia_nodes(ctx))
        hit = [n for n in nodes if pred(n)]
        if hit and (not still or (prev is not None and prev == hit[0]['center'])):
            ctx.dev.tap(*hit[0]['center'])
            return nodes
        prev = hit[0]['center'] if hit else None
        if time.time() - t0 > timeout:
            raise HarnessError(f'DocumentsUI: no {what} within {timeout:.0f} s{_dead_words(ctx, dead0)}')
        ctx.measure['docsui_redumps'] = ctx.measure.get('docsui_redumps', 0) + 1
        time.sleep(0.7)


def _dead_words(ctx, dead0) -> str:
    """BR-667: '' when every dump of a wait was read, else how many uiautomator left unreadable — the screen was not
    seen, which a reader of the error must not take for «the screen had no such node»"""
    dead = ctx.measure.get('uia_dump_dead', 0) - dead0
    return f' (uiautomator died on {dead} dump(s) of the wait, three tries each: the screen was not read)' if dead else ''


def _to_download(ctx, nodes):
    """DocumentsUI to the device storage's Download (P1): «Show roots» → the root named `ro.product.model` → Download,
    unless the breadcrumbs end there already; returns the nodes of the last dump"""
    crumbs = [n['text'] for n in nodes if n['rid'].endswith('breadcrumb_text')]
    if crumbs[-1:] == ['Download'] and len(crumbs) >= 2:
        return nodes
    model = ctx.dev.shell('getprop ro.product.model', check=False).strip()
    _tap_node(ctx, lambda n: n['desc'] == 'Show roots', '«Show roots»')
    time.sleep(1.5)
    _tap_node(ctx, lambda n: n['text'] == model and n['rid'] == 'android:id/title', f'root «{model}»')
    time.sleep(2)
    _tap_node(ctx, lambda n: n['text'] == 'Download' and n['rid'] == 'android:id/title', 'folder Download')
    t0, dead0 = time.time(), ctx.measure.get('uia_dump_dead', 0)
    while True:
        time.sleep(1)
        nodes = _docs(uia_nodes(ctx))
        crumbs = [n['text'] for n in nodes if n['rid'].endswith('breadcrumb_text')]
        if crumbs[-1:] == ['Download']:
            return nodes
        if time.time() - t0 > 10:
            raise HarnessError(f'DocumentsUI: not in the device storage\'s Download ({crumbs}){_dead_words(ctx, dead0)}')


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
    _to_download(ctx, nodes)
    _tap_node(ctx, lambda n: n['text'] == 'SAVE', 'SAVE')


def open_in_download(ctx, name: str):
    """Ф7 (plan v3 Р1 п. 9): the system window of ACTION_OPEN_DOCUMENT — the device storage → Download → the file
    `name`, tapped once two dumps agree on its place"""
    nodes = []
    for _ in range(15):
        nodes = _docs(uia_nodes(ctx))
        if nodes:
            break
        time.sleep(1)
    else:
        raise HarnessError('DocumentsUI did not open for a file to open')
    _to_download(ctx, nodes)
    _tap_node(ctx, lambda n: n['text'] == name and n['rid'] == 'android:id/title', f'file «{name}»', still=True)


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


def place_files(ctx) -> list:
    """the files of Download whose documents the app holds a persisted read+write grant for (a file «Save manually» wrote
    there is none)"""
    from . import safety
    g = safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))
    return [n for n in sorted(downloads(ctx)) if g.get(safety.download_uri(n), 0) & 3 == 3]


def read_backup(ctx, name: str, where=DOWNLOAD) -> dict:
    """the pinned decoder's answer on the file `name` of the folder `where`"""
    return ctx.stand.decode(ctx.dev.adb('exec-out', f"cat '{where}/{name}'", check=False))


def state_record(answer: dict, channel_id: str):
    """(ctn, kind) of the state record of `channel_id` in a decoder's answer; None: the file has none"""
    return next(((s['ctn'], s['kind']) for s in answer.get('states') or [] if s['id'] == channel_id), None)


def state_row(its) -> dict:
    """the channel backup's row of the Channels tab: {'title' (None: no row), 'lines', 'buttons'}"""
    title = find(its, name='channelBackupStateTitle')
    lines = []
    if title:
        row = find(its, name='channelBackupStateRow')
        at = row[0] if row else title[0]
        lines = [it.get('text') for it in subtree(its, at) if it.get('text')]
    return {'title': its[title[0]].get('text') if title else None, 'lines': lines,
            'buttons': [its[i].get('text') for i in find(its, name='channelBackupStateButton')]}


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


# --- the opening window (BR-538: moved here from scenarios/s11.py, its steps unchanged; S13–S16 use them too) ---
DOCS_EMPTY = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'   # sha256 of no bytes


def has_place(ctx) -> bool:
    """a file of Download whose document the app holds a persisted grant for"""
    from . import safety
    g = safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))
    return any(g.get(safety.download_uri(n), 0) & 3 == 3 for n in downloads(ctx))


def ensure_place(ctx, timeout=30):
    """a written file place (inventory: «the place file written once»): none → one made on the page as in S10 («Yes»);
    then every file of Download holds bytes (a round wrote it) within `timeout`, else a harness error"""
    if not has_place(ctx):
        open_page(ctx)
        add_file(ctx, synced=True)
        leave_page(ctx)
    t0 = time.time()
    while time.time() - t0 < timeout:
        got = downloads(ctx)
        if got and DOCS_EMPTY not in got.values():
            return sorted(got)
        time.sleep(1)
    raise HarnessError(f'the place file was never written ({sorted(downloads(ctx))})')


def buttons(its, label):
    """the enabled buttons labelled `label`"""
    return [i for i in find(its, text=label) if 'Button' in its[i].get('class', '') and its[i].get('enabled', True)]


def button_states(its, label) -> list:
    """`enabled` of every M3Button labelled `label`, in tree order (a disabled one included); the bar around «Open
    Channel...» (TxDialogButtonBar, measured in smoke 10.12) carries the same text and is not counted"""
    return [bool(its[i].get('enabled', True)) for i in find(its, text=label)
            if its[i].get('class', '').startswith('M3Button')]


def tap_button(ctx, label, timeout=20):
    got = ctx.wait_for(lambda its: buttons(its, label) or None, timeout, step=0.5)
    if not got:
        raise HarnessError(f'no «{label}»')
    its = ctx.tree()
    ctx.tap_item(its[buttons(its, label)[-1]])


def uri_field(its):
    idx = [i for i, it in enumerate(its) if 'TextArea' in it.get('class', '') and
           it.get('placeholderText') == 'Paste or scan node uri/pubkey']
    return idx[0] if idx else None


def amount_field(its):
    idx = [i for i, it in enumerate(its) if it.get('placeholderText') == 'Amount' and 'TextField' in it.get('class', '')]
    return idx[0] if idx else None


def open_window(ctx):
    """Channels → Open Channel, the URI field shown"""
    leave_page(ctx)
    nav(ctx, 'Channels')
    tap_button(ctx, 'Open Channel')
    if not ctx.wait_for(lambda its: uri_field(its) is not None, 15):
        raise HarnessError('the Open Channel dialog has no URI field')


def type_connect(ctx, connect: str):
    """the connect string typed (digits `input text`, a–f Gboard taps, `@:.` `input text`), read back, ≤ 3 typings"""
    for attempt in range(3):
        its = ctx.tree()
        ctx.tap_item(its[uri_field(its)])
        time.sleep(1.2)
        kmap = gboard_keys(ctx)
        if attempt:
            for _ in range(len(connect) + 10):
                ctx.dev.tap(*kmap['Delete'])
                time.sleep(0.05)
        type_mixed(ctx, kmap, connect)
        time.sleep(1)
        its = ctx.tree()
        if (its[uri_field(its)].get('text') or '') == connect:
            if attempt:
                ctx.measure.setdefault('s11_retyped', 0)
                ctx.measure['s11_retyped'] += attempt
            break
    else:
        raise HarnessError('the connect string never arrived whole in 3 tries')
    ctx.dev.keyevent('4')                         # the keyboard down
    time.sleep(1)


def connect(ctx):
    tap_button(ctx, 'Connect')
    if not ctx.wait_for(lambda its: [i for i, it in enumerate(its) if (it.get('text') or '').startswith('Connected to')], 30):
        raise HarnessError('B not connected from the dialog')


def type_amount(ctx, sat: int):
    its = ctx.tree()
    a = amount_field(its)
    if a is None:
        raise HarnessError('the Open Channel dialog has no Amount field')
    ctx.tap_item(its[a])
    time.sleep(1)
    ctx.dev.input_text(str(sat))
    time.sleep(1)
    ctx.dev.keyevent('4')
    time.sleep(1)


def to_confirm(ctx):
    """«Open Channel...» → the fee dialog's «Open Channel» → «Open Lightning channel?» (its Yes is the caller's)"""
    tap_button(ctx, 'Open Channel...')
    tap_button(ctx, 'Open Channel')
    if not ctx.wait_for(lambda its: find(its, text='Open Lightning channel?'), 20):
        raise HarnessError('no «Open Lightning channel?»')


def open_dialog(ctx, connect_str: str, sat: int):
    """Channels → Open Channel → the connect string typed and read back → Connect → the amount → the fee dialog's
    «Open Channel» → «Open Lightning channel?» answered (its Yes is tapped by the caller, who watches what follows)"""
    open_window(ctx)
    type_connect(ctx, connect_str)
    connect(ctx)
    type_amount(ctx, sat)
    to_confirm(ctx)


def move_out(ctx, where: str) -> list:
    """every file of Download moved to `where` (the place's documents gone for their provider); returns their names"""
    names = sorted(downloads(ctx))
    ctx.dev.shell(f'mkdir -p {where} && mv {DOWNLOAD}/* {where}/', check=False)
    if downloads(ctx):
        raise HarnessError('the place files could not be moved out')
    return names


def move_back(ctx, where: str) -> list:
    ctx.dev.shell(f'mv {where}/* {DOWNLOAD}/', check=False)
    return sorted(downloads(ctx))


# --- the places sheet of the opening window's badge (BR-538, S13) ---
def add_file_in_sheet(ctx) -> str:
    """the badge's sheet «Where to keep the channel backup»: «A file you choose» → DocumentsUI → Download → SAVE →
    «Yes, it is copied» → «Done»; returns the new file's name (from the shell)"""
    before = set(downloads(ctx))
    if not ctx.wait_for(lambda its: find(its, name='channelBackupSheetFlick'), 15):
        raise HarnessError('the places sheet did not open from the badge')
    time.sleep(1)
    its = ctx.tree()
    row = find(its, name='channelBackupFileRow') or find(its, name='channelBackupAddFile')
    if not row:
        raise HarnessError('the places sheet has no file row')
    ctx.tap_item(its[row[0]])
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
    if not ctx.wait_for(lambda its: find(its, name='channelBackupLocalYes'), 15):
        raise HarnessError('no «phone’s memory» question in the sheet after the new file')
    its = ctx.tree()
    ctx.tap_item(its[find(its, name='channelBackupLocalYes')[0]])
    got = ctx.wait_for(lambda its: [i for i in find(its, name='channelBackupDone') if its[i].get('enabled')], 15)
    if not got:
        raise HarnessError('«Done» of the places sheet never enabled')
    its = ctx.tree()
    ctx.tap_item(its[[i for i in find(its, name='channelBackupDone') if its[i].get('enabled')][0]])
    if not ctx.wait_for(lambda its: not find(its, name='channelBackupSheetFlick'), 15):
        raise HarnessError('the places sheet did not close after «Done»')
    return new[0]


# --- a held opening (BR-538, S14–S16: the refusal of S11 as a step) ---
def connect_string(st) -> str:
    return f'{st.f1["b_node"]}@10.0.2.2:{st.f1["b_ln_port"]}'


def hold_opening(ctx, sat: int, moved: str) -> dict:
    """a written place (ensure_place), a block for a mempool an earlier run left, every file of Download moved to
    `moved`, the opening up to «Open Lightning channel?»; W1's unspent outpoints read (bitcoind's `w1watch`) right
    before «Yes»; «Yes»; the held opening PRODUCED (S11's E3): B lists exactly one new channel from W1 within 60 s,
    else a harness error. Returns {'snapshot', 'point', 'txid' (its funding), 'names' (the files moved), 'mined'}"""
    from . import safety
    st = ctx.stand
    ensure_place(ctx)
    mined = safety.quiet_mempool()
    known = safety.b_points(st)
    names = move_out(ctx, moved)
    open_dialog(ctx, connect_string(st), sat)
    snapshot = st.w1_unspent()
    tap_button(ctx, 'Yes')
    held, t0 = [], time.time()
    while time.time() - t0 < 60 and not held:
        held = sorted(safety.b_points(st) - known)
        time.sleep(0.5)
    if len(held) != 1:
        raise HarnessError(f'B lists {len(held)} new channels from W1 after the opening (the held one not produced)')
    return {'snapshot': snapshot, 'point': held[0], 'txid': held[0].split(':')[0], 'names': names, 'mined': mined}


def gate_window(its) -> dict:
    """the progress window of a held opening: {'title': «Backup not saved» shown, 'ask': «Did you send the backup?»
    shown, 'lines': the gate's lines, 'buttons': the gate's buttons, in order}"""
    from . import safety
    return {'title': bool(find(its, text=safety.FAILED_TITLE)), 'ask': bool(find(its, text=safety.ASK_TITLE)),
            'lines': [its[i].get('text') for i in find(its, name='channelGateLine')],
            'buttons': [its[i].get('text') for i in find(its, name='channelGateButton')]}


def wait_failed_window(ctx, txid: str, timeout=45, settle=3.0, hold=0.0) -> dict:
    """polls the window until «Backup not saved» with its three buttons, or «Success!», or the timeout, then `settle`
    seconds more (a held opening stays held; a gate that would still send gets the time to — the window is read again at
    the end), and `hold` seconds in all at least (BR-454 note (1): past the gate's own timer); the funding txid is looked up in bitcoind at every poll. Returns {'window', 'ever' (where the funding was
    first seen, None: never), 'seconds' (to the first sight)}"""
    from . import safety
    t0, ever, w, seen = time.time(), None, None, None
    while time.time() - t0 < max(timeout, hold) or (seen is not None and time.time() - seen < settle):
        its = ctx.tree()
        w = gate_window(its)
        ever = ever or safety.funding_seen(txid)
        if seen is None and ((w['title'] and w['buttons'] == safety.DECIDE_BUTTONS) or find(its, text='Success!')):
            seen = time.time()
        if seen is not None and time.time() - seen >= settle and time.time() - t0 >= hold:
            break
        time.sleep(0.5)
    return {'window': w, 'ever': ever, 'seconds': round((seen or time.time()) - t0, 1)}


def tap_gate_button(ctx, label, name='channelGateButton', timeout=20):
    got = ctx.wait_for(lambda its: [i for i in find(its, name=name) if its[i].get('text') == label
                                    and its[i].get('enabled', True)] or None, timeout, step=0.5)
    if not got:
        raise HarnessError(f'no «{label}» ({name})')
    its = ctx.tree()
    idx = [i for i in find(its, name=name) if its[i].get('text') == label and its[i].get('enabled', True)]
    ctx.tap_item(its[idx[-1]])


def close_window(ctx):
    """the progress window's Ok / Close, if one is there"""
    for label in ('Ok', 'Close'):
        if buttons(ctx.tree(), label):
            tap_button(ctx, label)
            return label
    return None


# --- a channel B opens to the app (BR-553, S19, S20; here, not in s19.py: a proof of S20 hashes emutest/, not S19's file) ---
B_OPENS_BTC = '0.02'
B_COINS_SAT = 3_000_000
INCOMING_NOTE_S = 30


def connect_and_leave(ctx):
    """the window's Connect to B, then HOME; returns the device's clock read right before it"""
    from . import away
    open_window(ctx)
    type_connect(ctx, connect_string(ctx.stand))
    connect(ctx)
    if not ctx.stand.b.has_peer(ctx.stand.f1['w1_node']):
        raise HarnessError('B does not list W1 among its peers after «Connected to …»')
    since = away.device_ms(ctx)
    ctx.dev.keyevent('3')
    return since


def incoming(ctx, since: int) -> dict:
    """B opens the channel to the app that was just left, and the shade is polled for id 1 (≤ INCOMING_NOTE_S)"""
    from . import away, safety
    st = ctx.stand
    known = safety.b_points(st)
    got = st.b.open_channel(st.f1['w1_node'], B_OPENS_BTC)
    notes, t0 = [], time.time()
    while not got['error'] and time.time() - t0 < INCOMING_NOTE_S:
        notes = away.shade(ctx)
        if any(n['id'] == safety.INCOMING_ID and (n['when'] or 0) >= since for n in notes):
            break
        time.sleep(1)
    cid = next((c['channel_id'] for c in st.b.call('list_channels') if c['channel_point'] == got['point']), None)
    return {'error': got['error'], 'notes': notes or away.shade(ctx), 'since': since, 'known': known, 'channel_id': cid}


def reopen(ctx):
    """the app opened again on its opening window; Back to Home"""
    from . import away
    away.come_back(ctx)
    leave_page(ctx)
