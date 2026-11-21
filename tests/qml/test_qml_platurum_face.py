"""Linters for the Platurum face of the mobile app (track app-face). Every cell here reads product sources as text
(QML, Python, the buildozer spec, the vector drawables, the brand SVGs); none measures behaviour. Comments are
skipped. Expected values are literals of plan v2 of track app-face.

- L1: no Material 3 file writes or offers the interface style (the classic GUI is gone from the mobile app).
- L2: the spec does not package the classic QML, and no packaged Material 3 / Python file refers to it.
- L3: the "Electrum" strings left in Material 3 QML are exactly the kept ones (protocol, seed type, upstream credit,
  2FA data), keyed on (file, string); no Material 3 image is an Electrum logo file.
- L4: the launcher and notification vector drawables carry the brand SVGs' path data and fills unchanged.
- L5: the "Details" button of M3Banner uses the content colour of the amber container.
- L7: every literal image path of the Material 3 QML resolves to an existing file.
- L9: the notification icons that qeapp.py names exist in what the APK gets.
"""
import os
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPEC = os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec')
M3_DIRS = ('electrum/gui/qml/components_m3', 'electrum/plugins/trustedcoin/qml_m3', 'electrum/plugins/psbt_nostr/qml_m3')
ANDROID_NS = '{http://schemas.android.com/apk/res/android}'


def _strip_comment(line, marker):
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == '\\':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in '\'"':
            quote = ch
        elif line.startswith(marker, i):
            return line[:i]
        i += 1
    return line


def code_lines(path, marker):
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            code = _strip_comment(line.rstrip('\n'), marker)
            if code.strip():
                yield n, code


def files(dirs, ext):
    for d in dirs:
        for root, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for f in sorted(names):
                if f.endswith(ext):
                    yield os.path.join(root, f)


def rel(path):
    return os.path.relpath(path, ROOT)


def spec_list(key):
    with open(SPEC, encoding='utf-8') as f:
        lines = f.read().splitlines()
    start = next(i for i, x in enumerate(lines) if x.startswith(key + ' ='))
    items = [lines[start].split('=', 1)[1]]
    for x in lines[start + 1:]:
        if x and not x[0].isspace():
            break
        items.append(x)
    return [i.strip().rstrip(',').strip() for i in items if i.strip() and not i.strip().startswith('#')]


def spec_value(key):
    with open(SPEC, encoding='utf-8') as f:
        for line in f:
            if line.startswith(key + ' ='):
                return line.split('=', 1)[1].strip()
    return None


class TestNoStyleSwitch(unittest.TestCase):
    """L1 (linter)."""

    def test_no_material3_writer_of_the_interface_style(self):
        hits = []
        for path in files(M3_DIRS, '.qml'):
            for n, code in code_lines(path, '//'):
                if 'uiStyle' in code or 'showRestartDialog' in code or 'Classic interface' in code:
                    hits.append((rel(path), n, code.strip()))
        self.assertEqual(hits, [])


class TestClassicNotPackaged(unittest.TestCase):
    """L2 (linter)."""

    def test_spec_excludes_the_classic_qml(self):
        excluded = spec_list('source.exclude_dirs')
        for d in ('electrum/gui/qml/components', 'electrum/plugins/trustedcoin/qml', 'electrum/plugins/psbt_nostr/qml'):
            with self.subTest(dir=d):
                self.assertIn(d, excluded)
        for d in M3_DIRS:  # and Material 3 stays packaged
            with self.subTest(dir=d):
                self.assertNotIn(d, excluded)

    def test_no_packaged_file_refers_to_the_classic_qml(self):
        pattern = re.compile(r'(?<![\w])components/')
        hits = []
        py = [os.path.join(ROOT, 'electrum', 'gui', 'qml', f) for f in os.listdir(os.path.join(ROOT, 'electrum', 'gui', 'qml'))
              if f.endswith('.py')]
        py += [os.path.join(ROOT, 'electrum', 'plugins', p, 'qml.py') for p in ('trustedcoin', 'psbt_nostr')]
        for path, marker in [(p, '//') for p in files(M3_DIRS, '.qml')] + [(p, '#') for p in py]:
            for n, code in code_lines(path, marker):
                if pattern.search(code):
                    hits.append((rel(path), n, code.strip()))
        self.assertGreater(len(py), 20)
        self.assertEqual(hits, [])


