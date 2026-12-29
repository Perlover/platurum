"""Platurum, track save-edges (BR-694): a config file whose content is no config, met by every entry point.

Behaviour: the real `run_electrum` (loaded as a module as in test_android_start_gossip.py, whose stand-ins for the phone
this uses) with its real main() and read_config() over a real data folder.
- TestTheApp (C4): the app on Android starts with the defaults over an empty, a cut, a zeroed, a non-text and a non-dict
  config; the damaged file is kept byte for byte; a second damage does not overwrite the first copy; the wallets are
  listed; a start with a whole config renames nothing; the leftovers of killed saves go, also beside the lockfile that a
  killed app leaves.
- TestUnreadable (C5): a file that cannot be read, or cannot be set aside: today's error, nothing renamed or written.
- TestTheComputer: the same app on a computer starts with the defaults, too; a killed save's leftover goes unless the app
  may be open already.
- TestTheOthers (C6): the background catch-up on gossip, the command line, the daemon and the classic gui keep today's
  error and rename nothing; the background check of the channels goes on without the file, changes nothing, makes no
  network and still reminds.
Expected values: written by hand.
"""
import asyncio
import os
import time
from unittest import mock

from electrum import channel_watch, gossip_catch_up, util
from electrum.channel_watch import ChannelWatchStore, store_path
from electrum.daemon import Daemon, get_lockfile
from electrum.simple_config import SimpleConfig, ConfigFileDamaged

from . import test_android_start_gossip as android
from .test_config_save import DAMAGED

RUN_ELECTRUM = android.RUN_ELECTRUM


class _Damaged(android._Start):   # (setUp: an old config of an install that accepted the terms, and a wallet)

    def start(self, service_argument):
        with mock.patch.dict('sys.modules', {'electrum.gui.qt': None}):   # not on the phone: importing it fails there
            return android.TestAndroidStart.start(self, service_argument)

    def damage(self, data: bytes) -> None:
        with open(self.config_path, 'wb') as f:
            f.write(data)

    def files(self) -> dict:
        """the config, its copies and leftovers: name -> bytes"""
        found = {}
        for name in os.listdir(self.electrum_path):
            if name.startswith('config'):
                with open(os.path.join(self.electrum_path, name), 'rb') as f:
                    found[name] = f.read()
        return found


