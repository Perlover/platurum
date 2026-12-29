import asyncio
import math
import re
import queue
import time
import os
import sys
import html
import inspect
import shutil
import threading
import weakref
from collections import deque
from functools import partial
from typing import TYPE_CHECKING, Set, List, Optional, Callable

from PyQt6.QtCore import (pyqtSlot, pyqtSignal, pyqtProperty, QObject, QT_VERSION_STR, PYQT_VERSION_STR,
                          qInstallMessageHandler, QEvent, QTimer, QSortFilterProxyModel, Qt, QUrl)
from PyQt6.QtGui import QGuiApplication, QColor, QIcon
from PyQt6.QtQml import qmlRegisterType, QQmlApplicationEngine, QQmlComponent, QQmlEngine
from PyQt6.QtQuick import QQuickWindow

import electrum
from electrum import version, constants, platform
from electrum.i18n import _
from electrum.logging import (Logger, get_logger, read_recent_logs, log_for_sharing,
                              what_identifies_us_in_logs, log_sharing_key, mark_secrets_in_full_log,
                              FULL_LOG_MARK_PRIVATE_KEY, FULL_LOG_MARK_PRIVATE_KEYS, FULL_LOG_MARK_LNURL,
                              FULL_LOG_MARK_LNURL_SECRET, FULL_LOG_MARK_PASSWORD)
from electrum.bip21 import BITCOIN_BIP21_URI_SCHEME, LIGHTNING_URI_SCHEME
from electrum.base_crash_reporter import BaseCrashReporter, EarlyExceptionsQueue
from electrum.network import Network
from electrum.plugin import run_hook
from electrum.gui.common_qt.util import get_font_id, break_qt_network
from electrum.util import profiler, register_callback, get_asyncio_loop, resource_path
from electrum.lnurl import SUPPORTED_LNURL_SCHEMES, LNURL_AUTH_SCHEME, LNURLError, LNURLServerError

from .qeconfig import QEConfig
from .qenews import QENews
from .qedaemon import QEDaemon
from .qenetwork import QENetwork
from .qewallet import QEWallet
from .qechannelbackup import QEChannelBackup
from .qeqr import QEQRParser, QEQRImageProvider, QEQRImageProviderHelper, QEQRExactImageProvider
from .qebitcoin import QEBitcoin
from .qefx import QEFX
from .qetxfinalizer import QETxFinalizer, QETxRbfFeeBumper, QETxCpfpFeeBumper, QETxCanceller, QETxSweepFinalizer, FeeSlider
from .qeinvoice import QEInvoice, QEInvoiceParser
from .qepiresolver import QEPIResolver
from .qerequestdetails import QERequestDetails
from .qelnurlauth import QELnurlAuth
from .qeofferpay import QEOfferPay
from .qelnurlpay import QELnurlPay
from .qetypes import QEAmount, QEBytes
from .qeaddressdetails import QEAddressDetails
from .qetxdetails import QETxDetails
from .qechannelopener import QEChannelOpener
from .qechannelrestore import QEChannelBackupRestore, QESavedStateChoice
from .qelnpaymentdetails import QELnPaymentDetails
from .qechanneldetails import QEChannelDetails
from .qeswaphelper import QESwapHelper
from .qewizard import QENewWalletWizard, QEServerConnectWizard, QETermsOfUseWizard
from .qemodelfilter import QEFilterProxyModel
from .qebip39recovery import QEBip39RecoveryListModel
from .qebiometrics import QEBiometrics
from .qeversioninfo import QEVersionInfo

if TYPE_CHECKING:
    from electrum.simple_config import SimpleConfig
    from electrum.wallet import Abstract_Wallet
    from electrum.daemon import Daemon
    from electrum.plugin import Plugins


def make_android_hide(activity) -> Callable[[int], None]:
    """Platurum: the hide of Qt's sticky launch splash for LaunchSplash: QtActivityBase.hideSplashScreen(int)
    fades the splash out over `duration_ms` (0 removes it at once); Qt posts it to the Android UI thread itself."""
    def hide(duration_ms: int) -> None:
        activity.hideSplashScreen(duration_ms)
    return hide


# None off Android: no launch splash to hide (ElectrumGui._watch_launch_splash then does nothing)
android_hide_splash = None  # type: Optional[Callable[[int], None]]

if platform.is_android():
    from jnius import autoclass, cast
    from android import activity, permissions

    jpythonActivity = autoclass('org.kivy.android.PythonActivity').mActivity
    android_hide_splash = make_android_hide(jpythonActivity)
    jHfc = autoclass('android.view.HapticFeedbackConstants')
    jString = autoclass('java.lang.String')
    jIntent = autoclass('android.content.Intent')
    jview = jpythonActivity.getWindow().getDecorView()
    systemSdkVersion = autoclass('android.os.Build$VERSION').SDK_INT

notification = None


# System bars of Android without edge-to-edge (below Android 15), see QEAppController.setSystemBarColors.
def _color_to_jint(color: str) -> int:
    """A color as text (QML color: '#rrggbb' or '#aarrggbb') -> the ARGB int of android.graphics.Color
    (a Java int is signed: opaque colors are negative)."""
    argb = QColor(color).rgba()
    return argb - (1 << 32) if argb >= (1 << 31) else argb


def _with_flags(flags: int, mask: int, on: bool) -> int:
    """`flags` with the bits of `mask` set (on) or cleared (off), the others kept."""
    return (flags | mask) if on else (flags & ~mask)


# _android_paint_system_bars and _android_restore_system_bars run on the Android UI thread
# (android.runnable.run_on_ui_thread); the helpers below are called from them. They are module level functions:
# run_on_ui_thread keeps one Runnable per function object for the life of the process.
def _android_set_light_bars(window, light: bool) -> None:
    """Dark icons on both bars (light bars) or light icons, as Qt writes them (QtDisplayManager.setStatusBarColorHint,
    setNavigationBarColorHint)."""
    if systemSdkVersion >= 30:
        controller = window.getInsetsController()
        if controller is not None:
            jWindowInsetsController = autoclass('android.view.WindowInsetsController')
            mask = (jWindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | jWindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS)
            controller.setSystemBarsAppearance(mask if light else 0, mask)
    else:
        jView = autoclass('android.view.View')
        mask = jView.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | jView.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        decor_view = window.getDecorView()
        decor_view.setSystemUiVisibility(_with_flags(decor_view.getSystemUiVisibility(), mask, light))


def _android_window_for_bar_colors():
    jLayoutParams = autoclass('android.view.WindowManager$LayoutParams')
    window = jpythonActivity.getWindow()
    window.clearFlags(jLayoutParams.FLAG_TRANSLUCENT_STATUS | jLayoutParams.FLAG_TRANSLUCENT_NAVIGATION)
    window.addFlags(jLayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS)
    return window


def _android_paint_system_bars(status_bar: int, navigation_bar: int, light_bars: bool) -> None:
    window = _android_window_for_bar_colors()
    window.setStatusBarColor(status_bar)
    window.setNavigationBarColor(navigation_bar)
    _android_set_light_bars(window, light_bars)


def _android_theme_color(attr: int) -> int:
    # as QtDisplayManager.resolveColorAttribute
    jTypedValue = autoclass('android.util.TypedValue')
    value = jTypedValue()
    theme = jpythonActivity.getTheme()
    if theme.resolveAttribute(attr, value, True):
        if value.resourceId != 0:
            return jpythonActivity.getResources().getColor(value.resourceId, theme)
        if jTypedValue.TYPE_FIRST_COLOR_INT <= value.type <= jTypedValue.TYPE_LAST_COLOR_INT:
            return value.data
    return -1


def _android_restore_system_bars() -> None:
    """The bars as Qt sets them at start (QtActivityDelegateBase.handleUiModeChange): the colors of the activity
    theme, the icons by the night mode of the system."""
    jAttr = autoclass('android.R$attr')
    jConfiguration = autoclass('android.content.res.Configuration')
    window = _android_window_for_bar_colors()
    window.setStatusBarColor(_android_theme_color(jAttr.statusBarColor))
    window.setNavigationBarColor(_android_theme_color(jAttr.navigationBarColor))
    night = jpythonActivity.getResources().getConfiguration().uiMode & jConfiguration.UI_MODE_NIGHT_MASK
    _android_set_light_bars(window, night == jConfiguration.UI_MODE_NIGHT_NO)


# Platurum (BR-767, BR-743): a file for "Share" is written twice: into Downloads, where it is the person's, and into a copy
# of the app's own, which is what the other app is given (org.electrum.share.SharedFile reads it out). A file manager told
# to «Replace» the file in Downloads deletes it first and copies what it was given afterwards: given the file in Downloads
# itself, it had nothing left to copy.
SHARED_COPIES_KEPT = 3  # the newest, the one being made included
SHARED_COPY_MAX_AGE = 24 * 60 * 60  # s
_SHARED_COPY_NAME = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9._-]{0,119}')  # as SharedFile.java


class _SavedFile:
    """What _save_chunks_to_downloads has made."""

    def __init__(self, uri, copy: Optional[str]):
        self.uri = uri  # of the file in Downloads: a Java object, see _detach_thread_from_java
        self.copy = copy  # the path of the copy to share; None: it could not be made


def _shared_files_dir(name: str) -> str:
    """cache/shared/<name> of the app: 'copies' (each in a directory of its own) or 'unfinished' (see _note_unfinished)"""
    return os.path.join(jpythonActivity.getCacheDir().getAbsolutePath(), 'shared', name)


def _save_text_to_downloads(filename: str, text: str, each=iter) -> _SavedFile:
    """Creates a text file in the public Downloads folder (android 10+), and the copy of it that can be shared."""
    return _save_chunks_to_downloads(filename, (text.encode('utf-8'),), each)


def _save_chunks_to_downloads(filename: str, chunks, each=iter) -> _SavedFile:
    """As _save_text_to_downloads, for a text given in parts (utf-8 bytes), so that a big file is never one string.
    What is written goes through `each`, part by part. If it fails, or `chunks` or `each` raises, no file is left there and no
    copy; only the copy may fail alone.
    Until it is whole the file is pending: Android shows it to no other app. A note of it is kept meanwhile, for an
    app that is killed before the end (_drop_unfinished_downloads)."""
    _sweep_shared_copies(keep=SHARED_COPIES_KEPT - 1)
    jMediaDownloads = autoclass('android.provider.MediaStore$Downloads')
    jContentValues = autoclass('android.content.ContentValues')
    jInteger = autoclass('java.lang.Integer')  # (pyjnius finds no ContentValues.put for a bare int)
    values = jContentValues()
    values.put('_display_name', filename)
    values.put('mime_type', 'text/plain')
    values.put('is_pending', jInteger(1))
    resolver = jpythonActivity.getContentResolver()
    uri = resolver.insert(jMediaDownloads.EXTERNAL_CONTENT_URI, values)
    if uri is None:
        raise Exception('could not create the file in Downloads')
    note = copy = None
    try:
        note = _note_unfinished(uri.toString())
        size = 0
        pfd = resolver.openFileDescriptor(uri, 'w')
        with os.fdopen(pfd.detachFd(), 'wb') as f:
            for chunk in each(chunks):
                f.write(chunk)
                size += len(chunk)
        copy = _copy_for_sharing(resolver, uri, filename, size, each)
        whole = jContentValues()
        whole.put('is_pending', jInteger(0))
        if resolver.update(uri, whole, None, None) != 1:
            raise Exception('could not finish the file in Downloads')
    except BaseException:
        if _drop_saved_file(_SavedFile(uri, copy)) and note is not None:
            _remove_file(note)
        raise
    _remove_file(note)  # (after the file is published or deleted; a note left behind harms neither)
    return _SavedFile(uri, copy)


def _copy_for_sharing(resolver, uri, filename: str, size: int, each) -> Optional[str]:
    """The path of a copy of the file just written to `uri`, read back from there. None: it could not be made, which
    is no reason to lose the file. Only a cancel is raised."""
    directory = None
    try:
        if not _SHARED_COPY_NAME.fullmatch(filename):
            raise Exception(f'not a name for a shared file: {filename!r}')
        directory = os.path.join(_shared_files_dir('copies'), os.urandom(16).hex())
        os.makedirs(directory)
        copy = os.path.join(directory, filename)
        pfd = resolver.openFileDescriptor(uri, 'r')
        with os.fdopen(pfd.detachFd(), 'rb') as source, open(copy, 'xb') as f:
            for part in each(iter(partial(source.read, 1_000_000), b'')):
                f.write(part)
        copied = os.path.getsize(copy)
        if copied != size:
            raise Exception(f'the copy has {copied} bytes of {size}')
        return copy
    except BaseException as e:
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
        if isinstance(e, _LogRunCancelled) or not isinstance(e, Exception):
            raise
        get_logger(__name__).exception('failed to make the copy of a file to share')
        return None


def _drop_saved_file(saved: _SavedFile) -> bool:
    """Deletes what _save_chunks_to_downloads made: the file in Downloads and its copy. Never raises. False: Android failed
    to delete the file."""
    if saved.copy is not None:
        shutil.rmtree(os.path.dirname(saved.copy), ignore_errors=True)
    try:
        jpythonActivity.getContentResolver().delete(saved.uri, None, None)
        return True
    except Exception:
        get_logger(__name__).exception('failed to delete a file from Downloads')
        return False


