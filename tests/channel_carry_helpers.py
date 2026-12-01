"""Platurum, track state-carry (BR-299 part 1), plan v2: helpers of the cells of field 5 — values and TLVs typed by hand
from plan v2 D1 (never by the code under test), the hash chain of D2 computed here, a TLV splitter, and the reader of
the base revision 49f691686 frozen as its text (the build every older phone runs). `tests/channel_backup_helpers.py` is
shared with another track and is not edited: what these cells need of their own lives here.
"""
import hashlib
from typing import Iterable, List, Sequence, Tuple

from electrum import transaction
from electrum.lnutil import (ChannelBackupPackageError, ChannelStateRecord, CHANNEL_BACKUP_PACKAGE_VERSION,
                             CHANNEL_STATES_FIELD_VERSION, CHANNEL_STATES_OMITTED)
from electrum.transaction import BCDataStream


def cs(n: int) -> bytes:
    """Bitcoin's compact_size, typed here (n < 2**16)"""
    return bytes([n]) if n < 253 else bytes([253]) + n.to_bytes(2, 'little')


def f5_by_hand(ids: Sequence[bytes], records: Sequence[bytes], *, version=1, flags=0, k=None, n=None, sort=True,
               tail=b'') -> bytes:
    """the value of field 5 as plan v2 D1 lays it out: u8 version || u8 flags || compact k || k ids || compact n ||
    n * (compact len || record); `sort` False keeps the order given (the cells of a writer that does not sort)"""
    ids = sorted(ids) if sort else list(ids)
    records = sorted(records) if sort else list(records)
    out = bytes([version, flags]) + cs(len(ids) if k is None else k) + b''.join(ids)
    out += cs(len(records) if n is None else n)
    for r in records:
        out += cs(len(r)) + r
    return out + tail


def tlv(field_type: int, value: bytes) -> bytes:
    return bytes([field_type]) + cs(len(value)) + value


def tlvs_of(plain: bytes) -> List[Tuple[int, bytes]]:
    """the (type, value) of every TLV after the records of a package's plaintext — a splitter typed here"""
    vds = BCDataStream()
    vds.write(plain)
    vds.read_uint16()
    for _i in range(vds.read_compact_size()):
        vds.read_bytes(vds.read_compact_size())
    out = []
    while vds.can_read_more():
        t = vds.read_bytes(1)[0]
        out.append((t, bytes(vds.read_bytes(vds.read_compact_size()))))
    return out


def hash_by_hand(records: Iterable[bytes], states: Iterable[bytes] = (), carried_ids: Iterable[bytes] = (),
                 carried: Iterable[bytes] = ()) -> bytes:
    """plan v2 D2 (and BR-267 D3 before it), computed here: SHA-256 of the sorted records each after its length; then
    with states SHA-256(h || 0x04 || compact n || sorted records with lengths); then with k > 0 carried ids
    SHA-256(h || 0x05 || compact k || sorted ids || compact n || sorted records with lengths). No tombstones here."""
    h = hashlib.sha256(b''.join(cs(len(r)) + r for r in sorted(records))).digest()
    st = sorted(states)
    if st:
        h = hashlib.sha256(h + b'\x04' + cs(len(st)) + b''.join(cs(len(r)) + r for r in st)).digest()
    ids = sorted(set(carried_ids))
    if ids:
        cr = sorted(carried)
        h = hashlib.sha256(h + b'\x05' + cs(len(ids)) + b''.join(ids) + cs(len(cr))
                           + b''.join(cs(len(r)) + r for r in cr)).digest()
    return h


