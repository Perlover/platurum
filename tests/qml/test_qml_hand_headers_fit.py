"""Platurum, BR-385: the three section headers built by hand (an M3Text of role titleSmall in primary, not the shared
M3SectionHeader) — «Message» and «Signature» of the Sign/verify message dialog, «Keystore» of the Wallet details page —
are WHOLE and INSIDE their dialog or page at the phone's font scale ×3 (the system font 2.0 × «Text size» 150 %) on a
360 dp phone, in every language of the catalogue; at ×1 they stand where they stood before the change.

Behaviour, over the REAL SignVerifyMessageDialog.qml and WalletDetailsPage.qml (loaded as they ship, not cut out as
text) in a 360 dp window, in a subprocess: offscreen Qt, the app's Material style, the real QEConfig for the text size,
an AppController reporting the phone's font scale of the run, the app's translator (ElectrumTranslator) over the
shipped fork catalogue compiled by the shipped compiler and a stand-in Electrum catalogue (below). Stand-ins give the
pages what they read: a wallet that can sign, with three keystores (as a 2FA wallet has: the header then carries its
number, «Keystore #2» the longest), and the sign/verify verdict set by hand (none, «Valid!», «Invalid!»: the verdict
stands in the header's row and narrows it).

The texts: «Message» and «Signature» come only from Electrum's catalogue (the fork's catalogue has no translation of
its own for them) and the test image has none (the electrum/locale submodule is not in the tree). So the stand-in
Electrum catalogue holds, per language, the five texts of TEXTS — typed here by hand from what the app shows, measured
over Electrum's compiled catalogue of the APK build (.apk-build/src/electrum/locale/locale) and the fork catalogue
at the snapshot named in TEXTS' comment. A wrong or missing translation in the stand-in is not what is measured: the
scene reads back the texts the headers draw and they must equal TEXTS.

A header is whole when (the rule of tests/qml/test_qml_backup_page_fits.py):
- it draws the full text (TEXTS) and Qt does not mark it `truncated`;
- it is laid out on exactly the lines the FULL text takes in a free Text of the same font and width (no line limit,
  no elide): a second layout, not the one under test;
- its content fits its box (width and height);
- while a text stands beside it on its line (the verdict beside «Signature»), its box is at least as wide as its text
  (implicitWidth): the row gives the verdict its width and the header the rest, and a header narrower than its text
  there is SQUEEZED — its words wrapped or its one word broken while the verdict could have gone under it. The free
  Text above has the header's own width and breaks the same way, so it cannot see this; a header alone (or beside the
  key icon) that is narrower than its text just wraps, which is allowed;
and it is inside when its box lies inside the window (a header with no width of its own is as wide as its text and
runs past the edge without being cut or wrapped) and inside the row that holds it, and no other item of that row (the
verdict beside «Signature», the key icon before «Keystore») overlaps it, leaves the window or is cut itself.
The cases the change is for are produced, not assumed (LINES_AT_X3, VERDICT_AT_X3): a one-word header wider than the
column, a keystore header wider than its row, a verdict that leaves the header no room beside it and goes under it.
×3 runs twice: in the 360 dp window and in a 361 dp one — there, on bf7d047fa, the verdict rule compared fractional
widths while the layout rounds the verdict's width up, and Italian «Firma» beside «Non valido!» was a fraction of a
pixel short and broke inside its word (the squeeze above; VERDICT_AT_X3 holds that case).
At ×1 nothing moves: the boxes of AT_X1 (recorded on the base before the change) for six languages, and in every
language with a font each header keeps one line and the verdict stays beside «Signature».
Not proven here: the verdict's own limit (`Layout.maximumWidth` of the row's width, when it stands under the header) is
reached only by ta_IN, which this image draws as boxes (no font) — no claim rests on it.

Languages: all of TEXTS. The test image has no font for ta_IN, th_TH, ja_JP, zh_CN, zh_TW: those draw boxes, which
are measured too, but no claim rests on them (they are not in the languages the whole-rule's coverage is asserted for:
FONTED).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# (phone font scale, «Text size» setting, window width in dp): ×1 and ×3 (2.0 × 150 %) on 360 dp, and ×3 on 361 dp
RUNS = ((1.0, 100, 360), (2.0, 150, 360), (2.0, 150, 361))
# the font scale the theme must report in each run: the phone's font × «Text size» / 100, typed by hand
SCALE = {(1.0, 100): 1.0, (2.0, 150): 3.0}
# per language: «Message», «Signature», «Keystore», «Valid!», «Invalid!» as the app shows them — the fork catalogue at
# 94c361229 over Electrum's compiled catalogue of the APK build, recorded (typed by hand from that run, see the docblock)
TEXTS = {
    'en_UK': ('Message', 'Signature', 'Keystore', 'Valid!', 'Invalid!'),
    'ar_SA': ('رسالة', 'التوقيع', 'مخزن المفاتيح', 'صالح!', 'غير صالح!'),
    'bg_BG': ('Съобщение', 'Подпис', 'Хранилище за ключове', 'Валидно!', 'Невалидно!'),
    'cs_CZ': ('Zpráva', 'Podpis', 'Úložiště klíčů', 'Platné!', 'Neplatné!'),
    'da_DK': ('Besked', 'Signatur', 'Nøglelager', 'Gyldig!', 'Ugyldig!'),
    'de_DE': ('Nachricht', 'Signatur', 'Schlüsselspeicher', 'Gültig!', 'Ungültig!'),
    'el_GR': ('Μήνυμα', 'Υπογραφή', 'Χώρος αποθήκευσης κλειδιών', 'Έγκυρο!', 'Μη έγκυρο!'),
    'eo_UY': ('Mesaĝo', 'Subskribo', 'Ŝlosilujo', 'Valida!', 'Nevalida!'),
    'es_ES': ('Mensaje', 'Firma', 'Almacén de claves', '¡Válida!', '¡No válida!'),
    'fa_IR': ('پیام', 'امضا', 'مخزن کلید', 'معتبر است!', 'نامعتبر است!'),
    'fr_FR': ('Message', 'Signature', 'Magasin de clés', 'Valide !', 'Invalide !'),
    'hu_HU': ('Üzenet', 'Aláírás', 'Kulcstár', 'Érvényes!', 'Érvénytelen!'),
    'hy_AM': ('Հաղորդագրություն', 'Ստորագրություն', 'Բանալիների պահոց', 'Վավեր է!', 'Անվավեր է!'),
    'id_ID': ('Pesan', 'Tanda Tangan', 'Keystore', 'Valid!', 'Tidak valid!'),
    'it_IT': ('Messaggio', 'Firma', 'Keystore', 'Valido!', 'Non valido!'),
    'ja_JP': ('メッセージ', '署名', 'キーストア', '有効!', '無効!'),
    'ky_KG': ('Билдирүү', 'Кол тамга', 'Ачкыч сактагыч', 'Жарактуу!', 'Жараксыз!'),
    'lv_LV': ('Ziņojums', 'Paraksts', 'Atslēgu glabātuve', 'Derīgs!', 'Nederīgs!'),
    'nb_NO': ('Melding', 'Signatur', 'Nøkkellager', 'Gyldig!', 'Ugyldig!'),
    'nl_NL': ('Bericht', 'Handtekening', 'Sleutelopslag', 'Geldig!', 'Ongeldig!'),
    'pl_PL': ('Wiadomość', 'Podpis', 'Przechowalnia kluczy', 'Prawidłowy!', 'Nieprawidłowy!'),
    'pt_BR': ('Mensagem', 'Assinatura', 'Keystore', 'Válido', 'Inválido'),
    'pt_PT': ('Mensagem', 'Assinatura', 'Keystore', 'Válida!', 'Inválida!'),
    'ro_RO': ('Mesaj', 'Semnătură', 'Depozit de chei', 'Valid!', 'Nevalid!'),
    'ru_RU': ('Сообщение', 'Подпись', 'Хранилище ключей', 'Верна!', 'Неверна!'),
    'sk_SK': ('Správa', 'Podpis', 'Úložisko kľúčov', 'Platný!', 'Neplatný!'),
    'sl_SI': ('Sporočilo', 'Podpis', 'Shramba ključev', 'Veljavno!', 'Neveljavno!'),
    'sv_SE': ('Meddelande', 'Signatur', 'Nyckellager', 'Giltig!', 'Ogiltig!'),
    'ta_IN': ('செய்தி', 'கையொப்பம்', 'கீஸ்டோர்', 'செல்லுபடியானது!', 'செல்லாதது!'),
    'th_TH': ('ข้อความ', 'ลายเซ็น', 'คีย์สโตร์', 'ถูกต้อง!', 'ไม่ถูกต้อง!'),
    'tr_TR': ('Mesaj', 'İmza', 'Anahtar deposu', 'Geçerli!', 'Geçersiz!'),
    'uk_UA': ('Повідомлення', 'Підпис', 'Сховище ключів', 'Дійсний!', 'Недійсний!'),
    'vi_VN': ('Tin nhắn', 'Chữ kí', 'Kho khoá', 'Hợp lệ!', 'Không hợp lệ!'),  # «Message»: the fork's entry since BR-478
    'zh_CN': ('消息', '签名', '密钥库', '有效!', '无效！'),
    'zh_TW': ('訊息', '簽章', '密鑰庫', '有效！', '無效！'),
}
# the languages the test image has no font for (fc-list :lang=<xx> is empty in electrum-m3-qml:6.10): measured, no
# claim rests on them
UNFONTED = ('ta_IN', 'th_TH', 'ja_JP', 'zh_CN', 'zh_TW')
FONTED = tuple(l for l in TEXTS if l not in UNFONTED)
# the verdicts of SignVerifyMessageDialog.Check, set by hand: Unknown, Valid, Invalid (the enum's order)
VERDICTS = (0, 1, 2)
# three keystores, as a 2FA wallet has: «Keystore #0», «#1», «#2» (the page numbers them from its Repeater's index)
KEYSTORES = 3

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
tmp = tempfile.mkdtemp(prefix='hand-headers-')
fork, ele = os.path.join(tmp, 'fork'), os.path.join(tmp, 'electrum')
for lang, texts in args['texts'].items():
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    if os.path.exists(po):
        tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
    # the stand-in Electrum catalogue: the five texts of the language, no context (as Electrum's catalogue keeps them)
    lines = ['msgid ""', 'msgstr ""', tool._quote('Language: %s\n' % lang),
             tool._quote('Content-Type: text/plain; charset=UTF-8\n'), '']
    for msgid, msgstr in zip(('Message', 'Signature', 'Keystore', 'Valid!', 'Invalid!'), texts):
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
    @pyqtSlot(str)
    def textToClipboard(self, s): pass
    @pyqtSlot(str, result=QObject)
    def plugin(self, name): return None

class Bitcoin(QObject):
    @pyqtSlot(str, result=bool)
    def isAddress(self, s): return False

class Biometrics(QObject):
    @pyqtProperty(bool, constant=True)
    def isAvailable(self): return False
    @pyqtProperty(bool, constant=True)
    def isEnabled(self): return False

class Wallet(QObject):
    messageSigned = pyqtSignal(str)
    signMessageError = pyqtSignal(str)
    @pyqtProperty(str, constant=True)
    def name(self): return 'default_wallet'
    @pyqtProperty(str, constant=True)
    def walletType(self): return 'standard'
    @pyqtProperty(str, constant=True)
    def txinType(self): return 'p2wpkh'
    @pyqtProperty(bool, constant=True)
    def canSignMessage(self): return True
    @pyqtProperty(bool, constant=True)
    def canSignWithoutServer(self): return True
    @pyqtProperty(bool, constant=True)
    def isDeterministic(self): return True
    @pyqtProperty(bool, constant=True)
    def isWatchOnly(self): return False
    @pyqtProperty(bool, constant=True)
    def isEncrypted(self): return False
    @pyqtProperty(bool, constant=True)
    def isHardware(self): return False
    @pyqtProperty(bool, constant=True)
    def isLightning(self): return False
    @pyqtProperty(bool, constant=True)
    def canHaveLightning(self): return False
    @pyqtProperty(bool, constant=True)
    def hasSeed(self): return False
    @pyqtProperty(str, constant=True)
    def seed(self): return ''
    @pyqtProperty(str, constant=True)
    def seedPassphrase(self): return ''
    @pyqtProperty(str, constant=True)
    def lightningNodePubkey(self): return ''
    @pyqtProperty('QVariantMap', constant=True)
    def billingInfo(self): return {}
    @pyqtProperty('QVariantList', constant=True)
    def keystores(self):
        return [{'keystore_type': 'bip32', 'watch_only': False, 'num_imported': 0, 'derivation_prefix': "m/0h",
                 'fingerprint': '0a1b2c3d', 'master_pubkey': 'zpub' + 'A' * 107} for _i in range(args['keystores'])]
    @pyqtSlot(str, result=bool)
    def isAddressMine(self, s): return False

class Daemon(QObject):
    verifyMessageError = pyqtSignal(str)
    def __init__(self):
        super().__init__()
        self._w = Wallet()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return self._w
    @pyqtProperty(bool, constant=True)
    def singlePassword(self): return True
    @pyqtProperty(int, constant=True)
    def numWalletsWithPassword(self): return 1
    @pyqtProperty(QObject, constant=True)
    def availableWallets(self): return None

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Bitcoin, 'org.electrum', 1, 0, 'Bitcoin')
config = SimpleConfig({}, read_user_dir_function=lambda: tmp)
config.GUI_QML_M3_TEXT_SCALE = args['setting']
config.GUI_QML_M3_THEME = 'light'
qeconfig = QEConfig(config)
engine = QQmlEngine()
ctx = engine.rootContext()
appcontroller, daemon, biometrics = AppController(), Daemon(), Biometrics()
ctx.setContextProperty('Config', qeconfig)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('Daemon', daemon)
ctx.setContextProperty('Biometrics', biometrics)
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
    for verdict in args['verdicts']:
        w.setVerdict(verdict)
        settle(0.2)
        views[verdict] = json.loads(w.measure())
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
    property var routes: QtObject { property url walletDetails: '' }
    property var stack: null
    property Component messageDialog: null
    property Component passwordDialog: null
    property Component genericShareDialog: null
    property var _dialog: null
    function pushPage(u) {}
    function pushPageOnRoot(u) {}

    Text { id: freeProbe; visible: false; wrapMode: Text.Wrap; textFormat: Text.PlainText }

    WalletDetailsPage {
        id: page
        anchors.fill: parent
    }

    function openDialog() {
        var component = Qt.createComponent(Qt.resolvedUrl('SignVerifyMessageDialog.qml'))
        _dialog = component.createObject(app, {})
        _dialog.open()
    }
    function setVerdict(v) { _dialog._verified = v }

    function itemsOf(root, keep) {
        var found = [], seen = []   // an item is reached as a child and as a contentItem: once
        function walk(item) {
            if (seen.indexOf(item) >= 0) return
            seen.push(item)
            if (keep(item)) found.push(item)
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) walk(kids[i])
            if (item.contentItem && item.contentItem !== item) walk(item.contentItem)
        }
        walk(root)
        return found
    }
    // the hand-built headers: an M3Text itself (not a derived control such as M3SectionHeader), titleSmall, primary
    function headersOf(root) {
        var found = itemsOf(root, function(c) {
            return c.visible && ('' + c).indexOf('M3Text_QMLTYPE') === 0 && c.role === 'titleSmall'
                && Qt.colorEqual(c.color, m3.primary)
        })
        found.sort(function(a, b) { return a.mapToItem(null, 0, 0).y - b.mapToItem(null, 0, 0).y })
        return found
    }
    function geometry(t) {
        freeProbe.font = t.font
        freeProbe.lineHeightMode = t.lineHeightMode
        freeProbe.lineHeight = t.lineHeight
        freeProbe.width = t.width - t.leftPadding - t.rightPadding
        freeProbe.text = '' + t.text
        var p = t.mapToItem(null, 0, 0)
        var row = t.parent, r = row.mapToItem(null, 0, 0)
        // the other visible items of the header's row (the verdict beside «Signature», the key icon before «Keystore»)
        var others = []
        var kids = row.children || []
        for (var i = 0; i < kids.length; i++) {
            var k = kids[i]
            if (k === t || !k.visible || k.width <= 0) continue
            var q = k.mapToItem(null, 0, 0)
            var o = { x: q.x, y: q.y, w: k.width, h: k.height, text: k.text !== undefined ? '' + k.text : null }
            if (k.text !== undefined) {
                o.truncated = k.truncated === true
                o.cw = k.contentWidth
                o.ch = k.contentHeight
            }
            others.push(o)
        }
        return { drawn: '' + t.text, truncated: t.truncated === true, lines: t.lineCount, free: freeProbe.lineCount,
                 cw: t.contentWidth, ch: t.contentHeight, iw: t.implicitWidth,
                 roomW: t.width - t.leftPadding - t.rightPadding, roomH: t.height - t.topPadding - t.bottomPadding,
                 x: p.x, y: p.y, w: t.width, h: t.height, rowX: r.x, rowW: row.width, window: app.width,
                 others: others }
    }
    function measure() {
        var root = _dialog.contentItem
        return JSON.stringify({
            scale: m3.textScale,
            window: app.width,
            dialog: headersOf(root).map(geometry),
            page: headersOf(page).map(geometry),
            verdict: _dialog._verified
        })
    }
}
'''


def run(font, setting, window, langs=tuple(TEXTS), verdicts=VERDICTS, keystores=KEYSTORES):
    with tempfile.TemporaryDirectory(prefix='hand-headers-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, font=font, window=window,
                           texts={l: TEXTS[l] for l in langs}, verdicts=list(verdicts), keystores=keystores), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


def _overlap(a, b):
    return (a['x'] < b['x'] + b['w'] - 0.5 and b['x'] < a['x'] + a['w'] - 0.5
            and a['y'] < b['y'] + b['h'] - 0.5 and b['y'] < a['y'] + a['h'] - 0.5)


def _same_line(a, b):
    """the two boxes share a line: their heights overlap (side by side, not one under the other)"""
    return a['y'] < b['y'] + b['h'] - 0.5 and b['y'] < a['y'] + a['h'] - 0.5


def problems(g):
    """what keeps the measured header `g` from being whole and inside, as words ([] = whole and inside)"""
    out = []
    if g['truncated']:
        out.append('truncated')
    if g['lines'] != g['free']:
        out.append('lines %d of %d' % (g['lines'], g['free']))
    if g['cw'] > g['roomW'] + 0.5 or g['ch'] > g['roomH'] + 0.5:
        out.append('content %gx%g in %gx%g' % (g['cw'], g['ch'], g['roomW'], g['roomH']))
    if g['x'] < -0.5 or g['x'] + g['w'] > g['window'] + 0.5:
        out.append('box %g..%g outside 0..%g' % (g['x'], g['x'] + g['w'], g['window']))
    if g['x'] + g['w'] > g['rowX'] + g['rowW'] + 0.5:
        out.append('box ends at %g past its row at %g' % (g['x'] + g['w'], g['rowX'] + g['rowW']))
    for o in g['others']:
        name = o['text'] if o['text'] is not None else 'item'
        if o['text'] is not None and _same_line(g, o) and g['w'] + 0.01 < g['iw']:
            out.append('squeezed beside %r: %g wide, its text %g' % (name, g['w'], g['iw']))
        if _overlap(g, o):
            out.append('overlaps %r' % name)
        if o['x'] < -0.5 or o['x'] + o['w'] > g['window'] + 0.5:
            out.append('%r outside the window' % name)
        if 'cw' in o and (o['truncated'] or o['cw'] > o['w'] + 0.5 or o['ch'] > o['h'] + 0.5):
            out.append('%r cut: %gx%g in %gx%g' % (name, o['cw'], o['ch'], o['w'], o['h']))
    return out


def _box(g):
    return (g['x'], g['y'], g['w'], g['h'])


# at ×1, the boxes (x, y, width, height in the window) on the base 94c361229, before the change — measured by this
# scene over the base's two files (evidence: .apk-build/evidence/light-hand-headers/measure/base2-x1.json): «Message»,
# «Signature» with no verdict, «Keystore #0», then the verdict beside «Signature»: «Valid!», «Invalid!»
AT_X1 = {
    'en_UK': ((16, 176, 58, 20), (16, 348, 328, 20), (42, 144, 302, 20), (308, 348, 36, 20), (298, 348, 46, 20)),
    'de_DE': ((16, 176, 62, 20), (16, 348, 328, 20), (42, 144, 302, 20), (302, 348, 42, 20), (287, 348, 57, 20)),
    'el_GR': ((16, 176, 52, 20), (16, 348, 328, 20), (42, 144, 302, 20), (292, 348, 52, 20), (269, 348, 75, 20)),
    'hy_AM': ((16, 176, 146, 20), (16, 348, 328, 20), (42, 144, 302, 20), (278, 348, 66, 20), (259, 348, 85, 20)),
    'pl_PL': ((16, 176, 75, 20), (16, 348, 328, 20), (42, 144, 302, 20), (266, 348, 78, 20), (246, 348, 98, 20)),
    'ru_RU': ((16, 176, 77, 20), (16, 348, 328, 20), (42, 144, 302, 20), (299, 348, 45, 20), (283, 348, 61, 20)),
}
# at ×3, the cases the change is for, so that they are produced, not assumed (lines of the free layout, measured on the
# base 94c361229 where each of them was cut or ran off: base-x3.txt of the evidence): «Message» in Armenian is one word
# wider than the column; «Keystore #N» in Russian and Greek is wider than its row
LINES_AT_X3 = {('hy_AM', 'Message'): 2, ('ru_RU', 'Keystore'): 2, ('el_GR', 'Keystore'): 3}
# at ×3, where the verdict stands (language, verdict, window): beside «Signature» while both fit on one line (Russian
# «Верна!»), under it when not (Polish «Nieprawidłowy!»: on the base it squeezed the header to a letter a line; Italian
# «Non valido!» on 361 dp: on bf7d047fa it stood beside and left «Firma» a fraction of a pixel short, broken in two)
VERDICT_AT_X3 = {('ru_RU', 1, 360): 'beside', ('pl_PL', 2, 360): 'under', ('it_IT', 2, 361): 'under'}


def _where(header, verdict):
    if verdict['y'] == header['y'] and verdict['x'] >= header['x'] + header['w']:
        return 'beside'
    if verdict['y'] >= header['y'] + header['h']:
        return 'under'
    return 'neither: %r %r' % (_box(header), _box(verdict))


class TestHandBuiltHeadersWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.runs = {key: run(*key) for key in RUNS}

    def views(self):
        """one view per run, language and verdict"""
        n = 0
        for key, r in self.runs.items():
            self.assertIsInstance(r, list, r)
            self.assertEqual(list(TEXTS), [one['lang'] for one in r])
            for one in r:
                for verdict in VERDICTS:
                    view = one['views'][str(verdict)]
                    self.assertEqual(verdict, view['verdict'])
                    n += 1
                    yield key, one['lang'], verdict, view
        self.assertEqual(len(RUNS) * len(TEXTS) * len(VERDICTS), n)

    def test_the_scenes_ran_at_the_runs_font_scale(self):
        for key, lang, verdict, view in self.views():
            with self.subTest(key=key, lang=lang, verdict=verdict):
                self.assertEqual((SCALE[key[:2]], key[2]), (view['scale'], view['window']))

    def test_the_headers_are_the_catalogue_s(self):
        for key, lang, verdict, view in self.views():
            message, signature, keystore = TEXTS[lang][:3]
            with self.subTest(key=key, lang=lang, verdict=verdict):
                self.assertEqual([message, signature], [g['drawn'] for g in view['dialog']])
                self.assertEqual(['%s #%d' % (keystore, i) for i in range(KEYSTORES)], [g['drawn'] for g in view['page']])
                shown = [o['text'] for o in view['dialog'][1]['others']]
                self.assertEqual([] if verdict == 0 else [TEXTS[lang][2 + verdict]], shown)

    def test_every_header_is_whole_and_inside(self):
        for key, lang, verdict, view in self.views():
            with self.subTest(key=key, lang=lang, verdict=verdict):
                self.assertEqual([[]] * (2 + KEYSTORES), [problems(g) for g in view['dialog'] + view['page']])

    def test_the_hard_cases_are_produced(self):
        r = {one['lang']: one['views'] for one in self.runs[(2.0, 150, 360)]}
        for (lang, name), lines in LINES_AT_X3.items():
            with self.subTest(lang=lang, header=name):
                g = r[lang]['0']['dialog'][0] if name == 'Message' else r[lang]['0']['page'][-1]
                self.assertEqual((lines, lines), (g['free'], g['lines']))
        for (lang, verdict, window), where in VERDICT_AT_X3.items():
            with self.subTest(lang=lang, verdict=verdict, window=window):
                r = {one['lang']: one['views'] for one in self.runs[(2.0, 150, window)]}
                header = r[lang][str(verdict)]['dialog'][1]
                self.assertEqual(where, _where(header, header['others'][0]))

    def test_at_x1_nothing_moves(self):
        r = {one['lang']: one['views'] for one in self.runs[(1.0, 100, 360)]}
        for lang, boxes in AT_X1.items():
            with self.subTest(lang=lang):
                v = r[lang]
                self.assertEqual(boxes, (_box(v['0']['dialog'][0]), _box(v['0']['dialog'][1]), _box(v['0']['page'][0]),
                                         _box(v['1']['dialog'][1]['others'][0]), _box(v['2']['dialog'][1]['others'][0])))
        # every language with a font: one line each, the verdict beside «Signature»
        for lang in FONTED:
            for verdict in VERDICTS:
                with self.subTest(lang=lang, verdict=verdict):
                    v = r[lang][str(verdict)]
                    self.assertEqual([1] * (2 + KEYSTORES), [g['lines'] for g in v['dialog'] + v['page']])
                    if verdict:
                        header = v['dialog'][1]
                        self.assertEqual('beside', _where(header, header['others'][0]))


class TestTheRules(unittest.TestCase):

    def test_problems(self):
        """the rule of `problems` on hand-written measures (no scene)"""
        whole = dict(drawn='Signature', truncated=False, lines=2, free=2, cw=200, ch=120, iw=200, roomW=328, roomH=120,
                     x=16, y=668, w=328, h=120, rowX=16, rowW=328, window=360,
                     others=[dict(x=200, y=793, w=144, h=60, text='Valid!', truncated=False, cw=140, ch=60)])
        self.assertEqual([], problems(whole))
        self.assertEqual(['truncated', 'lines 1 of 2'], problems(dict(whole, truncated=True, lines=1)))
        self.assertEqual(['content 455x60 in 302x60'], problems(dict(whole, cw=455, ch=60, roomW=302, roomH=60)))
        self.assertEqual(['box 16..454 outside 0..360', 'box ends at 454 past its row at 344'],
                         problems(dict(whole, w=438, roomW=438)))
        self.assertEqual(["overlaps 'Valid!'"], problems(dict(whole, others=[dict(whole['others'][0], y=700)])))
        self.assertEqual(["'Valid!' outside the window", "'Valid!' cut: 140x60 in 100x60"],
                         problems(dict(whole, others=[dict(whole['others'][0], x=300, w=100)])))
        # a header narrower than its text: squeezed while a text stands on its line, not beside an icon or over a text
        narrow = dict(whole, w=183, roomW=183, cw=150)
        beside = dict(whole['others'][0], x=204, y=698, w=140)
        self.assertEqual(["squeezed beside 'Valid!': 183 wide, its text 200"], problems(dict(narrow, others=[beside])))
        self.assertEqual([], problems(dict(narrow, others=[dict(x=204, y=698, w=40, h=40, text=None)])))
        self.assertEqual([], problems(dict(narrow, others=[dict(beside, y=793)])))

    def test_where(self):
        header = dict(x=16, y=668, w=190, h=60)
        self.assertEqual('beside', _where(header, dict(x=211, y=668, w=133, h=60)))
        self.assertEqual('under', _where(header, dict(x=51, y=733, w=293, h=60)))
        self.assertTrue(_where(header, dict(x=100, y=668, w=100, h=60)).startswith('neither'))


if __name__ == '__main__':
    unittest.main()
