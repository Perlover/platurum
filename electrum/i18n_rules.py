# Platurum: the rule that decides whether a translation may be shown instead of its English source.
#
# Shared by the app (electrum/i18n.py, both the mobile and the desktop GUI) and by the catalog tool
# (contrib/platurum/locale/i18n_tool.py), which loads this file by path in the APK build container, where the
# electrum package's dependencies are absent. So: standard library only, no relative imports.
#
# A translation is accepted iff, compared with its source:
#   - it parses as a str.format() string;
#   - it has the same number of replacement fields ({}, {0}, {name}) and the same set of field names
#     (re-ordering is allowed; the number of literal chunks between the fields is NOT compared: "Open {} file" may
#     become "Открыть файл {}");
#   - it has the same multiset of Qt markers %1..%99 / %n (%L1 counts as %1);
#   - it has the same multiset of Qt rich-text tags (name + open/close; attributes ignored; <br/> counts as <br>);
#     a "<...>" whose name is not a Qt rich-text tag is plain text ("<no label>").
# A form of a plural entry is compared with msgid_plural; a form that the language's formula selects for exactly
# one n may omit the placeholder when msgid_plural has exactly one placeholder (gettext's own relaxation: "one",
# "two" forms written without the numeral).

import re
import string
from collections import Counter
from typing import Callable, Optional

QT_RICH_TEXT_TAGS = frozenset("""
    a b big blockquote br center code dd div dl dt em font h1 h2 h3 h4 h5 h6 hr i img kbd li nobr ol p pre qt s samp
    small span strong sub sup table td th thead tr tt u ul var
""".split())

_QT_MARKER_RE = re.compile(r'%L?([1-9][0-9]?|n)')
_TAG_RE = re.compile(r'<\s*(/?)\s*([A-Za-z][A-Za-z0-9]*)\b[^<>]*>')

_formatter = string.Formatter()


def format_fields(text: str) -> list:
    """The replacement-field names of a str.format() string, in order ('' for an automatic {}).
    Raises ValueError if the string does not parse."""
    return [field for _lit, field, _spec, _conv in _formatter.parse(text) if field is not None]


def qt_markers(text: str) -> Counter:
    return Counter(m.group(1) for m in _QT_MARKER_RE.finditer(text))


def rich_text_tags(text: str) -> Counter:
    return Counter((m.group(2).lower(), bool(m.group(1))) for m in _TAG_RE.finditer(text)
                   if m.group(2).lower() in QT_RICH_TEXT_TAGS)


def placeholder_count(text: str) -> int:
    """number of value slots: replacement fields + Qt markers (a source that does not parse counts its markers only)"""
    try:
        n = len(format_fields(text))
    except ValueError:
        n = 0
    return n + sum(qt_markers(text).values())


def why_rejected(source: str, translation: str, *, may_omit_single_placeholder: bool = False) -> Optional[str]:
    """None if the translation may be shown for this source, else the reason.
    Raises ValueError if the SOURCE is not a valid format string (a bug in the code, not in a catalog)."""
    fields_src = format_fields(source)  # raises on a malformed source
    try:
        fields_tr = format_fields(translation)
    except ValueError:
        return 'translation does not parse'
    if rich_text_tags(source) != rich_text_tags(translation):
        return 'rich-text tags differ'
    markers_src, markers_tr = qt_markers(source), qt_markers(translation)
    if (may_omit_single_placeholder and len(fields_src) + sum(markers_src.values()) == 1
            and not fields_tr and not markers_tr):
        return None
    if len(fields_src) != len(fields_tr):
        return 'number of replacement fields differs'
    if set(fields_src) != set(fields_tr):
        return 'replacement field names differ'
    if markers_src != markers_tr:
        return 'Qt markers (%1, %n) differ'
    return None


def is_safe(source: str, translation: str, *, may_omit_single_placeholder: bool = False) -> bool:
    return why_rejected(source, translation, may_omit_single_placeholder=may_omit_single_placeholder) is None


SINGLE_N_RANGE = range(0, 10001)


def single_n_forms(plural: Callable[[int], int]) -> frozenset:
    """indices of the plural forms that the formula selects for exactly one n in 0..10000"""
    hits = Counter(plural(n) for n in SINGLE_N_RANGE)
    return frozenset(i for i, count in hits.items() if count == 1)
