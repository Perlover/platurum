"""The amber ('Lightning', tertiary) roles of the Material 3 theme come from the Platurum logo amber (BR-11).

The real components_m3/M3Theme.qml is instantiated in a subprocess (QGuiApplication, offscreen platform; a dummy
type is registered under org.electrum 1.0, which M3Theme.qml imports; Config is a context property with the
m3Theme value 'light' or 'dark'; AppController is left undefined, as M3Theme.qml allows). The subprocess prints the
colour roles; the cells compare them with literals of plan v2 of track app-face (D8: the logo amber #F2A21B is the
light container, the logo amber on dark #FFB938 the dark content colour, the other roles CIELAB tones of the logo
hue) and compute the WCAG contrast with this file's own formula: every text pair of the amber roles that the
Material 3 screens use keeps at least 4.5:1 on every surface role. The grid is printed (run with -s to see it).
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

AMBER_ROLES = ('tertiary', 'tertiaryOn', 'tertiaryContainer', 'tertiaryContainerOn')
SURFACE_ROLES = ('surface', 'surfaceContainerLowest', 'surfaceContainerLow', 'surfaceContainer',
                 'surfaceContainerHigh', 'surfaceContainerHighest', 'surfaceDim', 'surfaceBright', 'surfaceVariant')

# markAmber: the amber of the mark itself, as the logo has it. iconAmber (BR-92, the owner's choice by the comparison
# sheet, "вариант 1"): the amber part of the icons, on the light theme the darker #C97B00, on the dark theme unchanged.
MARK_ROLES = ('markAmber', 'iconAmber')
EXPECTED = {
    'light': {'tertiary': '#835400', 'tertiaryOn': '#FFFFFF', 'tertiaryContainer': '#F2A21B',
              'tertiaryContainerOn': '#271900', 'primary': '#36618E', 'markAmber': '#F2A21B', 'iconAmber': '#C97B00'},
    'dark': {'tertiary': '#FFB938', 'tertiaryOn': '#452B00', 'tertiaryContainer': '#643F00',
             'tertiaryContainerOn': '#FFDDB7', 'primary': '#A0CAFD', 'markAmber': '#FFB938', 'iconAmber': '#FFB938'},
}

_SCRIPT = r'''
import json, sys
from PyQt6.QtCore import QObject, QUrl, pyqtProperty
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):
    pass

class Config(QObject):
    def __init__(self, theme):
        super().__init__()
        self._theme = theme
    @pyqtProperty(str, constant=True)
    def m3Theme(self):
        return self._theme

app = QGuiApplication(sys.argv[:1])
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
roles = json.loads(sys.argv[2])
out = {}
for mode in ('light', 'dark'):
    engine = QQmlEngine()
    config = Config(mode)
    engine.rootContext().setContextProperty('Config', config)
    c = QQmlComponent(engine, QUrl.fromLocalFile(sys.argv[1]))
    obj = c.create()
    if obj is None:
        print('ERROR ' + c.errorString())
        sys.exit(2)
    out[mode] = {r: obj.property(r).name().upper() for r in roles}
    out[mode]['dark'] = obj.property('dark')
    obj.deleteLater()
print('JSON ' + json.dumps(out))
'''


def _luminance(hexcolor):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(int(hexcolor[i:i + 2], 16)) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def theme_roles():
    roles = list(AMBER_ROLES) + list(SURFACE_ROLES) + ['primary'] + list(MARK_ROLES)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    proc = subprocess.run(
        [sys.executable, '-c', _SCRIPT, os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'M3Theme.qml'),
         json.dumps(roles)],
        capture_output=True, text=True, env=env, timeout=120)
    lines = [x for x in proc.stdout.splitlines() if x.startswith(('JSON ', 'ERROR '))]
    if proc.returncode != 0 or not lines or not lines[-1].startswith('JSON '):
        raise AssertionError(f'M3Theme.qml did not load (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-2000:]}')
    return json.loads(lines[-1][5:])


class TestM3ThemeAmber(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.roles = theme_roles()

    def test_the_theme_follows_the_mode(self):
        self.assertIs(self.roles['light']['dark'], False)
        self.assertIs(self.roles['dark']['dark'], True)

    def test_amber_roles_and_unchanged_blue(self):
        for mode in ('light', 'dark'):
            for role, value in EXPECTED[mode].items():
                with self.subTest(mode=mode, role=role):
                    self.assertEqual(self.roles[mode][role], value)

    def test_text_on_the_amber_container(self):
        for mode in ('light', 'dark'):
            r = self.roles[mode]
            with self.subTest(mode=mode):
                self.assertGreaterEqual(contrast(r['tertiaryContainerOn'], r['tertiaryContainer']), 4.5)
                self.assertGreaterEqual(contrast(r['tertiaryOn'], r['tertiary']), 4.5)

    def test_amber_text_on_every_surface_role(self):
        print()
        # tertiary on tertiaryContainer is NOT a text pair: in the light theme it stays below 4.5:1, so it must not
        # carry text. Its only user was the "Details" button of M3Banner, moved to tertiaryContainerOn (linter L5
        # of test_qml_platurum_face.py). The expected values are those of contrib/platurum/amber_roles.py.
        expected_not_a_text_pair = {'light': '3.08', 'dark': '5.44'}
        for mode in ('light', 'dark'):
            r = self.roles[mode]
            print(f'{mode}: tertiaryContainerOn/tertiaryContainer '
                  f'{contrast(r["tertiaryContainerOn"], r["tertiaryContainer"]):.2f}, '
                  f'tertiary/tertiaryContainer {contrast(r["tertiary"], r["tertiaryContainer"]):.2f}, '
                  f'tertiaryOn/tertiary {contrast(r["tertiaryOn"], r["tertiary"]):.2f}')
            with self.subTest(mode=mode, pair='tertiary/tertiaryContainer'):
                self.assertEqual(f'{contrast(r["tertiary"], r["tertiaryContainer"]):.2f}',
                                 expected_not_a_text_pair[mode])
            for fg in ('tertiary', 'tertiaryContainerOn'):
                grid = {s: contrast(r[fg], r[s]) for s in SURFACE_ROLES}
                print(f'{mode}: {fg} on ' + ', '.join(f'{s} {v:.2f}' for s, v in grid.items()))
                for s, v in grid.items():
                    with self.subTest(mode=mode, fg=fg, surface=s):
                        self.assertGreaterEqual(v, 4.5)


if __name__ == '__main__':
    unittest.main()
