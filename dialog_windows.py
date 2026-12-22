"""Screen-aware sizing and lifetime management for non-modal tool dialogs."""
from PyQt5.QtCore import Qt, QPoint
from PyQt5.QtWidgets import QApplication, QLayout


def fit_dialog(dialog, width, height, margin=40):
    """Size a dialog on its parent's screen and expose native window controls."""
    dialog.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
    dialog.setWindowFlag(Qt.WindowMinimizeButtonHint, True)
    dialog.setWindowFlag(Qt.WindowCloseButtonHint, True)
    parent = dialog.parentWidget()
    screen = None
    if parent is not None:
        centre = parent.mapToGlobal(parent.rect().center())
        screen = QApplication.screenAt(centre)
    if screen is None:
        screen = dialog.screen() if hasattr(dialog, 'screen') else QApplication.primaryScreen()
    if screen is None:
        dialog.resize(width, height)
        return
    area = screen.availableGeometry()
    # Allow the layout to shrink on small screens; tool content should be scrollable.
    if dialog.layout() is not None:
        dialog.layout().setSizeConstraint(QLayout.SetNoConstraint)
    dialog.setMinimumSize(0, 0)
    w = min(width, max(1, area.width() - margin))
    h = min(height, max(1, area.height() - margin))
    dialog.resize(w, h)
    centre = parent.mapToGlobal(parent.rect().center()) if parent else area.center()
    x = max(area.left(), min(centre.x() - w // 2, area.right() - w + 1))
    y = max(area.top(), min(centre.y() - h // 2, area.bottom() - h + 1))
    dialog.move(QPoint(x, y))


def show_tool_dialog(dialog, width, height):
    """Keep a modeless tool alive until it closes."""
    parent = dialog.parentWidget()
    if parent is None:
        raise ValueError('Tool dialogs require a parent window.')
    if not hasattr(parent, '_open_tool_dialogs'):
        parent._open_tool_dialogs = set()
    dialogs = parent._open_tool_dialogs
    dialogs.add(dialog)
    dialog.setAttribute(Qt.WA_DeleteOnClose, True)
    dialog.destroyed.connect(lambda _obj=None: dialogs.discard(dialog))
    dialog.setModal(False)
    fit_dialog(dialog, width, height)
    dialog.show()

