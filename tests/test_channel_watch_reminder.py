"""Platurum (BR-391, track watch-reminder plan v2 + edits N1-N5 of its check): a reminder to open the app, every 7 days
without the person having it in front, while channels are watched - so that Android does not pause the app, which
stops the check of the channels (electrum/channel_watch.py: reminder_decision, maybe_remind, note_in_front).

- TestTheRule (M1): reminder_decision over the days of the brief and the clock cases of the plan (E5, N1); then the
  N1 row through the files, two checks.
- TestTheReminderOfTheChecks (M2-M6, M8-M10): the real run() of the background process and the app's run_job_in_app,
  with stand-ins for the java class and, where a server would be needed, for the check.
- TestNoServerChosen (BR-694, review A2 of track save-edges): the real run() before the server question is answered, so
  without a check: the same reminder at once, at most once a day, none without channels; the weekly rule is as it was.
- TestNoServerChosenInTheApp (BR-701, track log-and-watch): the same while the app's process is alive (run_job_in_app):
  nothing is waited for, no retry; the reminder a day after the last use at the earliest, at most one a day.
- TestTheUseOfTheApp (M7): qenetwork._note_channel_watch_state over every state of the application (N4).
- TestTheCard (K1, BR-539): the state of the card of the Channels tab (ask / still / done / hidden, its dot) and of the
  Settings row, through the real properties and slots of QENetwork over the real manager, config and store of channels;
  «Open settings» itself changes nothing, a screen that did not open is no way back, «Done» needs a channel and the
  switch off.
- TestReminderLinters (L2, L3/M11) - linters (§C rule 3: they read product files as text).

Expected values are literals: days written by hand (DAY = 86400 s), the file names of the plan, the English text of
the reminder as the plan wrote it, the id 10 of the reminder and 3 of the breach, the English name of the reminder's
own channel (fix round 1 item 3).
"""
import asyncio
import json
import os
import re
import sqlite3
from types import SimpleNamespace
from unittest import mock

from electrum import channel_watch, util
from electrum.channel_watch import ChannelWatchManager, ChannelWatchStore, store_path
from electrum.simple_config import SimpleConfig
from electrum.wizard import ServerConnectWizard

from . import ElectrumTestCase
from .test_channel_watch import FakeNetwork, _ChannelsBase, scripthash_of
from .test_lnchannel import build_breachable_history

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'watch',
                    'ChannelWatchJobService.java')
DAY = 86400
T0 = 1_800_000_000  # an invented moment: day 0
TEXT = ("Open Platurum from time to time: Android may pause apps that are not opened for a long time, and then "
        "Platurum cannot protect your channels while it is closed.")
CHANNEL_NAME = "Reminders to open Platurum"
GOOD = {'channels': 1, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0}


class JobServiceStandIn:
    """org.electrum.watch.ChannelWatchJobService as python sees it: records the posts and the finish, the job's end."""

    def __init__(self, answer=True, paused=True):
        self.posts = []
        self.finished = []
        self.answer = answer
        self.paused = paused
        self.running = False

    def postReminderNotification(self, context, channel_name, title, text):
        self.posts.append((context, channel_name, title, text))
        return self.answer

    def schedule(self, context, interval_minutes):
        return True

    def cancel(self, context):
        pass

    def onAppStarted(self, context):
        pass

    def isJobRunningInApp(self):
        return self.running

    def finishJobInApp(self, *args):
        self.finished.append(args)
        self.running = False

    def isPausedIfUnused(self, context):
        return self.paused

    def openUnusedAppSettings(self, context):
        self.posts.append(('open', context))
        return getattr(self, 'opens', True)  # whether the OS showed the screen

    def unusedAppSwitchKind(self):
        return getattr(self, 'kind', 'pause')


