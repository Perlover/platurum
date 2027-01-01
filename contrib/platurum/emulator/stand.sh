#!/usr/bin/env bash
# Platurum (BR-458, BR-459): the regtest stand of the emulator harness — families Ф0 (chain), Ф1 (a channel W1–B) and
# Ф10's gossip db — inside the emulator container's network namespace (the emulator reaches that namespace's 127.0.0.1
# as 10.0.2.2). Ported from track crash-v56-426's stand-up.sh and play-shots' stand-up.sh, cleaned of their fixed names
# and paths; Ф1 by plan v2 of track emu-money-1 (D2, D3' + re-check E11, E12).
#   pemu-<run>-btc   bitcoind -regtest, RPC 127.0.0.1:18443
#   pemu-<run>-ex    electrumx 127.0.0.1:51001 (the app: 10.0.2.2:51001:t)
#   seed             stand/seedpick.py: REF's seed with no word the app can show (D8'); kept only in /dev/shm for the
#                    run's evidence redaction, discarded with the run
#   pemu-<run>-b     peer B: REF's Electrum daemon, lightning_listen 127.0.0.1:9735 (the app: 10.0.2.2:9735), its RPC on
#                    127.0.0.1:7710; it accepts W1's channel (a listening node has no recoverable channels, so the
#                    allowance rule of lnpeer.py does not apply to it); lives the whole session
#   W1               restored offline by REF's CLI from that seed, funded 0.025 BTC by the stand's miner, 6 blocks; then
#                    a CLI daemon of W1 (pemu-<run>-w1, RPC 7711) opens a channel of 0.02 BTC to B pushing 0.005 BTC
#                    (critic §2a: the CLI opening passes no gate), blocks until both sides say OPEN
#   hand-over        W1's daemon stopped and its container gone (a bound that ends in failure, never in `rm -f`), then
#                    in a --network none container: the stored peer address → 10.0.2.2:9735, REF's CLI `password`
#                    encrypts with the digits password 135791, stand/handover.py verifies a scratch copy of that file
#                    (address, encryption, ctns = B's) and gives its sha256; only then `w1`; the CLI's data dir removed
#   gossip_db        stand/mkgossip.py: invented nodes for S4's node search
#   pemu-<run>-cln   BR-632 (track emu-offer): CLN (REF's pinned CLN_IMAGE), lightning 127.0.0.1:9750 (the app:
#                    10.0.2.2:9750), its RPC the unix socket <work>/stand/cln/regtest/lightning-rpc; no funds, no channel
#                    (S25 opens one from the app); `cln.json` says its image, port, or why it did not start
#   pemu-<run>-lnurl BR-679 (track emu-lnurl): stand/lnurlpay.py, an LNURL-pay service (LUD-06, LUD-16) on https
#                    127.0.0.1:443 (the app: pemu.invalid, a name S29 gives the device for 10.0.2.2), its certificate signed
#                    by a CA of the run, its invoices from CLN; `lnurl.json` says its host, port, or why it did not start
# BR-462 (track emu-safety-1, plan v2 D1, D3, D6, D7 + checks E7, E8):
#   top-up           0.08 BTC to W1's second receiving address once Ф1's channel is OPEN (S11 opens channels; §2h)
#   Ф6               peers C1–C5 (pemu-<run>-c<i>: REF's daemon, lightning_listen 127.0.0.1:973<5+i>, RPC 772<i>), each
#                    with ONE channel from W1's CLI daemon (300 000 sat, push 100 000; §2a's route). Per Ci, before the
#                    hand-over: Ci's current commitment taken (`get_channel_ctx`, the state to revoke), then Ci pays W1's
#                    CLI 20 000 sat — Ci has one channel, so exactly that channel moves and the taken state is revoked
#                    (Ci's ctn must have moved, else the stand fails); bitcoind decodes it: exactly one output = Ci's
#                    balance at the capture (its to_local) → f6.json. One S12 run breaches one Ci. Ci daemons live on
#                    (like B), their channels at the state the app holds; a deviation from the brief's «B broadcasts»
#                    (plan v2 D1): B's channel serves S7–S11 and could be breached once
#   decoder          pemu-<run>-dec: stand/backupdecode.py on the PINNED tag v1.0.3 (<work>/good: its electrum/, exported
#                    by entry.sh by the tag's commit), no /ref; answers on the namespace's 127.0.0.1:7720; its `electrum`
#                    must load from /good/
#   w1watch          a watch-only descriptor wallet of bitcoind for W1 (the tpub the pinned decoder derives from the seed,
#                    E7): `wpkh(tpub/0/*)`, `wpkh(tpub/1/*)`, 0–999 — «W1's address» as bitcoind reads it (S11, S12)
# Every container: the pinned stand image by ID, own uid, all capabilities dropped, no-new-privileges, limits, HOME=/tmp,
# no docker.sock, no port, REF's tree read-only; label platurum.emu.run=<run>; offline steps with --network none.
# usage: stand.sh <run id> <work dir (/dev/shm/pemu-<run>)>     (REF's tree exported at <work dir>/ref)
set -Eeuo pipefail
RUN=$1; W=$2
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# shellcheck source=images.env
. "$HERE/images.env"
NS="container:pemu-$RUN-emu"
S="$W/stand"
mkdir -p "$S/btc" "$S/ex" "$S/cli" "$S/b"
COMMON=(--network "$NS" --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges --memory 2g
        --pids-limit 1024 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 --label "platurum.emu.run=$RUN"
        -v "$S":/work -v "$W/ref":/ref:ro)
