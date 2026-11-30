"""BR-292 — the money-type guard: amounts are counted only by Python, in Electrum's own units (on-chain whole
satoshi, Lightning whole millisatoshi); across the Python -> QML border only QEAmount or 'qint64' carries an amount;
QML only shows and compares. A QML 'int' is a signed 32-bit integer, too narrow for a wallet's satoshi, so an amount
typed 'int' on either side of the border overflows; a sum of millisatoshi in a QML 'real' (a double) is not exact for
large amounts.

The cells of TestTreeGuard read the product sources as TEXT: they are a `linter`, never behaviour coverage. They fail
on any NEW place of the five signatures below; the places that are allowed are listed in ALLOWED_* with the reason,
the violations found and not yet fixed in KNOWN (each: file, name or line text, -> the coordinator files an item).
An entry of ALLOWED_* or KNOWN that no longer matches the tree fails too, so the lists cannot rot.

  S1  Python: pyqtSlot / pyqtProperty / pyqtSignal with an `int` type for an argument, a result or a property whose
      name is an amount (electrum/gui/qml/*.py); `int` = any integer type of NARROW_INT (the Python `int`, the Qt
      type names of 32 bits or less as strings: 'int', 'uint', 'qint32', ...)
  S2  QML: `property int` with an amount's name (components_m3/**)
  S2b QML: `property int` bound to satsInt / msatsInt, whatever its name (components_m3/**)
  S3  QML: arithmetic (+ - * / %) with satsInt / msatsInt as an operand (components_m3/**)
  S5  QML: a `signal` with an `int` argument named as an amount (components_m3/**)
  S6  QML: arithmetic (+ - * / %) inside the amount argument (the first) of a call that shows an amount — a figure
      computed in QML right where it is shown (components_m3/**). The calls: Config.formatSats / formatMilliSats /
      formatSatsForEditing / satsToUnits, the wallet's explainAmount, and the file's own functions that hand their
      first argument on to one of them (WRAPPERS, written by hand; a function of a file that does so and is not
      listed is red, as is a listed one that is gone).

What it cannot see: arithmetic over a JavaScript variable that only holds an amount (`var v = x.satsInt; v - y`), a
binding that spans lines, an amount whose name uses none of MONEY_WORDS, and a function that formats an amount it
takes as a later argument than the first. The classic `components/` QML is not packaged into the app
(contrib/android/buildozer_qml.spec) and is not scanned.

TestScanners feeds the scanners hand-written snippets (no product file), so the guard itself is proven to bite.
"""

import ast
import re
import unittest
from pathlib import Path


QML_DIR = Path(__file__).resolve().parents[2] / 'electrum' / 'gui' / 'qml'

# words (after splitting camelCase / snake_case) that make a name an amount's name
MONEY_WORDS = frozenset((
    'amount', 'amounts', 'sat', 'sats', 'msat', 'msats', 'satoshi', 'satoshis', 'millisat', 'millisats',
    'fee', 'fees', 'balance', 'balances', 'capacity', 'price', 'funds', 'funding', 'cost', 'total', 'sum',
    'value', 'withdrawable', 'sendable', 'receivable', 'spendable', 'liquidity', 'reserve', 'dust', 'btc', 'fiat',
))
# two adjacent words that make an amount's name (Electrum's lightningCanSend, canReceive, maxSend, ...)
MONEY_PAIRS = frozenset((
    ('can', 'send'), ('can', 'receive'), ('max', 'send'), ('max', 'receive'), ('min', 'send'), ('min', 'receive'),
))


