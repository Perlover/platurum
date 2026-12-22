"""Platurum (BR-395, track watch-reminder plan v2 + edits N1-N5 of its check): a check of the channels that failed
asks the OS for a retry; a successful one does not.

- TestRetryReproduction: the reproduction of A-07 (notes of the audit of 03.12.2026), written before the fix and run red
  on the base 543e4ae4d: a check that reached no server ended as a success - nothing told the job service it failed.
- TestRetryMarker (C-R3 ... C-R11, D2-T): the real run() of the background process, the check itself stood in where a
  server would be needed (a result, an error, a hook that looks at the disk while the check runs).
- TestRetryInTheApp: the app's own run (run_job_in_app) with a recording stand-in of the java class.
- TestRetryJavaLinter (L1) - a linter (§C rule 3: it reads ChannelWatchJobService.java as text): what only the device
  runs; the device measures the behaviour (the report's emulator steps).

The expected values are literals of the plan: the file `channel_watch_retry` in the ROOT of the user directory (the
java side reads it at getFilesDir() + "/data/channel_watch_retry"), never in the chain's directory;
finishJobInApp(True) for a failed run, finishJobInApp(False) for a good one; a run that failed ONLY by a channel it
could not look at asks again only if the run before it did not fail that same way (plan v2 D6, E9).
"""
import asyncio
import json
import os
import re
from unittest import mock

from electrum import channel_watch, util
from electrum.channel_watch import ChannelWatchManager, ChannelWatchLock, ChannelWatchStore, store_path
from electrum.simple_config import SimpleConfig

from . import ElectrumTestCase
from .test_channel_watch import FakeNetwork

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JAVA = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'watch',
                    'ChannelWatchJobService.java')
GOOD = {'channels': 1, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0}
UNCHECKED = {'channels': 0, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0, 'channels_unchecked': 1}


class RecordingJobService:
    """A stand-in for org.electrum.watch.ChannelWatchJobService that records the arguments of finishJobInApp."""

    def __init__(self):
        self.finished = []  # the argument tuples of each finishJobInApp call
        self.running = False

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


class _Base(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.config.TERMS_OF_USE_ACCEPTED = 1
        self.config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        self.marker = os.path.join(self.electrum_path, 'channel_watch_retry')

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    async def make_store_with_a_channel(self, config=None):
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(config or self.config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        finally:
            store.stop()
            await store.stopped_event.wait()

    def write_history(self, *entries, config=None):
        """the history file of the checks, written here as its lines are (one JSON object per line)"""
        path = os.path.join((config or self.config).path, 'channel_watch_history')
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e) + '\n')

    async def run_with_check(self, outcome, *, during=None, config=None):
        """the real run() with the check stood in: `outcome` a result (dict) or an exception it raises; `during` is
        called while the check runs. Returns run()'s entry."""
        import electrum.network

        async def stand_in(network, store, *, timeout):
            try:
                if during is not None:
                    during()
                if isinstance(outcome, BaseException):
                    raise outcome
                return dict(outcome)
            finally:
                store.stop()
                await store.stopped_event.wait()
        try:
            with mock.patch.object(channel_watch, '_check_in_background', stand_in):
                return await asyncio.to_thread(channel_watch.run, config or self.config, timeout=30)
        finally:
            electrum.network._INSTANCE = None


class TestRetryReproduction(_Base):
    """A-07, reproduced: red on the base (543e4ae4d), green after the fix."""

    async def test_a_check_in_the_background_that_reached_no_server_asks_for_a_retry(self):
        import electrum.network
        await self.make_store_with_a_channel()
        try:
            with mock.patch.object(channel_watch, 'CONNECT_TIMEOUT', 1):
                entry = await asyncio.to_thread(channel_watch.run, self.config, timeout=30)
        finally:
            electrum.network._INSTANCE = None
        self.assertIn('no server could be reached', entry['error'])
        self.assertTrue(os.path.exists(self.marker), 'the failed check left no retry marker for the job service')

    async def test_a_check_in_the_app_that_reached_no_server_asks_for_a_retry(self):
        await self.make_store_with_a_channel()
        job = RecordingJobService()
        manager = ChannelWatchManager(self.config, job_service=job, context='context')

        async def not_connected(network, **kwargs):
            return False
        with mock.patch.object(channel_watch, 'wait_until_connected', not_connected):
            entry = await manager.run_job_in_app(object())
        self.assertEqual(entry['error'], 'no server could be reached')
        self.assertEqual(job.finished, [(True,)])


