"""Platurum, batch ui-batch-105a (BR-496): the four labels of the bottom navigation in every language of the app at
360 dp are whole — a label that does not fit at the 12 px of labelMedium gets a smaller size of its own (never below
the floor of 7 px), a label that fits keeps 12 px.

Behaviour (real objects): the REAL controls/M3NavigationBar.qml, 360 dp wide, at 100 % (the phone at 1.0), offscreen Qt
in a subprocess with the app's Material style and Roboto as the application font, as in the other scenes; the model's
four labels set to each language's in turn. Expected values from outside the code under test:
- the labels: a RECORDING of what the app shows — the four strings Wallet / Channels / History / Settings of the
  context WalletMainView looked up through the app's i18n (electrum/i18n.py: the fork's catalog, then Electrum's) in
  the catalogs compiled into the APK build tree at e91ef7cc4 (Electrum's own locale is not in this repository);
- whether a label fits at 12 px: a SECOND implementation, a TextMetrics in the label's font (the application font,
  bold as the bar measures, 12 px, the letter spacing of labelMedium 0.5 — Material 3's type scale) against the
  item's width written by hand: 360 / 4 - 2 * 4 = 82;
- 12 and the floor 7: literals.
TestBelowTheFloor (review F4 of round 1): the same bar with an invented label (in no catalog) too long for the item even
at the floor — it gets 7 px and ends with «…»; the three other labels keep 12.
The fonts are the test image's (Roboto, DejaVu Sans for Armenian, no Tamil, Thai, Arabic or CJK font: those scripts are
measured on Qt's fallback boxes), not the phone's (Noto Sans Armenian and the others): the cell proves the bar's rule
on every label of every language, not the phone's sizes. The phone's sizes for Armenian follow from the board item's
measurement (BR-496) and are in the batch's report.
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

# recorded: electrum.i18n._(<label>, context='WalletMainView') per language, the catalogs of the APK build tree at
# e91ef7cc4 (electrum/locale/locale and electrum/platurum_locale); the order of the bar: Wallet, Channels, History,
# Settings
LABELS = {
    'en_UK': ["Wallet", "Channels", "History", "Settings"],
    'ar_SA': ["المحفظة", "القنوات", "السجل", "إعدادات"],
    'bg_BG': ["Портфейл", "Канали", "История", "Настройки"],
    'cs_CZ': ["Peněženka", "Kanály", "Historie", "Nastavení"],
    'da_DK': ["Tegnebog", "Kanaler", "Historik", "Opsætning"],
    'de_DE': ["Geldbörse", "Kanäle", "Transaktionen", "Einstellungen"],
    'el_GR': ["Πορτοφόλι", "Κανάλια", "Ιστορικό", "Ρυθμίσεις"],
    'eo_UY': ["Monujo", "Kanaloj", "Historio", "Agordoj"],
    'es_ES': ["Cartera", "Canales", "Historial", "Ajustes"],
    'fa_IR': ["کیف پول", "کانال‌ها", "تاریخچه", "تنظیمات"],
    'fr_FR': ["Portefeuille", "Canaux", "Historique", "Paramètres"],
    'hu_HU': ["Pénztárca", "Csatornák", "Előzmények", "Beállítások"],
    'hy_AM': ["Դրամապանակ", "Ալիքներ", "Պատմություն", "Կարգավորումներ"],
    'id_ID': ["Dompet", "Saluran", "Riwayat", "Pengaturan"],
    'it_IT': ["Portafogli", "Canali", "Cronologia", "Impostazioni"],
    'ja_JP': ["ウォレット", "チャネル", "履歴", "設定"],
    'ky_KG': ["Капчык", "Каналдар", "Тарых", "Ырастоолор"],
    'lv_LV': ["Maciņš", "Kanāli", "Vēsture", "Iestatījumi"],
    'nb_NO': ["Lommebok", "Kanaler", "Historie", "Innstillinger"],
    'nl_NL': ["Portemonnee", "Kanalen", "Geschiedenis", "Instellingen"],
    'pl_PL': ["Portfel", "Kanały", "Historia", "Ustawienia"],
    'pt_BR': ["Carteira", "Canais", "Histórico", "Configurações"],
    'pt_PT': ["Carteira", "Canais", "Histórico", "Definições"],
    'ro_RO': ["Portofel", "Canale", "Istoric", "Setări"],
    'ru_RU': ["Кошелёк", "Каналы", "История", "Настройки"],
    'sk_SK': ["Peňaženka", "Kanály", "História", "Nastavenia"],
    'sl_SI': ["Denarnica", "Kanali", "Zgodovina", "Nastavitve"],
    'sv_SE': ["Plånbok", "Kanaler", "Historik", "Inställningar"],
    'ta_IN': ["வாலட்", "சேனல்கள்", "வரலாறு", "அமைப்புகள்"],
    'th_TH': ["กระเป๋าเงิน", "ช่องทาง", "ประวัติ", "การตั้งค่า"],
    'tr_TR': ["Cüzdan", "Kanallar", "Geçmiş", "Ayarlar"],
    'uk_UA': ["Гаманець", "Канали", "Історія", "Налаштування"],
    'vi_VN': ["Ví", "Kênh", "Lịch sử", "Cài đặt"],
    'zh_CN': ["钱包", "闪电网络通道", "历史", "设置"],
    'zh_TW': ["錢包", "通道", "歷史", "設定"],
}
FULL = 12         # px: labelMedium at 100 %
FLOOR = 7         # px: the bar's floor (BR-496)
ROOM = 82         # px: 360 / 4 - 2 * 4

_DRIVER = r'''
import json, os, sys, time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, QMetaObject, Qt, Q_RETURN_ARG, Q_ARG
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

m3dir, labels = sys.argv[1], json.loads(sys.argv[2])


class Dummy(QObject):
    pass


class Config(QObject):
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, constant=True)
    def m3TextScale(self): return 100


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
engine = QQmlEngine()
config = Config()
engine.rootContext().setContextProperty('Config', config)
qml = ('import QtQuick\nimport "%s"\nimport "%s"\n' % (QUrl.fromLocalFile(m3dir).toString(),
                                                        QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + r"""
