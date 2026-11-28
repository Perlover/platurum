"""Platurum release (BR-182): prove that a signed Google Play bundle is the unsigned one plus its JAR signature.

usage: python3 -I aab-entries.py UNSIGNED.aab SIGNED.aab

release-tag.sh runs it after release-key.sh signed the bundle with the upload key (alias "upload"). Exit 0 and the line
"aab-entries: OK <n> entries" when every entry of UNSIGNED is in SIGNED with the same data (each entry's data read and
hashed, never the header's CRC alone), SIGNED has no other entry outside META-INF/, and its META-INF/ holds nothing but
the signature jarsigner writes for that alias: MANIFEST.MF, UPLOAD.SF, UPLOAD.RSA and at most the directory entry
META-INF/ itself. UNSIGNED must hold no META-INF/ entry at all. Any other difference: exit 1 and a line naming the first
offending entry. It only reads the two files (zipfile, nothing is extracted or run).
The entry names were chosen by the networked build container: a refusal shows every character outside printable
ASCII, and the backslash, as its Python escape (\\x1b, \\u2028, \\\\), so no control sequence reaches the terminal.
"""
import hashlib
import sys
import zipfile

SIGNATURE = {'META-INF/MANIFEST.MF', 'META-INF/UPLOAD.SF', 'META-INF/UPLOAD.RSA'}
DIRECTORY = 'META-INF/'


def shown(text):
    """text as printable ASCII: what ascii() writes inside its quotes (the quotes themselves left as they are)"""
    return text.encode('unicode_escape').decode('ascii')


def refuse(message):
    print('aab-entries: refused: %s' % shown(message), file=sys.stderr)
    return 1


def digests(path):
    """{entry name: sha256 of its data}; a name twice in one archive is refused"""
    out = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.filename in out:
                raise ValueError('%s holds the entry %s twice' % (path, info.filename))
            h = hashlib.sha256()
            with z.open(info) as f:
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
            out[info.filename] = h.hexdigest()
    return out


def main(argv):
    if len(argv) != 3:
        print('usage: aab-entries.py UNSIGNED.aab SIGNED.aab', file=sys.stderr)
        return 2
    try:
        unsigned, signed = digests(argv[1]), digests(argv[2])
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        return refuse(str(e))
    for name in sorted(unsigned):
        if name.startswith('META-INF/'):
            return refuse('the unsigned bundle holds %s' % name)
        if name not in signed:
            return refuse('%s is missing from the signed bundle' % name)
        if signed[name] != unsigned[name]:
            return refuse('%s differs in the signed bundle' % name)
    for name in sorted(signed):
        if name in unsigned:
            continue
        if name.startswith('META-INF/'):
            if name in SIGNATURE or name == DIRECTORY:
                continue
            return refuse('the signed bundle holds %s beyond its signature' % name)
        return refuse('the signed bundle holds %s, which the unsigned one does not' % name)
    missing = sorted(SIGNATURE - set(signed))
    if missing:
        return refuse('the signed bundle lacks %s' % missing[0])
    print('aab-entries: OK %d entries' % len(unsigned))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
