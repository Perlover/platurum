#!/usr/bin/env python3
"""The fork's translation catalog: template, language files, checks, statistics, compiled .mo.

usage: i18n_tool.py [--root ROOT] COMMAND [options]

  all --upstream DIR     extract + merge + check + stats: the one command (contrib/platurum/locale/update.sh runs it
                         in Docker, without network)
  extract                write contrib/platurum/locale/platurum.pot from the code (Python _()/ngettext(), Material 3
                         QML and the plugins' qml_m3 qsTr()/qsTranslate()), with file:line references
  merge                  update contrib/platurum/locale/po/<lang>.po from the template: new entries added, vanished
                         ones marked obsolete (#~), a vanished translated entry with a near match in the new template
                         becomes that entry's fuzzy translation (#| previous msgid) and is reported as stale
  check [--upstream DIR] the fork's catalogs (errors -> exit 1); with --upstream also Electrum's catalogs: the entries
                         the format rule refuses (listed per language, and proven refused by the real loader) and the
                         entries the new rule admits that the old one refused
  stats --upstream DIR   untranslated strings per language and slice (mobile / shared / all), counting BOTH catalogs,
                         asked from the real loader (electrum/i18n.py)
  compile [--out DIR] [--strict]
                         po/<lang>.po -> <out>/<lang>/LC_MESSAGES/platurum.mo (default out: electrum/platurum_locale);
                         --strict: refuse (exit 1) if the fork's catalogs have errors

extract/merge/check(fork)/compile use the standard library only (they run in the APK build container); stats and the
Electrum part of check import electrum (they run in the test image).
--upstream DIR is the directory holding <lang>/electrum.po of Electrum's catalog (the electrum/locale submodule).
"""

import argparse
import ast
import bisect
import difflib
import gettext
import glob
import importlib.util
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

# a newly admitted Electrum entry is on a money path if its English mentions one of these
MONEY_RE = re.compile(r'\b(amount|amounts|sat|sats|satoshis?|btc|bitcoins?|fees?|feerate|pay|paid|payment|payments|'
                      r'send|sending|sent|receive|received|receiving|balance|funds?|invoice|invoices|spend|spent|'
                      r'withdraw\w*|swap|swaps|change|price|cost|capacity|reserve|less|more|minimum|maximum|max|min)\b',
                      re.I)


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


def extract_python(root):
    """[(ctx, msgid, msgid_plural, file, line)], stats"""
    out = []
    stats = Counter()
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
            msgid = vals['s'].value
            if msgid == '':
                continue
            out.append((ctx, msgid, vals['p'].value if 'p' in vals else None, rel, vals['s'].lineno))
            stats['calls'] += 1
    return out, stats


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


def extract_qml_file(path, rel):
    """[(ctx, msgid, msgid_plural, file, line)]; a numerus call (a count argument) must carry the English plural as
    its literal disambiguation, else ExtractError"""
    with open(path, encoding='utf-8') as f:
        s = f.read()
    ctx_default = os.path.splitext(os.path.basename(path))[0]
    out = []
    stats = Counter()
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
                    continue
                if j < n and s[j] == ',':
                    j += 1
            text, j = _read_strexpr(s, j)
            if text is None:
                stats['nonliteral'] += 1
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
                out.append((ctx + '|', text, disamb, rel, line))
                stats['numerus'] += 1
            else:
                out.append((ctx + '|' + disamb, text, None, rel, line))
            stats['calls'] += 1
            i = j
            continue
        i += 1
    return out, stats


def extract_qml(root):
    out = []
    stats = Counter()
    for pattern in QML_GLOBS:
        for path in sorted(glob.glob(os.path.join(root, pattern), recursive=True)):
            rel = os.path.relpath(path, root).replace(os.sep, '/')
            o, st = extract_qml_file(path, rel)
            out += o
            stats.update(st)
            stats['files'] += 1
    return out, stats