def words(name):
    """'walletCanReceive' -> ['wallet', 'can', 'receive']; 'min_withdrawable_sat' -> ['min', 'withdrawable', 'sat']"""
    out = []
    for part in re.split(r'[_\W]+', name):
        out += [w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', part)]
    return out


def is_money_name(name):
    ws = words(name)
    return any(w in MONEY_WORDS for w in ws) or any(p in MONEY_PAIRS for p in zip(ws, ws[1:]))


# ---- S1: the Python side of the border -------------------------------------------------------------------------

# the integer types too narrow for an amount (BR-292 rule 2 admits QEAmount or 'qint64' only): Python's int (a Qt int,
# signed 32 bits) and the Qt type names of 32 bits or less; 'long' / 'ulong' are C's long, 32 bits on some platforms
NARROW_INT = frozenset(('int', 'uint', 'qint32', 'quint32', 'short', 'ushort', 'qint16', 'quint16', 'qint8', 'quint8',
                        'char', 'uchar', 'long', 'ulong'))


def _is_int_type(node):
    return (isinstance(node, ast.Name) and node.id == 'int') or \
        (isinstance(node, ast.Constant) and node.value in NARROW_INT)


def _call_name(node):
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return None


def scan_python(source):
    """-> [(line, name, what)] for every S1 place: an `int` slot argument / result / property / signal argument whose
    own name (the parameter, the method, the property, the signal's `arguments=` name) is an amount's name"""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params = [a.arg for a in node.args.args]
            if params and params[0] == 'self':
                params = params[1:]
            for deco in node.decorator_list:
                kind = _call_name(deco)
                if kind not in ('pyqtSlot', 'pyqtProperty'):
                    continue
                if kind == 'pyqtProperty':
                    if deco.args and _is_int_type(deco.args[0]) and is_money_name(node.name):
                        found.append((deco.lineno, node.name, 'pyqtProperty(int)'))
                    continue
                for i, t in enumerate(deco.args):
                    if _is_int_type(t) and i < len(params) and is_money_name(params[i]):
                        found.append((deco.lineno, '%s(%s)' % (node.name, params[i]), 'pyqtSlot(int) argument'))
                for kw in deco.keywords:
                    if kw.arg == 'result' and _is_int_type(kw.value) and is_money_name(node.name):
                        found.append((deco.lineno, node.name, 'pyqtSlot(result=int)'))
        elif isinstance(node, ast.Assign) and _call_name(node.value) == 'pyqtSignal':
            call = node.value
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            types = call.args[0].elts if call.args and isinstance(call.args[0], ast.List) else call.args
            names = []
            for kw in call.keywords:
                if kw.arg == 'arguments' and isinstance(kw.value, (ast.List, ast.Tuple)):
                    names = [e.value for e in kw.value.elts if isinstance(e, ast.Constant)]
            for i, t in enumerate(types):
                if not _is_int_type(t):
                    continue
                arg = names[i] if i < len(names) else None
                if (arg is not None and is_money_name(arg)) or (arg is None and any(map(is_money_name, targets))):
                    found.append((call.lineno, '%s(%s)' % (','.join(targets), arg or ''), 'pyqtSignal(int)'))
    return found


# ---- S2 / S2b / S3 / S5: the QML side ------------------------------------------------------------------------

_PROPERTY_INT = re.compile(r'^\s*(?:(?:readonly|required|default)\s+)*property\s+int\s+(\w+)(.*)$')
_SIGNAL = re.compile(r'^\s*signal\s+\w+\s*\(([^)]*)\)')
_AMOUNT_FIELD = r'\bm?satsInt\b'
_ARITH_AFTER = re.compile(_AMOUNT_FIELD + r'\s*[-+*/%](?!=)')
_ARITH_BEFORE = re.compile(r'(?<![-+=!<>*/%])[-+*/%]\s*\(?\s*[\w.\[\]]*\.m?satsInt\b')
# the calls that show an amount handed to them as their first argument (S6): Config's formatters, the wallet's amount
# object of the explanation window; with them, a file's own functions that hand their first argument on (WRAPPERS)
_CONFIG_SINKS = ('formatSats', 'formatMilliSats', 'formatSatsForEditing', 'satsToUnits')
_OBJECT_SINKS = ('explainAmount',)


def _amount_call(wrappers=()):
    """the pattern of a call that shows its first argument as an amount: Config.<sink>( or [x.]<name>( for the object
    sinks and `wrappers`"""
    names = '|'.join(sorted(set(_OBJECT_SINKS) | set(wrappers), key=lambda n: (-len(n), n)))
    return re.compile(r'\bConfig\.(?P<config>%s)\(|(?<![\w$])(?:[\w$]+\.)*(?P<name>%s)\('
                      % ('|'.join(_CONFIG_SINKS), names))


def _first_argument(line, start):
    """the text of the call's first argument, from `start` (just after the opening parenthesis)"""
    depth, quote, i = 0, None, start
    while i < len(line):
        c = line[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
        elif c in '\'"`':
            quote = c
        elif c in '([{':
            depth += 1
        elif c in ')]}':
            if depth == 0:
                break
            depth -= 1
        elif c == ',' and depth == 0:
            break
        i += 1
    return line[start:i].strip()


def _has_arithmetic(expr):
    """+ - * / % outside string literals (in the amount argument of a format call)"""
    code = re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", "''", expr)
    return re.search(r'(?<![-+=!<>*/%])[-+*/%](?![-+=])', code) is not None


def _strip_comments(text):
    """drop /* */ blocks (keeping the line count) and // tails outside string literals"""
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group(0).count('\n'), text, flags=re.S)
    lines = []
    for line in text.split('\n'):
        out, quote, i = [], None, 0
        while i < len(line):
            c = line[i]
            if quote:
                out.append(c)
                if c == '\\' and i + 1 < len(line):
                    out.append(line[i + 1])
                    i += 1
                elif c == quote:
                    quote = None
            elif c in '\'"`':
                quote = c
                out.append(c)
            elif line.startswith('//', i):
                break
            else:
                out.append(c)
            i += 1
        lines.append(''.join(out))
    return lines


_FUNCTION = re.compile(r'\bfunction\s+(\w+)\s*\(\s*(\w+)?')
_CALLED = re.compile(r'^(?:[\w$]+\.)*(\w+)\((.*)\)$', re.S)


def _code_only(line):
    """the line with its string literals emptied (their braces are not code)"""
    return re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`", "''", line)


def qml_functions(text):
    """-> [(name, first parameter or None, body)] of every named function of a QML file (the body brace-balanced,
    comments dropped, string literals emptied)"""
    code = '\n'.join(_code_only(line) for line in _strip_comments(text))
    out = []
    for m in _FUNCTION.finditer(code):
        i = code.find('{', m.end())
        if i < 0:
            continue
        depth, j = 0, i
        while j < len(code):
            if code[j] == '{':
                depth += 1
            elif code[j] == '}':
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append((m.group(1), m.group(2), code[i + 1:j]))
    return out


def _hands_on(arg, param, names):
    """True when the argument `arg` is `param` itself, or a call of one of `names` whose first argument hands it on"""
    while arg != param:
        m = _CALLED.match(arg)
        if not m or m.group(1) not in names:
            return False
        arg = _first_argument(m.group(2), 0)
    return True


def amount_wrappers(text):
    """the functions of a QML file that hand their first parameter, as it is, to a call that shows an amount (S6's
    sinks, or another such function of the file): their first argument is an amount as well"""
    funcs = [(n, p, b) for n, p, b in qml_functions(text) if p]
    found = set()
    while True:
        call = _amount_call(found)
        names = found | set(_CONFIG_SINKS) | set(_OBJECT_SINKS)
        new = {n for n, p, b in funcs if n not in found
               and any(_hands_on(_first_argument(b, m.end()), p, names) for m in call.finditer(b))}
        if not new:
            return found
        found |= new


def scan_qml(text, wrappers=()):
    """-> [(line, key, signature)]; key = the property / argument name (S2, S2b, S5), the stripped line (S3) or the
    call with its first argument (S6; the calls: S6's sinks and the file's `wrappers`)"""
    found = []
    call = _amount_call(wrappers)
    for n, line in enumerate(_strip_comments(text), 1):
        m = _PROPERTY_INT.match(line)
        if m:
            if is_money_name(m.group(1)):
                found.append((n, m.group(1), 'S2'))
            elif re.search(_AMOUNT_FIELD, m.group(2)):
                found.append((n, m.group(1), 'S2b'))
        m = _SIGNAL.match(line)
        if m:
            for arg in m.group(1).split(','):
                parts = arg.split()
                if len(parts) == 2 and parts[0] == 'int' and is_money_name(parts[1]):
                    found.append((n, parts[1], 'S5'))
        if _ARITH_AFTER.search(line) or _ARITH_BEFORE.search(line):
            found.append((n, line.strip(), 'S3'))
        for m in call.finditer(line):
            arg = _first_argument(line, m.end())
            if _has_arithmetic(arg):
                found.append((n, '%s(%s)' % (m.group('config') or m.group('name'), arg), 'S6'))
    return found


# ---- the lists ---------------------------------------------------------------------------------------------------

# (file relative to electrum/gui/qml, name): why an int is right here
ALLOWED_PY = {
    ('qeconfig.py', 'lightningPaymentFeeMaxMillionths'): 'a fee RATE in millionths of the amount, not an amount',
    ('qetxfinalizer.py', 'totalSize'): 'a transaction size in vbytes, not an amount',
}
ALLOWED_QML = {
    ('components_m3/SettingsTab.qml', 'feeIndex', 'S2'): 'an index into the list of fee caps, not an amount',
    # the channel bar: pixel widths out of the channel's amounts (geometry, not money)
    ('components_m3/controls/M3ChannelBar.qml', 'var cap = capacity.satsInt * 1000', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'l1.width = width * (cap - localCapacity.msatsInt) / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'l2.width = width * localCapacity.msatsInt / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'l2.width = width * (localCapacity.msatsInt - canSend.msatsInt) / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'l3.width = width * canSend.msatsInt / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'r2.width = width * remoteCapacity.msatsInt / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'r3.width = width * canReceive.msatsInt / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'r2.width = width * (remoteCapacity.msatsInt - canReceive.msatsInt) / twocap', 'S3'): 'geometry',
    ('components_m3/controls/M3ChannelBar.qml', 'r1.width = width * (cap - remoteCapacity.msatsInt) / twocap', 'S3'): 'geometry',
    # the remainder of whole satoshi decides whether the msat digits are shown (display, not a sum)
    ('components_m3/controls/M3AmountField.qml', 'var text = amount.msatPrecision || sats.msatsInt % 1000 != 0', 'S3'): 'display',
    # a string concatenation in a log line, not arithmetic
    ('components_m3/InvoicePage.qml', "console.log('amountOverride satsIntChanged, sats=' + invoice.amountOverride.satsInt)", 'S3'): 'log text',
    # an on-chain invoice's amount, kept in msat by the sheet's model, shown in sat: a unit for display, not a sum
    ('components_m3/ExplainMoneySheet.qml', 'formatSats(root.p.A / 1000)', 'S6'): 'display unit',
    # the same amount alone in its place (the sheet «pay», «Amount to send» of an on-chain invoice): display unit
    ('components_m3/ExplainMoneySheet.qml', '_alone(root.p.A / 1000)', 'S6'): 'display unit',
    # the shortfall of an on-chain payment, kept in msat by the sheet's model, shown in sat: display unit
    ('components_m3/ExplainMoneySheet.qml', '_alone(root.p.D / 1000)', 'S6'): 'display unit',
}
# found by the census and not fixed in this batch: (file, name or line text, signature) -> the coordinator files an item
KNOWN_PY = {}
KNOWN_QML = {
    # «Can send»: «%2 less than the Lightning balance» — the difference of two amounts subtracted in QML (BR-292 rule 3)
    # -> the coordinator files an item (the difference belongs to Python, ExplainMoney's model)
    ('components_m3/ExplainMoneySheet.qml', 'formatSats((m.lightning || 0) - (m.total || 0))', 'S6'): 'known',
    # a channel's 'below' card: «you have %1, no more than the reserve %2», %1 = the side less what is in flight, a
    # difference of millisatoshi subtracted in QML (BR-292 rule 3) -> the coordinator files an item (with the line above)
    ('components_m3/ExplainMoneySheet.qml', '_msatNum(card.L - card.P)', 'S6'): 'known',
}
# the QML functions that hand their first argument, an amount, on to a call that shows it (S6 reads their first
# argument as it reads Config.formatSats'): (file relative to electrum/gui/qml, function) -> what it shows
WRAPPERS = {
    ('components_m3/ExplainMoneySheet.qml', '_alone'): 'an amount in sat alone in its place (Config.formatSats)',
    ('components_m3/ExplainMoneySheet.qml', '_num'): 'an amount in sat inside a sub-line (Config.formatSats)',
    ('components_m3/ExplainMoneySheet.qml', '_youHave'): '«you have %1» (_num)',
    ('components_m3/ExplainMoneySheet.qml', '_nodeHas'): '«the node has %1» (_num)',
    ('components_m3/ExplainMoneySheet.qml', '_amt'): "msat -> the wallet's amount object (explainAmount)",
    ('components_m3/ExplainMoneySheet.qml', '_aloneMsat'): "a channel's amount in msat alone in its place",
    ('components_m3/ExplainMoneySheet.qml', '_msatNum'): "a channel's amount in msat inside a sub-line",
    # the made-up example's figures (design-v2 §6): grouped by the sheet itself, no formatter — listed by hand
    ('components_m3/ExplainMoneySheet.qml', '_exGroups'): "a figure of the example, its groups",
    ('components_m3/ExplainMoneySheet.qml', '_exSat'): "a figure of the example in sat",
    ('components_m3/ExplainMoneySheet.qml', '_exNum'): "a figure of the example inside a sub-line",
    ('components_m3/controls/M3AmountField.qml', '_shownText'): "the field's text of an amount object",
    ('components_m3/controls/M3AmountField.qml', '_shown'): "the field's text of an amount object (_shownText)",
}


def tree_python():
    out = set()
    for path in sorted(QML_DIR.glob('*.py')):
        for _line, name, _what in scan_python(path.read_text(encoding='utf-8')):
            out.add((path.name, name))
    return out


def tree_qml():
    out = {}
    for path in sorted((QML_DIR / 'components_m3').rglob('*.qml')):
        rel = path.relative_to(QML_DIR).as_posix()
        text = path.read_text(encoding='utf-8')
        wrappers = amount_wrappers(text) | {name for f, name in WRAPPERS if f == rel}
        for line, key, sig in scan_qml(text, wrappers):
            out.setdefault((rel, key, sig), []).append(line)
    return out


def tree_wrappers():
    """-> (the functions that hand their first argument to an amount's call, by the scanner; every named function)"""
    derived, defined = set(), set()
    for path in sorted((QML_DIR / 'components_m3').rglob('*.qml')):
        rel = path.relative_to(QML_DIR).as_posix()
        text = path.read_text(encoding='utf-8')
        derived |= {(rel, name) for name in amount_wrappers(text)}
        defined |= {(rel, name) for name, _p, _b in qml_functions(text)}
    return derived, defined


class TestTreeGuard(unittest.TestCase):
    """linter — reads electrum/gui/qml/*.py and components_m3/**.qml as text (see the module docblock)"""

    def test_python_border_has_no_int_amount(self):
        """linter: S1 over electrum/gui/qml/*.py"""
        names = tree_python()
        allowed = set(ALLOWED_PY) | set(KNOWN_PY)
        new = sorted(names - allowed)
        self.assertEqual(new, [], 'an amount typed `int` across the Python -> QML border (use QEAmount or '
                                  "'qint64'; BR-292): %r" % new)
        stale = sorted(allowed - names)
        self.assertEqual(stale, [], 'ALLOWED_PY / KNOWN_PY entries no longer in the tree, remove them: %r' % stale)

    def test_qml_has_no_int_amount_and_no_amount_arithmetic(self):
        """linter: S2, S2b, S3, S5, S6 over components_m3/**.qml"""
        places = tree_qml()
        allowed = set(ALLOWED_QML) | set(KNOWN_QML)
        new = sorted('%s:%d %s %s' % (k[0], places[k][0], k[2], k[1]) for k in places if k not in allowed)
        self.assertEqual(new, [], 'an amount as a QML `int` or amount arithmetic in QML (Python counts amounts, QML '
                                  'only shows and compares; BR-292): %r' % new)
        stale = sorted(allowed - set(places))
        self.assertEqual(stale, [], 'ALLOWED_QML / KNOWN_QML entries no longer in the tree, remove them: %r' % stale)
        repeated = sorted('%s %s x%d' % (k[0], k[1], len(places[k])) for k in allowed if len(places.get(k, ())) > 1)
        self.assertEqual(repeated, [], 'an allowed line now occurs more than once (a new place copied from it): %r'
                         % repeated)

    def test_qml_amount_wrappers_are_listed(self):
        """linter: S6's own functions over components_m3/**.qml — every function that hands its first argument on to
        a call that shows an amount is in WRAPPERS, and every entry of WRAPPERS is still a function of its file"""
        derived, defined = tree_wrappers()
        unlisted = sorted(derived - set(WRAPPERS))
        self.assertEqual(unlisted, [], 'a QML function hands its first argument on to an amount formatter: add it to '
                                       'WRAPPERS (S6 then reads its calls): %r' % unlisted)
        stale = sorted(set(WRAPPERS) - defined)
        self.assertEqual(stale, [], 'WRAPPERS entries no longer a function of their file, remove them: %r' % stale)


class TestScanners(unittest.TestCase):
    """the scanners on hand-written snippets — no product file is read"""

    def test_money_names(self):
        for name in ('amountSat', 'walletCanReceive', 'providerMaxWithdrawable', 'min_withdrawable_sat', 'msatsInt',
                     'lightningCanSend', 'feeIndex', 'setAmount', 'confirmedBalance', 'totalSize'):
            self.assertTrue(is_money_name(name), name)
        for name in ('status', 'timestamp', 'satisfied', 'count', 'stateNumber', 'height', 'sendTo', 'receiveMode',
                     'index', 'chaintips', 'margin'):
            self.assertFalse(is_money_name(name), name)

    def test_python(self):
        src = (
            'class A:\n'
            '    @pyqtSlot(int)\n'
            '    def setAmount(self, amount_sat): pass\n'          # 2: the argument
            '    @pyqtSlot(str, int)\n'
            '    def updateInvoice(self, key, status): pass\n'     # no: status
            '    @pyqtSlot(QEAmount, str, int)\n'
            '    def createRequest(self, amount, message, expiration): pass\n'   # no: the int is expiration
            '    @pyqtProperty(int, notify=x)\n'
            '    def canReceive(self): pass\n'                      # 8: the property
            "    @pyqtProperty('qint64', notify=x)\n"
            '    def balanceSat(self): pass\n'                      # no: qint64
            '    @pyqtSlot(str, result=int)\n'
            '    def feeFor(self, key): pass\n'                     # 12: the result
            "    feeChanged = pyqtSignal([str, int], arguments=['key', 'fee_sat'])\n"   # 14: the signal argument
            "    heightChanged = pyqtSignal([int], arguments=['height'])\n"           # no
            "    @pyqtSlot('uint')\n"
            '    def setLimit(self, amount_msat): pass\n'           # 16: a Qt name of 32 bits, as a string
            "    @pyqtProperty('qint32', notify=x)\n"
            '    def reserveSat(self): pass\n'                      # 18
            "    @pyqtSlot('short', result='quint32')\n"
            '    def maxSend(self, fee): pass\n'                    # 20: the argument and the result
            "    @pyqtSlot('quint64', result='qint64')\n"
            '    def spendable(self, amount): pass\n'               # no: 64 bits
        )
        self.assertEqual(sorted((line, what) for line, _n, what in scan_python(src)),
                         [(2, 'pyqtSlot(int) argument'), (8, 'pyqtProperty(int)'), (12, 'pyqtSlot(result=int)'),
                          (14, 'pyqtSignal(int)'), (16, 'pyqtSlot(int) argument'), (18, 'pyqtProperty(int)'),
                          (20, 'pyqtSlot(int) argument'), (20, 'pyqtSlot(result=int)')])

    def test_qml(self):
        qml = (
            'Item {\n'
            '    property int amountSat: 0\n'                                   # 2 S2
            '    readonly property int count: model.count\n'                    # no
            '    property int shown: wallet.balance.satsInt\n'                  # 4 S2b
            '    signal picked(int index, int feeSat)\n'                        # 5 S5
            '    // property int amountSat: 0\n'                                # no: a comment
            '    property real total: a.satsInt + b.satsInt\n'                 # 7 S3
            '    property bool more: a.msatsInt > b.msatsInt\n'                 # no: a comparison
            '    property bool ok: x.satsInt >= y.satsInt && x.satsInt != 0\n'  # no: comparisons
            '    property real d: (cap - local.msatsInt) / 2\n'                 # 10 S3
            '    property real e: x.satsInt * 1000\n'                           # 11 S3
            '    /* x.satsInt - 1 */\n'                                         # no: a comment
            "    text: Config.formatSats(a.total - a.fee, true) + ' sat'\n"     # 13 S6
            "    text: Config.formatSats(m.total || 0, true) + ' - ' + x\n"     # no: the argument has no arithmetic
            "    text: Config.formatMilliSats(n.msat * 2)\n"                    # 15 S6
            '    function _fmt(v) { return Config.formatSats(v) }\n'           # a wrapper
            "    function _say(x) {\n"
            "        return '{ has ' + root._fmt(x)\n"                         # a wrapper of the wrapper
            '    }\n'
            '    function _label(card) { return root._fmt(card.L) }\n'         # not one: its parameter is not handed on
            '    text: root._say(a.L - a.P)\n'                                 # 21 S6
            '    text: root._fmt(a.L) + root._label(a - b)\n'                  # no
            '    text: Config.satsToUnits(n.sat + 1)\n'                        # 23 S6
            '    text: wallet.explainAmount(c.msat - c.fee)\n'                 # 24 S6
            '}\n'
        )
        self.assertEqual({'_fmt', '_say'}, amount_wrappers(qml))
        self.assertEqual([(line, sig) for line, _k, sig in scan_qml(qml, {'_fmt', '_say'})],
                         [(2, 'S2'), (4, 'S2b'), (5, 'S5'), (7, 'S3'), (10, 'S3'), (11, 'S3'), (13, 'S6'),
                          (15, 'S6'), (21, 'S6'), (23, 'S6'), (24, 'S6')])


if __name__ == '__main__':
    unittest.main()