OFFLINE=(--network none --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges --memory 2g
         --pids-limit 1024 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 --label "platurum.emu.run=$RUN"
         -v "$S":/work -v "$W/ref":/ref:ro -v "$HERE/stand":/stand:ro)
say() { echo "stand: $*"; }
die() { echo "stand: FAILED: $*" >&2; exit 1; }
PW=135791
B_RPC=7710; W1_RPC=7711; B_LN=9735
FUNDED=0.025; CHANNEL=0.02; PUSH=0.005
TOPUP=0.08
NC=5; C_CAP=0.003; C_PUSH=0.001; C_PAY=0.0002      # Ф6: Ci's RPC 7720+i, Lightning 9735+i
DEC_PORT=7720

docker run -d --name "pemu-$RUN-btc" "${COMMON[@]}" "$STAND_IMAGE" \
  bitcoind -regtest -datadir=/work/btc -server=1 -listen=0 -txindex=1 -txospenderindex=1 -fallbackfee=0.0002 \
  -rpcuser=u -rpcpassword=p -rpcbind=127.0.0.1 -rpcallowip=127.0.0.1 -printtoconsole=0 >/dev/null
cli() { docker exec "pemu-$RUN-btc" bitcoin-cli -regtest -datadir=/work/btc -rpcuser=u -rpcpassword=p "$@"; }
mine() { cli generatetoaddress "$1" "$(cli -rpcwallet=miner getnewaddress)" >/dev/null; }
for _ in $(seq 1 60); do cli getblockchaininfo >/dev/null 2>&1 && break; sleep 1; done
cli createwallet miner >/dev/null
mine 101
docker run -d --name "pemu-$RUN-ex" "${COMMON[@]}" \
  -e COIN=Bitcoin -e NET=regtest -e DB_ENGINE=leveldb -e DAEMON_URL=http://u:p@127.0.0.1:18443/ -e DB_DIRECTORY=/work/ex \
  -e SERVICES=tcp://127.0.0.1:51001 -e PEER_DISCOVERY=off -e PEER_ANNOUNCE= -e COST_SOFT_LIMIT=0 -e COST_HARD_LIMIT=0 \
  -e DAEMON_POLL_INTERVAL_BLOCKS=100 -e DAEMON_POLL_INTERVAL_MEMPOOL=100 \
  "$STAND_IMAGE" electrumx_server >/dev/null
