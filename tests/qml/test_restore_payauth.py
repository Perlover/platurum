"""Re-reviewer 1 probe A (fix round 1, B N3 — the other branch): with payment authentication ON, the page's
«Request closing» still goes through the app's authentication (PIN / password / biometrics) before one request is
sent. Reviewer B's scene (test_review_b_scene.py), unchanged, with only GUI_QML_PAYMENT_AUTHENTICATION = True; 100 %."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_review_b_scene import _SCRIPT, _SCENE, M3, ROOT

_LINE = "config.GUI_QML_M3_TEXT_SCALE = args['setting']"
assert _SCRIPT.count(_LINE) == 1
_SCRIPT_ON = _SCRIPT.replace(_LINE, _LINE + "\nconfig.GUI_QML_PAYMENT_AUTHENTICATION = True")


def run(setting):
    with tempfile.TemporaryDirectory(prefix='rr1-pa-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=M3, scene=scene, setting=setting, lang=''), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT_ON, argf], capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result (rc %s):\n' % proc.returncode + proc.stdout[-3000:] + proc.stderr[-6000:])
    return json.loads(line[5:])


class TestRR1PaymentAuthOn(unittest.TestCase):

    def test_the_close_request_asks_the_authentication(self):
        r = run(100)
        self.assertNotIn('error', r, r.get('error'))
        steps = {st['step']: st for st in r['steps']}
        requesting, done = steps['requesting'], steps['requests-done']
        print('PA', requesting['qml'], requesting['log'], done['log'])
        self.assertEqual((['auth:payment_auth:Request closing'], ['request:01', 'request:02']),
                         (requesting['qml'], [x for x in requesting['log'] + done['log'] if x.startswith('request:')]))
