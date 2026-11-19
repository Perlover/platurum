import os
import shutil
import tempfile

from electrum import i18n
from electrum.i18n import _

from . import ElectrumTestCase
from .i18n_fixtures import TOOL, po_text


def syntax_check_decorator(translator):
    """Platurum (track i18n-core, B2): the cases below measure the app's real _(). The answer of `translator` for the
    source becomes a one-entry Electrum catalog (ru_RU), compiled by the shipped compiler into a fresh directory and
    loaded by set_language; _(source) is asked; the loader is restored afterwards (both catalogs Null, both
    directory globals as they were)."""
    def through_the_real_loader(src: str) -> str:
        dst = translator(src)
        saved = (i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR)
        tmp = tempfile.mkdtemp(prefix='i18n-syntax-')
        try:
            po = os.path.join(tmp, 'ru_RU.po')
            with open(po, 'w', encoding='utf-8') as f:
                f.write(po_text([dict(id=src, str=dst)]))
            TOOL.compile_po(po, os.path.join(tmp, 'electrum', 'ru_RU', 'LC_MESSAGES', 'electrum.mo'))
            i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = os.path.join(tmp, 'electrum'), os.path.join(tmp, 'no-fork')
            i18n.set_language('ru_RU')
            return _(src)
        finally:
            i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = saved
            i18n._language = i18n._get_null_translations()
            i18n._fork_language = i18n._get_null_translations()
            shutil.rmtree(tmp, ignore_errors=True)
    return through_the_real_loader


class TestSyntaxChecks(ElectrumTestCase):
    # convention: source strings are lowercase, dest strings are uppercase

    def test_no_format(self):
        src, dst = ("hello there", "HELLO THEEEEERE")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_malformed_src_string_raises(self):
        # Platurum (B2): _() checks a source against a translation it has found, so a malformed source raises only
        # when a catalog holds a translation for it; with none, the source is shown as it is
        src, dst = ("hel{lo there", "HELLO THE{}RE")
        with self.assertRaises(ValueError):
            syntax_check_decorator(lambda x: dst)(src)
        i18n.set_language('en_UK')
        self.assertEqual(src, _(src))

    def test_malformed_dst_string_gets_rejected(self):
        src, dst = ("hel{}lo there", "HELLO THE{RE")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there", "HELLO THE{RE")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there", "HELLO THE{{}RE")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))

    def test_simple_substitution(self):
        src, dst = ("hel{}lo there", "HELLO THE{}RE")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{}lo {} there {}", "HELLO {} THE{}RE {}")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_positional_substitution(self):
        src, dst = ("hel{0}lo there", "HELLO THE{0}RE")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{0}lo there {1}", "HELLO THE{0}RE {1}")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{0}lo {2} there {1}", "HELLO THE{0}RE {2} {1}")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_keyword_substitution(self):
        src, dst = ("hello there {title}. {name}. welc", "HELLO THERE {title}. {name}. WELC")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_mixed_sub(self):
        src, dst = ("{1} aaa {qq} {0} bbb", "{1} AAA {qq} {0} BBB")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("{1} aaa {pp} {qq} {0} bbb", "{1} AAA {pp} {qq} {0} BBB")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_allow_reordering_replacement_fields(self):  # language-flexibility
        src, dst = ("time left: {0} minutes, {1} seconds", "TIME LEFT: {1} SECONDS, {0} MINUTES")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("{1} aaa {pp} {qq} {0} bbb", "{qq} AAA {0} {1} {pp} BBB")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_replacement_field_name_cannot_change(self):
        # rejects:
        src, dst = ("hel{}lo there", "HELLO THE{RE}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{}lo there", "HELLO THE{0}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{0}lo there", "HELLO THE{}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{0}lo there", "HELLO THE{RE}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{RE}lo there", "HELLO THE{}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hel{RE}lo there", "HELLO THE{0}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        # we only check the set of field_names is invariant, so this is allowed:
        src, dst = ("hello there {} {} {} {p} {q}", "HELLO THERE {} {q} {q} {p} {q}")
        self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_replacement_field_count_cannot_change(self):
        # rejects:
        src, dst = ("hello there", "HELLO THERE {}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there", "HELLO {} {} THERE")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello {} there", "HELLO THERE {} {}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there {}", "HELLO THERE")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there {p} {q} {r}", "HELLO THERE {p} {q}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there {p} {q} {r}", "HELLO THERE {p} {q} {r} {s}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))
        src, dst = ("hello there {p} {0}", "HELLO THERE {p}")
        self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))


