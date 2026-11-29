"""Reviewer B probe S2 (lens 2): the REAL ChannelBackupPage.qml (Settings → «Channel backup») with the stand-in backend of
tests/qml/test_qml_channel_backup_ui.py (its states computed by the real backup_state): PRESS the new item
[settings.restore] and the state-5 «View» button (action `found`), at 360 dp, 100 % and 150 %."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_channel_backup_ui as ui

_SCRIPT = ui._SCRIPT[:ui._SCRIPT.index('out = []')] + r'''
out = {}
i18n.set_language('en_UK')
engine.retranslate()
daemon._w._b.relabel()
settle()
out['item'] = w.pressRestore()
settle(0.2)
out['view'] = w.pressView()
settle(0.2)
out['calls'] = w.calls()
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

_SCENE = ui._SCENE.replace("    property var routes: QtObject { property url channelBackup: '' }",
                           "    property var routes: QtObject { property url channelBackup: ''; property url channelBackupRestore: 'route:restore' }\n"
                           "    property var _calls: []\n"
                           "    function calls() { return JSON.stringify(_calls) }")
_SCENE = _SCENE.replace("    function pushPage(u) {}",
                        "    function pushPage(u, props) { var c = _calls; c.push('pushPage:' + u + ':' + JSON.stringify(props || {})); _calls = c }")
_SCENE = _SCENE.replace("    function closeAll() {", r'''    function pressRestore() {
        var o = find(page, 'channelBackupPageRestore')
        if (!o) return 'absent'
        var p = o.mapToItem(null, 0, 0)
        var r = { visible: o.visible, enabled: o.enabled, x: p.x, w: o.width, headline: o.headline,
                  supporting: o.supporting }
        if (o.visible && o.enabled) o.clicked()
        return JSON.stringify(r)
    }
    function state5() { return JSON.stringify(Daemon.currentWallet.channelBackup.state.buttons) }
    function pressView() {
        // the button of state 5 as backup_state makes it at the tip: {'action': 'found', 'place': <pid>} (writer :639)
        page.doAction('found', 'f1')
        return 'found:f1'
    }
    function closeAll() {''')


def run(setting):
    with tempfile.TemporaryDirectory(prefix='rvb-settings-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(_SCENE)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=ui.M3, scene=scene, setting=setting, theme='light', langs=['en_UK']), f)
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, argf], capture_output=True, text=True, cwd=ui.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result (rc %s):\n' % proc.returncode + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestReviewBSettingsItem(unittest.TestCase):

    def test_the_item_and_view(self):
        for setting in (100, 150):
            with self.subTest(setting=setting):
                r = run(setting)
                print('SETTINGS', setting, json.dumps(r))
                item = json.loads(r['item'])
                self.assertEqual((True, True), (item['visible'], item['enabled']))
                self.assertLessEqual(item['x'] + item['w'], 360.5)
                self.assertEqual(['pushPage:route:restore:{}', 'pushPage:route:restore:{"place":"f1"}'],
                                 json.loads(r['calls']))
