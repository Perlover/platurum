# The regtest BOLT12 stand (BR-610)

Does the wallet read a BOLT12 offer (`lno1…`) the way a real node that made it reads it? The stand records offers made
by CLN on regtest, each with CLN's own `decode` of it; the cell `TestBolt12ClnOffers` (`tests/test_bolt12.py`) then
decodes every recorded offer with the wallet's reader and compares field by field with what CLN printed. Our code does
not run in the stand: CLN's output is the expected value, never our decoder's.

```
make -C contrib/platurum/regtest-bolt12 record    # record a fresh set of offers
make -C contrib/platurum/regtest-bolt12 clean     # what a killed run left
```

Run it in the background: it waits for the project's test queue (`scripts/test-lock`), then for the machine's
heavy-work lock (`contrib/platurum/tests/heavy-lock.sh run`), and holds both for its run (at most 25 minutes).

## What it builds

- bitcoind: `STAND_IMAGE` of `../emulator/images.env`; CLN: `CLN_IMAGE` of `../regtest-mpp/images.env` (both read from
  there, never repeated here).
- **a** (CLN): an offer with an amount; one without (`any`); one with `issuer`, `quantity_max` and `absolute_expiry`.
- **b** (CLN): the fronting node of c.
- **c** (CLN, `--payment-fronting-node=<b>`): funds a channel to b, then makes an offer that carries blinded paths
  through b.

Every container: the image by ID (`--pull never`), our uid, all capabilities dropped, no-new-privileges, memory and pid
limits, no port published, no `docker.sock`, `HOME=/tmp`; the network is `--internal`. Seeds are made on the spot and
thrown away with the run's directory under `/dev/shm`.

## Evidence and the fixture

`<main checkout>/.apk-build/regtest-bolt12-runs/<time>/`: `offers.json` (per offer: the string, the parameters it was
made with, CLN's `decode`; the CLN version and image), `stand.log`, every node's log. `tests/bolt12_cln_offers_test.json`
is a byte-identical copy of one recorded `offers.json`; to refresh it, record and copy the new file over it.

Exit 0: every offer recorded; 1: CLN refused to make or decode one; 2: the bring-up failed.

## Request mode (BR-614)

```
make -C contrib/platurum/regtest-bolt12 request   # the tree's wallet requests invoices from CLN (at most 40 minutes)
```

The tree's own wallet W runs in the stand (a daemon started through `wx.py`, as `../regtest-mpp/rx.py` does it, on a
snapshot of the tree's `electrum/` taken at the start) and asks CLN nodes for BOLT12 invoices over onion messages with
the product's `LNWallet.request_bolt12_invoice`. W announces onion messages in its `init` (feature 39, BR-630) and
forwards none; M8 asks whether a peer names W the introduction node of its blinded paths. `request.py`
says the topology and the measurements; M0 comes first and, when the answer does not reach W, the run stops (exit 3).
The expected values are CLN's `decode` of every invoice W received. W's lightning key is derived from a synthetic
constant (`wx.py`, STAND_LN_ROOTSEED), so a recorded invoice can be checked by a cell with the same key:
`<evidence>/cln_invoices.json` → `tests/bolt12_cln_invoice_test.json` (byte-identical copy).

Evidence: `<main checkout>/.apk-build/regtest-bolt12-runs/<time>-request/`: `request.json` (every measurement: what W
sent to whom, the reply path's first node, the outcome, CLN's decode), `cln_invoices.json`, `stand.log`, every node's log.
Exit 0: every measurement ran (their outcomes are in request.json); 3: M0 failed; 2: the bring-up failed.

## Pay mode (BR-615)

```
make -C contrib/platurum/regtest-bolt12 pay       # the tree's wallet pays CLN offers (at most 40 minutes)
```

W, as in request mode, pays CLN offers with the product's `LNWallet.pay_bolt12_offer`: it requests the invoice, then pays
it along the invoice's blinded path. `pay.py` says the measurements: P0 (a's offer: the recipient is the introduction
node, W -> r -> a) comes first and, when W cannot pay it, the run stops (exit 3); P1 a's offer without an amount; P2 c's
offers (the introduction node is r, W's channel peer); P3 c stopped once its invoice reached W (the end of the owner's
order: the next path, one new invoice, "the recipient is unavailable"). BR-616: W1-W3, after P0, pay a's offers as the
offer page does — its Python part, `electrum/offer_pay.py` (`wx.py stand_offer_pay`): with an amount, without one, and
with a quantity (21 000 msat × 3: CLN must have received 63 000 msat). The expected values are CLN's: the recipient's
`listinvoices`, r's `listhtlcs` and `decode` of every invoice.

Evidence: `<main checkout>/.apk-build/regtest-bolt12-runs/<time>-pay/`: `pay.json` (per payment: the invoices W
requested, the htlcs it sent, the outcome, what stayed unresolved, the stored PaymentInfo, CLN's view), `stand.log`,
every node's log. Exit 0: every measurement ran (their outcomes are in pay.json); 3: P0 not paid; 2: the bring-up failed.