KEPT_ELECTRUM_STRINGS = {
    ('electrum/gui/qml/components_m3/BalanceDetailsPage.qml',
     'Your wallet is not connected to an Electrum server. The displayed balance may be outdated.'),
    ('electrum/gui/qml/components_m3/SweepDialog.qml', 'WIF keys are typed in Electrum, based on script type.'),
    ('electrum/gui/qml/components_m3/wizard/WCHaveSeed.qml', 'Electrum seeds are the default seed type.'),
    ('electrum/gui/qml/components_m3/wizard/WCHaveSeed.qml',
     'If you are restoring from a seed previously created by Electrum, choose this option'),
    ('electrum/gui/qml/components_m3/wizard/WCHaveSeed.qml', 'Electrum'),
    ('electrum/gui/qml/components_m3/wizard/WCHaveSeed.qml',
     'Not an Electrum seed. If it comes from another wallet, choose BIP39.'),
    ('electrum/gui/qml/components_m3/ChannelOpenProgressDialog.qml',
     'It may be imported in another Electrum wallet with the same seed.'),
    ('electrum/gui/qml/components_m3/OpenChannelDialog.qml',
     'Your channels cannot be recovered from seed, because they were created with an old version of Electrum.'),
    ('electrum/gui/qml/components_m3/OpenChannelDialog.qml',
     'If you want to have recoverable channels, you must create a new wallet with an Electrum seed'),
    ('electrum/plugins/trustedcoin/qml_m3/ShowConfirmOTP.qml', 'otpauth://totp/Electrum 2FA '),
    # the upstream credit of the About page (plan v1 D10)
    ('electrum/gui/qml/components_m3/AboutPage.qml', 'Copyright (c) 2011-2024 The Electrum developers\\n'),
    ('electrum/gui/qml/components_m3/AboutPage.qml', 'Based on Electrum'),
    ('electrum/gui/qml/components_m3/AboutPage.qml', 'Electrum'),
    ('electrum/gui/qml/components_m3/AboutPage.qml', 'Electrum developers'),
}

STRING = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")


class TestElectrumNameAndLogo(unittest.TestCase):
    """L3 (linter)."""

    def test_electrum_strings_are_the_kept_ones(self):
        found = set()
        for path in files(M3_DIRS, '.qml'):
            for _n, code in code_lines(path, '//'):
                if 'Electrum' not in code or code.strip().startswith('import '):
                    continue
                for m in STRING.finditer(code):
                    literal = m.group(1) if m.group(1) is not None else m.group(2)
                    if 'Electrum' in literal:
                        found.add((rel(path), literal))
        self.assertEqual(found, KEPT_ELECTRUM_STRINGS)

    def test_no_electrum_logo_image(self):
        hits = []
        for path in files(M3_DIRS, '.qml'):
            for n, code in code_lines(path, '//'):
                if re.search(r'icons/[Ee]lectrum\w*\.(png|svg|jpg)', code):
                    hits.append((rel(path), n))
        self.assertEqual(hits, [])


def svg_shapes(path):
    root = ET.parse(path).getroot()
    out = []
    for el in root.iter():
        tag = el.tag.split('}')[-1]
        if tag in ('path', 'rect'):
            out.append((tag, el.get('fill').upper(), el.get('d'), el.get('width'), el.get('height')))
    return root.get('viewBox'), out


