"""Platurum (BR-615): the regtest BOLT12 stand, pay mode — the tree's wallet W pays CLN offers along the blinded paths of
the invoices it gets, with the product's LNWallet.pay_bolt12_offer (through wx.py stand_bolt12_pay). The expected values
are CLN's: the recipient's `listinvoices` (paid, the amount received), r's `listhtlcs` (what W's htlc carried in and
what r passed on), CLN's `decode` of each invoice (the blinded paths and their fees).

Topology: request.py's (its bring-up is reused): W --channel--> r --channel--> a; c (--payment-fronting-node=r) with
channels both ways to r; x, l as there.

Measurements, in this order (P0 first: when W cannot pay it, nothing else is measured — exit 3):
    P0  a's offer with an amount (50 000 msat): the introduction node of the invoice's path is a, the recipient itself,
        reached W -> r -> a.
    P1  a's offer without an amount (21 000 msat given).
    P2  c's offers with an amount (30 000 msat) and without (25 000 msat given): the introduction node is r, W's channel
        peer; c is behind it.
    W1-W3 (BR-616) the offer page's Python part (offer_pay.OfferPayment, wx.py stand_offer_pay) pays a's offers: with an
        amount (50 000 msat), without one (21 000 msat entered), and 21 000 msat × 3 (quantity_max=5): CLN's
        `listinvoices` must show 50 000, 21 000 and 63 000 msat received.
    P3  c's offer (40 000 msat): once its invoice has reached W, c is stopped. W's htlc fails at r inside the blinded
        part, the path is discarded, a new invoice is requested of the stopped c: RecipientUnavailable. Then c is started
        again and asked what it was paid.

usage: python3 -I -B pay.py --run <id> --work <dir> --out <evidence dir> --tree <the tree>
Writes <out>/pay.json, <out>/stand.log and every node's log. Exit 0: every measurement ran (their results are in
pay.json, whatever they are); 3: P0 not paid; 2: the bring-up failed."""
import argparse
import concurrent.futures
import datetime
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from stand import StandError, _term  # noqa: E402
from request import RequestStand  # noqa: E402


