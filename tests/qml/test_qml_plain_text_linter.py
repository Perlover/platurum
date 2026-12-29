"""Platurum: a LINTER of the text elements of the Material 3 pages (components_m3) and of the plugins' (plugins/*/qml_m3).

linter: these cells read the QML files as text; what is drawn is measured by test_qml_foreign_text_plain.py.

The rule. The Qt of PyPI reads a text as markup when it looks like markup (Text.AutoText), the app's Qt for Android does not.
So a text element says how it reads its text:
- a bare Text, Label, TextArea or TextEdit has its own `textFormat`; everything else goes through M3Text, which has one;
- Text.AutoText is used nowhere, nor Markdown, nor a format given as a number;
- Text.RichText, which fetches pictures and is not made of m3's escaping helpers, stands only where RICH says, with its reason;
- a control of Qt that draws its own label (Button, MenuItem, RadioDelegate ...: Text.AutoText inside, out of reach of
  `textFormat`) has a content of its own, or a label made of the app's own strings;
- the hint of a field (placeholderText, and `label` of the shared fields, which is that hint), the title of Qt's menus, and the
  attached ToolTip, drawn by Qt the same way, are the app's own strings too.
A new place that breaks the rule turns a cell red; the answer is M3Text or the shared control, not a line in the lists below.

TestTheReader gives the reader broken snippets written here by hand: a linter that finds nothing must be able to find.
"""
import glob
import os
import re
import unittest
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')

BARE = ('Text', 'Label', 'TextArea', 'TextEdit')
# Qt's controls whose own content is a label; a control used nowhere today is here for the day it is
LABELLED = ('Button', 'RoundButton', 'ToolButton', 'DelayButton', 'TabButton', 'MenuItem', 'MenuBarItem', 'Action',
            'CheckBox', 'RadioButton', 'Switch', 'ItemDelegate', 'CheckDelegate', 'RadioDelegate', 'SwitchDelegate',
            'SwipeDelegate', 'ToolTip', 'GroupBox', 'ComboBox', 'Tumbler')
HINTED = ('TextField', 'TextArea', 'M3TextField', 'M3PasswordField', 'M3SeedField', 'M3TextArea')

# bare on purpose: main.qml asks this Qt which format it gives a Label that names none
SANITY = ('main.qml', 'richtext_sanity_label')
# Text.RichText: whose words are drawn there
RICH = {
    'HelpDialog.qml': 'the help texts of the app itself',
    'MessageDialog.qml': 'only for a caller that sets richText (none does)',
    'ExceptionDialog.qml': 'the report built by the app, its traceback escaped (qeapp.py)',
    'OpenWalletDialog.qml': "the sentence's own <b>, the wallet's name escaped",
    'wizard/WCCreateSeed.qml': 'the warning of the app itself',
}
# the attached ToolTip: numbers and units, no words from outside
TOOLTIPS = {'NetworkPage.qml': 1}


def masked(source):
    """The QML source with its comments blanked and the inside of its strings and regular expressions replaced by '_'"""
    out, i, n = list(source), 0, len(source)

    def blank(a, b, char):
        for k in range(a, min(b, n)):
            if source[k] != '\n':
                out[k] = char
    while i < n:
        c = source[i]
        if source.startswith('//', i):
            end = source.find('\n', i)
            end = n if end < 0 else end
            blank(i, end, ' ')
        elif source.startswith('/*', i):
            end = source.index('*/', i) + 2
            blank(i, end, ' ')
        elif c in '"\'`' or c == '/' and re.search(r'(^|[(,=:\[!&|?{};\n]|return)\s*$', ''.join(out[max(0, i - 40):i])):
            end, in_class = i + 1, False
            while in_class or source[end] != c:
                if source[end] == '\\':
                    end += 1
                elif c == '/' and source[end] in '[]':
                    in_class = source[end] == '['
                end += 1
            blank(i + 1, end, '_')
            end += 1
        else:
            end = i + 1
        i = end
    return ''.join(out)