Item {
    width: 360
    height: 200
    property QtObject m3: M3Theme {}
    property var labels: []
    M3NavigationBar { id: bar; width: 360; model: labels.map(function(t) { return { iconName: '', text: t } }) }
    // the second implementation: the label's text in the application font, bold, 12 px, letter spacing 0.5
    TextMetrics { id: tm; font.bold: true; font.pixelSize: 12; font.letterSpacing: 0.5 }
    function _all(item, acc) {
        if (item.objectName === 'navigationLabel')
            acc.push(item)
        for (var i = 0; i < item.children.length; i++)
            _all(item.children[i], acc)
        return acc
    }
    function measure() {
        return JSON.stringify(_all(bar, []).map(function(x) {
            tm.text = x.text
            return { text: '' + x.text, size: x.font.pixelSize, truncated: x.truncated, at12: tm.advanceWidth }
        }))
    }
}
""")
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)


def spin(ms):
    t0 = time.monotonic()
    while (time.monotonic() - t0) * 1000 < ms:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


out = {}
for lang, texts in labels.items():
    w.setProperty('labels', texts)
    spin(30)
    out[lang] = json.loads(QMetaObject.invokeMethod(w, 'measure', Qt.ConnectionType.DirectConnection,
                                                    Q_RETURN_ARG('QVariant')))
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


def run(labels):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _DRIVER, M3, json.dumps(labels)], capture_output=True, text=True,
                          env=env, timeout=300, cwd=ROOT)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %r' % (out['error'],))
    return out


class TestEveryLanguageWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = run(LABELS)
        shrunk = {lang: [(x['text'], x['size']) for x in rows if x['size'] != FULL] for lang, rows in cls.out.items()}
        print('NAV-LABELS shrunk:', json.dumps({k: v for k, v in shrunk.items() if v}, ensure_ascii=False))

    def test_every_language_and_label_measured(self):
        self.assertEqual(sorted(LABELS), sorted(self.out))
        self.assertEqual({k: v for k, v in LABELS.items()}, {k: [x['text'] for x in v] for k, v in self.out.items()})

    def test_no_label_ends_with_dots(self):
        cut = [(lang, x['text'], x['size']) for lang, rows in self.out.items() for x in rows if x['truncated']]
        self.assertEqual([], cut)

    def test_a_label_that_fits_keeps_12(self):
        changed = [(lang, x['text'], x['size']) for lang, rows in self.out.items() for x in rows
                   if x['at12'] <= ROOM and x['size'] != FULL]
        self.assertEqual([], changed)

    def test_a_label_that_does_not_fit_is_smaller_never_below_the_floor(self):
        rows = [(lang, x['text'], x['size']) for lang, rs in self.out.items() for x in rs if x['at12'] > ROOM]
        self.assertEqual([], [r for r in rows if not FLOOR <= r[2] < FULL], rows)

    def test_the_armenian_words_of_the_board_item_need_it(self):
        # the state the rule is for, produced: BR-496's three Armenian words are wider than the item at 12 px here too
        wide = [x['text'] for x in self.out['hy_AM'] if x['at12'] > ROOM]
        self.assertEqual(['Դրամապանակ', 'Պատմություն', 'Կարգավորումներ'], wide)


# invented, in no catalog: a label too long for the item even at the floor
TOO_LONG = 'Abcdefghijklmnopqrstuvwxyzabcdefghijklmnop'


class TestBelowTheFloor(unittest.TestCase):

    def test_a_label_too_long_even_at_the_floor_is_7_and_ends_with_dots(self):
        rows = run({'invented': ['Wallet', 'Channels', 'History', TOO_LONG]})['invented']
        # the state produced: at the floor its letters (the 12 px width less the letter spacing, scaled to 7 px) and
        # its letter spacing are still wider than the item
        at_floor = (rows[3]['at12'] - 0.5 * len(TOO_LONG)) * FLOOR / FULL + 0.5 * len(TOO_LONG)
        self.assertEqual(True, at_floor > ROOM, rows)
        self.assertEqual([['Wallet', FULL, False], ['Channels', FULL, False], ['History', FULL, False],
                          [TOO_LONG, FLOOR, True]],
                         [[x['text'], x['size'], x['truncated']] for x in rows])


if __name__ == '__main__':
    unittest.main()
