# Platurum (BR-17, plan v3 §3/§3a): the nodes the Material 3 open-channel dialog offers in gossip mode.
#
# - top_candidates(): the owner's rule for "Suggest a node" — the desktop rater's filters (a FRESH LNRater, so
#   lnworker.lnrater and the desktop path stay untouched), compatible features, not a channel peer, no conflicting
#   backup, a usable address; the 30 largest by capacity; pick() takes one of them at random.
# - build_alias_index() / search(): the search by alias over the WHOLE loaded graph — only a usable address and
#   compatible features are required; channel peers and nodes with a channel on another device stay in, marked.
#
# "Capacity" is what gossip carries: per channel the larger htlc_maximum_msat of its two directions (gossip
# channels have no on-chain capacity, ChannelInfo.capacity_sat is None), summed per node. It is approximate and
# only orders the nodes: it is not shown (BR-47, the owner's decision 19.11: it is not the capacity).
# Pure Python, no Qt: it runs on a worker thread and reads the db only through copies taken under its lock,
# or per node with errors caught.
#
# Platurum (BR-370): a node's address is the one this phone last connected to, else one of its LATEST announcement,
# never one of an older announcement the map still holds (choose_address).
# Platurum (BR-371): a node whose connect or channel opening from the open-channel window failed is not suggested for
# SUGGEST_SKIP_SECONDS (failed_nodes / record_failure / clear_failure: the app's config, not a wallet; pick()).

import random
import threading
import time
import unicodedata
from typing import TYPE_CHECKING, Dict, List, NamedTuple, Optional, Sequence, Tuple

from aiorpcx import NetAddress

from electrum.channel_db import ChannelDBNotLoaded, NodeInfo
from electrum.lnrater import LNRater
from electrum.lnutil import LnFeatures, ln_compare_features, IncompatibleLightningFeatures
from electrum.lntransport import LNPeerAddr
from electrum.logging import get_logger
from electrum.util import is_ip_address

if TYPE_CHECKING:
    from electrum.channel_db import ChannelDB
    from electrum.lnworker import LNWallet
    from electrum.network import Network
    from electrum.simple_config import SimpleConfig

_logger = get_logger(__name__)

TOP_N = 30
SEARCH_LIMIT = 10
SUGGEST_SKIP_SECONDS = 7 * 24 * 3600  # BR-371: a week, the owner's decision
SUGGEST_SKIP_MAX = 100  # BR-371: the newest records kept


class MapNotLoaded(Exception):
    """The map is not (or no longer) there: trampoline mode, gossip stopped, or still being read."""


class NodeEntry(NamedTuple):
    node_id: bytes
    alias: str
    capacity_msat: int
    num_channels: int
    host: str
    port: int
    channel_open: bool = False  # we have a channel with it (search only: the suggestion excludes these)
    other_device: bool = False  # a channel with it on another device (search only, as above)

    @property
    def connect_str(self) -> str:
        return str(LNPeerAddr(self.host, self.port, self.node_id))


def tor_proxy_of(network: 'Network') -> bool:
    """Whether a Tor proxy is configured in the app's settings: only then .onion addresses are usable."""
    proxy = getattr(network, 'proxy', None)
    return bool(proxy and proxy.enabled and network.is_proxy_tor)


def _loaded_db(network: 'Network') -> 'ChannelDB':
    db = getattr(network, 'channel_db', None) if network else None
    if db is None or not db.data_loaded.is_set():
        raise MapNotLoaded()
    return db


def usable_address(addresses: Sequence[Tuple[str, int, int]], *, tor_proxy: bool) -> Optional[Tuple[str, int]]:
    """From the node's (host, port, timestamp) list: the most recent IP address; else the most recent
    clearnet host name; else, only with a Tor proxy, the most recent .onion address. None if none is usable."""
    by_recency = sorted(addresses, key=lambda a: -a[2])
    for host, port, _ts in by_recency:
        if is_ip_address(host):
            return host, port
    for host, port, _ts in by_recency:
        if not host.endswith('.onion'):
            return host, port
    if tor_proxy:
        for host, port, _ts in by_recency:
            return host, port
    return None


