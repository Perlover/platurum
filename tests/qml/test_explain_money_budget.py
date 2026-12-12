"""Platurum, tracks explain-money-a (BR-156, brief acceptance 4, plan v2 §6 B1 + re-check E5) and explain-money-b
(BR-163, BR-171; brief acceptance 5, 6; plan v2 D9, E3, E6 + re-check R4): the budget of the explanation windows — at
most 4.0 "screens" (the content of the window's body over its visible height, design-v2 §1) at the app's text size
150 % and the phone's font 1.0, on a 360 x 800 phone with its status bar (24) and navigation bar (48), in EVERY
language of the catalog and in English, in sat and in BTC, on the 3-channel wallet with one channel offline (the
falsifier's wallet): "Can send", "Lightning", "Can receive" (track trampoline-ui, BR-192: no window of a trampoline
mode any more), and the windows of a channel's fields (Capacity; Local balance of an open and of a closing channel; Can send and Can
receive of a counted and of an offline channel). The window is the real one (explain_money_scene.run_sheet) over maps
recorded from the real QEWallet over real channels.

Default mode unchanged (plan v2 E6, re-check R4): "Can send" and "Lightning" measure exactly what they measured on the
base tree before this track (explain_money_b1_base: PHONE with the phone's fonts, IMAGE without), to 0.001 — but
"Can send" in bg_BG, el_GR, hy_AM, ta_IN, whose window title takes the page's word since the amendment of 25.11, and in
vi_VN in sat (its BTC window did not move), whose send lines track texts-batch-2 rewrote (BR-190: «in one payment»), and
in th_TH, whose channel word track th-channel-420 rewrote (BR-420: ช่อง → ช่องทาง), and
"Lightning" in the languages whose sentence «… nodes limit each payment …» batch chan-batch (fix round 1, BR-180: no
limit readable as «at a time») rewrote — both measured and printed beside the base, not held.

Fonts: the image's fonts (Roboto) carry Latin, Cyrillic and Greek only. Every shown text is checked for missing
glyphs (QTextLayout, font fallback included). With EXPLAIN_PHONE_FONTS set to a directory with the phone's fonts (the
emulator's /system/fonts, copied by the track's tools and registered with QFontDatabase.addApplicationFont), every
language must be covered, else the cell fails. Without it the languages the image cannot draw are named by the cell
(a fixed list) and their bounds asserted only with the phone's fonts (the gated run of explain-money-b sets it).
The bound is a guard, 4.0 screens for every window in every mode (the owner's word 25.11: a longer window is fine,
it opens only when the user wants to know — «пускай будет больше»; it was the brief's 3.0, then 3.5; batch chan-batch,
BR-180, raised it when the rewritten «Limit per payment.» item took «Can receive» in hy_AM and ta_IN over 3.5, the
numbers in its report) — and 5.0 for hy_AM, 5.1 for ta_IN, 4.2 for el_GR, 4.1 for bg_BG in the «Can receive»
window (track can-receive, BR-275: its «One channel.» item, then texts-batch-2 fix round 1: BR-189's and BR-190's words,
then track receive-parts, BR-290: its «In parts — up to ≈» row and why-line, then track receive-parts-ui, BR-540: its
«In one payment» and «One channel.» texts; BUDGET_OVER below); the cell prints every measured value.
"""
import os

from .. import ElectrumTestCase
from .explain_money_b1_base import PHONE as BASE_PHONE, IMAGE as BASE_IMAGE
from .explain_money_scene import ROOT, record_maps, run_sheet
from .qt_util import create_qcoreapplication

