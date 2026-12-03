"""Dialogs for editing tools, managing shelves, preferences, and info."""

import os
import webbrowser

from maya import cmds

from .constants import (
    DEFAULT_ICONS_DIR,
    HELP_HTML_PATH,
    ICON_DEFAULT,
    Preferences,
    TOOL_NAME,
    VERSION_MAJOR,
    VERSION_MICRO,
    VERSION_MINOR,
)
from .executor import execute_command, resolve_icon, resolve_pixmap
from .models import ToolItem
from .qt_compat import QtCore, QtGui, QtWidgets, exec_dialog


class _PreviewToolButton(QtWidgets.QToolButton):
    """Compact icon preview button supporting full-scale icon and overlay text rendering."""

    def __init__(self, icon_size=44, parent=None):
        super().__init__(parent)
        self._icon_size = icon_size
        self._image_name = ICON_DEFAULT
        self._overlay = ''
        self.setFixedSize(icon_size + 2, icon_size + 2)
        self.setToolTip('Click to test-run command')
        self.setStyleSheet('QToolButton { padding: 0px; margin: 0px; border: 1px solid #555555; border-radius: 3px; }')

    def set_preview(self, image_name, overlay):
        self._image_name = image_name or ICON_DEFAULT
        self._overlay = (overlay or '').strip()
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        dpr = self.devicePixelRatioF() if hasattr(self, 'devicePixelRatioF') else float(self.devicePixelRatio())
        pm = resolve_pixmap(self._image_name, self._icon_size, dpr=dpr)
        if not pm.isNull():
            pm_dpr = pm.devicePixelRatio() or 1.0
            lw = pm.width() / pm_dpr
            lh = pm.height() / pm_dpr
            x = int(round((self.width() - lw) * 0.5))
            y = int(round((self.height() - lh) * 0.5))
            painter.drawPixmap(QtCore.QPoint(x, y), pm)

        if self._overlay:
            rect = QtCore.QRect(1, self.height() - 13, self.width() - 2, 11)
            painter.fillRect(rect, QtGui.QColor(0, 0, 0, 175))
            font = painter.font()
            font.setPointSize(7)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(245, 245, 245))
            elided = painter.fontMetrics().elidedText(
                self._overlay, QtCore.Qt.ElideRight, rect.width() - 2
            )
            painter.drawText(rect, QtCore.Qt.AlignCenter, elided)
        painter.end()


