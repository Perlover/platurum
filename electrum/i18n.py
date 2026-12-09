#!/usr/bin/env python
#
# Electrum - lightweight Bitcoin client
# Copyright (C) 2012 thomasv@gitorious
#
# Permission is hereby granted, free of charge, to any person
# obtaining a copy of this software and associated documentation files
# (the "Software"), to deal in the Software without restriction,
# including without limitation the rights to use, copy, modify, merge,
# publish, distribute, sublicense, and/or sell copies of the Software,
# and to permit persons to whom the Software is furnished to do so,
# subject to the following conditions:
#
# The above copyright notice and this permission notice shall be
# included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
# EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
# MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
# NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS
# BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
# ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
# CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
import functools
import json
import os
import re
import unicodedata
from typing import Optional

import gettext

from .logging import get_logger
from . import i18n_rules


_logger = get_logger(__name__)
LOCALE_DIR = os.path.join(os.path.dirname(__file__), 'locale', 'locale')
# Platurum: the fork's own catalog (domain "platurum"), compiled from contrib/platurum/locale/po/*.po by
# contrib/platurum/locale/i18n_tool.py (git-ignored here; make_apk.sh builds it into the APK). It is looked up before
# Electrum's catalog: a translation present in it wins, a string absent from it falls back to Electrum's, a string
# absent from both stays English.
FORK_LOCALE_DIR = os.path.join(os.path.dirname(__file__), 'platurum_locale')
FORK_DOMAIN = 'platurum'


def _get_null_translations():
    """Returns a gettext Translations obj with translations explicitly disabled."""
    return gettext.translation('electrum', fallback=True, class_=gettext.NullTranslations)


# Set initial default language to None. i.e. translations explicitly disabled.
# The main script or GUIs can call set_language to enable translations.
_language = _get_null_translations()  # Electrum's catalog
_fork_language = _get_null_translations()  # Platurum: the fork's catalog


def _ensure_translation_keeps_format_string_syntax_similar(translator):
    """This checks that the source string is syntactically similar to the translated string.
    If not, translations are rejected by falling back to the source string.
    (Platurum: the rule itself is electrum/i18n_rules.py, shared with the catalog tool.)
    """
    @functools.wraps(translator)
    def safe_translator(msg: str, **kwargs):
        translation = translator(msg, **kwargs)
        reason = i18n_rules.why_rejected(msg, translation)  # raises ValueError on a malformed source
        if reason:
            _logger.warning(f"rejected translation string: {reason}. original={msg!r}. {translation=!r}",
                            only_once=True)
            return msg
        return translation
    return safe_translator


def _key_forms(context: Optional[str]) -> list:
    """Platurum: the keys a string is looked up under, most specific first: its context, the context with the "|"
    suffix toggled (lconvert writes QML contexts as "File|"), no context."""
    if not context:
        return [None]
    toggled = context[:-1] if context[-1] == "|" else context + "|"
    return [context, toggled, None]


def _catalogs():
    """(catalog dict, is_fork) in lookup order: the fork's, then Electrum's. NullTranslations has no entries."""
    return ((getattr(_fork_language, '_catalog', None) or {}, True),
            (getattr(_language, '_catalog', None) or {}, False))


def _rejected(source: str, translation: str, **kwargs) -> bool:
    reason = i18n_rules.why_rejected(source, translation, **kwargs)
    if reason:
        _logger.warning(f"rejected translation string: {reason}. original={source!r}. {translation=!r}",
                        only_once=True)
    return reason is not None


def _lookup(msg: str, context: Optional[str]) -> Optional[str]:
    """Platurum: the translation of msg, or None. For each key form (most specific first) the fork's catalog is asked
    before Electrum's: a fork entry wins whatever its text (an entry equal to the English source is a decision, e.g.
    English pinned over a wrong Electrum text); an Electrum entry counts only if it differs from the source (as
    upstream). A candidate that breaks the format rule is skipped, so the next source is tried."""
    for ctx in _key_forms(context):
        key = msg if ctx is None else f"{ctx}\x04{msg}"
        for catalog, is_fork in _catalogs():
            out = catalog.get(key)
            if not out or (not is_fork and out == msg):
                continue
            if not _rejected(msg, out):
                return out
    return None


