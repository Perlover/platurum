"""Platurum release (BR-366): prove that a signed APK is exactly our unsigned build plus an APK Signature Scheme v2 + v3
signing block of one certificate, and nothing else.

usage: python3 -I apk-entries.py UNSIGNED.apk SIGNED.apk CERT_SHA256_HEX

release-tag.sh --finish runs it on its own saved copy of the unsigned build (never the copy that travelled to the
signing computer) and on its own copy of the signed file, before release-key.sh verify proves the signatures. Exit 0 and
the line "apk-entries: OK <n> entries" when, with c the unsigned file's central directory offset and e its end of central
directory record's offset (the record that ends the file, with no comment):

    SIGNED == UNSIGNED[:c] + g zero bytes + B + UNSIGNED[c:e] + EOCD'

where g = (4096 - c mod 4096) mod 4096, EOCD' is the unsigned record with its central directory offset set to
c + g + len(B), that offset a multiple of 4096, and B one APK Signing Block (both size fields equal, the magic) holding
exactly one v2 pair (0x7109871a), one v3 pair (0xf05368c0) and at most one padding pair (0x42726577, all zero bytes) —
no other pair. In v2 and in v3: exactly one signer and no byte after it; the SHA-256 of the first certificate of its
signed data is CERT_SHA256_HEX; v2's additional attributes only 0xbeeff00d (stripping protection), v3's none (a
proof-of-rotation attribute 0x3ba06f8c names a key lineage); no byte after the signer's public key. The signatures
themselves are not checked here: release-key.sh verify does that. The unsigned file must hold no signing block. Any
other difference: exit 1 and one line naming the first one found. It only reads the two files.
"""
import hashlib
import struct
import sys
import zipfile

EOCD_SIG = b'PK\x05\x06'
EOCD_LEN = 22
MAGIC = b'APK Sig Block 42'
V2 = 0x7109871a
V3 = 0xf05368c0
PADDING = 0x42726577
ALLOWED = {V2: 'v2', V3: 'v3', PADDING: 'padding'}
V2_STRIPPING_PROTECTION = 0xbeeff00d
ALIGN = 4096


class Refused(Exception):
    pass


def eocd_of(data, what):
    """the offset of the end of central directory record that ends the file (no archive comment)"""
    e = len(data) - EOCD_LEN
    if e < 0 or data[e:e + 4] != EOCD_SIG:
        raise Refused('%s does not end with an end of central directory record without a comment' % what)
    if struct.unpack_from('<H', data, e + 20)[0] != 0:
        raise Refused('%s carries an archive comment' % what)
    return e


