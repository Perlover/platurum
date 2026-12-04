#!/usr/bin/env python3
"""The fork's translation catalog: template, language files, checks, statistics, compiled .mo.

usage: i18n_tool.py [--root ROOT] COMMAND [options]

  all --upstream DIR [--check] [--upstream-commit SHA]
                         extract + merge + check + stats: the one command (contrib/platurum/locale/update.sh runs it
                         in Docker, without network). --check writes nothing and exits with a bit mask (see CHECK BITS)
  extract                write contrib/platurum/locale/platurum.pot from the code (Python _()/ngettext(), Material 3
                         QML and the plugins' qml_m3 qsTr()/qsTranslate()), with file:line references
  merge                  update contrib/platurum/locale/po/<lang>.po from the template (written WITHOUT #: references:
                         they live in the template only, so line moves in the code do not touch 34 files): new entries
                         added, vanished ones marked obsolete (#~), a vanished translated entry with a near match in the
                         new template becomes that entry's fuzzy translation (#| previous msgid) and is reported as stale
  check [--upstream DIR] the fork's catalogs (errors -> exit 1, warnings printed); with --upstream also Electrum's
                         catalogs: the entries the format rule refuses (listed per language, and proven refused by the
                         real loader), the entries the new rule admits that the old one refused, every pin of the fork
                         with Electrum's current text, the fork entries over an accepted Electrum translation
  stats --upstream DIR   untranslated strings per language and slice (mobile / shared / all), counting BOTH catalogs,
                         asked from the real loader (electrum/i18n.py) under the key the app asks
  compile [--out DIR] [--strict]
                         po/<lang>.po -> <out>/<lang>/LC_MESSAGES/platurum.mo (default out: electrum/platurum_locale);
                         --strict: refuse (exit 1) if the fork's catalogs have errors

The translation workflow (sheets are JSON lines; a writer edits a sheet, never a .po):
  export --upstream DIR --lang L --what untranslated|review|money|classify --out FILE [--skip FILE]
                         a sheet of the slice mobile + shared: what neither catalog translates / what Electrum or the
                         fork serves now (review) / the served text of every money entry with its sha256 (money) /
                         the keys without a row in money-review/keys.tsv (classify). Every row carries a token (8 hex
                         of sha256 of "msgctxt\\x04msgid") that import compares instead of the retyped msgid.
  import --upstream DIR --lang L SHEET [--refused FILE]
                         writes the fork entries of a translated sheet into po/L.po, refusing row by row (unknown token,
                         another language, the format rule, the number of forms, an empty form, a line break at an edge
                         that differs from the source, a key without a row in keys.tsv, a key that Electrum translates
                         now and overrides.tsv does not list)
  revert --lang L TOKENS clears the fork entries of the listed keys (back to Electrum's text) and their overrides rows
  override --lang L --reason ru-review|flip|pin|kept-over-electrum|term-review --ref TEXT TOKENS
                         lists keys whose accepted Electrum translation the fork may replace (overrides.tsv);
                         term-review: a second reader found Electrum's word for a term misleading in that language,
                         the fork says the language's word everywhere (glossary/<lang>.md records it)
  classify --upstream DIR (--regex | SHEET)
                         money-review/keys.tsv: --regex marks money=1 the slice keys MONEY_RE matches; SHEET imports a
                         classification sheet (rows: token, money 0/1, referent, reason)
  money-record --lang L VERDICTS
                         money-review/<lang>.tsv from a judge's verdicts (the sha comes from the export sheet, never
                         recomputed here)

CHECK BITS (all --check, i.e. update.sh --check; nothing is written, the tree may be read-only):
  1   the template or a language file lags behind the code (line numbers of #: are not compared, the referenced
      files are), the fork catalogs have errors, or a refused Electrum translation would be shown -> blocks a merge
  2   a money text the fork decides (or Electrum's after a fork entry was removed) is shown without an OK row of the
      money check (money-review/<lang>.tsv), or any shown money text whose last verdict there is FLIP / DOUBT -> blocks
  4   a money text from Electrum (a new key, or a submodule bump) is shown without an OK row -> does not block: a
      board item, re-check the money texts
  8   a key of the slice is shown translated but has no row in money-review/keys.tsv -> blocks (classify it)
  16  fork entries over an accepted Electrum translation differ from overrides.tsv at the recorded Electrum commit
      (money-review/electrum-commit; at another commit they are listed as a board item), or fork entries "X" and
      "X|" disagree -> blocks
  32  a key the recorded state shows translated in a language (money-review/translated-keys.tsv, written by
      record-commit) is shown in English there now: a lost translation -> blocks at the recorded Electrum commit
      (at another commit it is listed as a board item)
  64  (alone) refused: --upstream DIR is not the catalog of the tree's submodule commit (DIR/COMMIT)
record-commit --upstream DIR --upstream-commit SHA
                         writes money-review/electrum-commit = SHA and money-review/translated-keys.tsv (the keys of
                         the slice and the languages that show them translated), refused unless the check gives none
                         of 2, 4, 8, 16, 32

extract/merge/check(fork)/compile use the standard library only (they run in the APK build container); stats, export,
import, classify and the Electrum part of check import electrum (they run in the test image).
--upstream DIR is the directory holding <lang>/electrum.po of Electrum's catalog (the electrum/locale submodule).
Running the app from git without `compile` is a developer mode: electrum/platurum_locale is git-ignored, so the fork's
catalog (its translations and pins) is absent there and only Electrum's translations show.
"""

import argparse
import ast
import bisect
import difflib
import gettext
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import sys
import tempfile
from collections import Counter, OrderedDict

DOMAIN = 'platurum'
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))

# gettext's standard Plural-Forms per selectable language (electrum/i18n.py `languages`, without '' and en_UK)
PLURAL_FORMS = OrderedDict([
    ('ar_SA', 'nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);'),
    ('bg_BG', 'nplurals=2; plural=(n != 1);'),
    ('cs_CZ', 'nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;'),
    ('da_DK', 'nplurals=2; plural=(n != 1);'),
    ('de_DE', 'nplurals=2; plural=(n != 1);'),
    ('el_GR', 'nplurals=2; plural=(n != 1);'),
    ('eo_UY', 'nplurals=2; plural=(n != 1);'),
    ('es_ES', 'nplurals=2; plural=(n != 1);'),
    ('fa_IR', 'nplurals=2; plural=(n > 1);'),
    ('fr_FR', 'nplurals=2; plural=(n > 1);'),
    ('hu_HU', 'nplurals=2; plural=(n != 1);'),
    ('hy_AM', 'nplurals=2; plural=(n > 1);'),
    ('id_ID', 'nplurals=1; plural=0;'),
    ('it_IT', 'nplurals=2; plural=(n != 1);'),
    ('ja_JP', 'nplurals=1; plural=0;'),
    ('ky_KG', 'nplurals=2; plural=(n != 1);'),
    ('lv_LV', 'nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n != 0 ? 1 : 2);'),
    ('nb_NO', 'nplurals=2; plural=(n != 1);'),
    ('nl_NL', 'nplurals=2; plural=(n != 1);'),
    ('pl_PL', 'nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);'),
    ('pt_BR', 'nplurals=2; plural=(n > 1);'),
    ('pt_PT', 'nplurals=2; plural=(n != 1);'),
    ('ro_RO', 'nplurals=3; plural=(n==1 ? 0 : (n==0 || (n%100 > 0 && n%100 < 20)) ? 1 : 2);'),
    ('ru_RU', 'nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);'),
    ('sk_SK', 'nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;'),
    ('sl_SI', 'nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 : n%100==3 || n%100==4 ? 2 : 3);'),
    ('sv_SE', 'nplurals=2; plural=(n != 1);'),
    ('ta_IN', 'nplurals=2; plural=(n != 1);'),
    ('th_TH', 'nplurals=1; plural=0;'),
    ('tr_TR', 'nplurals=2; plural=(n != 1);'),
    ('uk_UA', 'nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);'),
    ('vi_VN', 'nplurals=1; plural=0;'),
    ('zh_CN', 'nplurals=1; plural=0;'),
    ('zh_TW', 'nplurals=1; plural=0;'),
])

# where the template takes its strings from (relative to the root)
PY_GLOB = 'electrum/**/*.py'
PY_EXCLUDE = ('electrum/locale/', 'electrum/platurum_locale/')
QML_GLOBS = ('electrum/gui/qml/components_m3/**/*.qml', 'electrum/plugins/*/qml_m3/**/*.qml')

# slices: a template entry belongs to a slice if one of its references does
MOBILE_RE = re.compile(r'^electrum/(gui/qml/components_m3/|plugins/[^/]+/qml_m3/|gui/qml/[^/]+\.py$)')
DESKTOP_RE = re.compile(r'^electrum/(gui/qt/|plugins/[^/]+/qt(\.py$|/))')
SLICES = ('mobile', 'shared', 'all')

# an entry is on a money path if its English mentions one of these (the newly admitted list; the first step of the
# money classification, money-review/keys.tsv: a match is money=1, every other key of the slice is read by a person)
MONEY_RE = re.compile(r'\b(amount|amounts|sat|sats|satoshis?|btc|bitcoins?|fees?|feerate|pay|paid|unpaid|payment|'
                      r'payments|send|sending|sent|receive|received|receiving|balance|funds?|invoice|invoices|spend|'
                      r'spent|withdraw\w*|swap|swaps|change|price|cost|capacity|reserve|less|more|minimum|maximum|max|'
                      r'min|value|dust|liquidity|incoming|outgoing|inbound|outbound|refund\w*|deduct\w*|insufficient|'
                      r'exceed\w*|at least|frozen|freeze|unfreeze|total|rate)\b', re.I)


def die(msg):
    print(f'i18n_tool: ERROR: {msg}', file=sys.stderr)
    sys.exit(1)