class Element:
    """An object of a QML file: its type, its line, its own bindings (not those of the objects inside it)"""

    def __init__(self, source, mask, match):
        self.type = match['type']
        self.line = source.count('\n', 0, match.start()) + 1
        depth, start = 0, match.end() - 1
        own = []   # the body with the inside of every nested {...} emptied
        for i in range(start, len(mask)):
            depth -= mask[i] == '}'
            own.append(source[i] if depth == 1 and i > start else '\n' if source[i] == '\n' else ' ')
            depth += mask[i] == '{'
            if depth == 0:
                break
        own_mask = masked(''.join(own))
        self.bindings = {}
        # what may follow a binding: another one, a declaration, an object
        found = list(re.finditer(r'(?:^|[\n;])\s*(?:'
                                 r'(?:(?:readonly |required |default )*property [\w<>.]+ )?'
                                 r'(?P<name>[a-z_]\w*(?:\.\w+)*|[A-Z]\w*\.\w+)\s*:'
                                 r'|(?:(?:readonly |required |default )*property|signal|function|component|enum) '
                                 r'|(?:[A-Z]\w*\.)?[A-Z]\w*(?:\s+on\s+[\w.]+)?\s*\{)', own_mask))
        for k, m in enumerate(found):
            if m['name'] is None:
                continue
            end = found[k + 1].start() if k + 1 < len(found) else len(own)
            self.bindings.setdefault(m['name'], ''.join(own[m.end():end]).strip().rstrip(';'))


def elements(source, types):
    mask = masked(source)
    pattern = r'(?<![\w.])(?:[A-Z]\w*\.)?(?P<type>%s)\s*\{' % '|'.join(types)
    return [Element(source, mask, m) for m in re.finditer(pattern, mask)]


def own_string(expression):
    """Whether every value the expression may take is a string of the app: qsTr / qsTranslate, or a literal, or nothing"""
    mask = masked(expression)
    depth = 0
    question = None
    for i, c in enumerate(mask):
        depth += (c in '([{') - (c in ')]}')
        if c == '?' and depth == 0:
            question = i
            break
    if question is None:
        value = mask.strip()
        call = r"(?:qsTr|qsTranslate)\((?:\s*(?:'_*'|\"_*\")\s*,?)+\)"
        return re.fullmatch(r"(?:%s|'_*'|\"_*\"|undefined)" % call, value) is not None
    level = 0
    for i in range(question + 1, len(mask)):
        c = mask[i]
        depth += (c in '([{') - (c in ')]}')
        if depth == 0:
            if c == '?':
                level += 1
            elif c == ':':
                if level == 0:
                    return own_string(expression[question + 1:i]) and own_string(expression[i + 1:])
                level -= 1
    raise ValueError('a condition without its other half: ' + expression)


def bare(source, sanity=None):
    return [e.line for e in elements(source, BARE)
            if 'textFormat' not in e.bindings and (sanity is None or e.bindings.get('id') != sanity)]


def forbidden_formats(source):
    mask = masked(source)
    return [source.count('\n', 0, m.start()) + 1 for m in
            re.finditer(r'\b(?:AutoText|MarkdownText)\b|\w*[tT]extFormat\s*[:=]\s*[0-9]', mask)]


def labels_drawn_by_qt(source):
    """The lines of Qt's controls, without a content of their own, that are given a label not the app's own"""
    out = []
    for e in elements(source, LABELLED):
        if 'contentItem' in e.bindings:
            continue
        given = [e.bindings[k] for k in ('text', 'title', 'model', 'displayText', 'action') if k in e.bindings]
        out += [e.line for value in given if not own_string(value)]
    return out


def hints_drawn_by_qt(source):
    return [e.line for e in elements(source, HINTED) for key in ('placeholderText', 'label')
            if key in e.bindings and not own_string(e.bindings[key])]


def files():
    found = sorted(glob.glob(os.path.join(M3, '**', '*.qml'), recursive=True)
                   + glob.glob(os.path.join(ROOT, 'electrum', 'plugins', '*', 'qml_m3', '**', '*.qml'), recursive=True))
    for path in found:
        name = os.path.relpath(path, M3) if path.startswith(M3 + os.sep) else os.path.relpath(path, ROOT)
        with open(path, encoding='utf-8') as f:
            yield name, f.read()


