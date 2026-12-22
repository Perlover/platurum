"""Platurum, track catchup-consent (BR-248): nothing goes out from the background before the person accepted the terms
of use — the catch-up on the network map and the channel check are scheduled only after that (plan v1 D1-D6).

Behaviour (the real managers and run(); the java job services are recording stand-ins, the network a stand-in that
records its creation):
- TestGossipSchedule (C1-C5, damaged key): BackgroundCatchUpManager.update_schedule schedules only with the current terms
  accepted AND a wallet file; a fresh install, no wallet (no folder, an empty folder, a folder with only a subfolder), a
  key of an older version of the terms, or a key that cannot be read → the job is cancelled.
- TestGossipRun (C6): gossip_catch_up.run, the background process, refuses in the same cases: no network, no history.
- A wallet is any file in the wallets folder, whatever its name (D1): the other cells' wallet is default_wallet, a
  name the phone does not give, so the schedule (TestGossipSchedule) and run() (TestGossipRun) are also measured with
  the name the phone's wizard suggests (wallet_1, qedaemon.py suggestWalletName) and with a name a person types.
- TestChannelSchedule (C7, C9, damaged key): ChannelWatchManager.update_schedule cancels while the terms were never
  accepted, before it reads the store; a key of an older version keeps the check (D6).
- BR-694 (track save-edges): both runs make no network before the server and the proxy are chosen (TestGossipRun,
  TestChannelRun: the reminder still comes, no retry is asked for); settings that were reset keep the schedule of the
  channel check (TestChannelSchedule).
- TestAppStart (C8): run_electrum's Android `gui` start on a fresh install with a store of one channel: both managers
  cancel, nothing is scheduled.
- TestMessagesNotImportedEarly (C11 and the start's order): the rule's import of electrum.gui.messages is not done at
  import time; and the real Android start of run_electrum main() calls set_language before anything imported them
  (it runs code in a fresh interpreter, it is not a linter).

Linters (they read product sources as text): TestLinters (C10).
Expected values are literals of the plan (an interval of 120 minutes, 720 for the channel check, unmetered only, not
only while charging), never read from the code under test.
"""
import asyncio
import os
import subprocess
import sys
import time
from unittest import mock

from electrum import channel_watch, gossip_catch_up, util
from electrum.channel_watch import ChannelWatchManager, ChannelWatchStore, store_path
from electrum.gossip_catch_up import BackgroundCatchUpManager
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase
from .test_android_start_gossip import RUN_ELECTRUM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TERMS_KEY = 'platurum_terms_of_use_accepted'


class RecordingJobService:
    """A recording stand-in for both java job services (GossipSyncJobService, ChannelWatchJobService)."""

    def __init__(self):
        self.calls = []

    def schedule(self, context, *args):
        self.calls.append(('schedule',) + args)
        return True

    def cancel(self, context):
        self.calls.append(('cancel',))

    def onAppStarted(self, context):
        self.calls.append(('onAppStarted',))

    def isIgnoringBatteryOptimizations(self, context):
        return True


def write_wallet_file(config, name='default_wallet'):
    os.makedirs(os.path.join(config.path, 'wallets'), exist_ok=True)
    with open(os.path.join(config.path, 'wallets', name), 'wb') as f:
        f.write(b'a wallet')


# the names a wallet has on the phone: the one the wizard suggests (qedaemon.py suggestWalletName), and one a person
# types instead (the wizard takes any name but one with a slash or a backslash, or one starting with '..':
# qedaemon.py isValidWalletName)
PHONE_WALLET_NAMES = ('wallet_1', 'Мой кошелёк')


def no_wallet(config, how):
    """the three shapes of «no wallet»: no folder; the empty folder the app makes when it lists its wallets; a folder
    with only a subfolder"""
    if how == 'no folder':
        return
    os.makedirs(os.path.join(config.path, 'wallets'))
    if how == 'only a subfolder':
        os.makedirs(os.path.join(config.path, 'wallets', 'old'))


NO_WALLET_SHAPES = ('no folder', 'an empty folder', 'only a subfolder')


