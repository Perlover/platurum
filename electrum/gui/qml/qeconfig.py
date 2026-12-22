import copy
import re
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject, QRegularExpression, QLocale

from electrum.bitcoin import TOTAL_COIN_SUPPLY_LIMIT_IN_BTC
from electrum.i18n import set_language, get_gui_lang_names, get_native_lang_names, is_rtl_language
from electrum import logging as electrum_logging
from electrum.logging import get_logger
from electrum.util import base_unit_name_to_decimal_point, decimal_point_to_base_unit_name, format_satoshis_plain
from electrum import platform
from electrum import util
from electrum.gui import messages
from electrum.gui.default_lang import get_default_language

from .qetypes import QEAmount
from . import platurum_messages
from .auth import AuthMixin, auth_protect

if TYPE_CHECKING:
    from electrum.simple_config import SimpleConfig


# Platurum (BR-99): the spaces an amount may carry between its digits when it is pasted (a space, a no-break space, a
# narrow no-break space, a thin space) — the amount fields accept them and the parse removes them
AMOUNT_SEPARATORS = ' \u00a0\u202f\u2009'
_AMOUNT_SEPARATORS_RE = '[' + ''.join('\\x{%04x}' % ord(c) for c in AMOUNT_SEPARATORS) + ']'
# Platurum (BR-100): the units the phone offers (Settings); a stored mBTC or bits becomes sat on the phone
PHONE_BASE_UNITS = ('BTC', 'sat')


def decimal_sign_of(language: str) -> str:
    """Platurum (BR-383): the decimal sign of the amounts the app shows in `language` (a code of the app's languages):
    ',' where the language's own sign is a comma (QLocale, CLDR), else '.' — also for the languages whose own sign is
    neither (ar, fa: the app writes ASCII digits, and a dot beside them)"""
    return ',' if QLocale(language).decimalPoint() == ',' else '.'


def thousands_point_of(language: str) -> bool:
    """Platurum (BR-618, track amount-btc fix round 1, review A F3): does `language` (a code of the app's languages)
    write the decimal comma AND group the thousands by the point (QLocale, CLDR: de «10.000» is ten thousand)? There a
    point typed or pasted into the sat field is the decimal sign only after a whole part 0 or none (satFieldRegex)"""
    return decimal_sign_of(language) == ',' and QLocale(language).groupSeparator() == '.'


def leading_zero_whole(text: str) -> bool:
    """Platurum (BR-618, track amount-btc fix round 2, review B N3 — the coordinator's decision): does the whole part
    of `text` (an amount's text without its separators) start with 0 followed by another digit («000», «00015», «05»,
    «00,5»)? In the sat field such a text may be typed and edited, but it is no amount (unitsToSats, typedFractionIsBtc,
    typedTextIsNoAmount): a keyboard without the decimal key must never turn «0», «0015» into 15 sat"""
    return re.match(r'0[0-9]', text) is not None


def app_language_at_start(config: 'SimpleConfig') -> str:
    """Platurum (BR-383): the language the app speaks from its start: the one chosen in the settings, or for
    "Default" the one detected (the expression run_electrum hands to set_language before the GUI loads)"""
    return config.LOCALIZATION_LANGUAGE or get_default_language(gui_name='qml')


# Platurum (BR-212): the store screenshots' stand hides the network chip of Home in a TEST build only. The one package
# that may honour the switch, compared by equality (a release build is app.platurum.wallet and is refused).
SCREENSHOT_MODE_PACKAGE = 'app.platurum.test.electrum'


def plain_decimal_text(text: str, decimal_sign: str) -> Optional[str]:
    """Platurum (BR-383): a typed amount (no separators left) as Decimal reads it, or None when it is not one: ASCII
    digits with at least one digit and at most one decimal sign — the point, and with `decimal_sign` ',' also the comma
    (written back as the point). Nothing else: no exponent, sign, NaN, other digits, or two signs ('1,840.00')."""
    if decimal_sign == ',':
        if not re.fullmatch(r'[0-9]*([.,][0-9]*)?', text) or not re.search(r'[0-9]', text):
            return None
        return text.replace(',', '.')
    if not re.fullmatch(r'[0-9]*(\.[0-9]*)?', text) or not re.search(r'[0-9]', text):
        return None
    return text


def _screenshot_mode(config: 'SimpleConfig') -> bool:
    """BR-212: is the hidden screenshot mode on in this process? A raw config key (no ConfigVar, no setting, no text),
    written by the screenshots' stand before the app starts. The stored key is read FIRST: when it is not exactly
    true nothing else is asked and nothing is logged (an ordinary start makes no Android call here). Then, each a
    refusal of its own: Android, the package of the running app (equality with the test package), a debuggable
    build (release builds are not)."""
    if config.get('platurum_screenshot_mode') is not True:
        return False
    logger = QEConfig._logger
    if not platform.is_android():
        logger.info('screenshot mode refused: not Android')
        return False
    package = util.get_android_package_name()
    if package != SCREENSHOT_MODE_PACKAGE:
        logger.info(f'screenshot mode refused: package {package}')
        return False
    if not util.is_android_debug_apk():
        logger.info('screenshot mode refused: not a debuggable build')
        return False
    logger.info('screenshot mode: the network chip of Home is hidden (test build)')
    return True