def load_rules(root):
    """electrum/i18n_rules.py, loaded by path (standard library only; no electrum package needed)"""
    path = os.path.join(root, 'electrum', 'i18n_rules.py')
    spec = importlib.util.spec_from_file_location('platurum_i18n_rules', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ============================================================================ PO files

_PO_ESC = {'n': '\n', 't': '\t', '"': '"', '\\': '\\', 'r': '\r', 'a': '\a', 'b': '\b', 'f': '\f', 'v': '\v'}


def _unquote(s):
    s = s.strip()
    if not (len(s) >= 2 and s[0] == '"' and s[-1] == '"'):
        raise ValueError(f'not a quoted string: {s!r}')
    s = s[1:-1]
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s):
            out.append(_PO_ESC.get(s[i + 1], '\\' + s[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return ''.join(out)


class Entry:
    __slots__ = ('ctx', 'id', 'id_plural', 'strs', 'flags', 'refs', 'prev_id', 'obsolete', 'comments')

    def __init__(self, ctx=None, id=None, id_plural=None):
        self.ctx = ctx
        self.id = id
        self.id_plural = id_plural
        self.strs = {}  # index -> text (index 0 only for a singular entry)
        self.flags = []
        self.refs = []
        self.prev_id = None
        self.obsolete = False
        self.comments = []  # '#.' lines

    @property
    def key(self):
        return (self.ctx, self.id)

    @property
    def is_plural(self):
        return self.id_plural is not None

    def translated(self):
        """all forms non-empty and not fuzzy"""
        if 'fuzzy' in self.flags or not self.strs:
            return False
        return all(v != '' for v in self.strs.values())

    def any_text(self):
        return any(v != '' for v in self.strs.values())


def parse_po(path):
    entries = []
    cur = None
    field = None

    def flush():
        nonlocal cur
        if cur is not None and cur.id is not None:
            entries.append(cur)
        cur = None

    with open(path, encoding='utf-8') as f:
        for lineno, line in enumerate(f, 1):
            line = line.rstrip('\n')
            obsolete = line.startswith('#~')
            if obsolete:
                line = line[2:].lstrip()
                if line.startswith('|'):  # '#~|' previous of an obsolete entry
                    line = '#' + line
            if not line.strip():
                flush()
                field = None
                continue
            if line.startswith('#'):
                if cur is not None and cur.id is not None:
                    flush()
                if cur is None:
                    cur = Entry()
                if line.startswith('#,'):
                    cur.flags += [x.strip() for x in line[2:].split(',') if x.strip()]
                elif line.startswith('#:'):
                    cur.refs += line[2:].split()
                elif line.startswith('#|'):
                    m = re.match(r'#\|\s*msgid\s+(".*")$', line)
                    if m:
                        cur.prev_id = _unquote(m.group(1))
                        field = ('prev_id',)
                    elif line[2:].strip().startswith('"') and field == ('prev_id',):
                        cur.prev_id += _unquote(line[2:].strip())
                elif line.startswith('#.'):
                    cur.comments.append(line[2:].strip())
                continue
            m = re.match(r'(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s+(".*")$', line)
            if m:
                kw = m.group(1)
                if cur is not None and cur.id is not None and kw in ('msgctxt', 'msgid'):
                    flush()
                if cur is None:
                    cur = Entry()
                cur.obsolete = cur.obsolete or obsolete
                val = _unquote(m.group(3))
                if kw == 'msgctxt':
                    cur.ctx = val
                    field = ('ctx',)
                elif kw == 'msgid':
                    cur.id = val
                    field = ('id',)
                elif kw == 'msgid_plural':
                    cur.id_plural = val
                    field = ('id_plural',)
                else:
                    idx = int(m.group(2)) if m.group(2) else 0
                    cur.strs[idx] = val
                    field = ('strs', idx)
                continue
            if line.startswith('"') and cur is not None and field:
                val = _unquote(line)
                if field[0] == 'strs':
                    cur.strs[field[1]] += val
                elif field[0] == 'prev_id':
                    cur.prev_id += val
                else:
                    setattr(cur, field[0], getattr(cur, field[0]) + val)
                continue
            raise ValueError(f'{path}:{lineno}: cannot parse line {line!r}')
    flush()
    header = None
    rest = []
    for e in entries:
        if e.id == '' and e.ctx is None and header is None and not e.obsolete:
            header = e
        else:
            rest.append(e)
    return header, rest


def parse_header(text):
    out = OrderedDict()
    for ln in text.split('\n'):
        if ':' in ln:
            k, v = ln.split(':', 1)
            out[k.strip()] = v.strip()
    return out


def _quote(s):
    return '"' + (s.replace('\\', '\\\\').replace('"', '\\"').replace('\t', '\\t').replace('\r', '\\r')
                  .replace('\n', '\\n')) + '"'


def _po_string(kw, s, prefix=''):
    if '\n' in s[:-1]:
        parts = s.split('\n')
        pieces = [p + '\n' for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
        return [f'{prefix}{kw} ""'] + [prefix + _quote(p) for p in pieces]
    return [f'{prefix}{kw} {_quote(s)}']


def format_entry(e, *, with_refs=True):
    lines = []
    prefix = '#~ ' if e.obsolete else ''
    for c in e.comments:
        lines.append(f'#. {c}')
    if with_refs and e.refs and not e.obsolete:
        cur = '#:'
        for r in e.refs:
            if len(cur) + 1 + len(r) > 79 and cur != '#:':
                lines.append(cur)
                cur = '#:'
            cur += ' ' + r
        lines.append(cur)
    if e.flags:
        lines.append('#, ' + ', '.join(e.flags))
    if e.prev_id is not None:
        lines += _po_string('msgid', e.prev_id, prefix=('#~| ' if e.obsolete else '#| '))
    if e.ctx is not None:
        lines += _po_string('msgctxt', e.ctx, prefix)
    lines += _po_string('msgid', e.id, prefix)
    if e.is_plural:
        lines += _po_string('msgid_plural', e.id_plural, prefix)
        for i in sorted(e.strs):
            lines += _po_string(f'msgstr[{i}]', e.strs[i], prefix)
    else:
        lines += _po_string('msgstr', e.strs.get(0, ''), prefix)
    return '\n'.join(lines)


def write_po(path, header_fields, entries, *, with_refs=True):
    head = Entry(id='')
    head.strs[0] = ''.join(f'{k}: {v}\n' for k, v in header_fields.items())
    text = format_entry(head) + '\n'
    for e in entries:
        text += '\n' + format_entry(e, with_refs=with_refs) + '\n'
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


# ============================================================================ extraction

PY_FUNCS = {'_': ('s',), 'gettext': ('s',), 'ngettext': ('s', 'p'), 'pgettext': ('c', 's'),
            'npgettext': ('c', 's', 'p')}


def _formatted_calls(tree):
    """ids of the Call nodes that are formatted on the spot: <call>.format(...)"""
    out = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'format'
                and isinstance(node.func.value, ast.Call)):
            out.add(id(node.func.value))
    return out


NONLITERAL_WARNING = ('{where}: {word}() with a {what} that is not a string literal: the call is not in the template '
                      '(never translated, counted or checked); write the {what} as a literal')
NONLITERAL_PY_CONTEXT_WARNING = ('{where}: {word}() with a context that is not a string literal: filed under no context '
                                 '(the app falls back to it); write the context as a literal')


def extract_python(root):
    """[(ctx, msgid, msgid_plural, file, line, formatted)], stats, warnings; formatted: the call is followed by
    .format(); a call whose context= is not a literal is named in warnings (its text would be filed under no context).
    A call whose TEXT is a variable (Electrum's _(name) of a string extracted where it is written) is only counted."""
    out = []
    stats = Counter()
    warnings = []
    for path in sorted(glob.glob(os.path.join(root, PY_GLOB), recursive=True)):
        rel = os.path.relpath(path, root).replace(os.sep, '/')
        if rel.startswith(PY_EXCLUDE):
            continue
        stats['files'] += 1
        with open(path, encoding='utf-8') as f:
            src = f.read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            stats['parse_errors'] += 1
            continue
        formatted = _formatted_calls(tree)
        calls = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)),
                       key=lambda n: (n.lineno, n.col_offset))  # source order, as xgettext
        for node in calls:
            shape = PY_FUNCS.get(node.func.id)
            if not shape or len(node.args) < len(shape):
                continue
            vals = {}
            literal = True
            for role, arg in zip(shape, node.args):
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    vals[role] = arg
                else:
                    literal = False
            if not literal:
                stats['nonliteral'] += 1
                continue
            ctx = vals['c'].value if 'c' in vals else None
            for kw in node.keywords:
                if kw.arg == 'context':
                    if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        ctx = kw.value.value
                    else:
                        stats['nonliteral_context'] += 1
                        warnings.append(NONLITERAL_PY_CONTEXT_WARNING.format(where=f'{rel}:{node.lineno}',
                                                                             word=node.func.id))
            msgid = vals['s'].value
            if msgid == '':
                continue
            out.append((ctx, msgid, vals['p'].value if 'p' in vals else None, rel, vals['s'].lineno,
                        id(node) in formatted))
            stats['calls'] += 1
    return out, stats, warnings