# the owner's word 25.11 (the coordinator's amendment): a guard against silent growth, not a target (was 3.0, then
# 3.5; 4.0 since chan-batch's addendum, acceptance 5: «пускай будет больше» — the text is not shortened)
BUDGET = 4.0
# track can-receive (BR-275, plan v3 D3; the coordinator's answer 29.11 17:20, the owner's word 25.11): the «Can receive»
# window's honest «One channel.» item (three sentences) takes hy_AM and ta_IN to 4.222 / 4.287 and 4.134 / 4.287 with
# the phone's fonts (sat / BTC; base 3.738 / 3.738, 3.681 / 3.834 — printed by this cell, measured on d4a4f883a + the
# track's diff); the texts are not shortened, their guard is 4.3 —
# for exactly these two languages in that window, every other window and language stays at BUDGET.
# Track texts-batch-2, fix round 1 (F1; the owner's rule 25.11 — the texts are not shortened): BR-189's channel-fee word
# and BR-190's «per payment» took hy_AM to 4.330 / 4.394 and ta_IN to 4.285 / 4.438 (sat / BTC, phone's fonts,
# measured on 9b72c605e); each guard raised to its larger value rounded up to 0.1 — hy_AM 4.4, ta_IN 4.5
# Track receive-parts (BR-290, plan v1 D5 + check E5; the coordinator's decision 08.12 on the owner's rule 25.11 — «3 экрана
# — ориентир, не запрет… тексты ради бюджета не ужимаются»): the window's new row «In parts — up to ≈ M» and its why-line
# (job '3' has M > X) took el_GR to 4.018 / 4.061 (sat / BTC, the test image's fonts — the free tier, EXPLAIN_PHONE_FONTS
# unset, where el_GR is asserted — measured on 8cf6fb889 + the track's diff); its guard: the larger value rounded up to
# 0.1 — el_GR 4.1. The same row and why-line took hy_AM to 4.760 / 4.824 and ta_IN to 4.792 / 4.945 (sat / BTC, phone's
# fonts — the gated run, EXPLAIN_PHONE_FONTS set — measured on a7d401b0c; el_GR there 4.018 / 4.061, under its 4.1); the
# texts are not shortened (the same rule 25.11), each guard raised to its larger value rounded up to 0.1 — hy_AM 4.9,
# ta_IN 5.0
# track receive-parts-ui (BR-540, T2/T4: «In one payment», the «One channel.» item rewritten, ~30 % longer): bg_BG
# 4.007 and el_GR 4.115 in BTC (the test image's fonts, measured on 276cfda5c + the track's diff, its run 2) — bg_BG
# 4.1, el_GR 4.2: the larger value rounded up to 0.1, the texts not shortened (the owner's rule 25.11). The same texts
# took hy_AM to 4.814 / 4.932 and ta_IN to 4.943 / 5.045 (sat / BTC, the phone's fonts — EXPLAIN_PHONE_FONTS set —
# measured on 11356c258 + its fix round 1's diff, .apk-build/evidence/receive-parts-ui/fix1/budget-phone.log): hy_AM
# 5.0, ta_IN 5.1, the same rule
BUDGET_OVER = {('hy_AM', 'canReceive'): 5.0, ('ta_IN', 'canReceive'): 5.1, ('el_GR', 'canReceive'): 4.2,
               ('bg_BG', 'canReceive'): 4.1}
# the default "Can send" window whose title takes the page's word since that amendment (item 3): measured and
# printed beside the base value, not held to it (the coordinator's approval 25.11)
TITLE_CHANGED = {'bg_BG', 'el_GR', 'hy_AM', 'ta_IN'}
# the default "Lightning" window whose sentence «One payment carries less: … nodes limit each payment …» chan-batch's
# fix round 1 rewrote (the coordinator's addition to BR-180): measured and printed beside the base, not held to it
LIGHTNING_CHANGED = {'ru_RU', 'uk_UA', 'cs_CZ', 'hu_HU', 'hy_AM', 'th_TH', 'vi_VN'}
# the same window whose link BR-547 (batch-554) reworded — de_DE «Kann erhalten: ≈ …» (was «Kann empfangen»): in sat it
# no longer wraps at 150 %, the window got shorter; measured and printed beside the base, not held to it — the guard
# BUDGET still holds it. Keyed by (lang, unit): only the sat window moved; de_DE BTC stays held to its base (batch-554
# fix round 1, review finding 4)
LIGHTNING_LINK_CHANGED = {('de_DE', 'sat')}
# the default "Can send" window whose send lines track texts-batch-2 rewrote (BR-190: «in one payment», not «one time»;
# «… less than the Lightning balance (%3) by %2»): measured and printed beside the base, not held to it — the guard
# BUDGET still holds it. Keyed by (lang, unit): only the sat window moved; vi_VN BTC stays held to its base (fix
# round 1, F4)
SEND_LINE_CHANGED = {('vi_VN', 'sat')}
# BR-420: the channel word ช่องทาง (track th-channel-420; the coordinator's answer (a) 05.12): th_TH's "Can send" window
# (sat and BTC) took the longer word «ช่องทาง» for «ช่อง» — measured and printed beside the base, not held; the guard
# BUDGET still holds it (brief item 5: the texts are not shortened)
CHANNEL_WORD_CHANGED = {'th_TH'}
# the languages whose scripts the image's fonts lack (Arabic, Persian, Armenian, Japanese, Tamil, Thai, Chinese)
NOT_IN_IMAGE_FONTS = {'ar_SA', 'fa_IR', 'hy_AM', 'ja_JP', 'ta_IN', 'th_TH', 'zh_CN', 'zh_TW'}


