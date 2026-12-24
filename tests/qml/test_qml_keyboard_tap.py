"""Platurum, track keyboard-tap-427 (BR-427; plan v2 + edits E5, E6, N4, N5 of its check): with the on-screen keyboard
open, ONE tap on a button does its action, and a press that began with the keyboard open (or closing) sees a still layout
until it ends.

Behaviour (real objects; the expected values are literals written here by hand — one action per tap, the typed amount
in sat, «moved 0 px», the window's height — never read from the code under test): the REAL controls/M3KeyboardZone.qml
bound as main.qml binds it, except that the keyboard is a fake: `keyboardTop` goes from the open keyboard's top to 0
(Qt.inputMethod.keyboardRectangle.y after it closes) and `screenHeight` stands STATUS above the window (a status bar), so
the zone's formula at 0 is main.qml's negative value (the check's E1). The fake keyboard opens when the gesture says so
and closes 30 ms after the focus leaves a text input (Android reports its new place after the focus has moved).
M3KeyboardFollower is bound as main.qml binds it. Offscreen Qt in a subprocess, the app's Material style; the gestures
are real touch sequences of QtTest's TestCase (the path Qt for Android delivers a finger through): a press, a wait, a
move of 1 px (a finger is never still), the release.
- Screens: the REAL InvoicePage laid out in a copy of main.qml's column (the page in the stack's place, the
  navigation-bar strip under it reading the zone's state — main.qml at f20363009, lines 343-432) over the stand-in
  invoice of test_qml_max_switch_swipe (payable; the page's PaymentFlow is a recorder of doPay with the invoice's
  amount); the REAL OpenChannelDialog over its stand-in opener (records suggestPeer / openChannel with the amount it
  holds then); the REAL ReceiveRequestDialog over the stub wallet of test_amounts_tile (its driver, mode 'receive': the
  gestures run inside the scene's setAmount, one per «amount»). The emulator's window and zone (WIDTH x HEIGHT, FREE:
  test_qml_receive_keyboard), and a taller window for Open Channel (TALL, TALL_FREE: its content fits the window once
  the keyboard is gone — the «above» case).
- K1 Pay..., K2 «Lightning» / «Onchain», K3 «Suggest a node» / «Open Channel...»: one tap with the keyboard open = one
  action on the typed amount, the button not moved; the keyboard closed afterwards, the zone back at the window.
- K4 the same without the keyboard: one action, nothing held, the press watcher out of the delivery.
- K5 a drag from «Suggest a node» with the keyboard open, down past the content's top: no action, the content at its
  top while the finger is still down. K6 a tap on the dialog's empty
  title with the keyboard open: the keyboard closes, no action. K7 a press slid off the button: no action, the zone at
  the window after the lift. K8 a long press: one action. K9 a finger down first elsewhere and lifted while the
  button's finger is still down: one action, moved 0 (the hold lasts while either finger is down). K10 a press held
  past the bound: the zone back at the window before the lift.
- K11 the follower: the room it gave below the content is given back after the lift.
- K12 every height the zone takes from the lift to 400 ms after it is not below the height it was held at, and ends at
  the window's; while the keyboard opens no height is below the open zone's.
- K13 a press 100 ms into the zone's closing pause (the keyboard closed by itself, the field keeping its focus): Pay and
  «Lightning» — one action, moved 0.
- K14 Open Channel with the node SEARCH being typed into: «Max» (below the search, which rose to the top) pressed — the
  button bar (hidden while searching) does not appear under the finger; one action, moved 0.
- K15 / K16 a press from one field to a second one (Open Channel: the search, then its amount half hidden at the bottom
  of the view — brought into view by the follower; Create Invoice: the message, its top 30 px above the view, then the
  amount below it — by its keepInView): the content does not move while the finger is down; after the lift the second
  field has the focus and is in view. (A finger's press on a Controls text field reaches it only at the lift — Qt's
  QQuickPressHandler holds it back for press-and-hold — so the focus moves then; what would move the content during the
  press is the follower's / keepInView's own run on the hold's start, which both restart: the cells place the view so
  that such a run has work to do — K15: the risen search is out of its place; K16: the focused message is above the
  view's margin.)
- K17 the click opens a dialog (a stand-in of the confirmation): a press on its button 100 ms after the lift, while the
  zone still grows — one action, moved 0 when rounded to a pixel (the dialog's own enter animation, Material's scale-in,
  still runs under that press: sub-pixel).
- K18-K22 (fix round 1, TestTheHoldDefers): what the hold does to the screens' own scrolling — see its docblock.
- K24, K25 (BR-618, track amount-btc, plan v2 + check R3, TestTheBadge): Create Invoice with bitcoins typed into its
  sat field — K24 one tap on the badge «= 150 000 sat» with the keyboard open puts the sats into the field (one click,
  the badge moved 0, nothing accepted, the field keeps the focus); K25 the badge on the line under the field («0.00150000»
  does not fit beside the digits) and «Lightning» pressed with the keyboard open: one action with 150 000 sat, the
  button moved 0 (the badge's line, gone with the sats put in, is hidden only after the lift).
- K26 (BR-669, track send-outcome, TestTheLabelField): InvoicePage's label field (under the amount) typed into with the
  keyboard open, Pay... tapped once: one doPay that takes the typed label, the button moved 0.
- TestTheBadgeLineInView (BR-618 fix round 1, review B F1, plan v2 N10): the four screens M3KeyboardFollower keeps above
  the keyboard (InvoicePage, Open Channel in both windows, the REAL LnurlPayPage (BR-676) over the stand-in of its
  object and the REAL LnurlWithdrawDialog over stand-in details) — the badge's line under the field, shown while typing, stands whole above the
  keyboard before the press; then one tap of the screen's button = one action with the typed bitcoins, moved 0.
Linter (reads a product source as text): TestNotificationPopupLinter — NotificationPopup.qml's keyboard inputs are the
zone's height, state and hold only (the plan's closure E3f).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

WIDTH, HEIGHT, FREE = 360, 733, 498   # dp: the emulator's window under the status bar, the zone above the keyboard
TALL, TALL_FREE = 900, 600            # Open Channel: its content fits the window once the keyboard is gone
NAV = 24                              # dp: a navigation bar (edge-to-edge), what the dialogs pad for without a keyboard
STATUS = 67                           # dp: the screen above the window: main.qml's formula at keyboardTop 0 gives -STATUS


# BR-383 (track decimal-sign): the stand-in Config of a language with the decimal comma — Config.decimalSign ',', the
# validator and the parse take a comma or a point (the rule of QEConfig.unitsToSats, written here by hand), the shown
# amount carries the comma; the field (M3AmountField) is the real one
_COMMA_CONFIG = (
    ("    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*(\\.[0-9]*)?$')",
     "    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*([.,][0-9]*)?$')\n"
     "    @pyqtProperty(str, constant=True)\n    def decimalSign(self): return ','"),
    ("        t = ''.join(c for c in t if c not in ' \\u00a0\\u202f\\u2009')  # the field's groups (BR-99)",
     "        t = ''.join(c for c in t if c not in ' \\u00a0\\u202f\\u2009').replace(',', '.')"),
    ("        return '%d.%s\\u00a0%s\\u00a0%s' % (sats // 100000000, frac[:2], frac[2:5], frac[5:])",
     "        return '%d,%s\\u00a0%s\\u00a0%s' % (sats // 100000000, frac[:2], frac[2:5], frac[5:])"),
    ("    def formatSatsForEditing(self, v): return '%.8f' % (v / 1e8)",
     "    def formatSatsForEditing(self, v): return ('%.8f' % (v / 1e8)).replace('.', ',')"),
)


# BR-138 (track rtl-mirror): the stand-in Config of a language written right to left — Config.layoutRightToLeft, which
# the window's two LayoutMirroring lines (cut out of main.qml) read: the screen is mirrored
_RTL_CONFIG = (
    ("    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*(\\.[0-9]*)?$')",
     "    def btcAmountRegex(self): return QRegularExpression(r'^[0-9]*(\\.[0-9]*)?$')\n"
     "    @pyqtProperty(bool, constant=True)\n    def layoutRightToLeft(self): return True"),
)


# BR-618 (track amount-btc, plan v2 W6): the stand-in Config in sat — a text with the point typed into the sat field
# is bitcoins (the rule of QEConfig.typedFractionIsBtc and unitsToSats(text, 'BTC'), written here by hand: a point
# language), whole sats otherwise
_SAT_CONFIG = (
    ("    def baseUnit(self): return 'BTC'", "    def baseUnit(self): return 'sat'"),
    ("    def typedFractionIsBtc(self, t): return False", "    def typedFractionIsBtc(self, t): return '.' in t"),
    ("    @pyqtSlot(str, result=QEAmount)\n    def unitsToSats(self, t):\n"
     "        t = ''.join(c for c in t if c not in ' \\u00a0\\u202f\\u2009')  # the field's groups (BR-99)\n"
     "        return QEAmount(amount_sat=int(round(float(t) * 1e8)) if t not in ('', '.') else 0, parent=self)",
     "    @pyqtSlot(str, result=QEAmount)\n    @pyqtSlot(str, str, result=QEAmount)\n"
     "    def unitsToSats(self, t, unit=None):\n"
     "        t = ''.join(c for c in t if c not in ' \\u00a0\\u202f\\u2009')  # the field's groups (BR-99)\n"
     "        scale = 1e8 if unit == 'BTC' else 1\n"
     "        return QEAmount(amount_sat=int(round(float(t) * scale)) if t not in ('', '.') else 0, parent=self)"),
    ("    @pyqtSlot('qint64', result=str)\n    def formatSatsForEditing(self, v): return '%.8f' % (v / 1e8)",
     "    @pyqtSlot('qint64', result=str)\n    @pyqtSlot(QEAmount, result=str)\n"
     "    def formatSatsForEditing(self, v): return str(v.satsInt if hasattr(v, 'satsInt') else v)"),
    # (fix round 1, review B F7 — now read: InvoicePage parses the field's shown text again) the app's sat look, by hand:
    # groups of three with a no-break space, « sat» only when asked for (QEConfig.formatSats' default is without it)
    ("    def formatSats(self, v, with_unit=True):\n"
     "        # the app's BTC look, written by hand: whole bitcoins, the point, 8 digits 2-3-3 with no-break spaces\n"
     "        sats = v.satsInt if hasattr(v, 'satsInt') else int(v)\n"
     "        frac = '%08d' % (sats % 100000000)\n"
     "        return '%d.%s\\u00a0%s\\u00a0%s' % (sats // 100000000, frac[:2], frac[2:5], frac[5:])",
     "    def formatSats(self, v, with_unit=False):\n"
     "        sats = v.satsInt if hasattr(v, 'satsInt') else int(v)\n"
     "        return '{:,}'.format(sats).replace(',', '\\u00a0') + (' sat' if with_unit else '')"),
)


def _swipe_script(comma=False, rtl=False, sat=False):
    from .test_qml_max_switch_swipe import _SCRIPT
    script = _SCRIPT
    for old, new in (_COMMA_CONFIG if comma else ()) + (_RTL_CONFIG if rtl else ()) + (_SAT_CONFIG if sat else ()):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    for old, new in (
            ('    def canPay(self): return False', '    def canPay(self): return True'),
            ('    def valid(self): return False', '    def valid(self): return True\n'
             '    @pyqtProperty(bool, notify=validChanged)\n    def canFund(self): return True'),
            ('    def suggestPeer(self): pass', "    def suggestPeer(self): CALLS.append(('suggestPeer', self._amount.satsInt))"),
            ("    def openChannel(self, confirm=False): CALLS.append(('openChannel',))",
             "    def openChannel(self, confirm=False): CALLS.append(('openChannel', self._amount.satsInt))"),
            ('    def lightningCanSend(self): return QEAmount(parent=self)',
             '    def lightningCanSend(self): return QEAmount(parent=self)\n'
             '    @pyqtProperty(QObject, constant=True)\n    def channelGate(self): return GATE\n'
             # (fix round 1: what LnurlWithdrawDialog reads of the wallet — 300 000 sat it can receive, by hand)
             '    balanceChanged = pyqtSignal()\n'
             '    @pyqtProperty(QEAmount, notify=balanceChanged)\n'
             '    def lightningCanReceive(self): return QEAmount(amount_sat=300000, parent=self)\n'
             '    @pyqtProperty(QEAmount, notify=balanceChanged)\n'
             '    def lightningCanReceiveParts(self): return QEAmount(amount_sat=300000, parent=self)'),
            # the page writes Config.unitsToSats' result into it (PyQt refuses that QObject for a QEAmount-typed setter)
            ('    @pyqtProperty(QEAmount, notify=amountOverrideChanged)',
             '    @pyqtProperty(QObject, notify=amountOverrideChanged)'),
            # PasswordDialog's strength line asks the daemon
            ('    def fx(self): return self._fx\n',
             '    def fx(self): return self._fx\n    @pyqtSlot(str, result=int)\n    def passwordStrength(self, p): return 0\n'),
    ):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    gate = ('class Gate(QObject):  # the backup place is chosen (BR-259): Open Channel... can be enabled\n'
            "    @pyqtProperty('QVariantMap', constant=True)\n"
            "    def badge(self): return {'chosen': True, 'tone': 'none', 'title': '', 'line': '', 'sub': ''}\n\n\n")
    script = script.replace('class Wallet(QObject):', gate + 'class Wallet(QObject):', 1)
    script = script.replace('app = QGuiApplication(sys.argv[:1])', 'app = QGuiApplication(sys.argv[:1])\nGATE = Gate()', 1)
    head = script[:script.index('results = []')]
    return head + r'''
results = []
for g in args['gestures']:
    del CALLS[:]
    r = json.loads(w.gesture(json.dumps(g)))
    r['calls'] = [list(x) for x in CALLS]
    results.append(r)
print('JSON ' + json.dumps({'results': results}), flush=True)
os._exit(0)
'''


# the zone as main.qml makes it, the keyboard a fake (main.qml: keyboardTop: keyboardRectangle.y / dpr,
# screenHeight: Screen.desktopAvailableHeight)
_ZONE = r'''
    property bool kbOpen: false
    property real screenH: %HEIGHT% + %STATUS%
    property real kbTopOpen: %FREE% + %STATUS%
    // (BR-618 fix round 2) the open keyboard's top of the scene, put back before every gesture (`taller` moves it)
    readonly property real kbTopFirst: %FREE% + %STATUS%
    M3KeyboardZone {
        id: _keyboardFreeZone
        parent: Overlay.overlay
        keyboardTop: app.kbOpen ? app.kbTopOpen : 0
        screenHeight: app.screenH
    }
    M3KeyboardFollower {
        id: _follower
        keyboardVisible: _keyboardFreeZone.state === 'visible'
        zone: _keyboardFreeZone
        focusItem: app.activeFocusItem
        marginAbove: m3.space16
        marginBelow: m3.space32
    }
    // the phone's keyboard closes a moment after the focus leaves a text input
    function _typing(item) { return !!item && item.cursorRectangle !== undefined && item.readOnly !== true }
    onActiveFocusItemChanged: if (kbOpen && !_typing(activeFocusItem)) kbClose.restart()
    Timer { id: kbClose; interval: 30; onTriggered: app.kbOpen = false }
'''

# the gestures and what they measure; g: { kind, button, amount, keyboard, wait, pause, focus ('amount' | 'search' |
# 'message'), dx / dy (drag, slide), second (field to field), title (background); BR-618 fix round 2: pressAtRow (the
# amount put in character by character, the press at once after the one that shows the badge's line), taller (the open
# keyboard grows by that many dp while the line is shown) }
_GESTURES = r'''
    TestCase { id: tc; when: false; name: 'gestures' }
    property var log: []
    function _all(item, pred, acc) {
        if (!item)
            return acc
        if (pred(item))
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], pred, acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _all(item.contentItem, pred, acc)
        return acc
    }
    function _root() { return _keyboardFreeZone.Window.contentItem }   // the scene's root (the Overlay and the content)
    function _button(text) {
        var l = _all(_root(), function(x) { return x.text === text && x.clicked !== undefined && x.pressed !== undefined
                                                   && x.visible }, [])
        return l.length ? l[l.length - 1] : null
    }
    function _shown(text) {   // a button of that text is visible (false: none, or hidden with its bar)
        var l = _all(_root(), function(x) { return x.text === text && x.clicked !== undefined && x.pressed !== undefined }, [])
        return l.length ? l[0].visible : false
    }
    function _watch() {       // M3KeyboardZone's press watcher: the item just above the Overlay
        var l = _root().children
        for (var i = 0; i < l.length; i++)
            if (l[i].z === 1000002)
                return l[i]
        return null
    }
    function _flickOf(item) {
        for (var p = item.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.interactive !== undefined && p.flicking !== undefined)
                return p
        return null
    }
    // (BR-627) M3KeyboardFollower has nothing in flight: none of its own objects (the settle Timer, the scroll
    // NumberAnimation) running, no run deferred to a hold's end; null when those two are not found (never «idle» blind)
    function _followerIdle() {
        var l = _follower.resources, found = 0, busy = false
        for (var i = 0; i < l.length; i++) {
            if (l[i].running === undefined)
                continue
            found++
            if (l[i].running === true)
                busy = true
        }
        if (found !== 2)
            return null
        return !busy && _follower._deferred !== true
    }
    function _mid(item) { return item.mapToItem(app.contentItem, item.width / 2, item.height / 2) }
    // (BR-618 fix round 1) the field's top, the badge line's bottom and its pill, in the coordinates of the field's
    // Flickable, and the bottom of the part above the keyboard (vb)
    function _badgeGeo() {
        try { var gf = _flickOf(_field()), gr = _field().badgeRow, gb = _field().btcfield
              var pill = _all(gr, function(x) { return x.objectName === 'amountBtcBadgeBelow' }, [])[0]
              return { vb: Math.min(gf.height, _keyboardFreeZone.mapToItem(gf, 0, _keyboardFreeZone.height).y),
                       fieldTop: gb.mapToItem(gf, 0, 0).y, rowBottom: gr.mapToItem(gf, 0, gr.height).y,
                       pillTop: pill.mapToItem(gf, 0, 0).y, pillBottom: pill.mapToItem(gf, 0, pill.height).y,
                       pillText: pill.text, shown: gr.visible } } catch (e) { return '' + e }
    }
    // the middle of the gap above the row of the content's column that holds `item` (the column's spacing)
    function _gapAbove(item, fl) {
        for (var row = item; row && row.parent; row = row.parent)
            if (row.parent.parent === fl.contentItem)
                return row.mapToItem(app.contentItem, row.width / 2, -8)
        return null
    }
    // the middle of the strip left of the content's column, halfway down the part of `fl` above the keyboard
    function _sideMargin(fl) {
        var kids = fl.contentItem.children
        for (var i = 0; i < kids.length; i++) {
            if (kids[i].visible && kids[i].width > 0) {
                var vb = Math.min(fl.height, _keyboardFreeZone.mapToItem(fl, 0, _keyboardFreeZone.height).y)
                return fl.mapToItem(app.contentItem, kids[i].mapToItem(fl, 0, 0).x / 2, vb / 2)
            }
        }
        return null
    }
    // `item` whole in the part of `fl` above the keyboard
    function _inView(item, fl) {
        var vb = Math.min(fl.height, _keyboardFreeZone.mapToItem(fl, 0, _keyboardFreeZone.height).y)
        var t = item.mapToItem(fl, 0, 0).y
        return t >= -0.5 && t + item.height <= vb + 0.5
    }
    // one touch event; `still`: the ids of the other fingers that stay down (sent as stationary, as Android sends them)
    function _touch(phase, x, y, id, still) {
        var s = tc.touchEvent(app.contentItem)
        if (phase === 'press') s.press(id || 0, app.contentItem, x, y)
        else if (phase === 'move') s.move(id || 0, app.contentItem, x, y)
        else s.release(id || 0, app.contentItem, x, y)
        if (still !== undefined)
            s.stationary(still)
        s.commit()
    }
    function _input(name) {
        if (name === 'search')
            return _all(_screenRoot(), function(x) { return x.riseToTop === true }, [])[0].field
        if (name === 'message')
            return _all(_screenRoot(), function(x) { return x.label === 'Message' && x.field !== undefined }, [])[0].field
        if (name === 'label')   // BR-669: the label field of InvoicePage's amount screen
            return _all(_screenRoot(), function(x) { return x.objectName === 'invoiceLabelField' }, [])[0].field
        if (name === 'pw1' || name === 'pw2') {
            var label = name === 'pw1' ? 'Password' : 'Password (again)'
            return _all(_screenRoot(), function(x) { return x.label === label && x.echoMode !== undefined
                                                            && x.field !== undefined }, [])[0].field
        }
        return _field().btcfield
    }
    // the field focused, the keyboard opened (every height the zone takes meanwhile recorded), the amount typed
    function _prepare(g) {
        app.log = []
        if (app.confirm !== undefined)
            app.confirm = g.kind === 'popup'
        _reopen()
        var f = _field()
        f.text = ''
        _screenRoot().forceActiveFocus()
        app.kbOpen = false
        app.kbTopOpen = app.kbTopFirst
        tc.wait(400)
        var flick = _flickOf(f)
        var ownMargin = flick ? flick.bottomMargin : null
        _input(g.focus || 'amount').forceActiveFocus()
        tc.wait(50)
        var minOnOpen = _keyboardFreeZone.height
        var sampleOpen = function() { minOnOpen = Math.min(minOnOpen, _keyboardFreeZone.height) }
        _keyboardFreeZone.heightChanged.connect(sampleOpen)
        app.kbOpen = g.keyboard
        tc.wait(400)
        _keyboardFreeZone.heightChanged.disconnect(sampleOpen)
        if (g.pressAtRow) {
            // (BR-627) first the follower idle — its settle timer and its scroll not running, no run of its own
            // deferred: a press landing inside its work defers that run to the lift, and the run (keeping the badge's
            // line in view, keptInViewBelow) would bring the line in by itself — the field's deferred run unmeasured
            for (var w = 0; w < 200 && _followerIdle() !== true; w++)
                tc.wait(5)
            var idle = _followerIdle()
            // (BR-618 fix round 2, review B N4) each character put in through the field's validator, as a key's is,
            // with no turn of the event loop: the press follows the character that shows the badge's line at once, so
            // the line's own run (a timer of the field) can come only after the press began — whatever the clock
            var bf = f.btcfield
            for (var k = 0; k < g.amount.length && f.badgeRowShown !== true; k++)
                bf.insert(bf.cursorPosition, g.amount[k])
            return { ownMargin: ownMargin, minOnOpen: minOnOpen, flick: flick, typed: f.text, followerIdle: idle }
        }
        for (var i = 0; i < (g.amount || '').length; i++)
            tc.keyClick(g.amount[i])
        tc.wait(g.typedWait || 100)
        if (g.taller !== undefined) {   // another keyboard: the open one grows by `taller` dp while the line is shown
            app.kbTopOpen = app.kbTopFirst - g.taller
            tc.wait(600)
        }
        if (g.pause !== undefined) {   // the keyboard closed by itself (the field keeps its focus): the press comes in
            app.kbOpen = false         // the zone's closing pause
            tc.wait(g.pause)
        }
        return { ownMargin: ownMargin, minOnOpen: minOnOpen, flick: flick, typed: f.text }
    }
    function gesture(json) {
        var g = JSON.parse(json)
        var pre = _prepare(g)
        if (g.opening !== undefined) {   // the keyboard opens `opening` ms before the press: the zone still animating
            app.kbOpen = true
            tc.wait(g.opening)
        }
        var b = g.button ? _button(g.button) : null
        var clicks = 0
        var count = function() { clicks++ }
        if (b)
            b.clicked.connect(count)
        var watch = _watch()
        var r = { found: !!b, typed: pre.typed, minOnOpen: pre.minOnOpen, ownMargin: pre.ownMargin,
                  watchEnabled: watch ? watch.enabled : null, state: '' + _keyboardFreeZone.state,
                  zone: _keyboardFreeZone.height,
                  // (track rtl-mirror) the button's own mirroring: the page it stands on is laid out mirrored
                  mirrored: b && b.LayoutMirroring ? b.LayoutMirroring.enabled === true : null,
                  followerIdleAtPress: pre.followerIdle === undefined ? null : pre.followerIdle }
        var p = b ? _mid(b) : null
        var fl = b ? _flickOf(b) : pre.flick
        if (g.kind === 'two') {   // a finger down elsewhere first, then the button's finger; the first lifted
            _touch('press', 4, 20, 1)   // the page's left margin: nothing to tap there
            tc.wait(30)
        }
        if (g.kind === 'background') {
            var t = _all(_screenRoot().parent, function(x) { return x.text === g.title && x.font !== undefined }, [])
            p = _mid(t[0])
        }
        var target = g.kind === 'field' ? _input(g.second) : null
        if (g.kind === 'field') {
            // the second field half hidden at the bottom of the view; `scroll: n`: instead the focused field's top n px
            // above the view (the second field below it in view)
            var ftop = target.mapToItem(fl.contentItem, 0, 0).y
            var vb0 = Math.min(fl.height, _keyboardFreeZone.mapToItem(fl, 0, _keyboardFreeZone.height).y)
            var maxY = Math.max(0, fl.contentHeight + fl.bottomMargin - fl.height)
            fl.contentY = g.scroll !== undefined
                ? Math.min(maxY, _input(g.focus).mapToItem(fl.contentItem, 0, 0).y + g.scroll)
                : Math.max(0, ftop - (vb0 - 20))
            tc.wait(400)
            var vtop = Math.max(0, target.mapToItem(fl, 0, 0).y), vbot = Math.min(vb0, target.mapToItem(fl, 0, target.height).y)
            p = target.mapToItem(app.contentItem, target.width / 2, target.mapFromItem(fl, 0, (vtop + vbot) / 2).y)
            r.firstTopAtPress = _input(g.focus).mapToItem(fl, 0, 0).y
        }
        var ownScroll = _follower.scrollDuration
        if (g.scrollDuration !== undefined)   // the follower's scroll made long for this row: a press lands mid-scroll
            _follower.scrollDuration = g.scrollDuration
        if (g.focusBefore !== undefined) {   // the focus moved to the second field `focusBefore` ms before the press:
            r.contentYAtFocus = fl.contentY  // the follower's / keepInView's run for it is still pending (or moving)
            target.forceActiveFocus()
            if (g.focusBefore === 'moving') {   // until the follower's scroll is seen moving the content
                for (var w = 0; w < 200 && fl.contentY === r.contentYAtFocus; w++)
                    tc.wait(5)
            } else {
                tc.wait(g.focusBefore)
            }
        }
        if (g.at === 'gap')   // the press on the gap above a row of the content: nothing there takes a press or the focus
            p = _gapAbove(g.gapOf ? _input(g.gapOf) : target, fl)
        else if (g.at === 'margin')   // on the content's side margin in the middle of the view: inside the Flickable
            p = _sideMargin(fl)       // whatever its contentY, nothing there takes a press or the focus
        r.y = p.y
        r.contentY = fl ? fl.contentY : null
        r.barShown = _shown('Open Channel...')
        var pressHeights = []   // every height the zone takes from the press to the lift
        var samplePress = function() { pressHeights.push(_keyboardFreeZone.height) }
        // BR-618: the badge's line under the field before the press, and whether the screen keeps it in view (N10)
        try { r.badgeRowAtPress = _field().badgeRowShown === true } catch (e) { r.badgeRowAtPress = null }
        try { var ff = _flickOf(_field())
              r.badgeRowInView = r.badgeRowAtPress && ff ? _inView(_field().badgeRow, ff) : null } catch (e) { }
        // (fix round 1, review B F1) where the field, the badge's line and its pill stand against the part of the view
        // above the keyboard, before the press (and after the lift, below)
        r.badgeGeo = _badgeGeo()
        _touch('press', p.x, p.y, 0, g.kind === 'two' ? 1 : undefined)
        _keyboardFreeZone.heightChanged.connect(samplePress)
        r.atPress = { held: _keyboardFreeZone.held === true, state: '' + _keyboardFreeZone.state,
                      zone: _keyboardFreeZone.height, focusOnButton: b ? b.activeFocus : null,
                      watchEnabled: watch ? watch.enabled : null, targetFocus: target ? target.activeFocus : null }
        if (g.focusOnPress)   // the contrast of the PasswordDialog row: a field that took the focus at the press
            target.forceActiveFocus()
        _follower.scrollDuration = ownScroll   // (the run made after the lift is the product's own)
        if (g.kind === 'two') {
            tc.wait(50)
            _touch('release', 4, 20, 1, 0)
        }
        if (g.kind === 'drag' || g.kind === 'slide') {
            for (var i = 1; i <= 20; i++) {
                tc.wait(8)
                _touch('move', p.x + (g.dx || 0) * i / 20, p.y + (g.dy || 0) * i / 20)
            }
            tc.wait(g.wait)
        } else if (g.kind === 'bound') {
            tc.wait(3450)
            r.zoneBeforeLift = _keyboardFreeZone.height
            r.stateBeforeLift = '' + _keyboardFreeZone.state
        } else {
            if (g.dx) {   // a sideways move past the drag distance first, then the finger still
                for (var k = 1; k <= 8; k++) {
                    tc.wait(8)
                    _touch('move', p.x + g.dx * k / 8, p.y)
                }
                p = Qt.point(p.x + g.dx, p.y)
            }
            tc.wait(g.wait)
            r.movedBy = b ? _mid(b).y - p.y : null
            r.contentYAtWait = fl ? fl.contentY : null
            r.badgeGeoAtWait = _badgeGeo()   // (BR-618 fix round 2: laid out by now; the press may precede the layout)
            r.targetFocusAtWait = target ? target.activeFocus : null
            r.barShownAtWait = _shown('Open Channel...')
            _touch('move', p.x, p.y + 1)
        }
        // while the finger is still down
        _keyboardFreeZone.heightChanged.disconnect(samplePress)
        r.pressHeights = pressHeights
        r.zoneAtLift = _keyboardFreeZone.height
        r.contentYBeforeLift = fl ? fl.contentY : null
        r.focusInViewBeforeLift = fl && app.activeFocusItem ? _inView(app.activeFocusItem, fl) : null
        // every height the zone takes from the lift to 400 ms after it
        var minAfterLift = _keyboardFreeZone.height
        var sample = function() { minAfterLift = Math.min(minAfterLift, _keyboardFreeZone.height) }
        _keyboardFreeZone.heightChanged.connect(sample)
        var end = g.kind === 'drag' || g.kind === 'slide' ? { x: p.x + (g.dx || 0), y: p.y + (g.dy || 0) }
                                                          : { x: p.x, y: p.y + 1 }
        _touch('release', end.x, end.y)
        if (g.kind === 'popup') {   // the click opened a dialog: its button pressed 100 ms after the lift
            tc.wait(100)
            var ok = _button('OK')
            r.okFound = !!ok
            if (!ok) {   // no dialog: the click did not happen (recorded; the cell's assertion says it)
                tc.wait(400)
                _keyboardFreeZone.heightChanged.disconnect(sample)
                r.log = app.log
                return JSON.stringify(r)
            }
            var oks = 0
            var countOk = function() { oks++ }
            ok.clicked.connect(countOk)
            var q = _mid(ok)
            _touch('press', q.x, q.y)
            r.okHeld = _keyboardFreeZone.held === true
            tc.wait(300)
            r.okMovedBy = _mid(ok).y - q.y
            _touch('move', q.x, q.y + 1)
            _touch('release', q.x, q.y + 1)
            ok.clicked.disconnect(countOk)
            r.oks = oks
        }
        tc.wait(400)
        _keyboardFreeZone.heightChanged.disconnect(sample)
        r.minAfterLift = minAfterLift
        r.zoneAfter = _keyboardFreeZone.height
        r.stateAfter = '' + _keyboardFreeZone.state
        r.kbOpenAfter = app.kbOpen
        // (an accepted dialog is gone by now: what it held is read only while it lives)
        try { r.contentYAfterLift = fl ? fl.contentY : null } catch (e) { r.contentYAfterLift = null }
        r.badgeGeoAfter = _badgeGeo()
        try { if (b) b.clicked.disconnect(count) } catch (e) { }
        r.clicks = clicks
        // BR-618 (track amount-btc): the amount field afterwards (gone with an accepted dialog)
        try { r.fieldText = _field().text; r.fieldFocus = _field().btcfield.activeFocus } catch (e) { r.fieldText = null }
        if (target) {   // the second field: focused, and in view
            tc.wait(400)
            var vb = Math.min(fl.height, _keyboardFreeZone.mapToItem(fl, 0, _keyboardFreeZone.height).y)
            var tb = target.mapToItem(fl, 0, target.height).y
            r.second = { focus: target.activeFocus, bottomInView: tb <= vb + 0.5,
                         top: target.mapToItem(fl, 0, 0).y >= -0.5, contentY: fl.contentY }
            r.lineInView = _lineInView(fl, vb)
        }
        tc.wait(200)
        try { r.marginAfter = pre.flick ? pre.flick.bottomMargin : null } catch (e) { r.marginAfter = null }
        r.log = app.log
        return JSON.stringify(r)
    }
'''

_SCENE = r'''
ApplicationWindow {
    id: app
    width: %WIDTH%
    height: %HEIGHT%
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: %NAV%
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: _keyboardFreeZone
''' + _ZONE + r'''
%SCREEN%
''' + _GESTURES + r'''
    function _lineInView(fl, vb) { return null }
}
'''

_INVOICE = r'''
    // a copy of main.qml's column: the page in the stack's place, the navigation-bar strip below it reading the zone's
    // state; no header in this scene
    ColumnLayout {
        width: parent.width
        height: _keyboardFreeZone.height
        spacing: 0
        InvoicePage {
            id: page
            Layout.fillWidth: true
            Layout.fillHeight: true
            invoice: standInInvoice
            Component.onCompleted: _editmode = true
            // PaymentFlow's entry: records the amount it is handed; with `confirm` it opens a stand-in confirmation
            flow: QtObject {
                function doPay(p, inv) {
                    app.log = app.log.concat([['doPay', inv.amountOverride.satsInt]])
                    if (app.confirm)
                        confirmComponent.createObject(app).open()
                }
            }
        }
        Item {
            visible: app.navigationBarHeight > 0 && _keyboardFreeZone.state != 'visible'
            Layout.fillWidth: true
            Layout.preferredHeight: app.navigationBarHeight
        }
    }
    property bool confirm: false
    Component {
        id: confirmComponent
        M3Dialog {
            title: 'Confirm'
            text: 'Pay?'
            buttons: [ M3Button { text: 'OK'; onClicked: app.log = app.log.concat([['ok']]) } ]
            onClosed: destroy()
        }
    }
    function _screenRoot() { return page }
    function _field() {
        return _all(page, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() { }
'''

# BR-669 (track send-outcome plan v2 D8): the same page, PaymentFlow's recorder also taking the page's label (what
# payOnchain hands the payment window)
_DOPAY = "app.log = app.log.concat([['doPay', inv.amountOverride.satsInt]])"
assert _INVOICE.count(_DOPAY) == 1
_INVOICE_LABEL = _INVOICE.replace(_DOPAY, "app.log = app.log.concat([['doPay', inv.amountOverride.satsInt, p.takeLabel()]])")

_OPEN_CHANNEL = r'''
    OpenChannelDialog { id: dialog; Component.onCompleted: open() }
    function _screenRoot() { return dialog.contentItem }
    function _field() {
        return _all(dialog.contentItem, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() { }
'''

# BR-618 (fix round 1, review B F1): the REAL LnurlPayPage (BR-676; the LnurlPayDialog before) over the stand-in of its
# object (tests/qml/lnurl_pay_scene.py: its «Pay...» records the amount the page handed the object) laid out as main.qml's
# column, and the REAL LnurlWithdrawDialog over stand-in details (its «Receive» records the sats it asks for); the amounts
# of the ranges by hand
_LNURL_PAY = r'''
    ColumnLayout {
        width: parent.width
        height: _keyboardFreeZone.height
        spacing: 0
        LnurlPayPage {
            id: page
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
        Item {
            visible: app.navigationBarHeight > 0 && _keyboardFreeZone.state != 'visible'
            Layout.fillWidth: true
            Layout.preferredHeight: app.navigationBarHeight
        }
    }
    function _screenRoot() { return page }
    function _field() {
        return _all(page, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() { }
'''


def _lnurl_pay_stub(script):
    """BR-676: the scene script with the stand-in of the LNURL-pay page's object, «Pay» on while the typed amount is above 0"""
    from .lnurl_pay_scene import with_stub
    script = with_stub(script)
    assert script.count("canPay=False, state") == 1
    return script.replace("canPay=False, state", "canPay='amount', state")

