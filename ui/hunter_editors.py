"""Transfer one live file between the visual and game-specific editors."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QLabel
from ui.editor_widgets import editor_strip


def snapshot(handler):
    """Serialize without clearing undo history, accepting a save, or changing the file monitor."""
    from file_handlers.base_handler import DocumentHandler
    from file_handlers.motfsm.motfsm_handler import MotfsmHandler
    if isinstance(handler, DocumentHandler):
        return handler.document.write()
    if isinstance(handler, MotfsmHandler):
        return handler.rebuild()
    return handler.motlist_file.write() if handler.supports_editing() else handler.raw_data


def editor_bar(tab, pair, warning=""):
    strip, row = editor_strip()
    select = QComboBox(strip)
    select.addItem(tab.tr("Visual editor"))
    select.addItem(tab.tr("Monster Hunter tools"))
    index = int(isinstance(tab.handler, pair[1]))
    select.setCurrentIndex(index)
    select.setToolTip(tab.tr("Switch editors with current changes. Undo history restarts."))
    row.addWidget(select)
    if warning:
        message = QLabel(tab.tr("Visual editor unavailable"), strip)
        message.setToolTip(warning)
        row.addWidget(message)
    row.addStretch(1)

    def activate(choice):
        if choice != index:
            select.setCurrentIndex(index)
            tab.switch_editor(pair[choice])

    select.activated.connect(activate)
    return strip