class TestTheApp(_Damaged):

    def test_every_damage_is_set_aside_and_the_app_starts_with_the_defaults(self):  # C4
        expected = {}
        for i, (name, data) in enumerate(DAMAGED.items(), 1):
            with self.subTest(name):
                self.damage(data)
                _options, config, stopped = self.start(None)
                self.assertEqual('language', stopped)   # the app went on past its config
                self.assertEqual({'config_version': 3}, config.user_config)
                expected[f'config.damaged.{i}'] = data   # byte for byte, and the earlier ones are untouched
                self.assertEqual(expected, self.files())
                self.assertTrue(config.were_settings_reset())
                stub = mock.Mock(spec=Daemon, config=config)
                wallets = Daemon.list_wallet_files(stub, os.path.dirname(config.get_wallet_path()))
                self.assertEqual(['default_wallet'], [os.path.basename(p) for p in wallets])
        self.assertEqual(5, len(expected))

    def test_the_next_number_is_above_the_highest(self):
        for name in ('config.damaged.9', 'config.damaged.10', 'config.damaged.x', 'config.damaged.007'):
            with open(os.path.join(self.electrum_path, name), 'wb') as f:
                f.write(b'kept')
        self.damage(b'')
        self.start(None)
        self.assertEqual({'config.damaged.9': b'kept', 'config.damaged.10': b'kept', 'config.damaged.x': b'kept',
                          'config.damaged.007': b'kept', 'config.damaged.11': b''}, self.files())

    def test_a_whole_config_stays(self):
        before = self.files()
        _options, config, _stopped = self.start(None)
        self.assertEqual(1, config.TERMS_OF_USE_ACCEPTED)
        self.assertFalse(config.were_settings_reset())
        self.assertEqual(before, self.files())

    def test_leftovers_of_killed_saves_go_with_the_apps_start_only(self):
        before = self.files()
        leftover = os.path.join(self.electrum_path, 'config.tmp.7')
        for argument, removed in ((channel_watch.ANDROID_SERVICE_ARGUMENT, False),
                                  (gossip_catch_up.ANDROID_SERVICE_ARGUMENT, False), (None, True)):
            with self.subTest(argument=argument):
                with open(leftover, 'wb') as f:
                    f.write(b'{')
                self.start(argument)
                self.assertEqual(before if removed else dict(before, **{'config.tmp.7': b'{'}), self.files())

    def test_the_lockfile_of_a_killed_app_keeps_no_leftover(self):
        """Android runs the app once, so the lockfile says only that the last one was killed, as after every kill (on a
        computer it may belong to an app that is saving right now: TestTheComputer)"""
        before = self.files()
        lockfile = os.path.join(self.electrum_path, 'daemon')
        for path, content in ((lockfile, "('tcp', ('127.0.0.1', 45678), 1798500000.5)"),
                              (os.path.join(self.electrum_path, 'config.tmp.7'), '{')):
            with open(path, 'w') as f:
                f.write(content)
        _options, config, _stopped = self.start(None)
        self.assertEqual(before, self.files())
        self.assertEqual(lockfile, get_lockfile(config))   # the file above is the one the app would look at
        self.assertTrue(os.path.exists(lockfile))

    def test_were_settings_reset(self):
        def reset() -> bool:
            return SimpleConfig({'electrum_path': self.electrum_path}).were_settings_reset()
        os.unlink(self.config_path)
        self.assertFalse(reset())   # a fresh install
        self.damage(b'')
        _options, config, _stopped = self.start(None)
        self.assertTrue(reset())    # the app was killed before the person went on: told again
        config.TERMS_OF_USE_ACCEPTED = 1
        self.assertFalse(reset())
        with mock.patch('electrum.gui.messages.TERMS_OF_USE_LATEST_VERSION', 2):
            self.assertFalse(reset())   # a newer version of the terms is no reset
        self.damage(b'')
        self.start(None)
        self.assertTrue(reset())    # a second damage is told, too


class TestUnreadable(_Damaged):

    def test_no_permission(self):  # C5
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        before = self.files()
        os.chmod(self.config_path, 0)
        try:
            with self.assertRaisesRegex(ValueError, 'Permission denied') as cm:
                self.start(None)
        finally:
            os.chmod(self.config_path, 0o600)
        self.assertNotIsInstance(cm.exception, ConfigFileDamaged)
        self.assertEqual(before, self.files())

    def test_a_damaged_file_that_cannot_be_renamed(self):
        self.damage(b'')
        with mock.patch('os.rename', side_effect=PermissionError(13, 'no rename here')):
            with self.assertRaises(ConfigFileDamaged):
                self.start(None)
        self.assertEqual({'config': b''}, self.files())