# the reader of the base revision 49f691686, as its text: `git show 49f691686:electrum/lnutil.py | sed -n '862,886p'`
# followed by `... | sed -n '1015,1023p;1036,1069p'` (the three functions it needs); the sha256 of these lines as git
# printed them is V49_PARSER_SHA256 (the report has the command)
V49_PARSER = '''def _parse_channel_states_field(value: bytes) -> Tuple[Tuple[bytes, ...], bool, bool]:
    """(records, omitted, unknown) — never raises: a field this version cannot read is `unknown` (§11 М8)"""
    try:
        if len(value) < 2 or value[0] != CHANNEL_STATES_FIELD_VERSION or value[1] & ~CHANNEL_STATES_OMITTED:
            return (), False, True
        omitted = bool(value[1] & CHANNEL_STATES_OMITTED)
        vds = BCDataStream()
        vds.write(value[2:])
        n = vds.read_compact_size()
        if omitted and n:
            return (), False, True
        records = []
        ids = set()
        for _i in range(n):
            r = bytes(vds.read_bytes(vds.read_compact_size()))
            cid = ChannelStateRecord.from_bytes(r).channel_id
            if cid in ids:
                return (), False, True
            ids.add(cid)
            records.append(r)
        if vds.can_read_more():
            return (), False, True
        return tuple(records), omitted, False
    except Exception:
        return (), False, True
def _parse_channel_backup_records(vds: BCDataStream) -> List[bytes]:
    version = vds.read_uint16()
    if version != CHANNEL_BACKUP_PACKAGE_VERSION:
        raise ChannelBackupPackageError(f"unknown version for channel backup package: {version}")
    n = vds.read_compact_size()
    records = []
    for _i in range(n):
        records.append(vds.read_bytes(vds.read_compact_size()))
    return records
def parse_channel_backup_package_with_tail(package: bytes) -> ChannelBackupPackage:
    vds = BCDataStream()
    vds.write(package)
    seq, node, gone, extra = 0, None, frozenset(), {}
    states, states_field, states_omitted, states_unknown = (), False, False, False
    try:
        records = _parse_channel_backup_records(vds)
        while vds.can_read_more():
            field_type = vds.read_bytes(1)[0]
            value = vds.read_bytes(vds.read_compact_size())
            if field_type == CHANNEL_BACKUP_TLV_SEQ:
                if len(value) != 8:
                    raise ChannelBackupPackageError("malformed channel backup package: the number is not 8 bytes")
                seq = int.from_bytes(value, 'big')
            elif field_type == CHANNEL_BACKUP_TLV_NODE:
                if len(value) != 33:
                    raise ChannelBackupPackageError("malformed channel backup package: the node is not 33 bytes")
                node = bytes(value)
            elif field_type == CHANNEL_BACKUP_TLV_GONE:
                if len(value) % _CB_ID_LEN:
                    raise ChannelBackupPackageError("malformed channel backup package: the finished ids are not 32 bytes")
                gone = frozenset(bytes(value[i:i + _CB_ID_LEN]) for i in range(0, len(value), _CB_ID_LEN))
            elif field_type == CHANNEL_BACKUP_TLV_STATES:  # BR-267: never raises (plan v2 D1, §11 М8)
                if states_field:  # a second field 4: not a package of this version's writer
                    states, states_omitted, states_unknown = (), False, True
                else:
                    states, states_omitted, states_unknown = _parse_channel_states_field(bytes(value))
                states_field = True
            else:  # another type: a later field, skipped by its length (kept as is for a later reader, BR-270)
                extra[field_type] = bytes(value)
    except transaction.SerializationError as e:
        raise ChannelBackupPackageError(f"malformed channel backup package: {e}") from e
    return ChannelBackupPackage(records=records, seq=seq, node=node, gone=gone, extra=extra, states=states,
                                states_field=states_field, states_omitted=states_omitted, states_unknown=states_unknown)
'''
V49_PARSER_SHA256 = 'b56ba1334e2f99b08fe455751e5e7b5a977f50ff7236f91e0895c3f43cb0284b'


def v49_reader():
    """the namespace of the frozen reader: v49_reader()['parse_channel_backup_package_with_tail'](plain) returns the
    tuple (records, seq, node, gone, extra, states, states_field, states_omitted, states_unknown)"""
    from typing import List, Tuple
    ns = {'BCDataStream': BCDataStream, 'List': List, 'Tuple': Tuple, 'ChannelBackupPackageError': ChannelBackupPackageError,
          'CHANNEL_BACKUP_PACKAGE_VERSION': CHANNEL_BACKUP_PACKAGE_VERSION, 'transaction': transaction,
          'CHANNEL_BACKUP_TLV_SEQ': 1, 'CHANNEL_BACKUP_TLV_NODE': 2, 'CHANNEL_BACKUP_TLV_GONE': 3,
          'CHANNEL_BACKUP_TLV_STATES': 4, '_CB_ID_LEN': 32, 'ChannelStateRecord': ChannelStateRecord,
          'CHANNEL_STATES_FIELD_VERSION': CHANNEL_STATES_FIELD_VERSION, 'CHANNEL_STATES_OMITTED': CHANNEL_STATES_OMITTED,
          'ChannelBackupPackage': lambda **kw: tuple(kw[k] for k in (
              'records', 'seq', 'node', 'gone', 'extra', 'states', 'states_field', 'states_omitted', 'states_unknown'))}
    exec(compile(V49_PARSER, 'v49-49f691686-lnutil', 'exec'), ns)
    return ns