# `grep -c`, not `grep -q`: under pipefail an early-exiting grep makes `docker logs` die of SIGPIPE and the pipe fail
# although the line is there (measured 06.12: «electrumx did not start» 8 s after a match)
ex_up() { docker logs "pemu-$RUN-ex" 2>&1 | grep -c 'TCP server listening' >/dev/null; }
for _ in $(seq 1 60); do ex_up && break; sleep 1; done
ex_up || die "electrumx did not start"
say "bitcoind and electrumx up"

# BR-632 (track emu-offer): CLN, the recipient of S25's offers — started here, never waited for: its RPC is S25's to
# wait for (emutest/cln.py), and a CLN that cannot start fails S25 alone (a harness error naming `cln.json`), never the
# stand of the other scenarios. The image is the one REF pins for its CLN stands (REF's regtest-mpp/images.env, read
# from REF's tree; never repeated here), by ID; no funds, no channel: the app opens its channel to CLN in S25. Its gRPC
# plugin is disabled: it listens on 9736 by default (v26.06.10), C1's Lightning port — measured 17.12: the stand then
# failed «W1 could not open the channel to C1».
CLN_PORT=9750
CLN_IMAGE=$(sed -n 's/^CLN_IMAGE=//p' "$W/ref/contrib/platurum/regtest-mpp/images.env" 2>/dev/null | tail -n 1 || true)
cln_json() { python3 -I -c 'import json,sys; json.dump({"image": sys.argv[1], "port": int(sys.argv[2]), "error": sys.argv[3] or None}, open(sys.argv[4], "w"))' "$CLN_IMAGE" "$CLN_PORT" "$1" "$S/cln.json"; }
if [ -z "$CLN_IMAGE" ]; then
  cln_json "REF pins no CLN_IMAGE (contrib/platurum/regtest-mpp/images.env)"
elif [ "$(docker image inspect -f '{{.Id}}' "$CLN_IMAGE" 2>/dev/null || true)" != "$CLN_IMAGE" ]; then
  cln_json "the pinned CLN image $CLN_IMAGE is not on this machine"
else
  mkdir -p "$S/cln"
  if docker run -d --name "pemu-$RUN-cln" "${COMMON[@]}" --pull never --entrypoint lightningd "$CLN_IMAGE" \
      --network=regtest --lightning-dir=/work/cln --bitcoin-rpcconnect=127.0.0.1 --bitcoin-rpcport=18443 \
      --bitcoin-rpcuser=u --bitcoin-rpcpassword=p --addr=127.0.0.1:$CLN_PORT --log-level=debug \
      --log-file=/work/cln/log --alias=pemucln --force-feerates=2500 --disable-plugin=cln-grpc >/dev/null; then
    cln_json ""
    say "CLN started (127.0.0.1:$CLN_PORT, the app: 10.0.2.2:$CLN_PORT)"
  else
    cln_json "CLN's container did not start"
  fi
fi

# BR-679 (track emu-lnurl): the LNURL-pay service of S29 — as CLN above, started and never waited for (its own
# <work>/stand/lnurl/state.json says when it is ready): without it S29 alone is a harness error. Port 443: a Lightning
# address carries no port; any uid may bind it here (Docker opens a new namespace with ip_unprivileged_port_start 0)
LNURL_HOST=pemu.invalid; LNURL_PORT=443
lnurl_json() { python3 -I -c 'import json,sys; json.dump({"host": sys.argv[1], "port": int(sys.argv[2]), "error": sys.argv[3] or None}, open(sys.argv[4], "w"))' "$LNURL_HOST" "$LNURL_PORT" "$1" "$S/lnurl.json"; }
mkdir -p "$S/lnurl"
if [ -n "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["error"] or "")' "$S/cln.json")" ]; then
  lnurl_json "no CLN to make its invoices (cln.json)"
elif docker run -d --name "pemu-$RUN-lnurl" "${COMMON[@]}" -v "$HERE/stand":/stand:ro -w /tmp "$STAND_IMAGE" \
    python3 -I /stand/lnurlpay.py /work/lnurl /work/cln/regtest/lightning-rpc "$LNURL_HOST" "$LNURL_PORT" >/dev/null; then
  lnurl_json ""
  say "LNURL-pay service started (https 127.0.0.1:$LNURL_PORT, the app: $LNURL_HOST)"
