"""Tak Tools entry point delegating to the Qt-based shelf_dock implementation."""

from importlib import reload

from .shelf_dock import (
    constants,
    dialogs,
    executor,
    flow_layout,
    main_window,
    models,
    qt_compat,
    widgets,
)
from . import shelf_dock

MODULE_NAME = constants.MODULE_NAME
TOOL_NAME = constants.TOOL_NAME
VERSION_MAJOR = constants.VERSION_MAJOR
VERSION_MINOR = constants.VERSION_MINOR
VERSION_MICRO = constants.VERSION_MICRO
WIN_NAME = constants.LEGACY_WIN_NAME


def _reload_submodules():
    """Reload shelf_dock submodules in dependency order when tak_tools is reloaded."""
    for mod in (
        qt_compat,
        constants,
        models,
        executor,
        flow_layout,
        widgets,
        dialogs,
        main_window,
        shelf_dock,
    ):
        reload(mod)


def UI(restore=False, if_missing=False):
    """Launch or restore the Tak Tools dockable shelf launcher."""
    if if_missing and not restore:
        from maya import cmds

        if cmds.workspaceControl(constants.WORKSPACE_CONTROL_NAME, exists=True) and qt_compat.is_valid(
            main_window.get_active_instance()
        ):
            return main_window.show_ui(restore=False, if_missing=True)

    if not restore:
        if hasattr(main_window, 'cleanup_active_instance'):
            main_window.cleanup_active_instance()
        _reload_submodules()
    return main_window.show_ui(restore=restore, if_missing=if_missing)
