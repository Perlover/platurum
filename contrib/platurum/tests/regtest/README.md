# The regtest tier (BR-509)

Electrum's own regtest suite — `tests/regtest.py` driving `tests/regtest/regtest.sh` — run by one command:

```
make -C contrib/platurum/tests regtest                                  # every scenario
make -C contrib/platurum/tests regtest CASES="TestLightningAB"           # a class
make -C contrib/platurum/tests regtest CASES="test_breach test_watchtower" OUT=/abs/dir
```

**What it runs.** Every scenario `pytest --collect-only tests/regtest.py` lists, one pytest process each: collaborative
close, breach and justice (with an unspent and a spent HTLC), HTLC sweeps on both sides, preimage extraction, the
fee-waiting sweeper, the watchtower, a forwarded HTLC failed back, just-in-time channels, the four swap-server flows,
unix sockets, and Platurum's background channel watch (BR-135). A scenario is chosen by its class, its test name or
`<Class>::<test>`; a name that matches nothing stops the run.

**Where.** ONE container of the pinned stand image (`STAND_IMAGE` in `contrib/platurum/emulator/images.env`, by ID):
bitcoind and electrumx started by upstream's `tests/regtest/run_bitcoind.sh` / `run_electrumx.sh`, the agents alice,
bob and carol by the scenarios themselves — all on the container's loopback, `--network none`, the caller's uid:gid,
`HOME=/tmp` inside, no capability, no `docker.sock`, no port; the tree is a snapshot (HEAD + the working diff + untracked
files, as `test-full` takes it) mounted read-only. Through the project's test queue (`scripts/test-lock`) and then the
heavy-work lock (`heavy-lock.sh`), like `test-full`. It is NOT part of `test-full`.

**When.** Before a release, and after a change to channels, their closing and sweeping (`lnchannel`, `lnsweep`,
`lnwatcher`, `lnpeer`, `lnworker`), the channel watch, the watchtower or swaps. A full run takes about 50 minutes; a green
scenario 18–220 s, a red one up to about 10 minutes, the wait helpers' timeouts (measured on 8cf6fb889 + this runner, 08.12.2026: 3053.8 s for 22 scenarios and one SKIP, the
stand 35.2 s, the container's memory peak 547 MiB).

**The result.** A table on stdout and in `<run dir>/out/table.md`: scenario → PASS / FAIL / SKIP-for-fork → seconds.
A FAIL names its step — the line of `regtest.sh` that failed (or the wait helper that ran out of time, with the line
that called it) — and carries the last lines of its output; the full log is `out/cases/<Class>.<test>.log`, the agents'
own logs `out/cases/<Class>.<test>.agents/`. Exit 0 = no FAIL.

**Not for the fork.** `not-for-fork.txt` lists the scenarios this runner does not run, each with its reason
(trampoline forwarding: removed from Platurum's interface, BR-192); they are reported SKIP-for-fork. Note: the swap
scenarios (`TestLightningSwapserver`) run too, but their alice has no gossip (`use_gossip false`), so she pays in
trampoline mode, which the app never uses (it always has the map) — their PASS is evidence for the swap logic, not for
a swap paid over the map. `NOT_FOR_FORK=run` runs them
anyway. The upstream test is never edited for the fork; an environment failure is cured in the runner, not skipped.

**The runner's own adaptations** (nothing of upstream's scripts changed):

- `stand-ins/screen` — the stand image carries no GNU screen; `extract_preimage` and `fw_fail_htlc` use exactly
  `screen -S <name> -dm -L -Logfile <file> <cmd>` and `screen -ls`, and this stand-in does exactly those (anything else
  is refused loudly).
- `bash-env.sh` — through `BASH_ENV`, an ERR and an EXIT trap in `regtest.sh` that name the failing step on stderr.
- After every scenario the driver kills the Electrum processes it left (a daemon whose `stop` failed, a detached
  `lnpay`), so one red does not turn the next scenarios red.
- `CASE_TIMEOUT=<s>` (default 1200): the deadline of one scenario; a hang is a FAIL that says so.

Files: `run-regtest.sh` (the entry: snapshot, queue, lock), `leaf.sh` (the container, its labels and cleanup),
`driver.py` (inside the container: the stand, the scenarios, the table), `not-for-fork.txt`, `stand-ins/screen`,
`bash-env.sh`.