def vector_paths(path):
    root = ET.parse(path).getroot()
    viewport = (root.get(ANDROID_NS + 'viewportWidth'), root.get(ANDROID_NS + 'viewportHeight'))
    size = (root.get(ANDROID_NS + 'width'), root.get(ANDROID_NS + 'height'))
    paths = [(p.get(ANDROID_NS + 'fillColor'), p.get(ANDROID_NS + 'pathData')) for p in root.iter('path')]
    return viewport, size, paths


class TestVectorFidelity(unittest.TestCase):
    """L4 (linter): the vector drawables against the brand SVGs (contrib/platurum/brand/)."""

    RES = os.path.join(ROOT, 'contrib', 'android', 'res_platurum', 'drawable')
    BRAND = os.path.join(ROOT, 'contrib', 'platurum', 'brand')

    def _check(self, xml, svg, size_dp, n_paths):
        viewbox, shapes = svg_shapes(os.path.join(self.BRAND, svg))
        viewport, size, paths = vector_paths(os.path.join(self.RES, xml))
        self.assertEqual(viewport, tuple(viewbox.split()[2:]))
        self.assertEqual(size, (f'{size_dp}dp', f'{size_dp}dp'))
        self.assertEqual(len(paths), n_paths)
        self.assertEqual(paths, [(fill, d) for _tag, fill, d, _w, _h in shapes])

    def test_foreground(self):
        self._check('platurum_icon_foreground.xml', 'foreground.svg', 108, 3)
        _vp, _size, paths = vector_paths(os.path.join(self.RES, 'platurum_icon_foreground.xml'))
        self.assertEqual([f for f, _d in paths], ['#FFFFFF', '#FFFFFF', '#F2A21B'])

    def test_monochrome(self):
        self._check('platurum_icon_monochrome.xml', 'monochrome.svg', 108, 3)

    def test_notification_icon(self):
        self._check('platurum_notification_icon.xml', 'mark-small-white.svg', 24, 3)
        _vp, _size, paths = vector_paths(os.path.join(self.RES, 'platurum_notification_icon.xml'))
        self.assertEqual([f for f, _d in paths], ['#FFFFFF'] * 3)

    def test_background(self):
        viewbox, shapes = svg_shapes(os.path.join(self.BRAND, 'background.svg'))
        self.assertEqual((viewbox, shapes), ('0 0 108 108', [('rect', '#36618E', None, '108', '108')]))
        viewport, size, paths = vector_paths(os.path.join(self.RES, 'platurum_icon_background.xml'))
        self.assertEqual((viewport, size), (('108', '108'), ('108dp', '108dp')))
        self.assertEqual(paths, [('#36618E', 'M0,0h108v108h-108z')])

    def test_spec_uses_the_vectors_and_no_electrum_icon(self):
        self.assertEqual(spec_value('android.add_resources'), 'contrib/android/res_platurum/drawable:drawable')
        self.assertEqual(spec_value('icon.filename'), '%(source.dir)s/electrum/gui/icons/platurum_icon_legacy.png')
        self.assertEqual(spec_value('presplash.filename'), '%(source.dir)s/electrum/gui/icons/platurum_presplash.png')
        self.assertIsNone(spec_value('icon.adaptive_foreground.filename'))
        self.assertIsNone(spec_value('icon.adaptive_background.filename'))
        self.assertEqual(spec_value('title'), 'Platurum')


class TestBannerDetailsContrast(unittest.TestCase):
    """L5 (linter)."""

    def test_details_button_uses_the_container_content_colour(self):
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3', 'controls', 'M3Banner.qml')
        code = [c.strip() for _n, c in code_lines(path, '//')]
        i = code.index("text: qsTr('Details')")
        button = code[code[:i].index('M3Button {'):i]
        self.assertIn('contentColor: m3.tertiaryContainerOn', button)
        self.assertNotIn('contentColor: m3.tertiary', button)