def node_capacity(db: 'ChannelDB') -> Tuple[Dict[bytes, int], Dict[bytes, int]]:
    """Per node: the summed capacity in msat (per channel the larger htlc_maximum_msat of its directions)
    and the number of channels that have at least one policy with a maximum."""
    per_channel = {}  # type: Dict[bytes, int]
    for (_start_node, scid), policy in db.get_node_policies().items():
        value = policy.htlc_maximum_msat
        if value is None:
            continue
        if value > per_channel.get(scid, -1):
            per_channel[scid] = value
    capacity = {}  # type: Dict[bytes, int]
    channels = {}  # type: Dict[bytes, int]
    for scid, value in per_channel.items():
        try:
            info = db.get_channel_info(scid)
        except (RuntimeError, ChannelDBNotLoaded):
            continue
        if info is None:
            continue
        for node_id in (info.node1_id, info.node2_id):
            capacity[node_id] = capacity.get(node_id, 0) + value
            channels[node_id] = channels.get(node_id, 0) + 1
    return capacity, channels


def _features_compatible(lnworker: 'LNWallet', node_info: Optional['NodeInfo']) -> bool:
    if node_info is None:
        return False
    try:
        ln_compare_features(lnworker.features, LnFeatures(node_info.features))
    except IncompatibleLightningFeatures:
        return False
    return True


def announced_addresses(node_info: Optional['NodeInfo']) -> Optional[List[Tuple[str, int]]]:
    """Platurum (BR-370): the (host, port) list of the node's LATEST announcement, the one the map keeps
    (ChannelDB._nodes is replaced only by a newer one; NodeInfo.raw holds its bytes, also after a restart), in its own
    order, hosts written as the map writes them. Only its addresses field is read (BOLT 7 node_announcement: signature,
    flen, features, timestamp, node_id, rgb_color, alias, addrlen, addresses) and parsed as NodeInfo.from_msg does:
    a full decode of every node would slow the search index of the whole map. None when there is no announcement or
    it does not parse."""
    raw = node_info.raw if node_info is not None else None
    if not raw:
        return None
    try:
        off = 2 + 64
        flen = int.from_bytes(raw[off:off + 2], 'big')
        off += 2 + flen + 4 + 33 + 3 + 32
        if len(raw) < off + 2:
            return None
        addrlen = int.from_bytes(raw[off:off + 2], 'big')
        field = raw[off + 2:off + 2 + addrlen]
        if len(field) != addrlen:
            return None
        parsed = NodeInfo.parse_addresses_field(field)
    except Exception:
        return None
    out = []
    for host, port in parsed:
        try:
            out.append((str(NetAddress(host, port).host), port))
        except Exception:  # as NodeInfo.from_msg: an address LNPeerAddr refuses is left out
            continue
    return out


def choose_address(known: Sequence[Tuple[str, int, int]], announced: Optional[Sequence[Tuple[str, int]]], *,
                   tor_proxy: bool) -> Optional[Tuple[str, int]]:
    """Platurum (BR-370). known: the map's (host, port, time) list (get_node_addresses: every address of every
    announcement that ever came, time 0, and the addresses this phone connected to, time of the last success);
    announced: the latest announcement's (host, port) list, None if not known.
    1. an address this phone connected to: the last success wins (usable_address over them, as before);
    2. else the latest announcement's addresses, by usable_address's rules (IP, then a clearnet name, then .onion
       with a Tor proxy), in the announcement's order — and nothing else: the node signed that this is its list now,
       an older announcement's address is one it gave up (an onion-only node is not offered without a Tor proxy);
    3. only when the latest announcement is not known: the map's list, as before."""
    connected = [a for a in known if a[2] > 0]
    if connected:
        address = usable_address(connected, tor_proxy=tor_proxy)
        if address is not None:
            return address
    if announced is not None:
        return usable_address([(host, port, 0) for host, port in announced], tor_proxy=tor_proxy)
    return usable_address(known, tor_proxy=tor_proxy)