_JS_ESC = {'n': '\n', 't': '\t', '"': '"', "'": "'", '\\': '\\', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\v', '0': '\0'}


def _read_js_str(s, i):
    q = s[i]
    i += 1
    out = []
    while i < len(s):
        c = s[i]
        if c == '\\':
            n = s[i + 1]
            if n == 'u':
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            if n == '\n':
                i += 2
                continue
            out.append(_JS_ESC.get(n, n))
            i += 2
            continue
        if c == q:
            return ''.join(out), i + 1
        out.append(c)
        i += 1
    raise ValueError('unterminated string')


def _skip_ws(s, i):
    while i < len(s):
        if s[i].isspace():
            i += 1
        elif s.startswith('//', i):
            j = s.find('\n', i)
            i = len(s) if j < 0 else j
        elif s.startswith('/*', i):
            j = s.find('*/', i)
            i = len(s) if j < 0 else j + 2
        else:
            break
    return i


def _read_strexpr(s, i):
    """literal ('+' literal)*  ->  (text or None, position after it)"""
    i = _skip_ws(s, i)
    if i >= len(s) or s[i] not in '"\'':
        return None, i
    parts = []
    while True:
        t, i = _read_js_str(s, i)
        parts.append(t)
        j = _skip_ws(s, i)
        if j < len(s) and s[j] == '+':
            k = _skip_ws(s, j + 1)
            if k < len(s) and s[k] in '"\'':
                i = k
                continue
        return ''.join(parts), i


QML_FUNCS = ('qsTranslate', 'qsTr', 'QT_TR_NOOP', 'QT_TRANSLATE_NOOP')


class ExtractError(Exception):
    pass


DISAMBIGUATION_WARNING = ('{where}: {word}() with a disambiguation and no count: the app\'s translator '
                          '(electrum/gui/common_qt/i18n.py) does not look the disambiguation up, so a translation under '
                          'the context {ctx!r} is never shown')


def extract_qml_file(path, rel):
    """[(ctx, msgid, msgid_plural, file, line, None)], stats, warnings; a numerus call (a count argument) must carry the
    English plural as its literal disambiguation, else ExtractError; a call with a disambiguation and no count is
    warned (the runtime would not find its translation); a call whose context or text is not a string literal is
    warned by file:line (it never reaches the template)"""
    with open(path, encoding='utf-8') as f:
        s = f.read()
    ctx_default = os.path.splitext(os.path.basename(path))[0]
    out = []
    stats = Counter()
    warnings = []
    i = 0
    n = len(s)
    line_starts = [0] + [m.end() for m in re.finditer('\n', s)]

    def lineno(pos):
        return bisect.bisect_right(line_starts, pos)

    while i < n:
        c = s[i]
        if s.startswith('//', i):
            j = s.find('\n', i)
            i = n if j < 0 else j
            continue
        if s.startswith('/*', i):
            j = s.find('*/', i)
            i = n if j < 0 else j + 2
            continue
        if c in '"\'`':
            try:
                _t, i = _read_js_str(s, i)
            except (ValueError, IndexError):
                i += 1
            continue
        if c.isalpha() or c == '_':
            m = re.match(r'[A-Za-z_]\w*', s[i:i + 64])
            word = m.group(0)
            start = i
            i += len(word)
            if word not in QML_FUNCS or (start > 0 and (s[start - 1].isalnum() or s[start - 1] in '_.')):
                continue
            j = _skip_ws(s, i)
            if j >= n or s[j] != '(':
                continue
            j += 1
            ctx = ctx_default
            if word in ('qsTranslate', 'QT_TRANSLATE_NOOP'):
                ctx, j = _read_strexpr(s, j)
                j = _skip_ws(s, j)
                if ctx is None:
                    stats['nonliteral'] += 1
                    warnings.append(NONLITERAL_WARNING.format(where=f'{rel}:{lineno(start)}', word=word,
                                                              what='context'))
                    continue
                if j < n and s[j] == ',':
                    j += 1
            text, j = _read_strexpr(s, j)
            if text is None:
                stats['nonliteral'] += 1
                warnings.append(NONLITERAL_WARNING.format(where=f'{rel}:{lineno(start)}', word=word, what='text'))
                continue
            disamb = ''
            numerus = False
            j = _skip_ws(s, j)
            if j < n and s[j] == ',':
                d, j2 = _read_strexpr(s, j + 1)
                if d is not None:
                    disamb = d
                    j = _skip_ws(s, j2)
                else:
                    j = j2
                if j < n and s[j] == ',':
                    numerus = True
            line = lineno(start)
            if numerus:
                if not disamb:
                    raise ExtractError(f'{rel}:{line}: a {word}() call with a count must pass the English plural as '
                                       f'its disambiguation argument: {text!r}')
                out.append((ctx + '|', text, disamb, rel, line, None))
                stats['numerus'] += 1
            else:
                out.append((ctx + '|' + disamb, text, None, rel, line, None))
                if disamb:
                    warnings.append(DISAMBIGUATION_WARNING.format(where=f'{rel}:{line}', word=word,
                                                                  ctx=ctx + '|' + disamb))
            stats['calls'] += 1
            i = j
            continue
        i += 1
    return out, stats, warnings


def extract_qml(root):
    out = []
    stats = Counter()
    warnings = []
    for pattern in QML_GLOBS:
        for path in sorted(glob.glob(os.path.join(root, pattern), recursive=True)):
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            o, st, w = extract_qml_file(path, rel)
            out += o
            stats.update(st)
            warnings += w
            stats['files'] += 1
    return out, stats, warnings


def _brace_advice(ways):
    """the advice for a source that is not a valid format string, by how its call sites use it: 'qml' (no .format()
    in QML), 'formatted' (Python, <call>.format(...)), 'plain' (Python, no .format())"""
    advice = []
    if 'qml' in ways or 'plain' in ways:
        advice.append('this string does not go through .format() (QML, or Python without .format()), so {{ would be '
                      'shown doubled: remove the brace from the source or insert it as an argument (.arg() / '
                      '.format())')
    if 'formatted' in ways:
        advice.append('where the string goes through .format(), write a literal brace as {{ or }}')
    return '; '.join(advice)


def build_template(root, rules):
    """OrderedDict key -> Entry, plus stats (stats['warnings']: extraction warnings). Python first (files sorted),
    then QML."""
    py, pst, pwarnings = extract_python(root)
    qml, qst, qwarnings = extract_qml(root)
    warnings = pwarnings + qwarnings
    entries = OrderedDict()
    ways = {}
    for ctx, msgid, plural, rel, line, formatted in py + qml:
        key = (ctx, msgid)
        e = entries.get(key)
        if e is None:
            e = entries[key] = Entry(ctx, msgid, plural)
        elif e.id_plural != plural:
            raise ExtractError(f'{rel}:{line}: {msgid!r} is used both as {e.id_plural!r} and {plural!r} '
                               f'(singular/plural mismatch; first at {e.refs[0]})')
        ref = f'{rel}:{line}'
        if ref not in e.refs:
            e.refs.append(ref)
        ways.setdefault(key, set()).add('qml' if formatted is None else ('formatted' if formatted else 'plain'))
    for e in entries.values():
        flags = []
        qt = rel_is_qml = any(r.split(':')[0].endswith('.qml') for r in e.refs)
        texts = [e.id] + ([e.id_plural] if e.is_plural else [])
        if qt and any(rules.qt_markers(t) for t in texts):
            flags.append('qt-format')
        try:
            if not rel_is_qml and any(rules.format_fields(t) for t in texts):
                flags.append('python-brace-format')
        except ValueError:
            pass  # refused just below, with its reference
        e.flags = flags
        for t in texts:
            # the app checks every source this way before it shows a translation (electrum/i18n_rules.py; QML strings
            # too, through ElectrumTranslator): a source that does not parse raises there as soon as any language has
            # a translation for it, so it is refused here, before any language does
            try:
                rules.format_fields(t)
            except ValueError as ex:
                raise ExtractError(f'{e.refs[0]}: {t!r} is not a valid str.format() string ({ex}); '
                                   f'{_brace_advice(ways[e.key])}')
        if e.is_plural:
            if not plural_parity_ok(rules, e.id, e.id_plural):
                raise ExtractError(f'{e.refs[0]}: singular {e.id!r} and plural {e.id_plural!r} must carry the same '
                                   f'placeholders (the count goes into both)')
    return entries, {'python': dict(pst), 'qml': dict(qst), 'warnings': warnings}


def plural_parity_ok(rules, singular, plural):
    try:
        f1, f2 = rules.format_fields(singular), rules.format_fields(plural)
    except ValueError:
        return False
    return (len(f1) == len(f2) and set(f1) == set(f2) and rules.qt_markers(singular) == rules.qt_markers(plural)
            and rules.rich_text_tags(singular) == rules.rich_text_tags(plural))


def pot_path(root):
    return os.path.join(root, 'contrib', 'platurum', 'locale', 'platurum.pot')


def po_dir(root):
    return os.path.join(root, 'contrib', 'platurum', 'locale', 'po')


def template_header(count):
    return OrderedDict([
        ('Project-Id-Version', 'Platurum'),
        ('MIME-Version', '1.0'),
        ('Content-Type', 'text/plain; charset=UTF-8'),
        ('Content-Transfer-Encoding', '8bit'),
        ('Plural-Forms', 'nplurals=INTEGER; plural=EXPRESSION;'),
        ('X-Platurum-SourceStringCount', str(count)),
    ])


def language_header(lang):
    return OrderedDict([
        ('Project-Id-Version', 'Platurum'),
        ('Language', lang),
        ('MIME-Version', '1.0'),
        ('Content-Type', 'text/plain; charset=UTF-8'),
        ('Content-Transfer-Encoding', '8bit'),
        ('Plural-Forms', PLURAL_FORMS[lang]),
    ])


def cmd_extract(root, rules):
    entries, stats = build_template(root, rules)
    write_po(pot_path(root), template_header(len(entries)), list(entries.values()))
    nplural = sum(1 for e in entries.values() if e.is_plural)
    print(f'extract: {len(entries)} template entries ({nplural} plural) -> {os.path.relpath(pot_path(root), root)}')
    print(f'extract: python {stats["python"]}')
    print(f'extract: qml {stats["qml"]}')
    for w in stats['warnings']:
        print(f'extract: warning: {w}')
    return entries


# ============================================================================ merge

def nplurals_of(formula):
    m = re.search(r'nplurals\s*=\s*(\d+)', formula)
    return int(m.group(1))


def plural_function(formula):
    m = re.search(r'plural\s*=\s*(.*?);?\s*$', formula)
    return gettext.c2py(m.group(1))


def merge_language(lang, template, existing):
    """-> (entries for the language file, report dict)"""
    n = nplurals_of(PLURAL_FORMS[lang])
    old = OrderedDict((e.key, e) for e in existing)
    used = set()
    out = []
    added = []
    stale = []
    for key, t in template.items():
        e = Entry(t.ctx, t.id, t.id_plural)
        e.refs = list(t.refs)
        e.flags = list(t.flags)
        o = old.get(key)
        if o is not None:
            used.add(key)
            if o.is_plural == t.is_plural and (not t.is_plural or o.id_plural == t.id_plural):
                e.strs = dict(o.strs)
                if 'fuzzy' in o.flags:
                    e.flags.append('fuzzy')
                    e.prev_id = o.prev_id
            elif o.any_text():  # the plural text changed or the entry changed between singular and plural
                e.strs = _reshape(o, t, n)
                e.flags.append('fuzzy')
                e.prev_id = o.id
                stale.append((key, o.id, o.id_plural, t.id, t.id_plural))
        else:
            added.append(key)
        if not e.strs:
            e.strs = {i: '' for i in range(n)} if t.is_plural else {0: ''}
        out.append(e)
    # vanished entries: a translated one with a near match among the NEW untranslated entries becomes its fuzzy
    # translation (the code's English changed); the others become obsolete
    vanished = [o for k, o in old.items() if k not in used and not o.obsolete and o.any_text()]
    obsolete = []
    by_key = OrderedDict((e.key, e) for e in out)
    for o in vanished:
        best, best_ratio = None, 0.0
        for k in added:
            e = by_key[k]
            if e.ctx != o.ctx or e.any_text() or e.is_plural != o.is_plural:
                continue
            r = difflib.SequenceMatcher(None, o.id, e.id).ratio()
            if r > best_ratio:
                best, best_ratio = e, r
        if best is not None and best_ratio >= 0.8:
            best.strs = _reshape(o, best, n)
            best.flags.append('fuzzy')
            best.prev_id = o.id
            stale.append((o.key, o.id, o.id_plural, best.id, best.id_plural))
        else:
            ob = Entry(o.ctx, o.id, o.id_plural)
            ob.strs = dict(o.strs)
            ob.obsolete = True
            obsolete.append(ob)
    # obsolete entries already in the file stay (a translation is never thrown away silently)
    obsolete += [o for o in existing if o.obsolete and o.key not in by_key]
    return out + obsolete, {'added': added, 'stale': stale, 'obsoleted': [o.key for o in vanished
                                                                          if o.key not in {s[0] for s in stale}]}


def _reshape(old, new, n):
    if new.is_plural:
        if old.is_plural:
            return {i: old.strs.get(i, '') for i in range(n)}
        return {i: old.strs.get(0, '') for i in range(n)}
    return {0: old.strs.get(0, '') if not old.is_plural else old.strs.get(max(old.strs), '')}


def load_template(root):
    header, entries = parse_po(pot_path(root))
    return OrderedDict((e.key, e) for e in entries if not e.obsolete)


def cmd_merge(root, template=None):
    template = template if template is not None else load_template(root)
    os.makedirs(po_dir(root), exist_ok=True)
    total_stale = []
    for lang in PLURAL_FORMS:
        path = os.path.join(po_dir(root), f'{lang}.po')
        existing = parse_po(path)[1] if os.path.exists(path) else []
        entries, rep = merge_language(lang, template, existing)
        write_po(path, language_header(lang), entries, with_refs=False)
        if rep['added'] and existing:
            print(f'merge: {lang}: {len(rep["added"])} new entries')
        for key, oid, oplural, nid, nplural in rep['stale']:
            total_stale.append((lang, key, oid, nid))
            print(f'merge: {lang}: STALE (fuzzy, not compiled): was {oid!r} -> now {nid!r} (ctx {key[0]!r})')
        for key in rep['obsoleted']:
            print(f'merge: {lang}: obsolete (#~): {key[1]!r} (ctx {key[0]!r})')
    print(f'merge: {len(PLURAL_FORMS)} language files updated in {os.path.relpath(po_dir(root), root)}; '
          f'stale entries: {len(total_stale)}')
    return total_stale


# ============================================================================ checks

# the counts a Plural-Forms formula is computed for here: the same range the app computes it for when it loads the
# fork's catalog (electrum/i18n_rules.py SINGLE_N_RANGE), so a formula that passes here also loads there
FORMULA_N_RANGE = range(0, 10001)


def check_formula(lang, formula):
    """errors of a Plural-Forms value: parse it like Python's gettext, compute it for every n of FORMULA_N_RANGE and
    compare nplurals with the indices it gives"""
    try:
        n = nplurals_of(formula)
        fn = plural_function(formula)
        indices = {fn(k) for k in FORMULA_N_RANGE}
    except Exception as e:
        return [f'{lang}: Plural-Forms {formula!r} does not parse or fails to compute: {e!r}']
    if indices != set(range(n)):
        return [f'{lang}: Plural-Forms {formula!r}: nplurals={n} but n={FORMULA_N_RANGE.start}..'
                f'{FORMULA_N_RANGE.stop - 1} give indices {sorted(indices)}']
    return []


# ---- cheap warnings on the fork's own entries (not errors: a human decides)

UNIT_RE = re.compile(r'(?<![\w/])(sat|sats|BTC|mBTC|msat)(?![\w])')
# end punctuation and the marks of the same meaning in other scripts
END_PUNCT = OrderedDict([('…', ('…', '...')), ('.', ('.', '。', '։', '।')), (':', (':', '：')),
                         ('?', ('?', '？', '؟', ';')), ('!', ('!', '！'))])
NO_END_PUNCT_CHECK = ('th_TH',)
NON_LATIN_SCRIPT = ('ru_RU', 'uk_UA', 'bg_BG', 'ky_KG', 'el_GR', 'ar_SA', 'fa_IR', 'hy_AM', 'ja_JP', 'zh_CN', 'zh_TW',
                    'th_TH', 'ta_IN')
# Russian words that are written with ё and are unambiguous without it (всё/все is ambiguous: not here)
RU_YO_WORDS = {'кошелек': 'кошелёк', 'еще': 'ещё', 'ее': 'её', 'счет': 'счёт', 'расчет': 'расчёт', 'учет': 'учёт',
               'отчет': 'отчёт', 'включен': 'включён', 'отключен': 'отключён', 'подключен': 'подключён',
               'подтвержден': 'подтверждён', 'неподтвержден': 'неподтверждён', 'сохранен': 'сохранён',
               'завершен': 'завершён', 'отменен': 'отменён', 'пришел': 'пришёл', 'придет': 'придёт', 'идет': 'идёт',
               'найдет': 'найдёт', 'объем': 'объём', 'прием': 'приём', 'темная': 'тёмная', 'темный': 'тёмный',
               'темную': 'тёмную', 'зачет': 'зачёт', 'полет': 'полёт', 'обратный отсчет': 'обратный отсчёт'}
# words a translation keeps as they are (an identity translation made of these only is not suspicious)
KEEP_TERMS = {'lightning', 'btc', 'mbtc', 'sat', 'sats', 'msat', 'node', 'id', 'electrum', 'platurum', 'tor',
              'lnurl', 'bolt11', 'bolt12', 'psbt', 'xpub', 'zpub', 'ypub', 'segwit', 'cpfp', 'rbf', 'nostr', 'qr',
              'url', 'uri', 'htlc', 'utxo', 'bip39', 'slip39', 'bip32', 'trampoline', 'testnet', 'regtest', 'signet',
              'mainnet', 'ok', 'gossip', 'pin', 'nfc', 'json', 'ssl', 'tls', 'socks', 'socks5', 'socks4', 'http', 'https',
              'ip', 'on', 'chain', 'onchain', 'legacy', 'p2pkh', 'p2wpkh', 'p2sh', 'p2tr', 'watchtower', 'mempool'}
_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")


EDGE_NEWLINE_ERROR = 'a line break at the start or the end differs from the source (msgfmt -c refuses the file)'
# the app accepts a form for exactly one n without its only placeholder (electrum/i18n_rules.py); the APK build checks
# the fork's files with msgfmt -c, which refuses a form without a placeholder in a qt-format entry ("the translator
# cannot omit a %n", gettext format-qt.c) but checks a python-brace-format entry's forms that serve a single n
# non-strictly, as the app does (gettext msgl-check.c); so a qt-format entry of the fork keeps the count in every form,
# and a Python entry may say "one block" / "two blocks" in words where its language does (round 1 of the track, B-F2)
FORM_PLACEHOLDER_ERROR = 'the form lacks a placeholder of the plural text (msgfmt -c refuses the file; keep the count)'


def edge_newlines_differ(source, translation):
    """msgfmt -c: msgid and msgstr must both begin / both end with \\n or neither"""
    return (source.startswith('\n') != translation.startswith('\n')
            or source.endswith('\n') != translation.endswith('\n'))


def _edge(s):
    return re.match(r'\s*', s).group(0), re.search(r'\s*$', s).group(0)


def _end_class(s, lang=None):
    t = re.sub(r'(<[^<>]*>|\s)+$', '', s)
    if lang == 'el_GR' and t.endswith(';'):  # Greek writes the question mark as ";" (U+003B or U+037E)
        return '?'
    for name, marks in END_PUNCT.items():
        if t.endswith(marks):
            return name
    return None


def text_warnings(lang, source, translation):
    """the cheap warnings of one translated text against its source (a list of short reasons)"""
    out = []
    if _edge(source) != _edge(translation):
        out.append('spaces or line breaks at the edges differ from the source')
    if translation.count('  ') > source.count('  '):
        out.append('double space')
    if lang not in NO_END_PUNCT_CHECK and _end_class(source) != _end_class(translation, lang):
        out.append(f'end punctuation differs ({_end_class(source)!r} -> {_end_class(translation, lang)!r})')
    lost = [u for u in sorted(set(UNIT_RE.findall(source))) if u not in UNIT_RE.findall(translation)]
    if lost:
        out.append(f'unit lost: {", ".join(lost)}')
    if lang == 'ru_RU':
        low = translation.lower()
        bad = [w for w in RU_YO_WORDS if re.search(rf'(?<!\w){re.escape(w)}(?!\w)', low)]
        if bad:
            out.append('«е» instead of «ё»: ' + ', '.join(f'{w} -> {RU_YO_WORDS[w]}' for w in bad))
    words = [w for w in _WORD_RE.findall(re.sub(r'<[^<>]*>|%L?\d+|%n|\{[^{}]*\}', ' ', translation))]
    meaningful = [w for w in words if w.lower() not in KEEP_TERMS]
    if translation == source and len(_WORD_RE.findall(source)) >= 2 and meaningful:
        out.append('identity translation (the English source copied)')
    elif (lang in NON_LATIN_SCRIPT and len(meaningful) >= 2
          and all(re.fullmatch(r'[A-Za-z’\']+', w) for w in words)):
        out.append('left in Latin script')
    return out


IDENTITY_OK_COLUMNS = ('lang', 'msgctxt', 'msgid', 'reason')


def identity_ok(po_path):
    """(lang, msgctxt, msgid) of the identity translations a person reviewed and kept (glossary/identity-ok.tsv next
    to po/): a technical name or a loanword that is written the same in that language"""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(po_path))), 'glossary', 'identity-ok.tsv')
    out = set()
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for ln in f:
                if ln.startswith('#') or not ln.strip() or ln.startswith('lang\t'):
                    continue
                c = [_untsv(x) for x in ln.rstrip('\n').split('\t')]
                out.add((c[0], c[1] or None, c[2]))
    return out