class TestRetryMarker(_Base):

    async def test_the_marker_is_there_while_the_check_runs(self):  # C-R9: the plan's own decision (named break)
        await self.make_store_with_a_channel()
        seen = []
        entry = await self.run_with_check(GOOD, during=lambda: seen.append(os.path.exists(self.marker)))
        self.assertEqual(seen, [True])
        self.assertNotIn('error', entry)

    async def test_a_good_check_removes_the_marker_a_failed_run_left(self):  # C-R3
        await self.make_store_with_a_channel()
        with open(self.marker, 'w') as f:
            f.write('left by a run that died\n')
        entry = await self.run_with_check(GOOD)
        self.assertEqual(entry['channels'], 1)
        self.assertFalse(os.path.exists(self.marker))

    async def test_a_check_that_raised_keeps_the_marker(self):
        await self.make_store_with_a_channel()
        entry = await self.run_with_check(RuntimeError('the server went away'))
        self.assertEqual(entry['error'], "RuntimeError('the server went away')")
        self.assertTrue(os.path.exists(self.marker))

    async def test_a_channel_not_looked_at_keeps_the_marker(self):  # C-R4
        await self.make_store_with_a_channel()
        entry = await self.run_with_check(UNCHECKED)
        self.assertEqual(entry['channels_unchecked'], 1)
        self.assertTrue(os.path.exists(self.marker))

    async def test_an_unchecked_channel_asks_again_only_after_a_run_that_did_not_fail_so(self):  # C-R10 (E9)
        await self.make_store_with_a_channel()
        cases = (
            ('the previous run was good', {'started': 1000, 'finished': 1060, **GOOD}, True),
            ('no previous run', None, True),
            ('the previous run failed with an error', {'started': 1000, 'error': 'x'}, True),
            ('the previous run failed only by a channel', {'started': 1000, 'finished': 1060, **UNCHECKED}, False),
        )
        for name, previous, kept in cases:
            with self.subTest(name):
                if os.path.exists(self.marker):
                    os.remove(self.marker)
                self.write_history(*([previous] if previous else []))
                await self.run_with_check(UNCHECKED)
                self.assertEqual(os.path.exists(self.marker), kept)

    async def test_a_marker_the_job_service_deleted_first_is_no_error(self):  # C-R11 (E7)
        await self.make_store_with_a_channel()
        entry = await self.run_with_check(GOOD, during=lambda: os.remove(self.marker))
        self.assertNotIn('error', entry)
        self.assertEqual(entry['channels'], 1)
        self.assertIn('finished', entry)
        self.assertFalse(os.path.exists(self.marker))

    async def test_no_marker_without_a_check(self):  # C-R5
        # no store: nothing to check
        self.assertEqual(await self.run_with_check(GOOD), {})
        self.assertFalse(os.path.exists(self.marker))
        # the app holds the lock: it checks by itself
        await self.make_store_with_a_channel()
        lock = ChannelWatchLock(self.config)
        self.assertTrue(lock.acquire())
        try:
            self.assertEqual(await self.run_with_check(GOOD), {})
        finally:
            lock.release()
        self.assertFalse(os.path.exists(self.marker))

    async def test_the_app_start_removes_the_marker(self):  # C-R6
        await self.make_store_with_a_channel()
        with open(self.marker, 'w') as f:
            f.write('left by a run that died\n')
        manager = ChannelWatchManager(self.config, job_service=RecordingJobService(), context='context')
        manager.on_app_start()
        try:
            self.assertFalse(os.path.exists(self.marker))
        finally:
            manager.lock.release()

    async def test_the_files_are_in_the_root_of_the_user_directory_whatever_the_chain(self):  # D2-T (E15)
        config = SimpleConfig({'electrum_path': self.electrum_path, 'testnet': True})
        config.NETWORK_AUTO_CONNECT = True  # BR-694: the person chose the server
        self.assertEqual(config.path, os.path.join(self.electrum_path, 'testnet'))
        await self.make_store_with_a_channel(config)
        # (no record of a use yet: the run records when it first found none - the reminder's file)
        await self.run_with_check(RuntimeError('no server'), config=config)
        channel_watch.note_in_front(config, now=1_000_000)
        names = ('channel_watch_retry', 'channel_watch_last_open', 'channel_watch_reminder')
        self.assertEqual([os.path.exists(os.path.join(self.electrum_path, n)) for n in names], [True, True, True])
        self.assertEqual([os.path.exists(os.path.join(config.path, n)) for n in names], [False, False, False])

    async def test_the_check_counts_the_channels_it_could_not_look_at(self):  # C-R8
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(self.config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
            await store.add_channel('ab' * 32 + ':1', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
            failing = await channel_watch.check(FakeNetwork({}, tip=100, fail=True), store)
            good = await channel_watch.check(FakeNetwork({}, tip=100), store)
        finally:
            store.stop()
            await store.stopped_event.wait()
        self.assertEqual(failing, {'channels': 0, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0,
                                   'channels_unchecked': 2})
        self.assertEqual(good, {'channels': 2, 'penalties': 0, 'broadcast_calls': 0, 'new_breaches': 0})


class TestRetryInTheApp(_Base):

    async def run_in_app(self, result):
        await self.make_store_with_a_channel()
        job = RecordingJobService()
        manager = ChannelWatchManager(self.config, job_service=job, context='context')

        async def connected(network, **kwargs):
            return True

        async def no_wait(network, **kwargs):
            return None

        async def stand_in(network, store, **kwargs):
            return dict(result)
        with mock.patch.object(channel_watch, 'check', stand_in), \
                mock.patch.object(channel_watch, 'wait_until_connected', connected), \
                mock.patch.object(channel_watch, 'wait_for_fee_estimates', no_wait):
            await manager.run_job_in_app(object())
        return job.finished

    async def test_a_good_check_asks_for_no_retry(self):
        self.assertEqual(await self.run_in_app(GOOD), [(False,)])

    async def test_an_unchecked_channel_after_a_good_run_asks_for_one(self):
        self.write_history({'started': 1000, 'finished': 1060, **GOOD})
        self.assertEqual(await self.run_in_app(UNCHECKED), [(True,)])

    async def test_an_unchecked_channel_after_the_same_failure_waits_for_the_period(self):
        self.write_history({'started': 1000, 'finished': 1060, 'in_app': True, **UNCHECKED})
        self.assertEqual(await self.run_in_app(UNCHECKED), [(False,)])


class TestRetryJavaLinter(ElectrumTestCase):
    """L1 - linter (§C rule 3: reads ChannelWatchJobService.java as text). The device runs the java (the report's
    emulator steps); this keeps the shape the plan decided."""

    def setUp(self):
        super().setUp()
        with open(JAVA, encoding='utf-8') as f:
            self.java = f.read()

    def method(self, head):
        start = self.java.index(head)
        return self.java[start:self.java.index('\n    }\n', start)]

    def test_the_marker_backoff_and_the_retry_branches(self):
        java = self.java
        self.assertIn('private static final String RETRY_FILE = "data/channel_watch_retry";', java)
        self.assertIn('private static final long BACKOFF_MILLIS = 15 * 60 * 1000;', java)
        self.assertIn('.setBackoffCriteria(BACKOFF_MILLIS, JobInfo.BACKOFF_POLICY_EXPONENTIAL)', java)
        schedule = self.method('    public static boolean schedule(')
        early = schedule.index('return true;')
        self.assertIn('extras.getLong(EXTRA_BACKOFF_MILLIS, -1) == BACKOFF_MILLIS', schedule[:early])
        self.assertIn('extras.putLong(EXTRA_BACKOFF_MILLIS, BACKOFF_MILLIS);', schedule[early:])
        # E8: only a job of this version asks for a retry
        allowed = self.method('    private static boolean retryAllowed(JobParameters params) {')
        self.assertIn('params.getExtras().getLong(EXTRA_BACKOFF_MILLIS, -1) == BACKOFF_MILLIS', allowed)
        # E4: onStopJob reads the connection before cleanUp() forgets it; fix round 1 item 2 (review A F1): and whether
        # the job runs in the app - a stopped check in the app asks for a retry too (its finishJobInApp then finds no job)
        stop = self.method('    public boolean onStopJob(JobParameters params) {')
        self.assertIn('return (cut || inApp) && retryAllowed(params);', stop)
        self.assertIn('boolean inApp = jobRunningInApp && runningJob == this;', stop)
        self.assertLess(stop.index('boolean cut = connection != null;'), stop.index('cleanUp();'))
        self.assertLess(stop.index('boolean inApp = jobRunningInApp && runningJob == this;'), stop.index('cleanUp();'))
        # D6: in the background the marker tells, in the app `failed`; never without retryAllowed
        finish = self.method('    private void finish(String reason, boolean failed) {')
        self.assertIn('boolean marker = takeRetryMarker();', finish)
        self.assertIn('boolean retry = (inBackground ? marker : failed) && retryAllowed(params);', finish)
        self.assertLess(finish.index('boolean inBackground = connection != null;'), finish.index('cleanUp();'))
        self.assertIn('jobFinished(params, retry);', finish)
        self.assertIn('new File(getFilesDir(), RETRY_FILE)', self.method('    private boolean takeRetryMarker() {'))
        # E7: the app's check still running when time is up is a failure; the background's marker decides there
        self.assertIn('private final Runnable timeout = () -> finish("time is up", connection == null);', java)
        self.assertIn('finish("the background process exited", false);', java)
        self.assertIn('finish("the binding died", false);', java)
        # the app got started: never a retry
        started = self.method('    public static void onAppStarted(Context context) {')
        self.assertIn('runningJob.finishWithoutRetry("the app got started");', started)
        self.assertIn('jobFinished(params, false);', self.method('    private void finishWithoutRetry(String reason) {'))
        in_app = self.method('    public static void finishJobInApp(boolean failed) {')
        self.assertIn('runningJob.finish("the app checked the channels", failed);', in_app)
        # every call of jobFinished is one of these two
        self.assertEqual(re.findall(r'jobFinished\(params, (\w+)\);', java), ['retry', 'false'])
        # python asks with the argument
        self.assertIn('self.job_service.finishJobInApp(is_failed_run(entry, previous))',
                      open(channel_watch.__file__, encoding='utf-8').read())
