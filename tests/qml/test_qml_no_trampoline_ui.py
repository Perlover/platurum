"""Platurum, track trampoline-ui (BR-192): the app shows no trampoline — no setting, no text, no window, no label —
while the core keeps its trampoline code (the owner's decision of 25.11: «вырезаем из интерфейса, оставляем в ядре»).

The mobile slice is what the APK shows: electrum/gui/qml/components_m3/**, electrum/plugins/*/qml_m3/** and
electrum/gui/qml/*.py (the same rule as the catalogue's MOBILE_RE). The word is matched as /trampolin/i, which also
takes the German «Trampolin».

Linters (they read product sources and the catalogue as TEXT; never cited as behaviour coverage):
- TestGuard G1: the real extractor of the catalogue (i18n_tool.build_template over the tree) finds no msgid or
  msgid_plural of the mobile slice with the word. G2: the same over the committed template platurum.pot (the catalogue
  is not behind the code). G3: no mobile QML/JS assigns `Config.useGossip =`. G4 (a second implementation, not the
  extractor): every string literal of the mobile files with the word — QML/JS by a small tokenizer outside comments,
  Python by `ast` outside docstrings — is one of the listed code keys, each in its file, none of them shown as a text.
  G6: no mobile QML/JS reads the identifiers of the removed interface, and no mobile file names NETWORK_OFFLINE.
  G7: no shown translation (not obsolete, not fuzzy) of a mobile key in po/<lang>.po carries the term for trampoline
  in any of the 34 languages (TERM: the target words of the trampoline rows of glossary/<lang>.md, written here by
  hand).
- TestStartOrder (E4 of the plan check): in main.qml's Component.onCompleted every Daemon.loadWallet( sits in a block
  where Daemon.startNetwork() came first (the network, and with the map setting the map, exists before any wallet —
  the core reports its trampoline codes only without a map); the other Daemon.loadWallet( calls of the mobile QML
  are the listed ones (a wallet the user opens later, by hand). The exit (the map gone at network.stop, in
  daemon.stop(), which ends the GUI's main loop first) has no cell: unfalsifiable by a cell, because the claim is that
  no frame is drawn once that loop is over.
Behaviour:
- TestShownDescriptions G5 (+ E8): the descriptions the mobile QML shows through Config.shortDescFor/longDescFor and
  Config.getTranslatedMessage — read from the real SimpleConfig variables and the real platurum_messages.message —
  carry no word; the keys are the listed ones, literal arguments only.
"""
import ast
import glob
import os
import re
import unittest

from electrum.simple_config import SimpleConfig

from ..i18n_fixtures import TOOL, ROOT

WORD = re.compile(r'trampolin', re.IGNORECASE)
# the term in the 34 languages, by hand from the glossaries' trampoline rows (Latin: trampolin(e/o/a/ă), trampolín,
# trampolim; ar, fa, bg/ky/ru, uk, hy, ja, ta, zh_CN, zh_TW)
TERM = re.compile(r'trampol[ií]|ترامبولين|ترامپولین|трамплин|трамплін|տրամպլին|トランポリン|டிராம்போலின்|蹦床|彈跳床',
                  re.IGNORECASE)
M3 = 'electrum/gui/qml/components_m3'

# the code keys that keep the word in a mobile string literal: (file, literal) -> count; none is shown as a text
CODE_KEYS = {
    # the core's n/a code of a channel it freezes for sending without the map: shown as «n/a (frozen)» (plan D4)
    (M3 + '/ChannelDetailsPage.qml', 'trampoline'): 1,
    # the role name of the channel list model (upstream; the QML no longer reads it)
    ('electrum/gui/qml/qechannellistmodel.py', 'is_trampoline'): 2,
    # channel_field_code: the core's reason 'tramp' -> the page's code 'trampoline' (the Python mirror of the core)
    ('electrum/gui/qml/qewallet.py', 'trampoline'): 1,
}

# identifiers of the removed interface (G6)
REMOVED = re.compile(r'is_trampoline|trampolineNodeNames|trampolineOnWarning|TrampolineFrozenInGossipMode|'
                     r'_trampolineNode|\.trampoline\b')


def _rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def mobile_files(exts):
    out = []
    for pattern in (M3 + '/**/*', 'electrum/plugins/*/qml_m3/**/*'):
        out += [p for p in glob.glob(os.path.join(ROOT, pattern), recursive=True) if p.endswith(exts)]
    if '.py' in exts:
        out += glob.glob(os.path.join(ROOT, 'electrum/gui/qml/*.py'))
    return sorted(out)


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