def check_language_file(rules, lang, path, template=None):
    """(errors, warnings) of one fork language file"""
    errors, warnings = [], []
    kept_identities = identity_ok(path)
    header, entries = parse_po(path)
    fields = parse_header(header.strs.get(0, '')) if header else {}
    formula = fields.get('Plural-Forms', '')
    if lang in PLURAL_FORMS and formula != PLURAL_FORMS[lang]:
        errors.append(f'{lang}: Plural-Forms {formula!r} differs from the table {PLURAL_FORMS[lang]!r}')
    ferr = check_formula(lang, formula)
    errors += ferr
    if ferr:
        return errors, warnings
    n = nplurals_of(formula)
    single = rules.single_n_forms(plural_function(formula))
    for e in entries:
        if e.obsolete or not e.any_text():
            continue
        where = f'{lang}: {e.ctx + " | " if e.ctx else ""}{e.id!r}'
        if 'fuzzy' in e.flags:
            warnings.append(f'{where}: fuzzy (not compiled)')
            continue
        try:
            if e.is_plural:
                if sorted(e.strs) != list(range(n)):
                    errors.append(f'{where}: {len(e.strs)} plural forms, nplurals={n}')
                    continue
                if not e.translated():
                    errors.append(f'{where}: some plural forms are empty (a partial plural entry)')
                    continue
                if not plural_parity_ok(rules, e.id, e.id_plural):
                    errors.append(f'{where}: singular and plural carry different placeholders')
                for i, form in sorted(e.strs.items()):
                    why = rules.why_rejected(e.id_plural, form, may_omit_single_placeholder=i in single)
                    if why:
                        errors.append(f'{where}: form [{i}] {form!r}: {why}')
                        continue
                    if edge_newlines_differ(e.id_plural, form):
                        errors.append(f'{where}: form [{i}] {form!r}: {EDGE_NEWLINE_ERROR}')
                        continue
                    if 'qt-format' in e.flags and rules.placeholder_count(form) < rules.placeholder_count(e.id_plural):
                        errors.append(f'{where}: form [{i}] {form!r}: {FORM_PLACEHOLDER_ERROR}')
                        continue
                    if form.count('\n') != e.id_plural.count('\n'):
                        warnings.append(f'{where}: form [{i}]: number of line breaks differs')
                    warnings += [f'{where}: form [{i}]: {w}' for w in text_warnings(lang, e.id_plural, form)]
            else:
                tr = e.strs.get(0, '')
                why = rules.why_rejected(e.id, tr)
                if why:
                    errors.append(f'{where}: {tr!r}: {why}')
                elif edge_newlines_differ(e.id, tr):
                    errors.append(f'{where}: {tr!r}: {EDGE_NEWLINE_ERROR}')
                else:
                    if tr.count('\n') != e.id.count('\n'):
                        warnings.append(f'{where}: number of line breaks differs')
                    warnings += [f'{where}: {w}' for w in text_warnings(lang, e.id, tr)
                                 if not (w.startswith('identity translation') and (lang, e.ctx, e.id) in kept_identities)]
        except ValueError as ex:
            errors.append(f'{where}: the SOURCE is not a valid format string: {ex}')
        if template is not None and e.key not in template:
            warnings.append(f'{where}: not in the template (run merge)')
        elif template is not None and template[e.key].id_plural != e.id_plural:
            errors.append(f'{where}: plural text differs from the template')
    return errors, warnings


def check_fork(root, rules, *, quiet=False):
    errors, warnings = [], []
    template = load_template(root) if os.path.exists(pot_path(root)) else None
    files = sorted(glob.glob(os.path.join(po_dir(root), '*.po')))
    for path in files:
        lang = os.path.splitext(os.path.basename(path))[0]
        if lang not in PLURAL_FORMS:
            errors.append(f'{lang}: not a selectable language (no Plural-Forms in the table)')
            continue
        e, w = check_language_file(rules, lang, path, template)
        errors += e
        warnings += w
    for lang in PLURAL_FORMS:
        errors += check_formula(lang, PLURAL_FORMS[lang])
    if not quiet:
        for w in warnings:
            print(f'check: warning: {w}')
        for e in errors:
            print(f'check: ERROR: {e}')
        print(f'check: fork catalogs: {len(files)} files, {len(errors)} errors, {len(warnings)} warnings')
    return errors, warnings


def old_rule_accepts(src, tr):
    """the format check of electrum/i18n.py before this track (upstream), for the before/after comparison"""
    import string
    sf = string.Formatter()
    parsed1 = list(sf.parse(src))
    try:
        parsed2 = list(sf.parse(tr))
    except ValueError:
        return False
    if len(parsed1) != len(parsed2):
        return False
    return set(t[1] for t in parsed1) == set(t[1] for t in parsed2)


def upstream_languages(upstream):
    return sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(upstream, '*', 'electrum.po')))


def check_upstream(root, rules, upstream, out_path=None):
    """Electrum's catalogs under the old and the new rule. -> (offenders, admitted, refused_counts)"""
    offenders = []  # (lang, ctx, msgid, msgstr, reason) refused by the new rule
    admitted = []  # (lang, ctx, msgid, msgstr, money)
    counts = OrderedDict()
    for lang in upstream_languages(upstream):
        _h, entries = parse_po(os.path.join(upstream, lang, 'electrum.po'))
        old_ref = new_ref = 0
        for e in entries:
            if e.obsolete or not e.translated() or e.is_plural:
                continue
            tr = e.strs[0]
            try:
                why = rules.why_rejected(e.id, tr)
                old_ok = old_rule_accepts(e.id, tr)
            except ValueError:
                continue  # a malformed SOURCE (upstream's own text), not a translation's fault
            if not old_ok:
                old_ref += 1
            if why:
                new_ref += 1
                offenders.append((lang, e.ctx, e.id, tr, why))
            elif not old_ok:
                admitted.append((lang, e.ctx, e.id, tr, bool(MONEY_RE.search(e.id))))
        counts[lang] = (old_ref, new_ref)
    return offenders, admitted, counts


def _tsv(s):
    return '' if s is None else s.replace('\\', '\\\\').replace('\t', '\\t').replace('\n', '\\n')


def write_admitted_list(root, admitted, pinned, other_pins=()):
    """other_pins: (lang, ctx, msgid, Electrum's current text) of pins of the fork whose Electrum entry is not newly
    admitted (any more): their rows stay while the pin exists (F9)"""
    path = os.path.join(root, 'contrib', 'platurum', 'locale', 'newly-admitted.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('# Electrum translations that the format rule refused before this track (shown in English) and admits\n'
                '# now (fields moved within the sentence). money=1: the English mentions money; pinned=1: the fork\n'
                '# pins English for it (msgstr == msgid in po/<lang>.po) because its meaning differs from the source.\n'
                '# For the content track (BR-22): re-translate the pinned ones properly; review the money=1 ones.\n'
                '# Written by i18n_tool.py check --upstream. Escapes: \\t \\n \\\\.\n')
        f.write('lang\tmsgctxt\tmsgid\tmsgstr\tmoney\tpinned\n')
        for lang, ctx, msgid, msgstr, money in admitted:
            f.write('\t'.join([lang, _tsv(ctx), _tsv(msgid), _tsv(msgstr), str(int(money)),
                               str(int((lang, ctx, msgid) in pinned))]) + '\n')
        for lang, ctx, msgid, msgstr in other_pins:
            f.write('\t'.join([lang, _tsv(ctx), _tsv(msgid), _tsv(msgstr), str(int(bool(MONEY_RE.search(msgid)))),
                               '1']) + '\n')
    return path


def pinned_entries(root):
    """(lang, ctx, msgid) of fork entries whose msgstr == msgid (English pinned)"""
    out = set()
    for path in glob.glob(os.path.join(po_dir(root), '*.po')):
        lang = os.path.splitext(os.path.basename(path))[0]
        for e in parse_po(path)[1]:
            if not e.obsolete and not e.is_plural and 'fuzzy' not in e.flags and e.strs.get(0) == e.id:
                out.add((lang, e.ctx, e.id))
    return out


# ============================================================================ compile

def compile_entries(header_text, entries):
    """GNU .mo bytes (little endian, no hash table) of the translated, non-fuzzy, non-obsolete entries"""
    pairs = {'': header_text}
    for e in entries:
        if e.obsolete or not e.translated():
            continue
        key = e.id if e.ctx is None else f'{e.ctx}\x04{e.id}'
        if e.is_plural:
            pairs[f'{key}\x00{e.id_plural}'] = '\x00'.join(e.strs[i] for i in sorted(e.strs))
        else:
            pairs[key] = e.strs[0]
    keys = sorted(pairs, key=lambda k: k.encode('utf-8'))
    ids = [k.encode('utf-8') for k in keys]
    strs = [pairs[k].encode('utf-8') for k in keys]
    n = len(keys)
    o_ids = 7 * 4
    o_strs = o_ids + n * 8
    data_start = o_strs + n * 8
    id_tab, str_tab, blob = [], [], b''
    for b in ids:
        id_tab.append((len(b), data_start + len(blob)))
        blob += b + b'\x00'
    for b in strs:
        str_tab.append((len(b), data_start + len(blob)))
        blob += b + b'\x00'
    out = struct.pack('<7I', 0x950412de, 0, n, o_ids, o_strs, 0, data_start)
    for length, off in id_tab:
        out += struct.pack('<2I', length, off)
    for length, off in str_tab:
        out += struct.pack('<2I', length, off)
    return out + blob, n - 1


def compile_po(po_path, mo_path):
    header, entries = parse_po(po_path)
    data, count = compile_entries(header.strs.get(0, '') if header else '', entries)
    os.makedirs(os.path.dirname(mo_path), exist_ok=True)
    with open(mo_path, 'wb') as f:
        f.write(data)
    return count


def foreign_to_compiled_catalogs(out_dir):
    """None if out_dir is a real directory holding nothing but <lang>/LC_MESSAGES/*.mo files (what compile writes),
    else the first other path found (relative to out_dir; '.' if out_dir itself is not such a directory)"""
    if os.path.islink(out_dir) or not os.path.isdir(out_dir):
        return '.'
    for dirpath, dirnames, filenames in os.walk(out_dir):
        rel = os.path.relpath(dirpath, out_dir)
        depth = 0 if rel == '.' else rel.count(os.sep) + 1
        for d in sorted(dirnames):
            if os.path.islink(os.path.join(dirpath, d)) or depth >= 2 or (depth == 1 and d != 'LC_MESSAGES'):
                return os.path.normpath(os.path.join(rel, d))
        for f in sorted(filenames):
            if depth != 2 or not f.endswith('.mo') or os.path.islink(os.path.join(dirpath, f)):
                return os.path.normpath(os.path.join(rel, f))
    return None


def cmd_compile(root, rules, out_dir, strict):
    if strict:
        errors, _w = check_fork(root, rules, quiet=True)
        if errors:
            for e in errors:
                print(f'compile: ERROR: {e}', file=sys.stderr)
            die(f'the fork catalogs have {len(errors)} errors; nothing compiled')
    out_dir = os.path.abspath(out_dir)
    if os.path.lexists(out_dir):
        foreign = foreign_to_compiled_catalogs(out_dir)
        if foreign is not None:
            die(f'--out {out_dir} holds {foreign!r}, which compile does not write (only <lang>/LC_MESSAGES/*.mo); '
                f'refusing to delete that directory')
        shutil.rmtree(out_dir)  # stale catalogs of a removed language go too
    total = 0
    for path in sorted(glob.glob(os.path.join(po_dir(root), '*.po'))):
        lang = os.path.splitext(os.path.basename(path))[0]
        count = compile_po(path, os.path.join(out_dir, lang, 'LC_MESSAGES', f'{DOMAIN}.mo'))
        total += count
        if count:
            print(f'compile: {lang}: {count} entries')
    print(f'compile: {total} entries -> {out_dir}')