class TestTheTree(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.files = dict(files())

    def _places(self, rule):
        return ['%s:%d' % (name, line) for name, source in self.files.items() for line in rule(source)]

    def test_the_reader_sees_the_tree(self):
        # (the plugins' directory too, and the elements themselves: an empty list below must not mean an unread file)
        self.assertIn('main.qml', self.files)
        self.assertIn('controls/M3Text.qml', self.files)
        self.assertIn(os.path.join('electrum', 'plugins', 'trustedcoin', 'qml_m3', 'Terms.qml'), self.files)
        self.assertEqual(['Label'], [e.type for e in elements(self.files['controls/M3Text.qml'], BARE)])
        self.assertEqual('Text.PlainText', elements(self.files['controls/M3Text.qml'], BARE)[0].bindings['textFormat'])

    def test_no_bare_text_element(self):
        name, sanity = SANITY
        self.assertEqual(1, len(bare(self.files[name])))   # the one that asks Qt
        self.assertEqual([], self._places(lambda source: bare(source, sanity)))

    def test_no_guessing_format(self):
        self.assertEqual([], self._places(forbidden_formats))

    def test_rich_text_only_where_its_words_are_ours(self):
        used = Counter()
        for name, source in self.files.items():
            used[name] += len(re.findall(r'\bRichText\b', masked(source)))
        self.assertEqual({name: 1 for name in RICH}, dict(+used))

    def test_labels_qt_draws_are_our_strings(self):
        self.assertEqual([], self._places(labels_drawn_by_qt))

    def test_hints_qt_draws_are_our_strings(self):
        self.assertEqual([], self._places(hints_drawn_by_qt))
        used = Counter()
        for name, source in self.files.items():
            used[name] += len(re.findall(r'\bToolTip\.text\s*:', masked(source)))
        self.assertEqual(TOOLTIPS, dict(+used))


class TestTheReader(unittest.TestCase):

    def test_bare_elements(self):
        self.assertEqual([1], bare("Text { text: name }"))
        self.assertEqual([2], bare("Item {\n  contentItem: Label { text: name; color: 'red' }\n}"))
        self.assertEqual([1], bare("component Row: QQC2.Label { text: a }"))
        # the format of an object inside, of a comment and of a string is not its own
        self.assertEqual([1], bare("Text {\n  Text { textFormat: Text.PlainText }\n}"))
        self.assertEqual([1], bare("TextArea {\n  // textFormat: Text.PlainText\n  text: 'textFormat: x'\n}"))
        self.assertEqual([], bare("Text { text: '}'; textFormat: Text.PlainText }"))
        self.assertEqual([], bare("M3Text { text: a }\nTextMetrics { text: a }\nTextInput { text: a }"))
        self.assertEqual([], bare("Label { id: probe }", 'probe'))
        self.assertEqual([1], bare("Label { id: other }", 'probe'))

    def test_where_a_binding_ends(self):
        for after in ("property point _start", "property bool _on: false", "readonly property int _left: 1",
                      "signal done", "function f() { return name }", "M3SwipeGuard { id: guard; button: name }",
                      "Behavior on x { NumberAnimation { } }", "onClicked: { open(name) }", "Layout.fillWidth: true"):
            with self.subTest(after=after):
                e, = elements("Switch {\n  text: qsTr('Max')\n  // a comment: of name\n  %s\n}" % after, ('Switch',))
                self.assertEqual("qsTr('Max')", masked(e.bindings['text']).strip().replace('___', 'Max'))
        # a condition over several lines, a string with a colon and a brace in it
        e, = elements("Switch {\n  text: a\n    ? qsTr('x: {')\n    : name\n  y: 1 }", ('Switch',))
        self.assertEqual("a\n    ? qsTr('x: {')\n    : name", e.bindings['text'])

    def test_formats(self):
        self.assertEqual([1], forbidden_formats("M3Text { textFormat: Text.AutoText }"))
        self.assertEqual([1], forbidden_formats("M3Text { textFormat: rich ? Text.MarkdownText : Text.PlainText }"))
        self.assertEqual([1], forbidden_formats("Item { onX: label.textFormat = 2 }"))
        self.assertEqual([1], forbidden_formats("M3ListItem { supportingTextFormat: 2 }"))
        self.assertEqual([], forbidden_formats("M3Text { textFormat: Text.StyledText } // not AutoText"))

    def test_labels(self):
        self.assertEqual([1], labels_drawn_by_qt("Button { text: name }"))
        self.assertEqual([1], labels_drawn_by_qt("MenuItem { text: qsTr('Open %1').arg(name) }"))
        self.assertEqual([1], labels_drawn_by_qt("MenuItem { text: a ? qsTr('Open') : wallet.name }"))
        self.assertEqual([1], labels_drawn_by_qt("ComboBox { model: servers }"))
        self.assertEqual([], labels_drawn_by_qt("MenuItem { text: a ? qsTr('A') : b ? qsTranslate('C', 'B') : '' }"))
        self.assertEqual([], labels_drawn_by_qt("Button { text: name; contentItem: M3Text { text: name } }"))

    def test_hints(self):
        self.assertEqual([1], hints_drawn_by_qt("TextField { placeholderText: wallet.name }"))
        self.assertEqual([1], hints_drawn_by_qt("M3TextField { label: qsTr('Name') + name }"))
        self.assertEqual([], hints_drawn_by_qt("M3TextField { label: qsTr('Name'); text: name }"))


if __name__ == '__main__':
    unittest.main()
