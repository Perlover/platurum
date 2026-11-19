from PyQt6.QtCore import QTranslator

from electrum.i18n import _, ngettext


class ElectrumTranslator(QTranslator):
    """Delegator for Qt translations to gettext"""
    def __init__(self, parent=None):
        super().__init__(parent)

        # explicit enumeration of translatable strings from Qt standard library, so these
        # will be included in the electrum gettext translation template
        self._strings = [_('&Undo'), _('&Redo'), _('Cu&t'), _('&Copy'), _('&Paste'), _('Select All'),
                         _('Copy &Link Location')]

    def translate(self, context, source_text: str, disambiguation, n):
        # Platurum: a numerus call carries the count (n >= 0; Qt passes -1 otherwise) and, in the disambiguation slot,
        # the English plural: qsTranslate('Ctx', '%1 peer', '%1 peers', n).arg(n). The form is chosen by the
        # language's Plural-Forms (English: by n == 1); Qt substitutes %n itself afterwards.
        if n is not None and n >= 0:
            return ngettext(source_text, disambiguation or source_text, n, context=context)
        return _(source_text, context=context)