else
  lnurl_json "its container did not start"
fi

# the seed (D8'), then W1 offline: REF's CLI; the seed lives only under /dev/shm
docker run --rm --name "pemu-$RUN-seed" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" \
  python3 -I /stand/seedpick.py /ref /work/seed.txt
E='python3 /ref/run_electrum --regtest -D /work/cli --offline'
docker run --rm --name "pemu-$RUN-cli" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" bash -c "
  set -euo pipefail
  SEED=\$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])))' /work/seed.txt)
  $E restore \"\$SEED\" >/dev/null
  $E -w /work/cli/regtest/wallets/default_wallet listaddresses --receiving > /work/w1-addresses.json
  $E -w /work/cli/regtest/wallets/default_wallet listaddresses --change > /work/w1-change.json
"
[ -s "$S/cli/regtest/wallets/default_wallet" ] && [ -s "$S/w1-addresses.json" ] && [ -s "$S/w1-change.json" ] \
  && [ -s "$S/seed.txt" ] || die "W1 was not made"

# B: a wallet made offline (its seed never leaves its file), then the daemon; W1's daemon on the CLI's copy
conf() {   # <datadir> <rpc port> <rpc password> [lightning_listen] — merged into the config the CLI wrote
  python3 -I -c 'import json,os,sys
p=sys.argv[1]+"/regtest/config"
d=json.load(open(p)) if os.path.exists(p) else {}
d.update({"server":"127.0.0.1:51001:t","oneserver":True,"auto_connect":False,"use_gossip":True,"config_version":3,
          "rpcuser":"stand","rpcpassword":sys.argv[3],"rpcport":int(sys.argv[2]),"rpchost":"127.0.0.1",
          "log_to_file":False})
if len(sys.argv)>4: d["lightning_listen"]=sys.argv[4]
json.dump(d,open(p,"w"))' "$@"
}
docker run --rm --name "pemu-$RUN-bmk" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" \
  bash -c 'python3 /ref/run_electrum --regtest -D /work/b --offline create >/dev/null'
[ -s "$S/b/regtest/wallets/default_wallet" ] || die "B's wallet was not made"
docker run --rm --name "pemu-$RUN-cmk" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" \
  bash -c 'for i in 1 2 3 4 5; do python3 /ref/run_electrum --regtest -D /work/c$i --offline create >/dev/null; done'
for i in $(seq 1 $NC); do [ -s "$S/c$i/regtest/wallets/default_wallet" ] || die "C$i's wallet was not made"; done
conf "$S/b" "$B_RPC" stand-b "127.0.0.1:$B_LN"
# S41 (Ф5): B also serves swaps, Electrum's own plugin over HTTP on the namespace's 127.0.0.1:5455 (the app: 10.0.2.2:5455);
# in a session with S41 alone, so every other session's B stays as it was. No Nostr: no relay, no proof of work
if python3 -I -c 'import json,sys; sys.exit(0 if "S41" in json.load(open(sys.argv[1]))["scenarios"] else 1)' "$W/run.json"; then
  python3 -I -c 'import json,sys
d=json.load(open(sys.argv[1]))
d.update({"plugins":{"swapserver":{"enabled":True,"port":5455}},"nostr_relays":"","log_to_file":True})
json.dump(d,open(sys.argv[1],"w"))' "$S/b/regtest/config"
  say "B serves swaps (127.0.0.1:5455)"
fi
conf "$S/cli" "$W1_RPC" stand-w1
for i in $(seq 1 $NC); do conf "$S/c$i" "$((7720 + i))" "stand-c$i" "127.0.0.1:$((9735 + i))"; done
docker run -d --name "pemu-$RUN-b" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" \
  python3 /ref/run_electrum --regtest -D /work/b daemon >/dev/null
docker run -d --name "pemu-$RUN-w1" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" \
  python3 /ref/run_electrum --regtest -D /work/cli daemon >/dev/null