def build_template(root, rules):
    """OrderedDict key -> Entry, plus stats. Python first (files sorted), then QML."""
    py, pst = extract_python(root)
    qml, qst = extract_qml(root)
    entries = OrderedDict()
    for ctx, msgid, plural, rel, line in py + qml:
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
                raise ExtractError(f'{e.refs[0]}: {t!r} is not a valid str.format() string ({ex}); write a literal '
                                   f'brace as {{{{ or }}}}')
        if e.is_plural:
            if not plural_parity_ok(rules, e.id, e.id_plural):
                raise ExtractError(f'{e.refs[0]}: singular {e.id!r} and plural {e.id_plural!r} must carry the same '
                                   f'placeholders (the count goes into both)')
    return entries, {'python': dict(pst), 'qml': dict(qst)}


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
        write_po(path, language_header(lang), entries)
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


def check_language_file(rules, lang, path, template=None):
    """(errors, warnings) of one fork language file"""
    errors, warnings = [], []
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
                    elif form.count('\n') != e.id_plural.count('\n'):
                        warnings.append(f'{where}: form [{i}]: number of line breaks differs')
            else:
                why = rules.why_rejected(e.id, e.strs.get(0, ''))
                if why:
                    errors.append(f'{where}: {e.strs.get(0)!r}: {why}')
                elif e.strs.get(0, '').count('\n') != e.id.count('\n'):
                    warnings.append(f'{where}: number of line breaks differs')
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


def write_admitted_list(root, admitted, pinned):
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

class RealLoader:
    """electrum.i18n pointed at temporary compiled catalogs (Electrum's from --upstream, the fork's from po/)"""

    def __init__(self, root, upstream):
        if root not in sys.path:
            sys.path.insert(0, root)
        from electrum import i18n
        self.i18n = i18n
        self.tmp = tempfile.mkdtemp(prefix='platurum-i18n-')
        self.up_dir = os.path.join(self.tmp, 'electrum')
        self.fork_dir = os.path.join(self.tmp, 'fork')
        compile_upstream(upstream, self.up_dir)
        for path in sorted(glob.glob(os.path.join(po_dir(root), '*.po'))):
            lang = os.path.splitext(os.path.basename(path))[0]
            compile_po(path, os.path.join(self.fork_dir, lang, 'LC_MESSAGES', f'{DOMAIN}.mo'))
        self._saved = (i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR)
        i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = self.up_dir, self.fork_dir

    def set(self, lang):
        self.i18n.set_language(lang)

    def close(self):
        self.i18n.LOCALE_DIR, self.i18n.FORK_LOCALE_DIR = self._saved
        self.i18n.set_language('en_UK')
        shutil.rmtree(self.tmp, ignore_errors=True)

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
            for ctx in i18n._key_forms(e.ctx):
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
                    if not ok and loader.i18n._lookup(e.id_plural, e.ctx) is not None:
                        for s in slices_of(e):
                            legacy[s] += 1
                else:
                    ok = loader.i18n._lookup(e.id, e.ctx) is not None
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


def cmd_check_upstream(root, rules, upstream):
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
    pinned = pinned_entries(root)
    path = write_admitted_list(root, admitted, pinned)
    print(f'check: newly admitted list -> {os.path.relpath(path, root)} ({len(admitted)} entries, '
          f'{sum(1 for a in admitted if (a[0], a[1], a[2]) in pinned)} pinned to English by the fork)')
    return served


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default=DEFAULT_ROOT)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('all')
    a.add_argument('--upstream', required=True)
    sub.add_parser('extract')
    sub.add_parser('merge')
    c = sub.add_parser('check')
    c.add_argument('--upstream')
    s = sub.add_parser('stats')
    s.add_argument('--upstream', required=True)
    k = sub.add_parser('compile')
    k.add_argument('--out')
    k.add_argument('--strict', action='store_true')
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
            if errors or served:
                sys.exit(1)
        elif args.cmd == 'stats':
            cmd_stats(root, args.upstream)
        elif args.cmd == 'compile':
            cmd_compile(root, rules, args.out or os.path.join(root, 'electrum', 'platurum_locale'), args.strict)
        elif args.cmd == 'all':
            template = cmd_extract(root, rules)
            cmd_merge(root, template)
            errors, _w = check_fork(root, rules)
            served = cmd_check_upstream(root, rules, args.upstream)
            cmd_stats(root, args.upstream, template)
            if errors or served:
                sys.exit(1)
    except ExtractError as e:
        die(str(e))


if __name__ == '__main__':
    main()