class _Base(ElectrumTestCase):

    def new_config(self, **options):
        return SimpleConfig(dict(options, electrum_path=self.electrum_path))


class TestGossipSchedule(_Base):

    def gossip_calls(self, config):
        job = RecordingJobService()
        BackgroundCatchUpManager(config, job_service=job, context='context').update_schedule()
        return job.calls

    def test_fresh_install_cancels(self):  # C1
        self.assertEqual([('cancel',)], self.gossip_calls(self.new_config()))

    def test_accepted_without_a_wallet_cancels(self):  # C2, check E3
        base = self.electrum_path
        for how in NO_WALLET_SHAPES:
            with self.subTest(how=how):
                self.electrum_path = os.path.join(base, how.replace(' ', '_'))
                config = self.new_config()
                config.TERMS_OF_USE_ACCEPTED = 1
                no_wallet(config, how)
                self.assertEqual([('cancel',)], self.gossip_calls(config))

    def test_a_wallet_without_acceptance_cancels(self):  # C3
        config = self.new_config()
        write_wallet_file(config)
        self.assertEqual([('cancel',)], self.gossip_calls(config))

    def test_an_older_version_of_the_terms_cancels(self):  # C4
        config = self.new_config()
        config.TERMS_OF_USE_ACCEPTED = 1
        write_wallet_file(config)
        with mock.patch('electrum.gui.messages.TERMS_OF_USE_LATEST_VERSION', 2):
            self.assertEqual([('cancel',)], self.gossip_calls(config))

    def test_accepted_with_a_wallet_schedules_by_the_settings(self):  # C5
        config = self.new_config()
        config.TERMS_OF_USE_ACCEPTED = 1
        write_wallet_file(config)
        self.assertEqual([('schedule', 120, True, False)], self.gossip_calls(config))
        config.LIGHTNING_GOSSIP_BACKGROUND_SYNC = False   # the setting off still cancels
        self.assertEqual([('cancel',)], self.gossip_calls(config))

    def test_a_wallet_named_as_on_the_phone_schedules(self):  # review B F1: D1 counts any file, not one name
        base = self.electrum_path
        for i, name in enumerate(PHONE_WALLET_NAMES):
            with self.subTest(name=name):
                self.electrum_path = os.path.join(base, f'phone_{i}')   # each name alone in its own data dir
                config = self.new_config()
                config.TERMS_OF_USE_ACCEPTED = 1
                write_wallet_file(config, name)
                self.assertEqual([('schedule', 120, True, False)], self.gossip_calls(config))

    def test_a_key_that_cannot_be_read_cancels(self):  # check finding 6: the rule fails closed
        config = self.new_config(**{TERMS_KEY: 'x'})
        write_wallet_file(config)
        with self.assertRaises(ValueError):
            config.TERMS_OF_USE_ACCEPTED   # the state is produced: the key itself cannot be read
        self.assertEqual([('cancel',)], self.gossip_calls(config))


