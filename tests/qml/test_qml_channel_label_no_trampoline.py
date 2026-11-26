"""Platurum, track trampoline-ui (BR-192, brief acceptance 4): a channel with a node of the core's trampoline list
(ACINQ: the model's role is_trampoline is true) is shown as any other row — its line under the name is the short
channel id alone, no «Trampoline» after it (the owner's question of 26.11).

Behaviour: the real M3ChannelDelegate in the scene runner of test_qml_amounts_never_cut (the Material style, Roboto,
a 360 dp window; the row's roles are stand-ins), with the role is_trampoline set to true. Expected: the literal short
channel id of the stand-in row, '123x4x1', and no shown text of the row with the word.
"""
import re
import unittest

from . import test_qml_amounts_never_cut as runner

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    Column {
        width: parent.width
        M3ChannelDelegate { id: channel; width: parent.width }
    }
''' + runner._MEASURE + r'''
    function measure() {
        return JSON.stringify({ isTrampoline: model.is_trampoline, texts: boxes(channel).map(function(b) { return b.text }) })
    }
}
'''


class TestTrampolineChannelRow(unittest.TestCase):

    def test_short_channel_id_alone(self):
        script = runner._SCRIPT.replace('is_trampoline=False', 'is_trampoline=True')
        self.assertNotEqual(runner._SCRIPT, script)   # the stand-in row is a trampoline node's channel
        saved = runner._SCRIPT
        runner._SCRIPT = script
        try:
            out = runner.run_scene(_SCENE, 100, 1.0, '150000', 'sat')
        finally:
            runner._SCRIPT = saved
        self.assertIs(True, out['isTrampoline'])
        texts = out['texts']
        self.assertIn('123x4x1', texts)
        self.assertEqual([], [t for t in texts if re.search('trampolin', t, re.IGNORECASE)])
        self.assertEqual([], [t for t in texts if t.startswith('123x4x1') and t != '123x4x1'])


if __name__ == '__main__':
    unittest.main()