def first_difference(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n


class Reader:
    """little-endian, length-prefixed fields of a signing block value; every read is bounded"""

    def __init__(self, data, what):
        self.data, self.pos, self.what = data, 0, what

    def need(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise Refused('%s is truncated' % self.what)

    def u32(self):
        self.need(4)
        v = struct.unpack_from('<I', self.data, self.pos)[0]
        self.pos += 4
        return v

    def prefixed(self, what):
        n = self.u32()
        self.need(n)
        r = Reader(self.data[self.pos:self.pos + n], what)
        self.pos += n
        return r

    def rest(self):
        return self.data[self.pos:]

    def done(self):
        return self.pos == len(self.data)


def check_scheme(value, name, cert, allowed_attributes):
    # the pair value is the signer sequence and nothing after it; a signer is its signed data, (v3) its SDK range, its
    # signatures and its public key, and nothing after them — bytes outside the signed data are covered by no signature
    # and apksigner skips them, so they are refused here
    block = Reader(value, name + ' block')
    signers = block.prefixed(name + ' signers')
    if not block.done():
        raise Refused('the %s block holds bytes after its signers' % name)
    count = 0
    while not signers.done():
        signer = signers.prefixed(name + ' signer')
        count += 1
        if count > 1:
            raise Refused('the %s block holds more than one signer' % name)
        signed = signer.prefixed(name + ' signed data')
        signed.prefixed(name + ' digests')
        certs = signed.prefixed(name + ' certificates')
        if certs.done():
            raise Refused('the %s signer carries no certificate' % name)
        first = certs.prefixed(name + ' certificate').rest()
        got = hashlib.sha256(first).hexdigest()
        if got != cert:
            raise Refused('the %s signer certificate is %s, expected %s' % (name, got, cert))
        if name == 'v3':
            signed.u32()   # minSdkVersion
            signed.u32()   # maxSdkVersion
        attributes = signed.prefixed(name + ' additional attributes')
        while not attributes.done():
            attribute = attributes.prefixed(name + ' attribute')
            aid = attribute.u32()
            if aid not in allowed_attributes:
                raise Refused('the %s signer carries the attribute 0x%08x' % (name, aid))
        if name == 'v3':
            signer.u32()   # minSdkVersion
            signer.u32()   # maxSdkVersion
        signer.prefixed(name + ' signatures')
        signer.prefixed(name + ' public key')
        if not signer.done():
            raise Refused('the %s signer holds bytes after its public key' % name)
    if count != 1:
        raise Refused('the %s block holds no signer' % name)


def prove(unsigned, signed, cert):
    ue = eocd_of(unsigned, 'the unsigned APK')
    c = struct.unpack_from('<I', unsigned, ue + 16)[0]
    if c > ue:
        raise Refused('the unsigned APK names a central directory offset beyond its end record')
    if c >= 24 and unsigned[c - 16:c] == MAGIC:
        raise Refused('the unsigned APK already holds a signing block')
    se = eocd_of(signed, 'the signed APK')
    cs = struct.unpack_from('<I', signed, se + 16)[0]
    i = first_difference(signed[:c], unsigned[:c])
    if i < c:
        raise Refused('the signed APK differs from the unsigned build at offset %d (inside the entries)' % i)
    g = (ALIGN - c % ALIGN) % ALIGN
    gap = signed[c:c + g]
    if len(gap) < g or gap != bytes(g):
        bad = next((k for k, b in enumerate(gap) if b != 0), len(gap))
        raise Refused('the signed APK holds a non-zero byte at offset %d before its signing block' % (c + bad))
    b0 = c + g
    if cs % ALIGN != 0:
        raise Refused('the signed APK central directory offset %d is not a multiple of %d' % (cs, ALIGN))
    if cs < b0 + 32 or cs > se or signed[cs - 16:cs] != MAGIC:
        raise Refused('the signed APK has no signing block right before its central directory')
    size1 = struct.unpack_from('<Q', signed, b0)[0]
    size2 = struct.unpack_from('<Q', signed, cs - 24)[0]
    if size1 != size2 or b0 + 8 + size1 != cs:
        raise Refused('the signed APK signing block does not span exactly from offset %d to its central directory' % b0)
    tail = unsigned[c:ue] + unsigned[ue:ue + 16] + struct.pack('<I', cs) + unsigned[ue + 20:]
    got_tail = signed[cs:]
    if got_tail != tail:
        k = first_difference(got_tail, tail)
        if k >= len(tail):
            raise Refused('the signed APK holds bytes after its end record')
        if k < ue - c:
            raise Refused('the signed APK central directory differs from the unsigned build at its byte %d' % k)
        raise Refused('the signed APK end record differs from the unsigned build beyond its central directory offset')
    # the pairs
    pairs, p, end = {}, b0 + 8, cs - 24
    while p < end:
        if p + 12 > end:
            raise Refused('the signing block holds a truncated pair at offset %d' % p)
        n = struct.unpack_from('<Q', signed, p)[0]
        if n < 4 or p + 8 + n > end:
            raise Refused('the signing block holds a pair of a bad length at offset %d' % p)
        pid = struct.unpack_from('<I', signed, p + 8)[0]
        if pid not in ALLOWED:
            raise Refused('the signing block holds a pair with id 0x%08x (only v2, v3 and padding are allowed)' % pid)
        if pid in pairs:
            raise Refused('the signing block holds the %s pair twice' % ALLOWED[pid])
        pairs[pid] = signed[p + 12:p + 8 + n]
        p += 8 + n
    for pid in (V2, V3):
        if pid not in pairs:
            raise Refused('the signing block lacks the %s pair' % ALLOWED[pid])
    if PADDING in pairs and pairs[PADDING] != bytes(len(pairs[PADDING])):
        raise Refused('the signing block padding holds a non-zero byte')
    check_scheme(pairs[V2], 'v2', cert, {V2_STRIPPING_PROTECTION})
    check_scheme(pairs[V3], 'v3', cert, set())


def main(argv):
    if len(argv) != 4:
        print('usage: apk-entries.py UNSIGNED.apk SIGNED.apk CERT_SHA256_HEX', file=sys.stderr)
        return 2
    cert = argv[3]
    if len(cert) != 64 or any(ch not in '0123456789abcdef' for ch in cert):
        print('apk-entries: refused: CERT_SHA256_HEX must be 64 lowercase hex digits', file=sys.stderr)
        return 2
    try:
        with open(argv[1], 'rb') as f:
            unsigned = f.read()
        with open(argv[2], 'rb') as f:
            signed = f.read()
        prove(unsigned, signed, cert)
        with zipfile.ZipFile(argv[1]) as z:
            n = len(z.infolist())
    except Refused as e:
        print('apk-entries: refused: %s' % e, file=sys.stderr)
        return 1
    except (OSError, zipfile.BadZipFile, struct.error) as e:
        print('apk-entries: refused: %s' % str(e).encode('unicode_escape').decode('ascii'), file=sys.stderr)
        return 1
    print('apk-entries: OK %d entries' % n)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
