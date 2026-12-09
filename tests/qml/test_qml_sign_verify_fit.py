"""Platurum, BR-407: the Sign/verify message dialog at the phone's font scale ×3 (the system font 2.0 × «Text size»
150 %) on a 360 dp phone, in every language of the catalogue: its title and the labels of its two buttons («Sign»,
«Verify») are WHOLE — never cut with «…» — and inside the window; at ×1 nothing moves.

Behaviour, over the REAL SignVerifyMessageDialog.qml (loaded as it ships, with the shared M3FullScreenDialog and
M3Button) in a 360 dp window, in a subprocess: offscreen Qt, the app's Material style with Roboto, the real QEConfig
for the text size, an AppController reporting the phone's font scale of the run, the app's translator
(ElectrumTranslator) over the shipped fork catalogue compiled by the shipped compiler and a stand-in Electrum catalogue.
Two wallets: one that can sign (both buttons) and one that cannot (a watching wallet: «Verify» alone).

The texts: the test image has no Electrum catalogue (the electrum/locale submodule is not in the tree), so the
stand-in Electrum catalogue holds, per language, the three texts of TEXTS — typed here by hand from what the app shows,
asked from the real loader (electrum/i18n.py) over Electrum's catalogue at the submodule commit 553395f04 and the fork
catalogue of the tree at 862aa6976. A wrong or missing translation in the stand-in is not what is measured: the scene
reads back the texts the title and the buttons draw and they must equal TEXTS.

A text (the title, a button's label) is whole when:
- it draws the full text and Qt does not mark it `truncated` (an elided text is truncated);
- it is laid out on exactly the lines the FULL text takes in a free Text of the same font and width (no line limit,
  no elide): a second layout, not the one under test;
- its content fits its box (width and height);
and inside when its box lies inside the window and, for a label, inside its button; the two buttons do not overlap and
lie inside the window.
The cases the change is for are produced, not assumed (WRAPS_AT_X3, STACKED): on the base 862aa6976 those texts
were cut (measured by this scene over the base's files: the batch's report).
At ×1 nothing moves where nothing was cut on the base (FIT_AT_X1): the title keeps its one titleLarge line and its box,
the buttons their boxes (AT_X1, recorded on the base before the change), each label one line.

Languages: all of TEXTS. The test image has no font for ta_IN, th_TH, ja_JP, zh_CN, zh_TW: those draw boxes, which
are measured too, but no claim of AT_X1 rests on them.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# (phone font scale, «Text size» setting, window width in dp): ×1 and ×3 (2.0 × 150 %) on 360 dp
RUNS = ((1.0, 100, 360), (2.0, 150, 360))
# the font scale the theme must report in each run: the phone's font × «Text size» / 100, typed by hand
SCALE = {(1.0, 100): 1.0, (2.0, 150): 3.0}
# per language: «Sign/Verify Message», «Sign», «Verify» as the app shows them — asked from the real loader over
# Electrum's catalogue at 553395f04 and the fork catalogue at 862aa6976 (typed by hand from that run, see the docblock)
TEXTS = {
    'en_UK': ('Sign/Verify Message', 'Sign', 'Verify'),
    'ar_SA': ('توقيع/تحقّق من رسالة', 'وقع', 'تحقق'),
    'bg_BG': ('Подписване/проверка на съобщение', 'Подпис', 'Потвърждаване'),
    'cs_CZ': ('Podepsat/Ověřit zprávu', 'Podepsat', 'Ověřit'),
    'da_DK': ('Signér/verificér besked', 'Signér', 'Verificér'),
    'de_DE': ('Nachricht signieren/verifizieren', 'Signieren', 'Verifizieren'),
    'el_GR': ('Υπογραφή/Επαλήθευση μηνύματος', 'Υπογραφή', 'Επαλήθευση'),
    'eo_UY': ('Subskribi/Kontroli mesaĝon', 'Subskribi', 'Kontroli'),
    'es_ES': ('Firmar/verificar mensaje', 'Firmar', 'Verificar'),
    'fa_IR': ('امضا/راستی‌آزمایی پیام', 'امضا', 'راستی‌آزمایی'),
    'fr_FR': ('Signer/Vérifier un message', 'Signer', 'Vérifier'),
    'hu_HU': ('Üzemet Aláírása/Ellenőrzése', 'Aláírás', 'Ellenőrzés'),
    'hy_AM': ('Ստորագրել/ստուգել հաղորդագրություն', 'Նշան', 'Ստուգել'),
    'id_ID': ('Tanda tangani/Verifikasi pesan', 'Tanda Tangani', 'Verifikasi'),
    'it_IT': ('Firma/Verifica messaggio', 'Firma', 'Verifica'),
    'ja_JP': ('メッセージの署名/検証', '署名', '検証'),
    'ky_KG': ('Билдирүүгө кол коюу/текшерүү', 'Кол коюу', 'Текшерүү'),
    'lv_LV': ('Parakstīt/pārbaudīt ziņojumu', 'Parakstīt', 'Pārbaudīt'),
    'nb_NO': ('Signer/verifiser melding', 'Signer', 'Verifiser'),
    'nl_NL': ('Teken/Verifiëer Bericht', 'Ondertekenen', 'Verifiëren'),
    'pl_PL': ('Podpisz/zweryfikuj wiadomość', 'Podpisz', 'Weryfikuj'),
    'pt_BR': ('Assinar/verificar mensagem', 'Assinar', 'Verificar'),
    'pt_PT': ('Assinar/verificar mensagem', 'Assinar', 'Verificar'),
    'ro_RO': ('Semnează/verifică mesajul', 'Semnează', 'Verificare'),
    'ru_RU': ('Подписать/проверить сообщение', 'Подписать', 'Проверить'),
    'sk_SK': ('Podpísať/overiť správu', 'Podpísať', 'Overiť'),
    'sl_SI': ('Podpiši/preveri sporočilo', 'Podpiši', 'Preveri'),
    'sv_SE': ('Signera/verifiera meddelande', 'Signera', 'Verifiera'),
    'ta_IN': ('செய்தியைக் கையொப்பமிடு/சரிபார்', 'கையொப்பமிடு', 'சரிபார்'),
    'th_TH': ('ลงนาม/ตรวจสอบข้อความ', 'ลงนาม', 'ตรวจสอบ'),
    'tr_TR': ('Mesaj imzala/doğrula', 'İmza', 'Doğrulandı'),
    'uk_UA': ('Підписати/перевірити повідомлення', 'Підписати', 'Перевірити'),
    'vi_VN': ('Kí/Xác minh thông điệp', 'Kí', 'Xác minh'),
    'zh_CN': ('签名/验证消息', '签名', '验证'),
    'zh_TW': ('簽署／驗證訊息', '簽署', '驗證'),
}
UNFONTED = ('ta_IN', 'th_TH', 'ja_JP', 'zh_CN', 'zh_TW')
FONTED = tuple(l for l in TEXTS if l not in UNFONTED)
# the wallet can sign (both buttons) / cannot (Verify alone)
SIGNERS = (True, False)

_SCRIPT = r'''
import importlib.util, json, os, sys, tempfile, time
sys.path.insert(0, os.getcwd())
args = json.loads(open(sys.argv[1], encoding='utf-8').read())
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum import i18n
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt.i18n import ElectrumTranslator
from electrum.gui.qml.qeconfig import QEConfig

spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
tmp = tempfile.mkdtemp(prefix='sign-verify-fit-')
fork, ele = os.path.join(tmp, 'fork'), os.path.join(tmp, 'electrum')
for lang, texts in args['texts'].items():
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
    # the stand-in Electrum catalogue: the three texts of the language, no context (as Electrum's catalogue keeps them)
    lines = ['msgid ""', 'msgstr ""', tool._quote('Language: %s\n' % lang),
             tool._quote('Content-Type: text/plain; charset=UTF-8\n'), '']
    for msgid, msgstr in zip(('Sign/Verify Message', 'Sign', 'Verify'), texts):
        lines += ['msgid ' + tool._quote(msgid), 'msgstr ' + tool._quote(msgstr), '']
    src = os.path.join(tmp, 'electrum-%s.po' % lang)
    with open(src, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    tool.compile_po(src, os.path.join(ele, lang, 'LC_MESSAGES', 'electrum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, ele

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return float(args['font'])
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(result=str)
    def clipboardToText(self): return ''

class Bitcoin(QObject):
    @pyqtSlot(str, result=bool)
    def isAddress(self, s): return False

class Wallet(QObject):
    messageSigned = pyqtSignal(str)
    signMessageError = pyqtSignal(str)
    canSignMessageChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._can = True
    @pyqtProperty(bool, notify=canSignMessageChanged)
    def canSignMessage(self): return self._can
    def setCan(self, v):
        self._can = v
        self.canSignMessageChanged.emit()
    @pyqtSlot(str, result=bool)
    def isAddressMine(self, s): return False

class Daemon(QObject):
    verifyMessageError = pyqtSignal(str)
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Bitcoin, 'org.electrum', 1, 0, 'Bitcoin')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.GUI_QML_M3_THEME = 'light'
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon = AppController(), Daemon()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('FixedFont', 'monospace')
m3dir = args['m3']
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Layouts\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(args['scene'], encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)
w.setProperty('width', args['window'])
translator = ElectrumTranslator()
app.installTranslator(translator)

def settle(s=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

w.openDialog()
settle()
out = []
for lang in args['texts']:
    i18n.set_language(lang)
    engine.retranslate()
    settle()
    views = {}
    for can in args['signers']:
        daemon.currentWallet.setCan(can)
        settle(0.2)
        views[str(can)] = json.loads(w.measure())
    out.append(dict(lang=lang, views=views))
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = r'''ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property QtObject keyboardFreeZone: QtObject { property string state: 'hidden' }
    property Component messageDialog: null
    property Component genericShareDialog: null
    property var _dialog: null

    Text { id: freeProbe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }

    function openDialog() {
        var component = Qt.createComponent(Qt.resolvedUrl('SignVerifyMessageDialog.qml'))
        _dialog = component.createObject(app, {})
        _dialog.open()
    }

    function itemsOf(root, keep) {
        var found = [], seen = []   // an item is reached as a child and as a contentItem: once
        function walk(item) {
            if (!item || seen.indexOf(item) >= 0) return
            seen.push(item)
            if (keep(item)) found.push(item)
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
            if (item.contentItem && item.contentItem !== item) walk(item.contentItem)
        }
        walk(root)
        return found
    }
    function shownTexts(root) {
        // the visible text items under `root` that draw something (a Text, an M3Text)
        return itemsOf(root, function(c) {
            return c.visible && c.width > 0 && c.text !== undefined && c.lineCount !== undefined && ('' + c.text) !== ''
                && c.truncated !== undefined
        })
    }
    function box(it) {
        var p = it.mapToItem(null, 0, 0)
        return { x: p.x, y: p.y, w: it.width, h: it.height }
    }
    function textGeometry(t) {
        freeProbe.font = t.font
        freeProbe.lineHeightMode = t.lineHeightMode
        freeProbe.lineHeight = t.lineHeight
        freeProbe.width = t.width - t.leftPadding - t.rightPadding
        freeProbe.text = '' + t.text
        var b = box(t)
        return { drawn: '' + t.text, truncated: t.truncated === true, lines: t.lineCount, free: freeProbe.lineCount,
                 cw: t.contentWidth, ch: t.contentHeight,
                 roomW: t.width - t.leftPadding - t.rightPadding, roomH: t.height - t.topPadding - t.bottomPadding,
                 x: b.x, y: b.y, w: b.w, h: b.h, window: app.width }
    }
    function measure() {
        // the title: the text of the dialog's header that draws the dialog's title
        var titles = itemsOf(_dialog.header, function(c) {
            return c.visible && ('' + c).indexOf('M3Text_QMLTYPE') === 0 && ('' + c.text) === _dialog.title
        })
        // the buttons below the content: the visible buttons with a label (Sign, Verify), in their order on the screen
        var buttons = itemsOf(_dialog.contentItem, function(c) {
            return c.visible && ('' + c).indexOf('M3Button_QMLTYPE') === 0
        })
        // (by the centre of their row — two buttons side by side may differ in height, centred — then from the left)
        buttons.sort(function(a, b) {
            var p = a.mapToItem(null, 0, a.height / 2), q = b.mapToItem(null, 0, b.height / 2)
            return (Math.abs(p.y - q.y) < 1 ? 0 : p.y - q.y) || p.x - q.x
        })
        return JSON.stringify({
            scale: m3.textScale,
            window: app.width,
            titles: titles.map(function(t) { var g = textGeometry(t); g.role = t.role; return g }),
            buttons: buttons.map(function(b) {
                return { text: '' + b.text, box: box(b), labels: shownTexts(b.contentItem).map(textGeometry) }
            })
        })
    }
}
'''


def run(font, setting, window, langs=tuple(TEXTS), signers=SIGNERS):
    with tempfile.TemporaryDirectory(prefix='sign-verify-fit-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, font=font, window=window,
                           texts={l: TEXTS[l] for l in langs}, signers=list(signers)), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


def text_problems(g):
    """what keeps the measured text `g` from being whole and inside the window, as words ([] = whole and inside)"""
    out = []
    if g['truncated']:
        out.append('truncated')
    if g['lines'] != g['free']:
        out.append('lines %d of %d' % (g['lines'], g['free']))
    if g['cw'] > g['roomW'] + 0.5 or g['ch'] > g['roomH'] + 0.5:
        out.append('content %gx%g in %gx%g' % (g['cw'], g['ch'], g['roomW'], g['roomH']))
    if g['x'] < -0.5 or g['x'] + g['w'] > g['window'] + 0.5:
        out.append('box %g..%g outside 0..%g' % (g['x'], g['x'] + g['w'], g['window']))
    return out


def _inside(a, b):
    return (a['x'] >= b['x'] - 0.5 and a['y'] >= b['y'] - 0.5 and a['x'] + a['w'] <= b['x'] + b['w'] + 0.5
            and a['y'] + a['h'] <= b['y'] + b['h'] + 0.5)


def _overlap(a, b):
    return (a['x'] < b['x'] + b['w'] - 0.5 and b['x'] < a['x'] + a['w'] - 0.5
            and a['y'] < b['y'] + b['h'] - 0.5 and b['y'] < a['y'] + a['h'] - 0.5)


def button_problems(buttons, window):
    """what keeps the measured buttons from being whole and inside, as words ([] = whole and inside)"""
    out = []
    for b in buttons:
        if len(b['labels']) != 1:
            out.append('%r: %d labels' % (b['text'], len(b['labels'])))
        for g in b['labels']:
            out += ['%r: %s' % (b['text'], p) for p in text_problems(g)]
            if not _inside(g, b['box']):
                out.append('%r: label outside its button' % b['text'])
        if b['box']['x'] < -0.5 or b['box']['x'] + b['box']['w'] > window + 0.5:
            out.append('%r: button outside the window' % b['text'])
    for i in range(len(buttons) - 1):
        if _overlap(buttons[i]['box'], buttons[i + 1]['box']):
            out.append('%r overlaps %r' % (buttons[i]['text'], buttons[i + 1]['text']))
    return out


def _box(g):
    return (g['x'], g['y'], g['w'], g['h'])


# at ×1, the boxes (x, y, width, height in the window) on the base 862aa6976, before the change — measured by this
# scene over the base's files (the batch's report, «BR-407 base measure»): the title; «Sign» and «Verify» of the wallet
# that can sign; «Verify» alone. The same in every language where nothing was cut there (FIT_AT_X1)
AT_X1 = ((56, 42, 296, 29), ((16, 680, 160, 56), (184, 680, 160, 56)), ((16, 680, 328, 56),))
# the languages with a font where, on the base at ×1, neither the title nor a label was cut — for both wallets
# (nl_NL: for the wallet that cannot sign only — its «Ondertekenen» was cut beside «Verifiëren»)
FIT_AT_X1 = ('en_UK', 'ar_SA', 'cs_CZ', 'da_DK', 'eo_UY', 'es_ES', 'fa_IR', 'fr_FR', 'hu_HU', 'it_IT', 'lv_LV',
             'nb_NO', 'pt_BR', 'pt_PT', 'ro_RO', 'sk_SK', 'sl_SI', 'sv_SE', 'tr_TR', 'vi_VN')
FIT_AT_X1_ALONE = ('nl_NL',)
# the cases the change is for, produced (cut on the base, the measure above): at ×3 the Russian title is wider than
# its line (it wraps); at ×3 the Russian labels do not fit side by side (the buttons stand one above the other); at ×1
# the Bulgarian «Потвърждаване» and the Dutch «Ondertekenen» did not fit beside the other button
WRAPS_AT_X3 = ('ru_RU', 'de_DE', 'el_GR', 'hy_AM', 'uk_UA')
STACKED = {(3.0, 'ru_RU'), (3.0, 'de_DE'), (1.0, 'bg_BG'), (1.0, 'nl_NL'), (1.0, 'id_ID')}


class TestSignVerifyWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: run(*key) for key in RUNS}

    def views(self):
        """one view per run, language and wallet"""
        n = 0
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            self.assertEqual(list(TEXTS), [one['lang'] for one in r])
            for one in r:
                for can in SIGNERS:
                    n += 1
                    yield key, one['lang'], can, one['views'][str(can)]
        self.assertEqual(len(RUNS) * len(TEXTS) * len(SIGNERS), n)

    def test_the_scenes_ran_at_the_runs_font_scale(self):
        for key, lang, can, view in self.views():
            with self.subTest(key=key, lang=lang, can=can):
                self.assertEqual((SCALE[key[:2]], key[2]), (view['scale'], view['window']))

    def test_the_texts_are_the_catalogue_s(self):
        for key, lang, can, view in self.views():
            title, sign, verify = TEXTS[lang]
            with self.subTest(key=key, lang=lang, can=can):
                self.assertEqual([title], [g['drawn'] for g in view['titles']])
                self.assertEqual([sign, verify] if can else [verify], [b['text'] for b in view['buttons']])
                self.assertEqual([[sign], [verify]] if can else [[verify]],
                                 [[g['drawn'] for g in b['labels']] for b in view['buttons']])

    def test_the_title_and_the_labels_are_whole_and_inside(self):
        for key, lang, can, view in self.views():
            with self.subTest(key=key, lang=lang, can=can):
                self.assertEqual(([[]], []), ([text_problems(g) for g in view['titles']],
                                              button_problems(view['buttons'], view['window'])))

    def test_at_x1_nothing_moves_where_it_fit(self):
        r = {one['lang']: one['views'] for one in self.runs[(1.0, 100, 360)]}
        title, both, alone = AT_X1
        for lang in FIT_AT_X1 + FIT_AT_X1_ALONE:
            for can in ((False,) if lang in FIT_AT_X1_ALONE else SIGNERS):
                with self.subTest(lang=lang, can=can):
                    v = r[lang][str(can)]
                    self.assertEqual((title, 'titleLarge', 1), (_box(v['titles'][0]), v['titles'][0]['role'],
                                                                 v['titles'][0]['lines']))
                    self.assertEqual(both if can else alone, tuple(_box(b['box']) for b in v['buttons']))
                    self.assertEqual([1] * len(v['buttons']), [b['labels'][0]['lines'] for b in v['buttons']])

    def test_the_hard_cases_are_produced(self):
        x3 = {one['lang']: one['views'] for one in self.runs[(2.0, 150, 360)]}
        for lang in WRAPS_AT_X3:
            with self.subTest(lang=lang, case='the title wraps'):
                g = x3[lang]['True']['titles'][0]
                self.assertEqual('titleMedium', g['role'])
                self.assertGreater(g['free'], 1)
                self.assertEqual(g['free'], g['lines'])
        for scale, lang in sorted(STACKED):
            run_ = self.runs[(2.0, 150, 360) if scale == 3.0 else (1.0, 100, 360)]
            v = {one['lang']: one['views'] for one in run_}[lang]['True']
            with self.subTest(lang=lang, scale=scale, case='one above the other'):
                sign, verify = (b['box'] for b in v['buttons'])
                self.assertEqual((sign['x'], sign['w']), (verify['x'], verify['w']))  # one column, the same width
                self.assertGreaterEqual(verify['y'], sign['y'] + sign['h'])  # «Verify» under «Sign»


if __name__ == '__main__':
    unittest.main()
