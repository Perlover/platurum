# Copyright (C) 2023 The Electrum developers
# Distributed under the MIT software license, see the accompanying
# file LICENCE or http://www.opensource.org/licenses/mit-license.php
#
# Note: try not to import modules from electrum, or at least from GUIs.
#       This is to avoid evaluating module-level string-translations before we get
#       a chance to set the default language.

from typing import Optional

from electrum import platform
from electrum.i18n import languages
from electrum.logging import get_logger


_logger = get_logger(__name__)

jLocale = None
if platform.is_android():
    from jnius import autoclass, cast
    jLocale = autoclass("java.util.Locale")


# Platurum (BR-127): the phone's locale names a language, often with a region or a script the catalogues do not
# spell out (Java's Locale.toString(): "de_AT", "zh_CN_#Hans", "ar_EG_#u-nu-arab", a bare "de"); it is mapped to the
# catalogue of its language instead of falling back to English.
# Java spells three languages with their withdrawn ISO codes (Indonesian, Hebrew, Yiddish); "no" is Norwegian, whose
# written standard the catalogues have is Bokmål ("nb").
_LEGACY_LANGUAGE_CODES = {'in': 'id', 'iw': 'he', 'ji': 'yi', 'no': 'nb'}
# the regions whose Chinese is written in Traditional characters when the locale names no script
_TRADITIONAL_CHINESE_REGIONS = ('TW', 'HK', 'MO')


def _parse_locale_name(name: str) -> tuple[str, str, str]:
    """(language, region, script) of a locale name: Java's Locale.toString() (ll_CC_VARIANT_#Script-extensions,
    each part may be empty) or Qt's QLocale.name() (ll_CC); the language with its current ISO code"""
    head, _, tail = name.partition('_#')
    parts = head.split('_')
    language = parts[0].lower()
    language = _LEGACY_LANGUAGE_CODES.get(language, language)
    region = parts[1].upper() if len(parts) > 1 else ''
    first = tail.split('-')[0]
    script = first.title() if len(first) == 4 and first.isalpha() else ''  # "u-nu-arab" is an extension, not a script
    return language, region, script


def catalogue_for_locale(name: str) -> Optional[str]:
    """Platurum (BR-127): the code of `languages` whose catalogue the locale `name` reads, or None (no catalogue of
    its language: English). English is never mapped to a catalogue here (en_UK is the untranslated source); only the
    exact key en_UK, like every exact key, is returned as it is."""
    if name in languages:
        return name
    language, region, script = _parse_locale_name(name)
    if not language or language == 'en':
        return None
    if language == 'zh':
        if script == 'Hant' or (not script and region in _TRADITIONAL_CHINESE_REGIONS):
            return 'zh_TW'
        return 'zh_CN'
    if language == 'pt':
        # Brazil's catalogue for Brazil and for a bare "pt" (Brazilian is the language's most spoken form, as CLDR
        # takes it); the European one for every other Portuguese-speaking region
        return 'pt_BR' if region in ('BR', '') else 'pt_PT'
    candidates = [code for code in languages if code.split('_')[0] == language]
    if f"{language}_{region}" in candidates:
        return f"{language}_{region}"
    if len(candidates) == 1:
        return candidates[0]
    return None


def get_default_language(*, gui_name: Optional[str] = None) -> str:
    if gui_name == "qt":
        from PyQt6.QtCore import QLocale
        name = QLocale.system().name()
        return name if name in languages else "en_UK"
    elif gui_name == "qml":
        from PyQt6.QtCore import QLocale
        # On Android QLocale does not return the system locale
        try:
            name = str(jLocale.getDefault().toString())
        except Exception:
            name = QLocale.system().name()
        lang = catalogue_for_locale(name)
        if lang is None:
            lang = "en_GB"
        _logger.info(f"get_default_language: the system locale {name!r} reads the catalogue {lang!r}")
        return lang
    return ""
