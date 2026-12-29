"""BR-802: dave, the recipient, refuses one part of a payment (the invoice is paid, cancelled or expired) while he still has another:
the invoice page says why and that a part is on the way; not that this invoice can be paid again.

The real pay loop (the harness of test_pay_persist.py) and the page's own reading (QEInvoice._inflight_note). That every other reason
keeps the promise: TestThePage of test_pay_honest_words.py and test_q1 of tests/qml/test_pay_honest_end_page.py."""
import asyncio
from types import SimpleNamespace

from electrum.gui.qml.qeinvoice import QEInvoice
from electrum.invoices import PR_INFLIGHT
from electrum.lnonion import OnionFailureCode

from .i18n_fixtures import LoaderStateMixin
from .test_pay_honest_words import REFUSED, _Harness
from .test_pay_own_refusal import Done
from .test_pay_persist import A, B

SAID = {'en_UK': f'Payment failed: {REFUSED}\nPart of the amount is still on the way.',
        'ru_RU': 'Платёж не прошёл: Получатель не принял платёж: возможно, этот счёт уже оплачен, отменён или срок его действия '
                 'истёк. Деньги возвращаются в ваш кошелёк.\nЧасть суммы ещё в пути.'}


class TestThePage(LoaderStateMixin, _Harness):

    async def _reads(self, lang):
        if lang != 'en_UK':
            self.install_shipped_fork(lang)
        self._setup()
        self.first_split = [(self.chan_ac, [A]), (self.chan_ab, [B])]

        async def scenario():
            lnaddr, invoice = self.prepare_invoice(self.dave, amount_msat=A + B, include_routing_hints=True)
            pay = asyncio.ensure_future(self._pay(invoice))
            self.assertTrue(await self._until(lambda: len(self.at_dave) == 2, 'both parts at dave'))
            self._give_back(self._of(A), code=OnionFailureCode.INCORRECT_OR_UNKNOWN_PAYMENT_DETAILS)
            self.assertIs(False, (await pay)[0])
            self.assertEqual([B], self._unresolved(lnaddr.paymenthash))
            page = SimpleNamespace(
                invoiceType=QEInvoice.Type.LightningInvoice, _effectiveInvoice=invoice,
                _wallet=SimpleNamespace(wallet=SimpleNamespace(lnworker=self.alice, network=self.alice.network)))
            self.assertEqual((PR_INFLIGHT, SAID[lang]), (self.alice.get_invoice_status(invoice), QEInvoice._inflight_note(page)))
            raise Done()
        await self._run(scenario)

    async def test_in_english(self):
        await self._reads('en_UK')

    async def test_in_russian(self):
        await self._reads('ru_RU')