class TestPlaturumFormatRule(ElectrumTestCase):
    """Platurum (track i18n-core, C5): the rule of electrum/i18n_rules.py, asked through the real _()
    (syntax_check_decorator). A translation that only moves its fields is shown; one that loses, adds or renames a
    field, a Qt marker or a rich-text tag is refused (the source is shown)."""

    def test_moved_field_is_accepted(self):  # the old rule refused these (literal-chunk count)
        for src, dst in [("Open {} file", "Открыть файл {}"), ("{} ago", "ПРОШЛО: {}"),
                         ("in {} blocks", "{} BLOCKS LATER"), ("Fee: {} sat", "{} SAT FEE")]:
            with self.subTest(src=src):
                self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))

    def test_lost_added_renamed_field_is_refused(self):
        for src, dst in [("Open {} file", "OPEN FILE"), ("Open {} file", "OPEN {} {} FILE"),
                         ("Open {} file", "OPEN {0} FILE"), ("Send {amount}", "SEND {sum}")]:
            with self.subTest(dst=dst):
                self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))

    def test_qt_markers(self):
        accepted = [("Pay %1 to %2", "TO %2 PAY %1"), ("%1 peers", "%L1 PEERS"), ("%n days", "%n DAYS")]
        refused = [("Pay %1 to %2", "PAY %1"), ("Pay %1 to %2", "PAY %1 TO %3"), ("%1 sat", "SAT"),
                   ("%n days", "%1 DAYS")]
        for src, dst in accepted:
            with self.subTest(dst=dst):
                self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        for src, dst in refused:
            with self.subTest(dst=dst):
                self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))

    def test_rich_text_tags(self):
        accepted = [("<no label>", "<без метки>"), ("<b>{}</b> sat", "<B>{}</B> САТ"), ("a<br>b", "A<br/>B"),
                    ('<a href="x">{}</a>', '<a href="y">{}</a>')]
        refused = [("<b>{}</b> sat", "{}</b> САТ"), ("a<br>b", "A B"), ("x", "<i>X</i>")]
        for src, dst in accepted:
            with self.subTest(dst=dst):
                self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        for src, dst in refused:
            with self.subTest(dst=dst):
                self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))

    def test_a_tag_opens_and_closes_as_in_the_source(self):  # closes the hole of the fixer's own mutation
        accepted = [("<b>{}</b> sat", "<b>{} САТ</b>")]
        refused = [("<b>{}</b> sat", "<b>{}<b> САТ"), ("<i>{}</i>", "</i>{}</i>")]
        for src, dst in accepted:
            with self.subTest(dst=dst):
                self.assertEqual(dst, syntax_check_decorator(lambda x: dst)(src))
        for src, dst in refused:
            with self.subTest(dst=dst):
                self.assertEqual(src, syntax_check_decorator(lambda x: dst)(src))

    def test_single_value_plural_form_may_omit_its_only_placeholder(self):
        from electrum.i18n_rules import is_safe
        self.assertTrue(is_safe("{} channels", "ONE CHANNEL", may_omit_single_placeholder=True))
        self.assertFalse(is_safe("{} channels", "ONE CHANNEL"))
        self.assertFalse(is_safe("{} of {} sat", "ONE OF {} SAT", may_omit_single_placeholder=True))
        self.assertFalse(is_safe("{} of {} sat", "ONE", may_omit_single_placeholder=True))