class TestTheRule(ElectrumTestCase):
    """M1"""

    def decide(self, now, *, last_open=None, first_seen=None, reminded=None, channels=1):
        return channel_watch.reminder_decision(
            now=now, num_channels=channels, last_open=last_open, first_seen=first_seen, reminded=reminded)

    def test_the_days_of_the_brief(self):
        # opened on day 0: none on day 6, one on day 7 (then recorded), none on day 8, the second on day 14
        self.assertEqual(self.decide(T0 + 6 * DAY, last_open=T0), (False, None))
        self.assertEqual(self.decide(T0 + 7 * DAY, last_open=T0), (True, None))
        self.assertEqual(self.decide(T0 + 8 * DAY, last_open=T0, reminded=T0 + 7 * DAY), (False, None))
        self.assertEqual(self.decide(T0 + 14 * DAY, last_open=T0, reminded=T0 + 7 * DAY), (True, None))
        # a late check: the first reminder on day 8.5 - the second still on day 14 (counted from the opening)
        self.assertEqual(self.decide(T0 + 14 * DAY, last_open=T0, reminded=T0 + 8 * DAY + DAY // 2), (True, None))
        # opened on day 9 after the reminder of day 7: none on day 15, one on day 16
        self.assertEqual(self.decide(T0 + 15 * DAY, last_open=T0 + 9 * DAY, reminded=T0 + 7 * DAY), (False, None))
        self.assertEqual(self.decide(T0 + 16 * DAY, last_open=T0 + 9 * DAY, reminded=T0 + 7 * DAY), (True, None))

    def test_no_channels_no_reminder(self):
        for channels in (0, None):
            with self.subTest(channels=channels):
                self.assertEqual(self.decide(T0 + 30 * DAY, last_open=T0, channels=channels), (False, None))

    def test_without_a_use_the_count_starts_at_the_first_check(self):
        self.assertEqual(self.decide(T0), (False, T0))
        self.assertEqual(self.decide(T0 + 6 * DAY, first_seen=T0), (False, None))
        self.assertEqual(self.decide(T0 + 7 * DAY, first_seen=T0), (True, None))

    def test_a_time_later_than_the_clock_is_not_trusted(self):  # E5, N1
        # a reminder recorded in the future is as none
        self.assertEqual(self.decide(T0 + 7 * DAY, last_open=T0, reminded=T0 + 100 * DAY), (True, None))
        # a use recorded in the future is ignored: the count starts now, once
        self.assertEqual(self.decide(T0, last_open=T0 + 365 * DAY), (False, T0))
        # ... and a first_seen kept from before (not later than now) is kept
        self.assertEqual(self.decide(T0 + 3 * DAY, last_open=T0 + 365 * DAY, first_seen=T0), (False, None))
        self.assertEqual(self.decide(T0 + 7 * DAY, last_open=T0 + 365 * DAY, first_seen=T0), (True, None))
        # a first_seen in the future is written again as now
        self.assertEqual(self.decide(T0, first_seen=T0 + 365 * DAY), (False, T0))


class _Files(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        self.config.TERMS_OF_USE_ACCEPTED = 1
        self.last_open = os.path.join(self.electrum_path, 'channel_watch_last_open')
        self.reminder = os.path.join(self.electrum_path, 'channel_watch_reminder')
        channel_watch._java.clear()

    def tearDown(self):
        channel_watch._java.clear()
        super().tearDown()

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def make_store_with_a_channel(self):
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(self.config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        finally:
            store.stop()
            await store.stopped_event.wait()

    def opened(self, when):
        with open(self.last_open, 'w') as f:
            f.write(str(int(when)))

    def state(self):
        with open(self.reminder, encoding='utf-8') as f:
            return json.load(f)


class TestTheReminderOfTheChecks(_Files):

    async def test_the_two_checks_of_a_use_recorded_in_the_future(self):  # M1, the N1 row through the files
        await self.make_store_with_a_channel()
        posted = []
        self.opened(T0 + 365 * DAY)
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0, post=lambda: posted.append(1) or True))
        self.assertEqual(self.state(), {'first_seen': T0})
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0 + DAY, post=lambda: posted.append(1) or True))
        self.assertEqual(self.state(), {'first_seen': T0})  # written once
        self.assertTrue(channel_watch.maybe_remind(self.config, now=T0 + 7 * DAY,
                                                   post=lambda: posted.append(1) or True))
        self.assertEqual(posted, [1])
        self.assertEqual(self.state(), {'first_seen': T0, 'reminded': T0 + 7 * DAY})

    async def test_a_refused_post_is_not_recorded(self):  # M4
        await self.make_store_with_a_channel()
        self.opened(T0)
        answers = [False, True]
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0 + 7 * DAY, post=lambda: answers.pop(0)))
        self.assertFalse(os.path.exists(self.reminder))
        self.assertTrue(channel_watch.maybe_remind(self.config, now=T0 + 7 * DAY + 3600, post=lambda: answers.pop(0)))
        self.assertEqual(self.state(), {'reminded': T0 + 7 * DAY + 3600})
        self.assertEqual(answers, [])

    async def test_without_a_use_the_first_check_starts_the_count(self):  # M5
        await self.make_store_with_a_channel()
        posts = []
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0, post=lambda: posts.append(1) or True))
        self.assertEqual(self.state(), {'first_seen': T0})
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0 + 6 * DAY, post=lambda: posts.append(1) or True))
        self.assertTrue(channel_watch.maybe_remind(self.config, now=T0 + 7 * DAY, post=lambda: posts.append(1) or True))
        self.assertEqual(posts, [1])

    async def test_no_channels_no_reminder_and_no_file(self):  # M6
        self.opened(T0)
        post = mock.MagicMock(side_effect=AssertionError('posted'))
        # no store
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0 + 30 * DAY, post=post))
        # a store that cannot be read
        with open(store_path(self.config), 'wb') as f:
            f.write(b'not a database' * 100)
        self.assertFalse(channel_watch.maybe_remind(self.config, now=T0 + 30 * DAY, post=post))
        self.assertFalse(os.path.exists(self.reminder))

    async def run_background(self, check_outcome, *, post_raises=False):
        """the real run(): the java classes looked up by a stand-in of preload_java_classes (which run() calls on
        Android), the check stood in"""
        import electrum.network
        job = JobServiceStandIn()
        order = []

        def preload():
            order.append('preload')
            channel_watch._java['job_service'] = job
            channel_watch._java['service'] = 'the service'

        if post_raises:
            def post(*args):
                raise RuntimeError('the reminder broke')
            job.postReminderNotification = post

        async def stand_in(network, store, *, timeout):
            try:
                order.append('check')
                if isinstance(check_outcome, BaseException):
                    raise check_outcome
                return dict(check_outcome)
            finally:
                store.stop()
                await store.stopped_event.wait()
        try:
            with mock.patch.dict(os.environ, {'ANDROID_DATA': '/data'}), \
                    mock.patch.object(channel_watch, '_set_language', lambda config: None), \
                    mock.patch.object(channel_watch, 'preload_java_classes', preload), \
                    mock.patch.object(channel_watch, '_check_in_background', stand_in):
                entry = await asyncio.to_thread(channel_watch.run, self.config, timeout=30)
        finally:
            electrum.network._INSTANCE = None
        return entry, job, order

    async def test_the_background_check_reminds_even_when_it_fails(self):  # M2, M8
        await self.make_store_with_a_channel()
        self.opened(T0)
        with mock.patch.object(channel_watch.time, 'time', return_value=T0 + 8 * DAY):
            entry, job, order = await self.run_background(RuntimeError('no server could be reached'))
        self.assertEqual(entry['error'], "RuntimeError('no server could be reached')")
        self.assertEqual(order, ['preload', 'check'])
        self.assertEqual(job.posts, [('the service', CHANNEL_NAME, 'Platurum', TEXT)])
        self.assertEqual(self.state(), {'reminded': T0 + 8 * DAY})
        with open(self.last_open) as f:  # M8: the background never writes the use
            self.assertEqual(f.read(), str(T0))
        # the next check of the same week: none
        with mock.patch.object(channel_watch.time, 'time', return_value=T0 + 8 * DAY + 12 * 3600):
            entry, job, order = await self.run_background(GOOD)
        self.assertEqual(job.posts, [])

    async def test_the_reminder_is_posted_before_the_network(self):  # RB1 (plan v2 D4; review A F4 = review B F1)
        """the real run(): the post comes before the first step of the network (make_network_config), so that a check
        the OS cuts or that hangs does not take the reminder with it"""
        import electrum.network
        await self.make_store_with_a_channel()
        self.opened(T0)
        job = JobServiceStandIn()
        order = []
        posted = job.postReminderNotification

        def post(*args):
            order.append('post')
            return posted(*args)
        job.postReminderNotification = post

        def preload():
            channel_watch._java['job_service'] = job
            channel_watch._java['service'] = 'the service'

        made = channel_watch.make_network_config

        def network_config(config):
            order.append('network')
            return made(config)

        async def stand_in(network, store, *, timeout):
            try:
                order.append('check')
                return dict(GOOD)
            finally:
                store.stop()
                await store.stopped_event.wait()
        try:
            with mock.patch.dict(os.environ, {'ANDROID_DATA': '/data'}), \
                    mock.patch.object(channel_watch, '_set_language', lambda config: None), \
                    mock.patch.object(channel_watch, 'preload_java_classes', preload), \
                    mock.patch.object(channel_watch, 'make_network_config', network_config), \
                    mock.patch.object(channel_watch, '_check_in_background', stand_in), \
                    mock.patch.object(channel_watch.time, 'time', return_value=T0 + 8 * DAY):
                await asyncio.to_thread(channel_watch.run, self.config, timeout=30)
        finally:
            electrum.network._INSTANCE = None
        self.assertEqual(order, ['post', 'network', 'check'])

    async def test_the_background_check_never_writes_the_use(self):  # M8
        await self.make_store_with_a_channel()
        await self.run_background(GOOD)
        self.assertFalse(os.path.exists(self.last_open))

    async def test_the_app_reminds_and_never_writes_the_use(self):  # M3, M8
        await self.make_store_with_a_channel()
        self.opened(T0)
        posts = []
        job = JobServiceStandIn()
        manager = ChannelWatchManager(self.config, job_service=job, context='context',
                                      post_reminder=lambda: posts.append(1) or True)

        async def not_connected(network, **kwargs):
            return False
        with mock.patch.object(channel_watch, 'wait_until_connected', not_connected), \
                mock.patch.object(channel_watch.time, 'time', return_value=T0 + 7 * DAY):
            await manager.run_job_in_app(object())
        self.assertEqual(posts, [1])
        self.assertEqual(self.state(), {'reminded': T0 + 7 * DAY})
        with open(self.last_open) as f:
            self.assertEqual(f.read(), str(T0))

    async def test_a_broken_reminder_in_the_app_leaves_the_check_whole(self):  # M10 (E2)
        await self.make_store_with_a_channel()
        self.opened(T0)
        job = JobServiceStandIn()
        checks = []

        def broken():
            raise RuntimeError('the reminder broke')
        manager = ChannelWatchManager(self.config, job_service=job, context='context', post_reminder=broken)

        async def connected(network, **kwargs):
            return True

        async def no_wait(network, **kwargs):
            return None

        async def stand_in(network, store, **kwargs):
            checks.append(1)
            return dict(GOOD)
        with mock.patch.object(channel_watch, 'check', stand_in), \
                mock.patch.object(channel_watch, 'wait_until_connected', connected), \
                mock.patch.object(channel_watch, 'wait_for_fee_estimates', no_wait), \
                mock.patch.object(channel_watch.time, 'time', return_value=T0 + 7 * DAY):
            entry = await manager.run_job_in_app(object())
        self.assertEqual(checks, [1])
        self.assertNotIn('error', entry)
        self.assertEqual(job.finished, [(False,)])