def _address_of(db: 'ChannelDB', node_id: bytes, tor_proxy: bool) -> Optional[Tuple[str, int]]:
    """The one door of the suggestion and the search to a node's address (BR-370: choose_address)."""
    try:
        known = db.get_node_addresses(node_id)
        node_info = db.get_node_info_for_node_id(node_id)
    except (RuntimeError, ChannelDBNotLoaded):  # changed while we read it
        return None
    return choose_address(known, announced_addresses(node_info), tor_proxy=tor_proxy)


def top_candidates(lnworker: 'LNWallet', network: 'Network', *, tor_proxy: bool, top_n: int = TOP_N) -> List[NodeEntry]:
    """The nodes "Suggest a node" picks from, largest capacity first."""
    db = _loaded_db(network)
    rater = LNRater(lnworker, network)  # fresh: its policy lists are not accumulated over analyses
    rater._collect_policies_by_node()
    rater._collect_purged_stats()
    passed = set(rater._node_stats.keys())
    capacity, channels = node_capacity(db)
    node_infos = db.get_node_infos()
    channel_peers = set(lnworker.channel_peers())
    out = []
    for node_id in sorted(passed, key=lambda n: (-capacity.get(n, 0), n)):
        node_info = node_infos.get(node_id)
        if not _features_compatible(lnworker, node_info):
            continue
        if node_id in channel_peers or lnworker.has_conflicting_backup_with(node_id):
            continue
        address = _address_of(db, node_id, tor_proxy)
        if address is None:
            continue
        out.append(NodeEntry(node_id, node_info.alias, capacity.get(node_id, 0), channels.get(node_id, 0), *address))
        if len(out) >= top_n:
            break
    return out


def pick(candidates: Sequence[NodeEntry], rng: random.Random, *, exclude: Optional[bytes] = None,
         failed: Optional[Dict[bytes, int]] = None) -> Optional[NodeEntry]:
    """One of the candidates at random; another than `exclude` (a node id) when there is another.
    Platurum (BR-371): failed (node id -> time of its last failure, failed_nodes()): those are left out; when every
    one left is in it, the one whose failure is the oldest (the button never runs out)."""
    pool = [c for c in candidates if c.node_id != exclude] or list(candidates)
    if failed and pool:
        fresh = [c for c in pool if c.node_id not in failed]
        if not fresh:
            return min(pool, key=lambda c: (failed[c.node_id], c.node_id))
        pool = fresh
    return rng.choice(pool) if pool else None


# --- Platurum (BR-371): the nodes "Suggest a node" skips. The app's config (SimpleConfig.SUGGEST_FAILED_NODES:
# node id hex -> time of the last failure), not a wallet's file: it is a property of the node. Written by the
# open-channel window (QEChannelOpener: a failed connect or opening records, a successful one clears), read by pick().
_failed_lock = threading.Lock()  # one read-modify-write at a time (the open thread and the Qt thread)


def _now() -> int:
    return int(time.time())


def failed_nodes(config: 'SimpleConfig', *, now: Optional[int] = None) -> Dict[bytes, int]:
    """The records younger than SUGGEST_SKIP_SECONDS (a time ahead of the clock by as much counts too, else a
    clock set back would keep a node out for good); anything else in the key is ignored."""
    now = _now() if now is None else now
    try:
        stored = config.SUGGEST_FAILED_NODES
    except Exception:  # a value of another type in the file: read as empty, the next record writes over it
        stored = None
    out = {}  # type: Dict[bytes, int]
    if not isinstance(stored, dict):
        return out
    for key, value in stored.items():
        try:
            node_id = bytes.fromhex(key)
            ts = int(value)
        except (TypeError, ValueError):
            continue
        if len(node_id) == 33 and abs(now - ts) < SUGGEST_SKIP_SECONDS:
            out[node_id] = ts
    return out