def _langs():
    env = os.environ.get('EXPLAIN_BUDGET_LANGS')
    if env:
        return env.split(',')
    po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
    return ['en_UK'] + sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))


class TestBudget(ElectrumTestCase):
    TESTNET = True
    TEST_ANCHOR_CHANNELS = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        create_qcoreapplication(cls)

    async def test_at_most_three_screens(self):
        """linter (the scene cuts the factory app.explainMoney out of main.qml as text); the window, its controls
        and the maps are the real ones"""
        fonts = os.environ.get('EXPLAIN_PHONE_FONTS')
        maps = record_maps(self, cases=('3', 'chstates'))
        langs = _langs()
        three, ch = maps['3'], maps['3']['channels']
        jobs = [dict(name='3', topic='canSend', maps=three), dict(name='3', topic='lightning', maps=three),
                dict(name='3', topic='canReceive', maps=three)]
        for name, topics in (('regtest-alice', ('capacity', 'local', 'canSend', 'canReceive')),
                             ('regtest-carol', ('canSend', 'canReceive'))):
            for topic in topics:
                jobs.append(dict(name=name, topic='channel.' + topic, maps={'channel': ch[name]},
                                 channelid=ch[name]['cid']))
        henry = maps['chstates']['channels']['regtest-henry']   # closing, out of Lightning: the longest Local window
        jobs.append(dict(name='regtest-henry', topic='channel.local', maps={'channel': henry}, channelid=henry['cid']))
        out = run_sheet(jobs, langs=langs, units=('sat', 'BTC'), setting=150, system=1.0, coverage=True,
                        fonts=[fonts] if fonts else None, timeout=3000)
        table, uncovered = {}, set()
        base = BASE_PHONE if fonts else BASE_IMAGE
        for r in out['runs']:
            screens = round(r['contentHeight'] / r['flickHeight'], 3)
            table[(r['lang'], r['unit'], r['job'], r['topic'])] = screens
            changed = ((r['topic'] == 'canSend'
                        and (r['lang'] in TITLE_CHANGED or (r['lang'], r['unit']) in SEND_LINE_CHANGED
                             or r['lang'] in CHANNEL_WORD_CHANGED))
                       or (r['topic'] == 'lightning'
                           and (r['lang'] in LIGHTNING_CHANGED
                                or (r['lang'], r['unit']) in LIGHTNING_LINK_CHANGED)))
            if r['job'] == '3' and r['topic'] in ('canSend', 'lightning') and changed:
                print('B1 base %-6s %-4s %-9s base %.3f now %.3f (text changed: not held)' % (
                    r['lang'], r['unit'], r['topic'], base.get((r['lang'], r['unit'], r['topic']), -1), screens))
            elif r['job'] == '3' and r['topic'] in ('canSend', 'lightning') and (r['lang'], r['unit'], r['topic']) in base:
                # default mode unchanged (E6 / R4): what the base measured, with the same fonts
                with self.subTest(lang=r['lang'], unit=r['unit'], topic=r['topic'], base=True):
                    self.assertAlmostEqual(base[(r['lang'], r['unit'], r['topic'])], screens, delta=0.001)
            if r['missing'] or (not fonts and r['lang'] in NOT_IN_IMAGE_FONTS):
                # (without the phone's fonts these scripts are drawn by other fonts than the phone's: printed only)
                uncovered.add(r['lang'])
                continue
            with self.subTest(lang=r['lang'], unit=r['unit'], job=r['job'], topic=r['topic']):
                self.assertEqual(1.5, r['textScale'])
                self.assertEqual([], r['overflow'])
                self.assertLessEqual(screens, BUDGET_OVER.get((r['lang'], r['topic']) if r['job'] == '3' else None,
                                                              BUDGET))
        print('B1 fonts=%s loaded=%s' % (fonts, out['loadedFonts']))
        for k in sorted(table):
            lang, unit, job, topic = k
            label = topic if job == '3' else job + ' ' + topic
            print('B1 %-6s %-4s %-9s %.3f%s' % (lang, unit, label, table[k],
                                                '  (not the phone\'s fonts: not asserted)' if lang in uncovered else ''))
        self.assertEqual(len(jobs) * len(langs) * 2, len(table))
        if fonts:
            self.assertEqual(set(), uncovered)
        else:
            self.assertLessEqual(uncovered, NOT_IN_IMAGE_FONTS)