class TestNoServerChosen(_Files):
    """BR-694, review A2: the config is damaged or was reset, so the background makes no check until the person opens the
    app: the reminder does not wait for its week"""

    run_background = TestTheReminderOfTheChecks.run_background

    def setUp(self):
        super().setUp()
        os.unlink(os.path.join(self.electrum_path, 'config'))
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

    async def posts_at(self, when, *, chosen=False, **kwargs) -> int:
        """one run of the background: how many reminders it posted. Without a chosen server it makes no check"""
        with mock.patch.object(channel_watch.time, 'time', return_value=when):
            entry, job, order = await self.run_background(GOOD, **kwargs)
        self.assertEqual((chosen, ['preload', 'check'] if chosen else ['preload']), (bool(entry), order))
        self.assertEqual([('the service', CHANNEL_NAME, 'Platurum', TEXT)] * len(job.posts), job.posts)
        return len(job.posts)

    async def test_at_once_then_once_a_day(self):
        await self.make_store_with_a_channel()
        self.opened(T0)
        # an hour after the use: at once; 12 and 23 hours later: none; 24 hours later: one; the same again
        found = [(h, await self.posts_at(T0 + h * 3600)) for h in (1, 13, 24, 25, 37, 48, 49)]
        self.assertEqual([(1, 1), (13, 0), (24, 0), (25, 1), (37, 0), (48, 0), (49, 1)], found)
        self.assertEqual({'reminded': T0 + 49 * 3600}, self.state())
        self.assertEqual(1, await self.posts_at(T0 + 2 * 3600))   # a record later than the clock is not trusted

    async def test_none_without_channels(self):
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(self.config))   # it watches nothing
        store.stop()
        await store.stopped_event.wait()
        self.assertEqual(0, channel_watch.count_watched_channels(self.config))
        self.assertTrue(os.path.exists(store_path(self.config)))
        self.opened(T0)
        self.assertEqual([0, 0], [await self.posts_at(T0 + days * DAY) for days in (0, 8)])
        self.assertFalse(os.path.exists(self.reminder))

    async def weeks(self, *runs) -> list:
        """runs over the days, without a chosen server (False) and with one: what each posted"""
        found = []
        for days, chosen in runs:
            self.config = SimpleConfig({'electrum_path': self.electrum_path, **({'auto_connect': True} if chosen else {})})
            found.append((days, chosen, await self.posts_at(T0 + int(days * DAY), chosen=chosen)))
        return found

    async def test_the_weekly_rule_is_as_it_was(self):
        """the runs with a chosen server remind on day 7, 14 and 21 after the use, whatever the runs without one posted in
        between and recorded in the same file"""
        await self.make_store_with_a_channel()
        self.opened(T0)
        expected = [(6.5, False, 1), (7, True, 1), (7.5, True, 0), (8.5, False, 1), (9, True, 0), (13.5, True, 0),
                    (14, True, 1), (15, False, 1), (20.5, True, 0), (21, True, 1)]
        self.assertEqual(expected, await self.weeks(*[(days, chosen) for days, chosen, _posts in expected]))

    async def test_the_weekly_rule_without_a_recorded_use_is_as_it_was(self):
        """... and it counts from the first run then: that moment stays recorded"""
        await self.make_store_with_a_channel()
        expected = [(0, False, 1), (3, False, 1), (6.5, True, 0), (7, True, 1), (8.5, False, 1), (13.5, True, 0),
                    (14, True, 1)]
        self.assertEqual(expected, await self.weeks(*[(days, chosen) for days, chosen, _posts in expected]))
        self.assertEqual({'first_seen': T0, 'reminded': T0 + 14 * DAY}, self.state())

    async def test_a_reminder_that_breaks_is_only_logged(self):
        await self.make_store_with_a_channel()
        self.opened(T0)
        with self.assertLogs('electrum.channel_watch', level='WARNING') as logs:
            self.assertEqual([0], await asyncio.gather(self.posts_at(T0 + DAY, post_raises=True), return_exceptions=True))
        self.assertEqual(["the reminder to open the app failed: RuntimeError('the reminder broke')"],
                         [r.getMessage() for r in logs.records])
        self.assertFalse(os.path.exists(self.reminder))