def _remove_file(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _sweep_shared_copies(keep: int = SHARED_COPIES_KEPT) -> None:
    """Deletes the copies made for "Share", but for the `keep` newest that are not older than a day (nor, after the clock
    was set back, newer than a day from now). An app that is reading one reads on to its end. Never raises."""
    try:
        copies = []
        try:
            with os.scandir(_shared_files_dir('copies')) as entries:
                for entry in entries:
                    try:
                        copies.append((entry.stat(follow_symlinks=False).st_mtime, entry.path))
                    except FileNotFoundError:  # the thread of a log has just deleted it
                        pass
        except FileNotFoundError:  # nothing was ever shared
            return
        now = time.time()
        copies.sort(key=lambda copy: abs(now - copy[0]))  # (made before the clock was set back: not newer than the new ones)
        for n, (made, path) in enumerate(copies):
            if n >= keep or abs(now - made) > SHARED_COPY_MAX_AGE:
                shutil.rmtree(path, ignore_errors=True)
    except Exception:
        get_logger(__name__).exception('failed to delete old copies of shared files')


def _note_unfinished(uri: str) -> str:
    """Notes that the file at `uri` is not whole yet: the path of the note."""
    directory = _shared_files_dir('unfinished')
    os.makedirs(directory, exist_ok=True)
    note = os.path.join(directory, os.urandom(16).hex())
    with open(note, 'x', encoding='ascii') as f:
        f.write(uri)
    return note


def _drop_unfinished_downloads() -> None:
    """At the start of the app: deletes from Downloads the files that an earlier process was killed over. Only while a file is
    pending: one that was finished is the person's, whatever a note says. When Android fails to, the note stays, and it is asked
    again at each start. Never raises."""
    try:
        try:
            names = os.listdir(_shared_files_dir('unfinished'))
        except FileNotFoundError:
            return
        for name in names:
            note = os.path.join(_shared_files_dir('unfinished'), name)
            try:
                with open(note, encoding='ascii', errors='replace') as f:
                    uri = f.read(200)
                if re.fullmatch(r'content://media/[a-z0-9_-]+/downloads/[0-9]+', uri):
                    jUri = autoclass('android.net.Uri')
                    jpythonActivity.getContentResolver().delete(jUri.parse(uri), 'is_pending=1', None)
                _remove_file(note)
            except Exception:
                get_logger(__name__).exception('failed to delete an unfinished file from Downloads')
    except Exception:
        get_logger(__name__).exception('failed to look for unfinished files')


def _detach_thread_from_java() -> None:
    """Called by a thread that used Java, as the last thing it does: a thread that ends attached to the VM aborts the
    app (as qesaf.Documents.thread_done). By then the thread must hold no Java object any more, not in an argument, a
    local or the traceback of an exception either: pyjnius attaches the thread again to let go of one (LocalRef)."""
    try:
        import jnius
        jnius.detach()
    except Exception:
        pass


# Platurum (BR-95): "Share full log file". _collect_routing_log is the collector of the test builds of Electrum
# (branch routing-test-build-pruned-flood, 9e9418a87), ported as it was (what it returns; see its docstring for what it
# holds in memory): the lines about lightning payments, from the end of the newest 15 log files.
def _collect_routing_log(
    log_dir: str, *,
    max_files: int = 15,
    max_read_per_file: int = 8_000_000,
    max_output: int = 6_000_000,
) -> str:
    """returns the lines about lightning payments, from the end of the newest logs.

    The one difference from the collector of the test builds: the lines that can no longer be in the last
    `max_output` characters are dropped while the files are read, instead of being all kept until the end. What is
    returned is the same text, character for character; only less is held in memory on the way.
    """
    import glob
    pattern = re.compile('|'.join(re.escape(p) for p in (
        'UPDATE_FAIL_HTLC', 'error reported by', 'report ', 'pay_to_node', 'pay_invoice', 'trying split',
        'rejecting route', 'payment failure', 'Giving up', 'gossip_db status', 'suggest_split',
        'requesting channel graph', 'Received ', 'Deleting ', 'ignoring its channel range',
        'sent htlc', 'htlc failed', 'htlc succeeded', 'found a path', 'applied channel update',
        'path finding with the penalties', 'no path found within the fee budget', 'within the budget.',
        'is likely offline',
        'on gossip', 'gossip backlog', 'lost all gossip peers', 'query_short_channel_ids timed out',
        'woken up in the background', 'node announcements with an invalid signature', 'no gossip from our peers',
        'does not respond. disconnecting', 'gossip sync tick failed',
        'liquidity hints of earlier sessions', 'the liquidity hints', 'pausing gossip', 'resuming gossip', 'chain tip')))
    files = sorted(glob.glob(os.path.join(log_dir, '*.log*')), key=os.path.getmtime, reverse=True)[:max_files]
    lines = deque()  # oldest first
    kept = 0  # characters in `lines`
    for fn in reversed(files):
        try:
            with open(fn, 'rb') as f:
                size = os.path.getsize(fn)
                if size > max_read_per_file:
                    f.seek(size - max_read_per_file)
                    f.readline()  # skip the partial line
                data = f.read()
        except OSError:
            continue
        for i, line in enumerate(data.decode('utf-8', 'replace').splitlines(keepends=True)):
            if pattern.search(line):
                lines.append(line)
                kept += len(line)
                # a line is dropped only while what stays is still longer than `max_output`: the cut below is then
                # made all the same, and it takes the same last characters (not for a limit of 0 or less, which
                # the cut below reads in its own way)
                while max_output > 0 and kept - len(lines[0]) > max_output:
                    kept -= len(lines.popleft())
            if i % 2000 == 0:
                time.sleep(0.001)  # let the GUI thread run
    text = ''.join(lines)
    if len(text) > max_output:
        text = text[-max_output:]
        text = text[text.find('\n') + 1:]  # start at a whole line
    return text or f'no matching log lines yet (log dir: {log_dir})'


FULL_LOG_HEADER = (
    'Platurum full log. NOT anonymised: addresses, transactions, amounts, nodes, channels, invoices, links, servers '
    'and the names of the wallets are as the app logged them.\n'
    'Cut out, and marked where it was: private keys ' + f'({FULL_LOG_MARK_PRIVATE_KEY}, {FULL_LOG_MARK_PRIVATE_KEYS}), '
    'every LNURL link (lnurl1..., lnurlw://..., and the path of the web links the LNURL code logs) '
    f'({FULL_LOG_MARK_LNURL}), the k1 values of LNURL ({FULL_LOG_MARK_LNURL_SECRET}), the password of a proxy '
    f'({FULL_LOG_MARK_PASSWORD}).\n'
    '===== Part 1 of 2: the lines about Lightning payments and gossip, from the newest 15 log files '
    '(they may be repeated in Part 2) =====\n')
FULL_LOG_SEPARATOR = '===== Part 2 of 2: the end of the whole log, every line =====\n'
FULL_LOG_CHUNK_SIZE = 1_000_000  # characters that go through mark_secrets_in_full_log at a time
FULL_LOG_SHORT_PART = 45_000  # characters of each part that are shared as plain text below android 10


def _whole_lines(text: str, size: int):
    """`text` in parts of about `size` characters, each ending at the end of a line."""
    start = 0
    while start < len(text):
        end = text.find('\n', start + size)
        end = len(text) if end < 0 else end + 1
        yield text[start:end]
        start = end


class _FullLog:
    """The file of "Share full log file", kept as utf-8 parts: it is never one string (a log of 26 MB with a single
    wide character in it would take four times as much memory as a string)."""

    def __init__(self):
        self.part1 = []  # type: List[bytes]
        self.part2 = []  # type: List[bytes]

    @staticmethod
    def _add(part: List[bytes], text: str, between_parts: Callable[[], None]) -> None:
        if text and not text.endswith('\n'):
            text += '\n'
        for lines in _whole_lines(text, FULL_LOG_CHUNK_SIZE):
            part.append(mark_secrets_in_full_log(lines).encode('utf-8'))
            between_parts()

    def chunks(self):
        yield FULL_LOG_HEADER.encode('utf-8')
        yield from self.part1
        yield FULL_LOG_SEPARATOR.encode('utf-8')
        yield from self.part2

    @staticmethod
    def _end(part: List[bytes], size: int) -> str:
        """The last `size` characters of a part at most, from the start of a line. When no line starts in them (the
        last line alone is longer), they are the end of that line: a part is never left out."""
        text = ''
        for chunk in reversed(part):
            text = chunk.decode('utf-8') + text
            if len(text) > size:
                text = text[-size:]
                start = text.find('\n') + 1
                return text[start:] if start < len(text) else text
        return text

    def short_text(self) -> str:
        """Where no file can be shared: the header and the end of both parts."""
        return (FULL_LOG_HEADER + self._end(self.part1, FULL_LOG_SHORT_PART)
                + FULL_LOG_SEPARATOR + self._end(self.part2, FULL_LOG_SHORT_PART))


def _let_others_run() -> None:
    time.sleep(0.001)  # let the GUI thread run


def _collect_full_log(config: 'SimpleConfig', *, max_size: int,
                      between_parts: Callable[[], None] = _let_others_run) -> Optional[_FullLog]:
    """Reads the logs for "Share full log file" (to be called in a thread: the files can be big). None: no log.
    Part 1 is what the test builds of Electrum saved; part 2 is the end of the log that "Share log file" reads,
    with every line. Only what mark_secrets_in_full_log cuts out is changed.
    between_parts is called often on the way; what it raises ends the work."""
    full_log = _FullLog()
    full_log._add(full_log.part1, _collect_routing_log(os.path.join(config.path, 'logs')), between_parts)
    end_of_log = read_recent_logs(config, max_size=max_size)
    if not end_of_log:
        return None
    full_log._add(full_log.part2, end_of_log, between_parts)
    return full_log


class _LogRunCancelled(Exception):
    """The window of a _LogRun was closed before its file was ready."""


class _LogRun:
    """Platurum (BR-733): one run of "Share log file" or of "Share full log file": one consent, at most one file. It is
    made, cancelled and handed over on the GUI thread (QEAppController._start_log_run); in between a thread of its own
    collects the log and writes the file (QEAppController._make_log_file)."""

    def __init__(self, *, window: Optional[QObject], title: str, filename: str,
                 collect: Callable[[Callable[[], None]], object], save: Callable[[str, object, Callable], object],
                 short_text: Callable[[object], str]):
        self.window = window  # the window that says the log is being collected; closing it cancels the run
        self.title = title  # of the system "Share"
        self.filename = filename
        self.collect = collect  # (is given what to call between the parts of its work) -> the log, falsy: there is none
        # (name of the file, the log, `each`: what the parts of the file go through) -> the new file in Downloads (_SavedFile).
        # (`each` is given, not kept in it: a run that holds itself would live until the garbage collector comes)
        self.save = save
        self.short_text = short_text  # of the log, for where no file can be shared
        self.cancelled = False  # written by the GUI thread only
        self.cancel = None  # type: Optional[Callable[[_LogRun], None]]  # QEAppController._cancel_log_run
        # what the thread made: one of the three
        self.message = ''  # why there is nothing to share
        self.text = None  # type: Optional[str]
        # holds a Java object: made on the thread, taken out of here by the GUI thread (_on_full_log_ready)
        self.saved = None  # type: Optional[_SavedFile]

    def on_window_gone(self) -> None:
        """The slot of the window: it closes, or it is destroyed. Platurum (BR-755): a method of the run, never a function
        made for the window. PyQt holds the object of a method weakly; a function it holds itself and shows to the garbage
        collector as held by the window. One that led to the run, and so back to the window, was garbage as soon as nothing
        else held the run: the collector emptied it, the window, still alive in Qt, called it as it was destroyed, and the
        process crashed."""
        self.cancel(self)

    def between_parts(self) -> None:
        """The thread calls this often: the GUI thread gets its turn, and a run that was cancelled ends here."""
        _let_others_run()
        if self.cancelled:
            raise _LogRunCancelled()

    def each(self, chunks):
        for chunk in chunks:
            self.between_parts()
            yield chunk


def _share_file(saved: _SavedFile, title: str) -> None:
    """The system "Share" with the copy of the file (saved.copy), never the file in Downloads."""
    directory, name = os.path.split(saved.copy)
    address = f'content://{jpythonActivity.getPackageName()}.sharedfile/{os.path.basename(directory)}/{name}'
    uri = autoclass('android.net.Uri').parse(address)
    sendIntent = jIntent()
    sendIntent.setAction(jIntent.ACTION_SEND)
    sendIntent.setType('text/plain')
    sendIntent.putExtra(jIntent.EXTRA_STREAM, cast('android.os.Parcelable', uri))
    # Android grants the addresses of the ClipData, not the one of EXTRA_STREAM; createChooser takes it, with the flag, from
    # the intent as it is by then
    sendIntent.setClipData(autoclass('android.content.ClipData').newRawUri(None, uri))
    sendIntent.addFlags(jIntent.FLAG_GRANT_READ_URI_PERMISSION)
    it = jIntent.createChooser(sendIntent, cast('java.lang.CharSequence', jString(title)))
    it.addFlags(jIntent.FLAG_GRANT_READ_URI_PERMISSION)
    jpythonActivity.startActivity(it)


def _plain_for_log(text: str) -> str:
    """Platurum (BR-101): the text of a notification as the log keeps it — every amount a plain number. On the screen
    an amount is grouped with non-breaking spaces between its digits (SimpleConfig.format_amount, BR-31); off the
    screen (the log goes out with "Share log file") the owner's rule is a plain number: '1 50 000 000 sat' is logged as
    '150000000 sat'. Only a non-breaking space between two digits goes; the space before the unit and every other
    character stay. Platurum (BR-138): the invisible direction marks of a right-to-left language (U+200E, U+200F, and
    the isolate U+2066-U+2069 around an amount) are dropped too: the log keeps plain text."""
    return re.sub(r'[\u200e\u200f\u2066-\u2069]', '', re.sub(r'(?<=\d) (?=\d)', '', text))


def _notification_icon() -> str:
    """the large icon of a system notification"""
    if os.name == 'nt':
        return ""  # plyer wants image to be in .ico format on Windows
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "icons", "platurum_notification_large.png",
    )


class _AppStateSource:
    """Platurum (BR-160, track front-state plan v1 + edits E1-E12 of its check): the one source of the application state
    for the Python consumers — they follow it by follow_application_state, never by applicationStateChanged itself.

    Why: Qt's Android screen follows applicationStateChanged with a slot connected at the platform's start, before every
    Python slot (qandroidplatformscreen.cpp, QAndroidPlatformScreen::applicationStateChanged), and that slot flushes the
    queued window-system events (qandroidplatformwindow.cpp: QWindowSystemInterface::flushWindowSystemEvents). A launch
    intent to the app in front (a tap on its own notification, the launcher) pauses and resumes the activity within
    milliseconds: Qt handles the Active inside the emission of the Inactive, whose Python slots then run last with a
    stale argument — Inactive while Qt holds Active (measured on the emulator, step 0 of the track, on 32370500c). The
    same flush gives the mirror, a stale Active while Qt holds Inactive or Suspended (a leave right after a return).

    So the argument is ignored: the source reads the state of the application it follows (Qt stores the state before
    it emits) and hands it to the followers only when it differs from the last one it handed, in the order they
    followed (today's order of the connections). A bound Python method is held weakly (WeakMethod: PyQt's connection to
    a bound method did not keep its object either), any other callable strongly (a function, a lambda, a builtin bound
    method such as list.append, which WeakMethod refuses); a follower is skipped once its QObject is deleted. A follower
    that raises is logged and the next ones still get the state (before, the exception reached sys.excepthook: the
    crash window). A newer state handed from inside a follower's call ends the older delivery (a guard: no follower is
    known to run Qt's events)."""

    def __init__(self, app):
        self._app = weakref.ref(app)  # the value of a WeakKeyDictionary keyed by the app: never the app itself
        self._followers = []  # [callable returning the slot, or None once it is gone]
        self._last = app.applicationState()
        self._generation = 0
        app.applicationStateChanged.connect(self._on_state_changed)

    def add(self, slot) -> None:
        if inspect.ismethod(slot):  # a bound Python method (every follower today): weakly
            self._followers.append(weakref.WeakMethod(slot))
        else:  # a function, a lambda, a builtin bound method (list.append, a C++ slot): WeakMethod refuses it
            self._followers.append(lambda: slot)

    def _on_state_changed(self, _stale_or_not) -> None:
        app = self._app()
        if app is None:
            return
        state = app.applicationState()
        if state == self._last:
            return
        self._last = state
        self._generation += 1
        generation = self._generation
        for ref in list(self._followers):
            if self._generation != generation:
                return  # the followers left have been handed a newer state already
            slot = ref()
            if slot is None or _is_deleted(getattr(slot, '__self__', None)):
                self._followers.remove(ref)
                continue
            try:
                slot(state)
            except Exception:
                _app_state_logger.exception('a follower of the application state failed')


_app_state_logger = get_logger('gui.qml.qeapp.app_state')
_APP_STATE_SOURCES = weakref.WeakKeyDictionary()  # QGuiApplication -> _AppStateSource


def _is_deleted(obj) -> bool:
    from PyQt6 import sip
    return isinstance(obj, sip.simplewrapper) and sip.isdeleted(obj)


def follow_application_state(slot) -> bool:
    """Platurum (BR-160): `slot(state)` is called on the GUI thread with each new state of the application, as Qt holds
    it (_AppStateSource). The source is the one of qeapp.QGuiApplication.instance(). The current state is NOT handed at
    registration: a follower that needs it reads it itself (as the factories do). Under a bare QCoreApplication (no
    application state) nothing is followed: False."""
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication):
        return False
    source = _APP_STATE_SOURCES.get(app)
    if source is None:
        source = _APP_STATE_SOURCES[app] = _AppStateSource(app)
    source.add(slot)
    return True


class WalletFilesOnLeave(Logger):
    """Platurum (BR-654, track labels plan v2 Р2 + E1): when the app leaves the screen (Suspended; Hidden — on Android only
    a service sets it), first `left_screen()` on the GUI thread (AppController.leftScreen: a page saves what is being
    typed, e.g. an open label field of the transaction page, as on Back), then every loaded wallet with changes not yet in
    its file is written: after Home Android freezes the process within seconds and kills it without a word (Recents, an
    update, the system) — the wallet's own stop never runs then. Best effort: Qt hands Suspended over asynchronously and
    stops its dispatchers soon after, so the write is as early as the state reaches Python. Inactive (the shade, a dialog
    over the app) writes nothing. A wallet whose write fails is logged, the others are written; a wallet without a file
    (db.storage None) has nothing to write.
    The write runs on the asyncio thread (review A 2 of round 1): that thread updates a wallet in synchronous chunks of
    several steps (add_transaction, a channel's update), each step under db.lock alone — a write from another thread
    could catch such a chunk half done; on the asyncio thread it runs between two chunks. The GUI thread waits for it
    WAIT_S at most (then logs; the write still runs when the asyncio thread gets to it). No running loop (shutdown), or
    called on the asyncio thread itself: written in place — no chunk of that thread can be under way then."""

    LEFT = (Qt.ApplicationState.ApplicationSuspended, Qt.ApplicationState.ApplicationHidden)
    WAIT_S = 2.0  # s: the GUI thread's bound on its wait for the write on the asyncio thread

    def __init__(self, *, wallets: Callable[[], list], left_screen: Callable[[], None]):
        Logger.__init__(self)
        self._wallets = wallets
        self._left_screen = left_screen

    def on_application_state(self, state) -> None:
        if state not in self.LEFT:
            return
        try:
            self._left_screen()
        except Exception:
            self.logger.exception('left screen: a page could not save what was being typed')
        wallets = list(self._wallets())
        self._on_the_asyncio_thread(partial(self._write, wallets))

    def _on_the_asyncio_thread(self, write: Callable[[], None]) -> None:
        try:
            loop = get_asyncio_loop()
        except Exception:
            loop = None
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if loop is None or running is loop or not loop.is_running():
            write()
            return
        done = threading.Event()

        def on_loop():
            try:
                write()
            finally:
                done.set()
        try:
            loop.call_soon_threadsafe(on_loop)
        except RuntimeError:  # the loop closed meanwhile: no chunk of it can be under way
            write()
            return
        if not done.wait(self.WAIT_S):
            self.logger.warning(f'left screen: the asyncio thread has not written the wallets within {self.WAIT_S} s; '
                                f'it writes them when it gets to it')

    def _write(self, wallets: list) -> None:
        for wallet in wallets:
            try:
                db = wallet.db
                if db.storage is None or not db.modified():
                    continue
                t0 = time.monotonic()
                wallet.save_db()
                self.logger.info(f'left screen: {wallet.diagnostic_name()} written in {int((time.monotonic() - t0) * 1000)} ms')
            except Exception:
                self.logger.exception('left screen: a wallet file could not be written')


class IncomingChannelNotifier(Logger):
    """Platurum (BR-78, plan v2 R7'; BR-259 plan v2 Р-О): a system notification for a channel another node opened to a
    loaded wallet, while the app is not in front. Its input is the event 'channel_backup_incoming' (wallet, channel id,
    saved) that the wallet's channel backup (qechannelbackup.py) sends once the first round holding a NEW incoming
    channel ended (a channel absent from the package of the round before; the first round after a load is the baseline);
    `saved`: every ticked file holds it. The text says whether the backup was written. Runs on the asyncio thread (a
    plain callback, util.py trigger_callback): in the background Qt's GUI thread is stopped
    (QT_BLOCK_EVENT_LOOPS_WHEN_SUSPENDED), so nothing that goes through it runs before the user comes back.

    in_front is written on the GUI thread (the state source, follow_application_state — BR-160; Inactive and Suspended
    arrive before Qt stops, O2) and read here. One notification per channel per process: a channel enters _notified
    only once its notification was posted (edit E11), so an event that came while the app was in front, or without the
    permission, does not keep a later event of the same channel from notifying. The pause of the peers (BR-141) makes
    no new channel, so it sends no event here.
    """

    NOTIFICATION_ID = 1  # not 0: a notification of a transaction (QEAppController.doNotify) does not replace it

    def __init__(self, post: Callable[[str], bool]):
        Logger.__init__(self)
        self._post = post  # posts the system notification (on the asyncio thread); True when it was posted
        self._lock = threading.Lock()
        self._notified = set()  # type: Set[bytes]
        self.in_front = True

    def on_application_state(self, state) -> None:
        self.in_front = state == Qt.ApplicationState.ApplicationActive

    @staticmethod
    def text_for(wallet, saved: bool) -> str:
        if saved:
            return _('Another node opened a channel to your wallet “{}”. The channel backup is updated.',
                     context='ChannelBackup').format(wallet.basename())
        return _('Another node opened a channel to your wallet “{}”. Its backup is not saved yet: open the wallet.',
                 context='ChannelBackup').format(wallet.basename())

    def on_incoming_backup(self, wallet, channel_id: bytes, saved: bool) -> None:
        try:
            if self.in_front:
                return
            with self._lock:
                if channel_id in self._notified:
                    return
            if self._post(self.text_for(wallet, bool(saved))):
                with self._lock:
                    self._notified.add(channel_id)
        except Exception:
            self.logger.exception('could not notify about an incoming channel')