def compile_upstream(upstream, out_dir):
    for lang in upstream_languages(upstream):
        hdr, entries = parse_po(os.path.join(upstream, lang, 'electrum.po'))
        data, _n = compile_entries(hdr.strs.get(0, '') if hdr else '', entries)
        d = os.path.join(out_dir, lang, 'LC_MESSAGES')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'electrum.mo'), 'wb') as f:
            f.write(data)


# ============================================================================ the real loader (stats, proofs)

def runtime_ctx(ctx):
    """the context the app asks for a template key: a QML key "File|" is asked as "File" (Qt passes the bare context;
    electrum/gui/common_qt/i18n.py), so the key forms are tried in the app's order [File, File|, none]"""
    return ctx[:-1] if ctx and ctx.endswith('|') else ctx


def representatives(lang):
    """{form index: the smallest n the language's formula sends there}"""
    fn = plural_function(PLURAL_FORMS[lang])
    reps = OrderedDict()
    for k in range(0, 1001):
        reps.setdefault(fn(k), k)
    return OrderedDict(sorted(reps.items()))


def text_sha(text):
    """sha256 of a served text: a str, or the forms of a plural entry (joined by NUL, index order)"""
    if not isinstance(text, str):
        text = '\x00'.join(text)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class RealLoader:
    """electrum.i18n pointed at temporary compiled catalogs (Electrum's from --upstream, the fork's from po/ or from
    fork_po_dir)"""

    def __init__(self, root, upstream, fork_po_dir=None):
        if root not in sys.path:
            sys.path.insert(0, root)
        from electrum import i18n
        self.i18n = i18n
        self.tmp = tempfile.mkdtemp(prefix='platurum-i18n-')
        self.up_dir = os.path.join(self.tmp, 'electrum')
        self.fork_dir = os.path.join(self.tmp, 'fork')
        os.makedirs(self.up_dir)
        if upstream:
            compile_upstream(upstream, self.up_dir)
        for path in sorted(glob.glob(os.path.join(fork_po_dir or po_dir(root), '*.po'))):
            lang = os.path.splitext(os.path.basename(path))[0]
            compile_po(path, os.path.join(self.fork_dir, lang, 'LC_MESSAGES', f'{DOMAIN}.mo'))
        self._saved = (i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR)
        i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = self.up_dir, self.fork_dir
        self.lang = None

    def set(self, lang, *, fork=True, electrum=True):
        """the language, with one of the catalogs switched off if asked (fork=False: what Electrum alone serves)"""
        self.lang = lang
        self.i18n.set_language(lang)
        if not fork:
            self.i18n._fork_language = self.i18n._get_null_translations()
        if not electrum:
            self.i18n._language = self.i18n._get_null_translations()

    def close(self):
        self.i18n.LOCALE_DIR, self.i18n.FORK_LOCALE_DIR = self._saved
        self.i18n.set_language('en_UK')
        shutil.rmtree(self.tmp, ignore_errors=True)

    def served(self, e, *, legacy=True):
        """what the app shows for template entry e in the current language, asked under the app's key (runtime_ctx):
        a str, a tuple of forms (one per form index, for its smallest n), or None when it shows the English source.
        legacy=False: for a plural entry, only real plural entries count (the old one-form translation that
        ngettext falls back to is not a translation of this key: it is what the plural entry replaces)"""
        i18n = self.i18n
        ctx = runtime_ctx(e.ctx)
        if not e.is_plural:
            return i18n._lookup(e.id, ctx)
        forms = []
        english = True
        saved = i18n._lookup
        if not legacy:
            i18n._lookup = lambda *a, **k: None  # ngettext's last resort only (it calls _lookup for nothing else)
        try:
            for idx, n in representatives(self.lang).items():
                out = i18n.ngettext(e.id, e.id_plural, n, context=ctx)
                forms.append(out)
                if out != (e.id if n == 1 else e.id_plural):
                    english = False
        finally:
            i18n._lookup = saved
        return None if english else tuple(forms)

    def plural_translated(self, e):
        """every form index of the current language has an accepted plural entry in one of the catalogs"""
        i18n = self.i18n
        langs = [t for t in (i18n._fork_language, i18n._language) if getattr(t, '_catalog', None)]
        if not langs:
            return False
        fn = langs[0].plural
        reps = {}
        for k in range(0, 1001):
            reps.setdefault(fn(k), k)
        for idx, n in reps.items():
            found = False
            for ctx in i18n._key_forms(runtime_ctx(e.ctx)):
                key = e.id if ctx is None else f'{ctx}\x04{e.id}'
                for t in (i18n._fork_language, i18n._language):
                    cat = getattr(t, '_catalog', None)
                    if not cat:
                        continue
                    out = cat.get((key, t.plural(n)))
                    if out and i18n_rules_accepts(i18n, e.id_plural, out, t, t.plural(n)):
                        found = True
                        break
                if found:
                    break
            if not found:
                return False
        return True


def i18n_rules_accepts(i18n, source, out, translations, index):
    return i18n.i18n_rules.is_safe(source, out, may_omit_single_placeholder=index in i18n._single_n_forms(translations))


def slices_of(e):
    files = [r.rsplit(':', 1)[0] for r in e.refs]
    s = {'all'}
    if any(MOBILE_RE.match(f) for f in files):
        s.add('mobile')
    if any(not MOBILE_RE.match(f) and not DESKTOP_RE.match(f) for f in files):
        s.add('shared')
    return s


def cmd_stats(root, upstream, template=None):
    template = template if template is not None else load_template(root)
    totals = Counter()
    for e in template.values():
        for s in slices_of(e):
            totals[s] += 1
    loader = RealLoader(root, upstream)
    rows = OrderedDict()
    try:
        for lang in PLURAL_FORMS:
            loader.set(lang)
            miss = Counter()
            legacy = Counter()
            for e in template.values():
                if e.is_plural:
                    ok = loader.plural_translated(e)
                    if not ok and loader.i18n._lookup(e.id_plural, runtime_ctx(e.ctx)) is not None:
                        for s in slices_of(e):
                            legacy[s] += 1
                else:
                    ok = loader.i18n._lookup(e.id, runtime_ctx(e.ctx)) is not None
                if not ok:
                    for s in slices_of(e):
                        miss[s] += 1
            rows[lang] = (miss, legacy)
    finally:
        loader.close()
    print(f'stats: template entries per slice: mobile {totals["mobile"]}, shared {totals["shared"]}, '
          f'all {totals["all"]} (plural entries: {sum(1 for e in template.values() if e.is_plural)})')
    print('stats: untranslated (neither the fork nor Electrum has an accepted translation), per slice; '
          'plural entries with only the old one-form translation (legacy) count as untranslated, shown after "+"')
    print(f'{"lang":7}' + ''.join(f'{s:>20}' for s in SLICES))
    for lang, (miss, legacy) in rows.items():
        cells = []
        for s in SLICES:
            pct = 100.0 * miss[s] / max(totals[s], 1)
            cells.append(f'{miss[s]:>5}/{totals[s]:<5}{pct:5.1f}%' + (f'+{legacy[s]}' if legacy[s] else '').ljust(3))
        print(f'{lang:7}' + ''.join(f'{c:>20}' for c in cells))
    return rows, totals


def cmd_check_upstream(root, rules, upstream, write=True):
    offenders, admitted, counts = check_upstream(root, rules, upstream)
    print('check: Electrum catalogs, entries refused by the format rule (shown in English): old rule -> new rule')
    print('  ' + ', '.join(f'{lang} {o}->{n}' for lang, (o, n) in counts.items()))
    print(f'  total: {sum(o for o, _n in counts.values())} -> {sum(n for _o, n in counts.values())}; '
          f'newly admitted {len(admitted)} (money path {sum(1 for a in admitted if a[4])}), '
          f'newly refused {sum(1 for o in offenders if old_rule_accepts(o[2], o[3]))}')
    by_lang = OrderedDict()
    for off in offenders:
        by_lang.setdefault(off[0], []).append(off)
    print('check: Electrum offenders under the new rule (kept out of the app), per language:')
    for lang, offs in by_lang.items():
        print(f'  {lang}: {len(offs)}')
        for _l, ctx, msgid, msgstr, why in offs:
            print(f'    [{why}] {ctx + " | " if ctx else ""}{msgid!r} -> {msgstr!r}')
    # proof through the real loader: no offender's text is ever returned for its source
    loader = RealLoader(root, upstream)
    served = []
    try:
        for lang, offs in by_lang.items():
            loader.set(lang)
            for _l, ctx, msgid, msgstr, why in offs:
                ctx_arg = ctx[:-1] if ctx and ctx.endswith('|') else ctx
                if loader.i18n._(msgid, context=ctx_arg) == msgstr:
                    served.append((lang, ctx, msgid))
    finally:
        loader.close()
    print(f'check: offenders served by the real loader: {len(served)} of {len(offenders)}')
    if write:
        pinned = pinned_entries(root)
        admitted_keys = {(a[0], a[1], a[2]) for a in admitted}
        other = []
        if os.path.exists(pot_path(root)):
            template = load_template(root)
            per_lang, _pairs = override_state(root, upstream, template, read_overrides(root))
            other = [(lang, k[0], k[1], up) for lang, (_o, pins, _i, _c) in per_lang.items() for k, up in pins
                     if (lang, k[0], k[1]) not in admitted_keys]
        path = write_admitted_list(root, admitted, pinned, other)
        print(f'check: newly admitted list -> {os.path.relpath(path, root)} ({len(admitted)} entries, '
              f'{sum(1 for a in admitted if (a[0], a[1], a[2]) in pinned)} pinned to English by the fork, '
              f'{len(other)} more pins kept)')
    return served


# ============================================================================ the workflow's data files

def locale_dir(root):
    return os.path.join(root, 'contrib', 'platurum', 'locale')


def money_dir(root):
    return os.path.join(locale_dir(root), 'money-review')


def keys_path(root):
    return os.path.join(money_dir(root), 'keys.tsv')


def overrides_path(root):
    return os.path.join(locale_dir(root), 'overrides.tsv')


def registry_path(root, lang):
    return os.path.join(money_dir(root), f'{lang}.tsv')


def commit_path(root):
    return os.path.join(money_dir(root), 'electrum-commit')


def translated_path(root):
    return os.path.join(money_dir(root), 'translated-keys.tsv')


TRANSLATED_COMMENT = (
    'The keys of the slice mobile + shared and the languages that showed each of them translated at the recorded '
    'Electrum commit (money-review/electrum-commit): token = 8 hex of sha256 of "msgctxt\\x04msgid" (as the sheets), '
    'langs = * for all selectable languages, else the list. Written by record-commit only (round 1 of the track, '
    'review B-F3). check: such a key shown in English now in such a language -> bit 32 at that commit (a translation '
    'was lost), a board item at another commit.')


def _untsv(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            out.append({'t': '\t', 'n': '\n', '\\': '\\'}.get(s[i + 1], '\\' + s[i + 1]))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def read_tsv(path, columns):
    """rows (dicts) of a tab-separated file with a header line; '#' lines are comments; msgctxt '' = no context"""
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding='utf-8') as f:
        header = None
        for ln in f:
            ln = ln.rstrip('\n')
            if not ln or ln.startswith('#'):
                continue
            cells = [_untsv(c) for c in ln.split('\t')]
            if header is None:
                header = cells
                if header != list(columns):
                    raise ValueError(f'{path}: header {header} != {list(columns)}')
                continue
            row = dict(zip(header, cells + [''] * (len(header) - len(cells))))
            row['msgctxt'] = row['msgctxt'] or None
            rows.append(row)
    return rows


def write_tsv(path, columns, rows, comment):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(''.join(f'# {c}\n' for c in comment.split('\n')))
        f.write('\t'.join(columns) + '\n')
        for r in rows:
            f.write('\t'.join(_tsv(r.get(c) if c != 'msgctxt' else (r['msgctxt'] or '')) for c in columns) + '\n')
    os.replace(tmp, path)


KEYS_COLUMNS = ('msgctxt', 'msgid', 'money', 'by', 'referent', 'reason')
KEYS_COMMENT = ('The money classification of every key of the slice mobile + shared and of every key overrides.tsv lists\n'
                '(plan D4-0): money=1 keys go through the money check (back translation + judge; money-review/<lang>.tsv).\n'
                'by=regex: MONEY_RE of i18n_tool.py matched the English; by=agent: a reader decided; by=coordinator: a\n'
                'key classified at a merge; by=implementer: by the translations track itself. import refuses a key without a row here. Escapes: \\t \\n \\\\.')