for i in $(seq 1 $NC); do
  docker run -d --name "pemu-$RUN-c$i" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" \
    python3 /ref/run_electrum --regtest -D /work/c$i daemon >/dev/null
done
b()  { docker exec -w /tmp "pemu-$RUN-b"  python3 /ref/run_electrum --regtest -D /work/b "$@"; }
w1() { docker exec -w /tmp "pemu-$RUN-w1" python3 /ref/run_electrum --regtest -D /work/cli "$@"; }
ci() { local i=$1; shift; docker exec -w /tmp "pemu-$RUN-c$i" python3 /ref/run_electrum --regtest -D "/work/c$i" "$@"; }
for _ in $(seq 1 60); do b load_wallet >/dev/null 2>&1 && break; sleep 1; done
for _ in $(seq 1 60); do w1 load_wallet >/dev/null 2>&1 && break; sleep 1; done
b getinfo >/dev/null && w1 getinfo >/dev/null || die "a daemon did not start"
for i in $(seq 1 $NC); do
  for _ in $(seq 1 60); do ci "$i" load_wallet >/dev/null 2>&1 && break; sleep 1; done
  ci "$i" getinfo >/dev/null || die "C$i's daemon did not start"
done
say "B, C1–C$NC and W1's CLI daemon up"

ADDR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[0])' "$S/w1-addresses.json")
cli -rpcwallet=miner sendtoaddress "$ADDR" "$FUNDED" >/dev/null
mine 6
for _ in $(seq 1 90); do
  [ "$(w1 getbalance | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("confirmed"))')" = "$FUNDED" ] && break
  sleep 1
done
[ "$(w1 getbalance | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("confirmed"))')" = "$FUNDED" ] \
  || die "W1's CLI daemon never saw its $FUNDED BTC"
say "W1 funded at its first receiving address, 6 blocks"

BNODE=$(b nodeid | tr -d '"\n' | cut -d@ -f1)
[[ $BNODE =~ ^0[23][0-9a-f]{64}$ ]] || die "B's node id was not read"
ok=
for _ in $(seq 1 30); do
  w1 open_channel "$BNODE@127.0.0.1:$B_LN" "$CHANNEL" --push_amount "$PUSH" >/dev/null 2>&1 && { ok=1; break; }
  sleep 2
done
[ -n "$ok" ] || die "W1 could not open the channel to B"
state() { "$1" list_channels | python3 -I -c 'import json,sys; print(",".join(c["state"] for c in json.load(sys.stdin)))'; }
for _ in $(seq 1 20); do
  mine 1; sleep 2
  [ "$(state w1)" = OPEN ] && [ "$(state b)" = OPEN ] && break
done
[ "$(state w1)" = OPEN ] && [ "$(state b)" = OPEN ] || die "the channel is not OPEN on both sides (W1: $(state w1), B: $(state b))"
mine 3; sleep 3
say "channel W1–B open ($CHANNEL BTC, $PUSH BTC pushed to B)"

# BR-462 (plan v2 D6): the top-up S11's openings spend, to W1's SECOND receiving address
ADDR2=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[1])' "$S/w1-addresses.json")
TOPUP_TXID=$(cli -rpcwallet=miner sendtoaddress "$ADDR2" "$TOPUP")
mine 6
w1conf() { w1 getbalance | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("confirmed"))'; }
ge() { python3 -I -c 'import sys; from decimal import Decimal as D; sys.exit(0 if D(sys.argv[1]) >= D(sys.argv[2]) else 1)' "$@"; }
for _ in $(seq 1 90); do ge "$(w1conf)" "$TOPUP" && break; sleep 1; done
ge "$(w1conf)" "$TOPUP" || die "W1's CLI daemon never saw the $TOPUP BTC top-up"
say "W1 topped up $TOPUP BTC"

