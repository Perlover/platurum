"""Platurum, track fiat-home (BR-298, BR-313; plan v2 §3, §4 I1 + plan v3 + edits E1-E3): the fiat currency follows the
mobile network's country, set once at the first start and at each opening of the wallet; never otherwise.

Behaviour of the REAL code — electrum/gui/qml/qefxcountry.py (the country -> currency map, the decisions) and the REAL
QEFX (electrum/gui/qml/qefx.py) over a REAL SimpleConfig in a temporary directory and a stand-in FxThread (no network:
its currency and switch are FxThread's own, a real exchange class stands in for the running provider, nothing is
fetched), the countries from a made-up source (the Android branch is driven by `is_android=True`):
- TestMap: the country -> currency of Qt's CLDR data for the plan's countries, by hand (ISO 4217), and the territories
  Qt does not know (rejected, not «USD»).
- TestInitial: the initial currency (acceptance 3): network -> SIM -> locale region, the provider's list, USD, the
  provider's own currency when it has no USD (coordinator on F3).
- TestFirstStart (rows A1-A4): fiat turned on ONCE on Android when `use_exchange_rate` was never saved; a saved value,
  on or off, and a saved currency never touched; the order currency -> on -> country.
- TestOpening (rows B1-B8, R8, R8b, order): followCountry — the opening's decision.
- TestHandPick (rows H1-H3): pickCurrency, the sheet's and the Settings row's.
- TestWalk: acceptance 4 and 6 as the owner told them (a Czech SIM in Germany, a hand pick, Austria).
- TestRows: the rows of the currency sheet (currencyRows).
- TestSource: the Android source — jnius never off the GUI thread, a failed read is '' and logs no country.
- TestFollower (subprocess, F6): the return to the front — QEFX's own follower of the application state emits
  openingDue once per return (→ Active), never on a leave; driven by Qt's own state call.
Expected values: literals written by hand (country codes, ISO 4217 currencies, the plan's table), never the code's own.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from PyQt6 import sip
from PyQt6.QtCore import QObject

from electrum import exchange_rate
from electrum.exchange_rate import FxThread
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qefxcountry
from electrum.gui.qml.qefx import QEFX
from electrum.gui.qml.qefxcountry import CountrySource, currency_of, decide_opening, initial_currency

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# the provider of a fresh install and its spot list (electrum/currencies.json): RON, AMD, KGS, IRR are not in it
COINGECKO = 'CoinGecko'


class Source:
    """made-up countries; counts the reads"""
    def __init__(self, network='', sim='', locale=''):
        self.values = {'network': network, 'sim': sim, 'locale': locale}
        self.reads = []

    def network(self):
        self.reads.append('network')
        return self.values['network']

    def sim(self):
        self.reads.append('sim')
        return self.values['sim']

    def locale_region(self):
        self.reads.append('locale')
        return self.values['locale']

    def display_name(self, country):
        return 'name-of-' + country if country else ''


class StandFx(FxThread):
    """FxThread without its network job: the currency and the switch from the config (FxThread's own methods), a real
    exchange class as the running provider; records the calls that change something, in order"""
    def __init__(self, config, provider=COINGECKO, fail_currency=False):
        self.config = config
        self.ccy = self.get_currency()
        self.exchange = getattr(exchange_rate, provider)(None, None)
        self.calls = []
        self.fail_currency = fail_currency

    def set_currency(self, ccy):
        if self.fail_currency:
            raise RuntimeError('made-up failure')
        self.calls.append(('currency', ccy))
        super().set_currency(ccy)

    def set_enabled(self, b):
        self.calls.append(('enabled', b))
        super().set_enabled(b)

    def trigger_update(self):
        pass

    def on_quotes(self, *, received_new_data=False):
        pass


class _Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='fx-country-')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.config = SimpleConfig({'electrum_path': self.tmp})

    def qefx(self, source, *, android=True, provider=COINGECKO, fail_currency=False):
        fx = StandFx(self.config, provider, fail_currency)
        q = QEFX(fx, self.config, country_source=source, is_android=android)
        # fix2: deleted explicitly after the cell, as qt_util.delete_qobject does — if the GC deletes it, its destroyed
        # handler (qefx.py) may run on a half-cleared object: the file dumped core at its exit after every cell passed
        self.addCleanup(sip.delete, q)
        self.addCleanup(q.unregister_callbacks)
        q.changes = []
        q.fiatCurrencyChanged.connect(lambda: q.changes.append(fx.ccy))
        return fx, q

    def saved(self):
        """what the config file holds of the three keys (None: not saved)"""
        cv = self.config.cv
        return tuple(var.get() if var.is_set() else None
                     for var in (cv.FX_USE_EXCHANGE_RATE, cv.FX_CURRENCY, cv.FX_COUNTRY))

    def save(self, enabled=None, currency=None, country=None):
        if enabled is not None:
            self.config.FX_USE_EXCHANGE_RATE = enabled
        if currency is not None:
            self.config.FX_CURRENCY = currency
        if country is not None:
            self.config.FX_COUNTRY = country


class TestMap(unittest.TestCase):

    def test_country_to_currency(self):
        cases = {'CZ': 'CZK', 'DE': 'EUR', 'AT': 'EUR', 'RU': 'RUB', 'US': 'USD', 'GB': 'GBP', 'IN': 'INR',
                 'FR': 'EUR', 'HR': 'EUR', 'BG': 'EUR', 'JP': 'JPY', 'CH': 'CHF', 'UA': 'UAH',
                 'RO': 'RON', 'AM': 'AMD', 'KG': 'KGS', 'IR': 'IRR', 'cz': 'CZK',
                 # territories Qt resolves silently to en_US: no currency, not «USD»
                 'AQ': '', 'ZZ': '', 'EU': '', '': '', 'C': '', '12': ''}
        self.assertEqual(cases, {cc: currency_of(cc) for cc in cases})

    def test_the_provider_lacks_these(self):
        """the premise of R8 / the initial USD: CoinGecko gives no spot rate for RON, AMD, KGS, IRR"""
        offered = set(exchange_rate.CURRENCIES[COINGECKO])
        self.assertEqual(set(), {'RON', 'AMD', 'KGS', 'IRR'} & offered)
        self.assertTrue({'CZK', 'EUR', 'USD', 'RUB', 'JPY'} <= offered)


class TestInitial(unittest.TestCase):

    def test_first_known_country(self):
        cg = exchange_rate.CURRENCIES[COINGECKO]
        self.assertEqual('EUR', initial_currency(['DE', 'CZ', 'RU'], cg))      # the network's
        self.assertEqual('CZK', initial_currency(['', 'CZ', 'RU'], cg))        # no network: the SIM's
        self.assertEqual('RUB', initial_currency(['', '', 'RU'], cg))          # neither: the locale's
        self.assertEqual('USD', initial_currency(['', '', ''], cg))            # none known
        self.assertEqual('USD', initial_currency(['RO', 'CZ', 'CZ'], cg))      # the network's, not offered
        self.assertEqual('USD', initial_currency(['AQ', 'CZ', 'CZ'], cg))      # the network's has no currency

    def test_providers_without_usd(self):
        """coordinator on F3: USD only if the provider offers it, else its only currency (S5, S6)"""
        self.assertEqual('JPY', initial_currency(['CZ'], exchange_rate.CURRENCIES['BitFlyer']))
        self.assertEqual('ILS', initial_currency(['CZ'], exchange_rate.CURRENCIES['Bit2C']))
        self.assertEqual('USD', initial_currency(['CZ'], exchange_rate.CURRENCIES['BitStamp']))
        self.assertEqual('EUR', initial_currency(['AT'], exchange_rate.CURRENCIES['BitStamp']))
        self.assertEqual('USD', initial_currency(['CZ'], ()))


class TestDecide(unittest.TestCase):
    """the pure decision, rows B2-B8 (plan v2 §3) — (the currency to switch to, the country to record)"""

    def test_rows(self):
        cg = exchange_rate.CURRENCIES[COINGECKO]
        rows = {
            'B2 off': (dict(enabled=False, network='DE', recorded='CZ', current='CZK'), (None, None)),
            'B3 unknown': (dict(enabled=True, network='', recorded='CZ', current='CZK'), (None, None)),
            'B4 first': (dict(enabled=True, network='DE', recorded=None, current='CZK'), (None, 'DE')),
            'B5 same': (dict(enabled=True, network='DE', recorded='DE', current='CZK'), (None, None)),
            'B6 another': (dict(enabled=True, network='DE', recorded='CZ', current='CZK'), ('EUR', 'DE')),
            'B7 same money': (dict(enabled=True, network='DE', recorded='AT', current='EUR'), (None, 'DE')),
            'B8 not offered': (dict(enabled=True, network='RO', recorded='CZ', current='CZK'), (None, 'RO')),
            'B8 no currency': (dict(enabled=True, network='AQ', recorded='CZ', current='CZK'), (None, 'AQ')),
        }
        for name, (kw, want) in rows.items():
            with self.subTest(row=name):
                self.assertEqual(want, decide_opening(offered=cg, **kw))


class TestFirstStart(_Base):
    """rows A1-A4 (BR-298, plan v2 D5)"""

    def test_a1_desktop_writes_nothing(self):
        src = Source('DE', 'CZ', 'RU')
        self.qefx(src, android=False)
        self.assertEqual((None, None, None), self.saved())
        self.assertEqual([], src.reads)

    def test_a2_saved_off_stays_off(self):
        self.save(enabled=False)
        self.qefx(Source('DE', 'CZ'))
        self.assertEqual((False, None, None), self.saved())

    def test_a2_saved_on_with_its_currency(self):
        self.save(enabled=True, currency='JPY')
        self.qefx(Source('DE', 'CZ'))
        self.assertEqual((True, 'JPY', None), self.saved())

    def test_a3_fresh_network_known(self):
        # (fix1, review A4: a currency other than the default EUR, so that only a real set_currency can give it)
        fx, _q = self.qefx(Source('CZ', 'DE', 'RU'))
        self.assertEqual((True, 'CZK', 'CZ'), self.saved())
        self.assertEqual('CZK', fx.ccy)
        self.assertEqual([('currency', 'CZK'), ('enabled', True)], fx.calls)   # the currency first, then on

    def test_a3_fresh_no_network(self):
        """fix1 (review A1): the country the start's currency came from is recorded — here the SIM's"""
        src = Source('', 'CZ', 'RU')
        self.qefx(src)
        self.assertEqual((True, 'CZK', 'CZ'), self.saved())
        self.assertEqual(['network', 'sim'], src.reads)   # the locale is not read once the SIM is known

    def test_a3_first_start_in_airplane_abroad_then_radio_on(self):
        """fix1 (review A1, its cell r1): a first start with no network (airplane mode, a Czech SIM) in Germany — CZK
        from the SIM, CZ recorded; the radio on in Germany: the first opening switches to EUR (BR-313 item 3)"""
        src = Source('', 'CZ', 'CZ')
        fx, q = self.qefx(src)
        self.assertEqual((True, 'CZK', 'CZ'), self.saved())
        src.values['network'] = 'DE'
        q.followCountry()
        self.assertEqual(((True, 'EUR', 'DE'), 'EUR'), (self.saved(), fx.ccy))

    def test_a3_wifi_only_from_the_locale(self):
        """fix1: a Wi-Fi-only device (no SIM, no network) with the locale cs-CZ — CZK, CZ recorded; a later opening
        with the network still unknown changes nothing"""
        src = Source('', '', 'CZ')
        fx, q = self.qefx(src)
        self.assertEqual((True, 'CZK', 'CZ'), self.saved())
        q.followCountry()
        self.assertEqual(((True, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_a3_back_home_nothing(self):
        """fix1: the same airplane-mode first start at HOME — the radio on in Czechia: nothing changes (row B5)"""
        src = Source('', 'CZ', 'CZ')
        fx, q = self.qefx(src)
        src.values['network'] = 'CZ'
        q.followCountry()
        self.assertEqual(((True, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_a3_fresh_nothing_known(self):
        self.qefx(Source('', '', ''))
        self.assertEqual((True, 'USD', None), self.saved())

    def test_a3_fresh_not_offered(self):
        self.qefx(Source('RO', 'CZ'))
        self.assertEqual((True, 'USD', 'RO'), self.saved())

    def test_a4_saved_currency_kept(self):
        self.save(currency='JPY')
        fx, _q = self.qefx(Source('DE', 'CZ'))
        self.assertEqual((True, 'JPY', 'DE'), self.saved())
        self.assertEqual([('enabled', True)], fx.calls)

    def test_a4_saved_currency_no_network(self):
        """fix2 (re-review A7; acceptance 2, coordinator's decision 7): a saved currency, no network at the first start
        (airplane mode, a Czech SIM) — only the network's country may be recorded, so none; the radio on in Germany: the
        first opening records DE (row B4) and the saved currency stays"""
        self.save(currency='JPY')
        src = Source('', 'CZ', 'CZ')
        fx, q = self.qefx(src)
        self.assertEqual((True, 'JPY', None), self.saved())
        src.values['network'] = 'DE'
        q.followCountry()
        self.assertEqual(((True, 'JPY', 'DE'), []), (self.saved(), q.changes))

    def test_a3_twice_is_once(self):
        """the second start of the same install: `use_exchange_rate` is saved now — nothing more is written"""
        self.qefx(Source('DE'))
        fx, _q = self.qefx(Source('CZ'))
        self.assertEqual((True, 'EUR', 'DE'), self.saved())
        self.assertEqual([], fx.calls)


class TestOpening(_Base):
    """rows B1-B8 of followCountry (plan v2 §3, coordinator on F3)"""

    def opening(self, network, *, enabled=True, currency='CZK', country='CZ', android=True, provider=COINGECKO,
                fail=False):
        self.save(enabled=enabled, currency=currency, country=country)
        fx, q = self.qefx(Source(network, 'CZ'), android=android, provider=provider, fail_currency=fail)
        try:
            q.followCountry()
        except RuntimeError:
            pass
        return fx, q

    def test_b1_desktop(self):
        fx, q = self.opening('DE', android=False)
        self.assertEqual(((True, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_b2_fiat_off(self):
        fx, q = self.opening('DE', enabled=False)
        self.assertEqual(((False, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_b3_network_unknown(self):
        fx, q = self.opening('')
        self.assertEqual(((True, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_b4_nothing_recorded_yet(self):
        self.save(enabled=True, currency='CZK')
        fx, q = self.qefx(Source('DE', 'CZ'))
        q.followCountry()
        self.assertEqual(((True, 'CZK', 'DE'), []), (self.saved(), q.changes))

    def test_b5_the_recorded_country(self):
        fx, q = self.opening('CZ', currency='USD')
        self.assertEqual(((True, 'USD', 'CZ'), []), (self.saved(), q.changes))

    def test_b6_another_country(self):
        fx, q = self.opening('DE')
        self.assertEqual(((True, 'EUR', 'DE'), ['EUR']), (self.saved(), q.changes))
        self.assertEqual('EUR', fx.ccy)   # through set_currency: the running thread's currency too

    def test_b6_the_switch_fails_first(self):
        """the order: the currency, then the country — a failed switch leaves the country unrecorded (the next opening
        tries again)"""
        fx, q = self.opening('DE', fail=True)
        self.assertEqual(((True, 'CZK', 'CZ'), []), (self.saved(), q.changes))

    def test_b7_same_currency(self):
        fx, q = self.opening('DE', currency='EUR', country='AT')
        self.assertEqual(((True, 'EUR', 'DE'), [], []), (self.saved(), q.changes, fx.calls))

    def test_r8_not_offered_keeps_the_currency(self):
        fx, q = self.opening('RO')
        self.assertEqual(((True, 'CZK', 'RO'), []), (self.saved(), q.changes))

    def test_r8b_a_provider_with_one_currency(self):
        """the coordinator's cell (F3): provider BitFlyer (JPY only), network DE -> the currency unchanged, key DE"""
        fx, q = self.opening('DE', currency='JPY', provider='BitFlyer')
        self.assertEqual(((True, 'JPY', 'DE'), []), (self.saved(), q.changes))

    def test_f7_an_unknown_stored_provider(self):
        """F7: the stored provider's name is unknown (set_exchange ran the default class): the running class decides"""
        self.config.FX_EXCHANGE = 'NoSuchProvider'
        fx, q = self.opening('DE')
        self.assertEqual(((True, 'EUR', 'DE'), ['EUR']), (self.saved(), q.changes))


class TestHandPick(_Base):
    """rows H1-H3 (plan v2 D7, F4)"""

    def test_h1_desktop(self):
        self.save(enabled=True, currency='EUR')
        fx, q = self.qefx(Source('DE', 'CZ'), android=False)
        q.pickCurrency('CZK')
        self.assertEqual(((True, 'CZK', None), ['CZK']), (self.saved(), q.changes))

    def test_h2_network_known(self):
        self.save(enabled=True, currency='EUR', country='CZ')
        fx, q = self.qefx(Source('DE', 'CZ'))
        q.pickCurrency('CZK')
        self.assertEqual(((True, 'CZK', 'DE'), ['CZK']), (self.saved(), q.changes))

    def test_h3_network_unknown_clears(self):
        self.save(enabled=True, currency='EUR', country='CZ')
        src = Source('', 'CZ')
        fx, q = self.qefx(src)
        q.pickCurrency('USD')
        self.assertEqual(((True, 'USD', None), ['USD']), (self.saved(), q.changes))
        # then the radio is on in Germany: the first known country is recorded, the pick holds (B4)
        src.values['network'] = 'DE'
        q.followCountry()
        self.assertEqual(((True, 'USD', 'DE'), ['USD']), (self.saved(), q.changes))

    def test_empty_code(self):
        self.save(enabled=True, currency='EUR', country='CZ')
        fx, q = self.qefx(Source('DE', 'CZ'))
        q.pickCurrency('')
        self.assertEqual(((True, 'EUR', 'CZ'), []), (self.saved(), q.changes))


class TestWalk(_Base):
    """acceptance 4 and 6 in the owner's words: «Czech SIM in Germany → EUR; back in Czechia → CZK»; «in Germany with CZK
    picked by hand → CZK on every opening in Germany; the phone enters Austria → EUR»"""

    def test_the_trip(self):
        src = Source('CZ', 'CZ')
        fx, q = self.qefx(src)                                      # a new install at home
        seen = [self.saved()]
        for network, hand in (('DE', None), ('CZ', None), ('DE', None), (None, 'CZK'), ('DE', None), ('DE', None),
                              ('AT', None)):
            if hand:
                q.pickCurrency(hand)
            else:
                src.values['network'] = network
                q.followCountry()
            seen.append(self.saved())
        self.assertEqual([(True, 'CZK', 'CZ'), (True, 'EUR', 'DE'), (True, 'CZK', 'CZ'), (True, 'EUR', 'DE'),
                          (True, 'CZK', 'DE'), (True, 'CZK', 'DE'), (True, 'CZK', 'DE'), (True, 'EUR', 'AT')], seen)


class TestRows(_Base):
    """the currency sheet's rows (plan v2 D8): «where now», «home», then the rest by code"""

    def rows(self, network, sim, *, android=True, locale=''):
        self.save(enabled=True, currency='EUR')
        _fx, q = self.qefx(Source(network, sim, locale), android=android)
        return q.currencyRows()

    def head(self, rows):
        return [(r['code'], r['name'], r['group']) for r in rows if r['group'] != 'rest']

    def test_abroad(self):
        rows = self.rows('DE', 'CZ')
        self.assertEqual([('EUR', 'name-of-DE', 'here'), ('CZK', 'name-of-CZ', 'home')], self.head(rows))
        rest = [r['code'] for r in rows if r['group'] == 'rest']
        self.assertEqual(sorted(rest), rest)
        self.assertNotIn('EUR', rest)
        self.assertNotIn('CZK', rest)
        self.assertIn('USD', rest)
        self.assertEqual({''}, {r['name'] for r in rows if r['group'] == 'rest'})

    def test_at_home_one_row(self):
        self.assertEqual([('CZK', 'name-of-CZ', 'here')], self.head(self.rows('CZ', 'CZ')))

    def test_one_currency_two_countries_one_row(self):
        self.assertEqual([('EUR', 'name-of-AT', 'here')], self.head(self.rows('AT', 'DE')))

    def test_not_offered_absent(self):
        self.assertEqual([('CZK', 'name-of-CZ', 'home')], self.head(self.rows('RO', 'CZ')))

    def test_unknown_absent(self):
        self.assertEqual([], self.head(self.rows('', '')))

    def test_desktop_the_locale_region(self):
        self.assertEqual([('RUB', 'name-of-RU', 'here')],
                         self.head(self.rows('DE', 'CZ', android=False, locale='RU')))


class TestSource(unittest.TestCase):
    """the Android source (plan v2 D3): jnius only on the GUI thread; a failed read is '' and the log names no country"""

    class Phone(CountrySource):
        def __init__(self, network='de', sim='cz', fail=False):
            super().__init__(is_android=True)
            self.calls = 0
            self.values = (network, sim)
            self.fail = fail

        def _telephony(self):
            self.calls += 1
            if self.fail:
                raise RuntimeError('no telephony here, DE')
            outer = self

            class TM:
                def getNetworkCountryIso(self):
                    return outer.values[0]

                def getSimCountryIso(self):
                    return outer.values[1]
            return TM()

    def test_reads_upper_case(self):
        phone = self.Phone()
        self.assertEqual(('DE', 'CZ', 2), (phone.network(), phone.sim(), phone.calls))

    def test_never_off_the_gui_thread(self):
        phone = self.Phone()
        got = []
        t = threading.Thread(target=lambda: got.append((phone.network(), phone.sim())))
        t.start()
        t.join()
        self.assertEqual(([('', '')], 0), (got, phone.calls))

    def test_a_failed_read(self):
        phone = self.Phone(fail=True)
        with self.assertLogs(qefxcountry._logger.name, level=logging.WARNING) as logs:
            self.assertEqual('', phone.network())
        self.assertEqual(1, len(logs.output))
        self.assertIn('RuntimeError', logs.output[0])
        self.assertNotIn('DE', logs.output[0])   # the exception's text (a country here) is never logged

    def test_not_a_country(self):
        self.assertEqual(('', ''), (self.Phone('', 'xyz').network(), self.Phone('', 'xyz').sim()))

    def test_desktop_reads_no_phone(self):
        source = CountrySource(is_android=False)
        self.assertEqual(('', ''), (source.network(), source.sim()))


_DRIVER = r'''
import json, os, sys, tempfile
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv[:1])
from electrum.simple_config import SimpleConfig
from electrum.exchange_rate import FxThread
from electrum.gui.qml.qefx import QEFX

STATES = {'suspended': 0, 'hidden': 1, 'inactive': 2, 'active': 4}  # Qt::ApplicationState
_call = []


def set_app_state(name):
    """the state as the system sets it: the platform's call with synchronous delivery (as test_qml_icon_themes)"""
    if not _call:
        import ctypes, glob
        import PyQt6
        lib = None
        own = sorted(glob.glob(os.path.join(os.path.dirname(PyQt6.__file__), 'Qt6', 'lib', 'libQt6Gui.so*')))
        for path in own + ['libQt6Gui.so.6']:
            try:
                lib = ctypes.CDLL(path)
                break
            except OSError:
                continue
        call = getattr(lib, '_ZN22QWindowSystemInterface29handleApplicationStateChanged'
                            'INS_19SynchronousDeliveryEEEvN2Qt16ApplicationStateEb')
        call.argtypes = [ctypes.c_int, ctypes.c_bool]
        call.restype = None
        _call.append(call)
    _call[0](STATES[name], False)
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)


class StandFx(FxThread):
    def __init__(self, config):
        self.config = config
        self.ccy = self.get_currency()
    def trigger_update(self):
        pass
    def on_quotes(self, *, received_new_data=False):
        pass


config = SimpleConfig({'electrum_path': tempfile.mkdtemp()})
qefx = QEFX(StandFx(config), config, is_android=False)
due = []
qefx.openingDue.connect(lambda: due.append(app.applicationState().name))
out = []
for name in sys.argv[2].split(','):
    set_app_state(name)
    out.append([name, len(due)])
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''


class TestFollower(unittest.TestCase):
    """F6: QEFX follows the application state itself (qeapp.follow_application_state): openingDue exactly once per
    return to the front, never on a leave — the count after each state, by hand"""

    def test_once_per_return(self):
        seq = 'active,inactive,suspended,active,active,inactive,active'
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, ROOT, seq], capture_output=True, text=True, env=env,
                              timeout=300, cwd=ROOT)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError('driver failed (exit %s): %s' % (proc.returncode, proc.stderr[-3000:]))
        got = json.loads(lines[-1][5:])
        # the offscreen application starts Inactive (no window shown): the first Active is a return
        self.assertEqual([['active', 1], ['inactive', 1], ['suspended', 1], ['active', 2], ['active', 2],
                          ['inactive', 2], ['active', 3]], got)


if __name__ == '__main__':
    unittest.main()
