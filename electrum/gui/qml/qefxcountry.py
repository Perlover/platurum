"""Platurum (BR-298, BR-313; track fiat-home, plan v2 D3-D5, v3): the countries the fiat currency follows, read without
a permission, a location or a network request, and the pure rules that turn them into a currency.

- «where now»: the country of the mobile NETWORK (TelephonyManager.getNetworkCountryIso(): in roaming, the visited
  country); «home»: the SIM's country (getSimCountryIso()); the phone's locale region as the last fallback of the
  INITIAL currency. All read on the GUI thread only (jnius); off it every read is '' (unknown). A code is never logged:
  a log the person may share would tell where they are.
- country -> currency: Qt's CLDR data (QLocale), offline, on Android and on the desktop alike.
- the decisions (`decide_opening`, `initial_currency`) are pure functions of their arguments: the cells drive them
  with made-up countries and providers.
"""

import threading
from typing import Callable, Iterable, Optional, Sequence

from PyQt6.QtCore import QLocale

from electrum import platform
from electrum.logging import get_logger


_logger = get_logger(__name__)

FALLBACK_CURRENCY = 'USD'
# «no territory» of QLocale (PyQt6 names the enum after Qt's older `Country`)
_ANY_TERRITORY = QLocale.Country.AnyCountry


def _on_gui_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def currency_of(country: str) -> str:
    """the ISO 4217 code of the currency of `country` (an ISO 3166 alpha-2 code, any case) by Qt's CLDR data, or '' when
    the country is unknown or has none. A territory Qt does not know resolves silently to en_US ('AQ', 'ZZ', '', 'EU'
    give «USD» otherwise): the answer is taken only when the resolved locale is of the asked territory."""
    code = (country or '').strip()
    if len(code) != 2 or not code.isalpha():
        return ''
    territory = QLocale.codeToTerritory(code.upper())
    if territory == _ANY_TERRITORY:
        return ''
    locale = QLocale(QLocale.Language.AnyLanguage, territory)
    if locale.territory() != territory:
        return ''
    return locale.currencySymbol(QLocale.CurrencySymbolFormat.CurrencyIsoCode) or ''


def initial_currency(countries: Iterable[str], offered: Sequence[str]) -> str:
    """acceptance 3 (plan v2 D4): the currency of the first KNOWN country of `countries` (network, SIM, locale region,
    in this order) when the provider offers it; else USD when offered; else the provider's first listed currency (every
    provider without USD lists exactly one); a provider listing nothing: USD"""
    country = next((c for c in countries if c), '')
    currency = currency_of(country) if country else ''
    if currency and currency in offered:
        return currency
    if FALLBACK_CURRENCY in offered or not offered:
        return FALLBACK_CURRENCY
    return offered[0]


def decide_opening(*, enabled: bool, network: str, recorded: Optional[str], current: str,
                   offered: Sequence[str]) -> tuple[Optional[str], Optional[str]]:
    """an opening of the wallet on the home screen (plan v2 §3 rows B2-B8, Android): (the currency to switch to or None,
    the country to record or None). Fiat off or the network country unknown: nothing. No country recorded yet: record
    it, no switch (an install that already had its currency). The recorded one: nothing (a hand pick holds). Another
    one: its currency when the provider offers it and it is not the current one; otherwise the current one stays —
    the country is recorded in every such case."""
    if not enabled or not network:
        return None, None
    if not recorded:
        return None, network
    if recorded == network:
        return None, None
    currency = currency_of(network)
    if currency and currency in offered and currency != current:
        return currency, network
    return None, network


class CountrySource:
    """the countries of this device (upper-case ISO 3166 alpha-2, '' when unknown). Android: TelephonyManager and
    java.util.Locale through jnius, on the GUI thread only; elsewhere: no network, no SIM, the system locale's region."""

    def __init__(self, *, is_android: Optional[bool] = None, on_gui_thread: Callable[[], bool] = _on_gui_thread):
        self.is_android = platform.is_android() if is_android is None else is_android
        self._on_gui_thread = on_gui_thread

    # --- the Java side (Android); replaced in the cells
    def _telephony(self):
        from jnius import autoclass, cast
        activity = autoclass('org.kivy.android.PythonActivity').mActivity
        service = activity.getSystemService('phone')  # Context.TELEPHONY_SERVICE
        if service is None:  # a device without telephony
            return None
        return cast('android.telephony.TelephonyManager', service)

    def _java_locale(self):
        from jnius import autoclass
        return autoclass('java.util.Locale')

    def _read(self, what: str, call: Callable[[], Optional[str]]) -> str:
        if not self._on_gui_thread():
            return ''
        try:
            value = call()
        except Exception as e:  # never the value: only that the read failed, and how
            _logger.warning(f'fx country: the {what} read failed: {type(e).__name__}')
            return ''
        value = str(value or '').strip().upper()
        return value if len(value) == 2 and value.isalpha() else ''

    def network(self) -> str:
        if not self.is_android:
            return ''

        def call():
            tm = self._telephony()
            return tm.getNetworkCountryIso() if tm is not None else ''
        return self._read('network', call)

    def sim(self) -> str:
        if not self.is_android:
            return ''

        def call():
            tm = self._telephony()
            return tm.getSimCountryIso() if tm is not None else ''
        return self._read('SIM', call)

    def locale_region(self) -> str:
        if self.is_android:
            return self._read('locale', lambda: self._java_locale().getDefault().getCountry())
        return self._read('locale', lambda: QLocale.territoryToCode(QLocale.system().territory()))

    def display_name(self, country: str) -> str:
        """the country's name as the OS gives it: Android, in the phone's language (Locale.getDisplayCountry); elsewhere
        Qt's native name of the territory; '' when unknown"""
        if not country:
            return ''
        if self.is_android:
            if not self._on_gui_thread():
                return ''
            try:
                return str(self._java_locale()('', country).getDisplayCountry() or '')
            except Exception as e:
                _logger.warning(f'fx country: the name read failed: {type(e).__name__}')
                return ''
        territory = QLocale.codeToTerritory(country)
        if territory == _ANY_TERRITORY:
            return ''
        locale = QLocale(QLocale.Language.AnyLanguage, territory)
        return locale.nativeTerritoryName() if locale.territory() == territory else ''