class TestTheComputer(_Damaged):

    def start_here(self, *argv) -> SimpleConfig:
        """main() on a computer up to its language; the config it went on with"""
        read, configs = RUN_ELECTRUM.read_config, []

        def read_config(options):
            configs.append(read(options))
            return configs[-1]
        with self.common(['run_electrum', *argv, '-D', self.electrum_path]), \
                mock.patch('electrum.platform.is_android', return_value=False), \
                mock.patch.object(RUN_ELECTRUM, 'read_config', side_effect=read_config), \
                mock.patch.object(RUN_ELECTRUM, 'set_language', side_effect=android._Stopped('language')):
            with self.assertRaises(android._Stopped):
                RUN_ELECTRUM.main()
        self.assertEqual(2, len(configs))
        return configs[-1]

    def test_every_damage_is_set_aside_and_the_app_starts_with_the_defaults(self):
        expected = {}
        for i, (name, data) in enumerate(DAMAGED.items(), 1):
            with self.subTest(name):
                self.damage(data)
                config = self.start_here(*([] if i % 2 else ['gui', '-g', 'qml']))
                self.assertEqual({'config_version': 3}, config.user_config)
                expected[f'config.damaged.{i}'] = data
                self.assertEqual(expected, self.files())
                self.assertTrue(config.were_settings_reset())
        self.assertEqual(5, len(expected))

    def test_help_changes_no_file(self):
        self.damage(DAMAGED['cut'])
        with self.common(['run_electrum', '--help', '-D', self.electrum_path]), mock.patch('sys.stdout'), \
                mock.patch('electrum.platform.is_android', return_value=False), self.assertRaises(SystemExit) as cm:
            RUN_ELECTRUM.main()
        self.assertEqual(0, cm.exception.code)
        self.assertEqual({'config': DAMAGED['cut']}, self.files())

    def test_leftovers_of_killed_saves(self):
        """another process of the app may be in the middle of a save: its lockfile keeps every leftover"""
        whole = self.files()
        lockfile = os.path.join(self.electrum_path, 'daemon')
        for argv, locked, removed in (([], True, False), (['gui', '-g', 'text'], False, False), ([], False, True)):
            with self.subTest(argv=argv, locked=locked):
                with open(os.path.join(self.electrum_path, 'config.tmp.7'), 'wb') as f:
                    f.write(b'{')
                if locked:
                    with open(lockfile, 'w'):
                        pass
                self.start_here(*argv)
                self.assertEqual(whole if removed else dict(whole, **{'config.tmp.7': b'{'}), self.files())
                if locked:
                    os.unlink(lockfile)


class TestTheOthers(_Damaged):

    async def asyncTearDown(self):
        for store in list(ChannelWatchStore._instances.values()):
            store.stop()
            await store.stopped_event.wait()
        ChannelWatchStore._instances.clear()
        await super().asyncTearDown()

    def test_the_catch_up_on_gossip_keeps_the_error(self):  # C6
        self.damage(DAMAGED['cut'])
        with self.assertRaises(ConfigFileDamaged):
            self.start(gossip_catch_up.ANDROID_SERVICE_ARGUMENT)
        self.assertEqual({'config': DAMAGED['cut']}, self.files())

    def test_the_desktop_keeps_the_error(self):  # C6
        self.damage(DAMAGED['cut'])
        for argv in (['getconfig', 'use_gossip'], ['daemon'], ['gui', '-g', 'qt'], ['gui', '-g', 'text']):
            with self.subTest(argv=argv):
                argv = ['run_electrum', *argv, '-D', self.electrum_path]
                shown = mock.Mock()
                with self.common(argv), mock.patch('electrum.platform.is_android', return_value=False), \
                        mock.patch.dict('sys.modules', {'electrum.gui.qt': shown, 'electrum.gui.qml': shown}):
                    with self.assertRaisesRegex(ValueError, 'Invalid config file at '):
                        RUN_ELECTRUM.main()
                self.assertEqual({'config': DAMAGED['cut']}, self.files())

    async def test_the_check_of_the_channels_goes_on_without_it(self):  # C6, check V9
        self.damage(DAMAGED['cut'])
        _options, config, stopped = self.start(channel_watch.ANDROID_SERVICE_ARGUMENT)
        self.assertEqual('chain', stopped)
        self.assertEqual({'config_version': 3}, config.user_config)
        store = ChannelWatchStore(util.get_asyncio_loop(), store_path(config))
        try:
            await store.add_channel('ef' * 32 + ':0', 'k', 'bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq')
        finally:
            store.stop()
            await store.stopped_event.wait()
        with open(os.path.join(self.electrum_path, 'channel_watch_last_open'), 'w') as f:
            f.write(str(int(time.time()) - 8 * 24 * 60 * 60))
        reminded = mock.Mock(return_value=True)
        with mock.patch('electrum.network.Network') as network, \
                mock.patch.dict(os.environ, {'ELECTRUMDIR': self.electrum_path}), \
                mock.patch.object(channel_watch, 'post_reminder_notification', reminded):
            entry = await asyncio.to_thread(channel_watch.run, config, timeout=5)
        self.assertEqual(({}, 0, 1), (entry, network.call_count, reminded.call_count))
        self.assertEqual({'config': DAMAGED['cut']}, self.files())