class TestGossipRun(_Base):
    """C6: the background process makes no network and writes no history when the rule says no"""

    def setUp(self):
        super().setUp()
        self.created = []

        def network(config):
            self.created.append(config)
            raise RuntimeError("the network got created")
        patcher = mock.patch('electrum.network.Network', side_effect=network)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_and_tell(self, config):
        """the result, how many networks THIS run created (subtests share the list), its history"""
        before = len(self.created)
        result = gossip_catch_up.run(config, timeout=1)
        return result, len(self.created) - before, gossip_catch_up.read_history(config)

    def test_refusals(self):
        cases = [('fresh install', {}, None, False)]
        cases += [(f'accepted, no wallet: {how}', {}, how, True) for how in NO_WALLET_SHAPES]
        cases += [('damaged key', {TERMS_KEY: 'x'}, 'wallet', False)]
        base = self.electrum_path
        for name, options, wallet, accept in cases:
            with self.subTest(case=name):
                self.electrum_path = os.path.join(base, name.replace(' ', '_').replace(':', '').replace(',', ''))
                config = self.new_config(**options)
                if accept:
                    config.TERMS_OF_USE_ACCEPTED = 1
                if wallet == 'wallet':
                    write_wallet_file(config)
                elif wallet is not None:
                    no_wallet(config, wallet)
                self.assertEqual((False, 0, []), self.run_and_tell(config))

    def test_an_older_version_of_the_terms_refuses(self):
        config = self.new_config()
        config.TERMS_OF_USE_ACCEPTED = 1
        write_wallet_file(config)
        with mock.patch('electrum.gui.messages.TERMS_OF_USE_LATEST_VERSION', 2):
            self.assertEqual((False, 0, []), self.run_and_tell(config))

    def test_control_accepted_with_a_wallet_creates_the_network(self):
        config = self.new_config()
        config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        config.TERMS_OF_USE_ACCEPTED = 1
        write_wallet_file(config)
        result, created, history = self.run_and_tell(config)
        self.assertEqual((False, 1), (result, created))
        entry, = history
        self.assertEqual("RuntimeError('the network got created')", entry['error'])

    def test_no_network_before_the_server_is_chosen(self):  # BR-694, G1
        """terms accepted, a wallet, and the app never came past the question of the server and the proxy"""
        base = self.electrum_path
        for answer, expected in ((None, 0), (True, 1), (False, 1)):
            with self.subTest(answer=answer):
                self.electrum_path = os.path.join(base, f'answer_{answer}')
                config = self.new_config()
                config.TERMS_OF_USE_ACCEPTED = 1
                write_wallet_file(config)
                if answer is not None:
                    config.NETWORK_AUTO_CONNECT = answer
                result, created, history = self.run_and_tell(config)
                self.assertEqual((False, expected, expected), (result, created, len(history)))

    def test_a_wallet_named_as_on_the_phone_creates_the_network(self):  # review B F1
        base = self.electrum_path
        for i, name in enumerate(PHONE_WALLET_NAMES):
            with self.subTest(name=name):
                self.electrum_path = os.path.join(base, f'phone_{i}')   # each name alone in its own data dir
                config = self.new_config()
                config.TERMS_OF_USE_ACCEPTED = 1
                config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
                write_wallet_file(config, name)
                result, created, history = self.run_and_tell(config)
                self.assertEqual((False, 1, ["RuntimeError('the network got created')"]),
                                 (result, created, [entry.get('error') for entry in history]))


class _WithStore(_Base):

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def make_store_with_a_channel(self, config):
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        finally:
            store.stop()
            await store.stopped_event.wait()


class TestChannelSchedule(_WithStore):

    def channel_calls(self, config):
        job = RecordingJobService()
        manager = ChannelWatchManager(config, job_service=job, context='context')
        try:
            manager.update_schedule()
        finally:
            manager.unregister_callbacks()
        return job.calls

    async def test_never_accepted_cancels_although_a_channel_is_stored(self):  # C7
        config = self.new_config()
        await self.make_store_with_a_channel(config)
        self.assertEqual([('cancel',)], self.channel_calls(config))

    async def test_an_older_version_of_the_terms_keeps_the_check(self):  # C7, D6
        config = self.new_config()
        config.TERMS_OF_USE_ACCEPTED = 1
        await self.make_store_with_a_channel(config)
        with mock.patch('electrum.gui.messages.TERMS_OF_USE_LATEST_VERSION', 2):
            self.assertEqual([('schedule', 720)], self.channel_calls(config))

    async def test_never_accepted_does_not_read_the_store(self):  # C9
        config = self.new_config()
        await self.make_store_with_a_channel(config)
        with mock.patch.object(channel_watch, 'count_watched_channels', side_effect=AssertionError("the store got read")):
            self.assertEqual([('cancel',)], self.channel_calls(config))

    async def test_a_key_that_cannot_be_read_cancels(self):  # check finding 6
        config = self.new_config(**{TERMS_KEY: 'x'})
        await self.make_store_with_a_channel(config)
        self.assertEqual([('cancel',)], self.channel_calls(config))


    async def test_settings_that_were_reset_keep_the_check(self):  # BR-694, check V1: money in channels
        """the config file was damaged and set aside, the terms are not accepted again yet, a channel is stored: the
        job stays as the OS has it. Without the damaged copy (a fresh install) it is cancelled."""
        config = self.new_config()
        await self.make_store_with_a_channel(config)
        self.assertEqual([('cancel',)], self.channel_calls(config))
        copy = os.path.join(config.path, 'config.damaged.1')
        with open(copy, 'w'):
            pass
        self.assertEqual([], self.channel_calls(config))
        config.TERMS_OF_USE_ACCEPTED = 1
        self.assertEqual([('schedule', 720)], self.channel_calls(config))


