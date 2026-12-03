"""Maya command execution, icon resolution, and native shelf drag/drop interop."""

import os
import traceback

from maya import cmds, mel
from maya import OpenMayaUI as omui

from .constants import DEFAULT_ICONS_DIR, ICON_DEFAULT
from .models import ToolItem
from .qt_compat import QtCore, QtGui, QtWidgets, get_cpp_pointer

_ICON_CACHE = {}
_PIXMAP_CACHE = {}


def clear_icon_cache():
    """Clear cached QIcon and QPixmap instances."""
    _ICON_CACHE.clear()
    _PIXMAP_CACHE.clear()


def _get_xbmlang_dirs():
    """Return existing directories from Maya's XBMLANGPATH."""
    try:
        raw = mel.eval('getenv "XBMLANGPATH";') or ''
    except Exception:
        return []
    dirs = []
    for entry in raw.split(os.pathsep):
        cleaned = entry.strip()
        if cleaned and os.path.isdir(cleaned):
            dirs.append(cleaned)
    return dirs


def resolve_icon(image_name):
    """Resolve an icon name or path to a valid QIcon with caching."""
    key = (image_name or '').strip() or ICON_DEFAULT
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached

    icon = None

    # 1. Explicit file path
    if os.path.isabs(key) and os.path.isfile(key):
        icon = QtGui.QIcon(key)

    # 2. takTools icons directory
    if icon is None or icon.isNull():
        local_path = os.path.join(DEFAULT_ICONS_DIR, key)
        if os.path.isfile(local_path):
            icon = QtGui.QIcon(local_path)

    # 3. XBMLANGPATH directories
    if icon is None or icon.isNull():
        for icon_dir in _get_xbmlang_dirs():
            candidate = os.path.join(icon_dir, key)
            if os.path.isfile(candidate):
                icon = QtGui.QIcon(candidate)
                if not icon.isNull():
                    break

    # 4. Maya Qt resource system (e.g. :/render.png)
    if icon is None or icon.isNull():
        res_icon = QtGui.QIcon(':/{}'.format(key))
        if not res_icon.isNull():
            icon = res_icon

    # 5. Fallback default icon
    if icon is None or icon.isNull():
        fallback_local = os.path.join(DEFAULT_ICONS_DIR, ICON_DEFAULT)
        if os.path.isfile(fallback_local):
            icon = QtGui.QIcon(fallback_local)
        else:
            icon = QtGui.QIcon(':/{}'.format(ICON_DEFAULT))

    _ICON_CACHE[key] = icon
    return icon


def resolve_pixmap(image_name, size, dpr=1.0):
    """Resolve an icon to a QPixmap scaled smoothly to fill `size` (logical px)."""
    key = (image_name or '').strip() or ICON_DEFAULT
    dpr_val = max(1.0, float(dpr or 1.0))
    cache_key = (key, int(size), round(dpr_val, 2))
    cached = _PIXMAP_CACHE.get(cache_key)
    if cached is not None:
        return cached

    icon = resolve_icon(key)
    target_px = max(1, int(round(size * dpr_val)))

    avail = icon.availableSizes()
    if avail:
        best = max(avail, key=lambda s: s.width() * s.height())
        src_pm = icon.pixmap(best)
    else:
        src_pm = icon.pixmap(target_px, target_px)

    if src_pm.isNull():
        src_pm = icon.pixmap(size, size)

    if not src_pm.isNull() and (src_pm.width() != target_px or src_pm.height() != target_px):
        pm = src_pm.scaled(
            target_px,
            target_px,
            QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation,
        )
    else:
        pm = src_pm

    if not pm.isNull():
        pm.setDevicePixelRatio(dpr_val)

    _PIXMAP_CACHE[cache_key] = pm
    return pm


def execute_tool(tool):
    """Execute a ToolItem command in Maya's Python __main__ or MEL environment."""
    execute_command(tool.command, tool.sourceType, label=tool.label)