def _store_failed(config: 'SimpleConfig', records: Dict[bytes, int]) -> None:
    newest = sorted(records.items(), key=lambda item: (-item[1], item[0]))[:SUGGEST_SKIP_MAX]
    config.SUGGEST_FAILED_NODES = {node_id.hex(): ts for node_id, ts in newest} or None


def record_failure(config: 'SimpleConfig', node_id: bytes, *, now: Optional[int] = None) -> None:
    """The node failed now: kept with this time; expired records are dropped, at most SUGGEST_SKIP_MAX kept."""
    now = _now() if now is None else now
    with _failed_lock:
        records = failed_nodes(config, now=now)
        records[node_id] = now
        _store_failed(config, records)


def clear_failure(config: 'SimpleConfig', node_id: bytes, *, now: Optional[int] = None) -> None:
    """The node worked: its record goes (nothing is written when it has none)."""
    with _failed_lock:
        records = failed_nodes(config, now=now)
        if records.pop(node_id, None) is not None:
            _store_failed(config, records)


def build_alias_index(lnworker: 'LNWallet', network: 'Network', *, tor_proxy: bool) -> List[Tuple[str, NodeEntry]]:
    """(alias lowercased, entry) for every node of the loaded map with a usable address and compatible
    features, largest capacity first."""
    db = _loaded_db(network)
    capacity, channels = node_capacity(db)
    channel_peers = set(lnworker.channel_peers())
    index = []
    for node_id, node_info in db.get_node_infos().items():
        if not _features_compatible(lnworker, node_info):
            continue
        address = _address_of(db, node_id, tor_proxy)
        if address is None:
            continue
        entry = NodeEntry(
            node_id, node_info.alias, capacity.get(node_id, 0), channels.get(node_id, 0), *address,
            channel_open=node_id in channel_peers,
            other_device=bool(lnworker.has_conflicting_backup_with(node_id)))
        index.append((node_info.alias.lower(), entry))
    index.sort(key=lambda item: (-item[1].capacity_msat, item[1].node_id))
    return index


def search(index: Sequence[Tuple[str, NodeEntry]], text: str, *, limit: int = SEARCH_LIMIT) -> List[NodeEntry]:
    """At most `limit` entries whose alias contains `text` (case-insensitive): Platurum (BR-50) those whose alias
    STARTS with it first, then the others; inside each group in the index order (largest capacity first).
    Platurum (BR-499): the names that start with the text never fill the whole list while others contain it: those get
    at least half of it (limit // 2), or all of them when they are fewer; the rest of the list is the names that start
    with it. (Before, the starting names filled the list on a short text and a name with the text in its middle was
    never shown.)"""
    needle = (text or '').strip().lower()
    if not needle:
        return []
    starts, contains = [], []
    for alias_lower, entry in index:
        if alias_lower.startswith(needle):
            if len(starts) < limit:
                starts.append(entry)
        elif needle in alias_lower and len(contains) < limit:
            contains.append(entry)
        if len(starts) >= limit and len(contains) >= limit:
            break
    room = limit - min(len(contains), limit // 2)
    return (starts[:room] + contains)[:limit]


def completion_of(alias: str, typed: str) -> str:
    """Platurum (BR-50): the rest of `alias` after the typed text when the alias starts with it (case-insensitive,
    leading spaces of the typed text ignored, as the search does), else ''. The rest keeps the alias's own case.
    lower() may change the length of a string ('İ' -> 'i̇'), so the prefix is found on the alias itself, not by
    slicing at len(typed). '' as well when nothing is left, and for right-to-left text, where a hint drawn after the
    typed text would stand on the wrong side."""
    want = (typed or '').lstrip().lower()
    if not want or not alias:
        return ''
    rest = None
    for k in range(1, len(alias) + 1):
        head = alias[:k].lower()
        if head == want:
            rest = alias[k:]
            break
        if not want.startswith(head):
            return ''
    if not rest:
        return ''
    if any(unicodedata.bidirectional(c) in ('R', 'AL') for c in want + rest):
        return ''
    return rest
