"""Platurum (BR-580, track wifi-route): an emulator session that boots without wlan0's IPv4 default route is repaired,
not lost — on the desktop (no emulator, no Docker). The route tables are the ones recorded on the emulator
(fixtures/wifi-route-*.txt: a session of smoke b40815927-20261214-021036 that booted without the route, and the same
session after Wi-Fi was turned off and on); every expected value is a literal written here by hand.

Behaviour (the harness's modules run: the REAL device.wifi_route_ok and device.wifi_reset over a stand-in for
Device.shell that answers the recorded tables in order — the broken boot until the route comes, then the table after the
toggle — on a stand-in clock):
- TestWifiRouteOk (acceptance 1): the recorded broken boot is not ok, the table after the toggle is; the default route via
  the emulator's router on wlan0 counts only in a table other than main, whatever that table's name.
- TestWifiReset (acceptance 1, 3): a boot without the route is cured by one toggle and says so; a route that never comes
  is tried three times and is not ok; a route in place is read once and left alone.
- TestStart (acceptance 2, 3): the REAL runner.run() with its first step on the stand-in — a session whose route came has
  no toggle and no new measurement; a cured one records the cure; one never cured is a harness error naming the state,
  and no scenario runs.
- TestReboot (acceptance 4, 3): the REAL Ctx.reboot() — its wait ends when the real route comes, not before; no route
  after the wait is cured and recorded with `at` reboot; never cured is a harness error.
No cell reads a product file as text.
"""
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)
sys.path.insert(0, os.path.join(EMU, 'stand'))

from emutest import detectors, device, runner  # noqa: E402
from emutest.device import HarnessError  # noqa: E402

ROUTES = 'ip -4 route show table all'      # the read the tables were recorded with


def recorded(name):
    with open(os.path.join(EMU, 'fixtures', name), encoding='utf-8') as f:
        return f.read()


def broken_routes():
    """the routes part of the recorded broken boot (the file goes on with `ip -4 rule` after a `---RULE` line)"""
    whole = recorded('wifi-route-failed-before.txt')
    if '\n---RULE\n' not in whole:
        raise AssertionError('the recorded broken boot no longer has its `---RULE` line')
    return whole.split('\n---RULE\n')[0] + '\n'


BROKEN = broken_routes()
AFTER = recorded('wifi-route-after-toggle.txt')


class Clock:
    def __init__(self):
        self.now = 0.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Wlan0:
    """a stand-in for Device.shell: the routes read (`ip route`, with or without `-4`: the recorded tables are IPv4 only)
    answers the recorded broken boot until the route comes, then the recorded table after the toggle. The route comes by
    itself at the clock's second `by_itself`, or `cure` seconds after `svc wifi enable`; None: never. Every command is
    kept in order; any other command fails the cell"""

    def __init__(self, clock, by_itself=None, cure=None):
        self.clock, self.by_itself, self.cure = clock, by_itself, cure
        self.enabled_at = None
        self.sent = []

    def route(self):
        t = self.clock.now
        if self.by_itself is not None and t >= self.by_itself:
            return True
        return self.cure is not None and self.enabled_at is not None and t >= self.enabled_at + self.cure

    def shell(self, cmd, timeout=60, check=True):
        self.sent.append(cmd)
        if cmd in (ROUTES, 'ip route show table all'):
            return AFTER if self.route() else BROKEN
        if cmd == 'svc wifi disable':
            self.enabled_at = None
            return ''
        if cmd == 'svc wifi enable':
            self.enabled_at = self.clock.now
            return ''
        if cmd in ('getprop ro.build.version.release', 'getprop ro.build.version.sdk'):
            return '14\n' if cmd.endswith('release') else '34\n'
        raise AssertionError(f'a command this cell does not expect: {cmd!r}')


def on_clock(clock):
    """device's and runner's `time` on the stand-in clock"""
    t = types.SimpleNamespace(time=clock.time, sleep=clock.sleep)
    return mock.patch.object(device, 'time', t), mock.patch.object(runner, 'time', t)


def route_ok(table):
    """the REAL wifi_route_ok over one answer of the routes read"""
    return device.wifi_route_ok(types.SimpleNamespace(shell=lambda cmd, **kw: table))


