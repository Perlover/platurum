"""Platurum (BR-256): the red dots of "What's new" and the notes of the versions (design whats-new v2, sections 4, 6, 8).

The mechanism of the dots, the one place that decides them (the rule for later news items: BR-257):
- A news item is a place a person must open for its dot to go out; it has an id and a path, the chain of nodes from
  the top item: the release notes are the item 'whatsnew' at 'settings/about/version' (the Settings tab, the row
  "About" of its list, the version row of the About page).
- A node is lit while an item under it is lit (its path starts with the node's path); `lit` is the list of the lit
  nodes. Only the items of the chain show a dot, one per node; nothing else does (no other way to the same page).
- Only opening the item itself puts its dot out (markSeen); opening Settings or About does not; nothing is written by a
  timer, by a start or by opening the notes again while no dot is lit.
- The notes ('whatsnew') are lit while the app holds notes of a version v with seen < v <= current; a later item of
  NEWS_ITEMS is lit while installed_from < since <= current and its id was never opened.

Stored in the app's config (simple_config.py NEWS_INSTALLED_FROM, NEWS_SEEN, WHATSNEW_FROM), never in a wallet:
- installed_from is written ONCE, by the constructor, which qeapp.py runs right after QEConfig and so before main.qml
  shows the terms of use to a fresh install and writes their key: a missing key with the terms already accepted by an
  earlier build (TERMS_OF_USE_ACCEPTED > 0) means an update from a build without this mechanism (WHATSNEW_FLOOR);
  with the terms key 0 it is a fresh install (the current version: nothing is new to it).
- seen of the notes is news_seen['whatsnew'], else installed_from.

The notes: <version>/<lang>.txt under the copy the APK build makes (electrum/platurum_release_notes, make_apk.sh) or,
run from the source tree, contrib/platurum/release-notes; one line per item, "• " then the item (the format and the
check: contrib/platurum/release-notes/check.py). At the start only the version directories are listed; the files are
read when the sheet is opened, the one of the app's language or en.txt. A file that cannot be read is skipped, with
a line in the log. The button "Earlier versions" of the sheet (BR-263) asks earlier(below, n) for the next older
versions below the lowest one shown, and hasEarlier(below); both only read.
"""
import os
from typing import NamedTuple, Optional, Sequence

from PyQt6.QtCore import pyqtProperty, pyqtSignal, pyqtSlot, QObject

from electrum import util, version
from electrum.logging import get_logger

# the last version without this mechanism: no version up to it ever has notes (release-tag.sh and
# contrib/platurum/release-notes/check.py carry the same number)
WHATSNEW_FLOOR = '1.0.0'

WHATSNEW_ID = 'whatsnew'
WHATSNEW_PATH = 'settings/about/version'


class NewsItem(NamedTuple):
    id: str
    path: str   # the nodes from the top item, e.g. 'settings/about/version'
    since: str  # the version the item came with


# the later news items (BR-257): a row lives two releases after `since`, then the chain removes it
NEWS_ITEMS = ()  # type: Sequence[NewsItem]

_HERE = os.path.dirname(os.path.abspath(__file__))
_PACKAGE = os.path.dirname(os.path.dirname(_HERE))  # electrum/
NOTES_DIRS = (
    os.path.join(_PACKAGE, 'platurum_release_notes'),  # the APK (make_apk.sh copies contrib/platurum/release-notes)
    os.path.join(os.path.dirname(_PACKAGE), 'contrib', 'platurum', 'release-notes'),  # the source tree
)


def _vt(v: str) -> Optional[tuple]:
    try:
        t = util.versiontuple(v)
    except (AttributeError, TypeError, ValueError):
        return None
    return t if len(t) == 3 else None


def find_notes_dir() -> Optional[str]:
    for d in NOTES_DIRS:
        if os.path.isdir(d):
            return d
    return None


