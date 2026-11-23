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
- L10 (track launch-motion, plan v1 + edits E2, E3, E5 of its check): the animated launch mark
  (platurum_launch_mark_anim.xml) at rest is the foreground verbatim; its bands cover their strands and run inside
  them; its keyframes, read by an evaluator of this file, put the band where the brief's figure puts it at every
  keyframe and between; it is what contrib/platurum/make_icons.py makes; LaunchMotion.java touches Qt's splash view
  only as plan v1 D7 allows, and its guard of the system's animations, its start, its detach listener and its failure
  path have the shape plan v1 D6/D7 and finding 2 of the track's review ask (read as text: the Java is not run here);
  the spec keeps p4a's launcher activity.
- L11 (track exit-motion, plan v3 + edit E15; track close-exit, edit E19; track exit-anim, plan v2 D1/D2 + edits
  E4, E5, E13): ExitMotion.java sets the launch's band in motion on the window on close only at the plan's trigger
  (the still mark of @drawable/splash when the system's animations are off, after the end, or on a failure), stops
  it without a latch when the activity stops, when Qt draws again and at the end, and has no frame loop, surface or
  thread of its own.
- L12 (track exit-motion, plan v2 D5' kept by v3): StartHandOver.java always removes the system's splash, starts the
  band at most once and never after Qt took its splash away; LaunchMotion waits for it only on Android 12+ and names
  it only where it makes one (review F1: its interface is of Android 12).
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
    ('electrum/gui/qml/components_m3/AboutPage.qml', 'Electrum %1'),  # with Electrum's version (BR-136)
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


AAPT_NS = '{http://schemas.android.com/aapt}'
LAUNCH_ANIM = os.path.join(ROOT, 'contrib', 'android', 'res_platurum', 'drawable', 'platurum_launch_mark_anim.xml')
FOREGROUND_SVG = os.path.join(ROOT, 'contrib', 'platurum', 'brand', 'foreground.svg')
LAUNCH_MOTION_JAVA = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'java_classes', 'org', 'electrum', 'launch',
                                  'LaunchMotion.java')
EXIT_MOTION_JAVA = os.path.join(os.path.dirname(LAUNCH_MOTION_JAVA), 'ExitMotion.java')
START_HAND_OVER_JAVA = os.path.join(os.path.dirname(LAUNCH_MOTION_JAVA), 'StartHandOver.java')
# the brief of track launch-motion: one lap in 2 s, the band a fifth of the lap (the in-app indicator's figure);
# plan v1 D5: the amber strand becomes the band in 500 ms; the band runs a -> b -> c
LAP_MS, SPAN, INTRO_MS = 2000, 0.2, 500
AMBER, WHITE = '#F2A21B', '#FFFFFFFF'


def outline_points(d, steps=24):
    """The points of an outline of the brand's form (M x,y then absolute cubic segments C, then Z), `steps` per
    segment: this file's own reading of the path, not the generator's."""
    head, *segments = d.strip()[1:].rstrip('Z').split('C')
    cur = tuple(float(v) for v in head.split(','))
    out = []
    for segment in segments:
        c1, c2, end = (tuple(float(v) for v in p.split(',')) for p in segment.split())
        for i in range(steps):
            t = i / steps
            w = ((1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3)
            out.append(tuple(w[0] * cur[j] + w[1] * c1[j] + w[2] * c2[j] + w[3] * end[j] for j in (0, 1)))
        cur = end
    return out


def polyline_points(d):
    """The points of a path 'M x,y L x,y ...'."""
    return [tuple(float(v) for v in p.split(',')) for p in re.findall(r'[-0-9.]+,[-0-9.]+', d)]


def inside(poly, x, y):
    odd = False
    for i, (x1, y1) in enumerate(poly):
        x2, y2 = poly[i - 1]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            odd = not odd
    return odd


def distance_to_polyline(points, x, y):
    best = float('inf')
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        best = min(best, ((x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2) ** 0.5)
    return best


def launch_anim():
    """(the <vector> element, {target name: its animators}) of the animated launch mark; an animator is a dict of
    property, duration, startOffset, repeatCount, and its keyframes [(fraction, value)] or valueFrom/valueTo."""
    root = ET.parse(LAUNCH_ANIM).getroot()
    vector = next(a for a in root.findall(AAPT_NS + 'attr') if a.get('name') == 'android:drawable').find('vector')
    targets = {}
    for target in root.findall('target'):
        anims = []
        for el in target.iter('objectAnimator'):
            holder = el.find('propertyValuesHolder')
            anims.append({
                'property': holder.get(ANDROID_NS + 'propertyName') if holder is not None
                else el.get(ANDROID_NS + 'propertyName'),
                'duration': int(el.get(ANDROID_NS + 'duration')),
                'offset': int(el.get(ANDROID_NS + 'startOffset', '0')),
                'repeat': int(el.get(ANDROID_NS + 'repeatCount', '0')),
                'interpolator': el.get(ANDROID_NS + 'interpolator'),
                'keyframes': [(float(k.get(ANDROID_NS + 'fraction')), float(k.get(ANDROID_NS + 'value')))
                              for k in holder.findall('keyframe')] if holder is not None else None,
                'from': el.get(ANDROID_NS + 'valueFrom'), 'to': el.get(ANDROID_NS + 'valueTo')})
        targets[target.get(ANDROID_NS + 'name')] = anims
    return vector, targets


def band_paths(vector):
    """{strand: (clip-path data, band <path> element)} of the three groups of the vector."""
    out = {}
    for group, strand in zip(vector.findall('group'), 'abc'):
        out[strand] = (group.find('clip-path').get(ANDROID_NS + 'pathData'), group.find('path'))
    return out


def value_at(anims, prop, t):
    """The value of `prop` at `t` ms after the start, as Android plays the animators of one target: each from its
    startOffset for its duration, repeated forever when repeatCount is -1, linear between keyframes (with a linear
    interpolator); before an animator starts the value set by the one before it stays."""
    value = None
    for a in sorted((a for a in anims if a['property'] == prop), key=lambda a: a['offset']):
        if t < a['offset']:
            break
        local = t - a['offset']
        if a['repeat'] == -1:
            f = (local % a['duration']) / a['duration']
        else:
            f = min(local / a['duration'], 1.0)
        frames = a['keyframes']
        for (f0, v0), (f1, v1) in zip(frames, frames[1:]):
            if f0 <= f <= f1:
                value = v0 if f1 == f0 else v0 + (v1 - v0) * (f - f0) / (f1 - f0)
                break
    return value


def band_at(t):
    """(tail, head) of the band in laps at `t` ms: the brief's figure. In the intro the band is all of strand c,
    [2/3, 1], and its head runs on at the speed of the loop while its tail reaches head - SPAN at INTRO_MS; then it
    runs one lap per LAP_MS."""
    if t <= INTRO_MS:
        head = 1 + t / LAP_MS
        end_head = 1 + INTRO_MS / LAP_MS
        return 2 / 3 + (end_head - SPAN - 2 / 3) * t / INTRO_MS, head
    head = 1 + t / LAP_MS
    return head - SPAN, head


def expected_trims(tail, head, third):
    """(start, end) on the path of one third for the band (tail, head), or None when the band is not on it."""
    lo, hi = third / 3, (third + 1) / 3
    for shift in range(-3, 4):
        a, b = max(tail + shift, lo), min(head + shift, hi)
        if a < b - 1e-9:
            return 3 * (a - lo), 3 * (b - lo)
    return None


class TestLaunchMarkAnim(unittest.TestCase):
    """L10 (linter): the animated launch mark, read as committed (plan v1 of track launch-motion, D5)."""

    def test_at_rest_it_is_the_foreground(self):
        # acceptance 2/3: the resting picture (an animation that never starts) is today's still mark
        viewbox, shapes = svg_shapes(FOREGROUND_SVG)
        vector, _targets = launch_anim()
        self.assertEqual((vector.get(ANDROID_NS + 'viewportWidth'), vector.get(ANDROID_NS + 'viewportHeight')),
                         ('108', '108'))
        self.assertEqual((vector.get(ANDROID_NS + 'width'), vector.get(ANDROID_NS + 'height')), ('108dp', '108dp'))
        strands = [(p.get(ANDROID_NS + 'name'), p.get(ANDROID_NS + 'fillColor'), p.get(ANDROID_NS + 'pathData'))
                   for p in vector.findall('path')]
        self.assertEqual(strands, [(f'strand_{s}', fill, d) for s, (_tag, fill, d, _w, _h) in zip('abc', shapes)])
        self.assertEqual([fill for _n, fill, _d in strands], ['#FFFFFF', '#FFFFFF', AMBER])
        bands = band_paths(vector)
        self.assertEqual(sorted(bands), ['a', 'b', 'c'])
        for s, (_tag, _fill, d, _w, _h) in zip('abc', shapes):
            clip, band = bands[s]
            self.assertEqual(clip, d)                       # the band is clipped by its own strand's outline
            self.assertEqual(band.get(ANDROID_NS + 'name'), f'band_{s}')
            self.assertEqual(band.get(ANDROID_NS + 'strokeColor'), AMBER)
            self.assertEqual((band.get(ANDROID_NS + 'trimPathStart'), band.get(ANDROID_NS + 'trimPathEnd')),
                             ('0', '0'))                    # nothing of the band at rest
            self.assertIsNone(band.get(ANDROID_NS + 'fillColor'))
        self.assertEqual(len(vector.findall('group')), 3)
        self.assertEqual(len(list(vector.iter('path'))), 6)

    def test_bands_cover_their_strands(self):
        # edit E3: every point of strand k's outline lies within half the stroke, less a margin, of band k's line,
        # so strand c turning white under the full band at t = 0 shows no white rim. The stroke width is the
        # ribbon of knot.svg (32) + 2, in units of the 240 field, times 0.299457 (foreground width / knot width,
        # 59.890625 / 200.0): 34 * 0.299457 = 10.1815
        _viewbox, shapes = svg_shapes(FOREGROUND_SVG)
        bands = band_paths(launch_anim()[0])
        for s, (_tag, _fill, d, _w, _h) in zip('abc', shapes):
            band = bands[s][1]
            self.assertEqual(band.get(ANDROID_NS + 'strokeWidth'), '10.1815')
            line = polyline_points(band.get(ANDROID_NS + 'pathData'))
            worst = max(distance_to_polyline(line, x, y) for x, y in outline_points(d))
            self.assertLess(worst, 10.1815 / 2 - 0.1, f'strand {s}: an outline point {worst:.3f} from the band')

    def test_bands_run_inside_their_strands(self):
        _viewbox, shapes = svg_shapes(FOREGROUND_SVG)
        bands = band_paths(launch_anim()[0])
        for s, (_tag, _fill, d, _w, _h) in zip('abc', shapes):
            poly = outline_points(d)
            line = polyline_points(bands[s][1].get(ANDROID_NS + 'pathData'))
            self.assertEqual(len(line), 97)
            # away from the crossings (where the line runs under the next strand) every point is inside the strand
            outside = [i for i, (x, y) in enumerate(line) if 0.2 * 96 <= i <= 0.8 * 96 and not inside(poly, x, y)]
            self.assertEqual(outside, [], f'strand {s}')
            # the band of strand c starts where strand c's third starts: the end of b's line is the start of c's
        lines = [polyline_points(bands[s][1].get(ANDROID_NS + 'pathData')) for s in 'abc']
        for k in range(3):
            (x0, y0), (x1, y1) = lines[k][-1], lines[(k + 1) % 3][0]
            self.assertLess(abs(x0 - x1) + abs(y0 - y1), 0.002, f'the line breaks after third {k}')

    def test_the_band_is_where_the_figure_puts_it(self):
        # edit E2: at every keyframe of every animator, and in the middle of every interval between them, over the
        # intro and two laps, each third's (start, end) is the brief's band (band_at) cut by that third
        _vector, targets = launch_anim()
        self.assertEqual(sorted(targets), ['band_a', 'band_b', 'band_c', 'strand_c'])
        times = set()
        for name in ('band_a', 'band_b', 'band_c'):
            anims = targets[name]
            self.assertEqual(sorted((a['property'], a['duration'], a['offset'], a['repeat']) for a in anims),
                             [('trimPathEnd', INTRO_MS, 0, 0), ('trimPathEnd', LAP_MS, INTRO_MS, -1),
                              ('trimPathStart', INTRO_MS, 0, 0), ('trimPathStart', LAP_MS, INTRO_MS, -1)])
            for a in anims:
                self.assertEqual(a['interpolator'], '@android:anim/linear_interpolator')
                self.assertEqual((a['keyframes'][0][0], a['keyframes'][-1][0]), (0.0, 1.0))
                for lap in range(2):
                    times.update(a['offset'] + (lap * a['duration'] if a['repeat'] == -1 else 0)
                                 + f * a['duration'] for f, _v in a['keyframes'])
        times = sorted(times)
        times += [(t0 + t1) / 2 for t0, t1 in zip(times, times[1:])]
        self.assertGreater(len(times), 20)   # keyframes of the intro and two laps, and the points between
        for t in sorted(times):
            tail, head = band_at(t)
            lit = 0.0
            for k, name in enumerate(('band_a', 'band_b', 'band_c')):
                start = value_at(targets[name], 'trimPathStart', t)
                end = value_at(targets[name], 'trimPathEnd', t)
                self.assertLessEqual(start, end + 1e-9, f'{name} at {t:.1f} ms: start after end')
                want = expected_trims(tail, head, k)
                if want is None:
                    self.assertAlmostEqual(start, end, 6, f'{name} at {t:.1f} ms: lit where the band is not')
                else:
                    self.assertAlmostEqual(start, want[0], 4, f'{name} start at {t:.1f} ms')
                    self.assertAlmostEqual(end, want[1], 4, f'{name} end at {t:.1f} ms')
                    lit += (end - start) / 3
            self.assertAlmostEqual(lit, head - tail, 4, f'lit length at {t:.1f} ms')

    def test_strand_c_turns_white_at_the_start(self):
        _vector, targets = launch_anim()
        self.assertEqual(value_at(targets['band_c'], 'trimPathStart', 0), 0.0)
        self.assertEqual(value_at(targets['band_c'], 'trimPathEnd', 0), 1.0)   # the band is all of strand c
        for name in ('band_a', 'band_b'):
            self.assertEqual(value_at(targets[name], 'trimPathStart', 0), value_at(targets[name], 'trimPathEnd', 0))
        [colour] = targets['strand_c']
        self.assertEqual((colour['property'], colour['offset'], colour['repeat'], colour['from'], colour['to']),
                         ('fillColor', 0, 0, WHITE, WHITE))

    def test_made_by_the_pipeline(self):
        # acceptance 7: the committed file is what contrib/platurum/make_icons.py writes, from the brand's drawings
        # and the waiting indicator's lap and band
        import importlib.util
        spec = importlib.util.spec_from_file_location('make_icons_under_test',
                                                      os.path.join(ROOT, 'contrib', 'platurum', 'make_icons.py'))
        make_icons = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(make_icons)
        with open(make_icons.CONTROL, encoding='utf-8') as f:
            timing = make_icons.busy_indicator_timing(f.read())
        self.assertEqual(timing, (LAP_MS, SPAN))
        with open(LAUNCH_ANIM, encoding='utf-8') as f:
            self.assertEqual(f.read(), make_icons.launch_mark_anim_xml(*timing))


def java_blocks(code):
    """The {...} blocks of Java text `code` (comments removed) as (opener, start, end): `opener` is the text between
    the previous ';', '{' or '}' and the block's '{', whitespace collapsed ('try', 'catch (Throwable e)',
    '@Override public void onViewDetachedFromWindow(View v)', ...); code[start:end] lies between the braces. Braces
    in string and char literals are skipped. A reading of the text, not a Java parser."""
    blocks, stack, quote, last, i = [], [], None, 0, 0
    while i < len(code):
        ch = code[i]
        if quote:
            if ch == '\\':
                i += 1
            elif ch == quote:
                quote = None
        elif ch in '"\'':
            quote = ch
        elif ch == '{':
            stack.append((' '.join(code[last:i].split()), i + 1))
            last = i + 1
        elif ch == '}':
            opener, start = stack.pop()
            blocks.append((opener, start, i))
            last = i + 1
        elif ch == ';':
            last = i + 1
        i += 1
    return blocks


def java_text(path):
    """The Java of `path` as text, `//` and `/* */` comments removed."""
    return re.sub(r'/\*.*?\*/', '', '\n'.join(c for _n, c in code_lines(path, '//')), flags=re.S)


def java_block(blocks, opener_end):
    """The one block whose opener ends with `opener_end`."""
    [found] = [b for b in blocks if b[0].endswith(opener_end)]
    return found


def java_guard(code, blocks, pos, within):
    """The innermost try block around `pos`, inside the block `within`, that is followed by a catch of Throwable (a
    throw at `pos` stays there), or None. A catch's own body is not guarded by its try."""
    for b in sorted((b for b in blocks if b[1] <= pos < b[2]), key=lambda b: -b[1]):
        if b[1:] == within[1:]:
            break
        if b[0] == 'try' and re.match(r'\s*catch \(Throwable \w+\)', code[b[2] + 1:]):
            return b
    return None


def java_catch(code, blocks, trying):
    """(the caught name, the block) of the catch of Throwable right after the try block `trying`."""
    catch = re.match(r'\s*catch \(Throwable (\w+)\) \{', code[trying[2] + 1:])
    [found] = [b for b in blocks if b[1] == trying[2] + 1 + catch.end()]
    return catch.group(1), found


class TestLaunchMotionJava(unittest.TestCase):
    """L10 (linter): LaunchMotion.java against plan v1 D6/D7 and finding 2 of the review of track launch-motion
    (nothing of ours may throw into Qt's hide; a failed start always gives the view back Qt's drawable), read as
    text (comments skipped). No cell here compiles or runs the Java: it is compiled only into the APK and run only
    on the device; these cells hold the shape of the code, the device runs hold its behaviour."""

    def code(self):
        return re.sub(r'/\*.*?\*/', '', '\n'.join(c for _n, c in code_lines(LAUNCH_MOTION_JAVA, '//')), flags=re.S)

    def one(self, code, statement, block):
        """The offset of the one `statement` inside `block`."""
        hits = [m.start() for m in re.finditer(re.escape(statement), code) if block[1] <= m.start() < block[2]]
        self.assertEqual(len(hits), 1, f'{statement} inside {block[0]}')
        return hits[0]

    def all_guarded(self, code, blocks, block, until, where):
        """Every call in `block` before the offset `until` (a name before '(' other than if and catch) sits in a try
        of that block that catches Throwable."""
        for call in re.finditer(r'([\w.]+)\s*\(', code[block[1]:until]):
            if call.group(1) not in ('if', 'catch'):
                self.assertIsNotNone(java_guard(code, blocks, block[1] + call.start(), block),
                                     f'{call.group(1)}() outside a try catching Throwable in {where}')

    def test_touches_the_splash_view_only_as_allowed(self):
        code = self.code()
        self.assertEqual(sorted(set(re.findall(r'\bview\.(\w+)\(', code))),
                         ['addOnAttachStateChangeListener', 'getDrawable', 'removeOnAttachStateChangeListener',
                          'setImageDrawable'])
        for call in ('hideSplashScreen', 'removeView', 'setVisibility', 'setAlpha', 'startAnimation', 'animate(',
                     'clearAnimation'):
            self.assertNotIn(call, code)
        # the checks come before the first change of the view
        first_change = code.index('view.setImageDrawable(splash)')
        for check in ('areAnimatorsEnabled()', 'if (view == null)', 'setDrawableByLayerId('):
            self.assertLess(code.index(check), first_change, check)
        # a failure after the change gives the view back what Qt gave it
        self.assertIn('view.setImageDrawable(original);', code[first_change:])

    def test_every_entry_catches_everything(self):
        code = self.code()
        for entry in ('public boolean onCreate()', 'public void onActivityStarted(Activity activity)'):
            body = code[code.index(entry):]
            body = body[:body.index('\n    }')]
            self.assertIn('try {', body, entry)
            self.assertIn('catch (Throwable e)', body, entry)
        started = code[code.index('public void onActivityStarted'):]
        self.assertIn('!(activity instanceof PythonActivity) || !seen.add(activity)', started[:started.index('try {')])

    def test_not_started_when_the_system_animations_are_off(self):
        # plan v1 D6, acceptance 3: with the system's animations off the mark is not set in motion (a started
        # animation would jump to its last frame); the check is the first statement of start(), in this direction
        code = self.code()
        start = java_block(java_blocks(code), 'private static String start(Activity activity)')
        body = ' '.join(code[start[1]:start[2]].split())
        self.assertEqual(body[:body.index(';') + 1],
                         'if (!ValueAnimator.areAnimatorsEnabled()) return "the system\'s animations are off";')
        self.assertEqual(code.count('areAnimatorsEnabled'), 1)

    def test_the_motion_starts_after_the_view_and_the_listener(self):
        # plan v1 D7, plan v2 D5' of track exit-motion (BR-104): one try gives the view the fresh splash, adds the
        # detach listener and then starts the motion at once when there is no hand-over to wait for (hand == null:
        # below Android 12, or no hand-over state for the activity), else hands it to StartHandOver; start() then
        # returns null (started) or WAITING; onActivityStarted logs one line for each of the three outcomes
        code = self.code()
        blocks = java_blocks(code)
        start = java_block(blocks, 'private static String start(Activity activity)')
        self.assertEqual(len(re.findall(r'\bmotion\.start\(\)', code)), 1, 'motion.start() calls')
        trying = java_guard(code, blocks, code.index('motion.start();'), start)
        self.assertIsNotNone(trying, 'motion.start() outside a try catching Throwable in start()')
        steps = [self.one(code, s, trying) for s in
                 ('view.setImageDrawable(splash);', 'view.addOnAttachStateChangeListener(stopper);', 'motion.start();')]
        self.assertEqual(steps, sorted(steps), 'the order: the view, the listener, the start')
        self.assertIn('if (hand == null) motion.start(); else hand.ready(motion, decor);',
                      ' '.join(code[trying[1]:trying[2]].split()))
        _name, failure = java_catch(code, blocks, trying)
        self.assertRegex(code[failure[2] + 1:start[2]], r'^\s*return hand == null \? null : WAITING;\s*$')
        entry = code[code.index('public void onActivityStarted'):]
        self.assertIn('String reason = start(activity); if (reason == null) Log.i(TAG, "launch motion started"); '
                      'else if (reason.equals(WAITING)) Log.i(TAG, "launch motion " + WAITING); '
                      'else Log.w(TAG, "launch motion not started: " + reason);', ' '.join(entry.split()))
        self.assertIn('private static final String WAITING = "waits for the system\'s splash";', code)
        # every start of the band in StartHandOver is guarded as well
        hand = java_text(START_HAND_OVER_JAVA)
        hand_blocks = java_blocks(hand)
        starts = [m.start() for m in re.finditer(r'\bmotion\.start\(\);', hand)]
        self.assertEqual(len(starts), 1, 'motion.start() calls in StartHandOver.java')
        once = java_block(hand_blocks, 'private void startOnce(String line)')
        self.assertIsNotNone(java_guard(hand, hand_blocks, starts[0], once),
                             'motion.start() outside a try catching Throwable in StartHandOver.startOnce')

    def test_the_detach_listener_stops_the_motion_and_never_throws(self):
        # finding 2 of the review: the listener runs inside Qt's taking away of the splash, so every call in it is
        # in a try that catches Throwable; the stop and the removal of the listener in tries of their own (the
        # listener goes whatever the stop does); one line `launch motion stopped` either way
        code = self.code()
        blocks = java_blocks(code)
        listener = java_block(blocks, 'public void onViewDetachedFromWindow(View v)')
        stop = java_guard(code, blocks, self.one(code, 'motion.stop();', listener), listener)
        removal = java_guard(code, blocks, self.one(code, 'v.removeOnAttachStateChangeListener(this);', listener),
                             listener)
        self.assertIsNotNone(stop, 'motion.stop() outside a try catching Throwable in the detach listener')
        self.assertIsNotNone(removal, 'the removal of the listener outside a try catching Throwable in the detach '
                             'listener')
        self.assertNotEqual(stop, removal, 'the stop and the removal of the listener share a try')
        self.all_guarded(code, blocks, listener, listener[2], 'the detach listener')
        self.assertEqual(re.findall(r'Log\.[iw]\(TAG, "([^"]*)"', code[listener[1]:listener[2]]),
                         ['launch motion stopped', 'launch motion stopped, with an error: '])

    def test_a_failed_start_gives_back_what_qt_gave(self):
        # finding 2 of the review, plan v1 D6: the change of the view is in the try of the start; its catch stops the
        # motion and removes the listener, each in a try of its own, and gives the view the drawable Qt gave it in
        # the catch itself, with no unguarded call before it, so whatever the stop and the removal do it is put back
        code = self.code()
        blocks = java_blocks(code)
        start = java_block(blocks, 'private static String start(Activity activity)')
        trying = java_guard(code, blocks, self.one(code, 'view.setImageDrawable(splash);', start), start)
        self.assertIsNotNone(trying, 'the change of the view outside a try catching Throwable in start()')
        name, failure = java_catch(code, blocks, trying)
        stop = java_guard(code, blocks, self.one(code, 'motion.stop();', failure), failure)
        removal = java_guard(code, blocks, self.one(code, 'view.removeOnAttachStateChangeListener(stopper);', failure),
                             failure)
        self.assertIsNotNone(stop, 'motion.stop() outside a try catching Throwable in the failure path')
        self.assertIsNotNone(removal, 'the removal of the listener outside a try catching Throwable in the failure path')
        self.assertNotEqual(stop, removal, 'the stop and the removal of the listener share a try')
        back = self.one(code, 'view.setImageDrawable(original);', failure)
        inner = max((b for b in blocks if b[1] <= back < b[2]), key=lambda b: b[1])
        self.assertEqual(inner, failure, 'the drawable is put back inside a nested block of the failure path')
        self.all_guarded(code, blocks, failure, back, 'the failure path before the drawable is put back')
        self.assertRegex(code[back:failure[2]], r'return "the animation failed, the still mark is back: " \+ '
                         + name + r';\s*$')


class TestExitMotionJava(unittest.TestCase):
    """L11 (linter, track exit-motion, plan v3 + edit E15 of its check; track close-exit, edit E19; track exit-anim,
    plan v2 + edits E4, E5, E13 of its checks): ExitMotion.java sets the launch's band in motion when the app closes
    (BR-103: the owner asked for the moving mark, the still mark as the fallback) and stops it before the process
    ends, read as text (comments skipped); no cell runs the Java, the device runs of the tracks hold its behaviour.
    Expected values are the plans' decisions: exit-motion D1' (trigger) and D3'' (failure and false alarm), E19 (the
    still mark is the drawable the activity's theme gives the window, @drawable/splash, contrib/android/p4a_hook.py),
    exit-anim D1 (the band), D2 (its stop), E4 (no latch on a stop), E5 (the band stopped when Qt draws again), E13
    (no band after the end)."""

    def code(self):
        return java_text(EXIT_MOTION_JAVA)

    def body(self, code, opener_end):
        block = java_block(java_blocks(code), opener_end)
        return block, ' '.join(code[block[1]:block[2]].split())

    def test_finds_qts_surface_by_its_class(self):
        # plan v2 E6: Qt's own surface classes, not any SurfaceView (the system's splash view may hold one)
        code = self.code()
        _block, body = self.body(code, 'static View findQtSurface(View v)')
        self.assertIn('if (name.equals("org.qtproject.qt.android.QtSurface") || '
                      'name.equals("org.qtproject.qt.android.QtTextureView")) return v;', body)
        self.assertNotRegex(code, r'instanceof (SurfaceView|TextureView)')

    def test_every_entry_catches_everything(self):
        code = self.code()
        blocks = java_blocks(code)
        for entry in ('public void onActivityStarted(Activity activity)',
                      'public void onActivityStopped(Activity activity)', 'public boolean onPreDraw()'):
            block = java_block(blocks, entry)
            body = ' '.join(code[block[1]:block[2]].split())
            self.assertTrue(body.startswith('try {'), entry)
            self.assertIn('} catch (Throwable e) {', body, entry)

    def test_hides_only_when_armed_started_and_qts_surface_is_gone(self):
        # D1': the swap only at a pre-draw of a started activity whose watch is armed (Qt's surface was shown after
        # the launch splash went), when that surface is detached or not shown; going to the background disarms
        code = self.code()
        _block, check = self.body(code, 'private void check()')
        steps = ('if (!started) return;',
                 'if (!armed) { View qt = findQtSurface(decor); if (qt == null || !qt.isShown() || launchSplashShown()) '
                 'return;',
                 # review N1 of track exit-motion: the line that arms the watch (without it the swap never comes)
                 'surface = qt; armed = true; return; }',
                 'if (!surface.isAttachedToWindow() || !surface.isShown()) { original = decor.getBackground(); '
                 'Drawable moving = null; String why; if (CloseExit.ended) why = "the app ends"; '
                 'else if (!ValueAnimator.areAnimatorsEnabled()) why = "the system\'s animations are off"; '
                 'else { try { moving = movingMark(); why = moving == null ? "no band for the mark" : null; } '
                 'catch (Throwable e) { band = null; why = "the band failed: " + e; } } '
                 'if (moving != null) { activity.getWindow().setBackgroundDrawable(moving); band.start(); '
                 'Log.i(TAG, "exit mark moving"); } else { activity.getWindow().setBackgroundDrawable(still); '
                 'Log.i(TAG, "exit mark still: " + why); } hidden = true; armed = false; }')
        for step in steps:
            self.assertIn(step, check)
        order = [check.index(s) for s in steps]
        self.assertEqual(order, sorted(order), 'started, then armed, then the swap')
        # the still mark: at the swap's fallback and when a band is stopped (quiet)
        self.assertEqual(code.count('setBackgroundDrawable(still)'), 2)
        _block, stopped = self.body(code, 'public void onActivityStopped(Activity activity)')
        self.assertIn('watch.started = false; watch.armed = false;', stopped)

    def test_every_start_counts(self):
        # the implementer's own mutation of track exit-motion (no cell went red before this one): `started` set only at
        # the first start would leave a close after Home -> back with the still mark; every onActivityStarted sets
        # it, outside the block that creates the watch
        code = self.code()
        _block, started = self.body(code, 'public void onActivityStarted(Activity activity)')
        self.assertIn('watches.put(activity, watch); } watch.started = true; } catch (Throwable e) {', started)

    def test_puts_the_background_back_when_qt_draws_again(self):
        # D3'': a shown Qt surface after the swap is a false alarm: the background the window had comes back
        code = self.code()
        _block, check = self.body(code, 'private void check()')
        # exit-anim E5: the band is stopped first (no latch, no still mark: the original background comes back)
        self.assertIn('if (hidden) { View again = findQtSurface(decor); if (again != null && again.isShown()) { '
                      'stopBand(); activity.getWindow().setBackgroundDrawable(original); hidden = false; '
                      'Log.i(TAG, "exit mark restored: the app drew again"); } return; }', check)

    def test_the_still_mark_is_the_splash_itself(self):
        # E19 (track close-exit): the drawable put on close is a fresh @drawable/splash (the window background of the
        # activity's theme, as v20 showed it on close), taken only when it holds the layer of the mark; not mutated,
        # no layer of it replaced, no colour of our own
        code = self.code()
        _block, still = self.body(code, 'private Drawable stillMark()')
        for step in ('int splashId = res.getIdentifier("splash", "drawable", activity.getPackageName());',
                     'int markId = res.getIdentifier("platurum_launch_mark", "id", activity.getPackageName());',
                     'Drawable splash = activity.getDrawable(splashId);'):
            self.assertIn(step, still)
        self.assertTrue(still.endswith('if (!(splash instanceof LayerDrawable) || '
                                       '((LayerDrawable) splash).findDrawableByLayerId(markId) == null) return null; '
                                       'return splash;'), still)
        for word in ('ColorDrawable', 'GradientDrawable', 'setDrawable('):
            self.assertNotIn(word, code, word)
        # exit-anim D1: a fresh splash is mutated and its layer of the mark replaced only for the moving mark
        _block, moving = self.body(code, 'private Drawable movingMark()')
        for word in ('mutate(', 'setDrawableByLayerId'):
            self.assertEqual(1, code.count(word), word)
            self.assertIn(word, moving, word)
        self.assertNotRegex(code, r'0x[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{6}')
        self.assertEqual(1, code.count('still = stillMark();'))

    def test_draws_nothing_after_the_swap(self):
        # exit-motion plan v3 D3b: anything still drawing when the process ends races its teardown (E12: HWUI hit
        # Qt's eglTerminate, a CPU-drawn surface hit exit()'s destroyed mutexes). Exit-anim D1/D2: the one animation
        # is the launch's band, drawn by the window (no frame loop, surface or thread of ours), started at one place
        # (the swap, never after the end: test_hides_only_when_armed_started_and_qts_surface_is_gone) and stopped
        # before the process ends (test_the_band_stops_without_a_latch)
        code = self.code()
        for word in ('Choreographer', 'SurfaceView', 'Thread', 'postDelayed', 'postFrameCallback', 'lockCanvas',
                     'addView', 'Animation', 'invalidate'):
            self.assertNotIn(word, code, word)
        self.assertEqual(1, code.count('.start('))
        self.assertEqual(1, code.count('band.start();'))
        self.assertEqual(1, code.count('getDrawable(markId)'))

    def test_the_band_stops_without_a_latch(self):
        # exit-anim D2 + E4: quiet() stops a running band and puts the still mark, does nothing without one, and
        # never latches (no write of CloseExit.ended here: a stop on Home must not keep the next close still); the
        # activity's stop quiets before it disarms; quietAll reaches every watch (a static map)
        code = self.code()
        _block, quiet = self.body(code, 'View quiet(String why)')
        self.assertEqual('if (band == null) return null; stopBand(); '
                         'activity.getWindow().setBackgroundDrawable(still); '
                         'Log.i(TAG, "exit mark quiet: " + why); return decor;', quiet)
        _block, stop = self.body(code, 'private void stopBand()')
        self.assertEqual('AnimatedVectorDrawable running = band; band = null; if (running != null) running.stop();',
                         stop)
        self.assertNotRegex(code, r'\bended\s*=')
        _block, stopped = self.body(code, 'public void onActivityStopped(Activity activity)')
        self.assertIn('if (watch != null) { watch.quiet("the activity stopped"); watch.started = false; '
                      'watch.armed = false; }', stopped)
        self.assertIn('private static final Map<Activity, Watch> watches = new WeakHashMap<Activity, Watch>();', code)
        _block, every = self.body(code, 'static View quietAll(String why)')
        self.assertIn('for (Watch watch : watches.values()) { try { View decor = watch.quiet(why);', every)


class TestStartHandOverJava(unittest.TestCase):
    """L12 (linter, track exit-motion, plan v2 D5' as kept by plan v3; BR-104): StartHandOver.java takes the
    system's splash over on Android 12+ and starts the band when it is gone, read as text (comments skipped); no
    cell runs the Java. The system's splash covers the app until it is removed, so every way removes it; the band
    starts at most once and never after Qt took its splash away. Expected values are the plan's literals."""

    def code(self):
        return java_text(START_HAND_OVER_JAVA)

    def body(self, code, opener_end):
        block = java_block(java_blocks(code), opener_end)
        return ' '.join(code[block[1]:block[2]].split())

    def test_the_bounds(self):
        # plan v2 D5': a 200 ms fade, a second removal at 700 ms, the band without a hand-over 600 ms after the
        # first draw
        code = ' '.join(self.code().split())
        for line in ('static final long FADE_MS = 200;', 'static final long REMOVE_BOUND_MS = 700;',
                     'static final long START_BOUND_MS = 600;'):
            self.assertIn(line, code)

    def test_the_systems_splash_is_always_removed(self):
        # the listener cleared at the first hand-over; the view removed once, at the end of the fade, at its cancel,
        # when the fade cannot be set up, and by the bound, whichever comes first
        code = self.code()
        exit_ = self.body(code, 'public void onSplashScreenExit(final SplashScreenView view)')
        self.assertEqual(code.count('view.remove();'), 1)
        self.assertIn('if (removed[0]) return; removed[0] = true; try { view.remove(); } catch (Throwable e) {', exit_)
        # review N1 of track exit-motion, plan v2 D5': the band starts when the system's splash is removed, whatever
        # the removal did (without this line the fallback is cancelled at the hand-over and the band never starts)
        self.assertIn('try { view.remove(); } catch (Throwable e) { Log.w(TAG, "launch hand-over failed: " + e); } '
                      'startOnce("launch motion started"); } };', exit_)
        steps = ('handler.removeCallbacks(fallback);', 'activity.getSplashScreen().clearOnExitAnimationListener();',
                 'handler.postDelayed(remove, REMOVE_BOUND_MS);', 'view.animate().alpha(0f).setDuration(FADE_MS)')
        for step in steps:
            self.assertIn(step, exit_)
        order = [exit_.index(s) for s in steps]
        self.assertEqual(order, sorted(order), 'the fallback cancelled, the listener cleared, the bound, then the fade')
        for where in ('public void onAnimationEnd(Animator animation) { remove.run(); }',
                      'public void onAnimationCancel(Animator animation) { remove.run(); }',
                      'Log.w(TAG, "launch hand-over without the fade: " + e); remove.run(); }'):
            self.assertIn(where, exit_)

    def test_the_band_starts_once_and_never_after_qt(self):
        code = self.code()
        once = self.body(code, 'private void startOnce(String line)')
        self.assertTrue(once.startswith('try { handler.removeCallbacks(fallback); if (motion == null || started || '
                                        'stoppedByQt) return; started = true; motion.start(); Log.i(TAG, line); }'),
                        once)
        self.assertEqual(self.body(code, 'void stop()'), 'stoppedByQt = true; handler.removeCallbacks(fallback);')
        # LaunchMotion's detach listener tells it, in a try of its own
        launch = java_text(LAUNCH_MOTION_JAVA)
        listener = ' '.join(launch[java_block(java_blocks(launch), 'public void onViewDetachedFromWindow(View v)')[1]:
                                   java_block(java_blocks(launch), 'public void onViewDetachedFromWindow(View v)')[2]]
                            .split())
        self.assertIn('try { if (hand != null) hand.stop(); } catch (Throwable e) {', listener)

    def test_the_first_draw_listener_goes_later(self):
        # plan v2 E4: a pre-draw listener is not removed while the tree dispatches to it: the removal is posted;
        # the fallback is posted once
        code = self.code()
        ready = self.body(code, 'void ready(AnimatedVectorDrawable mark, final View decor)')
        # own mutation of fix round 1 of track exit-motion (no cell went red): the mark handed over is kept, first,
        # else startOnce finds no motion and the band never starts on Android 12+
        self.assertTrue(ready.startswith('motion = mark; decor.getViewTreeObserver().addOnPreDrawListener('), ready[:120])
        self.assertIn('if (!drawn) { drawn = true; drawnAt = SystemClock.uptimeMillis(); '
                      'handler.postDelayed(fallback, START_BOUND_MS); decor.post(new Runnable() {', ready)
        self.assertEqual(code.count('removeOnPreDrawListener'), 1)
        self.assertIn('public void run() { try { decor.getViewTreeObserver().removeOnPreDrawListener(self); }', ready)

    def test_only_the_apps_activity_on_android_12_and_later(self):
        launch = java_text(LAUNCH_MOTION_JAVA)
        created = ' '.join(launch[java_block(java_blocks(launch), 'public void onActivityCreated(Activity activity, '
                                                                 'Bundle state)')[1]:].split())
        self.assertTrue(created.startswith('if (Build.VERSION.SDK_INT < 31 || !(activity instanceof PythonActivity)) '
                                           'return; try { Hand hand = new StartHandOver(activity); '
                                           'hand.listen(); HANDS.put(activity, hand); } catch (Throwable e) {'),
                        created[:200])

    def test_the_android_12_class_is_named_only_where_it_is_made(self):
        # review F1 of track exit-motion: StartHandOver implements an interface of Android 12
        # (SplashScreen.OnExitAnimationListener); any other use of its name in code that runs on Android 8 to 11 (a
        # field, a local, a cast, a call) makes the runtime resolve the class there and throw NoClassDefFoundError,
        # even for null. So outside StartHandOver.java its name appears only as `new StartHandOver(`, once, in
        # onActivityCreated after the return below Android 12, and nothing of android.window is named; the hand-over
        # is held as LaunchMotion.Hand
        launch, exit_ = java_text(LAUNCH_MOTION_JAVA), java_text(EXIT_MOTION_JAVA)
        self.assertEqual(re.findall(r'\bStartHandOver\b', exit_), [])
        uses = [m.start() for m in re.finditer(r'\bStartHandOver\b', launch)]
        made = [m.start() + len('new ') for m in re.finditer(r'\bnew StartHandOver\(', launch)]
        self.assertEqual(len(made), 1, 'new StartHandOver( in LaunchMotion.java')
        self.assertEqual(uses, made, 'StartHandOver named in LaunchMotion.java other than in new StartHandOver(')
        created = java_block(java_blocks(launch), 'public void onActivityCreated(Activity activity, Bundle state)')
        self.assertTrue(created[1] < made[0] < created[2], 'new StartHandOver( outside onActivityCreated')
        before = ' '.join(launch[created[1]:made[0]].split())
        self.assertTrue(before.startswith('if (Build.VERSION.SDK_INT < 31 || '), before)
        self.assertEqual(before.count('return;'), 1, before)
        for code in (launch, exit_):
            self.assertNotRegex(code, r'android\.window|SplashScreen')
        flat = ' '.join(launch.split())
        self.assertIn('private static final Map<Activity, Hand> HANDS = new WeakHashMap<Activity, Hand>();', flat)
        self.assertIn('final Hand hand = HANDS.get(activity);', flat)
        self.assertIn('final class StartHandOver implements SplashScreen.OnExitAnimationListener, LaunchMotion.Hand {',
                      ' '.join(self.code().split()))


class TestLauncherComponent(unittest.TestCase):
    """L10 (linter): the spec leaves p4a's launcher activity (org.kivy.android.PythonActivity) in place."""

    def test_no_entrypoint_of_our_own(self):
        self.assertIsNone(spec_value('android.entrypoint'))

if __name__ == '__main__':
    unittest.main()
