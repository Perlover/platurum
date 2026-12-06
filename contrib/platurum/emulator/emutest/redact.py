"""What reaches the evidence directory on disk (plan check E5, review round 1 R3): the probe's raw replies stay in
/dev/shm/pemu-<run>; EVERY text copied out — the probe's tree, the uiautomator dumps, the verdict (check messages,
detector lines, errors, measurements), the logcat and the emulator's log, line by line — is redacted against the run's
own invented seed words AND any run of three or more BIP39 words, whatever the probe's `secure` flag says (a regression
that drops the secure window must not leak the page it should hide). A run of BIP39 words is found inside one text and
ACROSS consecutive items of a tree (M3SeedWords shows a seed one word per item: «1.», «abandon», «2.», «ability», …).
A tree whose reply says `secure: true` keeps no text at all.
"""
import json
import re

MASK = '[redacted]'
_WORD = re.compile(r"[A-Za-z]+")
TEXT_KEYS = ('text', 'displayText', 'placeholderText', 'title')
# the verdict's fields that are the harness's own identifiers or hashes, never a text of the screen: kept as they are
VERDICT_KEEP = frozenset(('id', 'title', 'status', 'kind', 'fault', 'check', 'scenario', 'layer', 'target', 'run', 'ref',
                          'format', 'result', 'evidence', 'apk', 'images', 'harness', 'loaded'))
_XML_TEXT = re.compile(r'(\s(?:text|content-desc|hint|title)=")([^"]*)(")')


def load_wordlist(path: str) -> frozenset:
    with open(path, encoding='utf-8') as f:
        return frozenset(w.strip().lower() for w in f if w.strip())


def load_seed(path: str) -> list:
    """the run's invented seed as stand.sh wrote it (the CLI's JSON string)"""
    with open(path, encoding='utf-8') as f:
        return f.read().strip().strip('"').split()


def redact_text(text: str, seed_words, wordlist, run=3) -> str:
    if not text:
        return text
    seed = {w.lower() for w in seed_words}
    tokens = list(_WORD.finditer(text))
    spans = []
    i = 0
    while i < len(tokens):
        j = i
        while j < len(tokens) and tokens[j].group().lower() in wordlist:
            # consecutive: only spaces/punctuation without letters between the words
            if j > i and _WORD.search(text[tokens[j - 1].end():tokens[j].start()]):
                break
            j += 1
        if j - i >= run:
            spans.append((tokens[i].start(), tokens[j - 1].end()))
            i = j
        else:
            if tokens[i].group().lower() in seed:
                spans.append((tokens[i].start(), tokens[i].end()))
            i += 1
    for a, b in reversed(spans):
        text = text[:a] + MASK + text[b:]
    return text


def _redact_items(items, seed_words, wordlist, run=3):
    """items: a list of lists of texts (one list per item of a screen, in screen order). Returns (the redacted lists,
    the number of texts changed). A run of items whose every word is a BIP39 word — items without letters between them
    skipped, an item with any other word ending it — is masked whole once it holds `run` words; then each text alone.
    The same text on consecutive items is one text on screen (a button, its content item and its label all carry
    «Receive» — measured on the recorded trees of this track): counted once."""
    out = [list(texts) for texts in items]
    whole = set()
    group, n = [], 0
    prev = None

    def close():
        nonlocal group, n
        if n >= run:
            whole.update(group)
        group, n = [], 0

    for idx, texts in enumerate(items):
        words = [[m.group().lower() for m in _WORD.finditer(t or '')] for t in texts]
        if not any(words):
            continue                      # «1.», «2 500 000»: no letters, neither in a run nor its end
        if all(w in wordlist for ws in words for w in ws):
            group.append(idx)
            if tuple(texts) != prev:
                n += max(len(ws) for ws in words)
        else:
            close()
        prev = tuple(texts)
    close()
    changed = 0
    for idx, texts in enumerate(out):
        for k, t in enumerate(texts):
            new = (MASK if t else t) if idx in whole else redact_text(t, seed_words, wordlist, run)
            if new != t:
                texts[k] = new
                changed += 1
    return out, changed


def redact_tree(reply: dict, seed_words, wordlist) -> dict:
    """a copy of a `tree` reply fit for disk; `redacted` = how many of its texts were masked (the runner photographs no
    screen with a masked text: a picture cannot be redacted)"""
    out = json.loads(json.dumps(reply))
    secure = out.get('secure') is True
    its = (out.get('result') or {}).get('items', [])
    keys = [[k for k in TEXT_KEYS if isinstance(it.get(k), str)] for it in its]
    if secure:
        changed = 0
        for it, ks in zip(its, keys):
            for k in ks:
                it[k] = MASK
                changed += 1
    else:
        texts, changed = _redact_items([[it[k] for k in ks] for it, ks in zip(its, keys)], seed_words, wordlist)
        for it, ks, ts in zip(its, keys, texts):
            for k, t in zip(ks, ts):
                it[k] = t
    out['redacted'] = changed
    return out


def redact_xml(xml: str, seed_words, wordlist) -> str:
    """a uiautomator dump: the screen's texts are the values of text / content-desc / hint / title, in document order —
    they get the tree's rules (a run across consecutive nodes, then each text); the markup is kept, and the run's seed
    words are masked anywhere in it"""
    ms = list(_XML_TEXT.finditer(xml))
    texts, _changed = _redact_items([[m.group(2)] for m in ms], seed_words, wordlist)
    parts, pos = [], 0
    for m, (t,) in zip(ms, texts):
        parts += [xml[pos:m.start(2)], t]
        pos = m.end(2)
    parts.append(xml[pos:])
    seed = {w.lower() for w in seed_words}
    return _WORD.sub(lambda m: MASK if m.group().lower() in seed else m.group(), ''.join(parts))


def redact_lines(text: str, seed_words, wordlist) -> str:
    """a log or any other text, line by line (a run never crosses a line)"""
    return '\n'.join(redact_text(line, seed_words, wordlist) for line in text.split('\n'))


def redact_obj(obj, seed_words, wordlist, keep=VERDICT_KEEP):
    """a copy of a JSON-like value (the verdict) with every string redacted, except the fields named in `keep`"""
    if isinstance(obj, dict):
        return {k: (v if k in keep else redact_obj(v, seed_words, wordlist, keep)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v, seed_words, wordlist, keep) for v in obj]
    if isinstance(obj, str):
        return redact_lines(obj, seed_words, wordlist)
    return obj


def redact_file(src: str, dst: str, seed_words, wordlist):
    """the logcat copy (R3): line by line, streamed (a 45-minute logcat is tens of megabytes)"""
    with open(src, encoding='utf-8', errors='replace', newline='') as fi, \
            open(dst, 'w', encoding='utf-8', newline='') as fo:
        for line in fi:
            body = line.rstrip('\r\n')
            fo.write(redact_text(body, seed_words, wordlist) + line[len(body):])