class QEConfig(AuthMixin, QObject):
    instance = None  # type: Optional[QEConfig]
    _logger = get_logger(__name__)

    def __init__(self, config: 'SimpleConfig', parent=None):
        super().__init__(parent)
        if QEConfig.instance:
            raise RuntimeError('There should only be one QEConfig instance')
        QEConfig.instance = self
        self.config = config
        if platform.is_android():
            self._drop_legacy_base_unit()
        # Platurum (BR-31): in this process amounts in sat and BTC take the phone's look (whole bitcoins, then eight
        # digits 2-3-3, non-breaking spaces between groups) — SimpleConfig.format_amount; a runtime flag, never stored
        config.amt_grouped_sats = True
        # Platurum (BR-383): the decimal sign follows the language the app speaks — decided ONCE, here, at the start of
        # the process (a runtime flag, never stored). Never followed live: a language chosen later (the setter below,
        # "On next start") would make a text already in an amount field, written with the old sign, parse by the new
        # rule. Shown amounts (SimpleConfig.format_amount, QEFX) and the parse of typed ones (unitsToSats, satoshiValue,
        # the validators) read this one attribute; util.DECIMAL_POINT and the external formats keep the dot.
        language_at_start = app_language_at_start(config)
        config.amt_decimal_sign = decimal_sign_of(language_at_start)
        # Platurum (BR-618, fix round 1): the thousands grouped by the point there (the sat field's validator), decided
        # with the sign, once
        self._point_groups = thousands_point_of(language_at_start)
        # Platurum (BR-138): the app is laid out right to left (mirrored) when the language it speaks from its start is
        # written right to left (Arabic, Persian) — decided ONCE, here, as the decimal sign: a language chosen later
        # applies on the next start. Amounts with their unit are then one left-to-right isolate (SimpleConfig.amt_isolate)
        self._layout_rtl = is_rtl_language(language_at_start)
        config.amt_isolate = self._layout_rtl
        # Platurum (BR-212): decided once, at the start of the process (the stand writes the key before it)
        self._screenshot_mode = _screenshot_mode(config)

    @pyqtProperty(bool, constant=True)
    def screenshotMode(self) -> bool:
        return self._screenshot_mode

    @pyqtProperty(bool, constant=True)
    def layoutRightToLeft(self) -> bool:
        """Platurum (BR-138): the app is mirrored (main.qml's LayoutMirroring), decided at the start of the process"""
        return self._layout_rtl

    @pyqtProperty(str, constant=True)
    def decimalSign(self) -> str:
        """Platurum (BR-383): ',' or '.', decided at the start of the process (QML reads it as m3.decimalSign)"""
        return self.config.amt_decimal_sign

    def _drop_legacy_base_unit(self):
        # Platurum (BR-100): the phone offers only BTC and sat; a wallet saved with mBTC (5) or bits (2) shows sat from
        # now on — the stored value is rewritten once (no dialog, one log line); the desktop GUI never runs this
        decimal_point = self.config.BTC_AMOUNTS_DECIMAL_POINT
        if decimal_point_to_base_unit_name(decimal_point) in PHONE_BASE_UNITS:
            return
        self.config.BTC_AMOUNTS_DECIMAL_POINT = base_unit_name_to_decimal_point('sat')
        self._logger.info(f'base unit {decimal_point_to_base_unit_name(decimal_point)} is not offered on the phone: '
                          f'decimal_point {decimal_point} -> 0 (sat)')

    @pyqtSlot(str, result=str)
    def shortDescFor(self, key) -> str:
        cv = getattr(self.config.cv, key)
        return cv.get_short_desc() if cv else ''

    @pyqtSlot(str, result=str)
    def longDescFor(self, key) -> str:
        cv = getattr(self.config.cv, key)
        if not cv:
            return ""
        desc = cv.get_long_desc()
        return messages.to_rtf(desc)

    @pyqtSlot(str, result=str)
    def getTranslatedMessage(self, key) -> str:
        # Platurum: messages that name this app "Electrum" in Platurum wording (platurum_messages.py)
        return platurum_messages.message(key)

    languageChanged = pyqtSignal()
    @pyqtProperty(str, notify=languageChanged)
    def language(self):
        return self.config.LOCALIZATION_LANGUAGE

    @language.setter
    def language(self, language):
        if language not in get_gui_lang_names():
            return
        if self.config.LOCALIZATION_LANGUAGE != language:
            self.config.LOCALIZATION_LANGUAGE = language
            set_language(language)
            self.languageChanged.emit()

    languagesChanged = pyqtSignal()
    @pyqtProperty('QVariantList', notify=languagesChanged)
    def languagesAvailable(self):
        # Platurum (BR-63): each language in its own language, no completion percent (the desktop list is unchanged)
        langs = get_native_lang_names()
        langs_list = list(map(lambda x: {'value': x[0], 'text': x[1]}, langs.items()))
        return langs_list

    @pyqtProperty(bool, constant=True)
    def settingsWereReset(self) -> bool:
        """Platurum (BR-694): the config file was damaged and the app starts with the default settings (read at the
        start, before the terms of use are accepted)"""
        return self.config.were_settings_reset()

    termsOfUseChanged = pyqtSignal()
    @pyqtProperty(bool, notify=termsOfUseChanged)
    def termsOfUseAccepted(self) -> bool:
        return self.config.TERMS_OF_USE_ACCEPTED >= messages.TERMS_OF_USE_LATEST_VERSION

    @termsOfUseAccepted.setter
    def termsOfUseAccepted(self, accepted: bool) -> None:
        if accepted:
            self.config.TERMS_OF_USE_ACCEPTED = messages.TERMS_OF_USE_LATEST_VERSION
        else:
            self.config.TERMS_OF_USE_ACCEPTED = 0
        self.termsOfUseChanged.emit()

    baseUnitChanged = pyqtSignal()
    @pyqtProperty(str, notify=baseUnitChanged)
    def baseUnit(self):
        return self.config.get_base_unit()

    @baseUnit.setter
    def baseUnit(self, unit):
        if platform.is_android() and unit not in PHONE_BASE_UNITS:
            # Platurum (BR-100): the phone keeps to BTC and sat (Settings offers only them)
            self._logger.warning(f'base unit {unit} is not offered on the phone; kept {self.config.get_base_unit()}')
            return
        self.config.set_base_unit(unit)
        self.baseUnitChanged.emit()

    @pyqtProperty('QRegularExpression', notify=baseUnitChanged)
    def btcAmountRegex(self):
        return self._btcAmountRegex()

    @pyqtProperty('QRegularExpression', notify=baseUnitChanged)
    def btcAmountRegexMsat(self):
        return self._btcAmountRegex(3)

    @pyqtProperty('QRegularExpression', notify=baseUnitChanged)
    def satFieldRegex(self):
        """Platurum (BR-618): the validator of the bitcoin amount field while the base unit is sat. A whole number of
        sat (up to 16 digits, as btcAmountRegex in sat), or a number with the decimal sign, which the field reads as
        bitcoins (typedFractionIsBtc): up to 8 digits, the sign, up to 8 digits — the shape of btcAmountRegex in BTC.
        No msat typed by hand: a fraction of a sat is written by the app only. A whole part with a leading zero before
        another digit («000», «00015») is typed and deleted on every language, but it is no amount (fix round 2,
        review B N3 — the coordinator's decision: leading_zero_whole; fix round 1, review A F4, refused it here, so a
        Backspace after the «2» of «2000» was refused too). The sign: on a language with the decimal comma either sign,
        one of them, once — except that where the point groups the thousands (thousands_point_of: «10.000» is ten
        thousand there) the point is the sign only after a whole part of zeros or none (fix round 1, review A F3:
        «10.000» is never 10 bitcoins); on a language with the point only the point — a comma typed there is refused,
        and «0,0015» must not end as «00015» = 15 sat."""
        digit = '[0-9](?:%s(?=[0-9]))?' % _AMOUNT_SEPARATORS_RE
        whole = '(?:%s){0,16}' % digit
        btc_whole = '(?:%s){0,8}' % digit
        if self.config.amt_decimal_sign != ',':
            fraction = btc_whole + '\\.'
        elif getattr(self, '_point_groups', False):
            fraction = '(?:%s,|0*\\.)' % btc_whole
        else:
            fraction = btc_whole + '[.,]'
        return QRegularExpression('^(?:%s|%s(?:%s){0,8})$' % (whole, fraction, digit))

    @pyqtSlot(str, result=bool)
    def typedFractionIsBtc(self, text: str) -> bool:
        """Platurum (BR-618): is `text`, typed or pasted by the person into the bitcoin amount field, an amount in
        bitcoins? True while the base unit is sat and the text, cleaned as the field cleans what it edits (only the
        digits and the decimal signs of the app's language are kept: M3AmountField._plain), is a decimal number with
        the decimal sign («0,0015», «5,», «0,0015\\n», «0,001 5»). The parse stays unitsToSats(text, 'BTC'); a text the
        app writes is never asked (a fraction of a sat there is msat, as before). A leading zero before another digit
        («00,5») is no amount, never bitcoins (fix round 2, review B N3)."""
        if base_unit_name_to_decimal_point(self.config.get_base_unit()) != 0:
            return False
        sign = self.config.amt_decimal_sign
        kept = re.sub(r'[^0-9.,]' if sign == ',' else r'[^0-9.]', '', text)
        plain = plain_decimal_text(kept, sign)
        return plain is not None and '.' in plain and not leading_zero_whole(plain)

    @pyqtSlot(str, result=bool)
    def typedTextIsNoAmount(self, text: str) -> bool:
        """Platurum (BR-618, track amount-btc fix round 2, review B N3 — the coordinator's decision): is `text`, typed or
        pasted by the person into the bitcoin amount field, a text that is no amount? True while the base unit is sat
        and the text, cleaned as the field cleans what it edits (only the digits and the decimal signs of the app's
        language are kept), has a leading zero before another digit (leading_zero_whole: «000», «00015», «05»). The
        field shows no badge and no fiat for it and keeps it as it is when the focus leaves; unitsToSats gives the
        empty amount for it."""
        if base_unit_name_to_decimal_point(self.config.get_base_unit()) != 0:
            return False
        sign = self.config.amt_decimal_sign
        return leading_zero_whole(re.sub(r'[^0-9.,]' if sign == ',' else r'[^0-9.]', '', text))

    def _btcAmountRegex(self, extra_precision: int = 0):
        decimal_point = base_unit_name_to_decimal_point(self.config.get_base_unit())
        max_digits_before_dp = (
            len(str(TOTAL_COIN_SUPPLY_LIMIT_IN_BTC))
            + (base_unit_name_to_decimal_point("BTC") - decimal_point))
        # Platurum (BR-99): one separator may follow a digit when another digit follows it ("20 000" pasted from
        # elsewhere; a trailing one is Intermediate, a leading one Invalid); the number of digits is as before
        digit = '[0-9](?:%s(?=[0-9]))?' % _AMOUNT_SEPARATORS_RE
        exp = '^(?:%s){0,%d}' % (digit, max_digits_before_dp)
        decimal_point += extra_precision
        if decimal_point > 0:
            # Platurum (BR-383): on a language with the decimal comma either sign, one of them, once
            point = '[.,]' if self.config.amt_decimal_sign == ',' else '\\.'
            exp += '(%s(?:%s){0,%d})?' % (point, digit, decimal_point)
        exp += '$'
        return QRegularExpression(exp)

    thousandsSeparatorChanged = pyqtSignal()
    @pyqtProperty(bool, notify=thousandsSeparatorChanged)
    def thousandsSeparator(self):
        return self.config.BTC_AMOUNTS_ADD_THOUSANDS_SEP

    @thousandsSeparator.setter
    def thousandsSeparator(self, checked):
        self.config.BTC_AMOUNTS_ADD_THOUSANDS_SEP = checked
        self.config.amt_add_thousands_sep = checked
        self.thousandsSeparatorChanged.emit()

    spendUnconfirmedChanged = pyqtSignal()
    @pyqtProperty(bool, notify=spendUnconfirmedChanged)
    def spendUnconfirmed(self):
        return not self.config.WALLET_SPEND_CONFIRMED_ONLY

    @spendUnconfirmed.setter
    def spendUnconfirmed(self, checked):
        self.config.WALLET_SPEND_CONFIRMED_ONLY = not checked
        self.spendUnconfirmedChanged.emit()

    freezeReusedAddressUtxosChanged = pyqtSignal()
    @pyqtProperty(bool, notify=freezeReusedAddressUtxosChanged)
    def freezeReusedAddressUtxos(self):
        return self.config.WALLET_FREEZE_REUSED_ADDRESS_UTXOS

    @freezeReusedAddressUtxos.setter
    def freezeReusedAddressUtxos(self, checked):
        self.config.WALLET_FREEZE_REUSED_ADDRESS_UTXOS = checked
        self.freezeReusedAddressUtxosChanged.emit()

    requestExpiryChanged = pyqtSignal()
    @pyqtProperty(int, notify=requestExpiryChanged)
    def requestExpiry(self):
        return self.config.WALLET_PAYREQ_EXPIRY_SECONDS

    @requestExpiry.setter
    def requestExpiry(self, expiry):
        self.config.WALLET_PAYREQ_EXPIRY_SECONDS = expiry
        self.requestExpiryChanged.emit()

    paymentAuthenticationChanged = pyqtSignal()
    @pyqtProperty(bool, notify=paymentAuthenticationChanged)
    def paymentAuthentication(self):
        return self.config.GUI_QML_PAYMENT_AUTHENTICATION

    @paymentAuthentication.setter
    def paymentAuthentication(self, enabled: bool):
        if enabled:
            self.config.GUI_QML_PAYMENT_AUTHENTICATION = True
            self.paymentAuthenticationChanged.emit()
        else:
            self._disable_payment_authentication()

    @auth_protect(method='wallet', reject='_payment_auth_reject')
    def _disable_payment_authentication(self):
        self.config.GUI_QML_PAYMENT_AUTHENTICATION = False
        self.paymentAuthenticationChanged.emit()

    def _payment_auth_reject(self):
        self.paymentAuthenticationChanged.emit()

    useGossipChanged = pyqtSignal()
    @pyqtProperty(bool, notify=useGossipChanged)
    def useGossip(self):
        return self.config.LIGHTNING_USE_GOSSIP

    @useGossip.setter
    def useGossip(self, gossip):
        self.config.LIGHTNING_USE_GOSSIP = gossip
        self.useGossipChanged.emit()

    gossipBackgroundSyncChanged = pyqtSignal()
    @pyqtProperty(bool, notify=gossipBackgroundSyncChanged)
    def gossipBackgroundSync(self):
        return self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC

    @gossipBackgroundSync.setter
    def gossipBackgroundSync(self, enable):
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC = enable
        self.gossipBackgroundSyncChanged.emit()

    @pyqtProperty(int, notify=gossipBackgroundSyncChanged)
    def gossipBackgroundSyncInterval(self):  # minutes
        return self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_INTERVAL

    @gossipBackgroundSyncInterval.setter
    def gossipBackgroundSyncInterval(self, interval):
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_INTERVAL = interval
        self.gossipBackgroundSyncChanged.emit()

    @pyqtProperty(bool, notify=gossipBackgroundSyncChanged)
    def gossipBackgroundSyncUnmeteredOnly(self):
        return self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_UNMETERED_ONLY

    @gossipBackgroundSyncUnmeteredOnly.setter
    def gossipBackgroundSyncUnmeteredOnly(self, enable):
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_UNMETERED_ONLY = enable
        self.gossipBackgroundSyncChanged.emit()

    @pyqtProperty(bool, notify=gossipBackgroundSyncChanged)
    def gossipBackgroundSyncChargingOnly(self):
        return self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_CHARGING_ONLY

    @gossipBackgroundSyncChargingOnly.setter
    def gossipBackgroundSyncChargingOnly(self, enable):
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_CHARGING_ONLY = enable
        self.gossipBackgroundSyncChanged.emit()

    gossipBackgroundSyncBatteryAskedChanged = pyqtSignal()
    @pyqtProperty(bool, notify=gossipBackgroundSyncBatteryAskedChanged)
    def gossipBackgroundSyncBatteryAsked(self):
        """whether we already asked the user, by ourselves, to exempt the app from battery optimizations"""
        return self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_BATTERY_ASKED

    @gossipBackgroundSyncBatteryAsked.setter
    def gossipBackgroundSyncBatteryAsked(self, asked):
        self.config.LIGHTNING_GOSSIP_BACKGROUND_SYNC_BATTERY_ASKED = asked
        self.gossipBackgroundSyncBatteryAskedChanged.emit()

    writeLogsToDiskChanged = pyqtSignal()
    @pyqtProperty(bool, notify=writeLogsToDiskChanged)
    def writeLogsToDisk(self):
        return self.config.WRITE_LOGS_TO_DISK

    @writeLogsToDisk.setter
    def writeLogsToDisk(self, enable):
        self.config.WRITE_LOGS_TO_DISK = enable
        electrum_logging.set_file_logging(self.config, enable)
        self.writeLogsToDiskChanged.emit()

    @pyqtProperty(bool, notify=writeLogsToDiskChanged)
    def logsAreWrittenToDisk(self):
        """whether the logs are written to files now: also in a debug build, whatever the setting says"""
        return electrum_logging.get_logfile_path() is not None

    enableDebugLogsChanged = pyqtSignal()
    @pyqtProperty(bool, notify=enableDebugLogsChanged)
    def enableDebugLogs(self):
        gui_setting = self.config.GUI_ENABLE_DEBUG_LOGS
        return gui_setting or bool(self.config.get('verbosity'))

    @pyqtProperty(bool, notify=enableDebugLogsChanged)
    def canToggleDebugLogs(self):
        gui_setting = self.config.GUI_ENABLE_DEBUG_LOGS
        return not self.config.get('verbosity') or gui_setting

    @enableDebugLogs.setter
    def enableDebugLogs(self, enable):
        self.config.GUI_ENABLE_DEBUG_LOGS = enable
        self.enableDebugLogsChanged.emit()

    alwaysAllowScreenshotsChanged = pyqtSignal()
    @pyqtProperty(bool, notify=alwaysAllowScreenshotsChanged)
    def alwaysAllowScreenshots(self):
        return self.config.GUI_QML_ALWAYS_ALLOW_SCREENSHOTS

    @alwaysAllowScreenshots.setter
    def alwaysAllowScreenshots(self, enable):
        self.config.GUI_QML_ALWAYS_ALLOW_SCREENSHOTS = enable
        self.alwaysAllowScreenshotsChanged.emit()

    setMaxBrightnessOnQrDisplayChanged = pyqtSignal()
    @pyqtProperty(bool, notify=setMaxBrightnessOnQrDisplayChanged)
    def setMaxBrightnessOnQrDisplay(self):
        return self.config.GUI_QML_SET_MAX_BRIGHTNESS_ON_QR_DISPLAY

    @setMaxBrightnessOnQrDisplay.setter
    def setMaxBrightnessOnQrDisplay(self, enable):
        self.config.GUI_QML_SET_MAX_BRIGHTNESS_ON_QR_DISPLAY = enable

    useRecoverableChannelsChanged = pyqtSignal()
    @pyqtProperty(bool, notify=useRecoverableChannelsChanged)
    def useRecoverableChannels(self):
        return self.config.LIGHTNING_USE_RECOVERABLE_CHANNELS

    @useRecoverableChannels.setter
    def useRecoverableChannels(self, useRecoverableChannels):
        self.config.LIGHTNING_USE_RECOVERABLE_CHANNELS = useRecoverableChannels
        self.useRecoverableChannelsChanged.emit()

    trustedcoinPrepayChanged = pyqtSignal()
    @pyqtProperty(int, notify=trustedcoinPrepayChanged)
    def trustedcoinPrepay(self):
        return self.config.PLUGIN_TRUSTEDCOIN_NUM_PREPAY

    @trustedcoinPrepay.setter
    def trustedcoinPrepay(self, num_prepay):
        if num_prepay != self.config.PLUGIN_TRUSTEDCOIN_NUM_PREPAY:
            self.config.PLUGIN_TRUSTEDCOIN_NUM_PREPAY = num_prepay
            self.trustedcoinPrepayChanged.emit()

    preferredRequestTypeChanged = pyqtSignal()
    @pyqtProperty(str, notify=preferredRequestTypeChanged)
    def preferredRequestType(self):
        return self.config.GUI_QML_PREFERRED_REQUEST_TYPE

    @preferredRequestType.setter
    def preferredRequestType(self, preferred_request_type):
        if preferred_request_type != self.config.GUI_QML_PREFERRED_REQUEST_TYPE:
            self.config.GUI_QML_PREFERRED_REQUEST_TYPE = preferred_request_type
            self.preferredRequestTypeChanged.emit()

    uiStyleChanged = pyqtSignal()
    @pyqtProperty(str, notify=uiStyleChanged)
    def uiStyle(self):
        return self.config.GUI_QML_UI_STYLE

    @uiStyle.setter
    def uiStyle(self, ui_style):
        if ui_style != self.config.GUI_QML_UI_STYLE:
            self.config.GUI_QML_UI_STYLE = ui_style
            self.uiStyleChanged.emit()

    m3ThemeChanged = pyqtSignal()
    @pyqtProperty(str, notify=m3ThemeChanged)
    def m3Theme(self):
        return self.config.GUI_QML_M3_THEME

    @m3Theme.setter
    def m3Theme(self, m3_theme):
        if m3_theme != self.config.GUI_QML_M3_THEME:
            self.config.GUI_QML_M3_THEME = m3_theme
            self.m3ThemeChanged.emit()

    # the "Text size" setting of the Material 3 GUI, in percent, on top of the phone's font size (M3Theme.textScale)
    M3_TEXT_SCALES = (100, 125, 150)
    # steps offered up to v12 and dropped by BR-74: a stored 175 or 200 reads as the top step; the stored value is kept
    # as it is until the user picks a step
    M3_TEXT_SCALES_DROPPED = (175, 200)

    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self):
        # read as stored, not through the ConfigVar: its int() would raise on a hand-edited text value and turn
        # 125.5 into 125; a dropped step reads as the top step, anything else that is not one of the steps as 100
        value = self.config.get(self.config.cv.GUI_QML_M3_TEXT_SCALE.key())
        if type(value) is int and value in self.M3_TEXT_SCALES_DROPPED:
            return self.M3_TEXT_SCALES[-1]
        return value if type(value) is int and value in self.M3_TEXT_SCALES else 100

    @m3TextScale.setter
    def m3TextScale(self, text_scale):
        # an int among the steps (125.0 or True from Python are refused here, not by the ConfigVar's type check)
        if type(text_scale) is not int or text_scale not in self.M3_TEXT_SCALES:
            self._logger.warning(f'm3TextScale: not one of {self.M3_TEXT_SCALES}: {text_scale!r}, ignored')
            return
        old = self.m3TextScale
        stored = self.config.get(self.config.cv.GUI_QML_M3_TEXT_SCALE.key())
        # a choice is stored unless exactly this step is stored already (a key not set yet, a dropped 200 that reads
        # as 150, a hand-edited value that reads as 100 get the chosen step); the signal is for a change of the value read.
        # Written through cv...set(), not by assigning config.GUI_QML_M3_TEXT_SCALE: the assignment first runs the
        # ConfigVar's getter on the OLD value (SimpleConfig.__setattr__ -> hasattr), whose int() raises on a
        # hand-edited text or list; set() type-checks the new int and saves it the same way, without reading the old one
        if type(stored) is not int or stored != text_scale:
            self.config.cv.GUI_QML_M3_TEXT_SCALE.set(text_scale)
        if text_scale != old:
            self.m3TextScaleChanged.emit()

    # The "Icon theme" setting of the Material 3 GUI, as it is stored: the name of an icon set, or 'daily' (a new theme
    # every day). This is only the store: which themes there are, what a stored word that names none of them means
    # (the default theme) and which set is drawn today are decided by the one reader, M3Theme (iconTheme, iconSet).
    M3_ICON_THEME = re.compile(r'[a-z][a-z0-9_]*\Z')  # the form of the name of a set (contrib/platurum/make_m3_icons.py)

    m3IconThemeChanged = pyqtSignal()
    @pyqtProperty(str, notify=m3IconThemeChanged)
    def m3IconTheme(self):
        # read as stored, not through the ConfigVar (its str() would turn a hand-edited number or list into a text):
        # a text is given as it is, whether it names a theme or not; anything else reads as the default
        value = self.config.get(self.config.cv.GUI_QML_M3_ICON_THEME.key())
        return value if type(value) is str else self.config.cv.GUI_QML_M3_ICON_THEME.get_default_value()

    @m3IconTheme.setter
    def m3IconTheme(self, icon_theme):
        if type(icon_theme) is not str or not self.M3_ICON_THEME.match(icon_theme):
            self._logger.warning(f'm3IconTheme: not the name of a theme: {icon_theme!r}, ignored')
            return
        old = self.m3IconTheme
        stored = self.config.get(self.config.cv.GUI_QML_M3_ICON_THEME.key())
        # a choice is stored unless exactly this text is stored already (a key not set yet and a hand-edited value
        # that is not a text get the chosen theme); the signal is for a change of the value read. Written through
        # cv...set(), as m3TextScale is: assigning config.GUI_QML_M3_ICON_THEME would first read the OLD value
        if type(stored) is not str or stored != icon_theme:
            self.config.cv.GUI_QML_M3_ICON_THEME.set(icon_theme)
        if icon_theme != old:
            self.m3IconThemeChanged.emit()

    userKnowsPressAndHoldChanged = pyqtSignal()
    @pyqtProperty(bool, notify=userKnowsPressAndHoldChanged)
    def userKnowsPressAndHold(self):
        return self.config.GUI_QML_USER_KNOWS_PRESS_AND_HOLD

    @userKnowsPressAndHold.setter
    def userKnowsPressAndHold(self, userKnowsPressAndHold):
        if userKnowsPressAndHold != self.config.GUI_QML_USER_KNOWS_PRESS_AND_HOLD:
            self.config.GUI_QML_USER_KNOWS_PRESS_AND_HOLD = userKnowsPressAndHold
            self.userKnowsPressAndHoldChanged.emit()

    addresslistShowTypeChanged = pyqtSignal()
    @pyqtProperty(int, notify=addresslistShowTypeChanged)
    def addresslistShowType(self):
        return self.config.GUI_QML_ADDRESS_LIST_SHOW_TYPE

    @addresslistShowType.setter
    def addresslistShowType(self, addresslistShowType):
        if addresslistShowType != self.config.GUI_QML_ADDRESS_LIST_SHOW_TYPE:
            self.config.GUI_QML_ADDRESS_LIST_SHOW_TYPE = addresslistShowType
            self.addresslistShowTypeChanged.emit()

    addresslistShowUsedChanged = pyqtSignal()
    @pyqtProperty(bool, notify=addresslistShowUsedChanged)
    def addresslistShowUsed(self):
        return self.config.GUI_QML_ADDRESS_LIST_SHOW_USED

    @addresslistShowUsed.setter
    def addresslistShowUsed(self, addresslistShowUsed):
        if addresslistShowUsed != self.config.GUI_QML_ADDRESS_LIST_SHOW_USED:
            self.config.GUI_QML_ADDRESS_LIST_SHOW_USED = addresslistShowUsed
            self.addresslistShowUsedChanged.emit()

    outputValueRoundingChanged = pyqtSignal()
    @pyqtProperty(bool, notify=outputValueRoundingChanged)
    def outputValueRounding(self):
        return self.config.WALLET_COIN_CHOOSER_OUTPUT_ROUNDING

    @outputValueRounding.setter
    def outputValueRounding(self, outputValueRounding):
        if outputValueRounding != self.config.WALLET_COIN_CHOOSER_OUTPUT_ROUNDING:
            self.config.WALLET_COIN_CHOOSER_OUTPUT_ROUNDING = outputValueRounding
            self.outputValueRoundingChanged.emit()

    lightningPaymentFeeMaxMillionthsChanged = pyqtSignal()
    @pyqtProperty(int, notify=lightningPaymentFeeMaxMillionthsChanged)
    def lightningPaymentFeeMaxMillionths(self):
        return self.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS

    @lightningPaymentFeeMaxMillionths.setter
    def lightningPaymentFeeMaxMillionths(self, lightningPaymentFeeMaxMillionths):
        if lightningPaymentFeeMaxMillionths != self.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS:
            self.config.LIGHTNING_PAYMENT_FEE_MAX_MILLIONTHS = lightningPaymentFeeMaxMillionths
            self.lightningPaymentFeeMaxMillionthsChanged.emit()

    nostrRelaysChanged = pyqtSignal()
    @pyqtProperty(str, notify=nostrRelaysChanged)
    def nostrRelays(self):
        return self.config.NOSTR_RELAYS

    @nostrRelays.setter
    def nostrRelays(self, nostr_relays):
        if nostr_relays != self.config.NOSTR_RELAYS:
            self.config.NOSTR_RELAYS = nostr_relays if nostr_relays else None
            self.nostrRelaysChanged.emit()

    swapServerNPubChanged = pyqtSignal()
    @pyqtProperty(str, notify=swapServerNPubChanged)
    def swapServerNPub(self):
        return self.config.SWAPSERVER_NPUB

    @swapServerNPub.setter
    def swapServerNPub(self, swapserver_npub):
        if swapserver_npub != self.config.SWAPSERVER_NPUB:
            self.config.SWAPSERVER_NPUB = swapserver_npub
            self.swapServerNPubChanged.emit()

    lnUtxoReserveChanged = pyqtSignal()
    @pyqtProperty(QEAmount, notify=lnUtxoReserveChanged)
    def lnUtxoReserve(self):
        self._lnutxoreserve = QEAmount(amount_sat=self.config.LN_UTXO_RESERVE)
        return self._lnutxoreserve

    walletShouldUseSinglePasswordChanged = pyqtSignal()
    @pyqtProperty(bool, notify=walletShouldUseSinglePasswordChanged)
    def walletShouldUseSinglePassword(self):
        """
        NOTE: this only indicates if we even want to use a single password, to check if we
        actually use a single password the daemon needs to be checked.
        """
        return self.config.WALLET_SHOULD_USE_SINGLE_PASSWORD

    walletDidUseSinglePasswordChanged = pyqtSignal()
    @pyqtProperty(bool, notify=walletDidUseSinglePasswordChanged)
    def walletDidUseSinglePassword(self):
        """
        Allows to guess if this is a unified password instance without having
        unlocked any wallet yet. Might be out of sync e.g. if wallet files get copied manually.
        """
        # TODO: consider removing once encrypted wallet file headers are available
        return self.config.WALLET_DID_USE_SINGLE_PASSWORD

    @pyqtSlot('qint64', result=str)
    @pyqtSlot(QEAmount, result=str)
    def formatSatsForEditing(self, satoshis):
        if isinstance(satoshis, QEAmount):
            satoshis = satoshis.satsInt
        return self.config.format_amount(
            satoshis,
            add_thousands_sep=False,
        )

    @pyqtSlot('qint64', result=str)
    @pyqtSlot('qint64', bool, result=str)
    @pyqtSlot(QEAmount, result=str)
    @pyqtSlot(QEAmount, bool, result=str)
    def formatSats(self, satoshis, with_unit=False):
        if isinstance(satoshis, QEAmount):
            satoshis = satoshis.satsInt
        if with_unit:
            return self.config.format_amount_and_units(satoshis)
        else:
            return self.config.format_amount(satoshis)

    @pyqtSlot(QEAmount, result=str)
    @pyqtSlot(QEAmount, bool, result=str)
    def formatMilliSats(self, amount, with_unit=False):
        assert isinstance(amount, QEAmount), f"unexpected type for amount: {type(amount)}"
        msats = amount.msatsInt
        precision = 3  # config.amt_precision_post_satoshi is not exposed in preferences
        sats = Decimal(msats) / 1000  # Platurum (BR-31): exact (a float loses msat digits of large amounts)
        if with_unit:
            return self.config.format_amount_and_units(sats, precision=precision)
        else:
            return self.config.format_amount(sats, precision=precision)

    @pyqtSlot(str, result=QEAmount)
    @pyqtSlot(str, str, result=QEAmount)
    def unitsToSats(self, unitAmount, unit=None):
        """the amount of an amount field's text (in `unit`, the base unit by default; Platurum BR-99: the
        separators of AMOUNT_SEPARATORS are removed, anything else than ASCII digits and one point gives an empty
        amount — no exponent, sign, NaN or other digits; BR-383: on a language with the decimal comma the sign is a
        comma or a point, one of them, once — '1,840.00' is an empty amount, never guessed)"""
        self._amount = QEAmount()
        text = ''.join(c for c in unitAmount if c not in AMOUNT_SEPARATORS)
        text = plain_decimal_text(text, self.config.amt_decimal_sign)
        if text is None:
            return self._amount
        decimal_point = (self.config.BTC_AMOUNTS_DECIMAL_POINT if unit is None
                         else base_unit_name_to_decimal_point(unit))
        # Platurum (BR-618, fix round 2, review B N3): in sat a whole part with a leading zero before another digit is
        # no amount — for the field and for every screen that parses its text again (never 00015 = 15 sat)
        if decimal_point == 0 and leading_zero_whole(text):
            return self._amount
        x = Decimal(text)

        sat_max_precision = decimal_point
        msat_max_precision = decimal_point + 3
        sat_max_prec_amount = int(pow(10, sat_max_precision) * x)
        msat_max_prec_amount = int(pow(10, msat_max_precision) * x)
        self._amount = QEAmount(amount_sat=sat_max_prec_amount, amount_msat=msat_max_prec_amount)
        return self._amount

    @pyqtSlot('quint64', result=str)
    def satsToUnits(self, satoshis):
        # Platurum (BR-99): exact digits (Decimal), never a float ("1e-08" for 1 sat in BTC); BR-383: the text goes into
        # an amount field, in the app's decimal sign (format_satoshis_plain itself, BIP21's and the CLI's, keeps the dot)
        text = format_satoshis_plain(satoshis, decimal_point=self.config.BTC_AMOUNTS_DECIMAL_POINT)
        return text.replace('.', self.config.amt_decimal_sign)