class TestImagePathsResolve(unittest.TestCase):
    """L7 (linter): literal image paths of Material 3 QML, relative to their file.

    The icons of the interface are asked by name (BR-82; their names are checked by test_qml_icons.py), so the only
    image paths left in the Material 3 QML are the brand pictures, shown from their vector masters, and the
    TrustedCoin logo of its wizard.
    """

    # (file, literal): the lockup on "About" and on the terms screen in both themes, the mark in the centre of a QR
    # code, the TrustedCoin logo; the three strands of the knot of the waiting indicator in its two drawings (BR-89)
    IMAGE_PATHS = {
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_a.svg'),
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_b.svg'),
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_c.svg'),
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_small_a.svg'),
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_small_b.svg'),
        ('electrum/gui/qml/components_m3/controls/M3BusyIndicator.qml', '../../../icons/platurum_knot_small_c.svg'),
        ('electrum/gui/qml/components_m3/AboutPage.qml', '../../icons/platurum_lockup_dark.svg'),
        ('electrum/gui/qml/components_m3/AboutPage.qml', '../../icons/platurum_lockup_light.svg'),
        ('electrum/gui/qml/components_m3/wizard/WCTermsOfUseRequest.qml', '../../../icons/platurum_lockup_dark.svg'),
        ('electrum/gui/qml/components_m3/wizard/WCTermsOfUseRequest.qml', '../../../icons/platurum_lockup_light.svg'),
        ('electrum/gui/qml/components_m3/controls/M3QRImage.qml', '../../../icons/platurum_qr_mark.svg'),
        ('electrum/plugins/trustedcoin/qml_m3/Disclaimer.qml', '../trustedcoin-wizard.png'),
    }

    def test_every_literal_image_path_exists(self):
        literal = re.compile(r"""(?:Qt\.resolvedUrl\(\s*|source:\s*)['"]([^'"]+\.(?:png|svg|jpg))['"]""")
        any_image = re.compile(r"""['"]([^'"+]*\w\.(?:png|svg|jpg))['"]""")  # a whole file name, not a '.png' tail of a concatenation
        found, missing = set(), []
        for path in files(M3_DIRS, '.qml'):
            base = os.path.dirname(path)
            for n, code in code_lines(path, '//'):
                names = set(literal.findall(code)) | set(any_image.findall(code))
                for name in names:
                    if os.path.basename(name).startswith('.'):
                        continue  # '.base.svg': the tail of a concatenation too (controls/M3Icon.qml)
                    found.add((rel(path), name))
                    if not os.path.isfile(os.path.normpath(os.path.join(base, name))):
                        missing.append((rel(path), n, name))
        self.assertEqual(found, self.IMAGE_PATHS)
        self.assertEqual(missing, [])


class TestNotificationIconsExist(unittest.TestCase):
    """L9 (linter): the notification icons named by the QML GUI's Python exist in what the APK gets. The small icon
    is looked up at run time by its resource name (Resources.getIdentifier): a name with no drawable falls back to
    the app icon silently, and no wallet-less test ever shows a notification."""

    def test_drawables_and_icon_files_named_by_qeapp_exist(self):
        path = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'qeapp.py')
        code = '\n'.join(c for _n, c in code_lines(path, '#'))
        drawables = re.findall(r"getIdentifier\('(\w+)', 'drawable'", code)
        self.assertEqual(drawables, ['platurum_notification_icon'])
        self.assertEqual(spec_value('android.add_resources'), 'contrib/android/res_platurum/drawable:drawable')
        for name in drawables:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, 'contrib', 'android', 'res_platurum', 'drawable', name + '.xml')),
                            name)
        icons = re.findall(r'"icons", "([\w.-]+)"', code)
        self.assertEqual(icons, ['platurum_notification_large.png'])
        for name in icons:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, 'electrum', 'gui', 'icons', name)), name)


if __name__ == '__main__':
    unittest.main()