class TestChannelRun(_WithStore):
    """BR-694, G1: channel_watch.run, the background process, over a stored channel"""

    async def test_no_network_before_the_server_is_chosen(self):
        base = self.electrum_path
        for answer, expected in ((None, 0), (True, 1), (False, 1)):
            with self.subTest(answer=answer):
                self.electrum_path = os.path.join(base, f'answer_{answer}')
                config = self.new_config()
                config.TERMS_OF_USE_ACCEPTED = 1
                if answer is not None:
                    config.NETWORK_AUTO_CONNECT = answer
                await self.make_store_with_a_channel(config)
                with open(os.path.join(config.path, 'channel_watch_last_open'), 'w') as f:
                    f.write(str(int(time.time()) - 8 * 24 * 60 * 60))   # the reminder is due
                reminded = mock.Mock(return_value=True)
                with mock.patch('electrum.network.Network', side_effect=RuntimeError("the network got created")) as network, \
                        mock.patch.object(channel_watch, 'post_reminder_notification', reminded):
                    entry = await asyncio.to_thread(channel_watch.run, config, timeout=5)
                marker = os.path.join(config.path, 'channel_watch_retry')
                self.assertEqual((expected, 1), (network.call_count, reminded.call_count))
                # with no check, nothing asks java for a retry (every 15 minutes and more) and no check is recorded
                self.assertEqual((bool(expected),) * 3,
                                 (bool(entry), os.path.exists(marker), bool(channel_watch.read_history(config))))


class _Stopped(Exception):
    pass


class TestAppStart(_WithStore):

    async def test_fresh_install_schedules_nothing_at_the_android_start(self):  # C8, check finding 5
        config = self.new_config()
        await self.make_store_with_a_channel(config)
        gossip_job, channel_job = RecordingJobService(), RecordingJobService()
        gossip = BackgroundCatchUpManager(config, job_service=gossip_job, context='context')
        gossip.LOCK_TIMEOUT = 0.3
        channels = ChannelWatchManager(config, job_service=channel_job, context='context')
        channels.LOCK_TIMEOUT = 0.3
        self.addCleanup(channels.unregister_callbacks)
        self.addCleanup(gossip.lock.release)
        self.addCleanup(channels.lock.release)
        with mock.patch.object(RUN_ELECTRUM, 'is_android', True), \
                mock.patch.object(RUN_ELECTRUM, 'configure_logging'), \
                mock.patch.object(BackgroundCatchUpManager, 'for_android_app', return_value=gossip), \
                mock.patch.object(ChannelWatchManager, 'for_android_app', return_value=channels), \
                mock.patch.object(RUN_ELECTRUM.daemon, 'get_file_descriptor', side_effect=_Stopped):
            with self.assertRaises(_Stopped):
                RUN_ELECTRUM.handle_cmd(cmdname='gui', config=config, config_options={})
        self.assertEqual([('onAppStarted',), ('cancel',)], gossip_job.calls)
        self.assertEqual([('onAppStarted',), ('cancel',)], channel_job.calls)