# Ф6 (plan v2 D1): one channel W1 → Ci each, Ci's current commitment taken, then revoked by Ci's payment to W1
for i in $(seq 1 $NC); do
  CN=$(ci "$i" nodeid | tr -d '"\n' | cut -d@ -f1)
  [[ $CN =~ ^0[23][0-9a-f]{64}$ ]] || die "C$i's node id was not read"
  echo "$CN" > "$S/c$i-node"
  ok=
  for _ in $(seq 1 30); do
    w1 open_channel "$CN@127.0.0.1:$((9735 + i))" "$C_CAP" --push_amount "$C_PUSH" >/dev/null 2>&1 && { ok=1; break; }
    sleep 2
  done
  [ -n "$ok" ] || die "W1 could not open the channel to C$i"
  mine 1; sleep 2
done
allopen() {
  local n s
  n=$(w1 list_channels | python3 -I -c 'import json,sys; print(sum(c["state"]=="OPEN" for c in json.load(sys.stdin)))')
  [ "$n" = $((NC + 1)) ] || return 1
  for i in $(seq 1 $NC); do s=$(state "ci $i" 2>/dev/null); [ "$s" = OPEN ] || return 1; done
}
state() { $1 list_channels | python3 -I -c 'import json,sys; print(",".join(c["state"] for c in json.load(sys.stdin)))'; }
for _ in $(seq 1 20); do allopen && break; mine 1; sleep 2; done
allopen || die "Ф6's channels are not OPEN on both sides"
mine 3; sleep 3
settled() {   # <i> <ctn before>: Ci's channel with nothing in flight, two equal reads 2 s apart, its ctn past <before>
  local a b
  for _ in $(seq 1 30); do
    a=$(ci "$1" list_channels); sleep 2; b=$(ci "$1" list_channels)
    if [ "$a" = "$b" ] && python3 -I -c 'import json,sys
c=json.loads(sys.argv[1])[0]
sys.exit(0 if c["local_unsettled_sent"]==0 and c["remote_unsettled_sent"]==0 and c["local_ctn"]>int(sys.argv[2]) else 1)' "$b" "$2"; then
      echo "$b"; return 0
    fi
  done
  return 1
}
for i in $(seq 1 $NC); do
  ci "$i" list_channels > "$S/c$i-before.json"
  read -r POINT CTN < <(python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1]))[0]; print(c["channel_point"], c["local_ctn"])' "$S/c$i-before.json")
  ci "$i" get_channel_ctx "$POINT" --iknowwhatimdoing > "$S/c$i-ctx.out"
  python3 -I -c 'import json,sys
t=open(sys.argv[1]).read().strip()
h=json.loads(t) if t.startswith("\"") else t
assert all(ch in "0123456789abcdef" for ch in h) and len(h)>100, "not a transaction"
open(sys.argv[2],"w").write(h)' "$S/c$i-ctx.out" "$S/c$i-ctx.hex" || die "C$i's commitment was not read"
  cli decoderawtransaction "$(cat "$S/c$i-ctx.hex")" > "$S/c$i-ctx.json"
  BOLT=$(w1 add_request "$C_PAY" --lightning | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["lightning_invoice"])')
  ci "$i" lnpay "$BOLT" | python3 -I -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("success") else 1)' \
    || die "C$i could not pay W1 (the state stays unrevoked)"
  settled "$i" "$CTN" > "$S/c$i-after.json" || die "C$i's channel did not settle past ctn $CTN after its payment"
