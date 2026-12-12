import functools
import time
from datetime import date, datetime
from typing import TYPE_CHECKING, Dict, Any, Optional

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtCore import Qt, QAbstractListModel, QModelIndex, QLocale, QTimer

from electrum.i18n import is_rtl_language
from electrum.logging import get_logger
from electrum.util import Satoshis, TxMinedInfo
from electrum.address_synchronizer import (TX_HEIGHT_FUTURE, TX_HEIGHT_LOCAL, TX_HEIGHT_UNCONF_PARENT,
                                          TX_HEIGHT_UNCONFIRMED)
from electrum.invoices import PR_PAID

from electrum.gui.common_qt.util import QtEventListener, qt_event_listener
from electrum.gui.default_lang import get_default_language

from .qetypes import QEAmount


if TYPE_CHECKING:
    from electrum.wallet import Abstract_Wallet


@functools.lru_cache(maxsize=None)
def _default_language() -> str:
    # (asked once: the app reads its default language at the start only; a phone language changed later shows after a
    # restart, as the rest of the app's texts)
    return get_default_language(gui_name='qml')


class QETransactionListModel(QAbstractListModel, QtEventListener):
    _logger = get_logger(__name__)

    # define listmodel rolemap
    _ROLE_NAMES=('txid', 'fee_sat', 'height', 'confirmations', 'timestamp', 'monotonic_timestamp',
                 'incoming', 'value', 'date', 'label', 'txpos_in_block', 'fee',
                 'inputs', 'outputs', 'section', 'type', 'lightning', 'payment_hash', 'key', 'complete')
    _ROLE_KEYS = range(Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + len(_ROLE_NAMES))
    _ROLE_MAP  = dict(zip(_ROLE_KEYS, [bytearray(x.encode()) for x in _ROLE_NAMES]))
    _ROLE_RMAP = dict(zip(_ROLE_NAMES, _ROLE_KEYS))

    requestRefresh = pyqtSignal()

    def __init__(self, wallet: 'Abstract_Wallet', parent=None, *, onchain_domain=None, include_lightning=True):
        super().__init__(parent)
        self.wallet = wallet
        self.onchain_domain = onchain_domain
        self.include_lightning = include_lightning

        self.tx_history: list[dict] = []
        self._tx_positions: dict[str, int] = {}  # txid/payment_hash -> row index in tx_history

        self.register_callbacks()
        self.destroyed.connect(lambda: self.on_destroy())
        self.requestRefresh.connect(lambda: self.initModel())

        self._clock_read = None  # (today, the UTC offset, the language) the rows' dates were computed with
        # BR-554: the clock read once a minute while the app is open (refreshDates)
        self._clock = QTimer(self)
        self._clock.setInterval(self.CLOCK_INTERVAL_MS)
        self._clock.timeout.connect(self.refreshDates)
        self._clock.start()

        self._dirty = True
        self.initModel()

    def on_destroy(self):
        self.unregister_callbacks()

    @qt_event_listener
    def on_event_verified(self, wallet, txid, info):
        if wallet == self.wallet:
            self._logger.debug('verified event for txid %s' % txid)
            self.on_tx_verified(txid, info)

    @qt_event_listener
    def on_event_adb_set_future_tx(self, adb, txid):
        if adb != self.wallet.adb:
            return
        self._logger.debug(f'adb_set_future_tx event for txid {txid}')
        i = self._tx_positions.get(txid)
        if i is not None:
            self._update_future_txitem(i)

    @qt_event_listener
    def on_event_fee_histogram(self, histogram):
        self._logger.debug(f'fee histogram updated')
        for i, tx_item in enumerate(self.tx_history):
            if 'height' not in tx_item:  # filter to on-chain
                continue
            if tx_item['confirmations'] > 0:  # filter out already mined
                continue
            txid = tx_item['txid']
            tx = self.wallet.db.get_transaction(txid)
            if not tx:
                continue
            txinfo = self.wallet.get_tx_info(tx)
            status, status_str = self.wallet.get_tx_status(txid, txinfo.tx_mined_status)
            tx_item['date'] = status_str
            index = self.index(i, 0)
            roles = [self._ROLE_RMAP['date']]
            self.dataChanged.emit(index, index, roles)

    @qt_event_listener
    def on_event_label_changed(self, wallet: 'Abstract_Wallet', key: str, label: str | None):
        if wallet != self.wallet:
            return
        if (i := self._tx_positions.get(key)) is None:
            # not a row key, but rows may have a label derived from it (e.g. an address label)
            for txid in self.wallet.get_txids_with_label_derived_from(key):
                if txid in self._tx_positions:
                    self.updateTxLabel(txid, self.wallet.get_label_for_txid(txid) or '')
            return
        if label is None:  # label cleared, fall back to derived label
            if self.tx_history[i]['lightning']:
                label = self.wallet.get_label_for_rhash(key)
            else:
                label = self.wallet.get_label_for_txid(key)
        self.updateTxLabel(key, label or '')

    @qt_event_listener
    def on_event_new_transaction(self, wallet, tx):
        if wallet == self.wallet:
            self.setDirty()  # assuming wallet.is_up_to_date triggers after

    @qt_event_listener
    def on_event_removed_transaction(self, wallet, tx):
        if wallet == self.wallet:
            self.setDirty()

    @qt_event_listener
    def on_event_adb_tx_height_changed(self, adb, txid, old_height, new_height):
        if adb == self.wallet.adb:
            self._logger.debug(f'tx_height_changed {txid}. {old_height} -> {new_height}')
            self.setDirty()  # assuming wallet.is_up_to_date triggers after

    @qt_event_listener
    def on_event_wallet_updated(self, wallet):
        if wallet == self.wallet:
            if self.include_lightning:
                self.setDirty()  # lightning history changes don't come with tx events, see #9856
            if wallet.is_up_to_date():
                self.initModel()  # refresh if dirty

    @qt_event_listener
    def on_event_payment_succeeded(self, wallet, key):
        # only on include_lightning, as the payment_succeeded callback is lightning only
        if wallet == self.wallet and self.include_lightning:
            # TODO: we can probably just add the payment instead of recreating the whole history (expensive)
            self.initModel(True)

    @qt_event_listener
    def on_event_request_status(self, wallet, key, status):
        # only on include_lightning, as the new_transaction callback already handles on-chain
        if wallet == self.wallet and status == PR_PAID and self.include_lightning:
            # TODO: we can probably just add the payment instead of recreating the whole history (expensive)
            self.initModel(True)

    def rowCount(self, index):
        return len(self.tx_history)

    # also expose rowCount as a property
    countChanged = pyqtSignal()
    @pyqtProperty(int, notify=countChanged)
    def count(self):
        return len(self.tx_history)

    def roleNames(self):
        return self._ROLE_MAP

    def data(self, index, role):
        tx = self.tx_history[index.row()]
        role_index = role - Qt.ItemDataRole.UserRole

        try:
            value = tx[self._ROLE_NAMES[role_index]]
        except KeyError as e:
            self._logger.error(f'non-existing key "{self._ROLE_NAMES[role_index]}" requested')
            value = None

        if isinstance(value, (bool, list, int, str, QEAmount)) or value is None:
            return value
        if isinstance(value, Satoshis):
            return value.value
        return str(value)

    @pyqtSlot()
    def setDirty(self):
        self._dirty = True

    def clear(self):
        self.beginResetModel()
        self.tx_history = []
        self._tx_positions = {}
        self.endResetModel()

    def tx_to_model(self, tx_item):
        #self._logger.debug(str(tx_item))
        item = tx_item

        item['key'] = item.get('txid') or item['payment_hash'] or item['group_id'] # fixme: this is fragile

        if 'lightning' not in item:
            item['lightning'] = False

        if item['lightning']:
            item['value'] = QEAmount(amount_sat=item['value'].value, amount_msat=item['amount_msat'])
            item['incoming'] = True if item['amount_msat'] > 0 else False
            item['confirmations'] = 0
        else:
            item['value'] = QEAmount(amount_sat=item['value'].value)

        if 'txid' in item:
            tx = self.wallet.db.get_transaction(item['txid'])
            if tx:
                item['complete'] = tx.is_complete()
            else:  # due to races, tx might have already been removed from history
                item['complete'] = False

        # newly arriving txs, or (partially/fully signed) local txs have no (block) timestamp
        # FIXME just use wallet.get_tx_status, and change that as needed
        if not item['timestamp']:  # onchain: local or mempool or unverified txs
            if not item['lightning']:
                txid = item['txid']
                assert txid
                tx_mined_info = self._tx_mined_info_from_tx_item(tx_item)
                item['section'] = 'local' if tx_mined_info.is_local_like() else 'mempool'
                status, status_str = self.wallet.get_tx_status(txid, tx_mined_info=tx_mined_info)
                item['date'] = status_str
        else:  # lightning or already mined (and SPV-ed) onchain txs
            today, _, language = self._clock_read
            item['section'], item['date'] = self._date_of(item['timestamp'], today, language)

        return item

    # Platurum (BR-554, BR-555): the date of a row and its section, one rule on the Wallet tab's «Recent», the History tab
    # and an address's history. A row of today (the calendar day of the phone's time zone) shows its time («11:54»);
    # an older row of this year its day and month with the time («10 дек, 07:36»), of another year also the year
    # («31 дек 2025, 14:44»). The section of a row is 'today', else its month and year as the header shows it
    # («Декабрь 2026»): the month's full name in the nominative, the header's first letter a capital (a name after the
    # year starts lower case). The order of the parts and
    # the month's names are those of the app's language (Unicode CLDR: Qt's month names, the order of ICU's skeletons
    # MMMd / yMMMd / yMMMM); the calendar is the Gregorian one and the digits are ASCII in every language (as the rest
    # of the app). The day, the section and the date are computed from one reading of the clock, in one time zone.
    # (b: the month's short name as a date writes it; B: its full name standing alone; M: its number)
    _DATE_PATTERNS = {
        # language: (day and month, day month and year, the header's month and year, date with the time)
        'en': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'ar': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}، {time}'),
        'bg': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'cs': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date} {time}'),
        'da': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date}, {time}'),
        'de': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date}, {time}'),
        'el': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'eo': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'es': ('{d} {b}', '{d} {b} {y}', '{B} de {y}', '{date}, {time}'),
        'fa': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}، {time}'),
        'fr': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'hu': ('{b} {d}.', '{y}. {b} {d}.', '{y}. {B}', '{date} {time}'),
        'hy': ('{d} {b}', '{d} {b}, {y} թ.', '{y} թ․ {B}', '{date}, {time}'),
        'id': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'it': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'ja': ('{M}月{d}日', '{y}年{M}月{d}日', '{y}年{M}月', '{date} {time}'),
        'ky': ('{d}-{b}', '{y}-ж. {d}-{b}', '{y}-ж., {B}', '{date} {time}'),
        'lv': ('{d}. {b}', '{y}. g. {d}. {b}', '{y}. g. {B}', '{date} {time}'),
        'nb': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date}, {time}'),
        'nl': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'pl': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'pt': ('{d} de {b}', '{d} de {b} de {y}', '{B} de {y}', '{date}, {time}'),
        'ro': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'ru': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'sk': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date}, {time}'),
        'sl': ('{d}. {b}', '{d}. {b} {y}', '{B} {y}', '{date}, {time}'),
        'sv': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date} {time}'),
        'ta': ('{b} {d}', '{d} {b}, {y}', '{B} {y}', '{date}, {time}'),
        'th': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date} {time}'),
        'tr': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date} {time}'),
        'uk': ('{d} {b}', '{d} {b} {y}', '{B} {y}', '{date}, {time}'),
        'vi': ('{d} {b}', '{d} {b}, {y}', '{B} năm {y}', '{time} {date}'),
        'zh': ('{M}月{d}日', '{y}年{M}月{d}日', '{y}年{M}月', '{date} {time}'),
    }
    # the languages whose short month names lose their abbreviation's dot (BR-554, the owner's «10 дек, 07:36»)
    _MONTH_WITHOUT_DOT = ('ru',)

    @staticmethod
    def _base_language(language: Optional[str]) -> str:
        base = (language or '').replace('-', '_').split('_')[0].lower()
        return base if base in QETransactionListModel._DATE_PATTERNS else 'en'

    @staticmethod
    @functools.lru_cache(maxsize=None)
    def _month_names(language: Optional[str]) -> tuple:
        """Platurum (BR-554, BR-555): the months January..December of a language of the app (English for None) — the short
        names as a date writes them, the full names standing alone (Qt's locale data, the Unicode CLDR)"""
        locale = QLocale(language) if language else QLocale(QLocale.Language.English)
        short = tuple(locale.monthName(m, QLocale.FormatType.ShortFormat) for m in range(1, 13))
        if QETransactionListModel._base_language(language) in QETransactionListModel._MONTH_WITHOUT_DOT:
            short = tuple(name[:-1] if name.endswith('.') else name for name in short)
        full = tuple(locale.standaloneMonthName(m, QLocale.FormatType.LongFormat) for m in range(1, 13))
        return short, full

    @staticmethod
    def _parts(date, language: Optional[str]) -> dict:
        short, full = QETransactionListModel._month_names(language)
        return dict(d=date.day, M=date.month, y=date.year, b=short[date.month - 1], B=full[date.month - 1])

    @staticmethod
    def today() -> date:
        """the calendar day of the phone's clock (a function: the cells set the clock through it)"""
        return datetime.now().date()

    @staticmethod
    def get_section_by_timestamp(timestamp, *, today: Optional[date] = None, language: Optional[str] = None) -> str:
        """Platurum (BR-555): 'today' for a row of today (or later: a block's time may run ahead of the phone's clock),
        else the header of the row's month in the app's language («Декабрь 2026»)"""
        today = today or QETransactionListModel.today()
        txdate = datetime.fromtimestamp(timestamp).date()
        if txdate >= today:
            return 'today'
        lang = QETransactionListModel._base_language(language)
        pattern = QETransactionListModel._DATE_PATTERNS[lang][2]
        parts = QETransactionListModel._parts(txdate, language)
        if not pattern.startswith('{B}'):  # a month's name after the year is a word inside the line (ky: «2026-ж., декабрь»)
            parts['B'] = parts['B'][:1].lower() + parts['B'][1:]
        text = pattern.format(**parts)
        return text[:1].upper() + text[1:]

    @staticmethod
    def format_date(when: datetime, *, today: Optional[date] = None, language: Optional[str] = None) -> str:
        """Platurum (BR-554): «11:54» today (or later), «10 дек, 07:36» earlier this year, «31 дек 2025, 14:44» in
        another year — in the app's language (`language`, a code of electrum.i18n.languages; None: English). A language
        written right to left gets its date as one isolate (FSI … PDI): «· date» after a Latin word keeps its order"""
        today = today or QETransactionListModel.today()
        time_text = when.strftime('%H:%M')
        if when.date() >= today:
            return time_text
        lang = QETransactionListModel._base_language(language)
        md, ymd, _, with_time = QETransactionListModel._DATE_PATTERNS[lang]
        day = (md if when.year == today.year else ymd).format(**QETransactionListModel._parts(when, language))
        text = with_time.format(date=day, time=time_text)
        return '⁨' + text + '⁩' if is_rtl_language(language) else text

    def _app_language(self) -> str:
        """Platurum (BR-71): the language the app shows: the one chosen in the settings, or for "Default" the one the
        app detects at its start (run_electrum: the same choice, before the GUI loads)"""
        return self.wallet.config.LOCALIZATION_LANGUAGE or _default_language()

    def _date_of(self, timestamp, today: date, language: str) -> tuple:
        """(section, date) of a row with a time, from one reading of the clock (`today`)"""
        return (self.get_section_by_timestamp(timestamp, today=today, language=language),
                self.format_date(datetime.fromtimestamp(timestamp), today=today, language=language))

    # Platurum (BR-554): a model that showed its rows yesterday shows them again with today's dates — after midnight, or
    # after the phone's time zone changed — while it is shown and without a new transaction. The clock is read once a
    # minute by _clock (Qt runs a timer only while the app is open, and on the way back to the front it runs the one
    # that fell due at once), and whenever a view of the model asks for it (initModel, when a tab or page is shown).
    # Why a timer: no system event tells the app that a day began, and Python follows a new time zone only when told
    # (time.tzset). Only the rows whose section or date changed are announced (dataChanged): no row moves, and the view
    # keeps its place.
    CLOCK_INTERVAL_MS = 60_000

    def _read_clock(self) -> tuple:
        if hasattr(time, 'tzset'):  # (not on Windows)
            time.tzset()  # a new time zone of the phone, for datetime.fromtimestamp / now
        return self.today(), time.localtime().tm_gmtoff, self._app_language()

    @pyqtSlot()
    def refreshDates(self):
        """the rows' sections and dates again, if the day or the time zone changed since they were computed"""
        clock = self._read_clock()
        if clock == self._clock_read:
            return
        self._clock_read = clock
        today, _, language = clock
        changed = []
        for i, item in enumerate(self.tx_history):
            if not item.get('timestamp') or item.get('section') in ('local', 'mempool'):
                continue
            section, date_text = self._date_of(item['timestamp'], today, language)
            if section != item.get('section') or date_text != item.get('date'):
                item['section'], item['date'] = section, date_text
                changed.append(i)
        if not changed:
            return
        self.datesAboutToChange.emit()
        roles = [self._ROLE_RMAP['section'], self._ROLE_RMAP['date']]
        first = prev = changed[0]
        for i in changed[1:] + [None]:  # one dataChanged per run of neighbouring rows
            if i is not None and i == prev + 1:
                prev = i
                continue
            self.dataChanged.emit(self.index(first, 0), self.index(prev, 0), roles)
            if i is not None:
                first = prev = i
        self.datesChanged.emit()

    # (BR-554) around the rows whose date changed: a view keeps its top row in place (M3HistoryList)
    datesAboutToChange = pyqtSignal()
    datesChanged = pyqtSignal()

    @staticmethod
    def _tx_mined_info_from_tx_item(tx_item: Dict[str, Any]) -> TxMinedInfo:
        # FIXME a bit hackish to have to reconstruct the TxMinedInfo... same thing in qt-gui
        tx_mined_info = TxMinedInfo(
            _height=tx_item['height'],
            conf=tx_item['confirmations'],
            timestamp=tx_item['timestamp'],
            wanted_height=tx_item.get('wanted_height', None),
        )
        return tx_mined_info

    @pyqtSlot()
    @pyqtSlot(bool)
    def initModel(self, force: bool = False):
        # only (re)construct if dirty or forced
        if not self._dirty and not force:
            self.refreshDates()  # BR-554: a view shown again on another day
            return

        self._logger.debug('retrieving history')
        self._clock_read = self._read_clock()  # BR-554: every row's date from one reading of the clock
        history = self.wallet.get_full_history(
            onchain_domain=self.onchain_domain,
            include_lightning=self.include_lightning,
        )

        self.clear()

        txs = [self.tx_to_model(tx) for key, tx in reversed(history.items())]
        self._order_local_rows(txs)
        for i, m in enumerate(txs):
            if 'txid' in m:
                self._tx_positions[m['txid']] = i
            elif 'payment_hash' in m:
                self._tx_positions[m['payment_hash']] = i

        self.beginInsertRows(QModelIndex(), 0, len(txs) - 1)
        self.tx_history = txs
        self.endInsertRows()

        self.countChanged.emit()

        self._dirty = False

    # the rows _order_local_rows puts in a stable order, by class in the order they take in the list (the wallet
    # sorts them by these heights, the list shows it reversed)
    _UNMINED_CLASSES = (TX_HEIGHT_LOCAL, TX_HEIGHT_FUTURE, TX_HEIGHT_UNCONF_PARENT, TX_HEIGHT_UNCONFIRMED)

    def _order_local_rows(self, txs: list) -> None:
        """Platurum (BR-77, BR-114): the rows of transactions not in a block — local ones (not broadcast: LOCAL, and
        FUTURE — waiting for their locktime) and those in the mempool (UNCONF_PARENT, UNCONFIRMED) — in an order that
        is the same on every start. The wallet orders them by nothing: no block, no time, and the order it gives them
        comes from a set of addresses, whose order changes with every process (AddressSynchronizer.get_history). The
        wallet does not know when such a tx was added either, so the rule is a stable key: the tx's nLockTime, highest
        first (a wallet writes the chain tip into a tx it creates, so the newer one usually comes first), then the
        txid. Only these rows move, and only among the places they already take: every other row (mined, lightning,
        a group) keeps its place, and the classes keep their order: LOCAL, FUTURE, UNCONF_PARENT, UNCONFIRMED."""
        slots = [i for i, m in enumerate(txs)
                 if not m['lightning'] and 'children' not in m and m.get('height') in self._UNMINED_CLASSES]
        if len(slots) < 2:
            return

        def key(m):
            tx = self.wallet.db.get_transaction(m['txid'])
            locktime = tx.locktime if tx else 0
            return self._UNMINED_CLASSES.index(m['height']), -locktime, m['txid']

        for i, m in zip(slots, sorted((txs[i] for i in slots), key=key)):
            txs[i] = m

    def on_tx_verified(self, txid: str, info: TxMinedInfo):
        i = self._tx_positions.get(txid)
        if i is None:
            return
        tx = self.tx_history[i]
        tx['height'] = info.height()
        tx['confirmations'] = info.conf
        tx['timestamp'] = info.timestamp
        self.refreshDates()  # (BR-554: the other rows' dates of the same reading of the clock)
        today, _, language = self._clock_read
        tx['section'], tx['date'] = self._date_of(info.timestamp, today, language)
        index = self.index(i, 0)
        roles = [self._ROLE_RMAP[x] for x in ['section', 'height', 'confirmations', 'timestamp', 'date']]
        self.dataChanged.emit(index, index, roles)

    def _update_future_txitem(self, tx_item_idx: int):
        tx_item = self.tx_history[tx_item_idx]
        # note: local txs can transition to future, as "future" state is not persisted
        if tx_item.get('height') not in (TX_HEIGHT_FUTURE, TX_HEIGHT_LOCAL):
            return
        txid = tx_item['txid']
        tx = self.wallet.db.get_transaction(txid)
        if tx is None:
            return
        txinfo = self.wallet.get_tx_info(tx)
        status, status_str = self.wallet.get_tx_status(txid, txinfo.tx_mined_status)
        tx_item['date'] = status_str
        # note: if the height changes, that might affect the history order, but we won't re-sort now.
        tx_item['height'] = self.wallet.adb.get_tx_height(txid).height()
        index = self.index(tx_item_idx, 0)
        roles = [self._ROLE_RMAP[x] for x in ['height', 'date']]
        self.dataChanged.emit(index, index, roles)

    @pyqtSlot(str, str)
    def updateTxLabel(self, key, label):
        if (i := self._tx_positions.get(key)) is None:
            return

        tx = self.tx_history[i]
        if 'children' in tx:  # group row, shows the group label (see wallet.get_full_history), not a tx label
            return
        tx['label'] = label

        index = self.index(i, 0)
        self.dataChanged.emit(index, index, [self._ROLE_RMAP['label']])

    @pyqtSlot(int)
    def updateBlockchainHeight(self, height):
        self._logger.debug(f'updating height to {height}')
        if not self.tx_history:
            return
        for i, tx_item in enumerate(self.tx_history):
            if 'height' in tx_item:
                if tx_item['height'] > 0:
                    tx_item['confirmations'] = height - tx_item['height'] + 1
                elif tx_item['height'] in (TX_HEIGHT_FUTURE, TX_HEIGHT_LOCAL):
                    self._update_future_txitem(i)
        self.dataChanged.emit(
            self.index(0, 0),
            self.index(len(self.tx_history) - 1, 0),
            [self._ROLE_RMAP['confirmations']],
        )