class TestWifiRouteOk(unittest.TestCase):
    def test_the_recorded_boot_without_the_route_is_not_ok(self):
        """the recorded broken boot: wlan0's table empty, the kernel's 10.0.2.0/24 in main — not ok; after the toggle — ok"""
        self.assertEqual((False, True), (route_ok(BROKEN), route_ok(AFTER)))

    def test_the_default_route_counts_only_outside_main(self):
        """one line added to the recorded broken boot: the default route via the router on wlan0, in its own table
        (numbered as recorded, or named) — ok; the same in main, unnamed or named — not; another router or device — not"""
        rows = {
            'as recorded after the toggle': 'default via 10.0.2.2 dev wlan0 table 1016 proto static ',
            'its table named': 'default via 10.0.2.2 dev wlan0 table wlan0 proto static',
            'in main, unnamed as ip prints it': 'default via 10.0.2.2 dev wlan0 proto static',
            'in main, named': 'default via 10.0.2.2 dev wlan0 table main proto static',
            'another router': 'default via 10.0.2.3 dev wlan0 table 1016 proto static',
            'another device': 'default via 10.0.2.2 dev eth0 table 1016 proto static',
        }
        self.assertEqual({
            'as recorded after the toggle': True,
            'its table named': True,
            'in main, unnamed as ip prints it': False,
            'in main, named': False,
            'another router': False,
            'another device': False,
        }, {k: route_ok(BROKEN + line + '\n') for k, line in rows.items()})


class TestWifiReset(unittest.TestCase):
    def reset(self, **kw):
        clock = Clock()
        dev = Wlan0(clock, **kw)
        a, b = on_clock(clock)
        with a, b:
            r = device.wifi_reset(dev)
        return r, dev

    def test_a_boot_without_the_route_is_cured_by_one_toggle(self):
        """the route comes 4 s after Wi-Fi is on again (this cell's input): read, off, 3 s, on, read, 2 s, read, 2 s,
        read — the route, 7 s after the first read"""
        r, dev = self.reset(cure=4)
        self.assertEqual((True, True, 1, 7.0, [ROUTES, 'svc wifi disable', 'svc wifi enable', ROUTES, ROUTES, ROUTES]),
                         (bool(r), r.ok, r.toggles, r.seconds, dev.sent))

    def test_a_route_that_never_comes_is_not_ok(self):
        """three tries of read, off, 3 s, on and fifteen reads 2 s apart, then a last read"""
        r, dev = self.reset()
        self.assertEqual((False, False, 3, 99.0, 49, 3, 3),
                         (bool(r), r.ok, r.toggles, r.seconds, dev.sent.count(ROUTES), dev.sent.count('svc wifi disable'),
                          dev.sent.count('svc wifi enable')))

    def test_a_route_in_place_is_read_once_and_left_alone(self):
        r, dev = self.reset(by_itself=0)
        self.assertEqual((True, True, 0, 0.0, [ROUTES]), (bool(r), r.ok, r.toggles, r.seconds, dev.sent))


SEED = ['zebra', 'hollow', 'tiger', 'glimpse', 'orbit', 'velvet', 'canyon', 'mystery', 'pulse', 'harbor', 'ripple',
        'saddle']                                          # invented for this file


def start(dev, clock):
    """the REAL runner.run() (target smoke) whose steps after the route are stood in for; returns (verdict, whether the
    scenarios ran)"""
    seen = {'smoke': False}

    class Ctx(runner.Ctx):
        def __init__(self, args):
            self.args, self.work, self.evidence = args, args.work, args.evidence
            self.stand = types.SimpleNamespace(seed_words=list(SEED))
            self.dev = dev
            self.dev.logcat_since = lambda t: [f'I/art: {detectors.CHECKJNI}']
            self.faults, self.measure, self.options = {}, {}, {}
            self.unlocked, self.evidence_n = False, 0

        def f1_before_install(self, *a, **kw):
            pass
        install = measure_without_probe = f1_after_measure = provision = measure_after = f1_before_install
        f6_before_install = f6_after_measure = f1_before_install

        def save_evidence(self, name, reply=None, screenshot=True):
            return name

        def write_text(self, name, body, xml=False):
            return name

        def write_verdict(self, v):
            seen['verdict'] = v
            return 'verdict captured'

    def smoke(ctx, sids):
        seen['smoke'] = True
        return [], []

    args = types.SimpleNamespace(work='/nonexistent', evidence='/nonexistent', target='smoke', scenarios=['S1'],
                                 run='r', ref='HEAD', apk='/a.apk', apk_sha256='0' * 64, emu_image='e',
                                 stand_image='s', harness_commit='c')
    a, b = on_clock(clock)
    with mock.patch.object(runner, 'Ctx', Ctx), mock.patch.object(runner, 'smoke', smoke), a, b:
        runner.run(args)
    return seen['verdict'], seen['smoke']


def route_and_toggles(dev):
    return [c for c in dev.sent if 'route' in c or c.startswith('svc ')]