class TestNoServerChosenInTheApp(_Files):
    """BR-701: the settings were reset, the person left the app at the question about the server and its process is alive:
    the OS brings the job to the app"""

    def setUp(self):
        super().setUp()
        os.unlink(os.path.join(self.electrum_path, 'config'))
        self.config = SimpleConfig({'electrum_path': self.electrum_path})

    async def job_at(self, when, *, post=None) -> tuple:
        """one job in the app at `when`: (reminders posted, what finishJobInApp got, what it waited for or looked at)"""
        posts, waits = [], []
        job = JobServiceStandIn()
        manager = ChannelWatchManager(self.config, job_service=job, context='context',
                                      post_reminder=post or (lambda: posts.append(1) or True))
        manager.get_wallets = lambda: waits.append('wallets') or []

        async def not_connected(network, **kwargs):
            waits.append('server')
            return False
        try:
            with mock.patch.object(channel_watch, 'wait_until_connected', not_connected), \
                    mock.patch.object(channel_watch.time, 'time', return_value=when):
                await manager.run_job_in_app(object())
        finally:
            manager.unregister_callbacks()
        return len(posts), job.finished, waits

    async def hours(self, *hours) -> list:
        """the reminders of the jobs at these hours after the use; none of them waits or asks for a retry"""
        found = []
        for h in hours:
            posted, finished, waits = await self.job_at(T0 + h * 3600)
            self.assertEqual(([(False,)], []), (finished, waits), f'hour {h}')
            found.append((h, posted))
        return found

    async def test_a_day_after_the_use_then_once_a_day(self):
        await self.make_store_with_a_channel()
        self.opened(T0)
        self.assertEqual([(1, 0), (13, 0), (23, 0), (25, 1), (37, 0), (48, 0), (49, 1), (61, 0)],
                         await self.hours(1, 13, 23, 25, 37, 48, 49, 61))
        self.assertEqual({'reminded': T0 + 49 * 3600}, self.state())
        self.assertEqual([], channel_watch.read_history(self.config))   # no check was made: none is recorded

    async def test_exactly_a_day_after_the_use(self):
        await self.make_store_with_a_channel()
        self.opened(T0)
        self.assertEqual((0, 1), ((await self.job_at(T0 + DAY - 1))[0], (await self.job_at(T0 + DAY))[0]))

    async def test_the_app_in_front_again_starts_the_day_again(self):
        await self.make_store_with_a_channel()
        self.opened(T0)
        self.assertEqual([(25, 1)], await self.hours(25))
        self.opened(T0 + 40 * 3600)
        self.assertEqual([(50, 0), (63, 0), (64, 1)], await self.hours(50, 63, 64))

    async def test_the_week_adds_no_second_reminder_to_a_day(self):
        """day 7 is hour 168: the reminder of hour 157 stands for it, the next one comes a day later"""
        await self.make_store_with_a_channel()
        self.opened(T0)
        self.assertEqual([(157, 1), (169, 0), (181, 1)], await self.hours(157, 169, 181))

    async def test_a_use_later_than_the_clock_or_not_recorded(self):
        """such a use tells nothing: the reminder comes, as in the background"""
        await self.make_store_with_a_channel()
        self.assertEqual([(0, 1), (12, 0)], await self.hours(0, 12))
        os.remove(self.reminder)
        self.opened(T0 + 365 * DAY)
        self.assertEqual([(0, 1), (12, 0)], await self.hours(0, 12))

    async def test_none_without_channels(self):
        self.opened(T0)
        self.assertEqual([(25, 0), (200, 0)], await self.hours(25, 200))
        self.assertFalse(os.path.exists(self.reminder))

    async def test_a_reminder_that_breaks_still_ends_the_job(self):
        await self.make_store_with_a_channel()
        self.opened(T0)

        def broken():
            raise RuntimeError('the reminder broke')
        self.assertEqual((0, [(False,)], []), await self.job_at(T0 + 2 * DAY, post=broken))

    async def test_with_a_chosen_server_all_is_as_it_was(self):
        """the contrast: a day without a use is no reason then, the week is; the server and the wallets are waited for, and
        a server that is not reached asks for a retry"""
        self.config.NETWORK_AUTO_CONNECT = False   # chosen: a server of one's own
        await self.make_store_with_a_channel()
        self.opened(T0)
        for days, posts in ((2, 0), (7, 1), (8, 0), (14, 1)):
            with self.subTest(days=days):
                posted, finished, waits = await self.job_at(T0 + days * DAY)
                self.assertEqual((posts, [(True,)], 'server'), (posted, finished, waits[0]))
                self.assertIn('wallets', waits)

    async def test_a_server_chosen_in_the_same_session_brings_the_check_back(self):
        """BR-701: the app has one manager for its whole life, made before the question about the server: the job before
        the answer makes no check, the next one does"""
        self.config.TERMS_OF_USE_ACCEPTED = 1
        await self.make_store_with_a_channel()
        self.opened(T0)
        job, posts, steps = JobServiceStandIn(), [], []
        manager = ChannelWatchManager(self.config, job_service=job, context='context',
                                      post_reminder=lambda: posts.append(1) or True)
        self.addCleanup(manager.unregister_callbacks)

        async def connected(network, **kwargs):
            steps.append('server')
            return True

        async def no_wait(network, **kwargs):
            return None

        async def stand_in(network, store, **kwargs):
            steps.append('check')
            return dict(GOOD)

        async def job_at_hour(hour):
            job.running = True   # the OS brings a job; the app sees it at its next poll
            with mock.patch.object(channel_watch, 'check', stand_in), \
                    mock.patch.object(channel_watch, 'wait_until_connected', connected), \
                    mock.patch.object(channel_watch, 'wait_for_fee_estimates', no_wait), \
                    mock.patch.object(channel_watch.time, 'time', return_value=T0 + hour * 3600):
                manager.poll(object())
                await manager._job_task
                manager.poll(object())   # the job is over
        await job_at_hour(25)
        self.assertEqual(([], [1], [(False,)]), (steps, posts, job.finished))
        self.opened(T0 + 26 * 3600)   # the person is back, and answers: the wizard writes the answer
        ServerConnectWizard(SimpleNamespace(config=self.config, network=None)).do_enable_autoconnect({'autoconnect': True})
        await job_at_hour(37)
        self.assertEqual((['server', 'check'], [1], [(False,), (False,)]), (steps, posts, job.finished))