# note: do not use old-style (%) formatting inside translations,
#       as syntactically incorrectly translated strings often raise exceptions (see #3237).
#       e.g. consider  _("Connected to %d nodes.") % n            # <- raises. do NOT use
#                      >>> "Connecté aux noeuds" % n
#                      TypeError: not all arguments converted during string formatting
# note: f-strings cannot be translated! see https://stackoverflow.com/q/49797658
#       So this does NOT work:   _(f"My name: {name}")            # <- cannot be translated. do NOT use
#       instead use .format:     _("My name: {}").format(name)    # <- works. prefer this way.
# note: positional and keyword-based substitution also works with str.format().
#       These give more flexibility to translators: it allows reordering the substituted values.
#       However, only if the translators understand and use it correctly!
#          _("time left: {0} minutes, {1} seconds").format(t//60, t%60)                   # <- works. ok to use
#          _("time left: {mins} minutes, {secs} seconds").format(mins=t//60, secs=t%60)   # <- works, but too complex
# note (Platurum): a string with a count goes through ngettext, never _():
#          ngettext("{} block", "{} blocks", n).format(n)
# Platurum (BR-128): a text written right to left (Persian, Arabic) that starts with a Latin word ("Lightning ...",
# "Electrum ...") or with a placeholder later filled with a figure ("%1 is your money ...") is laid out left to right by
# Qt (the first strong character sets the direction of a paragraph), and its words read in the wrong order. While the
# switch below is on, such a translation gets one RIGHT-TO-LEFT MARK (U+200F) in front: an invisible character that
# makes the paragraph right to left. Off by default: only the phone's start (run_electrum, the qml GUI, right after
# set_language) turns it on, so the desktop, the CLI and the tests see the catalog's text as it is.
RTL_MARK = '\u200f'
_rtl_paragraph_marks = False
# what a text is read past before its first letter: markup of a rich or styled text, an entity
_MARKUP = re.compile(r'<[^>]*>|&[A-Za-z]+;|&#[0-9]+;')
# a placeholder of a Qt (%1, %n, %L1) or Python ({}, {0}, {name}, %s, %d, %(name)s) format string
_PLACEHOLDER = re.compile(r'%(?:[0-9]+|n|L[0-9]+|\([A-Za-z_][A-Za-z_0-9]*\)[sdif]|[sdif])|\{[^{}]*\}')


def set_rtl_paragraph_marks(on: bool) -> None:
    """Platurum (BR-128): turn the right-to-left mark of translations on or off (see RTL_MARK)"""
    global _rtl_paragraph_marks
    _rtl_paragraph_marks = bool(on)


def rtl_paragraph_marks() -> bool:
    return _rtl_paragraph_marks


def is_rtl_language(code: Optional[str]) -> bool:
    """Platurum (BR-138): is the language of this code (a key of `languages`, or a locale name such as 'ar_EG') written
    right to left? The catalogs written right to left are Arabic and Persian."""
    return bool(code) and code.replace('-', '_').split('_')[0].lower() in ('ar', 'fa')


def needs_rtl_mark(text: str) -> bool:
    """Platurum (BR-128): does this translation need the right-to-left mark? It holds a right-to-left letter (bidi
    class R or AL), and read from its start, markup skipped, a Latin letter (bidi L) or a placeholder comes before any
    right-to-left letter."""
    if not any(unicodedata.bidirectional(c) in ('R', 'AL') for c in text):
        return False
    i = 0
    while i < len(text):
        m = _MARKUP.match(text, i)
        if m:
            i = m.end()
            continue
        if _PLACEHOLDER.match(text, i):
            return True
        bidi = unicodedata.bidirectional(text[i])
        if bidi in ('R', 'AL'):
            return False
        if bidi == 'L':
            return True
        i += 1
    return False


def _shown(text: str) -> str:
    """the translation as it is returned: with the right-to-left mark while the switch is on and the text needs it"""
    if _rtl_paragraph_marks and needs_rtl_mark(text):
        return RTL_MARK + text
    return text


def _(msg: str, *, context=None) -> str:
    if msg == "":
        return ""  # empty string must not be translated. see #7158
    out = _lookup(msg, context)
    return msg if out is None else _shown(out)


def _single_n_forms(translations) -> frozenset:
    """Platurum: the plural forms of this catalog that its formula selects for exactly one n (cached on it)"""
    forms = getattr(translations, '_platurum_single_n_forms', None)
    if forms is None:
        forms = i18n_rules.single_n_forms(translations.plural)
        translations._platurum_single_n_forms = forms
    return forms


def ngettext(singular: str, plural: str, n: int, *, context: Optional[str] = None) -> str:
    """Platurum: the form of a string with a count (_ngettext), with the right-to-left mark of BR-128 when needed"""
    return _shown(_ngettext(singular, plural, n, context=context))


