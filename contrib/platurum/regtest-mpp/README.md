# The regtest MPP stand (BR-290)

Does a payment split into parts reach a wallet whose inbound is spread over several channels — and what does each kind
of sender do with it? The stand measures it on regtest, with no network outside one internal Docker network.

```
make -C contrib/platurum/regtest-mpp measure                    # this checkout's working tree as the receiver
make -C contrib/platurum/regtest-mpp measure REF=<commit>       # a commit as the receiver
make -C contrib/platurum/regtest-mpp measure SENDERS=lnd CASES=600000,M
make -C contrib/platurum/regtest-mpp clean                      # what a killed run left
```

Run it in the background: it waits for the project's test queue (`scripts/test-lock`), then for the machine's
heavy-work lock (`contrib/platurum/tests/heavy-lock.sh run`), and holds both for its run (at most 80 minutes; a whole
matrix takes far less). When to run it: before a release, and after any change to receiving or splitting a payment.

## What it builds

- bitcoind and electrumx: `STAND_IMAGE` of `../emulator/images.env` (read from there).
- **R**, the receiver: the tree's Electrum daemon (`rx.py` runs the tree's `run_electrum`), listening for channels; the
  tree is a copy of the working tree taken when the run starts, or `git archive` of REF, mounted read-only.
- **P1, P2, P3**: three different LND nodes (`LND_IMAGE` of `images.env` here); each opens a PRIVATE channel to R,
  pushing 20 000 sat, sized so that R's inbound is about 600 000 / 508 000 / 236 000 sat (the shape that started
  BR-290; the exact rows are read and printed for every case).
- Senders, in turn, each with a 5 000 000 sat channel to every P: **LND** (`LND_IMAGE`), **CLN** (`CLN_IMAGE`),
  **Electrum** (the tree's daemon).

Every container: the image by ID, our uid, all capabilities dropped, no-new-privileges, memory and pid limits, no port
published, no `docker.sock`, `HOME=/tmp`; the network is `--internal`. Seeds are made on the spot and thrown away with
the run's directory under `/dev/shm`.

## One case

For every sender and case: R pays each peer back what its channel took in the previous case (a direct channel: one
part, no fee), so the inbound returns to its first shape; R's inbound is read (`stand_recv`: the rows of the «Can
receive» window, the one-payment figure, and the product's «in parts» figure when the tree has one); R makes the invoice
(`add_request`), decodes it with its own parser (`stand_decode`: `basic_mpp`, route hints); the sender pays; the outcome
is read on both sides — the sender's own result (its error text when it fails) and R's request status — and what each
channel took.

Cases: an amount in sat; `M`, the stand's own M (the owner's rule: one channel → the largest channel; two or more →
max(largest, 78 % of the sum of the channels taking at least 10 000 sat), rounded down) of the inbound read just before;
`any:<sat>`, an invoice WITHOUT amount paid with `<sat>` (LND `payinvoice --amt`, CLN `xpay amount_msat`; Electrum's
`lnpay` cannot do that from the command line — `n/a`). The stand CHECKS the rule, it does not set it.

`lnurlw:<sat|mid|M>` (BR-541): R makes the invoice as its LNURL-withdraw dialog does — the stand command
`stand_lnurlw` runs the product's own `electrum.gui.qml.qerequestdetails.lnurl_withdraw_invoice` — for `<sat>`, for the
middle of X and the stand's M (`mid`), or for M; the sender plays the service that pays it. The invoice is made after
every node reached the chain tip, right before the payment (it lives 120 s, as the app's). Example:
`make -C contrib/platurum/regtest-mpp measure SENDERS=lnd,cln CASES=lnurlw:mid,lnurlw:M,M`.

## Evidence

`<main checkout>/.apk-build/regtest-mpp-runs/<sha or wt-sha>-<time>/`: `table.md` (sender × case), `results.json`
(everything per case), `stand.log`, every node's log, and for a working-tree run `tree.diff`.

## Verdict

The run is red (exit 3) when on any row the tree's own «in parts» figure (`can_receive_in_parts_sat`, read through
`stand_recv`) differs from the stand's M of the same read; exit 1 on a case the stand itself could not run, 2 when the
bring-up failed. Whether a sender's payment arrived is MEASURED, not judged: it is the table. A recorded run is checked
again with `python3 -I mpp.py --check-results <evidence>/results.json`. An `lnurlw:` row whose invoice does not name every peer
whose channel takes at least 10 000 sat (the channels M counts; BR-290: one source for M and for such an invoice's
hints) makes the run exit 4.
