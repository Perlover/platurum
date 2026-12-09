import math
import re
import time
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Sequence

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QRegularExpression, Qt, QTimer

from electrum import platform
from electrum.bitcoin import COIN
from electrum.exchange_rate import FxThread, CURRENCIES, SPOT_RATE_EXPIRY
from electrum.logging import get_logger
from electrum.simple_config import SimpleConfig
from electrum.util import event_listener

from electrum.gui.common_qt.util import QtEventListener

from .qetypes import QEAmount
from .qeconfig import plain_decimal_text
from .qefxcountry import CountrySource, currency_of, decide_opening, initial_currency


# Platurum (BR-383): the decimal point of a fiat figure (exchange_rate.ccy_amount_str: thousands an ASCII space, the point
# between two digits); a text with no digit around a point («No data» translated, «NaN») is never touched
_FIAT_POINT = re.compile(r'(?<=[0-9])\.(?=[0-9])')


class QEFX(QObject, QtEventListener):
    _logger = get_logger(__name__)

    quotesUpdated = pyqtSignal()
    # Platurum (BR-313, plan v2 D6, F6): the app came back to the front — an opening of the wallet for the home tab,
    # which looks whether the home screen shows with nothing over it before it asks followCountry()
    openingDue = pyqtSignal()

    def __init__(self, fxthread: FxThread, config: SimpleConfig, parent=None, *,
                 country_source: Optional[CountrySource] = None, is_android: Optional[bool] = None):
        super().__init__(parent)
        self.fx = fxthread
        self.config = config
        # Platurum (BR-298, BR-313, plan v2 D3, D5): where the countries come from, and whether the rules of the phone
        # apply (Android: the first start turns fiat on, the openings follow the network's country); both injectable
        self._is_android = platform.is_android() if is_android is None else bool(is_android)
        self._country = country_source if country_source is not None else CountrySource(is_android=self._is_android)
        # Platurum (BR-363, plan fiat-show v2 D6): the quote dies without a signal (get_cached_spot_quote: NaN once it is
        # older than SPOT_RATE_EXPIRY) — a one-shot timer sends quotesUpdated when it does, so every reader of rateKnown
        # hides its figure on time. Armed on every quotesUpdated (queued: the core sends it from its asyncio thread, the
        # timer lives in this object's thread); a notification only, no value is computed
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._expiry_timer.timeout.connect(self._on_quote_expiry)
        self.quotesUpdated.connect(self._arm_quote_expiry, Qt.ConnectionType.QueuedConnection)
        self.register_callbacks()
        self.destroyed.connect(lambda: self.on_destroy())
        if self._is_android:
            try:
                self._first_start()
            except Exception:
                self._logger.exception('fx: the first start')
        self._follow_app_state()

    # --- Platurum (BR-298, BR-313; track fiat-home, plan v2 D4-D7 + v3)

    def _offered(self) -> Sequence[str]:
        """the currencies the RUNNING rate provider gives a spot rate for (currencies.json): what can show a figure
        (plan v2 D4, F7: its class, not the stored name — set_exchange falls back to the default on an unknown name)"""
        exchange = getattr(self.fx, 'exchange', None)
        if exchange is None:
            return ()
        return tuple(CURRENCIES.get(type(exchange).__name__, ()))

    def _first_start(self) -> None:
        """BR-298 (plan v2 D5): on Android, when `use_exchange_rate` was never saved, fiat is turned on ONCE — in the
        currency of the network's country (then the SIM's, the locale's, USD; see initial_currency) unless a currency
        is saved. The country recorded: when the start chose the currency, the country it came from (the first known of
        network, SIM, locale — fix1, review A1: a first start in airplane mode abroad then switches at the first known
        foreign network); when a currency was saved, the network's only (coordinator's decision 7: no switch of a saved
        currency at the first opening). A saved value, on or off, is never touched"""
        cv = self.config.cv
        if cv.FX_USE_EXCHANGE_RATE.is_set():
            return
        network = self._country.network()
        decided_for = network
        if not cv.FX_CURRENCY.is_set():
            decided_for = next((c for c in (read() for read in (lambda: network, self._country.sim,
                                                                  self._country.locale_region)) if c), '')
            self.fx.set_currency(initial_currency([decided_for], self._offered()))
        self.fx.set_enabled(True)
        if decided_for:
            self.config.FX_COUNTRY = decided_for
        self._logger.info('fx: fiat turned on at the first start')

    def _follow_app_state(self) -> None:
        """F6: the return to the front, through the app's one source of the application state (BR-160)"""
        try:
            from PyQt6.QtGui import QGuiApplication
            if not isinstance(QGuiApplication.instance(), QGuiApplication):
                return
            from .qeapp import follow_application_state
            follow_application_state(self._on_app_state)
        except Exception:
            self._logger.exception('fx: following the application state')

    def _on_app_state(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.openingDue.emit()

    @pyqtSlot()
    def followCountry(self):
        """BR-313 (plan v2 D6, §3 rows B1-B8): an opening of the wallet with the home screen showing and nothing over
        it (the home tab asks only then): on Android, with fiat on, in a known network country other than the recorded
        one — the currency of that country when the provider offers it; the country is recorded (decide_opening)"""
        if not self._is_android:
            return
        enabled = self.fx.is_enabled()
        if not enabled:
            return
        currency, record = decide_opening(enabled=enabled, network=self._country.network(),
                                          recorded=self.config.FX_COUNTRY, current=self.fiatCurrency,
                                          offered=self._offered())
        if currency:
            self.fiatCurrency = currency  # first the currency: a failure leaves the country unrecorded (row B6)
            self._logger.info('fx: the currency follows the network country')
        if record:
            self.config.FX_COUNTRY = record

    @pyqtSlot(str)
    def pickCurrency(self, code):
        """a currency picked by the person — the ▼ sheet of the home card and the Settings row alike (plan v2 D7, §3
        H1-H3): it holds until the network's country changes again — on Android the known network country is
        recorded, and with none known the record is cleared (the next known one is recorded without a switch)"""
        if not code:
            return
        self.fiatCurrency = code
        if self._is_android:
            self.config.FX_COUNTRY = self._country.network() or None

    @pyqtSlot(result='QVariantList')
    def currencyRows(self):
        """the rows of the currency sheet (plan v2 D8): the currency of the country «where now» (the network's;
        elsewhere than Android the locale's region) and of the «home» country (the SIM's), each with the OS's name of
        its country, once when both are one currency, absent when unknown or not offered by the provider; then every
        other currency of the Settings list, by code. Each: {code, name, group: 'here' | 'home' | 'rest'}"""
        offered = self._offered()
        if self._is_android:
            countries = (('here', self._country.network()), ('home', self._country.sim()))
        else:
            countries = (('here', self._country.locale_region()), )
        rows, seen = [], set()
        for group, country in countries:
            code = currency_of(country) if country else ''
            if code and code in offered and code not in seen:
                rows.append({'code': code, 'name': self._country.display_name(country), 'group': group})
                seen.add(code)
        for code in self.currencies:
            if code not in seen:
                rows.append({'code': code, 'name': '', 'group': 'rest'})
        return rows

    def on_destroy(self):
        self.unregister_callbacks()

    @event_listener
    def on_event_on_quotes(self, *args):
        self._logger.debug('new quotes')
        self.quotesUpdated.emit()

    def _quote_life_left(self) -> Optional[float]:
        """seconds until the cached quote is stale for sure (its life + 1 s), or None without a quote time"""
        exchange = getattr(self.fx, 'exchange', None)
        stamp = getattr(exchange, '_quotes_timestamp', 0) if exchange is not None else 0
        if not stamp:
            return None
        return stamp + SPOT_RATE_EXPIRY + 1 - time.time()

    def _start_quote_expiry(self, left: float) -> None:
        """arms the timer for `left` seconds, never longer than one quote's life + 1 s (fiat-show fix1, reviews A1, B2):
        a quote time ahead of the clock (the clock set back after the fetch) would ask more than a Qt timer takes
        (2^31 - 1 ms; PyQt raises OverflowError), or a sleep of days past the moment the clock is put right; a firing
        reads the life left again and arms again, so nothing is lost"""
        self._expiry_timer.start(math.ceil(min(left, SPOT_RATE_EXPIRY + 1) * 1000))

    @pyqtSlot()
    def _arm_quote_expiry(self):
        try:
            left = self._quote_life_left()
        except Exception:
            left = None
        if left is not None and left > 0:
            self._start_quote_expiry(left)
        else:
            self._expiry_timer.stop()

    @pyqtSlot()
    def _on_quote_expiry(self):
        try:
            left = self._quote_life_left()
        except Exception:
            left = None
        if left is None:
            self._expiry_timer.stop()
        elif left > 0:   # early (a coarse firing, the wall clock set back, the bound of one life): wait for the rest
            self._start_quote_expiry(left)
        else:            # the quote is dead: its signal (it comes back to _arm_quote_expiry, which stops the timer)
            self.quotesUpdated.emit()

    historyUpdated = pyqtSignal()
    @event_listener
    def on_event_on_history(self, *args):
        self._logger.debug('new history')
        self.historyUpdated.emit()

    currenciesChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=currenciesChanged)
    def currencies(self):
        return self.fx.get_currencies(self.historicRates)

    rateSourcesChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=rateSourcesChanged)
    def rateSources(self):
        return self.fx.get_exchanges_by_ccy(self.fiatCurrency, self.historicRates)

    fiatCurrencyChanged = pyqtSignal()
    @pyqtProperty(str, notify=fiatCurrencyChanged)
    def fiatCurrency(self):
        return self.fx.get_currency()

    @fiatCurrency.setter
    def fiatCurrency(self, currency):
        if currency != self.fiatCurrency:
            self.fx.set_currency(currency)
            self.enabled = self.enabled and currency != ''
            self.fiatCurrencyChanged.emit()
            self.rateSourcesChanged.emit()

    # Platurum (BR-383): the app's decimal sign of this process, decided by QEConfig at the start (SimpleConfig's runtime
    # attribute, '.' by default — read from the config, never from QEConfig.instance: QEFX may be built on its own)
    def _decimal_sign(self) -> str:
        return self.config.amt_decimal_sign

    def _shown_fiat(self, text: str) -> str:
        sign = self._decimal_sign()
        return text if sign == '.' else _FIAT_POINT.sub(sign, text)

    @pyqtProperty('QRegularExpression', notify=fiatCurrencyChanged)
    def fiatAmountRegex(self):
        decimals = self.fx.ccy_precision()
        exp = '[0-9]*'
        if decimals:
            # Platurum (BR-383): on a language with the decimal comma either sign
            exp += '[.,]' if self._decimal_sign() == ',' else '\\.'
            exp += '[0-9]{0,%d}' % decimals
        return QRegularExpression(exp)

    # Platurum (BR-304 fix1): the number of decimals the fiat currency's values are shown with (FxThread.ccy_precision,
    # CCY_PRECISIONS: 0 for JPY, 3 for BHD, 8 for BTC...) — a count, not money; the home card's worst-case «≈» line
    @pyqtProperty(int, notify=fiatCurrencyChanged)
    def fiatPrecision(self):
        return self.fx.ccy_precision()

    historicRatesChanged = pyqtSignal()
    @pyqtProperty(bool, notify=historicRatesChanged)
    def historicRates(self):
        if not self.fx.config.cv.FX_HISTORY_RATES.is_set():
            self.fx.config.FX_HISTORY_RATES = True  # override default
        return self.fx.config.FX_HISTORY_RATES

    @historicRates.setter
    def historicRates(self, checked):
        if checked != self.historicRates:
            self.fx.config.FX_HISTORY_RATES = bool(checked)
            self.historicRatesChanged.emit()
            self.rateSourcesChanged.emit()

    rateSourceChanged = pyqtSignal()
    @pyqtProperty(str, notify=rateSourceChanged)
    def rateSource(self):
        return self.fx.config_exchange()

    @rateSource.setter
    def rateSource(self, source):
        if source != self.rateSource:
            self.fx.set_exchange(source)
            self.rateSourceChanged.emit()

    enabledUpdated = pyqtSignal()  # curiously, enabledChanged is clashing, so name it enabledUpdated
    @pyqtProperty(bool, notify=enabledUpdated)
    def enabled(self):
        return self.fx.is_enabled()

    @enabled.setter
    def enabled(self, enable):
        if enable != self.enabled:
            self.fx.set_enabled(enable)
            self.enabledUpdated.emit()

    # Platurum (BR-273, plan amounts-tile F2): a spot rate of the fiat currency is known now (fiatValue gives a figure,
    # not «No data»); read afresh on every read (a quote goes stale without a signal), notified on new quotes
    @pyqtProperty(bool, notify=quotesUpdated)
    def rateKnown(self):
        try:
            return not self.fx.exchange_rate().is_nan()
        except Exception:
            return False

    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    @pyqtSlot(QEAmount, result=str)
    @pyqtSlot(QEAmount, bool, result=str)
    def fiatValue(self, satoshis, plain=True):
        rate = self.fx.exchange_rate()
        if isinstance(satoshis, QEAmount):
            satoshis = satoshis.msatsInt / 1000 if satoshis.msatsInt != 0 else satoshis.satsInt
        else:
            try:
                sd = Decimal(satoshis)
            except Exception:
                return ''
        if plain:
            return self._shown_fiat(self.fx.ccy_amount_str(self.fx.fiat_value(satoshis, rate), add_thousands_sep=False))
        else:
            return self._shown_fiat(self.fx.value_str(satoshis, rate))

    @pyqtSlot(str, str, result=str)
    @pyqtSlot(str, str, bool, result=str)
    @pyqtSlot(QEAmount, str, result=str)
    @pyqtSlot(QEAmount, str, bool, result=str)
    def fiatValueHistoric(self, satoshis, timestamp, plain=True):
        if isinstance(satoshis, QEAmount):
            satoshis = satoshis.msatsInt / 1000 if satoshis.msatsInt != 0 else satoshis.satsInt
        else:
            try:
                sd = Decimal(satoshis)
            except Exception:
                return ''

        try:
            td = Decimal(timestamp)
            if td == 0:
                return ''
        except Exception:
            return ''
        dt = datetime.fromtimestamp(int(td))
        if plain:
            return self._shown_fiat(self.fx.ccy_amount_str(self.fx.historical_value(satoshis, dt),
                                                           add_thousands_sep=False))
        else:
            return self._shown_fiat(self.fx.historical_value_str(satoshis, dt))

    # Platurum (BR-357): fiatValueHistoric gives a figure for this timestamp (not «NaN») — a rate of its day is known, or
    # for a date of the last two days the current one (FxThread.history_rate); only reads, as rateKnown. The History
    # row and M3Amount show a figure or no fiat line by it
    @pyqtSlot(str, result=bool)
    def historicRateKnown(self, timestamp):
        try:
            td = Decimal(timestamp)
            if td == 0:
                return False
            return not self.fx.history_rate(datetime.fromtimestamp(int(td))).is_nan()
        except Exception:
            return False

    @pyqtSlot(str, result=str)
    @pyqtSlot(str, bool, result=str)
    def satoshiValue(self, fiat, plain=True):
        rate = self.fx.exchange_rate()
        if self._decimal_sign() == ',':
            # Platurum (BR-383): the fiat field's text on a language with the decimal comma — digits and one sign (a
            # comma or a point); anything else, two signs included, is no amount
            fiat = plain_decimal_text(fiat, ',')
            if fiat is None:
                return ''
        try:
            fd = Decimal(fiat)
        except Exception:
            return ''
        v = fd / Decimal(rate) * COIN
        if v.is_nan():
            return ''
        if plain:
            return str(v.to_integral_value())
        else:
            return self.config.format_amount(v)

    @pyqtSlot(str, result=bool)
    def isRecent(self, timestamp):
        # return True if unknown, e.g. timestamp not known yet, tx in mempool
        try:
            td = Decimal(timestamp)
            if td == 0:
                return True
        except Exception:
            return True
        dt = datetime.fromtimestamp(int(td))
        return dt + timedelta(days=1) > datetime.today()