class PayStand(RequestStand):

    def w_pay(self, **spec):
        return self.w('stand_bolt12_pay', json.dumps(spec), timeout=600)

    def htlcs_at_r(self, payment_hash: str) -> list:
        """r's own record of the htlcs of payment_hash (CLN listhtlcs): what came in from W and went out, with amounts"""
        got = self.cln('r', 'listhtlcs', check=False)
        if not isinstance(got, dict):
            return [dict(error=(got.stderr or got.stdout).strip()[-400:])]
        return [dict(short_channel_id=h.get('short_channel_id'), direction=h.get('direction'),
                     amount_msat=h.get('amount_msat'), expiry=h.get('expiry'), state=h.get('state'))
                for h in got['htlcs'] if h.get('payment_hash') == payment_hash]

    def invoice_at(self, short: str, payment_hash: str):
        got = self.cln(short, 'listinvoices', f'payment_hash={payment_hash}', check=False)
        if not isinstance(got, dict):
            return dict(error=(got.stderr or got.stdout).strip()[-400:])
        return [dict(status=i.get('status'), amount_msat=i.get('amount_msat'),
                     amount_received_msat=i.get('amount_received_msat')) for i in got['invoices']]

    def pay(self, key, short, offer_params, amount_msat, *, pause=None, during_pause=None):
        offer = self.offer(short, *offer_params)
        if pause:
            with concurrent.futures.ThreadPoolExecutor(1) as ex:
                fut = ex.submit(self.w_pay, offer=offer, amount_msat=amount_msat, pause_after_invoice=pause)
                marker = os.path.join(self.work, pause)
                self.wait('the first invoice at W', lambda: os.path.exists(marker) or fut.done(), tries=120, delay=1)
                if during_pause:
                    during_pause()
                with open(marker + '.go', 'w') as f:
                    f.write('go\n')
                res = fut.result()
        else:
            res = self.w_pay(offer=offer, amount_msat=amount_msat)
        res['offer'] = offer
        res['cln'] = []
        for inv in res.get('invoices', []):
            h = inv['payment_hash']
            res['cln'].append(dict(payment_hash=h, decode=self.cln('a', 'decode', f"string={inv['invoice']}"),
                                   htlcs_at_r=self.htlcs_at_r(h)))
        self.results[key] = res
        self.say(f'{key}: ok={res.get("ok")} error={res.get("error")} invoices={len(res.get("invoices", []))} '
                 f'htlcs={len(res.get("htlcs", []))} unresolved_after={res.get("unresolved_after")} '
                 f'in {res.get("seconds")} s')
        return res

    def window_pay(self, key, short, offer_params, **spec):
        """BR-616: the offer page's Python part pays (wx.py stand_offer_pay); the recipient's view of each invoice"""
        offer = self.offer(short, *offer_params)
        res = self.w('stand_offer_pay', json.dumps(dict(spec, offer=offer)), timeout=600)
        res['offer'] = offer
        res['at_recipient'] = {h: self.invoice_at(short, h) for h in res.get('payment_hashes', [])}
        self.results[key] = res
        self.say(f'{key}: total={res.get("total_msat")} outcomes={res.get("outcomes")} '
                 f'at_recipient={res.get("at_recipient")}')
        return res

    def window(self):
        """BR-616 (acceptance 8, plan check E7): the page's object pays CLN offers — with an amount, without one, and
        with a quantity (21 000 msat × 3 = 63 000 msat, by hand)"""
        self.window_pay('W1_window_amount', 'a', ['amount=50000msat', 'description=Platurum stand: W1'])
        self.window_pay('W2_window_any', 'a', ['amount=any', 'description=Platurum stand: W2'], entered_msat=21000)
        self.window_pay('W3_window_quantity', 'a', ['amount=21000msat', 'description=Platurum stand: W3',
                                                    'quantity_max=5'], quantity=3, note='Platurum stand note')

    def recipient_view(self, key, short):
        res = self.results[key]
        for c in res['cln']:
            c['at_recipient'] = self.invoice_at(short, c['payment_hash'])

    def p0(self):
        res = self.pay('P0', 'a', ['amount=50000msat', 'description=Platurum stand: P0'], 50000)
        self.recipient_view('P0', 'a')
        return bool(res.get('ok'))

    def rest(self):
        self.pay('P1_any', 'a', ['amount=any', 'description=Platurum stand: P1'], 21000)
        self.recipient_view('P1_any', 'a')
        self.pay('P2_amount', 'c', ['amount=30000msat', 'description=Platurum stand: P2'], 30000)
        self.recipient_view('P2_amount', 'c')
        self.pay('P2_any', 'c', ['amount=any', 'description=Platurum stand: P2 any'], 25000)
        self.recipient_view('P2_any', 'c')

        def stop_c():
            self.docker('stop', '-t', '5', self.name('c'), timeout=120)
            self.say('P3: c stopped after its invoice reached W')
        self.pay('P3_recipient_gone', 'c', ['amount=40000msat', 'description=Platurum stand: P3'], 40000,
                 pause='p3-invoice', during_pause=stop_c)
        self.docker('start', self.name('c'), timeout=120)
        self.wait('c up again', lambda: isinstance(self.cln('c', 'getinfo', check=False), dict), tries=60)
        self.recipient_view('P3_recipient_gone', 'c')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--tree', required=True)
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGHUP, _term)
    os.makedirs(a.out, exist_ok=True)
    st = PayStand(a)
    rc = 0
    try:
        st.up()
        if not st.p0():
            st.say('P0 NOT PAID: W could not pay a CLN offer whose introduction node is the recipient; stopping')
            rc = 3
        else:
            st.window()
            st.rest()
    except (StandError, subprocess.TimeoutExpired) as e:
        st.say(f'FAILED: {e}')
        rc = 2
    finally:
        try:
            info = st.cln('a', 'getinfo') if 'a' in st.node else {}
            with open(os.path.join(a.out, 'pay.json'), 'w') as f:
                json.dump(dict(source=dict(stand='contrib/platurum/regtest-bolt12 pay', cln_version=info.get('version'),
                                           cln_image=st.images['CLN_IMAGE'],
                                           recorded=datetime.datetime.now(datetime.timezone.utc).strftime(
                                               '%Y-%m-%dT%H:%M:%SZ'), nodes=st.node,
                                           channels_r=st.cln('r', 'listpeerchannels') if 'r' in st.node else None),
                               results=st.results), f, indent=1, ensure_ascii=False)
                f.write('\n')
            st.collect_logs()
        except Exception as e:
            st.say(f'evidence not fully written: {e!r}')
        finally:
            with open(os.path.join(a.out, 'stand.log'), 'w') as f:
                f.write('\n'.join(st.log_lines) + '\n')
            st.down()
    sys.exit(rc)


if __name__ == '__main__':
    main()
