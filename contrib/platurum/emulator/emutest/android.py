"""Android's own oracles (BR-459, plan v2 D4, D13): what the system says about the app, never what the app says.

  notifications(dump)   `dumpsys notification --noredact` → [{pkg, id, when, title, text}] (V6: texts present)
  process_state(dump)   `dumpsys activity processes <pkg>` → {procstate, frozen}

The formats are those track hold-on-create read on this emulator image (its tools/dr.py: `NotificationRecord(… pkg=…
id=…`, `android.text=String (…)`, `when=<ms>`, `curProcState=<n>`, `isFrozen=<bool>`); the cells parse excerpts
recorded on the device by this track (fixtures/), not formats written from memory.
`when=` is the Builder's build time on the device's wall clock in ms (the app sets no `setWhen`: qeapp.py
`_notify_android`) — compared with the device's own clock (`date +%s`), never the host's.
"""
import re

_SPLIT = re.compile(r'(?=^\s*NotificationRecord\()', re.M)
_HEAD = re.compile(r'NotificationRecord\([^\n]*?\bpkg=(\S+)[^\n]*?\bid=(-?\d+)\b')
_WHEN = re.compile(r'^\s*when=(\d+)', re.M)
_TITLE = re.compile(r'android\.title=\w+ \((.*?)\)\s*$', re.M)
_TEXT = re.compile(r'android\.text=\w+ \((.*?)\)\s*$', re.M)
_WS = re.compile(r'[\s   ]+')


def norm(text: str) -> str:
    """every kind of space as one plain space (amounts are printed with U+00A0/U+202F)"""
    return _WS.sub(' ', text or '').strip()


def notifications(dump: str, pkg: str = None) -> list:
    out = []
    for part in _SPLIT.split(dump or ''):
        h = _HEAD.search(part)
        if not h:
            continue
        if pkg is not None and h.group(1) != pkg:
            continue
        when = _WHEN.search(part)
        title = _TITLE.search(part)
        text = _TEXT.search(part)
        out.append({'pkg': h.group(1), 'id': int(h.group(2)), 'when': int(when.group(1)) if when else None,
                    'title': norm(title.group(1)) if title else None, 'text': norm(text.group(1)) if text else None})
    return out


def process_state(dump: str) -> dict:
    st = re.search(r'curProcState=(\d+)', dump or '')
    fr = re.search(r'isFrozen=(\w+)', dump or '')
    return {'procstate': int(st.group(1)) if st else None,
            'frozen': None if not fr else fr.group(1) == 'true'}