OVERRIDES_COLUMNS = ('lang', 'msgctxt', 'msgid', 'reason', 'ref')
OVERRIDE_REASONS = ('ru-review', 'flip', 'pin', 'kept-over-electrum', 'term-review')
OVERRIDES_COMMENT = ('Keys whose accepted Electrum translation the fork replaces with its own entry (plan D1, E7): reason\n'
                     'ru-review (the Russian review fixed it), flip (the money check found a flipped meaning), pin\n'
                     '(a pinned English replaced by a translation), kept-over-electrum (Electrum translated a key later;\n'
                     'the fork keeps its checked text), term-review (a second reader found Electrum\'s word for a term\n'
                     'misleading; the fork says the word of the language\'s glossary). import refuses any other key that\n'
                     'Electrum translates now.\n'
                     'Escapes: \\t \\n \\\\.')
REGISTRY_COLUMNS = ('msgctxt', 'msgid', 'variant', 'sha', 'source', 'verdict', 'referent', 'back')
REGISTRY_COMMENT = ('The money check of one language (plan D4): a row per checked served text of a money key, appended in\n'
                    'order (the history decides check bits 2/4). variant both = served with both catalogs, fork-only =\n'
                    'served by the fork catalog alone; sha = sha256 of the served text as the export sheet carried it\n'
                    '(plural: forms joined by NUL); verdict OK|FLIP|DOUBT from the judge; back = the blind back\n'
                    'translation. Written by i18n_tool.py money-record only. Escapes: \\t \\n \\\\.')


def token_of(ctx, msgid):
    """the short key a sheet row carries: 8 hex of sha256 of msgctxt\\x04msgid (msgid alone without a context)"""
    s = msgid if ctx is None else f'{ctx}\x04{msgid}'
    return hashlib.sha256(s.encode('utf-8')).hexdigest()[:8]


def token_map(template):
    out = {}
    for key in template:
        t = token_of(*key)
        if t in out:
            die(f'token collision {t}: {out[t]!r} and {key!r}')
        out[t] = key
    return out


def read_keys(root):
    return OrderedDict(((r['msgctxt'], r['msgid']), r) for r in read_tsv(keys_path(root), KEYS_COLUMNS))


def read_overrides(root):
    return OrderedDict(((r['lang'], r['msgctxt'], r['msgid']), r)
                       for r in read_tsv(overrides_path(root), OVERRIDES_COLUMNS))


def read_registry(root, lang):
    return read_tsv(registry_path(root, lang), REGISTRY_COLUMNS)


def in_slice(e):
    return bool(slices_of(e) & {'mobile', 'shared'})


def classified_scope(template, overrides):
    """the keys that must carry a keys.tsv row: the slice mobile + shared and every key overrides.tsv lists"""
    listed = {(c, m) for _l, c, m in overrides}
    return [k for k, e in template.items() if in_slice(e) or k in listed]


def upstream_commit(upstream):
    """the commit written next to an extracted Electrum catalog (DIR/COMMIT), or None"""
    path = os.path.join(upstream, 'COMMIT')
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return f.read().strip() or None


def require_upstream_commit(upstream, tree_commit):
    """E27: an extracted catalog is used only if it is the catalog of the submodule commit recorded in the tree"""
    got = upstream_commit(upstream)
    if not tree_commit:
        print('i18n_tool: REFUSED: --upstream-commit (the electrum/locale commit recorded in the tree) is required',
              file=sys.stderr)
        sys.exit(64)
    if got != tree_commit:
        print(f'i18n_tool: REFUSED: --upstream {upstream}: COMMIT is {got!r}, the tree records {tree_commit!r}; '
              f'extract the catalog of that commit (update.sh without --upstream does)', file=sys.stderr)
        sys.exit(64)


def read_translated(root):
    """{token: set of languages} of the recorded state, or None when nothing was recorded"""
    if not os.path.exists(translated_path(root)):
        return None
    out = {}
    with open(translated_path(root), encoding='utf-8') as f:
        for ln in f:
            if ln.startswith('#') or not ln.strip() or ln.startswith('token\t'):
                continue
            tok, langs = ln.rstrip('\n').split('\t')
            out[tok] = set(PLURAL_FORMS) if langs == '*' else set(langs.split())
    return out


def shown_translated(loader, e):
    """the current language of the loader shows e translated (every form of a plural entry)"""
    return loader.plural_translated(e) if e.is_plural else loader.served(e) is not None


def translated_state(root, upstream, template):
    """{key: set of languages that show it translated} for the keys of the slice"""
    out = OrderedDict()
    loader = RealLoader(root, upstream)
    try:
        for lang in PLURAL_FORMS:
            loader.set(lang)
            for k, e in template.items():
                if in_slice(e) and shown_translated(loader, e):
                    out.setdefault(k, set()).add(lang)
    finally:
        loader.close()
    return out


def write_translated(root, template, state):
    tmap = {k: t for t, k in token_map(template).items()}
    rows = []
    for k, langs in state.items():
        rows.append(f'{tmap[k]}\t{"*" if langs == set(PLURAL_FORMS) else " ".join(sorted(langs))}')
    with open(translated_path(root), 'w', encoding='utf-8') as f:
        f.write(''.join(f'# {ln}\n' for ln in _wrap(TRANSLATED_COMMENT)))
        f.write('token\tlangs\n' + ''.join(r + '\n' for r in sorted(rows)))


def _wrap(text, width=116):
    out, cur = [], ''
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f'{cur} {w}' if cur else w
    return out + ([cur] if cur else [])


def lost_translations(root, upstream, template):
    """[(lang, key)]: a key the recorded state shows translated in lang that the app shows in English now (keys gone
    from the template are not judged: their text changed or went)"""
    recorded = read_translated(root)
    if not recorded:
        return []
    tmap = token_map(template)
    keys = [(tmap[t], langs) for t, langs in recorded.items() if t in tmap]
    out = []
    loader = RealLoader(root, upstream)
    try:
        for lang in PLURAL_FORMS:
            loader.set(lang)
            for k, langs in keys:
                if lang in langs and not shown_translated(loader, template[k]):
                    out.append((lang, k))
    finally:
        loader.close()
    return out


def recorded_commit(root):
    if not os.path.exists(commit_path(root)):
        return None
    with open(commit_path(root), encoding='utf-8') as f:
        return f.read().strip() or None


# ============================================================================ the state the check judges

def fork_entries(root, lang, fork_po_dir=None):
    """the translated (compiled) entries of the fork's language file: key -> Entry"""
    path = os.path.join(fork_po_dir or po_dir(root), f'{lang}.po')
    if not os.path.exists(path):
        return OrderedDict()
    return OrderedDict((e.key, e) for e in parse_po(path)[1] if not e.obsolete and e.translated())


def fork_over_electrum(loader, root, lang, template):
    """for one language: (over, pins, identities, copies)
    over: keys of fork entries (any text) for which Electrum alone serves an accepted translation;
    pins: (key, Electrum's text) of those whose fork text equals the English source (E8);
    identities: keys of fork entries equal to the English source that Electrum does not translate;
    copies: (key, text) of fork entries whose text equals what Electrum alone serves (D5')"""
    over, pins, identities, copies = [], [], [], []
    loader.set(lang, fork=False)
    for key, f in fork_entries(root, lang).items():
        e = template.get(key) or f
        up = loader.served(e, legacy=False)
        mine = f.strs[0] if not f.is_plural else tuple(f.strs[i] for i in sorted(f.strs))
        if up is not None:
            over.append(key)
            if not f.is_plural and mine == f.id:
                pins.append((key, up))
            elif mine == up:
                copies.append((key, up))
        elif not f.is_plural and mine == f.id:
            identities.append(key)
    loader.set(lang)
    return over, pins, identities, copies


def fork_pairs(root, lang):
    """D6' bit 16: fork entries "X" and "X|" (the same msgid) with different texts: the app asks "X" first"""
    entries = fork_entries(root, lang)
    out = []
    for (ctx, mid), e in entries.items():
        if ctx and not ctx.endswith('|'):
            other = entries.get((ctx + '|', mid))
            if other is not None and other.strs != e.strs:
                out.append((ctx, mid))
    return out


def served_with_source(loader, lang, entries):
    """{key: (text, source)} the app shows now for each entry that it shows translated: source 'fork' if the fork
    catalog alone shows the same text, else 'electrum'; entries shown in English are absent"""
    loader.set(lang)
    both = {e.key: loader.served(e) for e in entries}
    loader.set(lang, electrum=False)
    mine = {e.key: loader.served(e) for e in entries}
    loader.set(lang)
    return OrderedDict((k, (t, 'fork' if mine[k] is not None and mine[k] == t else 'electrum'))
                       for k, t in both.items() if t is not None)


def money_drift(root, upstream, template, keys, langs=None):
    """D4-4 / D6' (E26 b): served texts of money keys whose sha has no OK verdict.
    -> [(lang, key, source, bit, why)]: the LAST verdict recorded for the served sha decides (rows are appended in
    order): OK -> nothing; FLIP or DOUBT -> bit 2 whatever the source (the judge found this very text wrong and the fix
    is missing; round 1 of the track, review A-1); no verdict -> bit 2 when the text comes from the fork, or from
    Electrum while the key's last OK row was a fork text (a fork entry was removed); bit 4 when the text comes from
    Electrum and the key has no OK row or its last OK row was Electrum's (a new key, or Electrum changed its text)"""
    out = []
    loader = RealLoader(root, upstream)
    try:
        for lang in langs or PLURAL_FORMS:
            verdict = {}
            last = {}
            for r in read_registry(root, lang):
                k = (r['msgctxt'], r['msgid'])
                verdict[(k, r['sha'])] = r['verdict']
                if r['verdict'] == 'OK':
                    last[k] = r['source']
            money = [template[k] for k, row in keys.items() if row['money'] == '1' and k in template]
            for key, (text, source) in served_with_source(loader, lang, money).items():
                v = verdict.get((key, text_sha(text)))
                if v == 'OK':
                    continue
                if v in ('FLIP', 'DOUBT'):
                    out.append((lang, key, source, 2, f'judged {v}'))
                    continue
                bit = 2 if source == 'fork' or last.get(key) == 'fork' else 4
                out.append((lang, key, source, bit, 'has no OK row of the money check'))
    finally:
        loader.close()
    return out


def unclassified_translated(root, upstream, template, keys, overrides):
    """bit 8: keys of the classified scope without a keys.tsv row that some language shows translated"""
    scope = [k for k in classified_scope(template, overrides) if k not in keys]
    out = []
    if not scope:
        return out
    loader = RealLoader(root, upstream)
    found = OrderedDict()
    try:
        for lang in PLURAL_FORMS:
            loader.set(lang)
            for key in scope:
                if key not in found and loader.served(template[key]) is not None:
                    found[key] = lang
    finally:
        loader.close()
    return [(k, found[k]) for k in scope if k in found]


def override_state(root, upstream, template, overrides):
    """-> (per language (over, pins, identities, copies), pairs) for bit 16 and the reports"""
    per_lang = OrderedDict()
    loader = RealLoader(root, upstream)
    try:
        for lang in PLURAL_FORMS:
            per_lang[lang] = fork_over_electrum(loader, root, lang, template)
    finally:
        loader.close()
    pairs = [(lang, k) for lang in PLURAL_FORMS for k in fork_pairs(root, lang)]
    return per_lang, pairs


def template_lag(committed, fresh):
    """D6: what differs between the committed template and the one the code gives, line numbers ignored"""
    out = []
    for k in fresh:
        if k not in committed:
            out.append(f'new in the code: {k!r}')
    for k, c in committed.items():
        f = fresh.get(k)
        if f is None:
            out.append(f'gone from the code: {k!r}')
            continue
        if c.id_plural != f.id_plural:
            out.append(f'plural text changed: {k!r}: {c.id_plural!r} -> {f.id_plural!r}')
        if sorted(c.flags) != sorted(f.flags):
            out.append(f'flags changed: {k!r}: {c.flags} -> {f.flags}')
        files_c = sorted({r.rsplit(":", 1)[0] for r in c.refs})
        files_f = sorted({r.rsplit(":", 1)[0] for r in f.refs})
        if files_c != files_f:
            out.append(f'referenced files changed: {k!r}: {files_c} -> {files_f}')
    return out


def po_lag(root, fresh):
    """D6: language files whose entries (keys, plural shape, flags) are not what merge would write"""
    out = []
    for lang in PLURAL_FORMS:
        path = os.path.join(po_dir(root), f'{lang}.po')
        if not os.path.exists(path):
            out.append(f'{lang}: no language file')
            continue
        entries = [e for e in parse_po(path)[1] if not e.obsolete]
        have = OrderedDict((e.key, e) for e in entries)
        if set(have) != set(fresh):
            missing = [k for k in fresh if k not in have]
            extra = [k for k in have if k not in fresh]
            out.append(f'{lang}: entries differ from the template (missing {len(missing)}, not in the template '
                       f'{len(extra)}){": first missing " + repr(missing[0]) if missing else ""}')
            continue
        for k, e in have.items():
            t = fresh[k]
            if e.id_plural != t.id_plural or sorted(x for x in e.flags if x != 'fuzzy') != sorted(t.flags):
                out.append(f'{lang}: {k!r}: plural text or flags differ from the template')
                break
        if any(e.refs for e in entries):
            out.append(f'{lang}: still carries #: references (merge writes them only to the template)')
    return out