class ToolEditDialog(QtWidgets.QDialog):
    """Modeless dialog to create or edit a single ToolItem."""

    toolAccepted = QtCore.Signal(object)

    def __init__(self, tool=None, title='Edit Shelf Button', parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.setWindowModality(QtCore.Qt.NonModal)
        self.setMinimumWidth(460)
        self.resize(520, 480)
        self._base_tool = tool.clone() if tool is not None else ToolItem()
        self._resource_browser = None

        self._build_ui()
        self._load_tool(self._base_tool)

    def _build_ui(self):
        main_layout = QtWidgets.QVBoxLayout(self)

        # Header: Icon Preview + Label + Tooltip
        top_layout = QtWidgets.QHBoxLayout()
        self.preview_btn = _PreviewToolButton(icon_size=48, parent=self)
        self.preview_btn.clicked.connect(self._test_run)
        top_layout.addWidget(self.preview_btn, 0, QtCore.Qt.AlignTop)

        form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.ExpandingFieldsGrow)

        self.label_edit = QtWidgets.QLineEdit()
        self.label_edit.setPlaceholderText('Tool label...')
        form.addRow('Label:', self.label_edit)

        self.tooltip_edit = QtWidgets.QLineEdit()
        self.tooltip_edit.setPlaceholderText('Tooltip description...')
        form.addRow('Tooltip:', self.tooltip_edit)

        self.overlay_edit = QtWidgets.QLineEdit()
        self.overlay_edit.setPlaceholderText('Short icon overlay text...')
        self.overlay_edit.textChanged.connect(self._update_preview)
        form.addRow('Overlay Label:', self.overlay_edit)

        icon_row = QtWidgets.QHBoxLayout()
        self.icon_edit = QtWidgets.QLineEdit()
        self.icon_edit.setPlaceholderText(ICON_DEFAULT)
        self.icon_edit.textChanged.connect(self._update_preview)
        icon_row.addWidget(self.icon_edit, 1)

        maya_res_btn = QtWidgets.QToolButton()
        maya_res_btn.setIcon(resolve_icon('factoryIcon.png'))
        maya_res_btn.setToolTip('Browse Maya Built-in Icons')
        maya_res_btn.clicked.connect(self._open_resource_browser)
        icon_row.addWidget(maya_res_btn)

        icon_maker_btn = QtWidgets.QToolButton()
        icon_maker_btn.setIcon(resolve_icon('UVEditorSnapshot.png'))
        icon_maker_btn.setToolTip('Open Icon Maker')
        icon_maker_btn.clicked.connect(self._open_icon_maker)
        icon_row.addWidget(icon_maker_btn)

        browse_btn = QtWidgets.QToolButton()
        browse_btn.setIcon(resolve_icon('fileOpen.png'))
        browse_btn.setToolTip('Browse Icon File')
        browse_btn.clicked.connect(self._browse_icon_file)
        icon_row.addWidget(browse_btn)

        form.addRow('Icon:', icon_row)
        top_layout.addLayout(form, 1)
        main_layout.addLayout(top_layout)

        # Command Language + Test Run
        lang_row = QtWidgets.QHBoxLayout()
        lang_row.addWidget(QtWidgets.QLabel('Command Language:'))
        self.python_radio = QtWidgets.QRadioButton('Python')
        self.mel_radio = QtWidgets.QRadioButton('MEL')
        lang_row.addWidget(self.python_radio)
        lang_row.addWidget(self.mel_radio)
        lang_row.addStretch(1)

        test_btn = QtWidgets.QPushButton('Test Run')
        test_btn.clicked.connect(self._test_run)
        lang_row.addWidget(test_btn)
        main_layout.addLayout(lang_row)

        # Command Editor
        self.command_edit = QtWidgets.QPlainTextEdit()
        mono = QtGui.QFont('Consolas')
        mono.setStyleHint(QtGui.QFont.Monospace)
        mono.setPointSize(10)
        self.command_edit.setFont(mono)
        if hasattr(self.command_edit, 'setTabStopDistance'):
            self.command_edit.setTabStopDistance(28)
        else:
            self.command_edit.setTabStopWidth(28)
        main_layout.addWidget(self.command_edit, 1)

        # Dialog Buttons
        btn_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        main_layout.addWidget(btn_box)

    def _load_tool(self, tool):
        self.label_edit.setText(tool.label or '')
        self.tooltip_edit.setText(tool.annotation or '')
        self.overlay_edit.setText(tool.imageOverlayLabel or '')
        self.icon_edit.setText(tool.image1 or ICON_DEFAULT)
        if (tool.sourceType or 'python').lower() == 'mel':
            self.mel_radio.setChecked(True)
        else:
            self.python_radio.setChecked(True)
        self.command_edit.setPlainText(tool.command or '')
        self._update_preview()

    def _update_preview(self):
        self.preview_btn.set_preview(
            self.icon_edit.text().strip() or ICON_DEFAULT,
            self.overlay_edit.text(),
        )

    def _test_run(self):
        lang = 'mel' if self.mel_radio.isChecked() else 'python'
        execute_command(
            self.command_edit.toPlainText(),
            source_type=lang,
            label=self.label_edit.text().strip() or 'Test',
        )

    def _open_resource_browser(self):
        from importlib import reload
        from ..pipeline import takMayaResourceBrowser as tmrb

        reload(tmrb)
        tmrb.TakMayaResourceBrowser.showUI(callback=self._on_icon_picked)

    def _on_icon_picked(self, icon_name):
        if icon_name:
            self.icon_edit.setText(icon_name)

    def _open_icon_maker(self):
        from importlib import reload
        from ..common import iconMaker as im

        reload(im)
        gui = im.IconMakerGUI()
        gui.show()

    def _browse_icon_file(self):
        start_dir = DEFAULT_ICONS_DIR if os.path.isdir(DEFAULT_ICONS_DIR) else ''
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            'Select Icon Image',
            start_dir,
            'Images (*.png *.xpm *.bmp *.svg *.jpg);;All Files (*)',
        )
        if not file_path:
            return
        norm_icons = os.path.normcase(os.path.abspath(DEFAULT_ICONS_DIR))
        norm_chosen = os.path.normcase(os.path.dirname(os.path.abspath(file_path)))
        if norm_chosen == norm_icons:
            self.icon_edit.setText(os.path.basename(file_path))
        else:
            self.icon_edit.setText(file_path.replace('\\', '/'))

    def get_tool(self):
        """Return a ToolItem populated with the dialog inputs."""
        result = self._base_tool.clone()
        result.label = self.label_edit.text().strip() or 'User_Script'
        result.annotation = self.tooltip_edit.text().strip()
        result.imageOverlayLabel = self.overlay_edit.text()
        result.image1 = self.icon_edit.text().strip() or ICON_DEFAULT
        result.sourceType = 'mel' if self.mel_radio.isChecked() else 'python'
        result.command = self.command_edit.toPlainText()
        result.noDefaultPopup = True
        return result

    def accept(self):
        self.toolAccepted.emit(self.get_tool())
        super().accept()


