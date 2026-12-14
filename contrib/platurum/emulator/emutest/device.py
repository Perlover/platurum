"""The device side, run INSIDE the emulator container (adb is local there; plan check N3: never on the host).

adb, run-as file access, the app's start and stop, the probe client, the cache wipes, overlays and their revert.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import time

ADB = '/opt/android/android-sdk/platform-tools/adb'
PKG = 'app.platurum.test.electrum'
ACTIVITY = f'{PKG}/org.kivy.android.PythonActivity'
APP_DIR = 'files/app'          # p4a extracts private.tar here (the app's cwd)
DATA_DIR = 'files/data'        # Electrum's user dir on Android
TESTKIT_DIR = f'{DATA_DIR}/testkit'
QML_CACHE = 'cache/qmlcache'   # Qt's disk cache under the app's cache dir (V11)
LOGCAT_HEADER = b'--------- beginning of '   # logcat's first line of a buffer (BR-563 item 2)
END_MARK = '__pemu_end__'      # BR-563 item 1: the last line of a run-as answer that ran to its end


class HarnessError(Exception):
    """the harness failed (exit 3): never a red scenario, never a survivor"""


def _q(arg: str) -> str:
    if "'" in arg:
        raise HarnessError(f'quote in a device command: {arg!r}')
    return arg


class Device:
    def __init__(self, raw_dir: str, logcat_path: str):
        # plan check N3: adb only inside the emulator container — on the host it could reach a phone the owner plugged in
        if not os.path.exists('/.dockerenv'):
            raise HarnessError('the device layer runs only inside the emulator container (no /.dockerenv here)')
        self.raw_dir = raw_dir
        self.logcat_path = logcat_path
        self.stopped_pids = set()
        self.boot_mark = None          # BR-563 item 3: the logcat offset of the last reboot's first header
        os.makedirs(raw_dir, exist_ok=True)

    # --- adb ---
    def adb(self, *args, data: bytes = None, timeout=60, check=True) -> bytes:
        r = subprocess.run([ADB, *args], input=data, capture_output=True, timeout=timeout)
        if check and r.returncode != 0:
            raise HarnessError(f'adb {" ".join(args)[:120]}: exit {r.returncode}: {r.stderr.decode(errors="replace")[:300]}')
        return r.stdout

    def shell(self, cmd: str, timeout=60, check=True) -> str:
        return self.adb('shell', cmd, timeout=timeout, check=check).decode(errors='replace').replace('\r', '')

    def runas(self, cmd: str, timeout=60, check=True) -> bytes:
        return self.adb('exec-out', f"run-as {PKG} sh -c '{_q(cmd)}'", timeout=timeout, check=check)

    def put(self, rel: str, data: bytes):
        """writes the app's file through run-as (stdin of `adb shell -T`: no terminal, the bytes as they are — measured:
        `adb exec-in` wrote nothing and exited 0), then checks the file's sha256 on the device"""
        d = os.path.dirname(rel)
        self.adb('shell', '-T', f"run-as {PKG} sh -c 'mkdir -p {_q(d)} && cat > {_q(rel)}.tmp && mv {_q(rel)}.tmp {_q(rel)}'",
                 data=data)
        got = self.runas(f'sha256sum {rel}').split(b' ')[0].decode(errors='replace')
        if got != hashlib.sha256(data).hexdigest():
            raise HarnessError(f'writing {rel} on the device failed (sha256 {got[:12]} != {hashlib.sha256(data).hexdigest()[:12]})')

    def get(self, rel: str):
        out = self.runas(f'if [ -f {rel} ]; then echo Y; cat {rel}; else echo N; fi')
        if out.startswith(b'N'):
            return None
        return out[2:]

    def exists(self, rel: str) -> bool:
        return self.runas(f'[ -e {rel} ] && echo Y || echo N').strip() == b'Y'

    # --- the app ---
    def pid(self):
        out = self.shell(f'pidof {PKG}', check=False).strip()
        return int(out.split()[0]) if out else None

    def force_stop(self):
        p = self.pid()
        if p:
            self.stopped_pids.add(p)
        self.shell(f'am force-stop {PKG}')
        for _ in range(50):
            if self.pid() is None:
                return
            time.sleep(0.2)
        raise HarnessError('the app did not stop')

    def start(self, timeout=60) -> int:
        self.shell(f'am start -n {ACTIVITY}')
        t0 = time.time()
        while time.time() - t0 < timeout:
            p = self.pid()
            if p:
                return p
            time.sleep(0.5)
        raise HarnessError('the app did not start')

    def wipe_caches(self, py_targets=()) -> dict:
        """before every start after an overlay or a revert (plan v1 P4, E12): the bytecode cache of each overlaid
        module and Qt's QML disk cache; returns how many files each wipe removed"""
        counts = {}
        for target in py_targets:
            d, stem = os.path.split(target)
            pat = f'{APP_DIR}/{d}/__pycache__/{stem[:-3]}.*.pyc'
            n = int(self.runas(f'n=0; for f in {pat}; do [ -e "$f" ] && rm -f "$f" && n=$((n+1)); done; echo $n').strip() or 0)
            counts[target] = n
        n = self.runas(f'if [ -d {QML_CACHE} ]; then find {QML_CACHE} -type f | wc -l; rm -rf {QML_CACHE}; else echo 0; fi')
        counts['qmlcache'] = int(n.strip() or 0)
        return counts

    def qml_cache_files(self) -> int:
        n = self.runas(f'if [ -d {QML_CACHE} ]; then find {QML_CACHE} -type f | wc -l; else echo 0; fi')
        return int(n.strip() or 0)

    def app_log_name(self, pid: int):
        out = self.runas(f'find {DATA_DIR} -name "electrum_log_*_{pid}.log" -o -name "electrum_log_*_{pid}_*.log"')
        names = sorted(x for x in out.decode(errors='replace').split('\n') if x.strip())
        return names[-1] if names else None

    def app_log(self, pid: int) -> list:
        name = self.app_log_name(pid)
        if not name:
            return []
        return (self.get(name) or b'').decode(errors='replace').split('\n')

    def app_log_sizes(self) -> dict:
        """{name: bytes} of every log file the app's processes wrote (BR-553: by name, not by pid — a pid is used again
        after a reboot, and a scenario may start the app several times). BR-563 item 1: `adb exec-out` passes no exit code
        of the command it runs (a refused `run-as` answers on stdout and exits 0 — fixtures/runas-refused.txt), so the
        answer must end in END_MARK, else a harness error; no files dir (right after `pm clear`) is a lawful {}"""
        out = self.runas(f'for f in $(find {DATA_DIR} -name "electrum_log_*.log" 2>/dev/null); do echo "$(wc -c < $f) $f"; '
                         f'done; echo {END_MARK}', check=False).decode(errors='replace')
        lines = out.replace('\r', '').rstrip('\n').split('\n')
        if not lines or lines[-1] != END_MARK:
            raise HarnessError(f'run-as failed reading the app\'s logs: {out.strip()[:200]!r}')
        return {p[1]: int(p[0]) for p in (l.split() for l in lines[:-1]) if len(p) == 2 and p[0].isdigit()}

    def app_log_since(self, sizes: dict) -> list:
        """the lines of every log file beyond `sizes` (an app_log_sizes() of before), file after file: a file that was
        not there is read whole; a line that was not finished then is read again from its beginning. BR-563 item 1: no
        log file at all while a process of the app lives is a harness error (the app always writes one: its detectors
        would be blind)"""
        now = self.app_log_sizes()
        if not now and self.pids():
            raise HarnessError('no log file of the app while it runs: the app\'s logs read as none')
        out = []
        for name, size in sorted(now.items()):
            if size == sizes.get(name):
                continue
            body = self.get(name) or b''
            at = min(sizes.get(name, 0), len(body))
            out += body[body.rfind(b'\n', 0, at) + 1:].decode(errors='replace').split('\n')
        return out

    def pids(self) -> list:
        """every live process of the package: the app and its `:<name>` processes (`:channelwatch`)"""
        out = self.shell('ps -A -o PID,NAME', check=False)
        main = self.pid()
        got = [main] if main else []
        for line in out.split('\n'):
            p = line.split()
            if len(p) == 2 and p[0].isdigit() and (p[1] == PKG or p[1].startswith(PKG + ':')):
                got.append(int(p[0]))
        return sorted(set(got))

    def stop_all(self) -> list:
        """Ф7 (plan v2 Р1 п. 1): every process of the package registered as the harness's (its death is no crash), then
        `am force-stop` until none lives; returns the pids"""
        alive = self.pids()
        self.stopped_pids.update(alive)
        self.shell(f'am force-stop {PKG}')
        for _ in range(50):
            if not self.pids():
                return alive
            time.sleep(0.2)
        raise HarnessError(f'a process of the app outlived `am force-stop`: {self.pids()}')

    def clear_data(self):
        """Ф7 (plan v2 Р1 п. 3): `pm clear` — the app's data and its files gone (the shared storage stays)"""
        out = self.shell(f'pm clear {PKG}', timeout=120, check=False).strip()
        if out.split('\n')[-1].strip() != 'Success':
            raise HarnessError(f'pm clear: {out[:200]!r}')
        time.sleep(3)          # the clear removes the app's task asynchronously (restore.start_new_phone)
        left = self.runas(f'ls -A files 2>/dev/null; echo {END_MARK}', check=False).decode(errors='replace').split()
        if not left or left[-1] != END_MARK or left[:-1]:
            raise HarnessError(f'pm clear left the app\'s files: {left[:6]}')

    # --- a reboot of the device inside a session (BR-553 D9; measured, README R1–R4: `adb reboot` returns, the device
    # goes and comes back, the emulator's process lives on, the app's files stay, no lock screen; `adb logcat` dies, a new
    # one begins with the new boot's first line) ---
    def boot_id(self) -> str:
        return self.shell('cat /proc/sys/kernel/random/boot_id', check=False).strip()

    def reboot(self, timeout=180, logcat_bound=30) -> float:
        """reboots the device and waits for its boot_completed, under another boot id; the logcat goes on in the same
        file. Returns the seconds it took. BR-563 item 2: a new `adb logcat` must live and have written the new boot's
        first header (`--------- beginning of`) at or after the offset it started at, within `logcat_bound` s, else a
        harness error (the detectors of the rest of the session would read nothing); that header's offset is
        `boot_mark` (item 3: the shutdown's tail ends there)"""
        before, t0 = self.boot_id(), time.time()
        self.adb('reboot', timeout=60)
        while time.time() - t0 < timeout:
            time.sleep(2)
            try:
                now = self.boot_id()
                if now and now != before and self.shell('getprop sys.boot_completed', check=False).strip() == '1':
                    took = round(time.time() - t0, 1)
                    self.boot_mark = self._new_logcat(logcat_bound)
                    return took
            except subprocess.TimeoutExpired:
                pass
        raise HarnessError(f'the device did not come back from `adb reboot` within {timeout} s')

    def _new_logcat(self, bound) -> int:
        start = self.logcat_offset()
        with open(self.logcat_path, 'ab') as f:
            self.logcat = subprocess.Popen([ADB, 'logcat', '-v', 'threadtime'], stdout=f,
                                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < bound:
            if self.logcat.poll() is not None:
                break
            with open(self.logcat_path, 'rb') as f:
                f.seek(start)
                at = f.read().find(LOGCAT_HEADER)
            if at >= 0:
                return start + at
            time.sleep(0.5)
        alive = self.logcat.poll() is None
        raise HarnessError(f'no live `adb logcat` of the new boot within {bound} s of the reboot (process '
                           f'{"alive" if alive else "gone"}, no «{LOGCAT_HEADER.decode()}» after offset {start})')

    def logcat_offset(self) -> int:
        try:
            return os.path.getsize(self.logcat_path)
        except FileNotFoundError:
            return 0

    def logcat_since(self, offset: int, end: int = None) -> list:
        """the session's logcat from `offset` to the end of the file, or to `end`"""
        with open(self.logcat_path, 'rb') as f:
            f.seek(offset)
            body = f.read() if end is None else f.read(max(0, end - offset))
            return body.decode(errors='replace').split('\n')

    # --- input (real Android input, plan v1 P3) ---
    def tap(self, x: float, y: float):
        self.shell(f'input tap {int(round(x))} {int(round(y))}')

    def input_text(self, text: str):
        if not re.fullmatch(r'[A-Za-z0-9]+', text):
            raise HarnessError('input_text takes letters and digits only')
        self.shell(f'input text {text}')

    def keyevent(self, code: str):
        self.shell(f'input keyevent {code}')

    def screenshot(self, path: str):
        """`adb exec-out screencap -p` (a FLAG_SECURE window comes out black; the runner photographs neither a secure
        window nor a screen whose text the redaction masked — runner.Ctx.save_evidence)"""
        with open(path, 'wb') as f:
            f.write(self.adb('exec-out', 'screencap -p', timeout=30, check=False))

    def uia_dump(self) -> str:
        self.shell('rm -f /sdcard/uia.xml', check=False)
        self.shell('timeout 30 uiautomator dump /sdcard/uia.xml', timeout=40, check=False)
        return self.shell('cat /sdcard/uia.xml', check=False)


class Probe:
    """the client of the probe's file protocol (testkit/probe.py)"""

    def __init__(self, dev: Device):
        self.dev = dev
        self.seq = int(time.time() * 1000) % 10**9

    def call(self, cmd: str, timeout=20.0, **args) -> dict:
        self.seq += 1
        seq = self.seq
        body = json.dumps({'cmd': cmd, **args}).encode()
        tmp = f'{TESTKIT_DIR}/cmd/.{seq}.tmp'
        self.dev.adb('shell', '-T', f"run-as {PKG} sh -c 'cat > {tmp} && mv {tmp} {TESTKIT_DIR}/cmd/{seq}.json'", data=body)
        out = f'{TESTKIT_DIR}/out/{seq}.json'
        t0 = time.time()
        while time.time() - t0 < timeout:
            b = self.dev.get(out)
            if b:
                try:
                    reply = json.loads(b)
                except ValueError:
                    time.sleep(0.2)
                    continue
                self.dev.runas(f'rm -f {out}')
                with open(os.path.join(self.dev.raw_dir, f'{seq}-{cmd}.json'), 'wb') as f:
                    f.write(b)
                if not reply.get('ok'):
                    raise HarnessError(f'probe {cmd}: {reply.get("error")}')
                return reply
            time.sleep(0.3)
        raise HarnessError(f'probe {cmd}: no answer in {timeout:.0f}s (the build carries no probe, or its gates refused)')

    def wait_ready(self, timeout=90.0) -> dict:
        """the probe answers once the app started it (its dirs exist only after the gates)"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.dev.exists(f'{TESTKIT_DIR}/cmd'):
                return self.call('hello', timeout=max(5.0, timeout - (time.time() - t0)))
            time.sleep(1)
        raise HarnessError('the probe did not start (no build probe, or a gate refused: see the app log "testkit refused")')

    def tree(self) -> dict:
        return self.call('tree')


# --- the tree ---
def items(reply: dict) -> list:
    return (reply.get('result') or {}).get('items', [])


def subtree(its: list, idx: int) -> list:
    d = its[idx]['depth']
    out = []
    for it in its[idx + 1:]:
        if it['depth'] <= d:
            break
        out.append(it)
    return out


def ancestors(its: list, idx: int) -> list:
    out = []
    d = its[idx]['depth']
    for it in reversed(its[:idx]):
        if it['depth'] < d:
            out.append(it)
            d = it['depth']
    return out


def find(its: list, *, name=None, text=None, cls=None, visible_only=True) -> list:
    out = []
    for i, it in enumerate(its):
        if visible_only and it.get('opacity', 1) <= 0.01:
            continue
        if name is not None and it.get('name') != name:
            continue
        if text is not None and it.get('text') != text:
            continue
        if cls is not None and cls not in it.get('class', ''):
            continue
        out.append(i)
    return out


def center(it: dict):
    x, y, w, h = it['rect']
    return x + w / 2, y + h / 2


class Mapper:
    """scene coordinates -> the physical pixels `adb input tap` takes: (scene + window position) * dpr + correction;
    the correction is measured once per session by a tap on an inert item (plan v1 P3, V5)"""

    def __init__(self, window: dict):
        self.x = window['x']
        self.y = window['y']
        self.dpr = window['dpr']
        self.dx = 0.0
        self.dy = 0.0

    def physical(self, sx, sy):
        return (sx + self.x) * self.dpr + self.dx, (sy + self.y) * self.dpr + self.dy


WIFI_ROUTES = 'ip -4 route show table all'
WIFI_DEFAULT = ['default', 'via', '10.0.2.2', 'dev', 'wlan0']      # the emulator's router is wlan0's IPv4 gateway


def wifi_route_ok(dev: Device) -> bool:
    """BR-580: wlan0's IPv4 default route is in place — a line of `ip -4 route show table all` that starts
    `default via 10.0.2.2 dev wlan0` in a table other than main (Android routes the app through wlan0's own netd table;
    its number or name is not relied on; `ip` leaves main unnamed). The kernel's `10.0.2.0/24 … proto kernel` line in
    main, which this read accepted before, comes back with the address alone: when the image's DHCP client and
    Android's race, netd's remove-and-add of the address flushes wlan0's table and the default route's add fails, so a
    session keeps that line with no route at all (fixtures/wifi-route-failed-before.txt)"""
    for line in dev.shell(WIFI_ROUTES, check=False).split('\n'):
        w = line.split()
        if w[:len(WIFI_DEFAULT)] != WIFI_DEFAULT:
            continue
        table = w[w.index('table') + 1] if 'table' in w[:-1] else 'main'
        if table != 'main':
            return True
    return False


class WifiReset:
    """wifi_reset's answer, true when wlan0's route is in place at its end; `toggles`: how many times Wi-Fi was turned
    off and on (none when the route was there at the first read), `seconds`: from the first read to the answer"""
    __slots__ = ('ok', 'toggles', 'seconds')

    def __init__(self, ok: bool, toggles: int, seconds: float):
        self.ok, self.toggles, self.seconds = ok, toggles, seconds

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return f'WifiReset(ok={self.ok}, toggles={self.toggles}, seconds={self.seconds})'


def wifi_reset(dev: Device, tries=3) -> WifiReset:
    """a start where DHCP left wlan0 without its IPv4 default route (crash-v56-426's wifi-reset.sh, ported; BR-580: the
    route wifi_route_ok reads): Wi-Fi off, a pause, on, then the route awaited; `tries` times at most"""
    t0 = time.time()
    toggles = 0

    def answer(ok):
        return WifiReset(ok, toggles, round(time.time() - t0, 1))
    for _ in range(tries):
        if wifi_route_ok(dev):
            return answer(True)
        dev.shell('svc wifi disable', check=False)
        time.sleep(3)
        dev.shell('svc wifi enable', check=False)
        toggles += 1
        for _ in range(15):
            if wifi_route_ok(dev):
                return answer(True)
            time.sleep(2)
    return answer(wifi_route_ok(dev))


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()