class TestStart(unittest.TestCase):
    def test_a_start_whose_route_came_leaves_no_trace(self):
        """acceptance 2: one read, no toggle, no measurement beyond the one every session has, the scenarios run"""
        clock = Clock()
        dev = Wlan0(clock, by_itself=0)
        v, ran = start(dev, clock)
        self.assertEqual(([], ['seed_words_on_screens'], [ROUTES], True),
                         (v['errors'], sorted(v['measurements']), route_and_toggles(dev), ran))

    def test_a_start_without_the_route_is_cured_and_recorded(self):
        clock = Clock()
        v, ran = start(Wlan0(clock, cure=4), clock)
        self.assertEqual(([], [{'at': 'start', 'toggles': 1, 'seconds': 7.0, 'ok': True}], True),
                         (v['errors'], v['measurements'].get('wifi_reset'), ran))

    def test_a_start_never_cured_is_a_harness_error(self):
        clock = Clock()
        v, ran = start(Wlan0(clock), clock)
        self.assertEqual((['no IPv4 default route via 10.0.2.2 on wlan0 outside table main at the start: Wi-Fi turned '
                           'off and on 3 times'],
                          [{'at': 'start', 'toggles': 3, 'seconds': 99.0, 'ok': False}], False, 'error', 3),
                         (v['errors'], v['measurements'].get('wifi_reset'), ran, v['result'], v['exit']))


class RebootingWlan0(Wlan0):
    """Wlan0 that also reboots: no logcat, no process of the app, `boot_completed` after a recorded 30 s (README R1)
    that the stand-in clock does not count"""
    boot_mark = None

    def __init__(self, clock, **kw):
        super().__init__(clock, **kw)
        self.stopped_pids = set()

    def logcat_offset(self):
        return 0

    def logcat_since(self, off, end=None):
        return []

    def pids(self):
        return []

    def reboot(self):
        self.boot_mark = 0
        return 30.0


def reboot_ctx(dev):
    c = runner.Ctx.__new__(runner.Ctx)
    c.dev, c.options, c.allowlist_lines, c.measure = dev, {}, [], {}
    c.logcat_mark, c.logcat_hits = 0, []
    c.stand = types.SimpleNamespace(b=types.SimpleNamespace(settled=lambda: {}, wait_gone=lambda n: 0.0),
                                    f1={'w1_node': 'x'})
    return c


class TestReboot(unittest.TestCase):
    def reboot(self, **kw):
        clock = Clock()
        dev = RebootingWlan0(clock, **kw)
        c = reboot_ctx(dev)
        a, b = on_clock(clock)
        with a, b:
            c.reboot()
        return c, dev

    def test_the_wait_ends_when_the_real_route_comes(self):
        """the route comes by itself at the wait's third second: reads at 0, 1, 2 s (the broken table), at 3 s (the
        route), and the check after the wait — no toggle, no record"""
        c, dev = self.reboot(by_itself=3)
        self.assertEqual(([ROUTES] * 5, None, [{'boot_s': 30.0, 'b_noticed_s': 0.0}]),
                         (route_and_toggles(dev), c.measure.get('wifi_reset'), c.measure.get('reboots')))

    def test_no_route_after_the_wait_is_cured_and_recorded(self):
        """the wait reads once a second through its bound (reads at 0 … 30 s), the check after it reads once more, then
        the cure: read, off, 3 s, on, reads at +3, +5, +7 s — the route"""
        c, dev = self.reboot(cure=4)
        self.assertEqual((31 + 1 + 1 + 3, ['svc wifi disable', 'svc wifi enable'],
                          [{'at': 'reboot', 'toggles': 1, 'seconds': 7.0, 'ok': True}],
                          [{'boot_s': 30.0, 'b_noticed_s': 0.0}]),
                         (dev.sent.count(ROUTES), [x for x in dev.sent if x.startswith('svc ')],
                          c.measure.get('wifi_reset'), c.measure.get('reboots')))

    def test_a_reboot_never_cured_is_a_harness_error(self):
        clock = Clock()
        dev = RebootingWlan0(clock)
        c = reboot_ctx(dev)
        a, b = on_clock(clock)
        with a, b, self.assertRaises(HarnessError) as cm:
            c.reboot()
        self.assertEqual(('no IPv4 default route via 10.0.2.2 on wlan0 outside table main after the reboot: Wi-Fi turned '
                          'off and on 3 times', [{'at': 'reboot', 'toggles': 3, 'seconds': 99.0, 'ok': False}]),
                         (str(cm.exception), c.measure.get('wifi_reset')))


if __name__ == '__main__':
    unittest.main()