class ShelfManagerDialog(QtWidgets.QDialog):
    """Dialog for reordering, creating, renaming, and deleting tabs and frames."""

    shelvesChanged = QtCore.Signal(str)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle('Manage Shelves & Tabs')
        self.resize(440, 420)
        self._build_ui()
        self._populate()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)

        top_bar = QtWidgets.QHBoxLayout()
        up_btn = QtWidgets.QPushButton('Move Up')
        up_btn.clicked.connect(lambda: self._move_selected(-1))
        down_btn = QtWidgets.QPushButton('Move Down')
        down_btn.clicked.connect(lambda: self._move_selected(1))
        add_btn = QtWidgets.QPushButton('Add Frame...')
        add_btn.clicked.connect(self._add_section)
        rename_btn = QtWidgets.QPushButton('Rename...')
        rename_btn.clicked.connect(self._rename_selected)
        del_btn = QtWidgets.QPushButton('Delete')
        del_btn.clicked.connect(self._delete_selected)

        for btn in (up_btn, down_btn, add_btn, rename_btn, del_btn):
            top_bar.addWidget(btn)
        layout.addLayout(top_bar)

        self.list_widget = QtWidgets.QListWidget()
        layout.addWidget(self.list_widget, 1)

        close_btn = QtWidgets.QPushButton('Close')
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, 0, QtCore.Qt.AlignRight)

    def _populate(self, select_id=None):
        self.list_widget.clear()
        target_row = -1
        for idx, sec in enumerate(self.store.task_sections):
            text = '{}  >  {}   ({} tools)'.format(
                sec.tab_name, sec.frame_name, len(sec.tools)
            )
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.UserRole, sec.shelf_id)
            self.list_widget.addItem(item)
            if select_id and sec.shelf_id == select_id:
                target_row = idx
        if target_row >= 0:
            self.list_widget.setCurrentRow(target_row)

    def _current_section(self):
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return self.store.get_section(item.data(QtCore.Qt.UserRole))

    def _move_selected(self, direction):
        sec = self._current_section()
        if sec is None:
            return
        idx = self.store.task_sections.index(sec)
        target = idx + direction
        if not (0 <= target < len(self.store.task_sections)):
            return
        sections = list(self.store.task_sections)
        sections[idx], sections[target] = sections[target], sections[idx]
        self.store.reorder_sections(sections, auto_save=True)
        self._populate(select_id=sec.shelf_id)
        self.shelvesChanged.emit(sec.tab_name)

    def _add_section(self):
        cur = self._current_section()
        default_val = '{}_NewFrame'.format(cur.tab_name) if cur else 'Misc_NewFrame'
        text, ok = QtWidgets.QInputDialog.getText(
            self,
            'Add Frame',
            'Enter "TabName_FrameName":',
            QtWidgets.QLineEdit.Normal,
            default_val,
        )
        if not ok or not text.strip():
            return
        if '_' not in text:
            QtWidgets.QMessageBox.warning(
                self, 'Invalid Name', 'Format must be "TabName_FrameName".'
            )
            return
        tab_name, frame_name = text.strip().split('_', 1)
        try:
            sec = self.store.add_section(tab_name, frame_name, auto_save=True)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, 'Error', str(exc))
            return
        self._populate(select_id=sec.shelf_id)
        self.shelvesChanged.emit(sec.tab_name)

    def _rename_selected(self):
        sec = self._current_section()
        if sec is None:
            return
        text, ok = QtWidgets.QInputDialog.getText(
            self,
            'Rename Frame',
            'Enter "TabName_FrameName":',
            QtWidgets.QLineEdit.Normal,
            sec.shelf_id,
        )
        if not ok or not text.strip() or text.strip() == sec.shelf_id:
            return
        if '_' not in text:
            QtWidgets.QMessageBox.warning(
                self, 'Invalid Name', 'Format must be "TabName_FrameName".'
            )
            return
        tab_name, frame_name = text.strip().split('_', 1)
        try:
            self.store.rename_section(sec, tab_name, frame_name, auto_save=True)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, 'Error', str(exc))
            return
        self._populate(select_id=sec.shelf_id)
        self.shelvesChanged.emit(sec.tab_name)

    def _delete_selected(self):
        sec = self._current_section()
        if sec is None:
            return
        ans = QtWidgets.QMessageBox.question(
            self,
            'Delete Frame',
            'Delete "{}" and its JSON file?'.format(sec.display_location),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        tab = sec.tab_name
        self.store.delete_section(sec, auto_save=True)
        self._populate()
        self.shelvesChanged.emit(tab)


class PreferencesDialog(QtWidgets.QDialog):
    """Preferences dialog writing to data/preferences.ini."""

    preferencesApplied = QtCore.Signal(object)

    def __init__(self, prefs, tab_names, parent=None):
        super().__init__(parent)
        self.prefs = prefs
        self.setWindowTitle('{} Preferences'.format(TOOL_NAME))
        self.setMinimumWidth(340)

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.outliner_spin = QtWidgets.QSpinBox()
        self.outliner_spin.setRange(10, 85)
        self.outliner_spin.setSuffix('%')
        self.outliner_spin.setValue(prefs.outliner_percentage)
        form.addRow('Outliner Percentage:', self.outliner_spin)

        self.common_rows_spin = QtWidgets.QSpinBox()
        self.common_rows_spin.setRange(1, 10)
        self.common_rows_spin.setValue(prefs.common_tab_num_rows)
        form.addRow('Common Tab Max Rows:', self.common_rows_spin)

        self.default_tab_combo = QtWidgets.QComboBox()
        for t in tab_names:
            self.default_tab_combo.addItem(t)
        idx = self.default_tab_combo.findText(prefs.default_task_tab)
        if idx >= 0:
            self.default_tab_combo.setCurrentIndex(idx)
        form.addRow('Default Task Tab:', self.default_tab_combo)

        self.icon_size_spin = QtWidgets.QSpinBox()
        self.icon_size_spin.setRange(16, 96)
        self.icon_size_spin.setSingleStep(4)
        self.icon_size_spin.setSuffix(' px')
        self.icon_size_spin.setValue(prefs.icon_size)
        form.addRow('Icon Size:', self.icon_size_spin)

        self.cols_spin = QtWidgets.QSpinBox()
        self.cols_spin.setRange(3, 30)
        self.cols_spin.setValue(prefs.num_icons_per_row)
        form.addRow('Preferred Icons Per Row:', self.cols_spin)

        layout.addLayout(form)

        btn_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel
        )
        btn_box.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self._apply)
        btn_box.accepted.connect(self._ok)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _collect_prefs(self):
        return Preferences(
            outliner_percentage=self.outliner_spin.value(),
            common_tab_num_rows=self.common_rows_spin.value(),
            default_task_tab=self.default_tab_combo.currentText() or self.prefs.default_task_tab,
            icon_size=self.icon_size_spin.value(),
            num_icons_per_row=self.cols_spin.value(),
        )

    def _apply(self):
        new_prefs = self._collect_prefs()
        new_prefs.save()
        self.prefs = new_prefs
        self.preferencesApplied.emit(new_prefs)

    def _ok(self):
        self._apply()
        self.accept()


