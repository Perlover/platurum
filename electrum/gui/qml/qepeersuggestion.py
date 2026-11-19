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

import random
import unicodedata
from typing import TYPE_CHECKING, Dict, List, NamedTuple, Optional, Sequence, Tuple

from electrum.channel_db import ChannelDBNotLoaded
from electrum.lnrater import LNRater
from electrum.lnutil import LnFeatures, ln_compare_features, IncompatibleLightningFeatures
from electrum.lntransport import LNPeerAddr
from electrum.logging import get_logger
from electrum.util import is_ip_address

if TYPE_CHECKING:
    from electrum.channel_db import ChannelDB, NodeInfo
    from electrum.lnworker import LNWallet
    from electrum.network import Network

_logger = get_logger(__name__)

TOP_N = 30
SEARCH_LIMIT = 10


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


def _address_of(db: 'ChannelDB', node_id: bytes, tor_proxy: bool) -> Optional[Tuple[str, int]]:
    try:
        return usable_address(db.get_node_addresses(node_id), tor_proxy=tor_proxy)
    except (RuntimeError, ChannelDBNotLoaded):  # changed while we read it
        return None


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


def pick(candidates: Sequence[NodeEntry], rng: random.Random, *, exclude: Optional[bytes] = None) -> Optional[NodeEntry]:
    """One of the candidates at random; another than `exclude` (a node id) when there is another."""
    pool = [c for c in candidates if c.node_id != exclude] or list(candidates)
    return rng.choice(pool) if pool else None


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
    STARTS with it first, then the others; inside each group in the index order (largest capacity first)."""
    needle = (text or '').strip().lower()
    if not needle:
        return []
    starts, contains = [], []
    for alias_lower, entry in index:
        if alias_lower.startswith(needle):
            starts.append(entry)
            if len(starts) >= limit:
                break
        elif needle in alias_lower and len(contains) < limit:
            contains.append(entry)
    return (starts + contains)[:limit]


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
