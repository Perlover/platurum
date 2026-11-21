"""The network state chips of the home tab of the Material 3 GUI: which of them show their icon in two colours (BR-91).

The owner, of the lightning on the chip that opens the network map ("Gossip"): "если фон белый, как кнопки сейчас, ну
пусть будет двухцветный значок Lightning там". The rule he confirmed: an icon has its two colours on the plain ground
of the page, and one colour on a coloured container. So the lightning of that chip, which stands on the page, is
drawn in two colours as the icons of the navigation bar are; the chips filled with the colour of a state (an error,
the test network) keep one colour.

The real HomeTab in a subprocess (offscreen platform, Material style, Roboto; the driver and the fixture of
test_qml_icon_themes.py), on a COPY of the Material 3 QML whose catalogue the pipeline rebuilt from fixture masters:
every icon of the chips is a left bar (the base part) and a right bar (the amber part), so the pixels expected are
known by hand. No wallet is open; the state of the network is the one the cell gives. The colours expected are
literals: the base is the theme's primary, the amber part the icons' amber (BR-92).
"""
from . import test_qml_icon_themes as theme_cells

LEFT_RIGHT = theme_cells.LEFT_RIGHT
# the icons the chips ask for, and the seven of the icon themes: each a left and a right bar
_CHIP_ICONS = ['check_circle', 'sync', 'cloud_off', 'warning', 'check', 'info']
SETS = {'d': {name: LEFT_RIGHT for name in theme_cells.SEVEN + ['fx_two'] + _CHIP_ICONS}}

_HOME_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property var routes: ({})
    function pushPage(a, b) {}
    function pushPageOnRoot(a, b) {}
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    HomeTab { id: home; anchors.fill: parent }

    // the icon inside a chip
    function _iconOf(item) {
        if (item.twoColour !== undefined && item.drawnSet !== undefined)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _iconOf(kids[i])
            if (found)
                return found
        }
        return null
    }
    // every chip that is shown, in the order of the tree
    function _chips(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.tone !== undefined && item.iconMono !== undefined) {
            var icon = _iconOf(item.contentItem)
            var p = icon.mapToItem(null, 0, 0)
            acc.push({ text: item.text, tone: item.tone, checkable: item.checkable, enabled: item.enabled,
                       name: icon.iconName, two: icon.twoColour, form: icon.form, set: icon.drawnSet,
                       colour: '' + icon.color, at: [p.x, p.y, icon.size] })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _chips(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _chips(item.contentItem, acc)
        return acc
    }
    function read() {
        return JSON.stringify({ chips: _chips(home, []), ground: '' + m3.surface, tertiary: '' + m3.tertiary })
    }
}
"""

# the network in every state that shows a chip: connected, the server lagging, two chain tips, a proxy, the test
# network, the map of the Lightning network on and loaded to 45 %
EVERYTHING = {'connected': True, 'lagging': True, 'tips': 2, 'proxy': True, 'testnet': True, 'gossip': True,
              'progress': 45}
OFFLINE = dict(EVERYTHING, connected=False, progress=-1)


class TestTheChipsOfHome(theme_cells._Scenes):
    SETS = SETS
    SCENE = _HOME_SCENE
    RUNS = [(density, theme) for density in ('1', '3') for theme in ('light', 'dark')]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.read = {}
        for density, theme in cls.RUNS:
            for name, home in (('everything', EVERYTHING), ('offline', OFFLINE)):
                (cls.read[(density, theme, name)],) = cls.play([['call', ['read']]], density=density, theme=theme,
                                                               home=home)

    def chips(self, run, name):
        return self.read[run + (name,)]['chips']

    def test_the_lightning_of_the_gossip_chip_has_its_two_colours(self):
        for run in self.RUNS:
            for name, text in (('everything', 'Gossip 45%'), ('offline', 'Gossip')):
                with self.subTest(run=run, network=name):
                    state = self.read[run + (name,)]
                    self.assertEqual([c['name'] for c in state['chips']].count('bolt'), 1)
                    chip = next(c for c in state['chips'] if c['name'] == 'bolt')
                    # the chip of the map: it has no tone, cannot be checked and is not disabled: the page ground
                    self.assertEqual((chip['text'], chip['tone'], chip['checkable'], chip['enabled']),
                                     (text, '', False, True))
                    self.assertEqual((chip['two'], chip['form'], chip['set'], chip['at'][2]), (True, 'duo', 'd', 18))
                    # the left bar in the theme's primary, the right bar in the icons' amber, on the page
                    self.assertEqual(theme_cells._seen(chip['points'], state['ground'], run[1]),
                                     theme_cells._look(run[1], 'd'))

    def test_the_other_chips_keep_their_modes(self):
        # (text, icon, two colours): a chip on the page ground has two colours, a chip filled with the colour of a
        # state (an error, the test network) one
        for run in self.RUNS:
            with self.subTest(run=run):
                self.assertEqual([(c['text'], c['tone'], c['name'], c['two']) for c in self.chips(run, 'everything')],
                                 [('Connected', '', 'check_circle', True),
                                  ('Server is lagging', 'error', 'warning', False),
                                  ('Chain tips: 2', 'error', 'warning', False),
                                  ('Proxy', '', 'check', True),
                                  ('regtest', 'tertiary', 'info', False),
                                  ('Gossip 45%', '', 'bolt', True)])
                self.assertEqual([(c['text'], c['tone'], c['name'], c['two']) for c in self.chips(run, 'offline')],
                                 [('Disconnected', 'error', 'cloud_off', False),
                                  ('regtest', 'tertiary', 'info', False),
                                  ('Gossip', '', 'bolt', True)])
                # every icon of the chips has a two-colour drawing here: the modes are told apart
                self.assertEqual({c['form'] for name in ('everything', 'offline') for c in self.chips(run, name)},
                                 {'duo'})


if __name__ == '__main__':
    import unittest
    unittest.main()