def show_hotkeys_dialog(parent=None):
    """Display Tak Tools hotkeys summary."""
    message = (
        '# Marking Menu\n'
        'Shift + 1 + LMB: Display Marking Menu\n'
        'Shift + 2 + LMB: Select Marking Menu\n'
        'Shift + 3 + LMB: Rigging Marking Menu\n'
        'Shift + 4 + LMB: Skinning Marking Menu\n\n'
        '# Display\n'
        'Alt + C: Toggle Vertex Color\n'
        'Alt + F: Toggle Color Feedback\n'
        'Alt + W: Toggle Wireframe on Shaded\n\n'
        '# Selection\n'
        'Ctrl + Alt + E: To Edge Loop\n'
        'Ctrl + Alt + S: Selection Component Toggle\n'
        'Ctrl + Alt + A: Select All in Hierarchy\n\n'
        '# Rigging\n'
        'Alt + Shift + D: Delete History\n'
        'Alt + Shift + C: Create Joint on Center\n\n'
        '# Skinning\n'
        'Alt + Shift + Z: Go to Bind Pose\n'
        'Alt + Shift + X: Toggle Deformers'
    )
    QtWidgets.QMessageBox.information(parent, '{} - Hotkeys'.format(TOOL_NAME), message)


def show_about_dialog(parent=None):
    """Display About Tak Tools dialog."""
    import time

    message = (
        'Author: Sangtak Lee\n'
        'Contact: https://ta-note.com\n\n'
        'Created: 12/22/2015\n'
        'Version: {}.{}.{} (Qt)\n\n'
        'Custom shelf dock to organize Maya tools efficiently.\n'
        '{} Sangtak Lee, All rights reserved.'
    ).format(VERSION_MAJOR, VERSION_MINOR, VERSION_MICRO, time.localtime().tm_year)
    QtWidgets.QMessageBox.information(parent, 'About {}'.format(TOOL_NAME), message)


