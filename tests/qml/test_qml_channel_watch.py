"""Platurum (BR-135, track channel-watch, plan v2 edit E8): a wallet whose channels still have penalties in the store
of the background check cannot be deleted in the app, so the store never keeps the penalties of a deleted wallet that
was not REDEEMED first — and a REDEEMED channel has none (tests/test_channel_watch.py,
test_rows_stay_while_closing_and_go_when_redeemed).

Behaviour: QEDaemon.checkThenDeleteWallet, the app's only way to delete a wallet, on a stand-in for itself and for the
QEWallet, with the real channel of a test pair whose penalties are in a real store.

TestTheTermsAccepted (BR-712, track log-and-watch): the job of the check comes back in the same session when the person
accepts the terms of use after a reset of the settings: QENetwork._init_channel_watch's wiring, with the real QEConfig, its
signal, the real manager, config and store of channels, on a stand-in of the java class (JobScheduler below).
"""
import os
from types import SimpleNamespace
from unittest import mock

from electrum import channel_watch, util
from electrum.channel_watch import ChannelWatchManager, ChannelWatchStore, store_path
from electrum.gui.qml import qenetwork
from electrum.gui.qml.qeconfig import QEConfig
from electrum.gui.qml.qedaemon import QEDaemon
from electrum.lnchannel import ChannelState
from electrum.simple_config import SimpleConfig

from .. import ElectrumTestCase
from ..test_channel_watch import _ChannelsBase
from ..test_lnchannel import build_breachable_history


class TestDeletingAWalletWithPenalties(_ChannelsBase):

    async def test_refused_while_a_channel_is_not_redeemed(self):
        build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        self.assertEqual(await self.store.count_penalties(), 4)
        errors, deleted = [], []
        qedaemon = SimpleNamespace(
            walletDeleteError=SimpleNamespace(emit=lambda code, message: errors.append(code)),
            delete_wallet=lambda wallet: deleted.append(wallet))
        qewallet = SimpleNamespace(wallet=self.alice_lnwallet.wallet)
        for state in (ChannelState.OPEN, ChannelState.CLOSED):
            self.alice._state = state
            QEDaemon.checkThenDeleteWallet(qedaemon, qewallet)
        self.assertEqual(errors, ['unclosed_channels', 'unclosed_channels'])
        self.assertEqual(deleted, [])
        self.assertEqual(await self.store.count_penalties(), 4)


class JobScheduler:
    """org.electrum.watch.ChannelWatchJobService over the OS's scheduler: a job pending with the same interval is left alone
    (schedule() returns before scheduler.schedule: the linter tests/test_channel_watch.py test_the_contract reads that)"""

    def __init__(self, pending=None):
        self.pending = pending   # (interval in minutes, when its period started) or None
        self.now = 0
        self.calls = []

    def schedule(self, context, interval_minutes):
        self.calls.append('schedule')
        if self.pending is None or self.pending[0] != interval_minutes:
            self.pending = (interval_minutes, self.now)
        return True

    def cancel(self, context):
        self.calls.append('cancel')
        self.pending = None

    def onAppStarted(self, context):
        pass


class TestTheTermsAccepted(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, QEConfig, 'instance', QEConfig.instance)
        QEConfig.instance = None

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def app_starts(self, scheduler, *, damaged=False, accepted=0, channels=True):
        """the start of the app up to its window: the manager's own start (run_electrum), then QENetwork's wiring"""
        if damaged:
            with open(os.path.join(self.electrum_path, 'config.damaged.1'), 'wb') as f:
                f.write(b'')   # what the start leaves of a damaged config (tests/test_config_damaged.py)
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        if accepted:
            self.config.TERMS_OF_USE_ACCEPTED = accepted
        self.assertEqual(damaged, self.config.were_settings_reset())
        if channels:
            store = ChannelWatchStore(util.get_asyncio_loop(), store_path(self.config))
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
            store.stop()
            await store.stopped_event.wait()
        manager = ChannelWatchManager(self.config, job_service=scheduler, context='context')
        self.addCleanup(manager.unregister_callbacks)
        manager.on_app_start()
        self.addCleanup(manager.lock.release)
        self.qeconfig = QEConfig(self.config)
        net = SimpleNamespace(network=SimpleNamespace(config=self.config, asyncio_loop=None), _logger=mock.Mock())
        with mock.patch.object(ChannelWatchManager, 'for_android_app', return_value=manager), \
                mock.patch('electrum.gui.qml.qeapp.follow_application_state'), \
                mock.patch.object(channel_watch.ChannelWatchManager, 'poll_loop', lambda self, network: None), \
                mock.patch.object(qenetwork.asyncio, 'run_coroutine_threadsafe'):
            qenetwork.QENetwork._init_channel_watch(net)
        self.assertIs(manager, net._channel_watch)
        scheduler.now = 5   # the person reads the terms

    async def test_the_job_is_back_after_a_reset_and_a_force_stop(self):
        scheduler = JobScheduler()   # "Force stop" dropped the job
        await self.app_starts(scheduler, damaged=True)
        self.assertEqual((None, []), (scheduler.pending, scheduler.calls))
        self.qeconfig.termsOfUseAccepted = True
        self.assertEqual((720, 5), scheduler.pending)

    async def test_a_job_that_survived_the_reset_keeps_its_period(self):
        scheduler = JobScheduler(pending=(720, -300))
        await self.app_starts(scheduler, damaged=True)
        self.qeconfig.termsOfUseAccepted = True
        self.assertEqual(((720, -300), ['schedule']), (scheduler.pending, scheduler.calls))

    async def test_a_newer_version_of_the_terms_leaves_the_job_alone(self):
        scheduler = JobScheduler(pending=(720, -300))
        with mock.patch('electrum.gui.messages.TERMS_OF_USE_LATEST_VERSION', 2):
            await self.app_starts(scheduler, accepted=1)
            self.assertIs(False, self.qeconfig.termsOfUseAccepted)
            self.qeconfig.termsOfUseAccepted = True
            self.assertEqual(2, self.config.TERMS_OF_USE_ACCEPTED)
        self.assertEqual((720, -300), scheduler.pending)
        self.assertEqual(['schedule', 'schedule'], scheduler.calls)   # the start's and the acceptance's: never a cancel

    async def test_no_channels_no_job(self):
        for damaged in (False, True):
            with self.subTest(damaged=damaged):
                QEConfig.instance = None
                scheduler = JobScheduler()
                await self.app_starts(scheduler, damaged=damaged, channels=False)
                self.qeconfig.termsOfUseAccepted = True
                self.assertIsNone(scheduler.pending)
                self.assertNotIn('schedule', scheduler.calls)
                self.config.TERMS_OF_USE_ACCEPTED = 0