_LNURL_WITHDRAW = r'''
    QtObject {
        id: standInDetails
        property var lnurlData: ({ 'min_withdrawable_sat': 1000, 'max_withdrawable_sat': 500000,
                                   'service_host': 'example.org', 'default_description': 'test' })
        property bool busy: false
        function lnurlRequestWithdrawal(sats, window) { app.log = app.log.concat([['withdraw', sats]]) }
    }
    LnurlWithdrawDialog { id: dialog; requestDetails: standInDetails; Component.onCompleted: open() }
    function _screenRoot() { return dialog.contentItem }
    function _field() {
        return _all(dialog.contentItem, function(x) { return x.btcfield !== undefined && x.textAsSats !== undefined }, [])[0]
    }
    function _reopen() { }
'''

# PasswordDialog with its two fields (a new password): its own rule scrolls on a field's focus, not held (review A F3)
_PASSWORD = r'''
    PasswordDialog { id: dialog; confirmPassword: true; Component.onCompleted: open() }
    function _screenRoot() { return dialog.contentItem }
    function _field() {
        return _all(dialog.contentItem, function(x) { return x.label === 'Password' && x.echoMode !== undefined
                                                             && x.field !== undefined }, [])[0]
    }
    function _reopen() { }
'''


def run(screen, gestures, height=HEIGHT, free=FREE, comma=False, rtl=False, sat=False, stub=None):
    text = (_SCENE.replace('%SCREEN%', screen).replace('%WIDTH%', str(WIDTH)).replace('%HEIGHT%', str(height))
            .replace('%FREE%', str(free)).replace('%NAV%', str(NAV)).replace('%STATUS%', str(STATUS)))
    if rtl:
        # (track rtl-mirror) the window's mirroring, cut out of main.qml as text (linter part)
        from .explain_money_scene import mirror_from_main_qml
        text = text.replace('    visible: true\n', '    visible: true\n' + mirror_from_main_qml() + '\n', 1)
    f = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        f.write(text)
        f.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': 100, 'phone': 1.0, 'ru': [], 'gestures': gestures, 'max_sats': 0}
        script = _swipe_script(comma, rtl, sat)
        if stub is not None:
            script = stub(script)
        proc = subprocess.run([sys.executable, '-c', script, M3, f.name, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    finally:
        os.unlink(f.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    print('KEYBOARD-TAP', screen.strip().split('\n')[0][:60], json.dumps(out['results']))
    return out['results']


# Create Invoice through test_amounts_tile's driver (mode 'receive'): its `amounts` are the gestures, run by the scene's
# setAmount; the driver reads state() after each one
_RECEIVE_SCENE = r'''import QtTest
ApplicationWindow {
    id: app
    width: %WIDTH%
    height: %HEIGHT%
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
%COMMON%
''' + _ZONE + r'''
%HELPERS%
    property var dlg: null
    property var last: ({})
    Component { id: dialogComponent; ReceiveRequestDialog { } }
    function _reopen() {
        if (dlg && dlg.opened)
            return
        var d = dialogComponent.createObject(app, { })
        d.accepted.connect(function() {
            app.log = app.log.concat([['accepted', fieldOf(d.contentItem).textAsSats.satsInt, d.isLightning]])
        })
        dlg = d
        d.open()
        tc.wait(400)
    }
    function openReceive() { _reopen() }
    function closeDialog() { app.kbOpen = false; if (dlg && dlg.opened) dlg.close(); dlg = null }
    function setAmount(json) { last = JSON.parse(gesture(json)) }
    function state() { return JSON.stringify(last) }
    function _screenRoot() { return dlg.contentItem }
    function _field() { return fieldOf(dlg.contentItem) }
    function _lineInView(fl, vb) {
        var line = find(fl, 'amountLimitReceive')
        return line ? line.mapToItem(fl, 0, line.height).y <= vb + 0.5 : null
    }
''' + _GESTURES + r'''
}
'''


def run_receive(gestures, free=FREE):
    from .test_amounts_tile import _run, _COMMON, _HELPERS
    common = _COMMON
    for old, new in (
            ("    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; "
             "property string state: 'hidden' }", '    property Item keyboardFreeZone: _keyboardFreeZone'),
            ('    property int navigationBarHeight: 0', '    property int navigationBarHeight: %d' % NAV),
            ('    property var log: []\n', '')):   # (the gestures' own log)
        assert common.count(old) == 1, old
        common = common.replace(old, new)
    scene = (_RECEIVE_SCENE.replace('%COMMON%', common).replace('%HELPERS%', _HELPERS).replace('%WIDTH%', str(WIDTH))
             .replace('%HEIGHT%', str(HEIGHT)).replace('%FREE%', str(free)).replace('%STATUS%', str(STATUS)))
    keys = [json.dumps(g) for g in gestures]
    assert len(set(keys)) == len(keys), 'a repeated gesture: the driver keys its results by the gesture'
    out = _run('receive', scene, setting=100, wallets={'ln': [0, 350_000, True]}, fx=(False, False),
               jobs=[dict(wallet='ln', fx=(False, False), amounts=keys)])
    assert out['pythonErrors'] == [], out['pythonErrors']
    results = [out['jobs'][0][k] for k in keys]
    print('KEYBOARD-TAP Receive', json.dumps(results))
    return results


def tap(button, amount='', keyboard=True, wait=300, **kw):
    return dict(kind=kw.pop('kind', 'tap'), button=button, amount=amount, keyboard=keyboard, wait=wait, **kw)


class TestOneTap(unittest.TestCase):
    """K1-K4, K8, K11-K13 on the three screens of the order"""

    @classmethod
    def setUpClass(cls):
        cls.invoice = run(_INVOICE, [tap('Pay...', '0.0015'), tap('Pay...', '0.0015', keyboard=False),
                                     tap('Pay...', '0.0015', pause=100), tap('Pay...', '0.0015', wait=900)])
        cls.channel = run(_OPEN_CHANNEL, [tap('Suggest a node', '0.003'), tap('Open Channel...', '0.003'),
                                          tap('Suggest a node', '0.003', keyboard=False),
                                          tap('Open Channel...', '0.003', keyboard=False)],
                          height=TALL, free=TALL_FREE)
        cls.channel733 = run(_OPEN_CHANNEL, [tap('Suggest a node', '0.003')])
        cls.receive = run_receive([tap('Lightning', '150000'), tap('Onchain', '150000'),
                                   tap('Lightning', '150000', keyboard=False), tap('Lightning', '150000', pause=100)])

    def test_k1_pay(self):
        r = self.invoice[0]
        self.assertEqual(([['doPay', 150000]], 0, True), (r['log'], r['movedBy'], r['atPress']['held']), r)
        # afterwards: the keyboard closed, the zone (and the page) at the window
        self.assertEqual((False, '', HEIGHT), (r['kbOpenAfter'], r['stateAfter'], r['zoneAfter']), r)

    def test_k2_create_invoice(self):
        got = [(r['log'], r['movedBy']) for r in self.receive[:2]]
        self.assertEqual([([['accepted', 150000, True]], 0), ([['accepted', 150000, False]], 0)], got, self.receive[:2])

    def test_k3_open_channel(self):
        got = [(r['calls'], r['movedBy']) for r in self.channel[:2]]
        self.assertEqual([([['suggestPeer', 300000]], 0), ([['openChannel', 300000]], 0)], got, self.channel[:2])

    def test_k4_without_the_keyboard_as_today(self):
        rows = [self.invoice[1], self.channel[2], self.channel[3], self.receive[2]]
        got = [(r['log'] or r.get('calls'), r['atPress']['held'], r['watchEnabled']) for r in rows]
        self.assertEqual([([['doPay', 150000]], False, False), ([['suggestPeer', 300000]], False, False),
                          ([['openChannel', 300000]], False, False), ([['accepted', 150000, True]], False, False)],
                         got, rows)

    def test_k8_a_long_press(self):
        r = self.invoice[3]
        self.assertEqual(([['doPay', 150000]], 0), (r['log'], r['movedBy']), r)

    def test_k11_the_follower_gives_its_room_back(self):
        r = self.channel733[0]
        self.assertEqual([['suggestPeer', 300000]], r['calls'], r)
        self.assertEqual(r['ownMargin'], r['marginAfter'], r)

    def test_k12_no_dip(self):
        held = [r for r in self.invoice + self.channel + self.receive if r['atPress']['held']]
        got = [(r['minAfterLift'] >= r['atPress']['zone'] - 0.5, r['zoneAfter']) for r in held]
        self.assertEqual([(True, HEIGHT)] * 3 + [(True, TALL)] * 2 + [(True, HEIGHT)] * 3, got, held)
        # the opening: never below the open zone
        opened = ([x['minOnOpen'] >= FREE - 0.5 for x in self.invoice + self.receive if x['zone'] < HEIGHT]
                  + [x['minOnOpen'] >= TALL_FREE - 0.5 for x in self.channel[:2]])
        self.assertEqual([True] * 8, opened)

    def test_k13_a_press_in_the_closing_pause(self):
        got = [(r['atPress']['state'], r['log'], r['movedBy']) for r in (self.invoice[2], self.receive[3])]
        self.assertEqual([('closing', [['doPay', 150000]], 0), ('closing', [['accepted', 150000, True]], 0)], got)


class TestOneTapOnACommaLanguage(unittest.TestCase):
    """BR-383 (track decimal-sign, plan v1 V21): K1 on a language with the decimal comma — «0,0015» typed with the
    keyboard open, «Pay...» pressed once: one action on 0.0015 BTC = 150 000 sat, the button not moved (the stand-in
    Config of _COMMA_CONFIG; the field is the real one)"""

    @classmethod
    def setUpClass(cls):
        cls.invoice = run(_INVOICE, [tap('Pay...', '0,0015')], comma=True)

    def test_k1_pay_with_the_comma(self):
        r = self.invoice[0]
        self.assertEqual(([['doPay', 150000]], 0, True), (r['log'], r['movedBy'], r['atPress']['held']), r)


class TestOneTapMirrored(unittest.TestCase):
    """BR-138 (track rtl-mirror; the brief's «Механизм клавиатуры» cell for a mirrored screen): K1 on the mirrored app
    (Arabic, Persian) — the amount typed with the keyboard open, «Pay...» pressed once: one action on the typed amount,
    the button not moved; the screen is the real InvoicePage in a window that carries main.qml's mirroring — its two
    LayoutMirroring lines cut out of main.qml as text: a linter part — and the Pay button reads itself mirrored"""

    @classmethod
    def setUpClass(cls):
        cls.invoice = run(_INVOICE, [tap('Pay...', '0.0015')], rtl=True)

    def test_k1_pay_mirrored(self):
        r = self.invoice[0]
        self.assertIs(True, r['mirrored'], r)   # (fix round 1, review B F3) the page is mirrored
        self.assertEqual(([['doPay', 150000]], 0, True), (r['log'], r['movedBy'], r['atPress']['held']), r)
        self.assertEqual((False, '', HEIGHT), (r['kbOpenAfter'], r['stateAfter'], r['zoneAfter']), r)


class TestGestures(unittest.TestCase):
    """K5-K7, K9, K10, K14, K15, K17 (Open Channel and Pay), K6 and K16 (Create Invoice)"""

    @classmethod
    def setUpClass(cls):
        cls.channel = run(_OPEN_CHANNEL, [
            tap('Suggest a node', '0.003', kind='drag', dy=300),
            tap('Suggest a node', '0.003', kind='slide', dx=150),
            tap('Max', focus='search')], height=TALL, free=TALL_FREE)
        cls.channel733 = run(_OPEN_CHANNEL, [tap(None, focus='search', kind='field', second='amount')])
        cls.invoice = run(_INVOICE, [tap('Pay...', '0.0015', kind='two'), tap('Pay...', '0.0015', kind='bound'),
                                     tap('Pay...', '0.0015', kind='popup')])
        cls.receive = run_receive([tap(None, '150000', kind='background', title='Create Invoice'),
                                   tap(None, focus='message', kind='field', second='amount', scroll=30)], free=300)

    def test_k5_a_drag_scrolls_and_does_not_tap(self):
        # read while the finger is still down (after the lift the keyboard is gone and the content fits the window): the
        # 300 px down-drag is longer than the way to the content's top, which it reaches (StopAtBounds)
        # (held, and the zone still at the open height: a broken hold lets the zone grow and the content fit — also 0)
        r = self.channel[0]
        self.assertEqual(([], 0, True, TALL_FREE),
                         (r['calls'], r['contentYBeforeLift'], r['atPress']['held'], r['zoneAtLift']), r)

    def test_k6_the_empty_background_closes_the_keyboard(self):
        r = self.receive[0]
        self.assertEqual(([], False), (r['log'], r['kbOpenAfter']), r)

    def test_k7_a_press_slid_off_the_button(self):
        r = self.channel[1]
        self.assertEqual(([], TALL, ''), (r['calls'], r['zoneAfter'], r['stateAfter']), r)

    def test_k9_a_second_finger_lifted_first(self):
        r = self.invoice[0]
        self.assertEqual(([['doPay', 150000]], 0), (r['log'], r['movedBy']), r)

    def test_k10_the_hold_has_a_bound(self):
        r = self.invoice[1]
        self.assertEqual((True, HEIGHT, ''), (r['atPress']['held'], r['zoneBeforeLift'], r['stateBeforeLift']), r)

    def test_k14_the_search_bar_stays_hidden_under_the_press(self):
        r = self.channel[2]
        # (with the search risen to the top of the view, the button under the finger is «Max», below the search)
        self.assertEqual(([['updateMaxAmount']], False, False, 0),
                         (r['calls'], r['barShown'], r['barShownAtWait'], r['movedBy']), r)

    def test_k15_field_to_field_follower(self):
        r = self.channel733[0]
        self.assertEqual((True, r['contentY']), (r['atPress']['held'], r['contentYAtWait']), r)
        self.assertEqual({'focus': True, 'bottomInView': True, 'top': True},
                         {k: r['second'][k] for k in ('focus', 'bottomInView', 'top')}, r)
        self.assertNotEqual(r['contentY'], r['second']['contentY'], r)   # E5: the follower had to scroll it

    def test_k16_field_to_field_keep_in_view(self):
        r = self.receive[1]
        self.assertEqual((True, r['contentY']), (r['atPress']['held'], r['contentYAtWait']), r)
        self.assertEqual(({'focus': True, 'bottomInView': True, 'top': True}, True),
                         ({k: r['second'][k] for k in ('focus', 'bottomInView', 'top')}, r['lineInView']), r)
        # E5: while the finger is down, the focused message stands partly above the view's margin (16 above it): a
        # keepInView run then would have scrolled it back under the finger
        self.assertEqual(True, r['firstTopAtPress'] < 16, r)

    def test_k17_a_dialog_the_click_opened(self):
        r = self.invoice[2]
        self.assertEqual(([['doPay', 150000], ['ok']], True, True, 0, 1),
                         (r['log'], r['okFound'], r.get('okHeld'), round(r.get('okMovedBy', 99)), r.get('oks')), r)


class TestTheHoldDefers(unittest.TestCase):
    """Fix round 1 (review A F1-F3, review B 1): what the hold does to the screens' own scrolling.
    - K18 a press that moves no focus (a drag of the content from the gap above the focused amount, down past the
      content's top, the keyboard open) leaves the content where the finger put it: still at its top after the lift
      (the follower on Open Channel, keepInView on Create Invoice).
    - K19 a press on a half-hidden second field that slides sideways past the drag distance (Qt then hands the press
      to the field during the hold, so the focus moves while the zone is held): nothing moves while the finger is down;
      after the lift the second field is brought into view (the run the hold deferred).
    - K20 the focus moved to a half-hidden second field a moment before a press that moves no focus (Open Channel: on
      the content's side margin; Create Invoice: on the gap above that field) — the follower's / keepInView's run still
      pending, or (Open Channel) the press made as soon as the follower's scroll is seen moving (for that row the
      scene's follower scrolls slowly, so the press lands mid-scroll; its own duration is back after the press):
      nothing moves while the finger is down; after the lift the run is made and the field is in view.
    - K21 a press while the zone is still opening (the keyboard rectangle came a moment before): at the lift the zone
      is at the height the press found (the opening runs on under the finger and comes back there), so Pay pressed
      then still acts once on the typed amount; after a press that moved no focus the zone takes the open height.
    - K22 PasswordDialog (two fields, its own rule scrolls on a field's focus): a press on the half-hidden second field
      moves no focus and no content while the finger is down (the premise of the report's closure for its scrolls);
      the contrast row — the field given the focus at the press — shows the scene sees that scroll.
    - K23 K18's drag again, last in the same scenes, after rows whose holds deferred a run (made at their lifts): the
      content still stays where the finger put it (a deferred run's mark is cleared when the run is made)."""

    @classmethod
    def setUpClass(cls):
        two = dict(kind='field', second='amount')
        cls.channel = run(_OPEN_CHANNEL, [
            tap(None, '0.003', kind='drag', at='gap', gapOf='amount', dy=400),
            tap(None, focus='search', dx=40, wait=400, **two),
            tap(None, '0.003', kind='field', second='search', focusBefore=50, at='margin'),
            tap(None, '0.003', kind='field', second='search', focusBefore='moving', at='margin', scrollDuration=2000),
            tap(None, '0.003', keyboard=False, opening=50, at='gap', gapOf='search'),
            tap(None, '0.003', kind='drag', at='gap', gapOf='amount', dy=400, again=True)])
        cls.invoice = run(_INVOICE, [tap('Pay...', '0.0015', keyboard=False, opening=50)])
        cls.receive = run_receive([
            tap(None, '150000', kind='drag', at='gap', gapOf='amount', dy=300),
            tap(None, focus='message', dx=40, wait=400, **two),
            tap(None, focus='message', focusBefore=50, at='gap', **two),
            # (`again`: read by nobody — the driver keys its results by the gesture, and this one repeats row 0)
            tap(None, '150000', kind='drag', at='gap', gapOf='amount', dy=300, again=True)], free=300)
        cls.password = run(_PASSWORD, [tap(None, focus='pw1', kind='field', second='pw2'),
                                       tap(None, focus='pw1', kind='field', second='pw2', focusOnPress=True)],
                           free=300)

    def test_k18_a_drag_by_hand_stays(self):
        got = [(r['atPress']['held'], r['focusInViewBeforeLift'], r['contentYBeforeLift'], r['contentYAfterLift'],
                r['kbOpenAfter'], r['log'] or r.get('calls', [])) for r in (self.channel[0], self.receive[0])]
        self.assertEqual([(True, False, 0, 0, True, [])] * 2, got, (self.channel[0], self.receive[0]))

    def _second_in_view(self, r):
        return {k: r['second'][k] for k in ('focus', 'bottomInView', 'top')}

    def test_k19_a_sideways_move_hands_the_press_to_the_field(self):
        for r in (self.channel[1], self.receive[1]):
            # the focus moved during the hold; nothing moved under the finger
            self.assertEqual((True, True, r['contentY']), (r['atPress']['held'], r['targetFocusAtWait'],
                                                           r['contentYAtWait']), r)
            self.assertEqual({'focus': True, 'bottomInView': True, 'top': True}, self._second_in_view(r), r)
            self.assertNotEqual(r['contentY'], r['second']['contentY'], r)
        self.assertEqual(True, self.receive[1]['lineInView'], self.receive[1])

    def test_k20_a_run_pending_at_the_press_waits_for_the_lift(self):
        # per row: held, the second field focused at the press, how far the content moved while the finger was down
        # (0), the second field in view after the lift, the content moved after the lift (the deferred run made), and
        # the state the row is about — the content had already moved between the focus and the press: no (50 ms after
        # the focus: the run still pending) / yes (the follower's scroll moving at the press)
        rows = (self.channel[2], self.channel[3], self.receive[2])
        got = [(r['atPress']['held'], r['atPress']['targetFocus'], r['contentYAtWait'] - r['contentY'],
                self._second_in_view(r), r['second']['contentY'] != r['contentY'], r['contentYAtFocus'] != r['contentY'])
               for r in rows]
        seen = {'focus': True, 'bottomInView': True, 'top': True}
        self.assertEqual([(True, True, 0, seen, True, False), (True, True, 0, seen, True, True),
                          (True, True, 0, seen, True, False)], got, rows)

    def test_k21_a_press_while_the_zone_opens(self):
        # the press came while the zone was still between the window and the open zone; at the lift the zone is where
        # the press found it (the opening may run on under the finger, it comes back there), so Pay gets its one tap
        pay, gap = self.invoice[0], self.channel[4]
        got = [(r['atPress']['held'], r['atPress']['state'], FREE + 0.5 < r['zone'] < HEIGHT - 0.5,
                abs(r['zoneAtLift'] - r['zone']) < 0.5) for r in (pay, gap)]
        self.assertEqual([(True, 'visible', True, True)] * 2, got, (pay, gap))
        self.assertEqual(([['doPay', 150000]], 0), (pay['log'], pay['movedBy']), pay)
        # the press on the gap moved no focus: the keyboard stays, the zone then takes the open height
        self.assertEqual((True, FREE), (gap['kbOpenAfter'], gap['zoneAfter']), gap)

    def test_k22_password_dialog_the_field_takes_the_focus_at_the_lift(self):
        r, contrast = self.password
        self.assertEqual((True, False, r['contentY']),
                         (r['atPress']['held'], r['targetFocusAtWait'], r['contentYAtWait']), r)
        self.assertEqual(True, r['second']['focus'], r)
        self.assertEqual((True, True), (contrast['targetFocusAtWait'], contrast['contentYAtWait'] != contrast['contentY']),
                         contrast)


    def test_k23_a_hold_after_deferring_ones_starts_nothing(self):
        # K18's drag again, after the rows above it in the same scene deferred runs and had them made at their lifts:
        # the mark of a deferred run is gone once the run is made, so this hold (which deferred nothing) starts nothing
        rows = (self.channel[5], self.receive[3])
        got = [(r['atPress']['held'], r['focusInViewBeforeLift'], r['contentYBeforeLift'], r['contentYAfterLift'],
                r['kbOpenAfter'], r['log'] or r.get('calls', [])) for r in rows]
        self.assertEqual([(True, False, 0, 0, True, [])] * 2, got, rows)

class TestTheBadge(unittest.TestCase):
    """K24, K25 (BR-618, track amount-btc): the badge of bitcoins typed into the sat field (expected values by hand:
    0.0015 BTC = 150 000 sat; the badge's text «= 150 000 sat» with the app's no-break group space)"""

    @classmethod
    def setUpClass(cls):
        cls.receive = run_receive([tap('= 150\u00a0000 sat', '0.0015'), tap('Lightning', '0.00150000', typedWait=400)])
        cls.channel = run(_OPEN_CHANNEL, [tap('Open Channel...', '0.0015')], height=TALL, free=TALL_FREE, sat=True)

    def test_k24_one_tap_on_the_badge(self):
        r = self.receive[0]
        self.assertEqual((True, 1, 0, [], '150000', True, True),
                         (r['found'], r['clicks'], r['movedBy'], r['log'], r['fieldText'], r['fieldFocus'],
                          r['kbOpenAfter']), r)

    def test_k25_a_button_pressed_while_the_badge_is_below(self):
        r = self.receive[1]
        self.assertEqual((True, [['accepted', 150000, True]], 0, True),
                         (r['badgeRowAtPress'], r['log'], r['movedBy'], r['atPress']['held']), r)

    def test_w6_open_channel_with_bitcoins_typed(self):
        # plan v2 W6: «0.0015» typed into Open Channel's sat field, «Open Channel...» pressed with the keyboard open
        r = self.channel[0]
        self.assertEqual(([['openChannel', 150000]], 0), (r['calls'], r['movedBy']), r)

    def test_f17_the_badge_line_is_kept_in_view(self):
        # plan v2 N10: the line appeared while typing; Create Invoice's keepInView brought it above the keyboard
        self.assertEqual(True, self.receive[1]['badgeRowInView'], self.receive[1])


class TestTheBadgeLineInView(unittest.TestCase):
    """BR-618 (fix round 1, review A F8 + review B F1, plan v2 N10): the four screens M3KeyboardFollower keeps above the
    keyboard — InvoicePage, Open Channel (the emulator's window and the taller one), LnurlPay (the page, BR-676),
    LnurlWithdraw — with the
    stand-in Config in sat: «0.00150000» typed key by key with the keyboard open (ten glyphs: the badge does not fit
    beside the digits, it stands on the line under the field). Before the press, in the coordinates of the field's
    Flickable: the line is shown, the badge's pill and the whole line stand between the view's top and the bottom of
    the part above the keyboard, the field's top in view (expected by hand: inside [0, the visible bottom], 0.5 px for
    the rounding). Then the screen's button pressed with the keyboard open: one action with 0.0015 BTC = 150 000 sat
    (by hand), the button moved 0. And the keyboard rule (BR-427): on Open Channel a press held on the content's margin
    comes at once after the character that shows the line (no turn of the event loop between them: the line's own run
    comes inside the press whatever the clock; fix round 2, review B N4) — while the finger is down nothing moves, after
    the lift the line is in view.
    Fix round 2 (review B N1): the line shown, the keyboard opens AGAIN («Back» closed it, the field kept its focus, a
    tap on the field opens it: Open Channel in the taller window, LnurlWithdraw) or grows by 40 dp (another keyboard:
    Open Channel, LnurlWithdraw) — the line and its pill still stand above the keyboard before the press, the field's
    top in view; one action with 150 000 sat. And without an on-screen keyboard (a hardware keyboard, a paste after
    «Back»: no hold) the line appearing below the view moves nothing, also not under a finger held on the page (the
    window as short as the part above the keyboard, so that the line stands below the view; review B's predicted break
    of M3AmountField's guard «no on-screen keyboard»)."""

    TYPED = '0.00150000'
    # BR-676: the LNURL-pay page is wider than its window was: ten glyphs keep the badge inside its field; twelve bring
    # the line
    TYPED_HERE = {'lnurlPay': '21.00150000'}

    @classmethod
    def setUpClass(cls):
        t = cls.TYPED
        cls.rows = {
            'invoice': run(_INVOICE, [tap('Pay...', t, typedWait=400)], sat=True)[0],
            'channel': run(_OPEN_CHANNEL, [tap('Open Channel...', t, typedWait=400)], sat=True)[0],
            'channelTall': run(_OPEN_CHANNEL, [tap('Open Channel...', t, typedWait=400)], height=TALL, free=TALL_FREE,
                               sat=True)[0],
            'lnurlPay': run(_LNURL_PAY, [tap('Pay...', cls.TYPED_HERE['lnurlPay'], typedWait=400)], sat=True,
                            stub=_lnurl_pay_stub)[0],
            'lnurlWithdraw': run(_LNURL_WITHDRAW, [tap('Receive', t, typedWait=400)], sat=True)[0],
        }
        # a press on the content's side margin (nothing there takes a press or the focus) at once after the character
        # that shows the line, held 400 ms: the line's run (150 ms) falls inside the hold
        cls.held = run(_OPEN_CHANNEL, [tap(None, t, pressAtRow=True, at='margin', wait=400)], sat=True)[0]
        # (fix round 2, review B N1) the keyboard opens again while the line is shown (`pause`: it closed by itself,
        # the field keeping its focus; `opening`: it opens again before the press), or it grows (`taller`)
        again = dict(typedWait=400, pause=600, opening=600)
        cls.again = {
            'channelTall': run(_OPEN_CHANNEL, [tap('Open Channel...', t, **again)], height=TALL, free=TALL_FREE,
                               sat=True)[0],
            'lnurlWithdraw': None, 'lnurlWithdrawTaller': None,
            'channelTaller': run(_OPEN_CHANNEL, [tap('Open Channel...', t, typedWait=400, taller=40)], sat=True)[0],
        }
        cls.again['lnurlWithdraw'], cls.again['lnurlWithdrawTaller'] = run(
            _LNURL_WITHDRAW, [tap('Receive', t, **again), tap('Receive', t, typedWait=400, taller=40)], sat=True)
        # without the on-screen keyboard: the press on the margin at once after the line appears, held 400 ms
        cls.noKeyboard = run(_OPEN_CHANNEL, [tap(None, t, keyboard=False, pressAtRow=True, at='margin', wait=400)],
                             height=FREE, sat=True)[0]

    def test_the_line_is_in_view(self):
        for name, r in self.rows.items():
            g = r['badgeGeo']
            with self.subTest(screen=name):
                self.assertEqual((True, self.TYPED_HERE.get(name, self.TYPED)), (r['badgeRowAtPress'], r['typed']), r)
                self.assertIsInstance(g, dict, r)
                self.assertGreaterEqual(g['fieldTop'], -0.5, g)
                self.assertGreaterEqual(g['pillTop'], -0.5, g)
                self.assertLessEqual(g['pillBottom'], g['vb'] + 0.5, g)
                self.assertLessEqual(g['rowBottom'], g['vb'] + 0.5, g)

    def test_a_run_inside_a_hold_waits_for_the_lift(self):
        # BR-427 (the keyboard rule): the line shown at the press, the press held, and while the finger is down (laid
        # out by then) its pill still below the view (the run had work to do); nothing moves while the finger is down;
        # after the lift the deferred run brings the pill and the line into view, the field's top still in view.
        # (BR-627) the follower idle when the characters went in: no run of its own after the lift brings the line in
        r = self.held
        g, after = r['badgeGeoAtWait'], r['badgeGeoAfter']
        self.assertIs(True, r['followerIdleAtPress'], r)
        self.assertEqual((True, True, True), (r['badgeRowAtPress'], r['atPress']['held'], g['pillBottom'] > g['vb'] + 0.5),
                         r)
        self.assertEqual(r['contentY'], r['contentYAtWait'], r)
        self.assertEqual((True, True, True, True),
                         (after['shown'], after['fieldTop'] >= -0.5, after['pillBottom'] <= after['vb'] + 0.5,
                          after['rowBottom'] <= after['vb'] + 0.5), after)
        self.assertNotEqual(r['contentY'], r['contentYAfterLift'], r)

    def test_the_line_stays_in_view_when_the_keyboard_opens_again_or_grows(self):
        # (fix round 2, review B N1) before the press, in the coordinates of the field's Flickable: the line still
        # shown, its pill and the whole line above the keyboard, the field's top in view (0.5 px for the rounding);
        # the keyboard open (state 'visible') and, for `taller`, 40 dp higher than the scene's (by hand)
        for name, r in self.again.items():
            g = r['badgeGeo']
            with self.subTest(screen=name):
                self.assertEqual((True, self.TYPED, 'visible'), (r['badgeRowAtPress'], r['typed'], r['state']), r)
                self.assertIsInstance(g, dict, r)
                self.assertGreaterEqual(g['fieldTop'], -0.5, g)
                self.assertLessEqual(g['pillBottom'], g['vb'] + 0.5, g)
                self.assertLessEqual(g['rowBottom'], g['vb'] + 0.5, g)
        self.assertEqual((FREE - 40, FREE - 40), (self.again['channelTaller']['zone'],
                                                  self.again['lnurlWithdrawTaller']['zone']))
        want = {'channelTall': ('calls', [['openChannel', 150000]]), 'channelTaller': ('calls', [['openChannel', 150000]]),
                'lnurlWithdraw': ('log', [['withdraw', 150000]]), 'lnurlWithdrawTaller': ('log', [['withdraw', 150000]])}
        for name, r in self.again.items():
            key, action = want[name]
            with self.subTest(screen=name, action=True):
                self.assertEqual((action, 0, True), (r[key], r['movedBy'], r['atPress']['held']), r)

    def test_without_the_keyboard_nothing_moves(self):
        # (fix round 2, review B's predicted break) no on-screen keyboard: no hold; the line shown and, while the finger
        # is down (laid out), its pill below the view — the content is not moved under the finger, nor after the lift
        r = self.noKeyboard
        g = r['badgeGeoAtWait']
        self.assertEqual((True, False, True), (r['badgeRowAtPress'], r['atPress']['held'], g['pillBottom'] > g['vb'] + 0.5),
                         r)
        self.assertEqual((r['contentY'], r['contentY']), (r['contentYAtWait'], r['contentYAfterLift']), r)

    def test_one_action_with_the_bitcoins(self):
        want = {'invoice': ('log', [['doPay', 150000]]), 'channel': ('calls', [['openChannel', 150000]]),
                'channelTall': ('calls', [['openChannel', 150000]]),
                'lnurlPay': ('calls', [['pay', 2100150000]]), 'lnurlWithdraw': ('log', [['withdraw', 150000]])}
        for name, r in self.rows.items():
            key, action = want[name]
            with self.subTest(screen=name):
                self.assertEqual((action, 0, True), (r[key], r['movedBy'], r['atPress']['held']), r)


class TestNotificationPopupLinter(unittest.TestCase):
    """linter: reads NotificationPopup.qml as text — its keyboard inputs are the zone's height, state and `held` only (plan
    v2, closure E3f): another input (another read of the zone, the keyboard's rectangle, the input method) would escape the
    hold. `held` (BR-715) is the hold itself: while it is true the notice does not look where the field is, since the press
    took the focus from it (the behaviour: test_qml_notice_place.py, TestTheFieldInFocus)"""

    def test_its_keyboard_inputs(self):
        with open(os.path.join(M3, 'NotificationPopup.qml'), encoding='utf-8') as f:
            src = f.read()
        got = re.findall(r'keyboardFreeZone\.\w+|keyboardRectangle|Qt\.inputMethod', src)
        self.assertEqual(['keyboardFreeZone.height', 'keyboardFreeZone.state', 'keyboardFreeZone.held'], got)


class TestTheLabelField(unittest.TestCase):
    """BR-669 (track send-outcome plan v2 D8): the label field on InvoicePage's amount screen, above Pay...: one tap with
    the keyboard open and «coffee» typed = one doPay that takes «coffee», the button not moved"""

    def test_k26_one_tap_with_the_label_typed(self):
        r = run(_INVOICE_LABEL, [tap('Pay...', 'coffee', focus='label')])[0]
        self.assertEqual(([['doPay', 0, 'coffee']], 0, True), (r['log'], r['movedBy'], r['atPress']['held']), r)


if __name__ == '__main__':
    unittest.main()