done
python3 -I - "$S" "$NC" "$C_PAY" <<'PY' || die "Ф6's records do not hold"
import json, sys
from decimal import Decimal
s, nc, pay = sys.argv[1], int(sys.argv[2]), round(Decimal(sys.argv[3]) * 100_000_000)
out = []
for i in range(1, nc + 1):
    before = json.load(open(f'{s}/c{i}-before.json'))[0]
    after = json.load(open(f'{s}/c{i}-after.json'))[0]
    ctx = json.load(open(f'{s}/c{i}-ctx.json'))
    sats = [round(Decimal(str(o['value'])) * 100_000_000) for o in ctx['vout']]
    hits = [n for n, v in enumerate(sats) if v == before['local_balance']]
    if len(hits) != 1:
        sys.exit(f'C{i}: {len(hits)} outputs of its commitment equal its balance {before["local_balance"]}: {sats}')
    if not (after['local_ctn'] > before['local_ctn'] and after['local_balance'] == before['local_balance'] - pay):
        sys.exit(f'C{i}: not revoked by its payment (ctn {before["local_ctn"]} → {after["local_ctn"]}, '
                 f'balance {before["local_balance"]} → {after["local_balance"]})')
    if ctx['vin'][0]['txid'] + ':' + str(ctx['vin'][0]['vout']) != before['channel_point']:
        sys.exit(f'C{i}: its commitment does not spend its funding')
    out.append({'i': i, 'node': open(f'{s}/c{i}-node').read().strip(), 'port': 9735 + i,
                'rpc': {'port': 7720 + i, 'user': 'stand', 'password': f'stand-c{i}'},
                'channel_point': before['channel_point'], 'channel_id': before['channel_id'],
                'capacity': before['capacity'], 'ctx_hex': open(f'{s}/c{i}-ctx.hex').read().strip(),
                'ctx_txid': ctx['txid'], 'to_local_vout': hits[0], 'to_local_sat': before['local_balance'],
                'captured_ctn': before['local_ctn'], 'ctn_after': after['local_ctn']})
json.dump(out, open(f'{s}/f6.json', 'w'), indent=1)
PY
say "Ф6: $NC channels W1–Ci, each with a revoked commitment of Ci recorded"

# the hand-over (D3'): W1's daemon stops and is gone BEFORE its file is touched; the bound fails the stand
w1 stop >/dev/null 2>&1 || true
if ! timeout 60 docker wait "pemu-$RUN-w1" >/dev/null; then
  die "W1's CLI daemon did not exit within 60 s (the session's trap removes it; no hand-over)"
fi
docker rm "pemu-$RUN-w1" >/dev/null
[ -z "$(docker ps -aq --filter "name=^pemu-$RUN-w1\$")" ] || die "W1's CLI container is still there"
b list_channels > "$S/b-channels.json"
W1NODE=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["remote_pubkey"])' "$S/b-channels.json")
for i in $(seq 1 $NC); do ci "$i" list_channels > "$S/c$i-channels.json"; done
python3 -I - "$S" "$NC" "$BNODE" "$B_LN" > "$S/peers.json" <<'PY'
import json, sys
s, nc, bnode, bln = sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
peers = [{'node': bnode, 'port': bln, 'channels': json.load(open(f'{s}/b-channels.json'))}]
peers += [{'node': open(f'{s}/c{i}-node').read().strip(), 'port': 9735 + i,
           'channels': json.load(open(f'{s}/c{i}-channels.json'))} for i in range(1, nc + 1)]
print(json.dumps(peers))
PY
docker run --rm --name "pemu-$RUN-handover" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" bash -c "
  set -euo pipefail
  python3 -I /stand/handover.py rewrite /work/cli/regtest/wallets/default_wallet /work/w1.plain
  mkdir -p /tmp/d
  python3 /ref/run_electrum --regtest -D /tmp/d --offline -w /work/w1.plain password --password '' \
    --new_password $PW --encrypt_file true >/dev/null
  mv /work/w1.plain /work/w1.tmp
  python3 -I /stand/handover.py verify /work/w1.tmp $PW /work/peers.json $W1NODE /work/w1.sha256
" || die "the hand-over was refused"
mv "$S/w1.tmp" "$S/w1"
[ "$(sha256sum "$S/w1" | cut -c1-64)" = "$(cat "$S/w1.sha256")" ] || die "w1 is not the verified file"
rm -rf -- "$S/cli"
python3 -I - "$S" "$BNODE" "$W1NODE" "$B_RPC" "$W1_RPC" "$B_LN" "$FUNDED" "$CHANNEL" "$PUSH" "$TOPUP" "$TOPUP_TXID" \
  "$DEC_PORT" <<'PY'