def start_incoming_channel_notifier(post: Callable[[str], bool]) -> IncomingChannelNotifier:
    """the notifier, registered for the event 'channel_backup_incoming' and following the application state.
    util.register_callback keeps a WEAK reference: the caller keeps the notifier (QEAppController: an attribute), else it
    is gone after the next garbage collection (plan check v2, N15)."""
    notifier = IncomingChannelNotifier(post)
    register_callback(notifier.on_incoming_backup, ['channel_backup_incoming'])
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):  # (a bare QCoreApplication has no application state)
        notifier.on_application_state(QGuiApplication.applicationState())
        follow_application_state(notifier.on_application_state)  # BR-160: never the signal's argument
    return notifier


def _android_notifications_off(nm, package_name: str) -> str:
    """Platurum (BR-151, as BR-146 R2 in ChannelWatchJobService.postPenaltyNotification): why a notification of the app
    would not be shown — '' when it would. Off: the app's notifications (NotificationManager.areNotificationsEnabled;
    on Android 13+ also while POST_NOTIFICATIONS is not granted), or only the app's notification channel (its id is
    the package name, _notify_android) turned off by the user (importance IMPORTANCE_NONE). No channel yet: shown —
    _notify_android creates it with IMPORTANCE_DEFAULT."""
    if not nm.areNotificationsEnabled():
        return 'notifications of the app are off'
    channel = nm.getNotificationChannel(package_name)
    if channel is not None and channel.getImportance() == autoclass('android.app.NotificationManager').IMPORTANCE_NONE:
        return 'the notification channel of the app is off'
    return ''


# Platurum (BR-161, track tx-pair plan v2 R1): the ids of the background posts of new transactions — not 0 (the app in
# front: doNotify, also the log's messages), 1 (an incoming channel), 2 (the payment hold), 3 (the channel watch)
TX_NOTIFICATION_IDS = tuple(range(100, 110))


def _free_tx_notification_id(nm) -> int:
    """the id of the next background post of new transactions, chosen by the shade, not by a counter (a new process sees
    the entries an earlier one left): the first of TX_NOTIFICATION_IDS the app does not show now
    (NotificationManager.getActiveNotifications, API 23: the app's own notifications only); all of them shown: the one
    posted first (getPostTime; a tie: the lower id)"""
    return _free_notification_id(nm, TX_NOTIFICATION_IDS)


def _free_notification_id(nm, ids) -> int:
    """(BR-302, check-v2 E3: the rule of _free_tx_notification_id for any circle of ids)"""
    shown = {}  # id -> its post time
    for sbn in nm.getActiveNotifications():
        nid = sbn.getId()
        if nid in ids:
            shown[nid] = min(sbn.getPostTime(), shown.get(nid, sbn.getPostTime()))
    for nid in ids:
        if nid not in shown:
            return nid
    return min(shown, key=lambda nid: (shown[nid], nid))


class TxNotifier(Logger):
    """Platurum (BR-108, plan v1 R1-R4 + edits E1, E2, E7 of its check): the one owner of the notifications of new
    transactions. Runs on the asyncio thread (a plain callback of the event 'new_transaction'), so it works while Qt's
    GUI thread is stopped in the background (measured: plan v1, acceptance 0 (a)/(b)).

    The wallet stage is the one QEWallet had: a list per wallet, a tick every TICK s while the list is not empty, no
    batch while the wallet syncs (it waits), one batch per RATE_LIMIT s per wallet; a batch becomes the messages of
    wallet.get_user_notifications_for_new_txns. A tx is in a batch once (BR-715): the opening of a channel adds its
    funding tx to the wallet twice in a row, unsigned, then signed (LNWallet._open_channel_coroutine), and both events
    wait here — it was told twice, the second time a RATE_LIMIT later. Each message takes one route, chosen when its
    batch is made:
    - in front, or not on Android: handed to Qt (to_front: a queued signal to QEAppController.on_wallet_usernotify —
      the app's queue, the request of POST_NOTIFICATIONS, the snackbar and the system notification, as before);
    - in the background on Android: the background queue — the first message at once, then one per RATE_LIMIT s (as the
      app's queue spaces them). A message leaves it by exactly one path: in front by then -> handed to Qt; else posted
      (post_background, an entry of its own: BR-161); not shown (notifications or their channel off, no permission) or
      failed -> handed to Qt, which runs it when the app is back in front.
    When the app leaves, the messages still waiting in the app's queue come back here (take_back, BR-162).
    in_front is written on the GUI thread (the state source, follow_application_state — BR-160: Active only) and read
    here. Nothing is stored: the lists live in this process.

    Track hold-outgoing (BR-167, plan v2 + edits of its check v2 and the coordinator's E2, E3, E7): it is also the one
    announcer of a Lightning payment received to a request of a wallet (the event 'request_status', PR_PAID, on the
    asyncio thread, inline before the fulfil: nothing escapes into it), once per (wallet, request) for the life of the
    process (_announced, filled first). The amount is the total received, read inside the event. Android only:
    - the app seen (Active, or Inactive: the shade or a dialog over it) and the request's page shown (PaymentHold.shows):
      nothing more — the page shows Paid;
    - the app seen, another screen: handed to Qt (to_front, the app's queue), once;
    - the app away: posted in an entry of its own (post_background) at once — not through the queue of the
      transactions nor its spacing; two posts of the circle of ids are POST_SPACING apart (_free_tx_notification_id
      reads the shade, which a post reaches asynchronously); not shown or failed -> handed to Qt."""

    TICK = 0.5  # seconds, as QEWallet's notification_timer was
    RATE_LIMIT = 20  # seconds, as the wallet stage and the app's queue (QEAppController.on_notification_timer)
    POST_SPACING = 1  # seconds between two posts into the circle of ids (check v2 of hold-outgoing, E6)

    def __init__(self, *, to_front: Callable[[object, str], None], post_background: Callable[[str], bool],
                 is_android: Callable[[], bool], now: Callable[[], float] = time.time,
                 shows: Optional[Callable[[object, str], bool]] = None,
                 held: Optional[Callable[[object, str], Optional[str]]] = None):
        Logger.__init__(self)
        self._to_front = to_front  # thread-safe: the GUI thread runs it, at once or when it runs again
        # BR-665 (track send-outcome plan v2 D4): the hold of a tx's notice (None / 'pending' / 'quiet'); default: the
        # wallet's QEWallet registry (QEWallet.notice_state_of). Called on the asyncio thread with this notifier's lock
        # held: it must be thread-safe and never call back into the notifier (the registry reads under its own lock,
        # which never calls out)
        self._held = held
        self._post_background = post_background  # True when the notification was posted
        self._is_android = is_android
        self._now = now
        self._lock = threading.Lock()
        # per wallet: [pending transactions, time of its last batch, handle of its next tick]; weak keys: a wallet
        # that is gone leaves no entry (edit E7)
        self._wallets = weakref.WeakKeyDictionary()
        self._background = []  # [(wallet, message)] waiting for the background post
        self._background_last = 0
        self._background_handle = None
        self.in_front = True
        # BR-167: the app is seen (Active or Inactive, the coordinator's E7); the received payments announced, per wallet
        # (weak keys); the Lightning posts waiting for their spacing; when the circle was last posted into
        self.seen = True
        self._shows = shows
        self._announced = weakref.WeakKeyDictionary()
        self._ln_waiting = []  # [(wallet, key, message)]
        self._ln_handle = None
        self._circle_last = 0.0
        self._ln_failed = False

    def on_application_state(self, state) -> None:
        self.in_front = state == Qt.ApplicationState.ApplicationActive
        self.seen = state in (Qt.ApplicationState.ApplicationActive, Qt.ApplicationState.ApplicationInactive)

    def on_request_status(self, wallet, key, status) -> None:
        """BR-167: the event 'request_status', on the asyncio thread, inline in the HTLC switch before the fulfil:
        the filter and the amount are read here; nothing escapes into the emitter"""
        try:
            self._on_request_status(wallet, key, status)
            self._ln_failed = False
        except Exception as e:
            if not self._ln_failed:
                self._ln_failed = True
                self.logger.warning(f'could not announce a received payment: {type(e).__name__}: {e}')

    def _on_request_status(self, wallet, key, status) -> None:
        from electrum.invoices import PR_PAID
        from electrum.lnutil import RECEIVED
        from electrum.util import bfh
        if status != PR_PAID or not self._is_android():
            return
        lnworker = getattr(wallet, 'lnworker', None)
        req = wallet.get_request(key)
        if lnworker is None or req is None or not req.is_lightning():
            return
        payment_hash = bfh(key)
        if lnworker.get_payment_status(payment_hash, direction=RECEIVED) != PR_PAID:
            return  # paid on-chain: announced as a transaction
        with self._lock:
            keys = self._announced.setdefault(wallet, set())
            if key in keys:
                return
            keys.add(key)
        received_msat = lnworker.get_payment_mpp_amount_msat(payment_hash)  # what the history shows (E4)
        if received_msat is None:
            asked = req.get_amount_msat()
            received_msat = asked if isinstance(asked, int) else None
        from decimal import Decimal
        amount = (wallet.config.format_amount_and_units(Decimal(received_msat) / 1000) if received_msat is not None
                  else '?')
        message = _('Payment received: {}').format(amount)
        self.logger.info('a Lightning payment received')  # no amount here; the message is logged plain where it goes
        if self.seen:
            if self._page_shows(wallet, key):
                return  # the page shows Paid (the coordinator's E3)
            self._to_front(wallet, message)
            return
        with self._lock:
            self._ln_waiting.append((wallet, key, message))
            if self._ln_handle is None:
                self._ln_handle = asyncio.get_running_loop().call_soon(self._ln_tick)

    def _page_shows(self, wallet, key) -> bool:
        try:
            if self._shows is not None:
                return bool(self._shows(wallet, key))
            from .qepaymenthold import PaymentHold
            hold = PaymentHold.instance()
            return hold is not None and hold.shows(wallet, key)
        except Exception:
            return False

    def _ln_tick(self) -> None:
        item, wait = None, 0.0
        with self._lock:
            self._ln_handle = None
            now = self._now()
            if self._ln_waiting:
                wait = self._circle_last + self.POST_SPACING - now
                if wait <= 0:
                    item = self._ln_waiting.pop(0)
        try:
            if item is not None:
                self._deliver_received(*item)
        except Exception:
            self.logger.exception('could not announce a received payment in the background')
        finally:
            with self._lock:
                if self._ln_waiting and self._ln_handle is None:
                    self._ln_handle = asyncio.get_running_loop().call_later(
                        max(wait, 0.0) if item is None else self.POST_SPACING, self._ln_tick)

    def _deliver_received(self, wallet, key, message: str) -> None:
        if self.seen:  # back in front before its post: as an event seen in front
            if not self._page_shows(wallet, key):
                self._to_front(wallet, message)
            return
        try:
            posted = self._post_background(message)
        except Exception:
            self.logger.exception('could not post the notification of a received payment')
            posted = False
        if posted:
            with self._lock:
                self._circle_last = self._now()
            self.logger.info('a received payment announced in the background')
        else:
            self.logger.info('a received payment not announced in the background, kept for the app in front')
            self._to_front(wallet, message)

    def on_new_transaction(self, wallet, tx) -> None:
        """the event, on the asyncio thread, inline in adb.add_transaction under adb.lock: only queue and schedule
        (edit E1); nothing escapes into the emitter"""
        try:
            loop = asyncio.get_running_loop()
            with self._lock:
                entry = self._wallets.get(wallet)
                if entry is None:
                    entry = self._wallets[wallet] = [[], 0, None]
                entry[0].append(tx)
                if entry[2] is None:
                    entry[2] = loop.call_later(self.TICK, self._wallet_tick, wallet)
        except Exception:
            self.logger.exception('could not queue the notification of a new transaction')

    def _wallet_tick(self, wallet) -> None:
        with self._lock:
            entry = self._wallets.get(wallet)
            if entry is None:
                return
            entry[2] = None  # cleared first: a failure below never leaves the wallet without ticks (edit E2)
        try:
            self._wallet_batch(wallet, entry)
        except Exception:
            self.logger.exception('could not notify about new transactions')  # this batch is lost, as before
        finally:
            with self._lock:
                if self._wallets.get(wallet) is entry and entry[0] and entry[2] is None:
                    entry[2] = asyncio.get_running_loop().call_later(self.TICK, self._wallet_tick, wallet)

    def _wallet_batch(self, wallet, entry) -> None:
        taskgroup = wallet.taskgroup
        if taskgroup is None or taskgroup.joined:
            # stopped (Abstract_Wallet.stop sets None; then is_up_to_date may still say True) or never started
            # (offline: never up to date) — the wallet leaves no entry (edit E7)
            with self._lock:
                self._wallets.pop(wallet, None)
            self.logger.info(f'new transactions not notified: the wallet is stopped ({len(entry[0])})')
            return
        if not wallet.is_up_to_date():
            return  # no notifications while syncing: the list waits
        now = self._now()
        with self._lock:
            if entry[1] + self.RATE_LIMIT > now:
                return
            # BR-665 (plan v2 D4 + E1 of its second check): the tx a payment window broadcast and still shows — 'pending'
            # waits here (the window has not shown its outcome yet), 'quiet' is dropped (the window's green line was its
            # notice); a released hold is a tx as any other. Only the others make this batch; a batch with none of them
            # takes no RATE_LIMIT slot. (Lock order: this lock, then the registry's, which never calls out.)
            waiting, txns, quiet = [], [], 0
            for tx in self._once_each(entry[0]):
                state = self._notice_state(wallet, tx)
                if state == 'pending':
                    waiting.append(tx)
                elif state == 'quiet':
                    quiet += 1
                else:
                    txns.append(tx)
            entry[0] = waiting
            if not txns:
                if quiet:
                    self.logger.info(f'new transactions not notified: shown by their payment window ({quiet})')
                return
            entry[1] = now
        if quiet:
            self.logger.info(f'new transactions not notified: shown by their payment window ({quiet})')
        self.logger.info('notifying about new transactions')
        for message in wallet.get_user_notifications_for_new_txns(txns):
            self._route(wallet, message)

    @staticmethod
    def _once_each(txns) -> list:
        """Platurum (BR-715): one entry per txid, the last one that came, in the order of the first; a tx without a txid
        stays as it is"""
        by_id = {}
        for tx in txns:
            try:
                key = tx.txid()
            except Exception:
                key = None
            by_id[key or id(tx)] = tx
        return list(by_id.values())

    def _notice_state(self, wallet, tx) -> Optional[str]:
        try:
            txid = tx.txid()
            if not txid:
                return None
            if self._held is not None:
                return self._held(wallet, txid)
            qewallet = QEWallet.getInstanceFor(wallet)
            return qewallet.notice_state_of(txid) if qewallet is not None else None
        except Exception:
            self.logger.exception('could not read the hold of a notice')
            return None  # announced: a notice too many, never one lost

    def _route(self, wallet, message: str) -> None:
        if self.in_front or not self._is_android():
            self._to_front(wallet, message)
            return
        with self._lock:
            self._background.append((wallet, message))
            if self._background_handle is None:
                self._background_handle = asyncio.get_running_loop().call_soon(self._background_tick)

    def _background_tick(self) -> None:
        item = None
        with self._lock:
            self._background_handle = None
            now = self._now()
            if (self._background and self._background_last + self.RATE_LIMIT <= now
                    and self._circle_last + self.POST_SPACING <= now):
                self._background_last = now
                item = self._background.pop(0)
        try:
            if item is not None:
                self._deliver_in_background(*item)
        except Exception:
            self.logger.exception('could not notify about new transactions in the background')
        finally:
            with self._lock:
                if self._background and self._background_handle is None:
                    self._background_handle = asyncio.get_running_loop().call_later(self.TICK, self._background_tick)

    def _deliver_in_background(self, wallet, message: str) -> None:
        if self.in_front:
            self._to_front(wallet, message)
            return
        try:
            posted = self._post_background(message)
        except Exception:
            self.logger.exception('could not post the notification of new transactions')
            posted = False
        if posted:
            with self._lock:
                self._circle_last = self._now()  # (BR-167: a received payment's post keeps its spacing to this one)
            self.logger.info(f'notified in the background: {_plain_for_log(message)!r}')
        else:
            self.logger.info(f'not notified in the background, kept for the app in front: {_plain_for_log(message)!r}')
            self._to_front(wallet, message)

    def take_back(self, items, last_post_time: float) -> None:
        """Platurum (BR-162, track tx-pair plan v2 R2): on the GUI thread, when the app leaves (Qt stops, this thread does
        not): the messages still waiting in the app's queue join the background queue — at its head, in the app queue's
        order — and the background queue's RATE_LIMIT counts from the app's last post (last_post_time), so each one is
        posted when due, not at the return. With no tick pending it raises (no event loop, a closed one) before anything
        changed, and the caller keeps them; with a tick already pending on a loop that stopped (only at quit) the items
        join a queue that never runs — lost with the process, as the app's queue was (review of tx-pair, F3)."""
        with self._lock:
            if self._background_handle is None:
                self._background_handle = get_asyncio_loop().call_soon_threadsafe(self._background_tick)
            self._background[0:0] = list(items)
            self._background_last = max(self._background_last, last_post_time)


