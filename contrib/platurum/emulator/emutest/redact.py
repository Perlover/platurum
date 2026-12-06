"""What reaches the evidence directory on disk (plan check E5): the probe's raw replies stay in /dev/shm/pemu-<run>; every
text copied out is redacted against the run's own invented seed words AND any run of three or more BIP39 words, whatever
the probe's `secure` flag says (a regression that drops the secure window must not leak the page it should hide), and a
tree whose reply says `secure: true` keeps no text at all.
"""
import json
import re

MASK = '[redacted]'
_WORD = re.compile(r"[A-Za-z]+")


def load_wordlist(path: str) -> frozenset:
    with open(path, encoding='utf-8') as f:
        return frozenset(w.strip().lower() for w in f if w.strip())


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


def redact_tree(reply: dict, seed_words, wordlist) -> dict:
    """a copy of a `tree` reply fit for disk"""
    out = json.loads(json.dumps(reply))
    secure = out.get('secure') is True
    for item in (out.get('result') or {}).get('items', []):
        for k in ('text', 'displayText', 'placeholderText', 'title'):
            if k in item:
                item[k] = MASK if secure else redact_text(item[k], seed_words, wordlist)
    return out