CHECK_BITS = OrderedDict([
    (1, 'the template or a language file lags behind the code, or the fork catalogs have errors, or an Electrum '
        'translation the format rule refuses would be shown (blocks a merge; the coordinator runs update.sh)'),
    (2, 'a money text the fork decides, or one the money check judged FLIP / DOUBT, is shown without an OK verdict '
        '(blocks)'),
    (4, 'a money text from Electrum (a new key or a submodule bump) is shown without an OK row (does not block: a '
        'board item, re-check the money texts)'),
    (8, 'a key of the slice is shown translated but has no money classification in money-review/keys.tsv (blocks; '
        'the coordinator classifies it at the merge)'),
    (16, 'catalog state: fork entries over an accepted Electrum translation differ from overrides.tsv at the recorded '
         'Electrum commit, or fork entries "X" and "X|" disagree (blocks)'),
    (32, 'a key the recorded state shows translated (money-review/translated-keys.tsv) is shown in English now: a lost '
         'translation (blocks at the recorded Electrum commit; at another commit it is a board item)'),
])


def cmd_check_all(root, rules, upstream, tree_commit):
    """update.sh --check: writes nothing; -> the bit mask"""
    require_upstream_commit(upstream, tree_commit)
    bits = 0
    try:
        fresh, stats = build_template(root, rules)
    except ExtractError as e:
        print(f'check: ERROR: the extractor refuses the code: {e}')
        return 1
    for w in stats['warnings']:
        print(f'check: warning: {w}')
    committed = load_template(root) if os.path.exists(pot_path(root)) else OrderedDict()
    lag = template_lag(committed, fresh) + po_lag(root, fresh)
    for x in lag:
        print(f'check: LAG: {x}')
    errors, _w = check_fork(root, rules, quiet=True)
    for x in errors:
        print(f'check: ERROR: {x}')
    served = cmd_check_upstream(root, rules, upstream, write=False)
    if lag or errors or served:
        bits |= 1
    template = committed if committed else fresh
    keys = read_keys(root)
    overrides = read_overrides(root)
    for lang, key, source, bit, why in money_drift(root, upstream, template, keys):
        print(f'check: MONEY (bit {bit}): {lang}: {key!r}: the {source} text shown {why}')
        bits |= bit
    for key, lang in unclassified_translated(root, upstream, template, keys, overrides):
        print(f'check: UNCLASSIFIED (bit 8): {key!r} is shown translated ({lang}) and has no row in keys.tsv')
        bits |= 8
    bits |= report_overrides(root, upstream, template, overrides, tree_commit)
    same_commit = recorded_commit(root) in (None, tree_commit)
    for lang, key in lost_translations(root, upstream, template):
        if same_commit:
            print(f'check: LOST (bit 32): {lang}: {key!r}: translated at the recorded state, shown in English now')
            bits |= 32
        else:
            print(f'check: board item: {lang}: {key!r}: translated at the recorded state, shown in English now at another '
                  f'Electrum commit: translate it')
    print(f'check: bits {bits}' + ''.join(f'\n  {b}: {CHECK_BITS[b]}' for b in CHECK_BITS if bits & b))
    return bits


def report_overrides(root, upstream, template, overrides, tree_commit):
    """prints the pins, identities, copies and the fork-over-Electrum list; -> bit 16 or 0 (v4-d6, E20)"""
    per_lang, pairs = override_state(root, upstream, template, overrides)
    same_commit = recorded_commit(root) in (None, tree_commit)
    bit = 0
    for lang, (over, pins, identities, copies) in per_lang.items():
        for key, up in pins:
            print(f'check: pin: {lang}: {key!r}: the fork shows English over Electrum\'s current text {up!r}')
        for key, up in copies:
            print(f'check: warning: {lang}: {key!r}: the fork entry copies Electrum\'s text {up!r} (it would hide a '
                  f'future Electrum fix; revert it)')
        listed = {(c, m) for (l, c, m) in overrides if l == lang}
        extra = [k for k in over if k not in listed]
        stale = [k for k in listed if k not in over]
        for k in extra:
            if same_commit:
                print(f'check: OVERRIDE (bit 16): {lang}: {k!r}: a fork entry over an accepted Electrum translation '
                      f'that overrides.tsv does not list')
                bit = 16
            else:
                print(f'check: board item: {lang}: {k!r}: Electrum now translates a key the fork filled: keep it '
                      f'(override --reason kept-over-electrum) or revert it')
        for k in stale:
            if same_commit:
                print(f'check: OVERRIDE (bit 16): {lang}: {k!r}: listed in overrides.tsv but Electrum gives no '
                      f'accepted translation under it (or the fork has no entry)')
                bit = 16
            else:
                print(f'check: warning: {lang}: {k!r}: overrides.tsv row is stale (Electrum no longer translates it)')
        if over or identities:
            print(f'check: {lang}: fork entries over Electrum {len(over)} (listed {len(listed)}), pins {len(pins)}, '
                  f'identities {len(identities)}, copies {len(copies)}')
    for lang, k in pairs:
        print(f'check: OVERRIDE (bit 16): {lang}: fork entries {k[0]!r} and {k[0] + "|"!r} disagree on {k[1]!r}; '
              f'the app shows the first')
        bit = 16
    return bit


# ============================================================================ sheets: export / import / ...

def _row_base(e, tok):
    row = OrderedDict([('t', tok), ('ctx', e.ctx), ('id', e.id)])
    if e.is_plural:
        row['plural'] = e.id_plural
    return row