def start_tx_notifier(*, to_front: Callable[[object, str], None], post_background: Callable[[str], bool],
                      is_android: Callable[[], bool]) -> TxNotifier:
    """the notifier of new transactions, registered for the event 'new_transaction' and following the application
    state. No event loop, jnius or daemon is touched here (edit E5): the cells that build the real QEAppController
    without a loop (test_qml_intent_inbox, test_qml_full_log) guard it. The registry of events keeps a WEAK reference:
    the caller keeps the notifier."""
    notifier = TxNotifier(to_front=to_front, post_background=post_background, is_android=is_android)
    register_callback(notifier.on_new_transaction, ['new_transaction'])
    register_callback(notifier.on_request_status, ['request_status'])  # BR-167
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):  # (a bare QCoreApplication has no application state)
        notifier.on_application_state(QGuiApplication.applicationState())
        follow_application_state(notifier.on_application_state)  # BR-160: never the signal's argument
    return notifier


# Platurum (BR-302, track state-restore-ui-2, plan v2 D9′ + check-v2 E3): the background posts of «close it yourself from the
# saved state» take an id of their own circle (4…9: free beside 0–3 and TX_NOTIFICATION_IDS), so a second post never hides
# the first; two posts of the circle are POST_SPACING apart (the shade reports a post asynchronously)
SAVED_STATE_NOTIFICATION_IDS = tuple(range(4, 10))


class SavedStateNotifier(Logger):
    """Platurum (BR-302, plan v2 D9′, F-c, F-d; check-v2 E3, E5): tells the person what a deadline or retry run of «close it
    yourself from the saved state» did — the core's event 'saved_state' (wallet, channel id, SavedStateOutcome), fired after
    every such run on the asyncio thread (the person's own «Close now» fires none: its window shows the outcome).

    Kinds: published → «closed from the saved copy», once per (wallet, txid); not accepted by the network → once per
    (wallet, txid); a refusal → «not closed: {reason}» once per (wallet, channel, code) for the life of the process, EXCEPT
    the TRANSIENT codes (a page line only). Every code not listed as transient wakes — a future code too (an unknown code
    is named, never hidden). A new process tells again once: the condition still needs the person.
    Route: the app in front, or not Android → to_front (the app's queue: the in-app message); away on Android → the
    background post (post_background, an id of SAVED_STATE_NOTIFICATION_IDS), at most one per POST_SPACING s; not shown
    (notifications off) → to_front, which shows it when the app is back. in_front is written on the GUI thread
    (follow_application_state) and read here. Nothing is stored."""

    TRANSIENT = frozenset({'our_network', 'map_not_loaded', 'attempt_old', 'attempt_error', 'in_progress', 'stopping',
                           'not_due', 'no_choice', 'reachable', 'sync', 'published', 'not_backup', 'none'})
    POST_SPACING = 1  # seconds

    def __init__(self, *, to_front: Callable[[object, str], None], post_background: Callable[[str], bool],
                 is_android: Callable[[], bool], now: Callable[[], float] = time.time):
        Logger.__init__(self)
        self._to_front = to_front
        self._post_background = post_background
        self._is_android = is_android
        self._now = now
        self._lock = threading.Lock()
        self._told = weakref.WeakKeyDictionary()  # wallet -> {key}
        self._waiting = []  # [(wallet, message)] for the background post
        self._handle = None
        self._last_post = 0.0
        self.in_front = True

    def on_application_state(self, state) -> None:
        self.in_front = state == Qt.ApplicationState.ApplicationActive

    @staticmethod
    def classify(channel_id: bytes, outcome, *, choice_deadline: Optional[int] = None) -> Optional[tuple]:
        """(kind, dedupe key) or None (nothing to tell). fix1 (review A A4): a refusal's key carries the deadline of the
        choice it refused — a NEW choice (a new deadline) that fails again is told again"""
        if outcome is None:
            return None
        if outcome.published:
            return 'sent', ('txid', outcome.txid)
        if outcome.state == 'not_accepted':
            return 'not_accepted', ('not_accepted', outcome.txid)
        code = outcome.refusal
        if code is None or code in SavedStateNotifier.TRANSIENT:
            return None
        return 'refused', ('code', bytes(channel_id), code, choice_deadline)

    @staticmethod
    def entry_facts(wallet, channel_id: bytes) -> tuple:
        """(the waiting choice's deadline or None, the trigger of the run just noted or None) — the core writes its
        `auto` note right before the event"""
        try:
            summary = wallet.lnworker.saved_state_summary(bytes(channel_id)) or {}
        except Exception:
            summary = {}
        choice, auto = summary.get('choice') or {}, summary.get('auto') or {}
        deadline = choice.get('deadline_ts')
        return (int(deadline) if deadline is not None else None), auto.get('trigger')

    @staticmethod
    def text_for(wallet, channel_id: bytes, kind: str, code: Optional[str], trigger: Optional[str] = None) -> str:
        from .qechanneldetails import deadline_reason_text, from_state_reason_text, from_state_sent_text
        lw = getattr(wallet, 'lnworker', None)
        cb = lw.channel_backups.get(bytes(channel_id)) if lw is not None else None
        node = ''
        if cb is not None:
            try:
                node = lw.lnpeermgr.get_node_alias(cb.node_id) or ''
            except Exception:
                node = ''
            node = node or bytes(cb.node_id).hex()[:16]
        name = wallet.basename()
        if kind == 'sent':
            # fix1 (review B B6): what comes next — when the funds can be taken, and that the wallet takes them while open
            delay = int(cb.cb.remote_delay) if cb is not None else 0
            return _('Wallet “{wallet}”: the channel with {node} is being closed from the saved copy. {details} The wallet '
                     'takes your part while it is open: open it then.', context='ChannelBackup').format(
                wallet=name, node=node, details=from_state_sent_text(delay))
        if kind == 'not_accepted':
            # fix1 (review B B6): signed and sent, but the network refused it — the channel is not closed yet
            return _('Wallet “{wallet}”: the closing transaction of the channel with {node} from the saved copy is signed, '
                     'but the network has not accepted it yet. The wallet sends it again each time it is opened.',
                     context='ChannelBackup').format(wallet=name, node=node)
        if trigger == 'retry':
            # fix1 (review B B3): a resend of a commitment already published (the person's «Close now» or a past
            # deadline) — no wait is involved: the person's texts
            reason = from_state_reason_text(code, node)
        else:
            try:
                up_to_date = wallet.is_up_to_date()
            except Exception:
                up_to_date = False
            reason = deadline_reason_text(code, node, up_to_date=up_to_date)
        return _('Wallet “{wallet}”: the channel with {node} was not closed from the saved copy: {reason}',
                 context='ChannelBackup').format(wallet=name, node=node, reason=reason)

    def on_saved_state(self, wallet, channel_id, outcome) -> None:
        try:
            deadline, trigger = self.entry_facts(wallet, channel_id)
            got = self.classify(channel_id, outcome, choice_deadline=deadline)
            if got is None:
                return
            kind, key = got
            with self._lock:
                told = self._told.setdefault(wallet, set())
                if key in told:
                    return
                told.add(key)  # filled first: the message is posted or handed to the app, never dropped
            message = self.text_for(wallet, channel_id, kind, outcome.refusal, trigger)
            self.logger.info(f'saved state: telling the person ({kind} {outcome.refusal or ""})')
            if self.in_front or not self._is_android():
                self._to_front(wallet, message)
                return
            with self._lock:
                self._waiting.append((wallet, message))
                if self._handle is None:
                    self._handle = asyncio.get_running_loop().call_soon(self._tick)
        except Exception:
            self.logger.exception('saved state: could not tell the person')

    def _tick(self) -> None:
        item, wait = None, 0.0
        with self._lock:
            self._handle = None
            if self._waiting:
                wait = self._last_post + self.POST_SPACING - self._now()
                if wait <= 0:
                    item = self._waiting.pop(0)
        try:
            if item is not None:
                self._deliver(*item)
        except Exception:
            self.logger.exception('saved state: could not post in the background')
        finally:
            with self._lock:
                if self._waiting and self._handle is None:
                    self._handle = asyncio.get_running_loop().call_later(
                        max(wait, 0.0) if item is None else self.POST_SPACING, self._tick)

    def _deliver(self, wallet, message: str) -> None:
        if self.in_front:
            self._to_front(wallet, message)
            return
        try:
            posted = self._post_background(message)
        except Exception:
            self.logger.exception('saved state: the background post failed')
            posted = False
        if posted:
            with self._lock:
                self._last_post = self._now()
        else:
            self._to_front(wallet, message)


def start_saved_state_notifier(*, to_front: Callable[[object, str], None], post_background: Callable[[str], bool],
                               is_android: Callable[[], bool]) -> SavedStateNotifier:
    """registered for the event 'saved_state' and following the application state; the registry holds it weakly — the
    caller keeps it"""
    notifier = SavedStateNotifier(to_front=to_front, post_background=post_background, is_android=is_android)
    register_callback(notifier.on_saved_state, ['saved_state'])
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):
        notifier.on_application_state(QGuiApplication.applicationState())
        follow_application_state(notifier.on_application_state)
    return notifier


class SavedStateWake(Logger):
    """Platurum (BR-302, plan v2 D10′, F-h; check-v1 F1, check-v2 E1): the «while open» look at the deadlines of «close it
    yourself from the saved state». Its tick (a 60 s QTimer: Qt runs it only while the app is open) reads each loaded
    wallet's LNWallet.saved_state_wake() and posts restore_tick(reason='timer') — nothing else; the core decides:
    - the earliest deadline is due and this value was not posted yet → one post (the single-shot of the order; a new
      earliest value, another channel's, gets its own);
    - otherwise, while the core has something to do, one post every REPEAT s (the order's 15 minutes), counted from the
      first tick that saw the wallet.
    So a refused due deadline is tried again at most every REPEAT s while open (plus at each return to the screen and each
    load), and a deadline run comes at most REPEAT + one tick after the deadline while the app is open."""

    REPEAT = 900  # seconds

    def __init__(self, *, wallets: Callable[[], list], post: Callable[[object], None], now: Callable[[], float] = time.time):
        Logger.__init__(self)
        self._wallets = wallets
        self._post = post
        self._now = now
        self._last_due = weakref.WeakKeyDictionary()
        self._last_post = weakref.WeakKeyDictionary()

    def tick(self) -> None:
        try:
            wallets = list(self._wallets())
        except Exception:
            self.logger.exception('saved state: the wallets of the timer')
            return
        now = self._now()
        for wallet in wallets:
            try:
                lw = getattr(wallet, 'lnworker', None)
                if lw is None or not hasattr(lw, 'saved_state_wake'):
                    continue
                if getattr(lw, '_ss_provider', None) is None:
                    continue  # fix1 (review A A5): as the load tick (E6) — no post before the backup-file reader is installed
                deadline, wants = lw.saved_state_wake()
                if wallet not in self._last_post:
                    self._last_post[wallet] = now
                if deadline is not None and deadline <= now and self._last_due.get(wallet) != deadline:
                    self._last_due[wallet] = deadline
                    self._last_post[wallet] = now
                    self._post(lw)
                elif wants and now - self._last_post[wallet] >= self.REPEAT:
                    self._last_post[wallet] = now
                    self._post(lw)
            except Exception:
                self.logger.exception('saved state: the timer tick')


class _Withdrawal:
    """one started LNURL withdrawal of LnurlWithdrawals (BR-595)"""
    __slots__ = ('wallet', 'key', 'host', 'amount_sat', 'watcher', 'timer', 'answered')

    def __init__(self, wallet, key: str, host: str, amount_sat: int, watcher):
        self.wallet = wallet
        self.key = key
        self.host = host
        self.amount_sat = amount_sat
        self.watcher = watcher  # the QERequestDetails that started it (may be deleted before the outcome)
        self.timer = None  # type: Optional[QTimer]
        self.answered = False  # the service answered OK; the attempt still waits for the payment


