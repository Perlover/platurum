"""Helpers for the translation-catalog cells (track i18n-core): build small .po files, compile them with the shipped
compiler (contrib/platurum/locale/i18n_tool.py), point the real loader (electrum/i18n.py) at them, and restore the
loader's state afterwards (both catalogs Null, both directory globals as they were)."""

import importlib.util
import os
import shutil
import tempfile
import unittest

from electrum import i18n

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TOOL_PATH = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py')


def load_tool():
    spec = importlib.util.spec_from_file_location('platurum_i18n_tool', TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TOOL = load_tool()

RU_PLURAL = ('nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 '
             ': 2);')
AR_PLURAL = 'nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);'


def po_text(entries, plural_forms=RU_PLURAL, lang='ru_RU'):
    """entries: dicts with id, str (singular) or plural + strs (list), optional ctx, fuzzy, flags (a list such as
    ['qt-format'])"""
    q = TOOL._quote
    out = ['msgid ""', 'msgstr ""', q(f'Language: {lang}\n'), q('Content-Type: text/plain; charset=UTF-8\n'),
           q(f'Plural-Forms: {plural_forms}\n'), '']
    for e in entries:
        if e.get('fuzzy') or e.get('flags'):
            out.append('#, ' + ', '.join((['fuzzy'] if e.get('fuzzy') else []) + list(e.get('flags', ()))))
        if e.get('obsolete'):
            p = '#~ '
        else:
            p = ''
        if e.get('ctx') is not None:
            out.append(f'{p}msgctxt {q(e["ctx"])}')
        out.append(f'{p}msgid {q(e["id"])}')
        if 'plural' in e:
            out.append(f'{p}msgid_plural {q(e["plural"])}')
            for i, s in enumerate(e['strs']):
                out.append(f'{p}msgstr[{i}] {q(s)}')
        else:
            out.append(f'{p}msgstr {q(e["str"])}')
        out.append('')
    return '\n'.join(out)


class LoaderStateMixin(unittest.TestCase):
    """Every case gets fresh temp dirs (gettext caches translations by path) and leaves the loader as it found it."""

    def setUp(self):
        super().setUp()
        saved = (i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR)
        self.tmp = tempfile.mkdtemp(prefix='i18n-cell-')
        self._n = 0

        def restore():
            i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = saved
            i18n._language = i18n._get_null_translations()
            i18n._fork_language = i18n._get_null_translations()
            shutil.rmtree(self.tmp, ignore_errors=True)
        self.addCleanup(restore)

    def compile_dir(self, domain, lang, text):
        """compile a .po text with the shipped compiler into a fresh locale dir; returns the dir"""
        self._n += 1
        base = os.path.join(self.tmp, f'{domain}-{self._n}')
        po = os.path.join(base, f'{lang}.po')
        os.makedirs(base)
        with open(po, 'w', encoding='utf-8') as f:
            f.write(text)
        TOOL.compile_po(po, os.path.join(base, lang, 'LC_MESSAGES', f'{domain}.mo'))
        return base

    def install(self, lang='ru_RU', *, fork=None, electrum=None, plural_forms=RU_PLURAL):
        """fork / electrum: lists of entry dicts (None = no catalog file for that domain)"""
        self._n += 1
        empty = os.path.join(self.tmp, f'empty-{self._n}')
        os.makedirs(empty)
        i18n.FORK_LOCALE_DIR = (self.compile_dir('platurum', lang, po_text(fork, plural_forms, lang))
                                if fork is not None else empty)
        i18n.LOCALE_DIR = (self.compile_dir('electrum', lang, po_text(electrum, plural_forms, lang))
                           if electrum is not None else empty)
        i18n.set_language(lang)

    def install_shipped_fork(self, lang='ru_RU'):
        """the committed contrib/platurum/locale/po/<lang>.po, compiled by the shipped compiler; no Electrum catalog"""
        self._n += 1
        out = os.path.join(self.tmp, f'shipped-{self._n}')
        TOOL.compile_po(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', f'{lang}.po'),
                        os.path.join(out, lang, 'LC_MESSAGES', 'platurum.mo'))
        empty = os.path.join(self.tmp, f'empty-{self._n}')
        os.makedirs(empty)
        i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = out, empty
        i18n.set_language(lang)