class TestABrokenReminderInTheBackground(_ChannelsBase):
    """M9 (E2): the real run() on the connected path (TestTheConnectedCheck's shape) with the reminder due and its post
    raising: the penalty is still broadcast, the run has no error, no retry marker is left."""

    async def test_the_penalty_goes_out(self):
        import electrum.network
        seen = build_breachable_history(self.alice, self.bob)
        await self.filler.reconcile()
        config = SimpleConfig({'electrum_path': self.electrum_path})
        config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        import time
        reminded = []
        with open(os.path.join(self.electrum_path, 'channel_watch_last_open'), 'w') as f:
            f.write(str(int(time.time()) - 8 * DAY))  # the reminder is due
        history = [{'tx_hash': self.outpoint.split(':')[0], 'height': 90}, {'tx_hash': seen[0].txid(), 'height': 100}]
        histories = {scripthash_of(self.bob.get_funding_address()): history}
        networks = []

        class ConnectedNetwork(FakeNetwork):
            run_from_another_thread = electrum.network.Network.run_from_another_thread

            def __init__(self, network_config):
                super().__init__(histories, tip=100, estimates={2: 30_000, 25: 30_000})
                networks.append(self)

            def start(self):
                pass

            async def stop(self, *, full_shutdown=False):
                pass

        def broken():
            reminded.append(1)
            raise RuntimeError('the reminder broke')
        try:
            with mock.patch('electrum.network.Network', ConnectedNetwork), \
                    mock.patch.object(channel_watch, 'post_reminder_notification', broken), \
                    mock.patch.object(channel_watch, 'CONNECT_TIMEOUT', 5):
                entry = await asyncio.to_thread(channel_watch.run, config, timeout=30)
        finally:
            electrum.network._INSTANCE = None
        self.assertEqual(reminded, [1])  # the reminder was due and broke
        self.assertNotIn('error', entry)
        self.assertEqual({k: entry[k] for k in ('channels', 'penalties', 'broadcast_calls')},
                         {'channels': 1, 'penalties': 1, 'broadcast_calls': 1})
        self.assertEqual(networks[0].broadcast[0].inputs()[0].prevout.txid.hex(), seen[0].txid())
        self.assertFalse(os.path.exists(os.path.join(self.electrum_path, 'channel_watch_retry')))


