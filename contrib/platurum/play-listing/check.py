#!/usr/bin/env python3
"""Platurum (BR-365): the check of the Google Play store-listing texts, contrib/platurum/play-listing/<catalogue>/.

usage: check.py [--root DIR]

  --root DIR   the tree (default: the one this file is in); reads DIR/contrib/platurum/play-listing and the table of Play
               languages PLAY_LANG of DIR/contrib/platurum/release/play-upload.py (the ONE table: the release notes'
               upload uses it too; read here as a literal, the file is never run)

One directory per language that Play offers: every catalogue of PLAY_LANG whose Play code is not None (en and the
catalogues of contrib/platurum/locale/po), named by the catalogue (en, de_DE, …), holding exactly three files, each the
text of one field of the listing exactly as it is sent to Play:

  title.txt               the app name, at most 30 characters, one line
  short-description.txt   the short description, at most 80 characters, one line
  full-description.txt    the full description, at most 4000 characters

Characters are Unicode code points (a line end counts as one). Every file: UTF-8, no byte order mark, LF only, no line
end after the last line, not empty, no space at its start or end nor at the end of a line,
in Unicode NFC form. Refused, one line each, exit 1:
"refused: play listing: missing ar_SA, fa_IR" · "refused: play listing: de_DE: title.txt: 31 characters (30 at most)" ·
an extra directory (a catalogue without a Play language, such as eo_UY, or one the table does not name) or file; in
ja_JP, zh_CN and zh_TW an ASCII space right after full-width punctuation; an invisible character — control characters (Cc; the line end has the rules above), format
characters (Cf: bidi marks, embeddings, overrides and isolates, zero widths, the soft hyphen) and the separators
U+2028, U+2029 — except U+200C ZERO WIDTH NON-JOINER in fa_IR (Persian spelling); markup; an emoji; a link or a domain
other than platurum.app and https://platurum.app; a title without Platurum; a full description without the publisher
line's "Perlover Traffic s.r.o." or not ending with https://platurum.app.

How the texts are made (the segments, the one ordered list of sentences a long language drops, translators, blind
back-translation, second readers): README.md next to this file.
"""
import argparse
import ast
import os
import re
import sys
import unicodedata

FILES = (('title.txt', 30, False), ('short-description.txt', 80, False), ('full-description.txt', 4000, True))
# languages written without spaces between sentences: no ASCII space right after full-width punctuation
CJK = ('ja_JP', 'zh_CN', 'zh_TW')
_CJK_SPACE = re.compile('[\u3002\uff0e\uff01\uff1f\u3001\uff0c\uff1a\uff1b\u300d\u300f\uff09] ')
SITE = 'https://platurum.app'
PUBLISHER = 'Perlover Traffic s.r.o.'
ALLOWED_LINKS = {'platurum.app', SITE}
_MARKUP_EMOJI = (
    (re.compile(r'<\s*/?\s*[A-Za-z]'), 'markup'),
    (re.compile(r'\*\*|__|`|\]\(|^#|\[[^\]]*\]', re.M), 'markup'),
    (re.compile('[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f]'), 'an emoji'),
)
_LINK = re.compile(r'(?i)\b(?:https?://|www\.)[^\s<>"«»]*|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|app|io|dev|info|me|co|ru|de)\b')


def _controls(s, lang):
    """the invisible code points of s, in order of first appearance; the line end has its own rules"""
    out = []
    for c in s:
        if c == '\n':
            continue
        if c == '\u200c' and lang == 'fa_IR':
            continue
        if unicodedata.category(c) in ('Cc', 'Cf', 'Zl', 'Zp') and c not in out:
            out.append(c)
    return out


def play_lang(root):
    """PLAY_LANG of contrib/platurum/release/play-upload.py, read as a literal"""
    path = os.path.join(root, 'contrib', 'platurum', 'release', 'play-upload.py')
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'PLAY_LANG' for t in node.targets):
            table = ast.literal_eval(node.value)
            if isinstance(table, dict):
                return table
    raise ValueError('no PLAY_LANG')