def _jsonl(path, header, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(json.dumps(header, ensure_ascii=False) + '\n')
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def read_sheet(path):
    """(header, rows) of a JSON-lines sheet; a line that does not parse is a refused row, never a silent skip"""
    header, rows = None, []
    with open(path, encoding='utf-8') as f:
        for n, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            try:
                obj = json.loads(ln)
            except ValueError as ex:
                rows.append({'_bad': f'line {n}: not JSON: {ex}'})
                continue
            if header is None:
                header = obj
            else:
                rows.append(obj)
    return header or {}, rows


def read_tokens(path):
    with open(path, encoding='utf-8') as f:
        return [ln.strip().split()[0] for ln in f if ln.strip() and not ln.startswith('#')]


def cmd_export(root, upstream, lang, what, out, skip=()):
    template = load_template(root)
    keys = read_keys(root)
    overrides = read_overrides(root)
    toks = {v: k for k, v in token_map(template).items()}
    skip = set(skip)
    header = OrderedDict([('sheet', what), ('lang', lang), ('plural_forms', PLURAL_FORMS[lang]),
                          ('representatives', {str(i): n for i, n in representatives(lang).items()})])
    rows = []
    if what == 'classify':
        for k in classified_scope(template, overrides):
            e = template[k]
            if k in keys or toks[k] in skip:
                continue
            row = _row_base(e, toks[k])
            row['refs'] = e.refs[:3]
            row['regex'] = bool(MONEY_RE.search(e.id + ' ' + (e.id_plural or '')))
            rows.append(row)
        _jsonl(out, header, rows)
        print(f'export: {what}: {len(rows)} rows -> {out}')
        return rows
    loader = RealLoader(root, upstream)
    try:
        if what == 'money':
            ents = [template[k] for k, r in keys.items() if r['money'] == '1' and k in template]
            shown = served_with_source(loader, lang, ents)
            loader.set(lang, electrum=False)
            fork_only = {e.key: loader.served(e) for e in ents}
            loader.set(lang)
            for e in ents:
                variants = []
                if e.key in shown:
                    variants.append(('both',) + shown[e.key])
                fo = fork_only.get(e.key)
                if fo is not None and (e.key not in shown or shown[e.key][0] != fo):
                    variants.append(('fork-only', fo, 'fork'))
                for variant, text, source in variants:
                    if toks[e.key] in skip:
                        continue
                    row = _row_base(e, toks[e.key])
                    row['variant'] = variant
                    row['source'] = source
                    if e.is_plural:
                        row['forms'] = [[n, t] for n, t in zip(representatives(lang).values(), text)]
                    else:
                        row['text'] = text
                    row['sha'] = text_sha(text)
                    row['referent'] = keys[e.key]['referent']
                    rows.append(row)
        else:
            loader.set(lang)
            for k, e in template.items():
                if not in_slice(e) or toks[k] in skip:
                    continue
                if what == 'untranslated':
                    done = loader.plural_translated(e) if e.is_plural else loader.served(e) is not None
                    if done:
                        continue
                    row = _row_base(e, toks[k])
                    row['refs'] = e.refs[:3]
                    if e.is_plural:
                        row['forms'] = len(representatives(lang))
                    rows.append(row)
                elif what == 'review':
                    text = loader.served(e)
                    if text is None:
                        continue
                    row = _row_base(e, toks[k])
                    row['refs'] = e.refs[:3]
                    row['current'] = list(text) if isinstance(text, tuple) else text
                    rows.append(row)
                else:
                    die(f'export: unknown --what {what!r}')
            if what == 'review':
                kmap = token_map(template)
                src = served_with_source(loader, lang, [template[kmap[row['t']]] for row in rows])
                for row in rows:
                    row['source'] = src[kmap[row['t']]][1]
    finally:
        loader.close()
    _jsonl(out, header, rows)
    print(f'export: {lang}: {what}: {len(rows)} rows -> {out}')
    return rows


def _write_lang(root, lang, entries_by_key, path=None):
    """rewrite po/<lang>.po keeping its order, with the given entries replaced"""
    path = path or os.path.join(po_dir(root), f'{lang}.po')
    _h, entries = parse_po(path)
    out = [entries_by_key.get(e.key, e) if not e.obsolete else e for e in entries]
    write_po(path, language_header(lang), out, with_refs=False)


def _shown_without_fork_entry(root, upstream, lang, e, fork_entry_removed=False):
    """what Electrum alone shows for e (fork catalog off), or with the fork's entry of e removed"""
    if not fork_entry_removed:
        loader = RealLoader(root, upstream)
        try:
            loader.set(lang, fork=False)
            return loader.served(e)
        finally:
            loader.close()
    tmp = tempfile.mkdtemp(prefix='platurum-revert-')
    try:
        src = os.path.join(po_dir(root), f'{lang}.po')
        _h, entries = parse_po(src)
        for x in entries:
            if x.key == e.key and not x.obsolete:
                x.strs = {i: '' for i in x.strs}
        write_po(os.path.join(tmp, f'{lang}.po'), language_header(lang), entries, with_refs=False)
        loader = RealLoader(root, upstream, fork_po_dir=tmp)
        try:
            loader.set(lang)
            return loader.served(e)
        finally:
            loader.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_import(root, rules, upstream, lang, sheet, refused_path=None):
    """-> (accepted, refused): refused = [(row, reason)]"""
    template = load_template(root)
    tmap = token_map(template)
    keys = read_keys(root)
    overrides = read_overrides(root)
    header, rows = read_sheet(sheet)
    n = nplurals_of(PLURAL_FORMS[lang])
    single = rules.single_n_forms(plural_function(PLURAL_FORMS[lang]))
    refused, accepted = [], OrderedDict()
    if header.get('lang') != lang:
        refused = [(r, f'the sheet is for {header.get("lang")!r}, not {lang!r}') for r in rows]
        rows = []
    loader = RealLoader(root, upstream)
    try:
        loader.set(lang, fork=False)
        for r in rows:
            if '_bad' in r:
                refused.append((r, r['_bad']))
                continue
            key = tmap.get(r.get('t'))
            if key is None:
                refused.append((r, f'unknown token {r.get("t")!r}'))
                continue
            t = template[key]
            if key not in keys:
                refused.append((r, 'no money classification (money-review/keys.tsv): classify it first'))
                continue
            if loader.served(t, legacy=False) is not None and (lang, key[0], key[1]) not in overrides:
                refused.append((r, 'Electrum translates this key now and overrides.tsv does not list it'))
                continue
            if t.is_plural:
                strs = r.get('strs')
                if not isinstance(strs, list) or len(strs) != n or not all(isinstance(s, str) for s in strs):
                    refused.append((r, f'a plural entry needs strs: a list of {n} texts'))
                    continue
                forms = dict(enumerate(strs))
                sources = [(i, t.id_plural, s) for i, s in forms.items()]
            else:
                s = r.get('str')
                if not isinstance(s, str):
                    refused.append((r, 'a singular entry needs str: a text'))
                    continue
                forms = {0: s}
                sources = [(0, t.id, s)]
            why = None
            for i, src, s in sources:
                if s == '':
                    why = f'form [{i}] is empty'
                elif edge_newlines_differ(src, s):
                    why = f'form [{i}]: {EDGE_NEWLINE_ERROR}'
                elif (t.is_plural and 'qt-format' in t.flags
                      and rules.placeholder_count(s) < rules.placeholder_count(src)):
                    why = f'form [{i}]: {FORM_PLACEHOLDER_ERROR}'
                else:
                    why = rules.why_rejected(src, s, may_omit_single_placeholder=t.is_plural and i in single)
                    why = why and f'form [{i}]: {why}'
                if why:
                    break
            if why:
                refused.append((r, why))
                continue
            e = Entry(t.ctx, t.id, t.id_plural)
            e.strs = forms
            e.flags = list(t.flags)
            accepted[key] = e
    finally:
        loader.close()
    if accepted:
        _write_lang(root, lang, accepted)
    for r, why in refused:
        print(f'import: {lang}: REFUSED {r.get("t")!r} {r.get("id", "")[:60]!r}: {why}')
    if refused_path:
        _jsonl(refused_path, {'lang': lang, 'refused_from': sheet},
               [dict(r, refused=why) for r, why in refused])
    print(f'import: {lang}: accepted {len(accepted)}, refused {len(refused)}')
    return list(accepted), refused


def cmd_revert(root, upstream, lang, tokens):
    """clear the fork entries of the listed keys and their overrides rows; a money key only if the text that shows
    then has an OK row of the money check (v4-d6, E22 a)"""
    template = load_template(root)
    tmap = token_map(template)
    keys = read_keys(root)
    ok = {}
    for r in read_registry(root, lang):
        if r['verdict'] == 'OK':
            ok.setdefault((r['msgctxt'], r['msgid']), set()).add(r['sha'])
    cleared = OrderedDict()
    for tok in tokens:
        key = tmap.get(tok)
        if key is None:
            die(f'revert: unknown token {tok!r}')
        t = template[key]
        if keys.get(key, {}).get('money') == '1':
            opened = _shown_without_fork_entry(root, upstream, lang, t, fork_entry_removed=True)
            if opened is not None and text_sha(opened) not in ok.get(key, ()):
                die(f'revert: {lang}: {key!r} is a money key and the text it would show ({opened!r}) has no OK row of '
                    f'the money check; check that text first')
        e = Entry(t.ctx, t.id, t.id_plural)
        e.strs = {i: '' for i in range(nplurals_of(PLURAL_FORMS[lang]))} if t.is_plural else {0: ''}
        e.flags = list(t.flags)
        cleared[key] = e
    _write_lang(root, lang, cleared)
    ov = read_overrides(root)
    kept = [r for (l, c, m), r in ov.items() if not (l == lang and (c, m) in cleared)]
    write_tsv(overrides_path(root), OVERRIDES_COLUMNS, kept, OVERRIDES_COMMENT)
    print(f'revert: {lang}: {len(cleared)} entries cleared, {len(ov) - len(kept)} overrides rows removed')


def cmd_override(root, lang, reason, ref, tokens):
    if reason not in OVERRIDE_REASONS:
        die(f'override: unknown reason {reason!r}')
    template = load_template(root)
    tmap = token_map(template)
    ov = read_overrides(root)
    added = 0
    for tok in tokens:
        key = tmap.get(tok)
        if key is None:
            die(f'override: unknown token {tok!r}')
        k = (lang, key[0], key[1])
        if k not in ov:
            ov[k] = {'lang': lang, 'msgctxt': key[0], 'msgid': key[1], 'reason': reason, 'ref': ref}
            added += 1
    rows = sorted(ov.values(), key=lambda r: (r['lang'], r['msgctxt'] or '', r['msgid']))
    write_tsv(overrides_path(root), OVERRIDES_COLUMNS, rows, OVERRIDES_COMMENT)
    print(f'override: {lang}: {added} rows added ({len(rows)} in overrides.tsv)')


def cmd_classify(root, regex=False, sheet=None, by='agent'):
    template = load_template(root)
    tmap = token_map(template)
    keys = read_keys(root)
    overrides = read_overrides(root)
    scope = classified_scope(template, overrides)
    added = 0
    if regex:
        for k in scope:
            e = template[k]
            if k not in keys and MONEY_RE.search(e.id + ' ' + (e.id_plural or '')):
                keys[k] = {'msgctxt': k[0], 'msgid': k[1], 'money': '1', 'by': 'regex', 'referent': '',
                           'reason': 'MONEY_RE: ' + MONEY_RE.search(e.id + ' ' + (e.id_plural or '')).group(0)}
                added += 1
    if sheet:
        _h, rows = read_sheet(sheet)
        for r in rows:
            key = tmap.get(r.get('t'))
            if key is None or key not in scope or str(r.get('money')) not in ('0', '1'):
                die(f'classify: bad row {r!r} (unknown token, outside the scope, or money not 0/1)')
            if key in keys and keys[key]['by'] == 'regex':
                continue  # a signature match stays money=1
            keys[key] = {'msgctxt': key[0], 'msgid': key[1], 'money': str(r['money']), 'by': by,
                         'referent': r.get('referent', '') or '', 'reason': r.get('reason', '') or ''}
            added += 1
    order = {k: i for i, k in enumerate(template)}
    gone = [k for k in keys if k not in order]  # keys the code no longer has: their rows go
    for k in gone:
        del keys[k]
    rows = sorted(keys.values(), key=lambda r: order[(r['msgctxt'], r['msgid'])])
    write_tsv(keys_path(root), KEYS_COLUMNS, rows, KEYS_COMMENT)
    missing = sum(1 for k in scope if k not in keys)
    print(f'classify: {added} rows written, {len(gone)} rows of vanished keys dropped; keys.tsv {len(rows)} rows, '
          f'money=1 {sum(r["money"] == "1" for r in rows)}; scope {len(scope)}, unclassified {missing}')
    return missing


def cmd_money_record(root, lang, verdicts, canaries):
    """E25: records a judge's sheet only together with the implementer's canary file: refused if the sheet holds fewer
    than two canaries or the judge passed any of them; OK rows only for the rows the judge found OK, sha as the sheet
    carries it"""
    template = load_template(root)
    tmap = token_map(template)
    _h, rows = read_sheet(verdicts)
    _ch, canary_rows = read_sheet(canaries)
    canary_ids = {c['t'] for c in canary_rows}
    seen = [r for r in rows if r.get('t') in canary_ids]
    if len(seen) < 2:
        die(f'money-record: {verdicts}: {len(seen)} canaries in the sheet; at least 2 are required')
    missed = [r['t'] for r in seen if r.get('verdict') != 'FLIP']
    if missed or len(seen) != len(canary_ids):
        die(f'money-record: {verdicts}: the judge passed canaries {missed or sorted(canary_ids - {r["t"] for r in seen})}'
            f'; the sheet is read again by another judge')
    reg = read_registry(root, lang)
    added = Counter()
    for r in rows:
        if r.get('t') in canary_ids:
            continue
        key = tmap.get(r.get('t'))
        if key is None:
            die(f'money-record: unknown token {r.get("t")!r}')
        verdict = r.get('verdict')
        if verdict not in ('OK', 'FLIP', 'DOUBT') or not r.get('sha') or r.get('variant') not in ('both', 'fork-only'):
            die(f'money-record: bad row {r!r}')
        reg.append({'msgctxt': key[0], 'msgid': key[1], 'variant': r['variant'], 'sha': r['sha'],
                    'source': r.get('source', ''), 'verdict': verdict, 'referent': r.get('referent', '') or '',
                    'back': r.get('back', '') or ''})
        added[verdict] += 1
    write_tsv(registry_path(root, lang), REGISTRY_COLUMNS, reg, REGISTRY_COMMENT)
    print(f'money-record: {lang}: {dict(added)} recorded ({len(seen)} canaries caught)')
    return added


def cmd_record_commit(root, rules, upstream, tree_commit):
    """writes money-review/electrum-commit and money-review/translated-keys.tsv (what every language shows translated
    now): refused unless the catalog is clean at that commit (no bit 2, 4, 8, 16, 32)"""
    bits = cmd_check_all(root, rules, upstream, tree_commit)
    if bits & (2 | 4 | 8 | 16 | 32):
        die(f'record-commit: the check gives bits {bits}; nothing recorded')
    os.makedirs(money_dir(root), exist_ok=True)
    template = load_template(root)
    write_translated(root, template, translated_state(root, upstream, template))
    with open(commit_path(root), 'w', encoding='utf-8') as f:
        f.write(tree_commit + '\n')
    print(f'record-commit: {tree_commit} -> {os.path.relpath(commit_path(root), root)}, the translated keys -> '
          f'{os.path.relpath(translated_path(root), root)}')


def money_lint(root):
    """the linter of the committed tree (D4-4', E14 c): every money key whose text the FORK catalog alone shows
    (Electrum's catalog empty; the app's key forms, the fork's context-free twin included) has an OK row of that
    text's sha; every fork entry has a keys.tsv row. -> list of problems"""
    template = load_template(root)
    keys = read_keys(root)
    out = []
    loader = RealLoader(root, None)
    try:
        for lang in PLURAL_FORMS:
            ok = set()
            for r in read_registry(root, lang):
                if r['verdict'] == 'OK':
                    ok.add((r['msgctxt'], r['msgid'], r['sha']))
            loader.set(lang, electrum=False)
            for k, row in keys.items():
                if row['money'] != '1' or k not in template:
                    continue
                text = loader.served(template[k])
                if text is not None and (k[0], k[1], text_sha(text)) not in ok:
                    out.append(f'{lang}: {k!r}: money text of the fork {text!r} has no OK row')
            for k in fork_entries(root, lang):
                if k in template and k not in keys:
                    out.append(f'{lang}: {k!r}: fork entry without a keys.tsv row')
    finally:
        loader.close()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default=DEFAULT_ROOT)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('all')
    a.add_argument('--upstream', required=True)
    a.add_argument('--check', action='store_true')
    a.add_argument('--upstream-commit')
    sub.add_parser('extract')
    sub.add_parser('merge')
    c = sub.add_parser('check')
    c.add_argument('--upstream')
    s = sub.add_parser('stats')
    s.add_argument('--upstream', required=True)
    k = sub.add_parser('compile')
    k.add_argument('--out')
    k.add_argument('--strict', action='store_true')
    x = sub.add_parser('export')
    x.add_argument('--upstream')
    x.add_argument('--lang', required=True)
    x.add_argument('--what', required=True, choices=('untranslated', 'review', 'money', 'classify'))
    x.add_argument('--out', required=True)
    x.add_argument('--skip')
    i = sub.add_parser('import')
    i.add_argument('--upstream', required=True)
    i.add_argument('--lang', required=True)
    i.add_argument('--refused')
    i.add_argument('sheet')
    r = sub.add_parser('revert')
    r.add_argument('--upstream', required=True)
    r.add_argument('--lang', required=True)
    r.add_argument('tokens')
    o = sub.add_parser('override')
    o.add_argument('--lang', required=True)
    o.add_argument('--reason', required=True, choices=OVERRIDE_REASONS)
    o.add_argument('--ref', required=True)
    o.add_argument('tokens')
    y = sub.add_parser('classify')
    y.add_argument('--regex', action='store_true')
    y.add_argument('--by', default='agent', choices=('agent', 'implementer', 'coordinator'))
    y.add_argument('sheet', nargs='?')
    m = sub.add_parser('money-record')
    m.add_argument('--lang', required=True)
    m.add_argument('--canaries', required=True)
    m.add_argument('verdicts')
    rc = sub.add_parser('record-commit')
    rc.add_argument('--upstream', required=True)
    rc.add_argument('--upstream-commit', required=True)
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    rules = load_rules(root)
    try:
        if args.cmd == 'extract':
            cmd_extract(root, rules)
        elif args.cmd == 'merge':
            cmd_merge(root)
        elif args.cmd == 'check':
            errors, _w = check_fork(root, rules)
            served = cmd_check_upstream(root, rules, args.upstream) if args.upstream else []
            if args.upstream and os.path.exists(pot_path(root)):
                report_overrides(root, args.upstream, load_template(root), read_overrides(root), None)
            if errors or served:
                sys.exit(1)
        elif args.cmd == 'stats':
            cmd_stats(root, args.upstream)
        elif args.cmd == 'compile':
            cmd_compile(root, rules, args.out or os.path.join(root, 'electrum', 'platurum_locale'), args.strict)
        elif args.cmd == 'all' and args.check:
            sys.exit(cmd_check_all(root, rules, args.upstream, args.upstream_commit))
        elif args.cmd == 'all':
            if args.upstream_commit:
                require_upstream_commit(args.upstream, args.upstream_commit)
            template = cmd_extract(root, rules)
            cmd_merge(root, template)
            errors, _w = check_fork(root, rules)
            served = cmd_check_upstream(root, rules, args.upstream)
            cmd_stats(root, args.upstream, template)
            if errors or served:
                sys.exit(1)
        elif args.cmd == 'export':
            if args.what != 'classify' and not args.upstream:
                die('export: --upstream is required')
            cmd_export(root, args.upstream, args.lang, args.what, args.out,
                       read_tokens(args.skip) if args.skip else ())
        elif args.cmd == 'import':
            _acc, refused = cmd_import(root, rules, args.upstream, args.lang, args.sheet, args.refused)
            if refused:
                sys.exit(1)
        elif args.cmd == 'revert':
            cmd_revert(root, args.upstream, args.lang, read_tokens(args.tokens))
        elif args.cmd == 'override':
            cmd_override(root, args.lang, args.reason, args.ref, read_tokens(args.tokens))
        elif args.cmd == 'classify':
            cmd_classify(root, regex=args.regex, sheet=args.sheet, by=args.by)
        elif args.cmd == 'money-record':
            cmd_money_record(root, args.lang, args.verdicts, args.canaries)
        elif args.cmd == 'record-commit':
            cmd_record_commit(root, rules, args.upstream, args.upstream_commit)
    except ExtractError as e:
        die(str(e))


if __name__ == '__main__':
    main()