class TestTheUseOfTheApp(_Files):
    """M7 (N4): only the window in front is a use."""

    def test_only_active_writes(self):
        from PyQt6.QtCore import Qt
        from electrum.gui.qml.qenetwork import _note_channel_watch_state
        S = Qt.ApplicationState
        for state, written in ((S.ApplicationSuspended, False), (S.ApplicationHidden, False),
                               (S.ApplicationInactive, False), (S.ApplicationActive, True)):
            with self.subTest(state=state.name):
                if os.path.exists(self.last_open):
                    os.remove(self.last_open)
                self.assertEqual(_note_channel_watch_state(self.config, state, now=T0), written)
                self.assertEqual(os.path.exists(self.last_open), written)
        with open(self.last_open) as f:
            self.assertEqual(f.read(), str(T0))

    def test_a_write_that_fails_does_not_raise(self):
        os.makedirs(self.last_open)  # a directory where the file goes
        channel_watch.note_in_front(self.config, now=T0)  # logged, not raised
        self.assertTrue(os.path.isdir(self.last_open))


class TestTheCard(_Files):
    """K1 (BR-539): the card of the Channels tab — the state QENetwork gives it over the real manager and config: it asks
    with channels while Android may pause the app; «still» / «done» only after its own «Open settings»; «Hide» and
    «seen» are written to the config file; the window of 1.1.0 (platurum_unused_app_asked) changes nothing"""

    def net(self, job):
        from electrum.gui.qml.qenetwork import QENetwork
        manager = ChannelWatchManager(self.config, job_service=job, context='context')
        self.emitted = []
        net = SimpleNamespace(_channel_watch=manager, _logger=mock.MagicMock(), _unused_app_card_opened=False,
                              unusedAppRestrictedChanged=SimpleNamespace(emit=lambda: self.emitted.append(1)))
        net._unused_app_card = lambda: QENetwork._unused_app_card(net)
        net.openUnusedAppSettings = lambda: QENetwork.openUnusedAppSettings(net)

        def read():
            return tuple(QENetwork.__dict__[name].fget(net)
                         for name in ('unusedAppRestricted', 'unusedAppCard', 'unusedAppCardDot'))
        return net, read, QENetwork

    def stored(self):
        if not os.path.exists(os.path.join(self.electrum_path, 'config')):
            return None, None
        with open(os.path.join(self.electrum_path, 'config'), encoding='utf-8') as f:
            d = json.load(f)
        return d.get('platurum_unused_app_card_hidden'), d.get('platurum_unused_app_card_seen')

    async def test_the_condition(self):
        for channels, paused, asked, expected in (
                (False, True, False, (False, '', False)),
                (True, False, False, (False, '', False)),
                (True, True, False, (True, 'ask', True)),
                (True, True, True, (True, 'ask', True))):
            with self.subTest(channels=channels, paused=paused, asked=asked):
                if channels and not os.path.exists(store_path(self.config)):
                    await self.make_store_with_a_channel()
                self.config.set_key('platurum_unused_app_asked', asked)
                _net, read, _q = self.net(JobServiceStandIn(paused=paused))
                self.assertEqual(read(), expected)

    async def test_still_done_and_leaving(self):
        await self.make_store_with_a_channel()
        job = JobServiceStandIn(paused=True)
        net, read, q = self.net(job)
        q.openUnusedAppSettingsFromCard(net)
        self.assertEqual(job.posts, [('open', 'context')])
        self.assertEqual(read(), (True, 'still', False))
        job.paused = False
        self.assertEqual(read(), (False, 'done', False))
        q.leaveUnusedAppCard(net)
        self.assertEqual(read(), (False, '', False))
        job.paused = True  # turned on again later: the card asks again
        self.assertEqual(read(), (True, 'ask', True))

    async def test_open_settings_changes_nothing_before_the_way_back(self):
        # brief item 5: the card changes on the way back (the app's refresh), not under the finger
        await self.make_store_with_a_channel()
        job = JobServiceStandIn(paused=True)
        net, read, q = self.net(job)
        q.openUnusedAppSettingsFromCard(net)
        self.assertEqual((job.posts, self.emitted), ([('open', 'context')], []))
        q.refreshUnusedAppRestricted(net)
        self.assertEqual((self.emitted, read()), ([1], (True, 'still', False)))

    async def test_a_screen_that_did_not_open_is_no_way_back(self):
        await self.make_store_with_a_channel()
        for name, opens in (('refused', False), ('raises', None)):
            with self.subTest(name):
                job = JobServiceStandIn(paused=True)
                job.opens = opens
                if opens is None:
                    job.openUnusedAppSettings = mock.Mock(side_effect=RuntimeError('no screen'))
                net, read, q = self.net(job)
                q.openUnusedAppSettingsFromCard(net)
                self.assertEqual(read(), (True, 'ask', True))
                job.paused = False
                self.assertEqual(read(), (False, '', False))

    async def test_done_only_with_channels_and_the_switch_off(self):
        # brief item 5: «Done: Platurum will keep checking your channels» is said of channels and of the switch, both
        # read: neither of a store without a channel, nor of one that cannot be read, whatever the switch
        def no_channel(path):
            conn = sqlite3.connect(path)
            conn.execute('DELETE FROM channels')
            conn.commit()
            conn.close()

        def unreadable(path):
            with open(path, 'wb') as f:
                f.write(b'not a database' * 100)
        for name, spoil, count in (('no channel', no_channel, 0), ('unreadable', unreadable, None)):
            for paused in (True, False):
                with self.subTest(name, paused=paused):
                    if os.path.exists(store_path(self.config)):
                        os.remove(store_path(self.config))
                    await self.make_store_with_a_channel()
                    job = JobServiceStandIn(paused=True)
                    net, read, q = self.net(job)
                    q.openUnusedAppSettingsFromCard(net)
                    self.assertEqual(read(), (True, 'still', False))
                    spoil(store_path(self.config))
                    job.paused = paused
                    self.assertEqual(channel_watch.count_watched_channels(self.config), count)
                    self.assertEqual(read(), (False, '', False))

    async def test_the_settings_row_does_not_make_done(self):
        await self.make_store_with_a_channel()
        job = JobServiceStandIn(paused=True)
        net, read, q = self.net(job)
        q.openUnusedAppSettings(net)  # the Settings row's button
        job.paused = False
        self.assertEqual(read(), (False, '', False))

    async def test_seen_and_hidden_are_written(self):
        await self.make_store_with_a_channel()
        job = JobServiceStandIn(paused=True)
        net, read, q = self.net(job)
        self.assertEqual(self.stored(), (None, None))
        q.markUnusedAppCardSeen(net)
        self.assertEqual(read(), (True, 'ask', False))
        self.assertEqual(self.stored(), (None, True))
        q.hideUnusedAppCard(net)
        self.assertEqual(read(), (True, '', False))  # the Settings row stays
        self.assertEqual(self.stored(), (True, True))
        # a new start over the config file
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        _net, read, _q = self.net(job)
        self.assertEqual(read(), (True, '', False))

    async def test_the_switch_kind_and_the_screen(self):
        await self.make_store_with_a_channel()
        job = JobServiceStandIn(paused=True)
        net, _read, q = self.net(job)
        kind = q.__dict__['unusedAppSwitchKind'].fget
        self.assertEqual(kind(net), 'pause')
        for told in ('samsung', 'manage'):
            job.kind = told
            self.assertEqual(kind(net), told)
        self.assertEqual(kind(SimpleNamespace(_channel_watch=None, _logger=mock.MagicMock())), 'pause')
        self.assertTrue(net._channel_watch.open_unused_app_settings())
        self.assertEqual(job.posts, [('open', 'context')])