def file_errors(path, lang, name, limit, multiline):
    """the errors of one field file (an empty list: the file is good)"""
    try:
        with open(path, 'rb') as f:
            raw = f.read()
    except OSError as e:
        return [f'cannot be read ({e.strerror})']
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return ['not UTF-8']
    errors = []
    if text.startswith('\ufeff'):
        errors.append('a byte order mark')
        text = text[1:]
    if '\r' in text:
        errors.append('a CR line end (LF only)')
    if text.endswith('\n'):
        errors.append('a line end after the last line')
    body = text.rstrip('\n')
    if body.strip() == '':
        errors.append('empty')
    elif body != body.strip():
        errors.append('a space at its start or end')
    if any(line != line.rstrip() for line in body.replace('\r', '').split('\n')):
        errors.append('a space at the end of a line')
    if unicodedata.normalize('NFC', text) != text:
        errors.append('not in Unicode NFC form')
    if not multiline and '\n' in body:
        errors.append('more than one line')
    if len(text) > limit:
        errors.append(f'{len(text)} characters ({limit} at most)')
    bad = _controls(text.replace('\r', ''), lang)
    if bad:
        errors.append('an invisible character ' + ', '.join('U+%04X' % ord(c) for c in bad))
    if lang in CJK and _CJK_SPACE.search(text):
        errors.append('a space after full-width punctuation')
    for rx, what in _MARKUP_EMOJI:
        if rx.search(text):
            errors.append(what)
    for m in _LINK.finditer(text):
        link = m.group(0).rstrip('.,;:!?)')
        if link.lower() not in ALLOWED_LINKS:
            errors.append(f'a link other than platurum.app: {link[:40]!r}')
    if name == 'title.txt' and 'Platurum' not in text:
        errors.append('no Platurum')
    if name == 'full-description.txt':
        if PUBLISHER not in text:
            errors.append(f'no "{PUBLISHER}"')
        if not text.endswith(SITE):
            errors.append(f'does not end with {SITE}')
    return errors


def check(root):
    """the refusal lines (an empty list: the check passes)"""
    base = os.path.join(root, 'contrib', 'platurum', 'play-listing')
    try:
        table = play_lang(root)
    except (OSError, SyntaxError, ValueError):
        return ['refused: play listing: cannot read PLAY_LANG of contrib/platurum/release/play-upload.py']
    want = sorted(c for c, code in table.items() if code)
    if not os.path.isdir(base):
        return ['refused: play listing: no contrib/platurum/play-listing']
    out = []
    present = []
    for name in sorted(os.listdir(base)):
        path = os.path.join(base, name)
        if os.path.isfile(path) and name in ('check.py', 'README.md'):
            continue
        if name == '__pycache__':   # Python's own cache of check.py (git-ignored), not a language
            continue
        if not os.path.isdir(path) or os.path.islink(path):
            out.append(f'refused: play listing: {name}: not a language directory')
        elif name not in table:
            out.append(f'refused: play listing: {name}: no row in the table of Play languages (play-upload.py PLAY_LANG)')
        elif not table[name]:
            out.append(f'refused: play listing: {name}: Play offers no such language')
        else:
            present.append(name)
    missing = [c for c in want if c not in present]
    if missing:
        out.append(f'refused: play listing: missing {", ".join(missing)}')
    for lang in present:
        d = os.path.join(base, lang)
        names = set(os.listdir(d))
        for extra in sorted(names - {f for f, _, _ in FILES}):
            out.append(f'refused: play listing: {lang}: {extra}: not one of the three field files')
        for f, limit, multiline in FILES:
            p = os.path.join(d, f)
            if f not in names or os.path.islink(p) or not os.path.isfile(p):
                out.append(f'refused: play listing: {lang}: missing {f}')
                continue
            for e in file_errors(p, lang, f, limit, multiline):
                out.append(f'refused: play listing: {lang}: {f}: {e}')
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='the check of the Google Play store-listing texts (see the docstring)')
    ap.add_argument('--root', default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))))
    args = ap.parse_args(argv)
    out = check(args.root)
    for line in out:
        print(line)
    if out:
        return 1
    print('play listing: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