def execute_command(command, source_type='python', label=''):
    """Execute a raw Python or MEL command safely."""
    cmd_text = command or ''
    if not cmd_text.strip():
        return

    lang = (source_type or 'python').lower()
    try:
        if lang == 'mel':
            mel.eval(cmd_text)
        else:
            import __main__
            compiled = compile(cmd_text, '<takTools:{}>'.format(label or 'tool'), 'exec')
            exec(compiled, __main__.__dict__)
    except Exception as exc:
        traceback.print_exc()
        cmds.warning('Tak Tools error ({}): {}'.format(label or 'Command', exc))


def extract_maya_shelf_button(source_widget):
    """Inspect a Qt drag source widget and extract Maya shelfButton attributes if applicable."""
    widget = source_widget
    depth = 0
    while widget is not None and depth < 6:
        try:
            ptr = get_cpp_pointer(widget)
            if ptr:
                full_name = omui.MQtUtil.fullName(ptr)
                if full_name and cmds.shelfButton(full_name, exists=True):
                    label = cmds.shelfButton(full_name, q=True, label=True) or ''
                    annotation = cmds.shelfButton(full_name, q=True, annotation=True) or ''
                    image1 = cmds.shelfButton(full_name, q=True, image1=True) or ICON_DEFAULT
                    overlay = cmds.shelfButton(full_name, q=True, imageOverlayLabel=True) or ''
                    command = cmds.shelfButton(full_name, q=True, command=True) or ''
                    source_type = cmds.shelfButton(full_name, q=True, sourceType=True) or 'python'

                    if not label:
                        if annotation:
                            label = annotation[:32]
                        elif command:
                            first_line = command.strip().splitlines()[0]
                            label = first_line[:32]
                        else:
                            label = 'Shelf_Button'

                    return ToolItem(
                        label=label,
                        annotation=annotation,
                        image1=image1,
                        imageOverlayLabel=overlay,
                        command=command,
                        sourceType=source_type.lower(),
                        noDefaultPopup=True,
                    )
        except Exception:
            pass

        if isinstance(widget, QtWidgets.QWidget):
            widget = widget.parentWidget()
        else:
            break
        depth += 1

    return None


def guess_source_type_from_drop(source_widget, text):
    """Heuristically determine whether dropped script text is Python or MEL."""
    w = source_widget
    for _ in range(4):
        if w is None:
            break
        obj_name = (w.objectName() or '').lower()
        if 'python' in obj_name:
            return 'python'
        if 'mel' in obj_name:
            return 'mel'
        w = w.parentWidget() if isinstance(w, QtWidgets.QWidget) else None

    stripped = (text or '').strip()
    python_hints = ('import ', 'from ', 'cmds.', 'pm.', 'om.', 'def ', 'print(')
    if any(hint in stripped for hint in python_hints):
        return 'python'
    if stripped.endswith(';'):
        return 'mel'
    return 'python'


def send_tool_to_maya_shelf(tool):
    """Create a native Maya shelfButton in the active Maya shelf tab."""
    try:
        top_shelf = mel.eval('$tmp = $gShelfTopLevel;')
        active_tab = cmds.shelfTabLayout(top_shelf, q=True, selectTab=True)
        if not active_tab:
            cmds.warning('No active Maya shelf tab found.')
            return False

        cmds.shelfButton(
            label=tool.label or 'User_Script',
            annotation=tool.annotation or '',
            image1=tool.image1 or ICON_DEFAULT,
            imageOverlayLabel=tool.imageOverlayLabel or '',
            command=tool.command or '',
            sourceType=tool.sourceType or 'python',
            parent=active_tab,
        )
        if not cmds.about(batch=True):
            cmds.inViewMessage(
                amg='Added <hl>{}</hl> to Maya shelf "{}"'.format(tool.label, active_tab),
                pos='topCenter',
                fade=True,
                fadeInTime=0.1,
                fadeOutTime=0.6,
            )
        return True
    except Exception as exc:
        cmds.warning('Failed to add button to Maya shelf: {}'.format(exc))
        return False
