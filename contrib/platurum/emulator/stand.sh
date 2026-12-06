#!/usr/bin/env bash
# Platurum (BR-458): the regtest stand of the emulator harness, family Ф0 (+ Ф10's gossip db), inside the emulator
# container's network namespace (the emulator reaches that namespace's 127.0.0.1 as 10.0.2.2). Ported from track
# crash-v56-426's stand-up.sh and play-shots' stand-up.sh, cleaned of their fixed names and paths.
#   pemu-<run>-btc   bitcoind -regtest, RPC 127.0.0.1:18443
#   pemu-<run>-ex    electrumx 127.0.0.1:51001 (the app: 10.0.2.2:51001:t)
#   W1               made OFFLINE by REF's own CLI from a seed made here (invented, kept only in /dev/shm for the run's
#                    evidence redaction, discarded with the run), funded 0.025 BTC by the stand's miner, 6 blocks,
#                    encrypted with the digits password 135791
#   gossip_db        stand/mkgossip.py: invented nodes for S4's node search
# Every container: the pinned stand image by ID, own uid, all capabilities dropped, no-new-privileges, limits, HOME=/tmp,
# no docker.sock, no port, REF's tree read-only; label platurum.emu.run=<run>.
# usage: stand.sh <run id> <work dir (/dev/shm/pemu-<run>)>     (REF's tree exported at <work dir>/ref)
set -Eeuo pipefail
RUN=$1; W=$2
HERE=$(cd "$(dirname "$(readlink -e "$0")")" && pwd)
# shellcheck source=images.env
. "$HERE/images.env"
NS="container:pemu-$RUN-emu"
S="$W/stand"
mkdir -p "$S/btc" "$S/ex" "$S/cli"
COMMON=(--network "$NS" --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges --memory 2g
        --pids-limit 1024 -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 --label "platurum.emu.run=$RUN"
        -v "$S":/work -v "$W/ref":/ref:ro)
say() { echo "stand: $*"; }

docker run -d --name "pemu-$RUN-btc" "${COMMON[@]}" "$STAND_IMAGE" \
  bitcoind -regtest -datadir=/work/btc -server=1 -listen=0 -txindex=1 -txospenderindex=1 -fallbackfee=0.0002 \
  -rpcuser=u -rpcpassword=p -rpcbind=127.0.0.1 -rpcallowip=127.0.0.1 -printtoconsole=0 >/dev/null
cli() { docker exec "pemu-$RUN-btc" bitcoin-cli -regtest -datadir=/work/btc -rpcuser=u -rpcpassword=p "$@"; }
for _ in $(seq 1 60); do cli getblockchaininfo >/dev/null 2>&1 && break; sleep 1; done
cli createwallet miner >/dev/null
cli generatetoaddress 101 "$(cli -rpcwallet=miner getnewaddress)" >/dev/null
docker run -d --name "pemu-$RUN-ex" "${COMMON[@]}" \
  -e COIN=Bitcoin -e NET=regtest -e DB_ENGINE=leveldb -e DAEMON_URL=http://u:p@127.0.0.1:18443/ -e DB_DIRECTORY=/work/ex \
  -e SERVICES=tcp://127.0.0.1:51001 -e PEER_DISCOVERY=off -e PEER_ANNOUNCE= -e COST_SOFT_LIMIT=0 -e COST_HARD_LIMIT=0 \
  -e DAEMON_POLL_INTERVAL_BLOCKS=100 -e DAEMON_POLL_INTERVAL_MEMPOOL=100 \
  "$STAND_IMAGE" electrumx_server >/dev/null
for _ in $(seq 1 60); do docker logs "pemu-$RUN-ex" 2>&1 | grep -q 'TCP server listening' && break; sleep 1; done
docker logs "pemu-$RUN-ex" 2>&1 | grep -q 'TCP server listening' || { say "electrumx did not start"; exit 1; }
say "bitcoind and electrumx up"

# W1: REF's CLI, offline; the seed is invented here and lives only under /dev/shm
E='python3 /ref/run_electrum --regtest -D /work/cli --offline'
docker run --rm --name "pemu-$RUN-cli" "${COMMON[@]}" -w /tmp "$STAND_IMAGE" bash -c "
  set -euo pipefail
  $E make_seed --seed_type segwit > /work/seed.txt
  SEED=\$(cat /work/seed.txt)
  $E restore \"\$SEED\" >/dev/null
  $E -w /work/cli/regtest/wallets/default_wallet listaddresses --receiving > /work/w1-addresses.json
  $E -w /work/cli/regtest/wallets/default_wallet password --password '' --new_password 135791 --encrypt_file true >/dev/null
  cp /work/cli/regtest/wallets/default_wallet /work/w1
"
[ -s "$S/w1" ] && [ -s "$S/w1-addresses.json" ] && [ -s "$S/seed.txt" ] || { say "W1 was not made"; exit 1; }
docker run --rm --name "pemu-$RUN-gossip" "${COMMON[@]}" -v "$HERE/stand/mkgossip.py":/mkgossip.py:ro -w /tmp \
  "$STAND_IMAGE" python3 -I /mkgossip.py /work/gossip_db
ADDR=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[0])' "$S/w1-addresses.json")
cli -rpcwallet=miner sendtoaddress "$ADDR" 0.025 >/dev/null
cli generatetoaddress 6 "$(cli -rpcwallet=miner getnewaddress)" >/dev/null
say "W1 funded at its first receiving address, 6 blocks; tip $(cli getblockcount)"
