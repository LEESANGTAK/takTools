"""Qt compatibility layer supporting both PySide2 (Maya 2017-2024) and PySide6 (Maya 2025+)."""

from maya import cmds
from maya import OpenMayaUI as omui

try:
    MAYA_VERSION = int(str(cmds.about(version=True)).split('.')[0])
except Exception:
    MAYA_VERSION = 2024

if MAYA_VERSION >= 2025:
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
        import shiboken6 as shiboken
        PYSIDE_VERSION = 6
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets
        import shiboken2 as shiboken
        PYSIDE_VERSION = 2
else:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
        import shiboken2 as shiboken
        PYSIDE_VERSION = 2
    except ImportError:
        from PySide6 import QtCore, QtGui, QtWidgets
        import shiboken6 as shiboken
        PYSIDE_VERSION = 6

if PYSIDE_VERSION >= 6:
    QAction = QtGui.QAction
else:
    QAction = QtWidgets.QAction

try:
    from maya.app.general.mayaMixin import MayaQWidgetDockableMixin
except ImportError:
    class MayaQWidgetDockableMixin(object):
        """Fallback mixin when mayaMixin is unavailable."""
        pass


def wrap_instance(ptr, base=QtWidgets.QWidget):
    """Wrap a C++ pointer into a PySide widget instance."""
    if not ptr:
        return None
    return shiboken.wrapInstance(int(ptr), base)


def get_cpp_pointer(obj):
    """Return the underlying C++ pointer address for a Qt object."""
    if obj is None:
        return 0
    return int(shiboken.getCppPointer(obj)[0])


def is_valid(obj):
    """Return True if the underlying C++ Qt object is still alive."""
    return obj is not None and bool(shiboken.isValid(obj))


def get_maya_main_window():
    """Return Maya's main window wrapped as a QWidget."""
    ptr = omui.MQtUtil.mainWindow()
    return wrap_instance(ptr, QtWidgets.QWidget)


def exec_dialog(dialog):
    """Execute a QDialog compatibly across PySide2 and PySide6."""
    if hasattr(dialog, 'exec'):
        return dialog.exec()
    return dialog.exec_()


def exec_menu(menu, global_pos):
    """Execute a QMenu compatibly across PySide2 and PySide6."""
    if hasattr(menu, 'exec'):
        return menu.exec(global_pos)
    return menu.exec_(global_pos)


def exec_drag(drag, supported_actions, default_action=None):
    """Execute a QDrag compatibly across PySide2 and PySide6."""
    fn = drag.exec if hasattr(drag, 'exec') else drag.exec_
    if default_action is not None:
        return fn(supported_actions, default_action)
    return fn(supported_actions)


def event_pos(event):
    """Return QPoint position from mouse or drop event across PySide2/PySide6."""
    if hasattr(event, 'position'):
        return event.position().toPoint()
    return event.pos()
