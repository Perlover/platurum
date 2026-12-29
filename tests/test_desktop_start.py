"""Platurum on a computer: what starts without keys, what it is called, how it ends, and what a second start does.

Behaviour: the real `run_electrum` in processes of its own (program_run.py), regtest, no network, the offscreen platform of
Qt. A probe inside of every process (GUI_PROBE, in a sitecustomize module) answers two signals: SIGUSR1 writes down what
the window shows, SIGUSR2 does what the file `do` says (the close button, the minimize button, a Quit event as the X11
session manager sends it, a slow stop of the wallet). Else it only reads the program's objects.

Not measured here: the class of an X11 window, the app-id on Wayland and whether a compositor lets the window come to the
front (no such server where the tests run; the names Qt makes them from are), a real session manager, macOS and Windows.
Expected values are literals; the invoice of a Lightning link is made by another wallet with the command line.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from unittest import mock

from . import ElectrumTestCase
from . import test_android_start_gossip as android
from .program_run import PROBE, ROOT, ProgramRun

RUN_ELECTRUM_MODULE = android.RUN_ELECTRUM
ADDRESS = 'bcrt1qg84kmezl3xxndhf6ge5kl8qfa7w4rqtr0qcmw0'
MAIN_QML = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'main.qml')

GUI_PROBE = r'''
import json, os, signal, sys

_GUI = os.environ['GUI_PROBE_DIR']
_JS = """JSON.stringify({
    dialogs: activeDialogs.map(function(d) { return [String(d.title || ''), String(d.text || '')] }),
    pending: pendingIntent,
    invoice: stack.currentItem && stack.currentItem.m3InvoicePage === true
        ? [stack.currentItem.invoice.address, stack.currentItem.invoice.amount.satsInt, stack.currentItem.invoice.message]
        : null
})"""

def _state(*_args):
    seen = {'pid': os.getpid()}
    app = None
    if 'PyQt6.QtGui' in sys.modules:
        from PyQt6.QtGui import QGuiApplication
        app = QGuiApplication.instance()
    if app is not None:
        icon = app.windowIcon()
        seen.update(
            names=[app.applicationName(), app.applicationDisplayName(), app.desktopFileName(), app.arguments()[0]],
            icon=[[s.width(), s.height()] for s in icon.availableSizes()],
            icon_pixel=icon.pixmap(192, 192).toImage().pixelColor(96, 12).name() if not icon.isNull() else None,
            windows=[{'title': w.title(), 'visible': w.isVisible(), 'active': w.isActive(), 'name': w.objectName(),
                      'state': w.windowState().name, 'message': w.property('message')}
                     for w in app.topLevelWindows()])
    if hasattr(app, 'engine') and app.engine.rootObjects():
        from PyQt6.QtQml import QQmlExpression
        from electrum.gui.qml.qedaemon import QEDaemon
        root = app.engine.rootObjects()[-1]
        context = app.engine.contextForObject(root)
        seen['root'] = context.baseUrl().toLocalFile()
        said = QQmlExpression(context, root, _JS)
        value = said.evaluate()
        value = value[0] if isinstance(value, tuple) else value
        seen.update(json.loads(value) if value else {'error': said.error().toString()})
        config = app.config.config
        seen['config'] = {'gui': config.GUI_NAME, 'map': config.LIGHTNING_USE_GOSSIP}
        wallet = QEDaemon.instance.currentWallet if QEDaemon.instance else None
        seen['wallet'] = wallet and wallet.wallet.storage.get_path()
    path = os.path.join(_GUI, 'state')
    with open(path + '.tmp', 'w') as f:
        json.dump(seen, f)
    os.rename(path + '.tmp', path)

def _do(*_args):
    from PyQt6.QtCore import QCoreApplication, QEvent
    app = QCoreApplication.instance()
    with open(os.path.join(_GUI, 'do')) as f:
        what = f.read()
    if what == 'close':
        app.engine.rootObjects()[-1].close()
    elif what == 'minimize':
        app.engine.rootObjects()[-1].showMinimized()
    elif what == 'quit event':
        QCoreApplication.postEvent(app, QEvent(QEvent.Type.Quit))
    elif what == 'a wallet that takes its time to stop':
        import asyncio
        from electrum.wallet import Abstract_Wallet
        stop = Abstract_Wallet.stop
        async def slow(self):
            await asyncio.sleep(3)
            await stop(self)
        Abstract_Wallet.stop = slow
    os.unlink(os.path.join(_GUI, 'do'))

signal.signal(signal.SIGUSR1, _state)
signal.signal(signal.SIGUSR2, _do)
open(os.path.join(_GUI, 'listening'), 'w').close()  # before this line either signal ends the process
'''


class _Desktop(ProgramRun):

    PROBE = PROBE + GUI_PROBE
    CONFIG = {'config_version': 3, 'platurum_terms_of_use_accepted': 1, 'auto_connect': True, 'use_gossip': False}

    def setUp(self):
        super().setUp()
        self.environment = {}  # what the person's environment has besides
        self.gui_probe = os.path.join(self.top, 'gui-probe')
        os.mkdir(self.gui_probe)
        self.regtest = os.path.join(self.own, 'regtest')
        self.config_path = os.path.join(self.regtest, 'config')
        self.wallet = os.path.join(self.regtest, 'wallets', 'default_wallet')
        self.lockfile = os.path.join(self.regtest, 'daemon')

    def env(self, accesses=None, **more):
        return super().env(accesses, GUI_PROBE_DIR=self.gui_probe, **{**self.environment, **more})

    def make_wallet(self, *names):
        """an install that was used before, trampoline turned on, with these wallets in its folder"""
        self.run_electrum('--regtest', '--offline', 'create')
        for name in names:
            self.run_electrum('--regtest', '--offline', 'create', '-w', os.path.join(os.path.dirname(self.wallet), name))
        self.write_config({**self.CONFIG, 'current_wallet': self.wallet})

    def write_config(self, config):
        os.makedirs(self.regtest, exist_ok=True)
        with open(self.config_path, 'w') as f:
            json.dump(config, f)

    def state(self, process) -> dict:
        path = os.path.join(self.gui_probe, 'state')
        process.send_signal(signal.SIGUSR1)
        self.wait_for('answer of the probe', lambda: os.path.exists(path) or process.poll() is not None)
        self.assertIsNone(process.poll(), 'the program has ended')
        with open(path) as f:
            seen = json.load(f)
        os.unlink(path)
        self.assertNotIn('error', seen)
        self.assertEqual(process.pid, seen['pid'])
        return seen

    def do(self, process, what):
        path = os.path.join(self.gui_probe, 'do')
        with open(path, 'w') as f:
            f.write(what)
        process.send_signal(signal.SIGUSR2)
        self.wait_for(what, lambda: not os.path.exists(path))

    def wait_for_state(self, process, what, predicate, timeout=60) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            seen = self.state(process)
            if predicate(seen):
                return seen
            if time.monotonic() > deadline:
                self.fail(f'no {what} within {timeout} s: {seen}')
            time.sleep(0.2)

    def open(self, *args) -> tuple:
        """the program with its window, past its start: (process, its log)"""
        process, said = self.start_gui(*args)

        def in_main_loop():
            with open(said, errors='replace') as f:
                return 'Entering main loop' in f.read()
        self.wait_for_gui(process, said, 'its main loop', in_main_loop)
        return process, said

    def open_wallet(self, *args) -> tuple:
        process, said = self.open('-v', '--regtest', *args)
        self.wait_for_state(process, 'open wallet', lambda s: s.get('wallet') and not s['dialogs'])
        return process, said

    def assert_ends_cleanly(self, process, said):
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.fail(f'still running, the window: {self.state(process)}')
        with open(said, errors='replace') as f:
            log = f.read()
        self.assertEqual(0, process.returncode, log[-3000:])
        self.assertFalse(os.path.exists(self.lockfile))
        self.assertEqual([], [line for line in log.splitlines() if 'did not stop' in line])
        # the wallet was stopped before the process ended: the last thing the daemon says
        self.assertRegex(log, r'(?m)Daemon.*\bstopped$')


class TestTheProgram(_Desktop):

    def test_no_keys_opens_material3_under_its_own_name(self):
        self.make_wallet()
        process, said = self.open_wallet()
        seen = self.wait_for_state(process, 'visible window', lambda s: s['windows'][0]['visible'])
        self.assertEqual(MAIN_QML, os.path.realpath(seen['root']))
        self.assertEqual(['Platurum', 'Platurum', 'app.platurum.wallet', 'platurum'], seen['names'])
        self.assertEqual(['Platurum'], [w['title'] for w in seen['windows']])
        self.assertEqual([[256, 256]], seen['icon'])
        self.assertEqual('#36618e', seen['icon_pixel'])   # the brand's blue, near the edge of the mark
        self.assertEqual(['Platurum'], os.listdir(os.path.join(self.home, '.cache')))
        # the map of the network, whatever the file says; the file keeps the person's value
        self.assertEqual({'gui': 'qml', 'map': True}, seen['config'])
        process.send_signal(signal.SIGTERM)
        self.assert_ends_cleanly(process, said)
        self.assertIs(False, self.own_config()['use_gossip'])

    def test_the_style_of_another_desktop(self):
        """Qt Quick Controls told to look otherwise, as some desktops do for every program"""
        self.make_wallet()
        for style in ('Fusion', 'org.kde.desktop'):
            with self.subTest(style):
                self.environment = {'QT_QUICK_CONTROLS_STYLE': style}
                process, said = self.open_wallet()
                self.assertEqual(MAIN_QML, os.path.realpath(self.state(process)['root']))
                process.send_signal(signal.SIGTERM)
                self.assert_ends_cleanly(process, said)

    def test_a_saved_gui_wins_over_the_default(self):
        self.write_config({**self.CONFIG, 'gui': 'stdio'})
        for args in ((), ('gui', '-g', 'stdio')):
            with self.subTest(args):
                process, said = self.start_gui('-v', '--regtest', *args)
                process.wait(timeout=60)   # (no terminal: it ends by itself)
                with open(said, errors='replace') as f:
                    self.assertIn('launching GUI: stdio', f.read())

    def test_without_the_classic_interface(self):
        """a build without gui/qt: one line, no trace"""
        program = os.path.join(self.top, 'program')
        os.makedirs(os.path.join(program, 'electrum', 'gui'))
        shutil.copy(os.path.join(ROOT, 'run_electrum'), program)
        for folder, left_out in (('electrum', 'gui'), (os.path.join('electrum', 'gui'), 'qt')):
            for name in os.listdir(os.path.join(ROOT, folder)):
                if name not in (left_out, '__pycache__'):
                    os.symlink(os.path.join(ROOT, folder, name), os.path.join(program, folder, name))
        script = os.path.join(program, 'run_electrum')
        for config, args in ((self.CONFIG, ('gui', '-g', 'qt')), ({**self.CONFIG, 'gui': 'qt'}, ())):
            with self.subTest(args):
                self.write_config(config)
                done = self.run_to_the_end('--regtest', *args, script=script, cwd=self.elsewhere, code=1)
                self.assertEqual("Error: the classic interface (qt) is not part of this program. Add '-g qml' to open the "
                                 "Material 3 one.\n", done.stderr)
                self.assertFalse(os.path.exists(self.lockfile))

    def test_offline_is_refused_in_one_line(self):
        done = self.run_to_the_end('--regtest', '--offline', code=1)
        self.assertEqual('Error: the Material 3 interface cannot start with --offline yet.\n', done.stderr)

    def test_help_says_where_the_data_is(self):
        said = ' '.join(self.run_electrum('--help').split())
        self.assertIn('directory of the settings and wallets (default: ~/.platurum,', said)
        self.assertIn('the directory of Electrum opens with -D ~/.electrum)', said)
        self.assertIn("Use local 'platurum_data' directory", said)


class TestDamagedSettings(_Desktop):

    def test_a_damaged_file(self):
        self.make_wallet()
        with open(self.config_path, 'wb') as f:
            f.write(b'{"config_version": 3, "auto_c')
        process, _said = self.open('-v', '--regtest')
        seen = self.wait_for_state(process, 'warning', lambda s: s.get('dialogs'))
        self.assertEqual(1, len(seen['dialogs']))
        title, text = seen['dialogs'][0]
        self.assertEqual('Settings', title)
        self.assertTrue(text.startswith('The settings file was damaged, so all settings are back to their defaults. '
                                        'Your wallets are not affected.'), text)
        with open(os.path.join(self.regtest, 'config.damaged.1'), 'rb') as f:
            self.assertEqual(b'{"config_version": 3, "auto_c', f.read())
        self.assertTrue(os.path.isfile(self.wallet))

    def test_a_file_that_cannot_be_read(self):
        """not damaged, perhaps: nothing is touched, and a window says why nothing starts"""
        if os.geteuid() == 0:
            self.skipTest('root reads everything')
        self.write_config(self.CONFIG)
        os.chmod(self.config_path, 0)
        self.addCleanup(os.chmod, self.config_path, 0o600)
        process, said = self.start_gui('--regtest')
        # (the probe of a process that has no QGuiApplication yet answers without windows)
        self.wait_for('probe', lambda: os.path.exists(os.path.join(self.gui_probe, 'listening')))
        seen = self.wait_for_state(process, 'window', lambda s: s.get('windows'))
        self.assertEqual(['standaloneError'], [w['name'] for w in seen['windows']])
        self.assertEqual('Platurum', seen['windows'][0]['title'])
        self.assertIn(f'Invalid config file at {self.config_path}: [Errno 13] Permission denied',
                      seen['windows'][0]['message'])
        self.assertEqual(['config'], [n for n in os.listdir(self.regtest) if n.startswith('config')])


class TestTheEnd(_Desktop):

    def test_the_program_is_told_to_end(self):
        self.make_wallet()
        for name, end in (('SIGTERM', lambda p: p.send_signal(signal.SIGTERM)),
                          ('SIGHUP', lambda p: p.send_signal(signal.SIGHUP)),
                          ('SIGINT', lambda p: p.send_signal(signal.SIGINT)),
                          ('the session', lambda p: self.do(p, 'quit event')),
                          ('stop', lambda p: self.assertEqual('Daemon stopped\n', self.run_electrum('--regtest', 'stop')))):
            with self.subTest(name):
                process, said = self.open_wallet()
                self.assertTrue(os.path.exists(self.lockfile))
                end(process)
                self.assert_ends_cleanly(process, said)

    def test_stop_waits_for_the_wallet(self):
        """the daemon stops first and closes the window at once; the process must not go before the wallet is saved"""
        self.make_wallet()
        process, said = self.open_wallet()
        self.do(process, 'a wallet that takes its time to stop')
        self.assertEqual('Daemon stopped\n', self.run_electrum('--regtest', 'stop'))
        self.assert_ends_cleanly(process, said)

    def test_the_close_button_still_asks(self):
        self.make_wallet()
        process, said = self.open_wallet()
        self.do(process, 'close')
        seen = self.wait_for_state(process, 'question', lambda s: s['dialogs'])
        self.assertEqual([['Close Platurum?', '']], seen['dialogs'])
        # and the end of the session does not wait for the answer (nor does the open dialog crash the end)
        process.send_signal(signal.SIGTERM)
        self.assert_ends_cleanly(process, said)


class TestSecondStart(_Desktop):

    def invoice_of_another_wallet(self) -> str:
        other = os.path.join(self.top, 'payee')
        self.run_electrum('--regtest', '--offline', '-D', other, 'create')
        request = json.loads(self.run_electrum(
            '--regtest', '--offline', '-D', other, 'add_request', '0.0005', '--memo', 'two coffees', '--lightning'))
        return request['lightning_invoice']

    def second(self, *args, code=0) -> subprocess.CompletedProcess:
        return self.run_to_the_end('--regtest', *args, code=code)

    def test_links(self):
        invoice = self.invoice_of_another_wallet()
        self.make_wallet()
        # the first start: the link waits for the wallet
        process, said = self.open('-v', '--regtest', f'bitcoin:{ADDRESS}?amount=0.00123&message=a%20book')
        seen = self.wait_for_state(process, 'invoice page', lambda s: s.get('invoice'))
        self.assertEqual([ADDRESS, 123000, 'a book'], seen['invoice'])
        self.assertEqual('', seen['pending'])   # taken, once

        # the second one: the same process shows it, in front
        self.do(process, 'minimize')
        self.assertEqual('WindowMinimized', self.state(process)['windows'][0]['state'])
        self.second(f'lightning:{invoice}')
        seen = self.wait_for_state(process, 'other invoice', lambda s: s.get('invoice') and s['invoice'][1] == 50000)
        self.assertEqual('two coffees', seen['invoice'][2])
        self.assertEqual(['WindowNoState'], [w['state'] for w in seen['windows']])
        # (this wallet has no channel to pay from)
        self.assertEqual([['Message', 'Detected valid Lightning invoice, but there are no open channels']],
                         self.wait_for_state(process, 'message', lambda s: s['dialogs'])['dialogs'])
        self.do(process, 'close')
        self.wait_for_state(process, 'closed message', lambda s: not s['dialogs'])

        # LUD-17 links are asked at their site, which is not there; a damaged link is refused in the window
        for link, words in (('lnurlp://pay.example/x', 'Could not resolve LNURL\n\nCould not connect: pay.example'),
                            ('LNURLW://pay.example/x', 'Could not resolve LNURL\n\nCould not connect: pay.example'),
                            ('bitcoin:nonsense', 'Unknown invoice'), ('lightning:nonsense', 'Unknown invoice')):
            with self.subTest(link):
                self.second(link)
                seen = self.wait_for_state(process, 'error', lambda s: s['dialogs'])
                self.assertEqual([['Error', words]], seen['dialogs'])
                self.assertEqual('', seen['pending'])
                self.do(process, 'close')   # (closes the dialog on top)
                self.wait_for_state(process, 'closed dialog', lambda s: not s['dialogs'])

        # an address without a scheme, as it was typed
        self.second(ADDRESS)
        seen = self.wait_for_state(process, 'invoice page', lambda s: s['invoice'] and s['invoice'][0] == ADDRESS)
        self.assertEqual([ADDRESS, 0, ''], seen['invoice'])

        # what is no payment link gets its line where it was typed
        done = self.second('https://shop.example/landing', code=1)
        self.assertEqual('unknown command: https://shop.example/landing\n', done.stderr)
        self.assertEqual([], self.state(process)['dialogs'])
        with open(said, errors='replace') as f:
            log = f.read()
        # a link may hold a voucher: the log gets its scheme only
        self.assertEqual(['bitcoin', 'lightning', 'lnurlp', 'lnurlw', 'bitcoin', 'lightning', ''],
                         re.findall(r"received intent: scheme='(.*)'", log))
        process.send_signal(signal.SIGTERM)
        self.assert_ends_cleanly(process, said)

    def test_which_wallet(self):
        self.make_wallet('second')
        process, _said = self.open_wallet()
        other = os.path.join(os.path.dirname(self.wallet), 'second')
        link = f'bitcoin:{ADDRESS}?amount=0.00123'
        for path, cwd in ((self.wallet, ROOT), ('default_wallet', ROOT), ('./default_wallet', os.path.dirname(self.wallet))):
            with self.subTest(path):
                self.do(process, 'minimize')
                self.run_to_the_end('--regtest', '-w', path, cwd=cwd)
                self.assertEqual('WindowNoState', self.wait_for_state(
                    process, 'window', lambda s: s['windows'][0]['state'] != 'WindowMinimized')['windows'][0]['state'])
        self.do(process, 'minimize')
        done = self.second('gui', '-w', other, link, code=1)
        self.assertEqual(f'error: Platurum is already open, with another wallet than {other}. Choose the wallet in its '
                         f'window.\n', done.stderr)
        seen = self.state(process)
        self.assertEqual((self.wallet, None, '', 'WindowMinimized'),
                         (seen['wallet'], seen['invoice'], seen['pending'], seen['windows'][0]['state']))


class TestOwnCommand(ElectrumTestCase):
    """what the advice of the command line calls this program, with an Electrum beside it"""

    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(self.electrum_path)
        self.bin = self.program('bin', 'electrum')   # the other program
        os.makedirs(self.top, exist_ok=True)

    def program(self, *path) -> str:
        path = os.path.join(self.top, *path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\n')
        os.chmod(path, 0o755)
        return path

    def said(self, argv0, env=None, **flags) -> str:
        with mock.patch.object(sys, 'argv', [argv0, 'stop']), \
                mock.patch.dict(os.environ, {'PATH': os.path.dirname(self.bin), **(env or {})}, clear=True), \
                mock.patch.multiple(RUN_ELECTRUM_MODULE, **{'is_appimage': False, 'is_pyinstaller': False, **flags}):
            return RUN_ELECTRUM_MODULE.own_command()

    def test_every_way_to_start(self):
        self.assertEqual('platurum', self.said(self.program('bin', 'platurum')))   # found in PATH
        self.assertEqual('electrum', self.said(self.bin))
        ours = self.program('our programs', 'electrum')   # the same name, but PATH finds the other one
        self.assertEqual(f"'{ours}'", self.said(ours))
        self.assertEqual('./run_electrum', self.said('./run_electrum'))
        self.assertEqual('./run_electrum', self.said('run_electrum'))   # python3 run_electrum
        frozen = self.program('frozen', 'platurum-app')
        with mock.patch.object(sys, 'executable', frozen):
            self.assertEqual(frozen, self.said('whatever', is_pyinstaller=True))

    def test_appimage(self):
        inside = {'APPIMAGE': '/home/user/Platurum-1.0-x86_64.AppImage', 'APPDIR': RUN_ELECTRUM_MODULE.script_dir}
        self.assertEqual('/home/user/Platurum-1.0-x86_64.AppImage', self.said('/tmp/.mount_x/usr/bin/platurum', inside,
                                                                              is_appimage=True))
        # started from a terminal that is an AppImage itself
        self.assertEqual('./run_electrum', self.said('./run_electrum', {**inside, 'APPDIR': os.path.join(self.top, 'bin')},
                                                     is_appimage=True))


class TestAdvice(_Desktop):

    def test_the_command_line_names_this_program(self):
        script = os.path.join(ROOT, 'run_electrum')
        self.assertIn(f"Daemon not running; try '{script} daemon -d'\n",
                      self.run_electrum('--regtest', 'list_wallets', code=1))
        self.assertIn(f"Type '{script} create' to create a new wallet",
                      self.run_electrum('--regtest', '--offline', 'listaddresses', code=1))
        self.start_daemon('--regtest', '--offline')
        for args in (('daemon', '-d'), ('--offline', 'listaddresses')):
            with self.subTest(args):
                self.assertIn(f"Run '{script} stop' to stop the daemon.\n",
                              self.run_to_the_end('--regtest', *args, code=1).stderr)