class LnurlWithdrawals(QObject):
    """Platurum (BR-595, track withdraw-wait, plan v2 D3/D4 + D4′, D9, D10; check-2 E1′, N1): the application's record of
    the LNURL withdrawals started in this process — every attempt (request key, the service's host) from the tap until its
    FIRST outcome, whatever its window does. One per process (instance()), on the GUI thread; the inputs from the asyncio
    thread (the service's answer, the core's event 'request_status') arrive through queued signals.

    Outcomes, each delivered once, then the entry is gone and every later input for its key is ignored:
    - paid ('request_status' PR_PAID, or found at a check): nothing here — the window that shows it closes itself
      (QERequestDetails, D4′) and the existing notifier announces the payment (TxNotifier);
    - the service's error: the window that shows the attempt shows it; else the request object that started it says it
      in string 3 (lnurlError 'lnurl_late': PaymentFlow's message dialog; review round 1, B-F4); that object deleted →
      an app message (string 3);
    - expired: checked at the invoice's expiry (+ EXPIRY_MARGIN_S): PR_PAID → paid; a complete set of parts (the core
      settles it after the expiry, lnpeer), a payment still arriving (review round 1, A-F2: _payment_arriving) or a
      status still unpaid → checked again (RECHECK_S, or at the expiry); else
      the window that shows it shows «Expired», or an app message (string 2) — while the app is not seen (Suspended,
      Hidden) the message waits for its return, where the payment is read again first.
    The re-check of a payment still arriving has no cap of its own (review round 2, reviewer A): it ends when the core
    settles the HTLC (paid); when the core fails it, or its channel closes (the expired outcome above); when the wallet
    stops (the entry ends with no message, check-2 N1); or with the process. A peer that stays offline leaves its HTLC
    unprocessed in the channel (lnpeer's htlc switch runs while the peer is connected): the window that shows the
    attempt says «Waiting…» meanwhile (its «Close» works), and the expired outcome waits too.
    The record lives in the process: a restart forgets it (the plan's accepted violation)."""

    RECHECK_S = 5
    EXPIRY_MARGIN_S = 1

    _answered = pyqtSignal(str, str, bool)  # key, error text, failed — from the asyncio thread
    _paid = pyqtSignal(str)  # key — from the asyncio thread

    _instance = None  # type: Optional[LnurlWithdrawals]

    @classmethod
    def instance(cls) -> 'LnurlWithdrawals':
        """the record of the process, made on first use (on the GUI thread: the slot of the tap, or QEAppController)"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_for_tests(cls) -> None:
        inst, cls._instance = cls._instance, None
        if inst is not None:
            for entry in list(inst._entries.values()):
                inst._end(entry)
            inst._waiting = []

    def __init__(self, *, now: Callable[[], float] = time.time,
                 notify: Optional[Callable[[object, str], None]] = None):
        QObject.__init__(self)
        self.logger = get_logger('gui.qml.qeapp.lnurl_withdrawals')
        self._now = now
        self._notify_fn = notify
        self._entries = {}  # type: dict[str, _Withdrawal]
        self._waiting = []  # [(wallet, key, message)]: expired, the app not seen when it was due
        self.seen = True
        self._answered.connect(self._on_answered, Qt.ConnectionType.QueuedConnection)
        self._paid.connect(self._on_paid, Qt.ConnectionType.QueuedConnection)
        register_callback(self._hear_paid, ['request_status'])  # held weakly: the class keeps the instance
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            self.on_application_state(QGuiApplication.applicationState())
            follow_application_state(self.on_application_state)

    # --- inputs

    def start(self, wallet, key: str, host: str, amount_sat: int, watcher) -> None:
        """the tap made the request `key`; its deadline is the request's expiry"""
        entry = _Withdrawal(wallet, key, host, amount_sat, watcher)
        self._entries[key] = entry
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(partial(self._check, key))
        entry.timer = timer
        self._arm(entry, self._expiry_wait_s(entry))

    def watch(self, key: str, future, error_text: Callable[[BaseException], str]) -> None:
        """the service's answer to the request `key` (a concurrent future on the asyncio loop); `error_text`: what the person
        reads for an exception of it"""
        future.add_done_callback(partial(self._on_done, key, error_text))

    def fail_now(self, key: str, text: str) -> None:
        """the request to the service could not be scheduled (no loop): the attempt ends with this error at once, in the
        slot of the tap (the error of the link being shown, not a late one)"""
        entry = self._entries.get(key)
        if entry is not None:
            self._end(entry)
            self._deliver_error(entry, text, late=False)

    def _on_done(self, key: str, error_text: Callable[[BaseException], str], future) -> None:
        # the asyncio thread; anything unexpected (a cancellation at shutdown included) is an error of the attempt
        failed, text = False, ''
        try:
            future.result()
        except BaseException as e:
            failed, text = True, error_text(e)
            # (the service's own words, or an exception that may carry the URL with its k1: the type only)
            told = isinstance(e, LNURLError) and not isinstance(e, LNURLServerError)
            self.logger.info(f'a withdrawal request failed: {e!r}' if told
                             else f'a withdrawal request failed: {type(e).__name__}')
        try:
            self._answered.emit(key, text, failed)
        except RuntimeError:
            return  # the record is gone (the process ends)

    def _hear_paid(self, wallet, key, status) -> None:
        # the asyncio thread (the core's event): only the key goes to the GUI thread
        from electrum.invoices import PR_PAID
        if status == PR_PAID:
            try:
                self._paid.emit(str(key))
            except RuntimeError:
                return

    def on_application_state(self, state) -> None:
        self.seen = state in (Qt.ApplicationState.ApplicationActive, Qt.ApplicationState.ApplicationInactive)
        if self.seen and self._waiting:
            waiting, self._waiting = self._waiting, []
            for wallet, key, message in waiting:
                if self._status_of(wallet, key) == 'paid':
                    self.logger.info('a withdrawal expired while away was paid meanwhile: no message')
                    continue
                self._notify(wallet, message)

    # --- outcomes

    def _on_answered(self, key: str, text: str, failed: bool) -> None:
        entry = self._entries.get(key)
        if entry is None:
            return  # its outcome is already given
        if not failed:
            entry.answered = True
            self.logger.info('a withdrawal request was accepted by the service; waiting for the payment')
            return
        self._end(entry)
        self._deliver_error(entry, text, late=True)

    def _on_paid(self, key: str) -> None:
        entry = self._entries.get(key)
        if entry is not None:
            self._end(entry)
            self.logger.info('a withdrawal was paid')

    def _check(self, key: str) -> None:
        entry = self._entries.get(key)
        if entry is None:
            return
        status = self._status_of(entry.wallet, key)
        if status == 'paid':
            self._end(entry)
            self.logger.info('a withdrawal was paid (found at its check)')
        elif status == 'gone':
            self._end(entry)
            self.logger.warning('a withdrawal ended with no message: its request is gone or cannot be read')
        elif status == 'complete':
            if not self._wallet_running(entry.wallet):
                # check-2 N1: a stopped wallet settles nothing in this process; no endless re-check
                self._end(entry)
                self.logger.info('a withdrawal with a complete set of parts: its wallet is stopped, no more checks')
            else:
                self._arm(entry, self.RECHECK_S)
        elif status == 'waiting':
            self._arm(entry, self._expiry_wait_s(entry))
        else:  # 'expired'
            self._end(entry)
            self._deliver_expired(entry)

    def _deliver_error(self, entry: _Withdrawal, text: str, *, late: bool) -> None:
        message = _('Withdrawal from {site} failed: {error}').format(site=entry.host, error=text)
        if self._watcher_takes(entry, 'error', text, late, message):
            return
        self._notify(entry.wallet, message)

    def _deliver_expired(self, entry: _Withdrawal) -> None:
        if self._watcher_takes(entry, 'expired', '', True):
            return
        try:
            amount = entry.wallet.config.format_amount_and_units(entry.amount_sat)
        except Exception:
            amount = f'{entry.amount_sat} sat'
        message = _('The withdrawal of {amount} from {site} has not arrived, and its invoice has expired.').format(
            amount=amount, site=entry.host)
        if self.seen:
            self._notify(entry.wallet, message)
        else:
            self._waiting.append((entry.wallet, entry.key, message))

    def _watcher_takes(self, entry: _Withdrawal, kind: str, text: str, late: bool, message: str = '') -> bool:
        watcher = entry.watcher
        if watcher is None or _is_deleted(watcher):
            return False
        try:
            return bool(watcher.withdrawOutcome(entry.wallet, entry.key, kind, text, late, message))
        except RuntimeError:
            return False  # deleted between the two reads
        except Exception:
            self.logger.exception('the window of a withdrawal could not take its outcome')
            return False

    # --- helpers

    def _status_of(self, wallet, key: str) -> str:
        """'paid' | 'complete' (a complete set of parts, or a payment still arriving: unpaid) | 'waiting' (not expired
        yet) | 'expired' | 'gone'"""
        from electrum.invoices import PR_PAID, PR_EXPIRED
        from electrum.util import bfh
        try:
            req = wallet.get_request(key)
            if req is None:
                return 'gone'
            status = wallet.get_invoice_status(req)
            if status == PR_PAID:
                return 'paid'
            lnworker = getattr(wallet, 'lnworker', None)
            if lnworker is not None and lnworker.is_complete_mpp(bfh(key)):
                return 'complete'
            if status != PR_EXPIRED:
                return 'waiting'
            if lnworker is not None and self._payment_arriving(lnworker, bfh(key)):
                return 'complete'
            return 'expired'
        except Exception as e:
            self.logger.warning(f'a withdrawal\'s status cannot be read: {type(e).__name__}: {e}')
            return 'gone'

    def _payment_arriving(self, lnworker, payment_hash: bytes) -> bool:
        """review round 1 (A-F2): a payment of this hash received but in no complete set yet, which the core may still
        settle after the expiry (an HTLC that arrived in time is accepted whenever it is processed, lnpeer):
        - an HTLC a channel holds unprocessed: Channel.receive_htlc puts it in `unfulfilled_htlcs` on receipt; lnpeer's
          htlc switch takes it into a set only once it is irrevocably committed (a commitment round later);
        - a set still WAITING for its parts: the switch moves an HTLC into its set before it finds the set complete.
        A closed channel processes nothing more. `unfulfilled_htlcs` is read under the channel's db lock, the lock its
        writers hold (receive_htlc; the StoredDict's own setters and deleters); one that will be refused only puts the
        message off by a re-check. Unreadable → False (the expiry is said, as without this read)."""
        from electrum.lnutil import REMOTE, RecvMPPResolution
        try:
            if lnworker.get_mpp_resolution(payment_hash) == RecvMPPResolution.WAITING:
                return True
            for chan in list(lnworker.channels.values()):
                if chan.is_closed():
                    continue
                with chan.db_lock:
                    for htlc_id in list(chan.unfulfilled_htlcs):
                        try:
                            htlc = chan.hm.get_htlc_by_id(REMOTE, htlc_id)
                        except KeyError:
                            continue  # its add was dropped (never signed by the peer): it will not be processed
                        if htlc.payment_hash == payment_hash:
                            return True
        except Exception as e:
            self.logger.warning(f'a withdrawal\'s arriving parts cannot be read: {type(e).__name__}: {e}')
        return False

    @staticmethod
    def _wallet_running(wallet) -> bool:
        taskgroup = getattr(wallet, 'taskgroup', None)
        return taskgroup is not None and not getattr(taskgroup, 'joined', False)

    def _expiry_wait_s(self, entry: _Withdrawal) -> float:
        try:
            expiry = entry.wallet.get_request(entry.key).get_expiration_date()
        except Exception:
            expiry = 0
        return max(0.0, expiry - self._now()) + self.EXPIRY_MARGIN_S

    def _arm(self, entry: _Withdrawal, seconds: float) -> None:
        if entry.timer is not None:
            entry.timer.start(int(seconds * 1000))

    def _end(self, entry: _Withdrawal) -> None:
        self._entries.pop(entry.key, None)
        if entry.timer is not None:
            entry.timer.stop()
            entry.timer.deleteLater()
            entry.timer = None

    def _notify(self, wallet, message: str) -> None:
        try:
            if self._notify_fn is not None:
                self._notify_fn(wallet, message)
                return
            controller = QEAppController.instance
            if controller is not None:
                controller.on_wallet_usernotify(wallet, message)
            else:
                self.logger.info('the message of a withdrawal is not shown: no app')  # (no amount in the log)
        except Exception:
            self.logger.exception('could not show the message of a withdrawal')


# the link schemes QML is given (uriReceived); org.electrum.launch.IntentInbox keeps the same ones (IntentInbox.SCHEMES);
# BR-567: with LUD-17's login scheme `keyauth`, which opens the login window
LINK_SCHEMES = (BITCOIN_BIP21_URI_SCHEME, LIGHTNING_URI_SCHEME) + tuple(SUPPORTED_LNURL_SCHEMES) + (LNURL_AUTH_SCHEME,)


class CommandLineInbox:
    """Platurum: what org.electrum.launch.IntentInbox is on Android, for a computer: the payment links given on the command
    line, of this start of the program and of every later one (the daemon hands them over on the asyncio thread). They were
    looked at before (run_electrum), and may have no scheme: an address, an invoice."""

    def __init__(self):
        self._links = deque()

    def add(self, link: str) -> None:
        self._links.append(link)

    def take(self) -> Optional[str]:
        try:
            return self._links.popleft()
        except IndexError:
            return None

    def done(self) -> None:
        """(nothing is kept for the next start)"""


def take_links(inbox, emit: Callable[[str], None], log: Callable[[str], None], *, only_links: bool = True) -> int:
    """Platurum (track intent-replay): takes every link waiting in `inbox` (org.electrum.launch.IntentInbox: take()
    gives the oldest waiting link, None when none waits), oldest first; each taken link goes to `log` (one
    without a scheme as '': it is a whole invoice or LNURL), and each link of LINK_SCHEMES (the scheme in any case) to
    `emit`; without `only_links`, everything. Returns how many were taken."""
    taken = 0
    while True:
        data = inbox.take()
        if data is None:
            return taken
        taken += 1
        data = str(data)
        log(data if ':' in data else '')
        if not only_links or data.split(':', 1)[0].lower() in LINK_SCHEMES:
            emit(data)