class TestReminderLinters(ElectrumTestCase):
    """L2, L3 (M11) - linters (§C rule 3: they read product files as text). The device shows the notification and the
    write of the use (the report's emulator steps)."""

    def read(self, path):
        with open(path, encoding='utf-8') as f:
            return f.read()

    def method(self, text, head):
        start = text.index(head)
        return text[start:text.index('\n    }\n', start)]

    def test_each_notification_has_its_own_id(self):  # L2 (E10)
        java = self.read(JAVA)
        self.assertIn('public static final int NOTIFICATION_ID = 3;', java)
        self.assertIn('public static final int REMINDER_NOTIFICATION_ID = 10;', java)
        penalty_head = '    public static boolean postPenaltyNotification(Context context, String title, String text) {'
        reminder_head = ('    public static boolean postReminderNotification(Context context, String channelName, '
                         'String title, String text) {')
        self.assertIn(penalty_head, java)
        self.assertIn(reminder_head, java)
        penalty = self.method(java, penalty_head)
        reminder = self.method(java, reminder_head)
        self.assertEqual(re.findall(r'nm\.notify\((\w+),', penalty), ['NOTIFICATION_ID'])
        self.assertEqual(re.findall(r'nm\.notify\((\w+),', reminder), ['REMINDER_NOTIFICATION_ID'])
        # the reminder keeps the rules of the app's notifications (BR-146 R2) and opens the app
        for needed in ('nm.areNotificationsEnabled()', 'channel.getImportance() == NotificationManager.IMPORTANCE_NONE',
                       'getLaunchIntentForPackage(packageName)',
                       'setContentIntent(PendingIntent.getActivity(context, 0, launch, PendingIntent.FLAG_IMMUTABLE))'):
            self.assertIn(needed, reminder)
        # fix round 1 item 3 (review A F3): the reminder is on a channel of its own, so that turning it off never turns
        # off the breach's notification: the channel created, the one whose importance the guard reads (BR-146 R2) and
        # the one posted on are, per method, [id, name, read, posted on] - the breach's stays the app's (packageName)
        self.assertIn('private static final String REMINDER_CHANNEL_SUFFIX = ".reminder";', java)
        self.assertIn('String channelId = packageName + REMINDER_CHANNEL_SUFFIX;', reminder)

        def channels(method):
            return (re.findall(r'new NotificationChannel\((\w+), (\w+), NotificationManager\.IMPORTANCE_DEFAULT\)',
                               method),
                    re.findall(r'NotificationChannel channel = nm\.getNotificationChannel\((\w+)\);', method),
                    re.findall(r'new Notification\.Builder\(context, (\w+)\)', method))
        self.assertEqual(channels(penalty), ([('packageName', 'title')], ['packageName'], ['packageName']))
        self.assertEqual(channels(reminder), ([('channelId', 'channelName')], ['channelId'], ['channelId']))
        self.assertIn('if (channel != null && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {',
                      reminder)
        # the python side posts through it, with the channel's name in the app's language
        self.assertIn("job_service.postReminderNotification(context, reminder_channel_name(), 'Platurum', "
                      "reminder_text())", self.read(channel_watch.__file__))
        # the system screen and the check of the setting: platform API, no new permission
        self.assertIn('return !context.getPackageManager().isAutoRevokeWhitelisted();', java)
        self.assertIn('if (Build.VERSION.SDK_INT < 31) {', java)
        self.assertIn('new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,', java)
        # BR-539: the key of the switch's row where a Settings screen made of fragments reads it: in the Bundle of its
        # fragment's arguments, not in an extra of the intent itself
        opens = self.method(java, '    public static boolean openUnusedAppSettings(Context context) {')
        self.assertEqual(re.findall(r'static final String (\w+) = "([:\w]+)";', java)[-3:],
                         [('HIBERNATION_ROW_KEY', 'hibernation_switch'),
                          ('EXTRA_FRAGMENT_ARG_KEY', ':settings:fragment_args_key'),
                          ('EXTRA_SHOW_FRAGMENT_ARGUMENTS', ':settings:show_fragment_args')])
        self.assertEqual(re.findall(r'(\w+)\.put\w+\((\w+), (\w+)\)', opens),
                         [('fragmentArguments', 'EXTRA_FRAGMENT_ARG_KEY', 'HIBERNATION_ROW_KEY'),
                          ('intent', 'EXTRA_SHOW_FRAGMENT_ARGUMENTS', 'fragmentArguments')])

    def test_the_use_is_followed_before_the_manager(self):  # L3 = M11 (E13)
        qenetwork = self.read(os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qenetwork.py'))
        init = qenetwork[qenetwork.index('    def _init_channel_watch(self):'):]
        init = init[:init.index('\n    def ', 10)]
        follow = init.index('follow_application_state(lambda state: _note_channel_watch_state(config, state))')
        first = init.index('_note_channel_watch_state(config, app.applicationState())')
        manager = init.index('ChannelWatchManager.for_android_app(')
        self.assertLess(follow, manager)
        self.assertLess(first, manager)
        # in a try of their own, closed before the manager is made
        self.assertLess(init.index('        try:\n'), follow)
        self.assertLess(init.index('        except Exception:\n'), manager)
        self.assertGreater(init.index('        except Exception:\n'), first)
