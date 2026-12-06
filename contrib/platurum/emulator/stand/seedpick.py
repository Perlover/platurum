"""Platurum (BR-459, plan v2 D8' + re-check E14): the stand's invented seed, chosen so that none of its words is a word
the app can show. The evidence redaction masks every word of the run's seed wherever it appears (BR-458 review R3); a
seed word that is also a screen label (BR-458 review B, finding 3: «Open», «wallet», …) would mask that label and drop
the failing check's screenshot. So the stand draws REF's own seeds until none of its words is in the denylist:

  BIP39 ∩ the words of the interface strings of REF —
    QML (`electrum/gui/qml/**/*.qml`, regex): the text of `qsTr(…)` and the TEXT argument of `qsTranslate(ctx, text)`;
    Python (`electrum/gui/qml/**/*.py`, `electrum/*.py`, `ast`): the whole first argument of `_(…)` and both
    arguments of `ngettext(…)` — implicit concatenation, triple quotes and the constant parts of f-strings included;
  ∪ the words of the invented node aliases of the stand's gossip db (stand/mkgossip.py ALIASES, imported).

Run in the stand image with REF's tree at /ref:  python3 -I seedpick.py <ref root> <out file>
It writes the seed as the CLI's `make_seed` prints it (a JSON string) and prints the size of the denylist and the
number of draws (never a word).
"""
import ast
import glob
import json
import os
import re
import sys

BOUND = 5000                       # draws; P(no seed passes in BOUND draws) is below 1e-200 for the measured denylist
_WORD = re.compile(r'[A-Za-z]+')
_S = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
_QSTR = re.compile(r'qsTr\(\s*' + _S)
_QSTRANSLATE = re.compile(r'qsTranslate\(\s*' + _S + r'\s*,\s*' + _S)


def load_wordlist(path: str) -> frozenset:
    with open(path, encoding='utf-8') as f:
        return frozenset(w.strip().lower() for w in f if w.strip())


def qml_texts(source: str) -> list:
    """the texts of qsTr(…) and the text argument of qsTranslate(ctx, …)"""
    out = []
    for m in _QSTR.finditer(source):
        out.append(m.group(1) if m.group(1) is not None else m.group(2))
    for m in _QSTRANSLATE.finditer(source):
        out.append(m.group(3) if m.group(3) is not None else m.group(4))
    return out


def _const_text(node) -> str:
    """a string constant (implicit concatenation is one Constant already) or the constant parts of an f-string"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ' '.join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return ''


def py_texts(source: str) -> list:
    """the first argument of _(…) and both arguments of ngettext(…), by the syntax tree"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id == '_' and node.args:
            out.append(_const_text(node.args[0]))
        elif node.func.id == 'ngettext':
            out += [_const_text(a) for a in node.args[:2]]
    return [t for t in out if t]


def interface_texts(ref_root: str) -> list:
    texts = []
    for path in sorted(glob.glob(os.path.join(ref_root, 'electrum', 'gui', 'qml', '**', '*.qml'), recursive=True)):
        with open(path, encoding='utf-8', errors='replace') as f:
            texts += qml_texts(f.read())
    pys = sorted(set(glob.glob(os.path.join(ref_root, 'electrum', 'gui', 'qml', '**', '*.py'), recursive=True))
                 | set(glob.glob(os.path.join(ref_root, 'electrum', '*.py'))))
    for path in pys:
        with open(path, encoding='utf-8', errors='replace') as f:
            texts += py_texts(f.read())
    return texts


def denylist(ref_root: str, wordlist, extra_texts=()) -> frozenset:
    words = set()
    for t in list(interface_texts(ref_root)) + list(extra_texts):
        words |= {w.lower() for w in _WORD.findall(t)}
    return frozenset(words & set(wordlist))


def choose(draw, deny, bound=BOUND):
    """the first drawn seed with no word in `deny`; returns (seed, draws). `draw()` returns a seed string."""
    for n in range(1, bound + 1):
        seed = draw()
        if not any(w.lower() in deny for w in seed.split()):
            return seed, n
    raise RuntimeError(f'no seed without a denylisted word in {bound} draws')


def main(ref_root, out):
    sys.path.insert(0, ref_root)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mkgossip                                    # noqa: E402 (sets REF's regtest constants; the aliases)
    from electrum.mnemonic import Mnemonic             # noqa: E402
    wl = load_wordlist(os.path.join(ref_root, 'electrum', 'wordlist', 'english.txt'))
    deny = denylist(ref_root, wl, [a[0] for a in mkgossip.ALIASES])
    m = Mnemonic('en')
    seed, n = choose(lambda: m.make_seed(seed_type='segwit'), deny)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(json.dumps(seed) + '\n')
    print(f'seedpick: denylist {len(deny)} words, seed after {n} draw(s)')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