class QEAppController(BaseCrashReporter, QObject):
    _dummy = pyqtSignal()
    _fullLogReady = pyqtSignal()  # (carries nothing: a _LogRun whose thread has ended waits in _ended_log_runs)
    _linksWaiting = pyqtSignal()  # a new intent reached the activity: take the waiting payment links
    _linkFromOutside = pyqtSignal()  # a computer: the program was started once more
    _txNotify = pyqtSignal(object, str)  # BR-108: a message of new transactions for the app in front (TxNotifier)
    MAX_SHARED_LOG_SIZE = 20_000_000  # bytes read from the end of the newest log files, before filtering
    LOG_RUN_WAITS_FOR_FRAME = 500  # ms, at most (_when_drawn)
    userNotify = pyqtSignal(str, str)
    uriReceived = pyqtSignal(str)
    showException = pyqtSignal('QVariantMap')
    sendingBugreport = pyqtSignal()
    sendingBugreportSuccess = pyqtSignal(str)
    sendingBugreportFailure = pyqtSignal(str)
    secureWindowChanged = pyqtSignal()
    wantCloseChanged = pyqtSignal()
    pluginLoaded = pyqtSignal(str)
    startupFinished = pyqtSignal()
    # Platurum (BR-654, track labels plan v2 E1): the app left the screen — pages save what is being typed (WalletFilesOnLeave)
    leftScreen = pyqtSignal()

    instance = None  # type: Optional[QEAppController]

    def __init__(self, qeapp: 'ElectrumQmlApplication', plugins: 'Plugins'):
        BaseCrashReporter.__init__(self, None, None, None)
        QObject.__init__(self)

        self._app = qeapp
        self._plugins = plugins
        self.config = QEConfig.instance.config

        self._crash_user_text = ''
        # payment links (track intent-replay): the Material 3 root was created (ElectrumQmlApplication.objectCreated);
        # IntentInbox, the Java class, once looked up; the take, woken from Android's UI thread, runs on this thread
        self._m3_root = False
        self._link_inbox = None if self.isAndroid() else CommandLineInbox()
        self._linksWaiting.connect(self._take_links, Qt.ConnectionType.QueuedConnection)
        self._linkFromOutside.connect(self._on_link_from_outside, Qt.ConnectionType.QueuedConnection)
        self._secureWindow = False
        self._system_bars_painted = False  # setSystemBarColors has changed the system bars
        self._system_bars_disabled = False  # set by resetSystemBarColors: no more setSystemBarColors
        # Platurum (BR-556): the areas kept from Android's edge gestures (setGestureExclusion): owner -> (x, y, w, h) in the
        # window's logical px (BR-561: the scene's, not the screen's); GestureExclusion, the Java class, once looked up
        self._gesture_exclusions = {}  # type: dict[str, tuple]
        self._gesture_exclusion_class = None

        # map of permissions and grant status _after_ asking user
        self._permissions = {}  # type: dict[str, bool]

        # set up notification queue and notification_timer
        self.user_notification_queue = queue.Queue()
        self.user_notification_last_time = 0

        self.notification_timer = QTimer(self)
        self.notification_timer.setSingleShot(False)
        self.notification_timer.setInterval(500)  # msec
        self.notification_timer.timeout.connect(self.on_notification_timer)

        QEDaemon.instance.walletLoaded.connect(self.on_wallet_loaded)

        self.userNotify.connect(self.doNotify)
        self._full_log_consent = None  # type: Optional[QObject]  # the consent window, while it exists
        self._log_run = None  # type: Optional[_LogRun]  # the run whose window waits for its file (not a cancelled one)
        self._log_run_lock = threading.Lock()  # held by the thread that works: one at a time
        self._ended_log_runs = deque()  # type: deque[_LogRun]  # their threads have ended; for _on_full_log_ready
        self._fullLogReady.connect(self._on_full_log_ready)

        if self.isAndroid():
            self.bindIntent()
            self._start_shared_files()

        self._want_close = False

        # Platurum (BR-259): the controller of the running app, for the channel backup's "Share" below Android 10 and for
        # its dot (the cancel of the incoming channel notification)
        QEAppController.instance = self

        # Platurum (BR-78): kept as an attribute — the registry of events holds it weakly
        self._notification_permission_asked = False
        self._incoming_channel_notifier = start_incoming_channel_notifier(self._post_incoming_channel_notification)

        # Platurum (BR-108): the notifications of new transactions, owned by a notifier on the asyncio thread; what it
        # hands to the app in front reaches the app's queue on this thread (queued: at once, or when Qt runs again).
        # Kept as an attribute — the registry of events holds it weakly
        self._txNotify.connect(self.on_wallet_usernotify, Qt.ConnectionType.QueuedConnection)
        self._tx_notifier = start_tx_notifier(
            to_front=self._txNotify.emit, post_background=self._post_tx_notification, is_android=self.isAndroid)
        # BR-162: when the app leaves, its waiting messages go to the notifier (BR-160: as the state source says)
        follow_application_state(self._on_state_for_tx_notifications)

        # Platurum (BR-134): the hold of an unpaid Lightning request while the user is in another app; kept as an
        # attribute — the registry of events holds it weakly
        self._payment_hold = None
        if self.isAndroid():
            self._start_payment_hold()

        # Platurum (BR-141): the Lightning peers are paused while the app is away; kept as an attribute
        self._away_peers = None
        if self.isAndroid():
            self._start_away_peers()

        # Platurum (BR-270, track state-restore, plan v4 D7, D10): on each return to the screen the wallets' deadlines
        # of «close it yourself from the saved state» are looked at — posted to the asyncio loop, nothing waits here
        follow_application_state(self._on_state_for_saved_state)

        # Platurum (BR-654, track labels plan v2 Р2 + E1): on leaving the screen, what is being typed is saved and the open
        # wallets are written (kept as an attribute — the state source holds a bound method weakly)
        self._wallet_files_on_leave = WalletFilesOnLeave(wallets=self._loaded_wallets, left_screen=self.leftScreen.emit)
        follow_application_state(self._wallet_files_on_leave.on_application_state)

        # Platurum (BR-302, plan v2 D9′, D10′): what a deadline run did is told to the person (kept as an attribute — the
        # registry holds it weakly; in front it takes the hand-over of the transactions' notifier), and while the app is
        # open the deadlines are looked at every minute (Qt runs the timer only then)
        self._saved_state_notifier = start_saved_state_notifier(
            to_front=self._txNotify.emit, post_background=self._post_saved_state_notification, is_android=self.isAndroid)
        self._saved_state_wake = SavedStateWake(wallets=self._loaded_wallets, post=self._post_restore_tick)
        self._saved_state_timer = QTimer(self)
        self._saved_state_timer.setInterval(60_000)
        self._saved_state_timer.timeout.connect(self._saved_state_wake.tick)
        self._saved_state_timer.start()

        # Platurum (BR-595, plan withdraw-wait v2 D3): the record of the LNURL withdrawals started in this process, from
        # the tap to their outcome, whatever their window does (the slot of the tap takes the same instance)
        self._lnurl_withdrawals = LnurlWithdrawals.instance()

    @staticmethod
    def _loaded_wallets():
        daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
        return list(daemon.get_wallets().values()) if daemon else []

    @staticmethod
    def _post_restore_tick(lnworker):
        asyncio.run_coroutine_threadsafe(lnworker.restore_tick(reason='timer'), get_asyncio_loop())

    def _start_payment_hold(self):
        try:
            from .qepaymenthold import PaymentHold

            def loaded_wallets():
                daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
                return list(daemon.get_wallets().values()) if daemon else []
            self._payment_hold = PaymentHold.start_for_android_app(get_asyncio_loop(), get_wallets=loaded_wallets)
            app = QGuiApplication.instance()
            if isinstance(app, QGuiApplication):
                follow_application_state(self._on_state_for_payment_hold)  # BR-160
                app.aboutToQuit.connect(self._payment_hold.on_closing)  # before the daemon's stop (E7 W2)
        except Exception as e:
            self.logger.warning(f'payment hold: not available: {type(e).__name__}: {e}')

    def _on_state_for_payment_hold(self, state):
        if state == Qt.ApplicationState.ApplicationActive and self._payment_hold is not None:
            self._payment_hold.on_app_active()

    def _start_away_peers(self):
        try:
            from .qeawaypeers import AwayPeers

            def loaded_wallets():
                daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
                return list(daemon.get_wallets().values()) if daemon else []
            app = QGuiApplication.instance()
            is_gui = isinstance(app, QGuiApplication)
            in_front = (not is_gui) or QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive
            self._away_peers = AwayPeers.start_for_android_app(
                get_asyncio_loop(), get_wallets=loaded_wallets, in_front=in_front)
            if is_gui:
                follow_application_state(self._on_state_for_away_peers)  # BR-160
                app.aboutToQuit.connect(self._away_peers.on_closing)
        except Exception as e:
            self.logger.warning(f'away peers: not available: {type(e).__name__}: {e}')

    def _on_state_for_away_peers(self, state):
        if self._away_peers is not None:
            self._away_peers.on_app_state(state == Qt.ApplicationState.ApplicationActive)

    def _on_state_for_saved_state(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            return
        try:
            from .qechannelrestore import install_saved_state
            current = QEDaemon.instance.currentWallet if QEDaemon.instance else None
            if current is not None:
                install_saved_state(current)
            daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
            for wallet in (list(daemon.get_wallets().values()) if daemon else []):
                lw = getattr(wallet, 'lnworker', None)
                if lw is not None and hasattr(lw, 'restore_resume'):
                    asyncio.run_coroutine_threadsafe(lw.restore_resume(), get_asyncio_loop())
        except Exception:
            self.logger.exception('saved state: the return to the screen')

    def on_wallet_loaded(self):
        qewallet = QEDaemon.instance.currentWallet
        if not qewallet:
            return
        try:  # Platurum (BR-270, plan v4 D10): the re-read provider of «close it yourself from the saved state»
            from .qechannelrestore import install_saved_state
            install_saved_state(qewallet)
        except Exception:
            self.logger.exception('saved state: the re-read provider')

        # register wallet in Exception_Hook
        Exception_Hook.maybe_setup(wallet=qewallet.wallet)
        # Platurum (BR-157, F2 of track hold-on-create): its Lightning requests younger than 10 minutes hold the wallet
        # for the rest of their window (a new process resumes the hold)
        self._note_wallet_for_payment_hold(qewallet.wallet)
        # (the notifications of new transactions come from TxNotifier, for every loaded wallet: BR-108)

    def _note_wallet_for_payment_hold(self, wallet):
        """never raises"""
        try:
            hold = getattr(self, '_payment_hold', None)
            if hold is None:
                return
            now = time.time()
            fresh = [(r.get_id(), r.get_time(), r.get_expiration_date()) for r in wallet.get_unpaid_requests()
                     if r.is_lightning() and now - r.get_time() < hold.HOLD_AFTER_CREATING_S]
            app = QGuiApplication.instance()
            in_front = (isinstance(app, QGuiApplication)
                        and QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive)
            hold.note_wallet(wallet, fresh, in_front)
        except Exception as e:
            self.logger.warning(f'payment hold: {type(e).__name__}: {e}')

    def on_wallet_usernotify(self, wallet, message):
        self.logger.debug(_plain_for_log(message))
        self.user_notification_queue.put((wallet, message))
        if not self.notification_timer.isActive():
            self.logger.debug('starting app notification timer')
            self.notification_timer.start()
            self.on_notification_timer()

    def on_notification_timer(self):
        if self.user_notification_queue.qsize() == 0:
            self.logger.debug('queue empty, stopping app notification timer')
            self.notification_timer.stop()
            return
        now = time.time()
        rate_limit = 20  # seconds
        if self.user_notification_last_time + rate_limit > now:
            return
        self.user_notification_last_time = now
        self.logger.info("Notifying GUI about new user notifications")
        # request permission and defer notify until after permission request callback
        # note: permission request is only shown to user once, so it is safe to request
        # multiple times
        if self.isAndroid() and not self.hasPermission(permissions.Permission.POST_NOTIFICATIONS) \
                and self._permissions.get(permissions.Permission.POST_NOTIFICATIONS) is None:
            self.requestPermission(permissions.Permission.POST_NOTIFICATIONS)
            return
        try:
            wallet, message = self.user_notification_queue.get_nowait()
            self.userNotify.emit(str(wallet), message)
        except queue.Empty:
            pass

    def _on_state_for_tx_notifications(self, state):
        """Platurum (BR-162, track tx-pair plan v2 R2): on Android, when the app is no longer seen (Suspended, Hidden;
        not Inactive: the shade or a dialog over the app, Qt runs on), the messages of new transactions still waiting in
        the app's queue go to TxNotifier's background queue: Qt stops now, the asyncio thread does not. All on the GUI
        thread, no Qt event in between: a message is in exactly one queue. Refused: they stay, as before (the return)."""
        if state not in (Qt.ApplicationState.ApplicationSuspended, Qt.ApplicationState.ApplicationHidden) \
                or not self.isAndroid():
            return
        self._tx_notifier.on_application_state(state)  # as its own slot does: no dependence on the order of the slots
        items = []
        while True:
            try:
                items.append(self.user_notification_queue.get_nowait())
            except queue.Empty:
                break
        if not items:
            return
        try:
            self._tx_notifier.take_back(items, self.user_notification_last_time)
        except Exception:
            self.logger.exception('could not hand the waiting notifications of new transactions to the background')
            for item in items:
                self.user_notification_queue.put(item)
            return
        self.logger.info(f'{len(items)} waiting notification(s) of new transactions handed to the background')

    def doNotify(self, wallet_name, message):
        self.logger.debug(f'sending push notification to OS: message={_plain_for_log(message)!r}')
        icon = _notification_icon()
        try:
            if self.isAndroid():
                self._notify_android('Platurum', message, large_icon=icon)
                return
            # TODO: lazy load not in UI thread please
            global notification
            if not notification:
                from plyer import notification
            notification.notify('Platurum', message, app_icon=icon, app_name='Platurum')
        except ImportError:
            self.logger.warning('Notification: needs plyer; `python3 -m pip install plyer`')
        except Exception as e:
            self.logger.error(repr(e))

    def _notify_android(self, title: str, message: str, *, large_icon: str, notification_id: int = 0):
        # Not using plyer here, as it uses the launcher icon as small icon. Android only
        # uses the alpha channel of the small icon, so our opaque adaptive launcher icon
        # is shown as a blank disc.
        jContext = autoclass('android.content.Context')
        jNotificationManager = autoclass('android.app.NotificationManager')
        jNotificationChannel = autoclass('android.app.NotificationChannel')
        jNotificationBuilder = autoclass('android.app.Notification$Builder')
        jPendingIntent = autoclass('android.app.PendingIntent')
        jBitmapFactory = autoclass('android.graphics.BitmapFactory')

        package_name = jpythonActivity.getPackageName()
        channel_id = package_name  # same channel id as plyer used, keeps user's channel settings
        nm = cast(jNotificationManager, jpythonActivity.getSystemService(jContext.NOTIFICATION_SERVICE))
        nm.createNotificationChannel(
            jNotificationChannel(channel_id, jString(title), jNotificationManager.IMPORTANCE_DEFAULT))

        # Platurum: the vector platurum_notification_icon (the knot, white) is added to res/drawable by
        # android.add_resources in buildozer_qml.spec (contrib/android/res_platurum/)
        small_icon = jpythonActivity.getResources().getIdentifier('platurum_notification_icon', 'drawable', package_name)
        if not small_icon:  # not packaged as expected, fall back to app icon
            self.logger.warning('Notification icon not found')
            small_icon = jpythonActivity.getApplicationInfo().icon

        builder = jNotificationBuilder(jpythonActivity, channel_id)
        builder.setSmallIcon(small_icon)
        builder.setContentTitle(jString(title))
        builder.setContentText(jString(message))
        bitmap = jBitmapFactory.decodeFile(large_icon)
        if bitmap is not None:
            builder.setLargeIcon(bitmap)
        launch_intent = jpythonActivity.getPackageManager().getLaunchIntentForPackage(package_name)
        if launch_intent is not None:
            builder.setContentIntent(
                jPendingIntent.getActivity(jpythonActivity, 0, launch_intent, jPendingIntent.FLAG_IMMUTABLE))
        builder.setAutoCancel(True)
        nm.notify(notification_id, builder.build())

    def _post_incoming_channel_notification(self, message: str) -> bool:
        """Platurum (BR-78): the incoming channel notifier's post, on the asyncio thread (the GUI thread may be stopped
        in the background). True when the notification was posted; notifications off or an error: False, logged.
        Android: decided by NotificationManager.areNotificationsEnabled (API 24+; on Android 13+ False while
        POST_NOTIFICATIONS is not granted, before 13 False only when the user turned the app's notifications off), not
        by the permission: before Android 13 POST_NOTIFICATIONS does not exist and checkSelfPermission reports it
        denied (fix round 1, review A-1)."""
        try:
            if self.isAndroid():
                jContext = autoclass('android.content.Context')
                jNotificationManager = autoclass('android.app.NotificationManager')
                nm = cast(jNotificationManager, jpythonActivity.getSystemService(jContext.NOTIFICATION_SERVICE))
                off = _android_notifications_off(nm, jpythonActivity.getPackageName())
                if off:  # BR-151: the app's channel turned off counts as off too
                    self.logger.info(f'incoming channel: {off}')
                    return False
                self._notify_android('Platurum', message, large_icon=_notification_icon(),
                                     notification_id=IncomingChannelNotifier.NOTIFICATION_ID)
                return True
            global notification
            if not notification:
                from plyer import notification
            notification.notify('Platurum', message, app_icon=_notification_icon(), app_name='Platurum')
            return True
        except Exception:
            self.logger.exception('could not notify about an incoming channel')
            return False

    def _post_tx_notification(self, message: str) -> bool:
        """Platurum (BR-108): TxNotifier's post of new transactions while the app is in the background, on the asyncio
        thread; Android only (the notifier never posts in the background elsewhere). The notification of doNotify, in an
        entry of its own (BR-161: an id of TX_NOTIFICATION_IDS, _free_tx_notification_id — so a second message never
        hides the first, nor a post of the app in front a background one). True when it was posted; False when it would
        not be shown (the app's notifications or their channel off, POST_NOTIFICATIONS not granted on Android 13+) — the
        notifier then hands the message to the app in front, where the permission may be asked. Errors go to the
        caller."""
        jContext = autoclass('android.content.Context')
        jNotificationManager = autoclass('android.app.NotificationManager')
        nm = cast(jNotificationManager, jpythonActivity.getSystemService(jContext.NOTIFICATION_SERVICE))
        off = _android_notifications_off(nm, jpythonActivity.getPackageName())
        if off:
            self.logger.info(f'new transactions: {off}')
            return False
        notification_id = _free_tx_notification_id(nm)
        self.logger.debug(f'sending push notification to OS: message={_plain_for_log(message)!r}')
        self._notify_android('Platurum', message, large_icon=_notification_icon(), notification_id=notification_id)
        return True

    def _post_saved_state_notification(self, message: str) -> bool:
        """Platurum (BR-302, plan v2 D9′): SavedStateNotifier's post while the app is away, on the asyncio thread; Android
        only. An id of SAVED_STATE_NOTIFICATION_IDS chosen by the shade (check-v2 E3); False when it would not be shown
        (the app's notifications or their channel off) — the notifier then hands it to the app in front"""
        jContext = autoclass('android.content.Context')
        jNotificationManager = autoclass('android.app.NotificationManager')
        nm = cast(jNotificationManager, jpythonActivity.getSystemService(jContext.NOTIFICATION_SERVICE))
        off = _android_notifications_off(nm, jpythonActivity.getPackageName())
        if off:
            self.logger.info(f'saved state: {off}')
            return False
        notification_id = _free_notification_id(nm, SAVED_STATE_NOTIFICATION_IDS)
        self._notify_android('Platurum', message, large_icon=_notification_icon(), notification_id=notification_id)
        return True

    @pyqtSlot()
    def cancelIncomingChannelNotification(self):
        """Platurum (BR-78, edit E12): the window of an incoming channel was closed — its notification goes too"""
        if not self.isAndroid():
            return
        try:
            jContext = autoclass('android.content.Context')
            jNotificationManager = autoclass('android.app.NotificationManager')
            nm = cast(jNotificationManager, jpythonActivity.getSystemService(jContext.NOTIFICATION_SERVICE))
            nm.cancel(IncomingChannelNotifier.NOTIFICATION_ID)
        except Exception:
            self.logger.exception('could not cancel the incoming channel notification')

    @pyqtSlot()
    def askNotificationPermissionOnce(self):
        """Platurum (BR-78): Connect asks for POST_NOTIFICATIONS once, if it is neither granted nor asked yet, so that a
        channel opened while the app is in the background can be announced (the only moment in front before it)"""
        if not self.isAndroid() or self._notification_permission_asked:
            return
        permission = permissions.Permission.POST_NOTIFICATIONS
        if self.hasPermission(permission) or self._permissions.get(permission) is not None:
            return
        self._notification_permission_asked = True
        self.requestPermission(permission)

    def bindIntent(self):
        """Android: the payment links wait in org.electrum.launch.IntentInbox (it decides which intent is a delivery:
        not the one a restored activity still carries, track intent-replay); p4a's onNewIntent listener is only the
        wake-up of the take (on_new_intent). Unbound when the app closes (gui/qml/__init__.py)."""
        if not self.isAndroid():
            return
        try:
            activity.bind(on_new_intent=self.on_new_intent)
        except Exception as e:
            self.logger.error(f'unable to bind intent: {repr(e)}')

    @pyqtSlot(str, result=bool)
    def hasPermission(self, permissionFqcn: str) -> bool:
        if not self.isAndroid():
            return True
        result = permissions.check_permission(permissionFqcn)
        return result

    @pyqtSlot(str)
    def requestPermission(self, permissionFqcn: str, permission_result_cb: Optional[Callable] = None):
        if self.hasPermission(permissionFqcn):
            return
        self.logger.debug(f'requesting {permissionFqcn=}')
        permissions.request_permission(
            permissionFqcn,
            callback=partial(self.on_request_permissions_result, permissionFqcn, permission_result_cb)
        )

    def on_request_permissions_result(
            self,
            permission: str,
            permission_result_cb: Optional[Callable[[bool], None]],
            permissions: List[str],
            grant_results: List[bool]
    ):
        self.logger.debug(f'on_request_permissions_result, len={len(permissions)}, p={repr(permissions)}, g={repr(grant_results)}')
        grant_result = None
        try:
            grant_result = grant_results[permissions.index(permission)]
        except ValueError:
            pass

        if grant_result is not None:
            self._permissions[permission] = grant_result

        if permission_result_cb:
            permission_result_cb(grant_result)

    def on_new_intent(self, intent):
        """Android UI thread (p4a's listener): a new intent reached the activity. IntentInbox's own listener, registered
        before this one, has kept its link; here only the take is woken, on the GUI thread (_take_links)."""
        self._linksWaiting.emit()

    @pyqtSlot()
    def _take_links(self):
        """GUI thread: every link waiting in IntentInbox goes to QML (uriReceived), only into a live Material 3
        window: after its root was created (_m3_root, set by ElectrumQmlApplication.objectCreated) and not while the
        app closes (wantClose). A link not taken stays in the inbox (saved with the activity's state)."""
        if not self._m3_root or self._want_close:
            return
        try:
            # the lookup of the Java class too: its failure (an APK without it, jnius) must not escape into
            # startup_finished and the root's objectCreated
            inbox = self._intent_inbox()
            if inbox is None:
                return
            # upstream #11384: a link may carry an LNURL-withdraw voucher (k1); only its scheme is logged
            take_links(inbox, self.uriReceived.emit,
                       lambda data: self.logger.debug(f'received intent: scheme={str(data).split(":", 1)[0].lower()!r}'),
                       only_links=self.isAndroid())
        except Exception as e:
            self.logger.error(f'payment links not taken: {type(e).__name__}: {e}')

    def take_link_from_outside(self, link: Optional[str]) -> None:
        """a computer, any thread: the program was started with this link, or once more, with a link or without"""
        if link:
            self._link_inbox.add(link)
        self._linkFromOutside.emit()

    @pyqtSlot()
    def _on_link_from_outside(self):
        roots = self._app.engine.rootObjects()
        window = roots[-1] if roots else None
        if isinstance(window, QQuickWindow) and window.isVisible():  # (a window still hidden shows itself)
            window.setWindowStates(window.windowStates() & ~Qt.WindowState.WindowMinimized)
            window.raise_()
            window.requestActivate()  # (Wayland: the compositor may only mark the window as asking for attention)
        self._take_links()

    def _intent_inbox(self):
        if self._link_inbox is None and self.isAndroid():
            self._link_inbox = autoclass('org.electrum.launch.IntentInbox')
        return self._link_inbox

    @pyqtSlot()
    def linkShown(self):
        """main.qml: the link it held (pendingIntent) was consumed by the payment flow: IntentInbox keeps nothing in
        flight any more (a link taken but not consumed comes back in the next process)."""
        try:
            inbox = self._intent_inbox()
            if inbox is not None:
                inbox.done()
        except Exception as e:
            self.logger.error(f'payment link not marked shown: {type(e).__name__}: {e}')

    def startup_finished(self):
        self.startupFinished.emit()
        for plugin_name in self._plugins.plugins.keys():
            self.pluginLoaded.emit(plugin_name)
        self._take_links()

    @pyqtProperty(bool, notify=wantCloseChanged)
    def wantClose(self):
        return self._want_close

    @wantClose.setter
    def wantClose(self, want_close):
        if want_close != self._want_close:
            self._want_close = want_close
            self.wantCloseChanged.emit()

    @pyqtSlot(str, str)
    def doShare(self, data, title):
        if not self.isAndroid():
            return

        sendIntent = jIntent()
        sendIntent.setAction(jIntent.ACTION_SEND)
        sendIntent.setType("text/plain")
        sendIntent.putExtra(jIntent.EXTRA_TEXT, jString(data))
        it = jIntent.createChooser(sendIntent, cast('java.lang.CharSequence', jString(title)))
        jpythonActivity.startActivity(it)

    @pyqtSlot()
    @pyqtSlot(QObject)
    def shareLogFile(self, window: QObject = None):
        """Saves the end of the log files, without private data (see redact_log_text), to a file, and shares it:
        e.g. to send it to the developers. The files can be big, so they are read in a thread; meanwhile `window`, the
        one that asked (ShareLogDialog.qml), stays open, see _start_log_run."""
        if self._log_run is not None or not self.isAndroid():
            return
        config = self.config
        try:
            daemon = QEDaemon.instance.daemon if QEDaemon.instance else None
            ours = what_identifies_us_in_logs(daemon.get_wallets().values() if daemon else [])
            key = log_sharing_key(config)
        except Exception:
            self.logger.exception('failed to collect what to remove from the logs')
            if window is not None:
                window.close()
            self.userNotify.emit('', _('Could not collect the log'))
            return

        def collect(between_parts):
            return log_for_sharing(read_recent_logs(config, max_size=self.MAX_SHARED_LOG_SIZE), key=key, **ours,
                                   between_parts=between_parts)

        def short_text(text):  # the end of it
            end = text[-100_000:]
            return end[end.find('\n') + 1:] if len(text) > len(end) else end

        self._start_log_run(_LogRun(
            window=window, title=_('Platurum log'), filename='platurum-log', collect=collect,
            save=_save_text_to_downloads, short_text=short_text))

    # Platurum (BR-767, BR-743): what earlier processes left of the files for "Share"
    def _start_shared_files(self) -> None:
        try:
            if systemSdkVersion < 29:  # no file is shared there
                return
            _drop_unfinished_downloads()
            _sweep_shared_copies()
            follow_application_state(self._on_state_for_shared_files)
        except Exception:  # (none is expected) nothing here is worth the start of the app
            self.logger.exception('failed to look after the shared files')

    def _on_state_for_shared_files(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            _sweep_shared_copies()

    # Platurum (BR-733): what "Share log file" and "Share full log file" have in common, from the consent on. The window
    # that asked stays open and says that the log is being collected; it closes when the file is ready, and the
    # system "Share" opens. A window closed before that (its button, the back button, a tap outside) cancels the run.
    def _start_log_run(self, run: '_LogRun') -> None:
        self._log_run = run

        def work():
            if run.cancelled:
                return
            try:
                threading.Thread(target=self._work_on_log, args=(run,), daemon=True, name='log-file').start()
            except RuntimeError:  # the system gives no thread: the window must not wait for ever
                self.logger.exception('failed to start the thread of a log')
                run.message = _('Could not collect the log')
                self._ended_log_runs.append(run)
                self._on_full_log_ready()

        window = run.window
        if window is None:
            work()
            return
        # (as the closing starts, not when it has ended: a file that is ready in between must not be shared)
        run.cancel = self._cancel_log_run
        window.aboutToHide.connect(run.on_window_gone)
        window.destroyed.connect(run.on_window_gone)
        window.setProperty('collectingText', _('Collecting the log...'))
        window.setProperty('collecting', True)
        self._when_drawn(work)

    def _when_drawn(self, callback: Callable[[], None]) -> None:
        """Calls back once the window of the app has shown what it is now. (The work on a log takes the interpreter
        from the GUI thread again and again, so it starts after the person has been told of it.)"""
        scene = self._app.engine.rootObjects()[0]
        frames = 0

        def on_frame():
            nonlocal frames
            frames += 1
            if frames == 1:
                scene.update()  # the first may have been under way before the change; the second has it
            else:
                go_on()

        def go_on():
            nonlocal callback
            if callback is None:
                return
            called, callback = callback, None
            timer.stop()
            timer.deleteLater()
            scene.frameSwapped.disconnect(on_frame)
            called()

        timer = QTimer(self)  # nothing is drawn while the app is not in front: go on without it
        timer.setSingleShot(True)
        timer.setInterval(self.LOG_RUN_WAITS_FOR_FRAME)
        timer.timeout.connect(go_on)
        timer.start()
        scene.frameSwapped.connect(on_frame, Qt.ConnectionType.QueuedConnection)  # (emitted by the render thread)
        scene.update()

    def _cancel_log_run(self, run: '_LogRun') -> None:
        """The window of the run closes. Its thread ends at the next occasion and leaves no file (_make_log_file); the
        next run waits for that end (_log_run_lock)."""
        if self._log_run is run:
            run.cancelled = True
            self._log_run = None

    def _work_on_log(self, run: '_LogRun') -> None:
        """The thread of a run."""
        try:
            with self._log_run_lock:
                self._make_log_file(run)
        except BaseException:  # (none is expected; its traceback would hold Java objects while the thread detaches)
            self.logger.exception('the thread of a log ended in an unexpected way')
            run.message = _('Could not collect the log')
        # The thread goes on holding the run, not what is in run.saved: that is the GUI thread's to take, and to let go of
        _detach_thread_from_java()
        self._ended_log_runs.append(run)  # (whole, before the signal)
        self._fullLogReady.emit()

    def _make_log_file(self, run: '_LogRun') -> None:
        """Collects the log and writes its file: on the thread of the run. Its outcome is left in the run."""
        try:
            run.between_parts()
            log = run.collect(run.between_parts)
            run.between_parts()
        except _LogRunCancelled:
            return
        except Exception as e:
            self.logger.exception('failed to collect the log')
            run.message = _('Could not collect the log') + f': {e!r}'
            return
        if not log:
            run.message = _('The log is empty')
            return
        try:
            if systemSdkVersion < 29:  # no MediaStore.Downloads: share the end of it as plain text instead
                run.text = run.short_text(log)
                return
            run.filename = f'{run.filename}-{time.strftime("%Y%m%d-%H%M%S")}.txt'
            saved = run.save(run.filename, log, run.each)
            if run.cancelled:  # (here, while the next run waits for this one)
                _drop_saved_file(saved)
                return
            run.saved = saved
        except _LogRunCancelled:
            return
        except Exception as e:
            self.logger.exception('failed to save the log file')
            run.message = _('Could not save the log') + f': {e!r}'

    def _on_full_log_ready(self):
        """GUI thread: threads of runs have ended. What was made is shared here and nowhere else, so a window that was
        closed before this has cancelled it for good. (The signal emitted by someone else finds no run here.)"""
        while self._ended_log_runs:
            run = self._ended_log_runs.popleft()
            saved, run.saved = run.saved, None  # (the thread may still hold the run: the file is this thread's alone)
            if run.cancelled:
                if saved is not None:  # the window was closed after its thread had ended, before this was called
                    try:
                        threading.Thread(target=self._drop_log_file, args=([saved],), daemon=True, name='log-file').start()
                    except RuntimeError:  # the system gives no thread: a file nobody asked for is worse than a pause
                        _drop_saved_file(saved)
                continue
            self._log_run = None  # (before its window closes, which would cancel it)
            if run.window is not None:
                run.window.close()
            self._share_log_run(run, saved)

    @staticmethod
    def _drop_log_file(files: list) -> None:
        """A thread of its own. The file comes in a list, to be taken out of it: the arguments of a thread live longer
        than its work."""
        _drop_saved_file(files.pop())
        _detach_thread_from_java()

    def _share_log_run(self, run: '_LogRun', saved: Optional[_SavedFile]) -> None:
        if run.message:
            self.userNotify.emit('', run.message)
            return
        try:
            if run.text is not None:
                self.doShare(run.text, run.title)
                return
            self.userNotify.emit('', _('Saved to Downloads') + f': {run.filename}')
            # without a copy the file is in Downloads and is not shared: the app that got that one could delete it
            if saved.copy is not None:
                _share_file(saved, run.title)
        except Exception as e:
            self.logger.exception('failed to share the log file')
            self.userNotify.emit('', _('Could not save the log') + f': {e!r}')

    # Platurum (BR-95): "Share full log file": the log with the data of the user as they are, for a developer he
    # trusts. The consent is asked here, by the backend, every time: the slot below is all that QML can call, and it
    # reads nothing. The log is collected only from the `accepted` signal of the window this slot opened; the
    # methods that collect are not slots, so no QML code can start them.
    FULL_LOG_CONSENT_QML = 'FullLogConsentDialog.qml'  # beside the root file of the GUI

    @pyqtSlot()
    def askToShareFullLogFile(self):
        """Opens the window that says what the full log holds. Nothing is read, written or stored here."""
        if not self.isAndroid() or self._log_run is not None or self._full_log_consent is not None:
            return
        dialog = None
        try:
            root = self._app.engine.rootObjects()[0]
            context = QQmlEngine.contextForObject(root)  # (the ids of the root file are seen from it)
            component = QQmlComponent(self._app.engine, context.resolvedUrl(QUrl(self.FULL_LOG_CONSENT_QML)))
            dialog = component.create(context)
            if dialog is None:
                raise Exception(component.errorString())
            dialog.setParent(self)  # (without a parent it would be destroyed as this slot returns)
            dialog.accepted.connect(self._on_full_log_consent_accepted)
            dialog.closed.connect(self._on_full_log_consent_closed)
            dialog.destroyed.connect(self._on_full_log_consent_destroyed)
            self._full_log_consent = dialog
            dialog.open()
            if not dialog.property('visible'):  # (`opened` comes later, after the transition)
                raise Exception('the consent window did not open')
        except Exception:
            self.logger.exception('failed to open the consent window of the full log')
            if self._full_log_consent is not None:
                self._on_full_log_consent_closed()
            elif dialog is not None:
                dialog.deleteLater()
            self.userNotify.emit('', _('Could not collect the log'))

    def _on_full_log_consent_accepted(self):
        dialog = self._full_log_consent
        if dialog is None:
            return
        dialog.accepted.disconnect(self._on_full_log_consent_accepted)  # one consent, one file
        self._start_full_log()

    def _on_full_log_consent_closed(self):
        dialog, self._full_log_consent = self._full_log_consent, None
        # Platurum (BR-755): deleted from Python while its way out ran, it still says `closed`, with its Python side gone
        if dialog is None or _is_deleted(dialog):
            return
        for signal, slot in ((dialog.accepted, self._on_full_log_consent_accepted),
                             (dialog.closed, self._on_full_log_consent_closed),
                             (dialog.destroyed, self._on_full_log_consent_destroyed)):
            try:
                signal.disconnect(slot)
            except TypeError:  # not connected (any more)
                pass
        dialog.deleteLater()

    def _on_full_log_consent_destroyed(self):
        # the window is gone without `closed`: the next tap opens a new one
        self._full_log_consent = None

    def _start_full_log(self):
        """Collects the full log, in a thread. Not a slot: called only by the consent window that was accepted. The
        window stays open until the file is ready, see _start_log_run."""
        if self._log_run is not None:
            return
        config = self.config
        self._start_log_run(_LogRun(
            window=self._full_log_consent, title=_('Share full log file', context='Preferences'),
            filename='platurum-full-log',
            collect=lambda between_parts: _collect_full_log(config, max_size=self.MAX_SHARED_LOG_SIZE,
                                                            between_parts=between_parts),
            save=lambda filename, log, each: _save_chunks_to_downloads(filename, log.chunks(), each),
            short_text=lambda log: log.short_text()))

    @pyqtSlot(result=bool)
    def isMaxBrightnessOnQrDisplayEnabled(self):
        return self.config.GUI_QML_SET_MAX_BRIGHTNESS_ON_QR_DISPLAY

    @pyqtSlot()
    def setMaxScreenBrightness(self):
        self._set_screen_brightness(1.0)

    @pyqtSlot()
    def resetScreenBrightness(self):
        self._set_screen_brightness(-1.0)

    def _set_screen_brightness(self, br: float) -> None:
        """br is the desired screen brightness, a value in the [0, 1] interval.
        A negative value, e.g. -1.0, means a "reset" back to the system preferred value.
        """
        if not self.isAndroid():
            return
        from android.runnable import run_on_ui_thread

        @run_on_ui_thread
        def set_br():
            window = jpythonActivity.getWindow()
            attrs = window.getAttributes()
            attrs.screenBrightness = br
            window.setAttributes(attrs)
        set_br()

    @pyqtSlot('QString')
    def textToClipboard(self, text):
        QGuiApplication.clipboard().setText(text)

    @pyqtSlot(result='QString')
    def clipboardToText(self):
        clip = QGuiApplication.clipboard()
        return clip.text() if clip.mimeData().hasText() else ''

    @pyqtSlot(str, result=QObject)
    def plugin(self, plugin_name):
        self.logger.debug(f'now {self._plugins.count()} plugins loaded')
        plugin = self._plugins.get(plugin_name)
        self.logger.debug(f'plugin with name {plugin_name} is {str(type(plugin))}')
        if plugin and hasattr(plugin, 'so'):
            return plugin.so
        else:
            self.logger.debug('None!')
            return None

    @pyqtProperty('QVariantList', notify=_dummy)
    def plugins(self):
        s = []
        for item in self._plugins.descriptions:
            s.append({
                'name': item,
                'fullname': self._plugins.descriptions[item].fullname,
                'enabled': bool(self._plugins.get(item))
                })

        return s

    @pyqtSlot(str, bool)
    def setPluginEnabled(self, plugin: str, enabled: bool):
        if enabled and plugin == 'labels' and platform.is_android():
            # Platurum (BR-276): on Android the app does not send labels to Electrum's server (labels.electrum.org);
            # the plugin stays off, whoever asks (electrum/gui/qml/__init__.py switches it off at startup)
            self.logger.warning('refused to enable the labels plugin on Android')
            return
        if enabled:
            self._plugins.enable(plugin)
            # note: all enabled plugins will receive this hook:
            run_hook('init_qml', self._app)
        else:
            self._plugins.disable(plugin)

    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, plugin: str):
        return bool(self._plugins.get(plugin))

    @pyqtSlot(result=bool)
    def isAndroid(self):
        return platform.is_android()

    @pyqtProperty(bool, constant=True)
    def desktop(self):
        """Platurum: this is the program as a person starts it on a computer: the keys, the mouse and the layout of a
        computer (M3Theme.desktop). Only run_electrum says so, by an option of the start (never the config file): a window
        made without it stays the phone's, also where isAndroid() is false."""
        return self.config.cmdline_options.get('desktop') is True

    @pyqtSlot(result='QVariantMap')
    def crashData(self):
        return {
            'traceback': self.get_traceback_info(*self.exc_args),
            'extra': self.get_additional_info(),
            'reportstring': self.get_report_string()
        }

    @pyqtSlot(object, object, object)
    def crash(self, e, text, tb):
        self.exc_args = (e, text, tb)  # for BaseCrashReporter
        self.showException.emit(self.crashData())

    @pyqtSlot(str)
    def sendReport(self, user_text: str):
        # Platurum: crash reports are never sent. The crash server of BaseCrashReporter is upstream Electrum's
        # (which asks forks not to send there), and Platurum has none. The slot stays (it is the QML API) and
        # refuses: no network, no thread, the report stays on the device.
        self.logger.warning('crash report not sent: sending crash reports is turned off in Platurum')
        self.sendingBugreportFailure.emit(_('Sending crash reports is turned off in Platurum.'))

    def _get_traceback_str_to_display(self) -> str:
        # The msg_box that shows the report uses rich_text=True, so
        # if traceback contains special HTML characters, e.g. '<',
        # they need to be escaped to avoid formatting issues.
        traceback_str = super()._get_traceback_str_to_display()
        return html.escape(traceback_str).replace('&#x27;', '&apos;')

    def get_user_description(self):
        return self._crash_user_text

    def get_wallet_type(self):
        wallet_types = Exception_Hook._INSTANCE.wallet_types_seen
        return ",".join(wallet_types)

    _haptic_failure_logged = False  # BR-601: set on the class at the first failure of haptic(), for the rest of the run

    @pyqtSlot()
    def haptic(self):
        if not self.isAndroid():
            return
        # BR-601: called on every tap of a Material 3 button (BR-596): nothing may leave this slot, and a failing
        # vibrator is logged once per app run, not on every tap
        try:
            jview.performHapticFeedback(jHfc.VIRTUAL_KEY)
        except Exception:
            if not QEAppController._haptic_failure_logged:
                QEAppController._haptic_failure_logged = True
                self.logger.exception('haptic: the touch pulse failed (logged once per run)')

    @pyqtProperty(bool, notify=secureWindowChanged)
    def secureWindow(self):
        return self._secureWindow

    @secureWindow.setter
    def secureWindow(self, secure):
        if not self.isAndroid():
            return
        if self.config.GUI_QML_ALWAYS_ALLOW_SCREENSHOTS:
            return
        if self._secureWindow != secure:
            jpythonActivity.setSecureWindow(secure)
            self._secureWindow = secure
            self.secureWindowChanged.emit()

    @pyqtSlot(result=float)
    def systemFontScale(self) -> float:
        """The font size of the phone (Android: Settings -> Display -> Font size, Configuration.fontScale), 1.0 for the
        normal size; 1.0 off Android or when it cannot be read. M3Theme multiplies every text size by it."""
        if not self.isAndroid():
            return 1.0
        try:
            scale = float(jpythonActivity.getResources().getConfiguration().fontScale)
        except Exception as e:
            self.logger.warning(f'systemFontScale: cannot read the font scale: {e!r}')
            return 1.0
        return scale if math.isfinite(scale) and scale > 0 else 1.0

    @pyqtSlot(str, float, float, float, float)
    def setGestureExclusion(self, owner: str, x: float, y: float, width: float, height: float) -> None:
        """Platurum (BR-556): keep an area of the window from Android's system gestures (Back from the side edges with
        gesture navigation): a drag that starts there goes to the app. `owner` names the caller's area (one per caller;
        a new call replaces it, an empty one — width or height 0 — removes it); x, y, width, height in the logical px of
        the window (QML's scene, mapToItem(null, …); BR-561: not the screen's — Qt reports its window at the screen's
        origin even where Android draws it below the status bar, measured on Android 14). Every area kept goes to the
        window's content view at each change, in physical px (View.setSystemGestureExclusionRects, API 29+; the Java
        side posts it to the UI thread and does nothing below 29). Off Android only remembered."""
        if width > 0 and height > 0:
            area = (x, y, width, height)
            if self._gesture_exclusions.get(owner) == area:
                return
            self._gesture_exclusions[owner] = area
        elif self._gesture_exclusions.pop(owner, None) is None:
            return
        if not self.isAndroid():
            return
        # the scale of the window's screen (an external display has its own; no window in focus: the primary screen's)
        screen = w.screen() if (w := QGuiApplication.focusWindow()) is not None else QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen is not None else 1.0
        rects = []
        for key in sorted(self._gesture_exclusions):
            rects += [round(v * dpr) for v in self._gesture_exclusions[key]]
        try:
            if self._gesture_exclusion_class is None:
                self._gesture_exclusion_class = autoclass('org.electrum.ui.GestureExclusion')
            self._gesture_exclusion_class.set(jpythonActivity, rects)
        except Exception as e:
            self.logger.warning(f'setGestureExclusion: {type(e).__name__}: {e}')

    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self) -> bool:
        if not self.isAndroid():
            return False
        return bool(systemSdkVersion >= 35)

    @pyqtSlot(str, str, bool)
    def setSystemBarColors(self, status_bar: str, navigation_bar: str, light_bars: bool) -> None:
        """Android without edge-to-edge (below Android 15) only, where the page is not drawn under the system bars
        and the system draws them in the color of the activity theme: paints the status bar and the navigation bar
        with the given colors, with dark icons on them (light_bars) or light icons. Used by the Material 3 GUI.
        Qt paints the bars back in the theme color whenever the uiMode of the configuration changes (night mode,
        car or desk mode), so the caller paints again after a night mode change. Applied later, on the Android UI
        thread."""
        if not self.isAndroid() or self.enforcesEdgeToEdge() or self._system_bars_disabled:
            return
        self._system_bars_painted = True
        from android.runnable import run_on_ui_thread
        run_on_ui_thread(_android_paint_system_bars)(
            _color_to_jint(status_bar), _color_to_jint(navigation_bar), bool(light_bars))

    def resetSystemBarColors(self) -> None:
        """Ends setSystemBarColors for the rest of the process (later calls do nothing), and gives the bars it
        painted back to the theme, as Qt sets them at start. For the switch to the classic GUI when the Material 3
        one failed to load: objects of the failed GUI may still call setSystemBarColors."""
        self._system_bars_disabled = True
        if not self._system_bars_painted:
            return
        from android.runnable import run_on_ui_thread
        run_on_ui_thread(_android_restore_system_bars)()

    @profiler(min_threshold=0.02)
    def _getSystemBarHeight(self, bar_type: str) -> int:
        if not self.enforcesEdgeToEdge():
            return 0
        assert systemSdkVersion >= 30, \
            f"Android WindowInsets unavailable on {systemSdkVersion=}"
        try:
            root_insets = jview.getRootWindowInsets()
            window_insets_type = autoclass('android.view.WindowInsets$Type')

            if bar_type == 'status':
                ins = root_insets.getInsets(window_insets_type.statusBars())
            elif bar_type == 'navigation':
                ins = root_insets.getInsets(window_insets_type.navigationBars())
            else:
                raise ValueError(f"Invalid bar_type: {bar_type}")

            # Get the display metrics to convert pixels to dp
            display_metrics = jpythonActivity.getResources().getDisplayMetrics()
            density = display_metrics.density

            height = int(max(ins.bottom, ins.right, ins.left, ins.top, 0))
            if not height > 0:
                return 0

            # Convert from pixels to dp for QML
            height_dp = int(height / density)

            self.logger.debug(f"_getSystemBarHeight: {height=}, {height_dp=}, {bar_type=}")
            return max(0, height_dp)
        except Exception as e:
            self.logger.debug(f"{bar_type} fallback due to: {e!r}")
            return 0

    @pyqtSlot(result=int)
    def getStatusBarHeight(self) -> int:
        return self._getSystemBarHeight('status')

    @pyqtSlot(result=int)
    def getNavigationBarHeight(self) -> int:
        return self._getSystemBarHeight('navigation')

    @pyqtSlot(str, result=str)
    def escapeHtmlStr(self, rich_text: str):
        return html.escape(rich_text)