def open_help_documentation(parent=None):
    """Open the local HTML user guide in the system default web browser."""
    help_path = os.path.normpath(HELP_HTML_PATH)
    if not os.path.isfile(help_path):
        QtWidgets.QMessageBox.warning(
            parent,
            '{} - Help'.format(TOOL_NAME),
            'Help file not found:\n{}'.format(help_path),
        )
        return False

    url = QtCore.QUrl.fromLocalFile(help_path)
    opened = QtGui.QDesktopServices.openUrl(url)
    if not opened:
        opened = webbrowser.open(url.toString())
    return bool(opened)


def open_tool_edit_dialog(
    tool=None,
    title='Edit Shelf Button',
    on_accepted=None,
    parent=None,
):
    """Open a non-modal ToolEditDialog so executed tools remain interactive."""
    dlg = ToolEditDialog(tool=tool, title=title, parent=parent)
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
    if on_accepted is not None:
        dlg.toolAccepted.connect(on_accepted)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg


def run_tool_edit_dialog(tool=None, title='Edit Shelf Button', parent=None):
    """Open ToolEditDialog and return updated ToolItem or None if cancelled."""
    dlg = ToolEditDialog(tool=tool, title=title, parent=parent)
    accepted = exec_dialog(dlg)
    if accepted == QtWidgets.QDialog.Accepted:
        return dlg.get_tool()
    return None
