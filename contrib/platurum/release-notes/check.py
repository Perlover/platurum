#!/usr/bin/env python3
"""Platurum (BR-256): the check of the release notes, contrib/platurum/release-notes/<version>/<lang>.txt.

usage: check.py [--root DIR] [--release VERSION]

  (no --release)     the format only, over every version directory (the general run: the cell
                     tests/qml/test_qml_whats_new.py::TestReleaseNotesOfTheTree runs this command over the tree): a
                     directory is a version MAJOR.MINOR.PATCH above WHATSNEW_FLOOR, it holds en.txt (the reference
                     text), every file is en.txt or <catalogue>.txt of a language of contrib/platurum/locale/po, and
                     every file has the format below. A draft (en.txt and ru_RU.txt only) passes: completeness is a
                     release step.
  --release V        the release check (contrib/platurum/release/release-tag.sh, on the files of the tag's commit):
                     for V above WHATSNEW_FLOOR, the directory V exists, and every version directory up to V holds
                     en.txt and one file per po/<lang>.po, all in the format. For V up to WHATSNEW_FLOOR there is
                     nothing to check. Exit 1 with one line per refusal:
                     "refused: release notes of 1.0.1: missing ar_SA, fa_IR"
                     "refused: release notes of 1.0.1: de_DE: 512 characters (500 at most)"
  --root DIR         the tree (default: the one this file is in); reads DIR/contrib/platurum/release-notes and
                     DIR/contrib/platurum/locale/po

The format (design whats-new v2 8.2): UTF-8 with LF line ends and a line end after the last item; every line is
"• " and one item, 3 to 7 lines, no empty line; the whole file at most 500 characters (Unicode code points, the
markers and the line ends between items counted, the last line end not: the limit of the "What's new" field of
Google Play, which takes the same file); no markup, links or emoji. The rule of the words (plain words, no calls to
action, no praise, no names of other services; one text for every build of the version) is the writer's, not this
check's.
"""
import argparse
import os
import re
import sys

# the last version without the mechanism: no notes up to it (electrum/gui/qml/qenews.py WHATSNEW_FLOOR, release-tag.sh)
WHATSNEW_FLOOR = '1.0.0'
MAX_CHARS = 500
MIN_ITEMS, MAX_ITEMS = 3, 7
REFERENCE = 'en'
MARKER = '• '

_VERSION_RE = re.compile(r'^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')
# markup, links and emoji: an HTML tag, Markdown emphasis, code or link syntax, a URL, pictographs and their variation
_FORBIDDEN = (
    (re.compile(r'<\s*/?\s*[A-Za-z]'), 'markup'),
    (re.compile(r'\*\*|__|`|\]\(|^#|\[[^\]]*\]'), 'markup'),
    (re.compile(r'(?i)\b(?:https?://|www\.)|\b[\w.-]+\.(?:com|org|net|app|io)\b'), 'a link'),
    (re.compile('[\U0001F000-\U0001FAFF☀-➿️‍]'), 'an emoji'),
)


def vt(v):
    m = _VERSION_RE.match(v)
    return tuple(int(x) for x in m.groups()) if m else None


def file_errors(path):
    """the format errors of one notes file (an empty list: the file is good)"""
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
    if text.startswith('﻿'):
        errors.append('a byte order mark')
    if '\r' in text:
        errors.append('a CR line end (LF only)')
        text = text.replace('\r\n', '\n')  # (the rest is checked as if the line ends were LF)
    if not text.endswith('\n'):
        errors.append('no line end after the last item')
    body = text[:-1] if text.endswith('\n') else text
    lines = body.split('\n')
    if any(line.strip() == '' for line in lines):
        errors.append('an empty line')
    items = [line for line in lines if line.strip() != '']
    for line in items:
        if not line.startswith(MARKER) or line[len(MARKER):].strip() == '' or line != line.rstrip() \
                or line[len(MARKER):] != line[len(MARKER):].lstrip():
            errors.append(f'a line that is not "• item": {line[:40]!r}')
        elif '•' in line[len(MARKER):]:
            errors.append(f'two items on one line: {line[:40]!r}')
        if '\t' in line:
            errors.append('a tab')
        for rx, what in _FORBIDDEN:
            if rx.search(line[len(MARKER):] if line.startswith(MARKER) else line):
                errors.append(f'{what}: {line[:40]!r}')
                break
    if not MIN_ITEMS <= len(items) <= MAX_ITEMS:
        errors.append(f'{len(items)} items ({MIN_ITEMS} to {MAX_ITEMS})')
    if len(body) > MAX_CHARS:
        errors.append(f'{len(body)} characters ({MAX_CHARS} at most)')
    return errors


def languages(root):
    po = os.path.join(root, 'contrib', 'platurum', 'locale', 'po')
    return sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))


def check(root, release=None):
    """the refusal lines (an empty list: the check passes)"""
    notes = os.path.join(root, 'contrib', 'platurum', 'release-notes')
    floor = vt(WHATSNEW_FLOOR)
    out = []
    if release is not None:
        if vt(release) is None:
            return [f'refused: release notes: {release!r} is not a version MAJOR.MINOR.PATCH']
        if vt(release) <= floor:
            return []
    try:
        langs = languages(root)
    except OSError:
        return ['refused: release notes: no contrib/platurum/locale/po']
    allowed = {REFERENCE} | set(langs)
    if not os.path.isdir(notes):
        return [f'refused: release notes of {release}: no contrib/platurum/release-notes'] if release else []
    versions = []
    for name in sorted(os.listdir(notes)):
        path = os.path.join(notes, name)
        if not os.path.isdir(path):
            continue
        t = vt(name)
        if t is None:
            out.append(f'refused: release notes: {name}: not a version directory')
        elif t <= floor:
            out.append(f'refused: release notes of {name}: a version up to {WHATSNEW_FLOOR} has no notes')
        else:
            versions.append(name)
    versions.sort(key=vt)
    if release is not None:
        if release not in versions:
            out.append(f'refused: release notes of {release}: no directory {release}')
        versions = [v for v in versions if vt(v) <= vt(release)]
    for v in versions:
        d = os.path.join(notes, v)
        names = sorted(os.listdir(d))
        present = set()
        for n in names:
            lang = n[:-4] if n.endswith('.txt') else None
            if lang is None or lang not in allowed or not os.path.isfile(os.path.join(d, n)):
                out.append(f'refused: release notes of {v}: {n}: not en.txt nor <language>.txt of locale/po')
                continue
            present.add(lang)
            for e in file_errors(os.path.join(d, n)):
                out.append(f'refused: release notes of {v}: {lang}: {e}')
        if REFERENCE not in present:
            out.append(f'refused: release notes of {v}: no en.txt')
        if release is not None:
            missing = [lang for lang in langs if lang not in present]
            if missing:
                out.append(f'refused: release notes of {v}: missing {", ".join(missing)}')
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='the check of the release notes (see the docstring)')
    ap.add_argument('--root', default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))))
    ap.add_argument('--release', default=None)
    args = ap.parse_args(argv)
    out = check(args.root, args.release)
    for line in out:
        print(line)
    if out:
        return 1
    what = f'release {args.release}' if args.release else 'format'
    print(f'release notes: {what}: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