class LaunchSplash(QObject):
    """Platurum: hides Qt's launch splash on Android after the first frame of the app's window.

    Qt shows @drawable/splash over its window and would remove it as soon as the window is added, before the
    window's SurfaceView has a frame, which shows black for some hundred ms (track launch-frame, BR-18). The
    manifest makes that splash sticky (contrib/android/p4a_hook.py, add_sticky_splash), so it stays until `hide`
    is called, and this object is the only caller: after the first frameSwapped of the watched window (a short
    fade), or after BOUND_MS if no frame comes (at once), whichever is first, exactly once. A failed fade is
    retried once at once. Nothing raises out of it: a failure to watch hides at once.
    The watched window is the root that ElectrumGui loaded (Material 3, or the startup error screen); a window
    already shown inside the load is asked for one more frame, since its first one was drawn before the watch.
    One exception to "never left on the splash": while the Qt GUI thread is blocked after the load and before
    the first frame, the bound cannot run either, and the splash stays as long as the thread is blocked."""

    FADE_MS = 200
    BOUND_MS = 3000

    def __init__(self, hide: Callable[[int], None], *, parent: QObject = None, bound_ms: int = None):
        super().__init__(parent)
        self.logger = get_logger(__name__)
        self._hide = hide
        self._bound_ms = self.BOUND_MS if bound_ms is None else bound_ms  # another value only in tests
        self._timer = None  # type: Optional[QTimer]
        self._window = None  # type: Optional[QQuickWindow]
        self._started = time.monotonic()
        self.done = False
        self.reason = None  # type: Optional[str]

    def watch(self, window) -> None:
        self._started = time.monotonic()
        if not isinstance(window, QQuickWindow):
            self._finish('no window', 0)
            return
        try:
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.timeout.connect(self._on_bound)
            self._timer.start(self._bound_ms)
            self._window = window
            # frameSwapped is emitted from the render thread
            window.frameSwapped.connect(self._on_frame, Qt.ConnectionType.QueuedConnection)
            if window.isVisible():
                window.update()
        except Exception:
            self.logger.exception('launch splash: watch failed')
            self._finish('watch failed', 0)

    @pyqtSlot()
    def _on_frame(self):
        self._finish('first frame', self.FADE_MS)

    @pyqtSlot()
    def _on_bound(self):
        self._finish('bound', 0)

    def _finish(self, reason: str, duration_ms: int) -> None:
        if self.done:
            return
        self.done = True
        self.reason = reason
        if self._timer is not None:
            self._timer.stop()
        if self._window is not None:
            try:
                self._window.frameSwapped.disconnect(self._on_frame)
            except Exception:
                pass
        elapsed = round((time.monotonic() - self._started) * 1000)
        self.logger.info(f'launch splash hidden: {reason}, {elapsed} ms after the root loaded')
        try:
            self._hide(duration_ms)
        except Exception:
            self.logger.exception(f'launch splash: hide failed ({duration_ms} ms)')
            if duration_ms > 0:
                try:
                    self._hide(0)
                except Exception:
                    self.logger.exception('launch splash: hide failed (0 ms)')


