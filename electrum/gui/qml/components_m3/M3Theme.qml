import QtQuick

import org.electrum 1.0

// Material 3 theme: color roles (light and dark), type scale, shapes and spacing.
// One instance lives on the application window as `m3` (see components_m3/main.qml);
// Material 3 files reach it through the context chain, as the classic files reach `constants`.
QtObject {
    id: theme

    // Platurum on a computer. Two plain values, false on a phone; the theme knows no window, so the window that makes it
    // writes them (main.qml, the only place), everybody else only reads.
    // desktop: the program was started on a computer (AppController.desktop) — keys, mouse, words, questions
    property bool desktop: false
    // wide: and its window has room for a list and a page side by side — the layout, and nothing else
    property bool wide: false

    // Whether this press of Enter activates the control in focus (M3Button, M3IconButton; M3Card: the Space key, too, which
    // Qt gives to buttons only). On a computer, the key alone, and only the press itself: a key held down repeats, and must
    // not go on to press what comes into focus next (that may be a button that pays). There the event ends here either
    // way, or the platform's own handling of a button's keys could take a repeat; on a phone it goes on as before.
    function keyActivates(event) {
        event.accepted = desktop
        return desktop && !event.isAutoRepeat && (event.modifiers & ~Qt.KeypadModifier) === 0
    }

    // 'system', 'light' or 'dark'; changes apply immediately
    readonly property string mode: Config.m3Theme

    readonly property bool dark: mode === 'dark'
        || (mode !== 'light' && Application.styleHints.colorScheme === Qt.ColorScheme.Dark)

    // A manual choice is also written to the platform: on Android 15 and later this switches the light/dark status
    // bar and navigation bar icons. In 'system' mode the override is cleared, so that colorScheme follows the system again.
    // Android without edge-to-edge (below Android 15): the page is not drawn under the bars, the system draws them in
    // the color of the activity theme (black), and Qt paints them in that color again, with icons for the night mode
    // of the system, whenever the uiMode of the configuration changes. There the override is always cleared, so that
    // Qt does not also write icons for our scheme, and colorScheme follows the system: its change tells that Qt has
    // painted the bars again (a uiMode change that keeps the night mode, e.g. car or desk mode, gives no such signal).
    // The bars get the theme colors and icons from AppController.setSystemBarColors (applySystemBars). `dark` does
    // not read colorScheme in 'light' and 'dark' modes, so it is not affected.
    function applyColorScheme() {
        if (_systemDrawsBars())
            Application.styleHints.colorScheme = Qt.ColorScheme.Unknown
        else if (mode === 'light')
            Application.styleHints.colorScheme = Qt.ColorScheme.Light
        else if (mode === 'dark')
            Application.styleHints.colorScheme = Qt.ColorScheme.Dark
        else
            Application.styleHints.colorScheme = Qt.ColorScheme.Unknown
    }
    function _systemDrawsBars() {
        return typeof AppController !== 'undefined' && AppController !== null
            && AppController.isAndroid() && !AppController.enforcesEdgeToEdge()
    }
    // The bars in the theme: the status bar as the top app bar, the navigation bar as the navigation bar of the main
    // screen; dark icons in the light theme.
    function applySystemBars() {
        if (_systemDrawsBars())
            AppController.setSystemBarColors(surface.toString(), surfaceContainer.toString(), !dark)
    }
    // Later in this event: a change handler can run before the bindings it would read (`dark`, the roles) are
    // updated. Several requests in one event make one call.
    function _requestSystemBars() {
        if (_systemDrawsBars())
            Qt.callLater(applySystemBars)
    }
    onModeChanged: {
        applyColorScheme()
        _requestSystemBars()
    }
    onDarkChanged: _requestSystemBars()
    property Connections _systemSchemeWatch: Connections {
        target: Application.styleHints
        function onColorSchemeChanged() { theme._requestSystemBars() }
    }
    property Connections _appStateWatch: Connections {
        target: Application
        function onStateChanged() {
            if (theme._appIsAway())
                theme._iconAppLeft = true
            if (Application.state === Qt.ApplicationActive) {
                theme._requestSystemBars()
                // the phone's font size is changed in the phone's settings, while the app is in the background
                theme.systemFontScale = theme._readSystemFontScale()
                // the day may have turned while the app was away ("A new theme every day"): read again when the
                // app comes back, and only then
                if (theme._iconAppLeft) {
                    theme._iconAppLeft = false
                    theme._iconDay = theme._localDay()
                }
            }
        }
    }
    // The app is away when it is no longer on the screen (Hidden, Suspended). A system dialog over it (a permission
    // request, a biometric prompt) only makes it Inactive: that is not leaving it.
    function _appIsAway() {
        return Application.state === Qt.ApplicationHidden || Application.state === Qt.ApplicationSuspended
    }
    Component.onCompleted: {
        applyColorScheme()
        applySystemBars()
        // made while the app is away (started and left before it was drawn): its first appearance is a return
        if (_appIsAway())
            _iconAppLeft = true
    }

    // Naming: the M3 role "on<Role>" (content color on <Role>) is called "<role>On" here, because a
    // QML property name of the form on<Uppercase> is read as a signal handler (m3.onPrimary would be
    // undefined). So onPrimary -> primaryOn, onSurfaceVariant -> surfaceVariantOn,
    // inverseOnSurface -> inverseSurfaceOn.
    // --- color roles: scheme for source color #36618E (light from the mockup, dark from the same
    // tonal palettes); tertiary replaced by the amber 'Lightning' role, plus a 'success' role ---
    readonly property color primary: dark ? '#A0CAFD' : '#36618E'
    readonly property color primaryOn: dark ? '#003258' : '#FFFFFF'
    readonly property color primaryContainer: dark ? '#194975' : '#D1E4FF'
    readonly property color primaryContainerOn: dark ? '#D1E4FF' : '#001D36'
    readonly property color inversePrimary: dark ? '#36618E' : '#A0CAFD'

    readonly property color secondary: dark ? '#BBC7DB' : '#535F70'
    readonly property color secondaryOn: dark ? '#253140' : '#FFFFFF'
    readonly property color secondaryContainer: dark ? '#3B4858' : '#D7E3F7'
    readonly property color secondaryContainerOn: dark ? '#D7E3F7' : '#101C2B'

    // Platurum: the amber roles come from the logo amber (contrib/platurum/amber_roles.py): the logo amber #F2A21B
    // is the light container, the logo amber on dark #FFB938 the dark content colour; the others are tones (CIELAB
    // L* 10..90) of the logo amber's hue. Text on the amber container uses tertiaryContainerOn.
    readonly property color tertiary: dark ? '#FFB938' : '#835400'
    readonly property color tertiaryOn: dark ? '#452B00' : '#FFFFFF'
    readonly property color tertiaryContainer: dark ? '#643F00' : '#F2A21B'
    readonly property color tertiaryContainerOn: dark ? '#FFDDB7' : '#271900'
    // Platurum: the amber of the mark itself, exactly as the logo has it on a light and on a dark ground. It paints
    // what IS the mark: the knot of the loading indicator (controls/M3BusyIndicator.qml). Not a container or content
    // role, and not the amber of the icons (iconAmber).
    readonly property color markAmber: dark ? '#FFB938' : '#F2A21B'
    // Platurum (BR-92): the amber part of a two-colour icon (controls/M3Icon.qml, its only reader; the base part is
    // `primary`, the blue of the mark in both themes). On the light theme it is a darker amber than the mark's, so
    // that it reads on the page (the owner's choice; the mark's own amber here would be '#F2A21B', the one value to
    // put back); on the dark theme it is the mark's amber. The masters of the icons are drawn in the mark's colours:
    // this role tints them.
    readonly property color iconAmber: dark ? '#FFB938' : '#C97B00'

    readonly property color success: dark ? '#87D992' : '#146C2E'
    readonly property color successOn: dark ? '#003912' : '#FFFFFF'
    readonly property color successContainer: dark ? '#01531E' : '#A3F5AC'
    readonly property color successContainerOn: dark ? '#A3F5AC' : '#002202'

    readonly property color error: dark ? '#FFB4AB' : '#BA1A1A'
    readonly property color errorOn: dark ? '#690005' : '#FFFFFF'
    readonly property color errorContainer: dark ? '#93000A' : '#FFDAD6'
    readonly property color errorContainerOn: dark ? '#FFDAD6' : '#410002'
    // Platurum (BR-256): the red dot of something new (controls/M3Badge.qml, its only reader): the light theme's error
    // role; on the dark theme tone 60 of the same error palette instead of the error role (#FFB4AB reads pink at 6 dp)
    readonly property color badge: dark ? '#FF5449' : '#BA1A1A'

    readonly property color surface: dark ? '#111418' : '#F8F9FF'
    readonly property color surfaceOn: dark ? '#E1E2E8' : '#191C20'
    readonly property color surfaceVariant: dark ? '#43474E' : '#DFE2EB'
    readonly property color surfaceVariantOn: dark ? '#C3C7CF' : '#43474E'
    readonly property color surfaceContainerLowest: dark ? '#0C0E13' : '#FFFFFF'
    readonly property color surfaceContainerLow: dark ? '#191C20' : '#F2F3FA'
    readonly property color surfaceContainer: dark ? '#1D2024' : '#ECEEF4'
    readonly property color surfaceContainerHigh: dark ? '#282A2F' : '#E7E8EE'
    readonly property color surfaceContainerHighest: dark ? '#33353A' : '#E1E2E8'
    readonly property color surfaceDim: dark ? '#111418' : '#D8DAE0'
    readonly property color surfaceBright: dark ? '#37393E' : '#F8F9FF'

    readonly property color outline: dark ? '#8D9199' : '#73777F'
    readonly property color outlineVariant: dark ? '#43474E' : '#C3C7CF'
    readonly property color inverseSurface: dark ? '#E1E2E8' : '#2E3135'
    readonly property color inverseSurfaceOn: dark ? '#2E3135' : '#EFF0F7'
    readonly property color scrim: '#000000'
    readonly property color shadow: '#000000'
    readonly property color scrimColor: Qt.rgba(0, 0, 0, 0.32)

    // --- icons: the names an icon is asked by and the drawings each has, set by set (generated:
    // contrib/platurum/make_m3_icons.py); read by controls/M3Icon.qml, the one place that shows an icon ---
    readonly property M3IconCatalogue icons: M3IconCatalogue {}

    // --- the icon theme: the "Icon theme" setting (Config.m3IconTheme) and the set of drawings it stands for ---
    // The themes the app has a name for, in the order the choice offers them; `value` is the name of the icon set
    // that draws the theme.
    readonly property var iconThemeNames: [
        { value: 'd', text: qsTr('Amber strand') },
        { value: 'c', text: qsTr('Woven line') },
        { value: 'a', text: qsTr('Ribbon') },
        { value: 'b', text: qsTr('Solid silhouette') }
    ]
    // The themes OFFERED: those of the list above whose set is complete (icons.completeSets: it draws every name the
    // default set draws). A theme whose set is not in the app yet, or lacks a drawing, is not offered and cannot be
    // the current one: the app never shows two styles of drawing at once.
    readonly property var iconThemes: {
        var complete = icons.completeSets
        var offered = []
        for (var i = 0; i < iconThemeNames.length; i++)
            if (complete.indexOf(iconThemeNames[i].value) >= 0)
                offered.push(iconThemeNames[i])
        return offered
    }
    // The word stored for "A new theme every day" (never the name of a set: make_m3_icons.py refuses such a set);
    // offered while there are two themes to take turns.
    readonly property string iconThemeDaily: 'daily'
    readonly property bool iconThemeDailyOffered: iconThemes.length >= 2
    // The setting as the app reads it: the name of an offered theme, or iconThemeDaily. Anything else that is stored
    // (a hand-edited word, the theme of a newer build, a theme whose set is gone or not complete any more, a Config
    // without the property in a test stub) reads as the default set. Reading writes nothing: the stored word stays
    // until the user picks a theme.
    readonly property string iconTheme: {
        var stored = typeof Config !== 'undefined' && Config !== null && typeof Config.m3IconTheme === 'string'
            ? Config.m3IconTheme : ''
        if (stored === iconThemeDaily)
            return iconThemeDailyOffered ? stored : icons.defaultSet
        for (var i = 0; i < iconThemes.length; i++)
            if (iconThemes[i].value === stored)
                return stored
        return icons.defaultSet
    }
    // "A new theme every day": the theme is a function of the local calendar date alone, nothing is stored. The day
    // is the number of days from 1 January 1970 to the local date; the theme of the day is the offered theme at
    // (day modulo the number of offered themes), so two days in a row never have the same theme. The day is read
    // when the app starts, when it comes back after it was left (_appStateWatch: it was Hidden or Suspended since
    // the day was read; becoming active again under a system dialog is not a return) and when the user picks a
    // theme; no timer: the icons never change by themselves while the app is on the screen.
    // (_iconClock: where the date comes from; a cell gives its own.)
    property var _iconClock: function() { return new Date() }
    // the app was away (_appIsAway) at some moment since the day was last read
    property bool _iconAppLeft: false
    function _localDay() {
        var now = _iconClock()
        return Math.round(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000)
    }
    property int _iconDay: _localDay()
    onIconThemeChanged: _iconDay = _localDay()
    // The current icon set: the one place that holds it, and nothing can assign it: it follows from the setting
    // (and, for "A new theme every day", from the day). Every icon is drawn from this set (controls/M3Icon.qml);
    // when it changes, the icons on the screen are re-drawn at once.
    readonly property string iconSet: {
        if (iconTheme !== iconThemeDaily)
            return iconTheme
        var n = iconThemes.length
        return iconThemes[((_iconDay % n) + n) % n].value
    }

    // --- state layers ---
    readonly property real stateHover: 0.08
    readonly property real stateFocus: 0.10
    readonly property real statePressed: 0.10
    readonly property real stateDragged: 0.16
    readonly property real disabledContentOpacity: 0.38
    readonly property real disabledContainerOpacity: 0.12

    // color `on` laid over `base` with the given opacity
    function stateLayer(base, on, opacity) {
        return Qt.tint(base, Qt.rgba(on.r, on.g, on.b, opacity))
    }

    // --- text scale: only text follows it; icons, paddings and touch targets stay in dp ---
    // The phone's font size (Android: Settings -> Display -> Font size, Configuration.fontScale; 1.0 off Android and
    // where AppController or its slot is missing, e.g. in test stubs). Re-read when the app becomes active.
    property real systemFontScale: _readSystemFontScale()
    function _readSystemFontScale() {
        if (typeof AppController === 'undefined' || AppController === null
                || typeof AppController.systemFontScale !== 'function')
            return 1.0
        var s = Number(AppController.systemFontScale())
        return isFinite(s) && s > 0 ? s : 1.0
    }
    // The "Text size" setting in percent: one of textScaleSteps; anything else (a missing Config.m3TextScale in a test
    // stub, a value the config should never give) reads as 100.
    // 175 and 200 are kept only so that the layout stress cells can feed them through their Config stubs: the real
    // QEConfig never gives more than 150 (BR-74).
    readonly property var textScaleSteps: [100, 125, 150, 175, 200]
    readonly property int textScaleSetting: typeof Config !== 'undefined' && Config !== null
        && typeof Config.m3TextScale === 'number' && textScaleSteps.indexOf(Config.m3TextScale) >= 0
        ? Config.m3TextScale : 100
    // one multiplier for every text size: the phone's font size times the setting (linear, no cap)
    readonly property real textScale: systemFontScale * textScaleSetting / 100

    // a text size or a text line height given in px at 100 %, scaled (rounded to whole px)
    function scaled(px) {
        return Math.round(px * textScale)
    }

    // --- type scale at 100 %: size / line height in px, weight, letter spacing in px (textStyle() scales it) ---
    readonly property var typeScale: ({
        'displayMedium':  { size: 45, line: 52, weight: Font.Normal, tracking: 0 },
        'amountHero':     { size: 40, line: 48, weight: Font.Medium, tracking: -0.5 },
        'displaySmall':   { size: 36, line: 44, weight: Font.Normal, tracking: 0 },
        'headlineSmall':  { size: 24, line: 32, weight: Font.Normal, tracking: 0 },
        'titleLarge':     { size: 22, line: 28, weight: Font.Normal, tracking: 0 },
        'titleMedium':    { size: 16, line: 24, weight: Font.Medium, tracking: 0.15 },
        'titleSmall':     { size: 14, line: 20, weight: Font.Medium, tracking: 0.1 },
        'bodyLarge':      { size: 16, line: 24, weight: Font.Normal, tracking: 0.5 },
        'bodyMedium':     { size: 14, line: 20, weight: Font.Normal, tracking: 0.25 },
        'bodySmall':      { size: 12, line: 16, weight: Font.Normal, tracking: 0.4 },
        'labelLarge':     { size: 14, line: 20, weight: Font.Medium, tracking: 0.1 },
        'labelMedium':    { size: 12, line: 16, weight: Font.Medium, tracking: 0.5 },
        'labelSmall':     { size: 11, line: 16, weight: Font.Medium, tracking: 0.5 }
    })

    // the type scale times textScale: size and line height rounded to whole px, letter spacing scaled with them
    readonly property var _scaledTypeScale: {
        var k = textScale
        var r = {}
        for (var role in typeScale) {
            var t = typeScale[role]
            r[role] = { size: Math.round(t.size * k), line: Math.round(t.line * k), weight: t.weight,
                        tracking: t.tracking * k }
        }
        return r
    }

    function textStyle(role) {
        return role in _scaledTypeScale ? _scaledTypeScale[role] : _scaledTypeScale['bodyMedium']
    }

    // --- amounts in sat and BTC (Platurum, BR-31) ---
    // Platurum (BR-383): the decimal sign of the amounts the app shows and parses, ',' or '.': Config.decimalSign, decided
    // at the start of the process from the app's language; '.' for a Config without the property (a test stub)
    readonly property string decimalSign: typeof Config !== 'undefined' && Config !== null && Config.decimalSign === ','
        ? ',' : '.'
    // Platurum (BR-138): the app is mirrored (Arabic, Persian: Config.layoutRightToLeft, decided at the start of the
    // process); false for a Config without the property (a test stub)
    readonly property bool rtl: typeof Config !== 'undefined' && Config !== null && Config.layoutRightToLeft === true
    // an amount with its unit (or a currency code) as one left-to-right isolate (LRI U+2066 ... PDI U+2069) while the
    // app is mirrored: inside a right-to-left sentence it keeps "381 188 sat" in that order (the formatters of
    // SimpleConfig do the same for an amount formatted with its unit); the text as it is otherwise
    function isolated(text) {
        var s = text === undefined || text === null ? '' : String(text)
        return rtl && s !== '' ? '\u2066' + s + '\u2069' : s
    }
    // Config.formatSats / formatMilliSats give the groups of digits with non-breaking spaces between them (the whole
    // bitcoins together, then eight digits 2-3-3; below one bitcoin groups of three). satsParts splits such a text: the
    // sign, the whole bitcoins (shown bold; '' below one bitcoin, for zero and for any other text), the rest, and a unit
    // glued after the digits (' sat'). Any other text (MAX, <unknown amount>, mBTC, bits) is all `rest`. The decimal sign
    // is the point or the comma (BR-383: the app's sign; the formatters write no other comma).
    // Platurum (BR-540, plan receive-parts-ui v1 D3 + check E1): an amount that is an estimate starts with
    // `approxPrefix` («≈» and a no-break space, inside the isolate when there is one); it is read as a part of the sign
    // in every branch (whole bitcoins or not, any other text), so the digits after it are parsed as without it and the
    // markup glues it to them (satsMarkup: '&nbsp;'). A text without it gives what it gave before.
    readonly property string approxPrefix: '\u2248\u00a0'
    // Platurum (BR-549): «≈» stands with its figure on every screen of the mirrored app (Arabic, Persian): inside the
    // figure's left-to-right isolate, before its digits («≈ 262 080 sat» read left to right, «≈» left of the digits), as
    // in the other languages. approxFigure: «≈» and a no-break space before a figure (a breaking space: `breakable`),
    // moved into the figure's isolate (LRI … PDI) when it has one, else one isolate made around both — only while the
    // app is mirrored; otherwise the text as before ('≈' + the space + the figure). approxIsolated: a translated
    // sentence (StyledText) whose «≈ %N» would leave «≈» outside the figure's isolate (on the other side of the digits
    // in a right-to-left line): while the app is mirrored, «≈ %N» becomes one isolate «LRI ≈&nbsp;%N PDI»; otherwise
    // the sentence as it is
    function approxFigure(figure, breakable) {
        var s = figure === undefined || figure === null ? '' : String(figure)
        var sign = '\u2248' + (breakable ? ' ' : '\u00a0')
        if (!rtl)
            return sign + s
        if (s.length > 1 && s.charAt(0) === '\u2066' && s.charAt(s.length - 1) === '\u2069')
            return '\u2066' + sign + s.slice(1)
        return '\u2066' + sign + s + '\u2069'
    }
    function approxIsolated(sentence) {
        var s = sentence === undefined || sentence === null ? '' : String(sentence)
        return rtl ? s.replace(/\u2248(?: |\u00a0|&nbsp;)+(%[0-9]+)/g, '\u2066\u2248&nbsp;$1\u2069') : s
    }
    function satsParts(text, unit) {
        var s = text === undefined || text === null ? '' : String(text)
        // BR-138: an amount isolated by the formatter (LRI … PDI) is read without the two marks; `isolated` says so,
        // and satsMarkup puts them back around the markup
        var iso = s.length > 1 && s.charAt(0) === '\u2066' && s.charAt(s.length - 1) === '\u2069'
        if (iso)
            s = s.slice(1, -1)
        var approx = s.length > approxPrefix.length && s.indexOf(approxPrefix) === 0 ? approxPrefix : ''
        if (approx !== '')
            s = s.slice(approx.length)
        var suffix = ''
        var glued = ' ' + unit
        if (unit && s.length > glued.length && s.slice(-glued.length) === glued) {
            suffix = glued
            s = s.slice(0, -glued.length)
        }
        var m = unit === 'sat' ? /^([+-]?)([0-9]+)(\s[0-9]{2}\s[0-9]{3}\s[0-9]{3}(?:[.,][0-9]+)?)$/.exec(s)
            : unit === 'BTC' ? /^([+-]?)([0-9]+)([.,][0-9]{2}\s[0-9]{3}\s[0-9]{3}(?:\s[0-9]{3})?)$/.exec(s) : null
        if (!m || m[2] === '0')
            return { sign: approx, whole: '', rest: s, suffix: suffix, isolated: iso }
        return { sign: approx + m[1], whole: m[2], rest: m[3], suffix: suffix, isolated: iso }
    }
    // the sign as Text.StyledText: the no-break space after «≈» as '&nbsp;' (a bare U+00A0 breaks in StyledText)
    function signMarkup(sign) {
        return _styledEscape(sign === undefined || sign === null ? '' : String(sign)).replace(/\u00a0/g, '&nbsp;')
    }
    // the groups of digits of an amount (split where satsSpaces lets a line break) — BR-540 (check E1): an `approxPrefix`
    // is glued to the first group (never a group of its own, never alone on a line)
    function satsGroups(text) {
        var s = text === undefined || text === null ? '' : String(text)
        var lead = s.charAt(0) === '\u2066' ? '\u2066' : ''
        s = s.slice(lead.length)
        var approx = s.length > approxPrefix.length && s.indexOf(approxPrefix) === 0 ? approxPrefix : ''
        var groups = satsSpaces(s.slice(approx.length)).trim().split(/\s+/)
        groups[0] = lead + approx + groups[0]
        return groups
    }
    // the non-breaking spaces between the groups as ordinary spaces: a line may break there (an amount alone on its
    // line breaks only between groups); in a sentence the amount keeps them and is never split
    function satsSpaces(text) {
        return (text === undefined || text === null ? '' : String(text)).replace(/\u00a0/g, ' ')
    }
    function _styledEscape(text) {
        return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    }
    // the amount as Text.StyledText: the whole bitcoins in <b>, the rest as it is (escaped), spaces between groups
    function satsMarkup(text, unit) {
        var p = satsParts(text, unit)
        var markup = signMarkup(p.sign) + (p.whole !== '' ? '<b>' + p.whole + '</b>' : '') + _styledEscape(satsSpaces(p.rest + p.suffix))
        return p.isolated ? '\u2066' + markup + '\u2069' : markup
    }
    // a plain text as Text.StyledText that draws as the same text with Text.PlainText (BR-111): '&', '<' and '>' as
    // entities (never markup), a non-breaking space kept non-breaking ('&nbsp;': a bare U+00A0 is laid out as a breaking
    // space by StyledText), a run of spaces kept as wide (StyledText draws one space for a run: all but the last as
    // '&nbsp;', the line still breaks after the run), a line break as '<br>'
    // its limit: only '&', '<', '>', U+00A0, runs of ASCII spaces and '\n' are made to draw as plain text; a tab, other
    // Unicode spaces (U+202F, U+2007, U+2009) and a leading space are not handled (StyledText may collapse or drop them)
    function styledText(text) {
        var s = text === undefined || text === null ? '' : String(text)
        return _styledEscape(s).replace(/ (?= )/g, '\u00a0').replace(/\u00a0/g, '&nbsp;').replace(/\n/g, '<br>')
    }
    // a line that shows one amount among plain text (BR-111: the amount alone on its line, M3DetailRow / M3ListItem /
    // M3RadioRow / M3Text with Text.StyledText): `before` and `after` as styledText, the amount with its unit glued
    // after it as satsMarkup — the whole bitcoins bold, spaces between the groups (the line breaks only there)
    // BR-138: among words (`before` or `after` not empty) the amount is an isolate while the app is mirrored; an amount
    // alone on its line needs none (it is laid out left to right by itself), and its text stays as it was
    function satsMarkupLine(before, amountText, unit, after) {
        var a = amountText === undefined || amountText === null ? '' : String(amountText)
        var b = before === undefined || before === null ? '' : String(before)
        var c = after === undefined || after === null ? '' : String(after)
        var amount = satsMarkup(a + ' ' + unit, unit)
        return styledText(b) + (b !== '' || c !== '' ? isolated(amount) : amount) + styledText(c)
    }
    // what is drawn regular (the sign, the other digits, the unit) — measured apart from the bold whole bitcoins
    function satsRegular(text, unit) {
        var p = satsParts(text, unit)
        return satsSpaces(p.sign + p.rest + p.suffix)
    }

    // --- shapes ---
    readonly property int radiusXS: 4
    readonly property int radiusS: 8
    readonly property int radiusM: 12
    readonly property int radiusL: 16
    readonly property int radiusLI: 20
    readonly property int radiusXL: 28

    // --- spacing (4 dp grid) and sizes ---
    readonly property int space4: 4
    readonly property int space8: 8
    readonly property int space12: 12
    readonly property int space16: 16
    readonly property int space24: 24
    readonly property int space32: 32

    // a list item with a one-line headline (bodyLarge) and a one-line supporting text (bodyMedium), as a history row
    // (M3HistoryDelegate): 72 at 100 %, higher when the two lines and 8 above and below them need it
    readonly property int listItemTwoLineHeight: Math.max(72,
        textStyle('bodyLarge').line + textStyle('bodyMedium').line + 2 * space8)
    // the minimum height of a top app bar; a bar grows with its title text (M3TopAppBar, the wizard's bar)
    readonly property int topAppBarHeight: 64
    // the navigation bar: 12 above the 32 high indicator, 4 to the label, 16 below its line; 80 at 100 % and never
    // lower (a phone font size below 1.0 keeps the 80 of the design)
    readonly property int navigationBarHeight: Math.max(80, 12 + 32 + 4 + textStyle('labelMedium').line + 16)
    readonly property int maxContentWidth: 640

    // screen margin: 16 on compact screens, 24 from 600 dp up
    function screenMargin(width) {
        return width >= 600 ? space24 : space16
    }
}