import json, sys
s, bnode, w1node, brpc, w1rpc, bln, funded, channel, push, topup, topup_txid, dec_port = sys.argv[1:]
ch = json.load(open(s + '/b-channels.json'))[0]
sat = lambda btc: round(float(btc) * 100_000_000)
json.dump({'b_node': bnode, 'w1_node': w1node, 'channel_point': ch['channel_point'], 'channel_id': ch['channel_id'],
           'capacity': ch['capacity'],
           'b_local': ch['local_balance'], 'b_remote': ch['remote_balance'],
           'b_rpc': {'port': int(brpc), 'user': 'stand', 'password': 'stand-b'}, 'w1_rpc_port': int(w1rpc),
           'b_ln_port': int(bln), 'funded_sat': sat(funded), 'channel_sat': sat(channel), 'push_sat': sat(push),
           'w1_sha256': open(s + '/w1.sha256').read().strip(),
           'topup_sat': sat(topup), 'topup_txid': topup_txid, 'dec_port': int(dec_port)},
          open(s + '/f1.json', 'w'), indent=1)
PY
say "W1 handed over ($((NC + 1)) channels, peers at 10.0.2.2, encrypted, at their state); tip $(cli getblockcount)"

# the pinned decoder (plan v2 D3): v1.0.3's electrum/ only (entry.sh exported it), no /ref; its origin checked
[ -f "$W/good/electrum/lnutil.py" ] || die "no pinned tree in $W/good (entry.sh exports it)"
docker run -d --name "pemu-$RUN-dec" --network "$NS" --user "$(id -u):$(id -g)" --cap-drop ALL \
  --security-opt no-new-privileges --memory 1g --pids-limit 256 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --label "platurum.emu.run=$RUN" -v "$W/good":/good:ro -v "$S/seed.txt":/seed.txt:ro -v "$HERE/stand":/stand:ro \
  -w /tmp "$STAND_IMAGE" python3 -I /stand/backupdecode.py serve /good /seed.txt "$DEC_PORT" >/dev/null
hello() { docker exec "pemu-$RUN-dec" python3 -I -c 'import sys,urllib.request
print(urllib.request.urlopen("http://127.0.0.1:"+sys.argv[1]+"/hello", timeout=5).read().decode())' "$DEC_PORT" 2>/dev/null; }
for _ in $(seq 1 60); do hello > "$S/dec-hello.json" && break; sleep 1; done
python3 -I -c 'import json,sys; h=json.load(open(sys.argv[1])); sys.exit(0 if h["origin"].startswith("/good/") and h["tpub"].startswith("tpub") else 1)' \
  "$S/dec-hello.json" || die "the pinned decoder did not answer from /good/"
say "pinned decoder up (v1.0.3)"

# w1watch (plan v2 D7 + E7): W1's addresses as bitcoind reads them, from the pinned decoder's tpub
TPUB=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["tpub"])' "$S/dec-hello.json")
cli -named createwallet wallet_name=w1watch disable_private_keys=true blank=true descriptors=true >/dev/null
REQ=$(for ch in 0 1; do d="wpkh($TPUB/$ch/*)"; echo "$ch $d $(cli getdescriptorinfo "$d" \
  | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["checksum"])')"; done \
  | python3 -I -c 'import json,sys
print(json.dumps([{"desc": f"{d}#{c}", "range": [0, 999], "timestamp": 0, "internal": ch == "1", "active": True}
                  for ch, d, c in (l.split() for l in sys.stdin if l.strip())]))')
cli -rpcwallet=w1watch importdescriptors "$REQ" \
  | python3 -I -c 'import json,sys; sys.exit(0 if all(r["success"] for r in json.load(sys.stdin)) else 1)' \
  || die "w1watch's descriptors were not imported"
for f in w1-addresses.json w1-change.json; do
  A=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[0])' "$S/$f")
  cli -rpcwallet=w1watch getaddressinfo "$A" | python3 -I -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["ismine"] else 1)' \
    || die "w1watch does not hold W1's first address of $f"
done
say "w1watch holds W1's addresses (bitcoind's descriptors from the pinned tpub)"

docker run --rm --name "pemu-$RUN-gossip" "${COMMON[@]}" -v "$HERE/stand/mkgossip.py":/mkgossip.py:ro -w /tmp \
  "$STAND_IMAGE" python3 -I /mkgossip.py /work/gossip_db
say "gossip db written"