def set_window_icon() -> None:
    """Platurum: the icon of the windows, for the systems that do not take it from the launcher entry"""
    QGuiApplication.setWindowIcon(QIcon(resource_path('gui', 'icons', 'platurum_notification_large.png')))


class ElectrumQmlApplication(QGuiApplication):

    _valid = True

    stopRequested = pyqtSignal()  # Platurum: ElectrumGui.stop, from any thread

    def __init__(self, args, *, config: 'SimpleConfig', daemon: 'Daemon', plugins: 'Plugins'):
        super().__init__(args)

        self.logger = get_logger(__name__)
        self.stopRequested.connect(self.quit, Qt.ConnectionType.QueuedConnection)
        if not platform.is_android():
            set_window_icon()

        # TODO QT6 order of declaration is important now?
        qmlRegisterType(QEAmount, 'org.electrum', 1, 0, 'Amount')
        qmlRegisterType(QEBytes, 'org.electrum', 1, 0, 'Bytes')
        qmlRegisterType(QENewWalletWizard, 'org.electrum', 1, 0, 'QNewWalletWizard')
        qmlRegisterType(QETermsOfUseWizard, 'org.electrum', 1, 0, 'QTermsOfUseWizard')
        qmlRegisterType(QEServerConnectWizard, 'org.electrum', 1, 0, 'QServerConnectWizard')
        qmlRegisterType(QEFilterProxyModel, 'org.electrum', 1, 0, 'FilterProxyModel')
        qmlRegisterType(QSortFilterProxyModel, 'org.electrum', 1, 0, 'QSortFilterProxyModel')

        qmlRegisterType(QEWallet, 'org.electrum', 1, 0, 'Wallet')
        qmlRegisterType(QEBitcoin, 'org.electrum', 1, 0, 'Bitcoin')
        qmlRegisterType(QEQRParser, 'org.electrum', 1, 0, 'QRParser')
        qmlRegisterType(QEFX, 'org.electrum', 1, 0, 'FX')
        qmlRegisterType(QETxFinalizer, 'org.electrum', 1, 0, 'TxFinalizer')
        qmlRegisterType(QEPIResolver, 'org.electrum', 1, 0, 'PIResolver')
        qmlRegisterType(QEInvoice, 'org.electrum', 1, 0, 'Invoice')
        qmlRegisterType(QEInvoiceParser, 'org.electrum', 1, 0, 'InvoiceParser')
        qmlRegisterType(QEAddressDetails, 'org.electrum', 1, 0, 'AddressDetails')
        qmlRegisterType(QETxDetails, 'org.electrum', 1, 0, 'TxDetails')
        qmlRegisterType(QEChannelOpener, 'org.electrum', 1, 0, 'ChannelOpener')
        qmlRegisterType(QEChannelBackupRestore, 'org.electrum', 1, 0, 'ChannelBackupRestore')
        qmlRegisterType(QESavedStateChoice, 'org.electrum', 1, 0, 'SavedStateChoice')  # BR-302 (plan v2 D6′)
        qmlRegisterType(QELnPaymentDetails, 'org.electrum', 1, 0, 'LnPaymentDetails')
        qmlRegisterType(QEChannelDetails, 'org.electrum', 1, 0, 'ChannelDetails')
        qmlRegisterType(QESwapHelper, 'org.electrum', 1, 0, 'SwapHelper')
        qmlRegisterType(QERequestDetails, 'org.electrum', 1, 0, 'RequestDetails')
        qmlRegisterType(QELnurlAuth, 'org.electrum', 1, 0, 'LnurlAuth')  # BR-567: one per login window
        qmlRegisterType(QEOfferPay, 'org.electrum', 1, 0, 'OfferPay')  # BR-616: one per offer payment page
        qmlRegisterType(QELnurlPay, 'org.electrum', 1, 0, 'LnurlPay')  # BR-676: one per LNURL-pay page
        qmlRegisterType(QETxRbfFeeBumper, 'org.electrum', 1, 0, 'TxRbfFeeBumper')
        qmlRegisterType(QETxCpfpFeeBumper, 'org.electrum', 1, 0, 'TxCpfpFeeBumper')
        qmlRegisterType(QETxCanceller, 'org.electrum', 1, 0, 'TxCanceller')
        qmlRegisterType(QETxSweepFinalizer, 'org.electrum', 1, 0, 'SweepFinalizer')
        qmlRegisterType(QEBip39RecoveryListModel, 'org.electrum', 1, 0, 'Bip39RecoveryListModel')
        qmlRegisterType(FeeSlider, 'org.electrum', 1, 0, 'FeeSlider')
        qmlRegisterType(QEVersionInfo, 'org.electrum', 1, 0, 'VersionInfo')
        # TODO QT6: these were declared as uncreatable, but that doesn't seem to work for pyqt6
        # qmlRegisterUncreatableType(QEAmount, 'org.electrum', 1, 0, 'Amount', 'Amount can only be used as property')
        # qmlRegisterUncreatableType(QENewWalletWizard, 'org.electrum', 1, 0, 'QNewWalletWizard', 'QNewWalletWizard can only be used as property')
        # qmlRegisterUncreatableType(QEServerConnectWizard, 'org.electrum', 1, 0, 'QServerConnectWizard', 'QServerConnectWizard can only be used as property')
        # qmlRegisterUncreatableType(QEFilterProxyModel, 'org.electrum', 1, 0, 'FilterProxyModel', 'FilterProxyModel can only be used as property')
        # qmlRegisterUncreatableType(QSortFilterProxyModel, 'org.electrum', 1, 0, 'QSortFilterProxyModel', 'QSortFilterProxyModel can only be used as property')

        self.engine = QQmlApplicationEngine(parent=self)
        break_qt_network()

        screensize = self.primaryScreen().size()

        qr_size = min(screensize.width(), screensize.height()) * 7/8
        self.qr_ip = QEQRImageProvider(qr_size)
        self.engine.addImageProvider('qrgen', self.qr_ip)
        self.qr_ip_exact = QEQRExactImageProvider(qr_size)  # Platurum (BR-193, D8″): a reply's text drawn exactly
        self.engine.addImageProvider('qrexact', self.qr_ip_exact)
        self.qr_ip_h = QEQRImageProviderHelper(qr_size)

        # add a monospace font as we can't rely on device having one
        self.fixedFont = 'PT Mono'
        not_loaded = get_font_id('PTMono-Regular.ttf') < 0
        not_loaded = get_font_id('PTMono-Bold.ttf') < 0 and not_loaded
        if not_loaded:
            self.logger.warning('Could not load font PT Mono')
            self.fixedFont = 'Monospace' # hope for the best

        self.context = self.engine.rootContext()
        self.plugins = plugins
        self.config = QEConfig(config)
        # Platurum (BR-256): right after QEConfig and before main.qml is loaded (qml/__init__.py), so that the terms key
        # still tells a fresh install from an update when QENews records the version it first knows the install by
        self.news = QENews(config, parent=self)
        self.network = QENetwork(daemon.network)
        self.daemon = QEDaemon(daemon, self.plugins)
        # Platurum (BR-259): the channel backup of every wallet the app loads runs its threads; they stop at the quit,
        # all of them within one deadline (edit E4 of the plan re-check)
        QEChannelBackup.autostart = True
        self.aboutToQuit.connect(QEChannelBackup.stop_all)
        self.appController = QEAppController(self, self.plugins)
        self.maxAmount = QEAmount(is_max=True)
        self.biometrics = QEBiometrics(config=config, parent=self)
        self.context.setContextProperty('AppController', self.appController)
        self.context.setContextProperty('Config', self.config)
        self.context.setContextProperty('News', self.news)
        self.context.setContextProperty('Network', self.network)
        self.context.setContextProperty('Daemon', self.daemon)
        self.context.setContextProperty('FixedFont', self.fixedFont)
        self.context.setContextProperty('MAX', self.maxAmount)
        self.context.setContextProperty('QRIP', self.qr_ip_h)
        self.context.setContextProperty('Biometrics', self.biometrics)
        self.context.setContextProperty('BUILD', {
            'app_version': version.PLATURUM_VERSION,  # Platurum: the app's own version (About)
            'electrum_version': version.ELECTRUM_VERSION,
            # Platurum (upstream-490 D8): components_m3/AboutPage.qml shows these three rows; upstream 4.9.0 dropped
            # them from the map for its "Technical details" (QEVersionInfo), which the M3 page does not use
            'protocol_version': f"[{version.PROTOCOL_VERSION_MIN}, {version.PROTOCOL_VERSION_MAX}]",
            'qt_version': QT_VERSION_STR,
            'pyqt_version': PYQT_VERSION_STR,
        })
        self.context.setContextProperty('UI_UNIT_NAME', {
            "FEERATE_SAT_PER_VBYTE": electrum.util.UI_UNIT_NAME_FEERATE_SAT_PER_VBYTE,
            "FEERATE_SAT_PER_VB":    electrum.util.UI_UNIT_NAME_FEERATE_SAT_PER_VB,
            "FIXED_SAT":             electrum.util.UI_UNIT_NAME_FIXED_SAT,
            "TXSIZE_VBYTES":         electrum.util.UI_UNIT_NAME_TXSIZE_VBYTES,
            "MEMPOOL_MB":            electrum.util.UI_UNIT_NAME_MEMPOOL_MB,
        })

        self.plugins.load_plugin_by_name('trustedcoin')

        qInstallMessageHandler(self.message_handler)

        # get notified whether root QML document loads or not
        self.engine.objectCreated.connect(self.objectCreated)

    def event(self, event):
        # Platurum: on a computer a request to end the program - ElectrumGui.stop, the end of the session (X11), the
        # menu of macOS - is not the close button of the window: nobody may be there to answer its question (main.qml,
        # onClosing), and the system does not wait for long.
        if event.type() == QEvent.Type.Quit and not platform.is_android():
            controller = getattr(self, 'appController', None)
            if controller is not None:
                controller.wantClose = True
        return super().event(event)

    # slot is called after loading root QML. If object is None, it has failed.
    @pyqtSlot('QObject*', 'QUrl')
    def objectCreated(self, object, url):
        self.engine.objectCreated.disconnect(self.objectCreated)
        if object is None:
            self._valid = False
            # the bars painted by a failed Material 3 GUI go back to the theme before the startup error screen
            # (components_m3/StartupError.qml) is loaded
            self.appController.resetSystemBarColors()
        else:
            # intent-replay (plan v2 D3, check E19): payment links are taken only into the Material 3 root, never into
            # the startup error screen (it has no handler; the links then wait for a later start)
            self.appController._m3_root = QUrl(url).path().endswith('components_m3/main.qml')
            self.appController.startup_finished()

    def message_handler(self, line, funct, file):
        # filter out common harmless messages
        if re.search('file:///.*TypeError: Cannot read property.*null$', file):
            return
        self.logger.warning(file)


class Exception_Hook(QObject, Logger):
    _report_exception = pyqtSignal(object, object, object)

    _INSTANCE = None  # type: Optional[Exception_Hook]  # singleton

    def __init__(self, *, slot):
        QObject.__init__(self)
        Logger.__init__(self)
        assert self._INSTANCE is None, "Exception_Hook is supposed to be a singleton"
        self.wallet_types_seen = set()  # type: Set[str]
        self.exception_ids_seen = set()  # type: Set[bytes]

        sys.excepthook = self.handler
        threading.excepthook = self.handler

        if slot:
            self._report_exception.connect(slot)
        EarlyExceptionsQueue.set_hook_as_ready()

    @classmethod
    def maybe_setup(cls, *, wallet: 'Abstract_Wallet' = None, slot=None) -> None:
        if not cls._INSTANCE:
            cls._INSTANCE = Exception_Hook(slot=slot)
        if wallet:
            cls._INSTANCE.wallet_types_seen.add(wallet.wallet_type)

    def handler(self, *exc_info):
        if len(exc_info) == 1:  # threading.excepthook passes a single ExceptHookArgs
            args = exc_info[0]
            exc_info = (args.exc_type, args.exc_value, args.exc_traceback)
        self.logger.error(f'exception caught by crash reporter {repr(exc_info[1])}', exc_info=exc_info)
        groupid_hash = BaseCrashReporter.get_traceback_groupid_hash(*exc_info)
        if groupid_hash in self.exception_ids_seen:
            return  # to avoid annoying the user, only show crash reporter once per exception groupid
        self.exception_ids_seen.add(groupid_hash)
        self._report_exception.emit(*exc_info)
