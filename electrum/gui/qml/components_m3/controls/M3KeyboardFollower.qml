import QtQuick

// Platurum (BR-44): the one mechanism that keeps the text input being typed into above the on-screen keyboard, for
// every Material 3 page and dialog at once (main.qml makes one, for the window). The keyboard-free zone already
// shrinks the pages and the dialogs (main.qml _keyboardFreeZone), but a Flickable does not follow the focus: a field
// below the part left in view stayed under the keyboard.
// While the keyboard is open (`keyboardVisible`), the text input with the focus (`focusItem`: an editable TextInput
// or TextEdit, a TextField or a TextArea) is scrolled into the visible part of every Flickable it is in (a
// ScrollView's and a ListView's included), innermost first, with `marginAbove` over it and `marginBelow` under it
// (the floating label above an outlined field, its supporting or error text below). The visible part ends at the
// bottom of the Flickable or at the top of the keyboard (the bottom of `zone`), whichever is higher. It moves as
// little as needed: an input already in view with its margins is left where it is; one that does not fit with its
// margins is shown whole, else from its top; an input taller than the view is left where it is while it fills the
// view, else shown from its top (it then fills the view). A text area in its own box (M3TextArea, which follows its
// cursor itself) is never scrolled inside that box (the box declares `scrollsToFocusItself`, below); the Flickables
// further out then show that inner Flickable whole when it fits with the margins.
// An item between the input and its first Flickable that declares `riseToTop: true` (M3TextField) is scrolled to the
// top of that Flickable instead (a search with suggestions: they get the room between it and the keyboard).
// Platurum (BR-618, track amount-btc fix round 2, review B N1): an item between the input and its first Flickable that
// declares `keptInViewBelow` (an Item, or null) has that item kept in view under the input while it is visible: in
// that Flickable the margin under the input reaches down to the item's bottom when it is deeper than `marginBelow`
// (M3AmountField: the line of its badge under the field — the keyboard opening again or changing its height while the
// line is shown brings the line in with the field, in the same one scroll).
// A Flickable whose content ends too soon to scroll that far gets room below its content (Flickable.bottomMargin)
// for as long as the keyboard stays open; its own value comes back when the keyboard closes. A Flickable that
// declares `scrollsToFocusItself: true` keeps its own rule (PasswordDialog and OtpDialog: their error line; the box of
// M3TextArea: its cursor) and is not scrolled, nor is one that flicks sideways only (flickableDirection
// HorizontalFlick: the SwipeView of the wizard); the part of the input in its view is what the ones further out show.
// It acts when the focus moves to an input, when the keyboard opens, and when the zone has stopped changing (its
// animation); never while typing, so scrolling by hand stays the user's. While the zone holds a press
// (M3KeyboardZone.held, BR-427) nothing moves: a run that falls inside the hold (and our own scroll still moving when
// the press began) is deferred to the hold's end; a hold that deferred nothing starts nothing (a press that moves no
// focus — a drag of the content, a tap on text — leaves the content where the finger put it). Without an on-screen
// keyboard (the desktop: `keyboardVisible` stays false) it does nothing.
Item {
    id: root

    property bool keyboardVisible: false
    property Item zone: null
    property Item focusItem: null
    property real marginAbove: 16
    property real marginBelow: 32
    // wait this long after the last change of the zone (main.qml animates it over 100 ms, back over 250 ms)
    property int settleDelay: 150
    // the scroll of the outermost Flickable that moves is animated; 0: set at once
    property int scrollDuration: 150

    // the Flickables given room below their content in this keyboard session: [{flickable, bottomMargin}]
    property var _extended: []
    // a run deferred by a held press (BR-427): made when the hold ends
    property bool _deferred: false

    visible: false
    width: 0
    height: 0

    // an input that takes typing: TextInput, TextEdit and the controls built on them, not read-only
    function isTextInput(item) {
        return !!item && item.cursorRectangle !== undefined && item.inputMethodHints !== undefined
            && item.readOnly !== true && item.visible === true
    }

    function _isFlickable(item) {
        return !!item && item.contentY !== undefined && item.contentHeight !== undefined
            && item.originY !== undefined && item.contentItem !== undefined && typeof item.returnToBounds === 'function'
    }

    function _isInside(item, ancestor) {
        for (var p = item; p; p = p.parent) {
            if (p === ancestor)
                return true
        }
        return false
    }

    // how far to scroll so that [top, bottom] is seen in [0, viewBottom] with the margins (positive: content up);
    // `below`: the margin under it when not marginBelow (an item kept in view below the input)
    function scrollDelta(top, bottom, viewBottom, below) {
        var a = top - marginAbove
        var b = bottom + (below === undefined ? marginBelow : below)
        if (b - a <= viewBottom) {
            if (a < 0)
                return a
            if (b > viewBottom)
                return b - viewBottom
            return 0
        }
        // with its margins it does not fit
        if (bottom - top <= viewBottom) {
            // whole without them: as little as needed to show it whole
            if (top < 0)
                return top
            if (bottom > viewBottom)
                return bottom - viewBottom
            return 0
        }
        // taller than the view: left alone when it fills the view, else shown from its top
        if (top <= 0 && bottom >= viewBottom)
            return 0
        return top
    }

    function _extend(flickable, extra) {
        var known = false
        for (var i = 0; i < _extended.length; i++) {
            if (_extended[i].flickable === flickable)
                known = true
        }
        if (!known)
            _extended.push({ flickable: flickable, bottomMargin: flickable.bottomMargin })
        flickable.bottomMargin = flickable.bottomMargin + extra
    }

    // scrolls `flickable` by `delta`, within its bounds (extended below when needed); returns the delta applied
    function _scroll(flickable, delta, animate) {
        var minY = flickable.originY - flickable.topMargin
        var want = Math.max(minY, flickable.contentY + delta)
        var maxY = flickable.originY + flickable.contentHeight + flickable.bottomMargin - flickable.height
        // (a content shorter than the view has maxY below minY: the room needed is counted from maxY all the same)
        if (want > maxY)
            _extend(flickable, want - maxY)
        var applied = want - flickable.contentY
        if (animate && scrollDuration > 0) {
            scrollAnimation.stop()
            scrollAnimation.target = flickable
            scrollAnimation.from = flickable.contentY
            scrollAnimation.to = want
            scrollAnimation.start()
        } else {
            flickable.contentY = want
        }
        return applied
    }

    // brings the focused input into view (see the comment at the top); returns the number of Flickables scrolled
    function follow() {
        if (!keyboardVisible || !isTextInput(focusItem))
            return 0
        var target = focusItem
        var toTop = false
        var below = marginBelow
        for (var p = focusItem; p; p = p.parent) {
            if (_isFlickable(p))
                break
            if (p.riseToTop === true) {
                target = p
                toTop = true
                break
            }
            // (BR-618) an item kept in view under the input: the margin below reaches its bottom
            var kept = p.keptInViewBelow
            if (kept && kept.visible === true)
                below = Math.max(below, kept.mapToItem(focusItem, 0, kept.height).y - focusItem.height)
        }
        var cur = target
        var rect = Qt.rect(0, 0, target.width, target.height)
        var scrolled = 0
        for (var f = target.parent; f; f = f.parent) {
            if (!_isFlickable(f) || !_isInside(cur, f.contentItem))
                continue
            var viewBottom = f.height
            if (zone)
                viewBottom = Math.min(viewBottom, zone.mapToItem(f, 0, zone.height).y)
            // an inner Flickable (a text area's own box, the recipient box of Send) is shown whole when it fits with
            // the margins, else the part of the input in its view
            var r = cur !== target && cur.height + marginAbove + marginBelow <= viewBottom
                ? cur.mapToItem(f, 0, 0, cur.width, cur.height)
                : cur.mapToItem(f, rect.x, rect.y, rect.width, rect.height)
            var delta = 0
            // a Flickable that moves sideways only (a SwipeView: the wizard's pages) is never scrolled up or down; a
            // horizontal ListView does not even put its contentY back by itself
            if (f.scrollsToFocusItself !== true && f.flickableDirection !== Flickable.HorizontalFlick && viewBottom > 0) {
                delta = toTop ? r.y - marginAbove
                    : scrollDelta(r.y, r.y + r.height, viewBottom, cur === target ? below : marginBelow)
                if (delta !== 0) {
                    delta = _scroll(f, delta, scrolled === 0 && !_hasFlickableAbove(f))
                    if (delta !== 0)
                        scrolled++
                }
            }
            toTop = false
            // the part of the input in this Flickable's view is what the next one up has to show: cut by the
            // Flickable's own height, not by the keyboard's top (the next one up moves this one, and what the
            // keyboard hides with it; it applies the keyboard's top to its own view)
            var y1 = Math.max(0, r.y - delta)
            var y2 = Math.max(y1, Math.min(f.height, r.y + r.height - delta))
            cur = f
            rect = Qt.rect(r.x, y1, r.width, y2 - y1)
        }
        return scrolled
    }

    function _hasFlickableAbove(f) {
        for (var p = f.parent; p; p = p.parent) {
            if (_isFlickable(p))
                return true
        }
        return false
    }

    // the keyboard closed: the Flickables get their own room below the content back (Flickable puts its view back
    // within the bounds by itself)
    function release() {
        var list = _extended
        _extended = []
        for (var i = 0; i < list.length; i++) {
            if (list[i].flickable)
                list[i].flickable.bottomMargin = list[i].bottomMargin
        }
        return list.length
    }

    onFocusItemChanged: settle.restart()
    onKeyboardVisibleChanged: settle.restart()

    Connections {
        target: root.zone
        // (a zone without `held` — the scenes' stand-ins — has no heldChanged)
        ignoreUnknownSignals: true
        function onHeightChanged() { settle.restart() }
        function onHeldChanged() {
            if (root.zone.held === true) {
                if (scrollAnimation.running) {
                    scrollAnimation.stop()
                    root._deferred = true
                }
            } else if (root._deferred) {
                root._deferred = false
                settle.restart()
            }
        }
    }

    Timer {
        id: settle
        interval: root.settleDelay
        onTriggered: {
            // Platurum (BR-427): nothing moves under a press the zone holds (M3KeyboardZone): deferred to its end
            if (root.zone && root.zone.held === true) {
                root._deferred = true
                return
            }
            if (root.keyboardVisible)
                root.follow()
            else
                root.release()
        }
    }

    NumberAnimation {
        id: scrollAnimation
        property: 'contentY'
        duration: root.scrollDuration
        easing.type: Easing.OutCubic
    }
}