# for TestMessagesNotImportedEarly: run as `python3 -c` with the tree's root and the data dir as arguments; prints what
# set_language saw (an empty list: main() never came to it)
ANDROID_START_UP_TO_THE_LANGUAGE = r'''
import importlib.machinery, importlib.util, os, sys
from unittest import mock
root, datadir = sys.argv[1], sys.argv[2]
loader = importlib.machinery.SourceFileLoader('platurum_run_electrum_under_test', os.path.join(root, 'run_electrum'))
spec = importlib.util.spec_from_loader(loader.name, loader)
module = importlib.util.module_from_spec(spec)
loader.exec_module(module)
from electrum.gossip_catch_up import BackgroundCatchUpManager
seen = []

class Stopped(Exception):
    pass

def set_language(lang):
    seen.append('electrum.gui.messages' in sys.modules)
    raise Stopped()

def gossip_manager(config):
    return BackgroundCatchUpManager(config, job_service=mock.Mock(), context=None)

os.environ['ELECTRUMDIR'] = datadir
os.environ.pop('PYTHON_SERVICE_ARGUMENT', None)
try:
    with mock.patch.object(sys, 'argv', ['run_electrum']), \
            mock.patch('electrum.util.setup_thread_excepthook'), \
            mock.patch('electrum.platform.is_android', return_value=True), \
            mock.patch('electrum.util.is_android_debug_apk', return_value=False), \
            mock.patch('electrum.util.get_android_package_name', return_value='app.platurum.test.electrum'), \
            mock.patch.object(BackgroundCatchUpManager, 'for_android_app', side_effect=gossip_manager), \
            mock.patch.object(module, 'set_language', side_effect=set_language):
        module.main()
except Stopped:
    pass
finally:
    print(seen)
'''


class TestMessagesNotImportedEarly(ElectrumTestCase):

    def test_the_rule_module_does_not_import_the_messages(self):  # C11, check finding 4
        code = ("import sys\n"
                "from electrum.logging import get_logger, configure_logging\n"
                "from electrum import util, SimpleConfig, gossip_catch_up, channel_watch, daemon, constants, platform\n"
                "from electrum.payment_identifier import PaymentIdentifier\n"
                "from electrum.wallet_db import WalletDB\n"
                "from electrum.wallet import Wallet\n"
                "from electrum.storage import WalletStorage\n"
                "from electrum.plugin import Plugins\n"
                "from electrum.commands import get_parser\n"
                "from electrum.i18n import set_language\n"
                "print('electrum.gui.messages' in sys.modules)\n")
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, PYTHONPATH=ROOT))
        self.assertEqual('False', out.stdout.strip().splitlines()[-1], out.stderr[-2000:])

    def test_the_android_start_sets_the_language_before_the_messages_are_imported(self):  # review A N1 = review B F2
        """It runs code, it is not a linter. The rule is the first importer of electrum.gui.messages in the app, and
        messages.py translates its texts when it is imported: a call of the rule (or of the gossip manager's start)
        moved above set_language in main() would leave every messages.MSG_* in English for the session.
        The real run_electrum main() of the Android app runs in a fresh interpreter (this one imported the messages
        long ago) over the cell's data dir, with the stand-ins of test_android_start_gossip.TestAndroidStart for what
        needs a phone, and one more: the gossip manager's for_android_app (jnius) gives a manager over a stand-in job
        service, so that a start moved above set_language reaches the rule here as it would on the phone.
        set_language records whether the messages are imported at that moment, and stops main().
        Measured: only what main() does before set_language; what the GUI imports after it is not measured here."""
        out = subprocess.run([sys.executable, '-c', ANDROID_START_UP_TO_THE_LANGUAGE, ROOT, self.electrum_path],
                             cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, PYTHONPATH=ROOT))
        self.assertEqual('[False]', (out.stdout.strip().splitlines() or [''])[-1], out.stderr[-3000:])


class TestLinters(ElectrumTestCase):

    def test_a_job_of_an_older_build_cancels_itself_before_python(self):  # C10
        """linter (text guard): the java code does not run under pytest. A gossip job scheduled by an older build (one
        without the rule) cancels itself at its first run after an update, before it starts the background process"""
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'gossip',
                            'GossipSyncJobService.java')
        with open(path, encoding='utf-8') as f:
            source = f.read()
        body = source[source.index('public boolean onStartJob(JobParameters params) {'):]
        body = body[:body.index('public boolean onStopJob(')]
        check = body.index('params.getExtras().getLong(EXTRA_APK_UPDATE_TIME, -1) != getApkUpdateTime(this)')
        cancel = body.index('cancel(this);', check)
        refuse = body.index('return false;', cancel)
        self.assertLess(refuse, body.index('bindService('))