def list_note_versions(notes_dir: Optional[str]) -> list:
    """the version directories of notes_dir above WHATSNEW_FLOOR, oldest first"""
    if not notes_dir:
        return []
    try:
        names = os.listdir(notes_dir)
    except OSError:
        return []
    floor = _vt(WHATSNEW_FLOOR)
    found = []
    for name in names:
        t = _vt(name)
        if t is not None and t > floor and os.path.isdir(os.path.join(notes_dir, name)):
            found.append(name)
    return sorted(found, key=_vt)


def read_note_items(path: str) -> list:
    """the items of one notes file (each line "• item"); raises on a file that is not one"""
    with open(path, 'rb') as f:
        text = f.read().decode('utf-8')
    items = []
    for line in text.split('\n'):
        if line == '':
            continue
        if not line.startswith('• ') or line[2:].strip() == '':
            raise ValueError(f'not an item: {line[:40]!r}')
        items.append(line[2:].strip())
    if not items:
        raise ValueError('no items')
    return items


class QENews(QObject):
    _logger = get_logger(__name__)

    litChanged = pyqtSignal()

    def __init__(self, config, *, current_version: str = None, notes_dir: str = None, items=None,
                 debug_build: bool = None, language: str = None, parent=None):
        super().__init__(parent)
        self.config = config
        self._current = current_version or version.PLATURUM_VERSION
        self._notes_dir = notes_dir if notes_dir is not None else find_notes_dir()
        self._items = tuple(NEWS_ITEMS if items is None else items)
        self._debug_build = debug_build
        self._language = language
        if _vt(config.NEWS_INSTALLED_FROM or '') is None:
            # written once, here (before main.qml writes the key of the terms on a fresh install)
            accepted_before = (config.TERMS_OF_USE_ACCEPTED or 0) > 0
            config.NEWS_INSTALLED_FROM = WHATSNEW_FLOOR if accepted_before else self._current
        self._versions = [v for v in list_note_versions(self._notes_dir) if _vt(v) <= _vt(self._current)]
        self._lit = self._compute_lit()

    # ------------------------------------------------------------------ the stored state
    def _seen_map(self) -> dict:
        try:
            seen = self.config.NEWS_SEEN
        except ValueError:
            seen = None
        return dict(seen) if isinstance(seen, dict) else {}

    def _installed_from(self) -> str:
        return self.config.NEWS_INSTALLED_FROM

    def _whatsnew_seen(self) -> str:
        v = self._seen_map().get(WHATSNEW_ID)
        return v if _vt(v) is not None else self._installed_from()

    def _whatsnew_lit(self) -> bool:
        seen = _vt(self._whatsnew_seen())
        return any(_vt(v) > seen for v in self._versions)

    def _item_lit(self, item: NewsItem) -> bool:
        since = _vt(item.since)
        return (since is not None and _vt(self._installed_from()) < since <= _vt(self._current)
                and item.id not in self._seen_map())

    def _compute_lit(self) -> list:
        paths = []
        if self._whatsnew_lit():
            paths.append(WHATSNEW_PATH)
        paths += [item.path for item in self._items if self._item_lit(item)]
        nodes = []
        for path in paths:
            parts = path.split('/')
            for i in range(1, len(parts) + 1):
                node = '/'.join(parts[:i])
                if node not in nodes:
                    nodes.append(node)
        return nodes

    def _update(self):
        lit = self._compute_lit()
        if lit != self._lit:
            self._lit = lit
            self.litChanged.emit()

    # ------------------------------------------------------------------ QML
    @pyqtProperty('QVariantList', notify=litChanged)
    def lit(self):
        return list(self._lit)

    @pyqtProperty(bool, constant=True)
    def hasNotes(self) -> bool:
        """the version row opens the sheet (there are notes of a version up to the current one)"""
        return bool(self._versions)

    @pyqtProperty(bool, constant=True)
    def canResetForTest(self) -> bool:
        if self._debug_build is None:
            try:
                self._debug_build = util.is_android_debug_apk()
            except Exception as e:
                self._logger.warning(f'cannot tell a debug build: {type(e).__name__}')
                self._debug_build = False
        return bool(self._debug_build)

    def shown_versions(self) -> list:
        """the versions the sheet shows, newest first (design 6.3)"""
        versions = self._versions
        if not versions:
            return []
        if self._whatsnew_lit():
            seen = _vt(self._whatsnew_seen())
            span = [v for v in versions if _vt(v) > seen]
        else:
            bottom = _vt(self.config.WHATSNEW_FROM or '')
            top = min(_vt(self._whatsnew_seen()), _vt(self._current))
            span = [v for v in versions if bottom is not None and bottom < _vt(v) <= top]
            if not span:
                span = [versions[-1]]
        return list(reversed(span))

    def _app_language(self) -> str:
        if self._language is None:
            from electrum.gui.default_lang import get_default_language
            self._language = self.config.LOCALIZATION_LANGUAGE or get_default_language(gui_name='qml')
        return self._language

    def _read_version(self, v: str) -> Optional[list]:
        """the items of version v in the app's language, else en.txt; None when neither file can be read"""
        lang = self._app_language()
        d = os.path.join(self._notes_dir, v)
        names = [f'{lang}.txt', 'en.txt'] if lang and lang != 'en' else ['en.txt']
        for name in names:
            path = os.path.join(d, name)
            if not os.path.isfile(path):
                continue
            try:
                return read_note_items(path)
            except Exception as e:
                self._logger.warning(f'release notes {v}/{name} skipped: {type(e).__name__}')
        return None

    @pyqtSlot(result='QVariantList')
    def notes(self):
        """[{version, items}] of the sheet, newest first, in the app's language (a version without a readable file of
        it nor en.txt is left out)"""
        out = []
        for v in self.shown_versions():
            items = self._read_version(v)
            if items is not None:
                out.append({'version': v, 'items': items})
        return out

    @pyqtSlot(str, int, result='QVariantList')
    def earlier(self, below: str, n: int):
        """the button "Earlier versions" of the sheet (BR-263, design 6.3): [{version, items}] of at most n versions
        older than `below` (the lowest version the sheet shows) whose notes can be read, newest first. Read only: the
        record of the news and the dots stay as they are."""
        top = _vt(below)
        out = []
        if top is None or n <= 0:
            return out
        for v in reversed(self._versions):
            if len(out) >= n:
                break
            if _vt(v) >= top:
                continue
            items = self._read_version(v)
            if items is not None:
                out.append({'version': v, 'items': items})
        return out

    @pyqtSlot(str, result=bool)
    def hasEarlier(self, below: str) -> bool:
        """a version older than `below` has notes that can be read (the button "Earlier versions" is shown)"""
        return bool(self.earlier(below, 1))

    @pyqtSlot(str)
    def markSeen(self, item_id: str):
        """the item was opened by the person (for the notes: the sheet was made and started to show)"""
        seen = self._seen_map()
        if item_id == WHATSNEW_ID:
            if not self._whatsnew_lit():
                return  # shown again: nothing is written
            before = self._whatsnew_seen()
            # max: a build rolled back to an older version never lowers the mark
            seen[WHATSNEW_ID] = before if _vt(before) > _vt(self._current) else self._current
            self.config.WHATSNEW_FROM = before
            self.config.NEWS_SEEN = seen
        else:
            item = next((i for i in self._items if i.id == item_id), None)
            if item is None or not self._item_lit(item):
                return
            seen[item_id] = self._current
            self.config.NEWS_SEEN = seen
        self._update()

    @pyqtSlot()
    def resetForTest(self):
        """debug builds only (a long press on the version row): the record of the news is erased, the dots come back"""
        if not self.canResetForTest:
            return
        self.config.NEWS_SEEN = None
        self.config.WHATSNEW_FROM = None
        self._logger.info('news record erased for a test (debug build)')
        self._update()