def _ngettext(singular: str, plural: str, n: int, *, context: Optional[str] = None) -> str:
    """Platurum: the form of a string with a count that the language's Plural-Forms selects for n.

    Order: a plural entry of the fork's catalog, then of Electrum's (per key form, most specific first); then the
    legacy lookup of the old single-form msgid through _() (n == 1: the singular, then the plural; else the plural),
    so a language that only has the old one-form translation keeps showing it; then English by n == 1.
    Every form is checked against `plural` (the text that carries the count).
    """
    for ctx in _key_forms(context):
        key = singular if ctx is None else f"{ctx}\x04{singular}"
        for translations in (_fork_language, _language):
            catalog = getattr(translations, '_catalog', None)
            if not catalog:
                continue
            try:  # a Plural-Forms formula that fails for this n (n/0) skips the catalog, never stops the caller
                index = translations.plural(n)
                out = catalog.get((key, index))
                may_omit = bool(out) and index in _single_n_forms(translations)
            except Exception as e:
                _logger.warning(f"plural formula of a catalog failed for n={n!r}: {e!r}", only_once=True)
                continue
            if not out:
                continue
            if not _rejected(plural, out, may_omit_single_placeholder=may_omit):
                return out
    for old in ((singular, plural) if n == 1 else (plural,)):
        out = _lookup(old, context)
        if out is not None:
            return out
    return singular if n == 1 else plural


def _load_fork_translations(x: str):
    """Platurum: the fork's catalog for language x; never stops the app (an unreadable .mo, or a Plural-Forms
    formula that does not parse or fails to compute for some n in i18n_rules.SINGLE_N_RANGE, leaves the fork's catalog
    empty; Electrum's still applies)."""
    try:
        t = gettext.translation(FORK_DOMAIN, FORK_LOCALE_DIR, fallback=True, languages=[x])
        if getattr(t, 'plural', None) is not None:
            _single_n_forms(t)  # computes the formula once for every n of the range (and caches the result on t)
        return t
    except Exception as e:
        _logger.warning(f"could not load the fork's catalog for {x!r} from {FORK_LOCALE_DIR!r}: {e!r}")
        return _get_null_translations()


def set_language(x: Optional[str]) -> None:
    _logger.info(f"setting language to {x!r}")
    global _language, _fork_language
    if not x:
        return
    if x.startswith("en_"):
        # Setting the language to "English" is a protected special-case:
        # we disable all translations and use the source strings.
        _language = _get_null_translations()
        _fork_language = _get_null_translations()
    else:
        _language = gettext.translation('electrum', LOCALE_DIR, fallback=True, languages=[x])
        _fork_language = _load_fork_translations(x)


# note: The values (human-visible lang names) should be either in English or in their own lang,
#       but NOT translated to the currently selected lang.
#       e.g. "fr_FR" we could show as either "French" or "Francais", or even as "French - Francais",
#       but it is evil to show it as "Franzosisch". How am I supposed to switch back to English from Korean??? :)
languages = {
    '': _('Default'),
    'ar_SA': 'Arabic',
    'bg_BG': 'Bulgarian',
    'cs_CZ': 'Czech',
    'da_DK': 'Danish',
    'de_DE': 'German',
    'el_GR': 'Greek',
    'eo_UY': 'Esperanto',
    'en_UK': 'English',  # selecting this guarantees seeing the untranslated source strings
    'es_ES': 'Spanish',
    'fa_IR': 'Persian',
    'fr_FR': 'French',
    'hu_HU': 'Hungarian',
    'hy_AM': 'Armenian',
    'id_ID': 'Indonesian',
    'it_IT': 'Italian',
    'ja_JP': 'Japanese',
    'ky_KG': 'Kyrgyz',
    'lv_LV': 'Latvian',
    'nb_NO': 'Norwegian Bokmal',
    'nl_NL': 'Dutch',
    'pl_PL': 'Polish',
    'pt_BR': 'Portuguese (Brazil)',
    'pt_PT': 'Portuguese',
    'ro_RO': 'Romanian',
    'ru_RU': 'Russian',
    'sk_SK': 'Slovak',
    'sl_SI': 'Slovenian',
    'sv_SE': 'Swedish',
    'ta_IN': 'Tamil',
    'th_TH': 'Thai',
    'tr_TR': 'Turkish',
    'uk_UA': 'Ukrainian',
    'vi_VN': 'Vietnamese',
    'zh_CN': 'Chinese Simplified',
    'zh_TW': 'Chinese Traditional',
}
assert '' in languages