_REGEX_BEFORE = set('(,=:[!&|?{};+-*%<>~^') | {''}


def split_js(src):
    """(code without comments and strings, [string literals]) of a QML/JS source: comments //, /* */; strings '...',
    "...", `...` with escapes; a `/` after an operator or an opening bracket starts a regular expression literal"""
    code, strings = [], []
    i, n = 0, len(src)
    last = ''
    while i < n:
        c = src[i]
        if src.startswith('//', i):
            j = src.find('\n', i)
            i = n if j < 0 else j
            continue
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in '\'"`':
            j, buf = i + 1, []
            while j < n and src[j] != c:
                if src[j] == '\\' and j + 1 < n:
                    buf.append(src[j:j + 2])
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            strings.append(''.join(buf))
            code.append('""')
            i, last = j + 1, '"'
            continue
        if c == '/' and last in _REGEX_BEFORE:
            j = i + 1
            while j < n and src[j] not in '/\n':
                j += 2 if src[j] == '\\' else 1
            code.append('/re/')
            i, last = j + 1, '/'
            continue
        code.append(c)
        if not c.isspace():
            last = c
        i += 1
    return ''.join(code), strings


def py_literals(src):
    """the str constants of a Python source, docstrings (and other bare string statements) left out"""
    tree = ast.parse(src)
    bare = {id(node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in bare]


def _mobile(e):
    return 'mobile' in TOOL.slices_of(e)


class TestGuard(unittest.TestCase):
    """linter: G1-G4, G6, G7 read product sources and the catalogue as text"""

    @classmethod
    def setUpClass(cls):
        cls.template, _stats = TOOL.build_template(ROOT, TOOL.load_rules(ROOT))

    def test_g1_no_mobile_msgid_from_the_code(self):
        hits = [(e.ctx, e.id, e.refs) for e in self.template.values() if _mobile(e)
                and any(WORD.search(t or '') for t in (e.id, e.id_plural))]
        self.assertEqual([], hits)

    def test_g2_no_mobile_msgid_in_the_catalogue(self):
        _h, pot = TOOL.parse_po(TOOL.pot_path(ROOT))
        mobile = [e for e in pot if not e.obsolete and _mobile(e)]
        self.assertGreater(len(mobile), 1000)   # the catalogue was read: its mobile slice, not an empty list
        hits = [(e.ctx, e.id) for e in mobile if any(WORD.search(t or '') for t in (e.id, e.id_plural))]
        self.assertEqual([], hits)

    def test_g3_qml_never_writes_the_map_setting(self):
        hits = []
        for path in mobile_files(('.qml', '.js')):
            code, _strings = split_js(_read(path))
            hits += [_rel(path)] * len(re.findall(r'Config\.useGossip\s*=(?!=)', code))
        self.assertEqual([], hits)

    def test_g4_literals_with_the_word_are_the_code_keys(self):
        found = {}
        for path in mobile_files(('.qml', '.js', '.py')):
            src = _read(path)
            strings = py_literals(src) if path.endswith('.py') else split_js(src)[1]
            for s in strings:
                if WORD.search(s):
                    key = (_rel(path), s)
                    found[key] = found.get(key, 0) + 1
        self.assertEqual(CODE_KEYS, found)

    def test_g6_no_reader_of_the_removed_interface(self):
        hits = []
        for path in mobile_files(('.qml', '.js')):
            code, _strings = split_js(_read(path))
            hits += [(_rel(path), m.group(0)) for m in REMOVED.finditer(code)]
        for path in mobile_files(('.qml', '.js', '.py')):
            if 'NETWORK_OFFLINE' in _read(path):
                hits.append((_rel(path), 'NETWORK_OFFLINE'))
        self.assertEqual([], hits)

    def test_g7_no_shown_translation_with_the_word(self):
        mobile_keys = {k for k, e in self.template.items() if _mobile(e)}
        po_files = sorted(glob.glob(os.path.join(TOOL.po_dir(ROOT), '*.po')))
        self.assertEqual(34, len(po_files))
        hits = []
        for path in po_files:
            lang = os.path.basename(path)[:-3]
            shown = [e for e in TOOL.parse_po(path)[1] if e.key in mobile_keys and not e.obsolete and e.translated()]
            self.assertGreater(len(shown), 100, lang)   # the language file was read
            hits += [(lang, e.ctx, e.id, t) for e in shown for t in e.strs.values() if TERM.search(t)]
        self.assertEqual([], hits)


class TestStartOrder(unittest.TestCase):
    """linter (E4): reads main.qml and the mobile QML as text"""

    def test_network_starts_before_any_wallet_at_start(self):
        src, _strings = split_js(_read(os.path.join(ROOT, M3, 'main.qml')))
        head = src.index('Component.onCompleted: {\n        coverTimer.start()')
        start = src.index('{', head)
        depth, end = 0, None
        for j in range(start, len(src)):
            depth += {'{': 1, '}': -1}.get(src[j], 0)
            if depth == 0:
                end = j
                break
        block = src[start:end + 1]
        opened = []   # positions of the open braces, per position: its chain of enclosing blocks
        chain_at = {}
        for j, c in enumerate(block):
            if c == '{':
                opened.append(j)
            elif c == '}':
                opened.pop()
            chain_at[j] = tuple(opened)
        loads = [m.start() for m in re.finditer(r'Daemon\.loadWallet\(', block)]
        starts = [m.start() for m in re.finditer(r'Daemon\.startNetwork\(\)', block)]
        self.assertEqual((3, 2), (len(loads), len(starts)))
        for p in loads:
            # a startNetwork() before it, whose block encloses this call
            ok = [s for s in starts if s < p and chain_at[s][-1] in chain_at[p]]
            self.assertTrue(ok, block[max(0, p - 300):p + 40])
        # the other calls: a wallet the user opens by hand, after the start
        others = {}
        for path in mobile_files(('.qml', '.js')):
            code, _s = split_js(_read(path))
            n = len(re.findall(r'Daemon\.loadWallet\(', code))
            if _rel(path) == M3 + '/main.qml':
                n -= len(loads)
            if n:
                others[_rel(path)] = n
        self.assertEqual({M3 + '/Wallets.qml': 3, M3 + '/OpenWalletDialog.qml': 2, M3 + '/main.qml': 1}, others)


class TestShownDescriptions(unittest.TestCase):
    """G5 and E8: what the QML shows of the shared descriptions and messages, from the real objects"""

    def _calls(self, name):
        """the literal keys of every call Config.<name>(...) of the mobile QML/JS (a call may choose between literals,
        `a ? 'K1' : 'K2'`); a call with no literal key at all fails"""
        keys = []
        for path in mobile_files(('.qml', '.js')):
            src = _read(path)
            for m in re.finditer(r'Config\.%s\(' % name, src):
                depth, j = 1, m.end()
                while depth:
                    depth += {'(': 1, ')': -1}.get(src[j], 0)
                    j += 1
                found = re.findall(r"'(\w+)'", src[m.end():j - 1])
                self.assertTrue(found, (_rel(path), src[m.start():j]))
                keys += found
        return set(keys)

    def test_g5_config_descriptions(self):
        keys = self._calls('shortDescFor') | self._calls('longDescFor')
        self.assertEqual({'WALLET_COIN_CHOOSER_OUTPUT_ROUNDING', 'WALLET_FREEZE_REUSED_ADDRESS_UTXOS',
                          'LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS'}, keys)
        for key in keys:
            cv = getattr(SimpleConfig, key)
            for text in (cv.get_short_desc(), cv.get_long_desc()):
                self.assertIsNone(WORD.search(text or ''), (key, text))

    def test_e8_translated_messages(self):
        from electrum.gui.qml import platurum_messages
        keys = self._calls('getTranslatedMessage')
        self.assertEqual({'MSG_CONNECTMODE_' + k for k in (
            'SERVER_HELP', 'NODES_HELP', 'AUTOCONNECT', 'AUTOCONNECT_HELP', 'MANUAL', 'MANUAL_HELP', 'ONESERVER',
            'ONESERVER_HELP')} | {'MSG_REVERSE_SWAP_FUNDING_MEMPOOL', 'MSG_FORWARD_SWAP_FUNDING_MEMPOOL'}, keys)
        for key in keys:
            text = platurum_messages.message(key)
            self.assertTrue(text)
            self.assertIsNone(WORD.search(text), (key, text))


if __name__ == '__main__':
    unittest.main()
