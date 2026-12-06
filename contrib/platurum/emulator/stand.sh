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
conf "$S/b" "$B_RPC" stand-b "127.0.0.1:$B_LN"
conf "$S/cli" "$W1_RPC" stand-w1
docker run -d --name "pemu-$RUN-b" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" \
  python3 /ref/run_electrum --regtest -D /work/b daemon >/dev/null
docker run -d --name "pemu-$RUN-w1" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" \
  python3 /ref/run_electrum --regtest -D /work/cli daemon >/dev/null
b()  { docker exec -w /tmp "pemu-$RUN-b"  python3 /ref/run_electrum --regtest -D /work/b "$@"; }
w1() { docker exec -w /tmp "pemu-$RUN-w1" python3 /ref/run_electrum --regtest -D /work/cli "$@"; }
for _ in $(seq 1 60); do b load_wallet >/dev/null 2>&1 && break; sleep 1; done
for _ in $(seq 1 60); do w1 load_wallet >/dev/null 2>&1 && break; sleep 1; done
b getinfo >/dev/null && w1 getinfo >/dev/null || die "a daemon did not start"
say "B and W1's CLI daemon up"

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

# the hand-over (D3'): W1's daemon stops and is gone BEFORE its file is touched; the bound fails the stand
w1 stop >/dev/null 2>&1 || true
if ! timeout 60 docker wait "pemu-$RUN-w1" >/dev/null; then
  die "W1's CLI daemon did not exit within 60 s (the session's trap removes it; no hand-over)"
fi
docker rm "pemu-$RUN-w1" >/dev/null
[ -z "$(docker ps -aq --filter "name=^pemu-$RUN-w1\$")" ] || die "W1's CLI container is still there"
b list_channels > "$S/b-channels.json"
W1NODE=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[0]["remote_pubkey"])' "$S/b-channels.json")
docker run --rm --name "pemu-$RUN-handover" "${OFFLINE[@]}" -w /tmp "$STAND_IMAGE" bash -c "
  set -euo pipefail
  python3 -I /stand/handover.py rewrite /work/cli/regtest/wallets/default_wallet /work/w1.plain
  mkdir -p /tmp/d
  python3 /ref/run_electrum --regtest -D /tmp/d --offline -w /work/w1.plain password --password '' \
    --new_password $PW --encrypt_file true >/dev/null
  mv /work/w1.plain /work/w1.tmp
  python3 -I /stand/handover.py verify /work/w1.tmp $PW /work/b-channels.json $W1NODE /work/w1.sha256
" || die "the hand-over was refused"
mv "$S/w1.tmp" "$S/w1"
[ "$(sha256sum "$S/w1" | cut -c1-64)" = "$(cat "$S/w1.sha256")" ] || die "w1 is not the verified file"
rm -rf -- "$S/cli"
python3 -I - "$S" "$BNODE" "$W1NODE" "$B_RPC" "$W1_RPC" "$B_LN" "$FUNDED" "$CHANNEL" "$PUSH" <<'PY'
import json, sys
s, bnode, w1node, brpc, w1rpc, bln, funded, channel, push = sys.argv[1:]
ch = json.load(open(s + '/b-channels.json'))[0]
sat = lambda btc: round(float(btc) * 100_000_000)
json.dump({'b_node': bnode, 'w1_node': w1node, 'channel_point': ch['channel_point'], 'capacity': ch['capacity'],
           'b_local': ch['local_balance'], 'b_remote': ch['remote_balance'],
           'b_rpc': {'port': int(brpc), 'user': 'stand', 'password': 'stand-b'}, 'w1_rpc_port': int(w1rpc),
           'b_ln_port': int(bln), 'funded_sat': sat(funded), 'channel_sat': sat(channel), 'push_sat': sat(push),
           'w1_sha256': open(s + '/w1.sha256').read().strip()}, open(s + '/f1.json', 'w'), indent=1)
PY
say "W1 handed over (one channel, peer at 10.0.2.2:$B_LN, encrypted, at B's state); tip $(cli getblockcount)"

docker run --rm --name "pemu-$RUN-gossip" "${COMMON[@]}" -v "$HERE/stand/mkgossip.py":/mkgossip.py:ro -w /tmp \
  "$STAND_IMAGE" python3 -I /mkgossip.py /work/gossip_db
say "gossip db written"