# Platurum (BR-63): the name of each language in that language, as a language picker shows it (the mobile GUI's list,
# electrum/gui/qml/qeconfig.py); the keys are those of `languages`, the stored code stays the same
NATIVE_LANGUAGE_NAMES = {
    'ar_SA': 'العربية',
    'bg_BG': 'Български',
    'cs_CZ': 'Čeština',
    'da_DK': 'Dansk',
    'de_DE': 'Deutsch',
    'el_GR': 'Ελληνικά',
    'eo_UY': 'Esperanto',
    'en_UK': 'English',
    'es_ES': 'Español',
    'fa_IR': 'فارسی',
    'fr_FR': 'Français',
    'hu_HU': 'Magyar',
    'hy_AM': 'Հայերեն',
    'id_ID': 'Bahasa Indonesia',
    'it_IT': 'Italiano',
    'ja_JP': '日本語',
    'ky_KG': 'Кыргызча',
    'lv_LV': 'Latviešu',
    'nb_NO': 'Norsk bokmål',
    'nl_NL': 'Nederlands',
    'pl_PL': 'Polski',
    'pt_BR': 'Português (Brasil)',
    'pt_PT': 'Português (Portugal)',
    'ro_RO': 'Română',
    'ru_RU': 'Русский',
    'sk_SK': 'Slovenčina',
    'sl_SI': 'Slovenščina',
    'sv_SE': 'Svenska',
    'ta_IN': 'தமிழ்',
    'th_TH': 'ไทย',
    'tr_TR': 'Türkçe',
    'uk_UA': 'Українська',
    'vi_VN': 'Tiếng Việt',
    'zh_CN': '简体中文',
    'zh_TW': '繁體中文',
}


def get_native_lang_names() -> dict[str, str]:
    """Platurum (BR-63): lang_code -> the language's own name, no completion percent: "Default" first (translated now,
    when the list is asked for, not when this module was imported), then English, then the others by their own names
    (accents ignored, so "Čeština" sorts with C; the scripts other than Latin follow the Latin ones)."""
    import unicodedata

    def sort_key(code):
        name = NATIVE_LANGUAGE_NAMES[code]
        folded = ''.join(c for c in unicodedata.normalize('NFKD', name) if not unicodedata.combining(c))
        return folded.casefold(), code
    out = {'': _('Default'), 'en_UK': NATIVE_LANGUAGE_NAMES['en_UK']}
    for code in sorted((c for c in languages if c not in ('', 'en_UK')), key=sort_key):
        out[code] = NATIVE_LANGUAGE_NAMES[code]
    return out


def get_gui_lang_names(*, show_completion_percent: bool = True) -> dict[str, str]:
    """Returns a  lang_code -> lang_name  mapping, sorted.

    If show_completion_percent is True, lang_name includes a % estimate for translation completeness.
    """
    # calc catalog sizes
    if show_completion_percent:
        stats = _get_stats()
    # sort ("Default" first, then "English", then lexicographically sorted names)
    languages_copy = languages.copy()
    lang_pair_default = ("", languages_copy.pop("")) # pop "Default"
    lang_pair_english = ("en_UK", languages_copy.pop("en_UK")) # pop "English"
    lang_pairs_sorted = sorted(languages_copy.items(), key=lambda x: x[1])
    # fancy names
    gui_lang_names = {}  # type: dict[str, str]
    gui_lang_names[lang_pair_default[0]] = lang_pair_default[1]
    gui_lang_names[lang_pair_english[0]] = lang_pair_english[1]
    for lang_code, lang_name in lang_pairs_sorted:
        if show_completion_percent and stats:
            source_str_cnt = max(stats["source_string_count"], 1)  # avoid div-by-zero
            try:
                lang_data = stats["translations"][lang_code]
            except KeyError as e:
                _logger.warning(f"missing language from stats.json: {e!r}")
                catalog_percent = "??"
            else:
                translated_str_cnt = lang_data["string_count"]
                catalog_percent = round(100 * translated_str_cnt / source_str_cnt)
            gui_lang_names[lang_code] = f"{lang_name} ({catalog_percent}%)"
        else:
            gui_lang_names[lang_code] = lang_name
    return gui_lang_names


_stats = None
def _get_stats() -> dict:
    global _stats
    if _stats is None:
        fname = f"{LOCALE_DIR}/stats.json"
        try:
            with open(fname, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as e:  # we tolerate the file missing
            # This can happen e.g. when running from git clone if user did not run build_locale.sh.
            _logger.info(f"failed to open stats file {fname!r} - built locale (translations) missing??: {e!r}")
            _stats = {}
        else:  # found file. if it is there, it MUST parse correctly
            _stats = json.loads(text)
    return _stats
