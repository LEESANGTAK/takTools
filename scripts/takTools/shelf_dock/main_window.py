"""Main dockable Qt window for Tak Tools."""

from distutils.dir_util import copy_tree
import os
import subprocess

from maya import cmds
from maya import OpenMayaUI as omui

from .constants import (
    COMMON_SHELF_ID,
    LEGACY_DOCK_NAME,
    LEGACY_WIN_NAME,
    MODULE_PATH_POSIX,
    OUTLINER_PANEL_NAME,
    Preferences,
    SHELVES_DATA_PATH,
    SUBPROCESS_NO_WINDOW,
    TOOL_NAME,
    WORKSPACE_CONTROL_NAME,
)
from .dialogs import (
    PreferencesDialog,
    ShelfManagerDialog,
    open_help_documentation,
    open_tool_edit_dialog,
    show_about_dialog,
    show_hotkeys_dialog,
)
from .executor import execute_tool, send_tool_to_maya_shelf
from .models import ShelfStore, ToolItem
from .qt_compat import (
    MAYA_VERSION,
    MayaQWidgetDockableMixin,
    QAction,
    QtCore,
    QtWidgets,
    exec_dialog,
    get_cpp_pointer,
    get_maya_main_window,
    is_valid,
)
from .widgets import (
    CollapsibleFrame,
    DragHoverTabWidget,
    InlineSearchResultsWidget,
    LocatePopupOverlay,
    SHELF_BUTTON_PAD,
    SHELF_FLOW_H_SPACING,
    SHELF_FLOW_MARGIN,
    SHELF_FLOW_V_SPACING,
    SHELF_FRAME_BORDER,
    ShelfContainerWidget,
)

_ACTIVE_DOCK_INSTANCE = None
TAB_PANE_BORDER = 1
TAB_BODY_H_MARGIN = 4


_NON_KEYPAD_MODIFIERS = (
    QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier | QtCore.Qt.MetaModifier
)
_SEARCH_INPUT_CLAIMED_KEYS = (
    QtCore.Qt.Key_Return,
    QtCore.Qt.Key_Enter,
    QtCore.Qt.Key_Escape,
    QtCore.Qt.Key_Up,
    QtCore.Qt.Key_Down,
)


class _SearchLineEdit(QtWidgets.QLineEdit):
    """Search input that claims Return/Enter/Escape/Up/Down before Maya shortcuts."""

    escapePressed = QtCore.Signal()
    navigateRequested = QtCore.Signal(int)

    def event(self, event):
        if (
            event.type() == QtCore.QEvent.ShortcutOverride
            and event.key() in _SEARCH_INPUT_CLAIMED_KEYS
            and not (event.modifiers() & _NON_KEYPAD_MODIFIERS)
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if not (event.modifiers() & _NON_KEYPAD_MODIFIERS):
            key = event.key()
            if key == QtCore.Qt.Key_Escape:
                self.escapePressed.emit()
                event.accept()
                return
            if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                super().keyPressEvent(event)
                event.accept()
                return
            if key == QtCore.Qt.Key_Up:
                self.navigateRequested.emit(-1)
                event.accept()
                return
            if key == QtCore.Qt.Key_Down:
                self.navigateRequested.emit(1)
                event.accept()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if (
            event.key() in _SEARCH_INPUT_CLAIMED_KEYS
            and not (event.modifiers() & _NON_KEYPAD_MODIFIERS)
        ):
            event.accept()
            return
        super().keyReleaseEvent(event)


def _get_scrollbar_extent():
    try:
        app = QtWidgets.QApplication.instance()
        style = app.style() if app is not None else None
        if is_valid(style):
            return max(18, int(style.pixelMetric(QtWidgets.QStyle.PM_ScrollBarExtent)))
    except Exception:
        pass
    return 18


class TakToolsDockWidget(MayaQWidgetDockableMixin, QtWidgets.QWidget):
    """Main dockable Tak Tools shelf launcher + Outliner panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('takTools')
        self.setWindowTitle(TOOL_NAME)

        self.prefs = Preferences.load()
        self.store = ShelfStore()
        self.store.load_all()
        self.store.capture_backup()

        self._section_containers = {}
        self._collapsible_frames = {}
        self._sub_dialogs = []
        self._outliner_layout = None
        self._locate_overlay = None
        self._initial_layout_seq = 0

        self._build_ui()
        self._rebuild_all_shelves(select_tab=self.prefs.default_task_tab)
        self._apply_splitter_sizes()

    def compute_preferred_width(self):
        """Compute dock width required to display num_icons_per_row buttons cleanly."""
        btn_size = self.prefs.icon_size + SHELF_BUTTON_PAD
        cols = self.prefs.num_icons_per_row
        container_w = (
            cols * btn_size
            + max(0, cols - 1) * SHELF_FLOW_H_SPACING
            + SHELF_FLOW_MARGIN * 2
        )

        root_h = 4
        try:
            root_layout = self.layout()
            if is_valid(root_layout):
                margins = root_layout.contentsMargins()
                root_h = margins.left() + margins.right()
        except RuntimeError:
            pass

        common_frame_w = 2
        try:
            common_scroll = getattr(self, 'common_scroll', None)
            if is_valid(common_scroll):
                cm = common_scroll.contentsMargins()
                common_frame_w = max(common_scroll.frameWidth() * 2, cm.left() + cm.right())
        except RuntimeError:
            pass
        task_overhead = TAB_PANE_BORDER * 2 + TAB_BODY_H_MARGIN * 2 + SHELF_FRAME_BORDER * 2

        vbar_w = _get_scrollbar_extent()

        overhead = root_h + max(common_frame_w, task_overhead) + vbar_w + 2
        return max(240, container_w + overhead)

    def compute_common_height(self):
        """Compute Common scroll area height for common_tab_num_rows without vertical scrollbar."""
        rows = self.prefs.common_tab_num_rows
        btn_size = self.prefs.icon_size + SHELF_BUTTON_PAD
        content_h = max(
            self.prefs.icon_size + 8,
            rows * btn_size
            + max(0, rows - 1) * SHELF_FLOW_V_SPACING
            + SHELF_FLOW_MARGIN * 2,
        )
        frame_h = 2
        try:
            common_scroll = getattr(self, 'common_scroll', None)
            if is_valid(common_scroll):
                cm = common_scroll.contentsMargins()
                frame_h = max(common_scroll.frameWidth() * 2, cm.top() + cm.bottom())
        except RuntimeError:
            pass
        return content_h + frame_h + 2

    def sizeHint(self):
        try:
            return QtCore.QSize(self.compute_preferred_width(), 900)
        except Exception:
            return QtCore.QSize(528, 900)

    # ---- UI Construction ----
    def _build_ui(self):
        root_layout = QtWidgets.QVBoxLayout(self)
        root_layout.setObjectName('takToolsRootLayout')
        root_layout.setContentsMargins(2, 2, 2, 2)
        root_layout.setSpacing(2)

        # Menu Bar
        self.menu_bar = QtWidgets.QMenuBar(self)
        self._build_menus()
        root_layout.addWidget(self.menu_bar)

        # Search Bar
        search_row = QtWidgets.QHBoxLayout()
        search_row.setContentsMargins(2, 2, 2, 2)
        search_row.setSpacing(4)

        self.search_edit = _SearchLineEdit(self)
        self.search_edit.setPlaceholderText('Search tools... (Enter: run, Esc: clear)')
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.returnPressed.connect(self._on_search_return)
        self.search_edit.escapePressed.connect(self.clear_search)
        self.search_edit.navigateRequested.connect(self._on_search_navigate)
        search_row.addWidget(self.search_edit, 1)

        root_layout.addLayout(search_row)

        # Main Vertical Splitter (Top: Shelves/Search, Bottom: Outliner)
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical, self)
        self.main_splitter.setObjectName('takToolsMainSplitter')
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setStyleSheet(
            'QSplitter#takToolsMainSplitter::handle {'
            '  background-color: #282828;'
            '  height: 4px;'
            '}'
            'QSplitter#takToolsMainSplitter::handle:hover {'
            '  background-color: #5285A6;'
            '}'
        )
        root_layout.addWidget(self.main_splitter, 1)

        # Top Stack: Page 0 = Normal Shelves, Page 1 = Inline Search Results
        self.top_stack = QtWidgets.QStackedWidget(self.main_splitter)

        self.shelves_page = QtWidgets.QWidget()
        shelves_page_layout = QtWidgets.QVBoxLayout(self.shelves_page)
        shelves_page_layout.setContentsMargins(0, 0, 0, 0)
        shelves_page_layout.setSpacing(2)

        self.shelf_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical, self.shelves_page)
        self.shelf_splitter.setObjectName('takToolsShelfSplitter')
        self.shelf_splitter.setChildrenCollapsible(False)
        self.shelf_splitter.setStyleSheet(
            'QSplitter#takToolsShelfSplitter::handle {'
            '  background-color: #282828;'
            '  height: 4px;'
            '}'
            'QSplitter#takToolsShelfSplitter::handle:hover {'
            '  background-color: #5285A6;'
            '}'
        )
        shelves_page_layout.addWidget(self.shelf_splitter, 1)

        # Common Shelf Scroll Area
        self.common_scroll = QtWidgets.QScrollArea(self.shelf_splitter)
        self.common_scroll.setObjectName('takCommonScroll')
        self.common_scroll.setWidgetResizable(True)
        self.common_scroll.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.common_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.common_scroll.setStyleSheet(
            'QScrollArea#takCommonScroll {'
            '  background-color: #3B3B3B;'
            '  border: 1px solid #565656;'
            '  border-radius: 3px;'
            '}'
        )

        self.common_container = None

        # Task Tabs
        self.task_tabs = DragHoverTabWidget(self.shelf_splitter)
        self.task_tabs.setObjectName('takTaskTabs')
        self.task_tabs.setDocumentMode(False)
        self.task_tabs.setStyleSheet(
            'QTabWidget#takTaskTabs::pane {'
            '  background-color: #2E2E2E;'
            '  border: 1px solid #525252;'
            '  border-top: 2px solid #5285A6;'
            '  margin-top: -1px;'
            '}'
            'QTabWidget#takTaskTabs > QTabBar::tab {'
            '  background-color: #363636;'
            '  color: #A8A8A8;'
            '  border: 1px solid #262626;'
            '  border-bottom: none;'
            '  border-top-left-radius: 4px;'
            '  border-top-right-radius: 4px;'
            '  padding: 5px 12px;'
            '  margin-right: 2px;'
            '}'
            'QTabWidget#takTaskTabs > QTabBar::tab:hover:!selected {'
            '  background-color: #484848;'
            '  color: #E6E6E6;'
            '}'
            'QTabWidget#takTaskTabs > QTabBar::tab:selected {'
            '  background-color: #4E4E4E;'
            '  color: #FFFFFF;'
            '  border: 1px solid #606060;'
            '  border-top: 2px solid #5285A6;'
            '  border-bottom: none;'
            '  padding: 4px 12px 5px 12px;'
            '}'
        )
        self.task_tabs.addTabRequested.connect(self._prompt_add_tab)
        self.task_tabs.addFrameRequested.connect(self._prompt_add_frame)
        self.task_tabs.renameTabRequested.connect(self._prompt_rename_tab)
        self.task_tabs.moveTabRequested.connect(self._move_tab)
        self.task_tabs.tabReorderRequested.connect(self._reorder_tab)
        self.task_tabs.deleteTabRequested.connect(self._prompt_delete_tab)

        self.shelf_splitter.setStretchFactor(0, 0)
        self.shelf_splitter.setStretchFactor(1, 1)

        self.top_stack.addWidget(self.shelves_page)

        # Search Results Page
        self.search_results_widget = InlineSearchResultsWidget(self.top_stack)
        self.search_results_widget.executeRequested.connect(self._execute_by_location)
        self.search_results_widget.locateRequested.connect(self._locate_tool)
        self.search_results_widget.editRequested.connect(self._edit_tool)
        self.search_results_widget.copyCommandRequested.connect(self._copy_tool_command)
        self.search_results_widget.escapePressed.connect(self.clear_search)
        self.top_stack.addWidget(self.search_results_widget)

        # Bottom Outliner Container
        self.outliner_host = QtWidgets.QWidget(self.main_splitter)
        self.outliner_host.setObjectName('takToolsOutlinerHost')
        self._outliner_layout = QtWidgets.QVBoxLayout(self.outliner_host)
        self._outliner_layout.setObjectName('takToolsOutlinerLayout')
        self._outliner_layout.setContentsMargins(0, 0, 0, 0)
        self._outliner_layout.setSpacing(0)

    def _build_menus(self):
        file_menu = self.menu_bar.addMenu('File')
        save_act = QAction('Save All', file_menu)
        save_act.triggered.connect(self._force_save_all)
        file_menu.addAction(save_act)

        restore_act = QAction('Restore Session Backup', file_menu)
        restore_act.triggered.connect(self._restore_backup)
        file_menu.addAction(restore_act)

        reload_act = QAction('Reload from Disk', file_menu)
        reload_act.triggered.connect(self._reload_from_disk)
        file_menu.addAction(reload_act)

        file_menu.addSeparator()
        open_dir_act = QAction('Open Shelves Folder', file_menu)
        open_dir_act.triggered.connect(self._open_shelves_folder)
        file_menu.addAction(open_dir_act)

        edit_menu = self.menu_bar.addMenu('Edit')
        add_tool_act = QAction('Add Tool to Current Shelf...', edit_menu)
        add_tool_act.triggered.connect(self._add_tool_to_active_shelf)
        edit_menu.addAction(add_tool_act)

        manage_act = QAction('Manage Shelves && Tabs...', edit_menu)
        manage_act.triggered.connect(self._open_shelf_manager)
        edit_menu.addAction(manage_act)

        edit_menu.addSeparator()
        prefs_act = QAction('Preferences...', edit_menu)
        prefs_act.triggered.connect(self._open_preferences)
        edit_menu.addAction(prefs_act)

        help_menu = self.menu_bar.addMenu('Help')
        help_doc_act = QAction('User Guide (Help)', help_menu)
        help_doc_act.triggered.connect(lambda: open_help_documentation(self))
        help_menu.addAction(help_doc_act)
        help_menu.addSeparator()

        update_act = QAction('Check Update', help_menu)
        update_act.triggered.connect(self._check_update)
        help_menu.addAction(update_act)

        hotkeys_act = QAction('Hotkeys Info', help_menu)
        hotkeys_act.triggered.connect(lambda: show_hotkeys_dialog(self))
        help_menu.addAction(hotkeys_act)

        about_act = QAction('About Tak Tools', help_menu)
        about_act.triggered.connect(lambda: show_about_dialog(self))
        help_menu.addAction(about_act)

    def _apply_splitter_sizes(self):
        if not is_valid(self):
            return
        total_h = max(600, self.height())
        ol_ratio = self.prefs.outliner_percentage / 100.0
        ol_h = int(total_h * ol_ratio)
        top_h = max(200, total_h - ol_h)
        self.main_splitter.setSizes([top_h, ol_h])

        common_h = self.compute_common_height()
        cm = self.common_scroll.contentsMargins()
        frame_h = max(self.common_scroll.frameWidth() * 2, cm.top() + cm.bottom())
        min_common_h = (
            max(
                self.prefs.icon_size + 8,
                self.prefs.icon_size + SHELF_BUTTON_PAD + SHELF_FLOW_MARGIN * 2,
            )
            + frame_h
            + 2
        )
        self.common_scroll.setMinimumHeight(min_common_h)
        self.shelf_splitter.setSizes([common_h, max(160, top_h - common_h)])

    def apply_preferred_width(self):
        """Apply preferred width to either floating window or docked Maya splitter pane."""
        if not is_valid(self):
            return
        target_w = self.compute_preferred_width()
        self.updateGeometry()

        if cmds.about(batch=True) or not cmds.workspaceControl(WORKSPACE_CONTROL_NAME, exists=True):
            return

        is_floating = bool(cmds.workspaceControl(WORKSPACE_CONTROL_NAME, q=True, floating=True))
        if is_floating:
            top_win = self.window()
            main_win = get_maya_main_window()
            if top_win is not None and top_win is not main_win:
                chrome_w = max(0, top_win.width() - self.width()) if self.width() > 0 else 0
                top_win.resize(target_w + chrome_w, top_win.height())
                return
            cmds.workspaceControl(WORKSPACE_CONTROL_NAME, e=True, resizeWidth=target_w)
            return

        # Docked: locate nearest horizontal QSplitter ancestor and adjust this pane's width
        pane_widget = self
        parent = self.parent()
        splitter = None
        while parent is not None:
            if (
                isinstance(parent, QtWidgets.QSplitter)
                and parent.orientation() == QtCore.Qt.Horizontal
            ):
                splitter = parent
                break
            pane_widget = parent
            parent = parent.parent()

        if splitter is not None:
            pane_idx = splitter.indexOf(pane_widget)
            sizes = splitter.sizes()
            if pane_idx >= 0 and len(sizes) >= 2 and sum(sizes) > 0:
                chrome_w = (
                    max(0, pane_widget.width() - self.width())
                    if self.width() > 0
                    else 4
                )
                total_w = sum(sizes)
                desired_pane_w = min(target_w + chrome_w, max(240, total_w - 200))
                diff = desired_pane_w - sizes[pane_idx]
                neighbor_idx = pane_idx + 1 if pane_idx + 1 < len(sizes) else pane_idx - 1
                if sizes[neighbor_idx] - diff < 200:
                    candidates = [i for i in range(len(sizes)) if i != pane_idx]
                    neighbor_idx = max(candidates, key=lambda i: sizes[i])
                new_sizes = list(sizes)
                new_sizes[pane_idx] = desired_pane_w
                new_sizes[neighbor_idx] = max(100, new_sizes[neighbor_idx] - diff)
                splitter.setSizes(new_sizes)
                return

        cmds.workspaceControl(WORKSPACE_CONTROL_NAME, e=True, resizeWidth=target_w)

    def apply_preferred_layout(self):
        """Apply preferred width and vertical splitter sizes together."""
        if not is_valid(self):
            return
        self.apply_preferred_width()
        self._apply_splitter_sizes()

    def schedule_initial_layout(self, delays=(0, 150, 400)):
        """Schedule deferred layout passes so width/splitter settle after Maya workspace restore."""
        if not is_valid(self):
            return
        self._initial_layout_seq += 1
        seq = self._initial_layout_seq
        for delay in delays:
            QtCore.QTimer.singleShot(
                delay,
                lambda w=self, s=seq, d=delay: w._run_scheduled_initial_layout(s, d)
                if is_valid(w)
                else None,
            )

    def _run_scheduled_initial_layout(self, seq, delay):
        if not is_valid(self) or self._initial_layout_seq != seq:
            return
        if delay > 0 and abs(self.width() - self.compute_preferred_width()) <= 4:
            self._apply_splitter_sizes()
            return
        self.apply_preferred_layout()

    def _ensure_ancestor_object_names(self):
        """Ensure every widget in the Outliner parent chain has a non-empty objectName so MQtUtil.fullName has no '||'."""
        obj = self.outliner_host
        idx = 0
        while obj is not None:
            if not obj.objectName():
                obj.setObjectName('takToolsAnon_{}'.format(idx))
            idx += 1
            if obj is self:
                break
            obj = obj.parent()

    def embed_outliner(self):
        """Create and embed Maya's native Outliner panel inside the bottom splitter pane."""
        if cmds.about(batch=True):
            return
        try:
            if cmds.outlinerPanel(OUTLINER_PANEL_NAME, exists=True):
                cmds.deleteUI(OUTLINER_PANEL_NAME, panel=True)
        except Exception:
            pass

        try:
            self._ensure_ancestor_object_names()
            layout_ptr = get_cpp_pointer(self._outliner_layout)
            layout_full_name = omui.MQtUtil.fullName(layout_ptr)
            if not layout_full_name or '||' in layout_full_name:
                cmds.warning('Invalid Outliner layout path: {}'.format(layout_full_name))
                return
            cmds.setParent(layout_full_name)
            panel = cmds.outlinerPanel(OUTLINER_PANEL_NAME)
            outliner = cmds.outlinerPanel(panel, query=True, outlinerEditor=True)
            cmds.outlinerEditor(
                outliner,
                edit=True,
                mainListConnection='worldList',
                selectionConnection='modelList',
                showShapes=False,
                showAssignedMaterials=False,
                showReferenceNodes=True,
                showReferenceMembers=True,
                showAttributes=False,
                showConnected=False,
                showAnimCurvesOnly=False,
                autoExpand=False,
                showDagOnly=True,
                ignoreDagHierarchy=False,
                expandConnections=False,
                showCompounds=True,
                showNumericAttrsOnly=False,
                highlightActive=True,
                autoSelectNewObjects=False,
                doNotSelectNewObjects=False,
                transmitFilters=False,
                showSetMembers=True,
                setFilter='defaultSetFilter',
                ignoreHiddenAttribute=False,
            )
        except Exception as exc:
            cmds.warning('Failed to embed Outliner panel: {}'.format(exc))

    # ---- Shelf Building ----
    def _sections_provider(self):
        return self.store.all_sections()

    def _connect_container(self, container):
        container.toolExecuted.connect(self._execute_by_location)
        container.toolEditRequested.connect(self._edit_tool)
        container.toolDuplicateRequested.connect(self._duplicate_tool)
        container.toolDeleteRequested.connect(self._delete_tool)
        container.toolMoveToRequested.connect(self._move_tool_to_section)
        container.toolSendToMayaShelfRequested.connect(self._send_to_maya_shelf)
        container.toolCopyCommandRequested.connect(self._copy_tool_command)
        container.addNewToolRequested.connect(self._add_new_tool)
        container.internalDropRequested.connect(self._on_internal_drop)
        container.externalToolDropped.connect(self._on_external_tool_dropped)
        container.scriptTextDropped.connect(self._on_script_text_dropped)
        container.sectionActionRequested.connect(self._on_section_action)

    def _rebuild_all_shelves(self, select_tab=None):
        if select_tab is None and self.task_tabs.count() > 0:
            select_tab = self.task_tabs.tabText(self.task_tabs.currentIndex())

        self._section_containers = {}
        self._collapsible_frames = {}

        # Common shelf
        common_sec = self.store.common_section
        self.common_container = ShelfContainerWidget(
            section=common_sec,
            icon_size=self.prefs.icon_size,
            sections_provider=self._sections_provider,
            bg_color='#3B3B3B',
            parent=self.common_scroll,
        )
        self._connect_container(self.common_container)
        self.common_scroll.setWidget(self.common_container)
        self._section_containers[common_sec.shelf_id] = self.common_container

        # Task tabs
        while self.task_tabs.count():
            w = self.task_tabs.widget(0)
            self.task_tabs.removeTab(0)
            if w is not None:
                w.deleteLater()

        for tab_name in self.store.get_tab_names():
            scroll = QtWidgets.QScrollArea()
            scroll.setObjectName('takTaskScroll')
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet(
                'QScrollArea#takTaskScroll { background-color: #2E2E2E; border: none; }'
            )
            viewport = scroll.viewport()
            viewport.setObjectName('takTaskScrollViewport')
            viewport.setStyleSheet(
                'QWidget#takTaskScrollViewport { background-color: #2E2E2E; }'
            )

            tab_body = QtWidgets.QWidget()
            tab_body.setObjectName('takTaskTabBody')
            tab_body.setStyleSheet('QWidget#takTaskTabBody { background-color: #2E2E2E; }')
            tab_layout = QtWidgets.QVBoxLayout(tab_body)
            tab_layout.setContentsMargins(TAB_BODY_H_MARGIN, 5, TAB_BODY_H_MARGIN, 6)
            tab_layout.setSpacing(6)

            for sec in self.store.get_sections_for_tab(tab_name):
                frame = CollapsibleFrame(
                    section=sec,
                    icon_size=self.prefs.icon_size,
                    sections_provider=self._sections_provider,
                    parent=tab_body,
                )
                frame.collapseToggled.connect(self._on_frame_collapse_toggled)
                self._connect_container(frame.container)
                tab_layout.addWidget(frame)

                self._collapsible_frames[sec.shelf_id] = frame
                self._section_containers[sec.shelf_id] = frame.container

            tab_layout.addStretch(1)
            scroll.setWidget(tab_body)
            self.task_tabs.addTab(scroll, tab_name)

        if select_tab:
            for idx in range(self.task_tabs.count()):
                if self.task_tabs.tabText(idx) == select_tab:
                    self.task_tabs.setCurrentIndex(idx)
                    break

    def _refresh_section_ui(self, section_id):
        frame = self._collapsible_frames.get(section_id)
        if frame is not None:
            frame.refresh()
            return
        container = self._section_containers.get(section_id)
        if container is not None:
            container.rebuild_buttons()

    def _refresh_search_if_active(self):
        query = self.search_edit.text().strip()
        if query:
            results = self.store.search(query)
            self.search_results_widget.set_results(query, results)

    # ---- Tool Actions ----
    def _execute_by_location(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None or not (0 <= index < len(sec.tools)):
            return
        execute_tool(sec.tools[index])

    def _register_sub_dialog(self, dlg):
        self._sub_dialogs.append(dlg)
        dlg.finished.connect(lambda _res, d=dlg: self._unregister_sub_dialog(d))

    def _unregister_sub_dialog(self, dlg):
        if dlg in self._sub_dialogs:
            self._sub_dialogs.remove(dlg)

    def _edit_tool(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None or not (0 <= index < len(sec.tools)):
            return
        target_tool = sec.tools[index]
        edit_key = (section_id, id(target_tool))
        for existing in self._sub_dialogs:
            if getattr(existing, '_edit_key', None) == edit_key:
                existing.raise_()
                existing.activateWindow()
                return

        def _on_accepted(updated):
            found_sec = None
            found_idx = -1
            cur_sec = self.store.get_section(section_id)
            if cur_sec is not None:
                found_idx = next(
                    (i for i, t in enumerate(cur_sec.tools) if t is target_tool), -1
                )
                if found_idx >= 0:
                    found_sec = cur_sec
            if found_sec is None:
                for candidate in self.store.all_sections():
                    idx = next(
                        (i for i, t in enumerate(candidate.tools) if t is target_tool), -1
                    )
                    if idx >= 0:
                        found_sec = candidate
                        found_idx = idx
                        break
            if found_sec is None or found_idx < 0:
                return
            self.store.update_tool(found_sec, found_idx, updated, auto_save=True)
            self._refresh_section_ui(found_sec.shelf_id)
            self._refresh_search_if_active()

        dlg = open_tool_edit_dialog(
            tool=target_tool,
            title='Edit Tool - {}'.format(target_tool.label or 'Tool'),
            on_accepted=_on_accepted,
            parent=self,
        )
        dlg._edit_key = edit_key
        self._register_sub_dialog(dlg)

    def _add_new_tool(self, section_id, insert_index):
        sec = self.store.get_section(section_id)
        if sec is None:
            return

        def _on_accepted(new_tool):
            cur_sec = self.store.get_section(section_id)
            if cur_sec is None:
                return
            safe_idx = min(insert_index, len(cur_sec.tools))
            self.store.add_tool(cur_sec, new_tool, index=safe_idx, auto_save=True)
            self._refresh_section_ui(section_id)
            self._refresh_search_if_active()

        dlg = open_tool_edit_dialog(
            tool=ToolItem(),
            title='Add Tool to {}'.format(sec.display_location),
            on_accepted=_on_accepted,
            parent=self,
        )
        self._register_sub_dialog(dlg)

    def _add_tool_to_active_shelf(self):
        tab_idx = self.task_tabs.currentIndex()
        if tab_idx >= 0:
            tab_name = self.task_tabs.tabText(tab_idx)
            sections = self.store.get_sections_for_tab(tab_name)
            if sections:
                sec = sections[0]
                self._add_new_tool(sec.shelf_id, len(sec.tools))
                return
        self._add_new_tool(COMMON_SHELF_ID, len(self.store.common_section.tools))

    def _duplicate_tool(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None:
            return
        if self.store.duplicate_tool(sec, index, auto_save=True) is not None:
            self._refresh_section_ui(section_id)
            self._refresh_search_if_active()

    def _delete_tool(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None or not (0 <= index < len(sec.tools)):
            return
        tool = sec.tools[index]
        ans = QtWidgets.QMessageBox.question(
            self,
            'Delete Tool',
            'Delete "{}" from {}?'.format(tool.label or 'Tool', sec.display_location),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        self.store.remove_tool(sec, index, auto_save=True)
        self._refresh_section_ui(section_id)
        self._refresh_search_if_active()

    def _move_tool_to_section(self, src_section_id, src_index, dst_section_id):
        src_sec = self.store.get_section(src_section_id)
        dst_sec = self.store.get_section(dst_section_id)
        if src_sec is None or dst_sec is None:
            return
        self.store.move_tool(src_sec, src_index, dst_sec, dst_index=None, copy_mode=False, auto_save=True)
        self._refresh_section_ui(src_section_id)
        if dst_section_id != src_section_id:
            self._refresh_section_ui(dst_section_id)
        self._refresh_search_if_active()

    def _send_to_maya_shelf(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None or not (0 <= index < len(sec.tools)):
            return
        send_tool_to_maya_shelf(sec.tools[index])

    def _copy_tool_command(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None or not (0 <= index < len(sec.tools)):
            return
        QtWidgets.QApplication.clipboard().setText(sec.tools[index].command or '')

    # ---- Drag & Drop Handlers ----
    def _on_internal_drop(self, src_section_id, src_index, dst_section_id, dst_index, copy_mode):
        src_sec = self.store.get_section(src_section_id)
        dst_sec = self.store.get_section(dst_section_id)
        if src_sec is None or dst_sec is None:
            return
        if not copy_mode and src_sec is dst_sec and (dst_index == src_index or dst_index == src_index + 1):
            return
        self.store.move_tool(
            src_sec,
            src_index,
            dst_sec,
            dst_index=dst_index,
            copy_mode=copy_mode,
            auto_save=True,
        )
        self._refresh_section_ui(src_section_id)
        if dst_section_id != src_section_id:
            self._refresh_section_ui(dst_section_id)

    def _on_external_tool_dropped(self, dst_section_id, dst_index, tool):
        dst_sec = self.store.get_section(dst_section_id)
        if dst_sec is None:
            return
        self.store.add_tool(dst_sec, tool, index=dst_index, auto_save=True)
        self._refresh_section_ui(dst_section_id)

    def _on_script_text_dropped(self, dst_section_id, dst_index, script_text, source_type):
        dst_sec = self.store.get_section(dst_section_id)
        if dst_sec is None:
            return
        first_line = (script_text.strip().splitlines()[0] if script_text.strip() else 'Script')[:24]
        draft = ToolItem(
            label=first_line or 'User_Script',
            annotation=first_line,
            command=script_text,
            sourceType=source_type,
        )

        def _on_accepted(created):
            cur_sec = self.store.get_section(dst_section_id)
            if cur_sec is None:
                return
            safe_idx = min(dst_index, len(cur_sec.tools))
            self.store.add_tool(cur_sec, created, index=safe_idx, auto_save=True)
            self._refresh_section_ui(dst_section_id)

        dlg = open_tool_edit_dialog(
            tool=draft,
            title='Add Script to {}'.format(dst_sec.display_location),
            on_accepted=_on_accepted,
            parent=self,
        )
        self._register_sub_dialog(dlg)

    # ---- Frame & Tab Actions ----
    def _on_frame_collapse_toggled(self, section_id, collapsed):
        sec = self.store.get_section(section_id)
        if sec is not None:
            self.store.set_section_collapsed(sec, collapsed, auto_save=True)

    def _on_section_action(self, section_id, action):
        sec = self.store.get_section(section_id)
        if sec is None or sec.is_common:
            return

        if action == 'move_up':
            if self.store.move_section_in_tab(sec, -1, auto_save=True):
                self._rebuild_all_shelves(select_tab=sec.tab_name)
        elif action == 'move_down':
            if self.store.move_section_in_tab(sec, 1, auto_save=True):
                self._rebuild_all_shelves(select_tab=sec.tab_name)
        elif action == 'rename':
            new_frame, ok = QtWidgets.QInputDialog.getText(
                self,
                'Rename Frame',
                'Frame Name:',
                QtWidgets.QLineEdit.Normal,
                sec.frame_name,
            )
            if ok and new_frame.strip() and new_frame.strip() != sec.frame_name:
                try:
                    self.store.rename_section(sec, sec.tab_name, new_frame.strip(), auto_save=True)
                    self._rebuild_all_shelves(select_tab=sec.tab_name)
                except ValueError as exc:
                    QtWidgets.QMessageBox.warning(self, 'Error', str(exc))
        elif action == 'delete':
            ans = QtWidgets.QMessageBox.question(
                self,
                'Delete Frame',
                'Delete frame "{}" and all its tools?'.format(sec.display_location),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No,
            )
            if ans == QtWidgets.QMessageBox.Yes:
                tab = sec.tab_name
                self.store.delete_section(sec, auto_save=True)
                self._rebuild_all_shelves(select_tab=tab)

    def _prompt_add_tab(self):
        tab_name, ok = QtWidgets.QInputDialog.getText(self, 'Add Tab', 'New Tab Name:')
        if not ok or not tab_name.strip():
            return
        frame_name, ok2 = QtWidgets.QInputDialog.getText(
            self,
            'Initial Frame',
            'First Frame Name for "{}":'.format(tab_name.strip()),
            QtWidgets.QLineEdit.Normal,
            'General',
        )
        if not ok2 or not frame_name.strip():
            return
        try:
            sec = self.store.add_section(tab_name.strip(), frame_name.strip(), auto_save=True)
            self._rebuild_all_shelves(select_tab=sec.tab_name)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, 'Error', str(exc))

    def _prompt_add_frame(self, tab_name):
        frame_name, ok = QtWidgets.QInputDialog.getText(
            self,
            'Add Frame',
            'New Frame Name in "{}":'.format(tab_name),
        )
        if not ok or not frame_name.strip():
            return
        try:
            sec = self.store.add_section(tab_name, frame_name.strip(), auto_save=True)
            self._rebuild_all_shelves(select_tab=sec.tab_name)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, 'Error', str(exc))

    def _prompt_rename_tab(self, old_tab):
        new_tab, ok = QtWidgets.QInputDialog.getText(
            self,
            'Rename Tab',
            'New Tab Name:',
            QtWidgets.QLineEdit.Normal,
            old_tab,
        )
        if not ok or not new_tab.strip() or new_tab.strip() == old_tab:
            return
        try:
            self.store.rename_tab(old_tab, new_tab.strip(), auto_save=True)
            self._rebuild_all_shelves(select_tab=new_tab.strip())
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, 'Error', str(exc))

    def _move_tab(self, tab_name, direction):
        if self.store.move_tab(tab_name, direction, auto_save=True):
            self._rebuild_all_shelves(select_tab=tab_name)

    def _reorder_tab(self, tab_name, dst_index):
        if self.store.move_tab_to_index(tab_name, dst_index, auto_save=True):
            self._rebuild_all_shelves(select_tab=tab_name)

    def _prompt_delete_tab(self, tab_name):
        sections = self.store.get_sections_for_tab(tab_name)
        ans = QtWidgets.QMessageBox.question(
            self,
            'Delete Tab',
            'Delete tab "{}" ({} frame(s)) and its JSON files?'.format(tab_name, len(sections)),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        for sec in list(sections):
            self.store.delete_section(sec, auto_save=False)
        self.store.save_all()
        self._rebuild_all_shelves()

    # ---- Search ----
    def _on_search_changed(self, text):
        query = (text or '').strip()
        if not query:
            self.top_stack.setCurrentWidget(self.shelves_page)
            return
        results = self.store.search(query)
        self.search_results_widget.set_results(query, results)
        self.top_stack.setCurrentWidget(self.search_results_widget)

    def _on_search_return(self):
        if self.top_stack.currentWidget() is self.search_results_widget:
            self.search_results_widget.run_selected_or_first()

    def _on_search_navigate(self, delta):
        if self.top_stack.currentWidget() is self.search_results_widget:
            self.search_results_widget.move_selection(delta)

    def clear_search(self):
        self.search_edit.clear()
        self.top_stack.setCurrentWidget(self.shelves_page)

    def _stop_locate_overlay(self):
        if self._locate_overlay is not None:
            try:
                self._locate_overlay.stop_and_close()
            except RuntimeError:
                pass
            self._locate_overlay = None

    def _locate_tool(self, section_id, index):
        sec = self.store.get_section(section_id)
        if sec is None:
            return
        self.clear_search()
        if not sec.is_common:
            for i in range(self.task_tabs.count()):
                if self.task_tabs.tabText(i) == sec.tab_name:
                    self.task_tabs.setCurrentIndex(i)
                    break
            frame = self._collapsible_frames.get(section_id)
            if frame is not None and sec.collapse:
                frame.set_collapsed(False, emit_signal=True)
                self.store.set_section_collapsed(sec, False, auto_save=True)

        QtCore.QTimer.singleShot(
            0, lambda sid=section_id, idx=index: self._play_locate_feedback(sid, idx)
        )

    def _play_locate_feedback(self, section_id, index):
        container = self._section_containers.get(section_id)
        if container is None or not (0 <= index < len(container._buttons)):
            return

        btn = container._buttons[index]
        sec = self.store.get_section(section_id)
        scroll_area = (
            self.common_scroll
            if (sec is not None and sec.is_common)
            else self.task_tabs.currentWidget()
        )
        if isinstance(scroll_area, QtWidgets.QScrollArea):
            scroll_area.ensureWidgetVisible(btn, 24, 48)
        QtWidgets.QApplication.processEvents()

        top_left = btn.mapTo(self, QtCore.QPoint(0, 0))
        start_rect = QtCore.QRect(top_left, btn.size())

        btn.setStyleSheet(
            'QToolButton { border: 2px solid #58A6FF; border-radius: 3px; background: rgba(88, 166, 255, 60); padding: 0px; margin: 0px; }'
        )

        self._stop_locate_overlay()
        overlay = LocatePopupOverlay(
            tool=btn.tool,
            icon_size=self.prefs.icon_size,
            start_rect=start_rect,
            parent=self,
        )
        self._locate_overlay = overlay

        def _on_overlay_finished(ov=overlay, target_btn=btn):
            if self._locate_overlay is ov:
                self._locate_overlay = None
            QtCore.QTimer.singleShot(700, lambda b=target_btn: _reset_button_style(b))

        overlay.finished.connect(_on_overlay_finished)
        overlay.start_animation()

    # ---- Menu Actions ----
    def _force_save_all(self):
        self.store.save_all()
        if not cmds.about(batch=True):
            cmds.inViewMessage(
                amg='Tak Tools shelves saved.',
                pos='topCenter',
                fade=True,
                fadeInTime=0.1,
                fadeOutTime=0.5,
            )

    def _restore_backup(self):
        ans = QtWidgets.QMessageBox.question(
            self,
            'Restore Session Backup',
            'Restore shelves to the state when Tak Tools opened?',
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if ans == QtWidgets.QMessageBox.Yes:
            self.store.restore_from_backup()
            self._rebuild_all_shelves()

    def _reload_from_disk(self):
        self.store.load_all()
        self._rebuild_all_shelves()

    def _open_shelves_folder(self):
        path = os.path.normpath(SHELVES_DATA_PATH)
        if os.name == 'nt' and hasattr(os, 'startfile'):
            os.startfile(path)

    def _open_shelf_manager(self):
        dlg = ShelfManagerDialog(self.store, parent=self)
        dlg.shelvesChanged.connect(lambda tab: self._rebuild_all_shelves(select_tab=tab))
        self._sub_dialogs.append(dlg)
        exec_dialog(dlg)

    def _open_preferences(self):
        dlg = PreferencesDialog(self.prefs, self.store.get_tab_names(), parent=self)
        dlg.preferencesApplied.connect(self._on_preferences_applied)
        self._sub_dialogs.append(dlg)
        exec_dialog(dlg)

    def _on_preferences_applied(self, new_prefs):
        self.prefs = new_prefs
        self._rebuild_all_shelves(select_tab=new_prefs.default_task_tab)
        self.apply_preferred_layout()
        QtCore.QTimer.singleShot(
            0, lambda w=self: w.apply_preferred_layout() if is_valid(w) else None
        )

    def _check_update(self):
        if not _is_git_outdated():
            QtWidgets.QMessageBox.information(
                self, TOOL_NAME, 'You have the latest version.\nEnjoy!'
            )
            return

        ans = QtWidgets.QMessageBox.question(
            self,
            TOOL_NAME,
            'New version is detected. Do you want to update?',
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.Yes,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return

        if _git_pull():
            _copy_maya_preferences()
            cmds.evalDeferred('from takTools import tak_tools; tak_tools.UI()')

    # ---- Lifecycle Cleanup ----
    def cleanup(self):
        """Release Maya panels and child dialogs before closing."""
        self._initial_layout_seq += 1
        self._stop_locate_overlay()
        try:
            if hasattr(self, 'task_tabs') and is_valid(self.task_tabs):
                bar = self.task_tabs.tabBar()
                if is_valid(bar):
                    bar.removeEventFilter(self.task_tabs)
        except Exception:
            pass

        for dlg in list(self._sub_dialogs):
            try:
                if dlg is not None:
                    dlg.close()
            except Exception:
                pass
        self._sub_dialogs.clear()

        if not cmds.about(batch=True):
            try:
                if cmds.outlinerPanel(OUTLINER_PANEL_NAME, exists=True):
                    cmds.deleteUI(OUTLINER_PANEL_NAME, panel=True)
            except Exception:
                pass

    def dockCloseEventTriggered(self):
        self.cleanup()
        super().dockCloseEventTriggered()


def _reset_button_style(btn):
    try:
        btn.setStyleSheet(
            'QToolButton {'
            '  border: 1px solid transparent;'
            '  border-radius: 3px;'
            '  background: transparent;'
            '  padding: 0px;'
            '  margin: 0px;'
            '}'
            'QToolButton:hover {'
            '  background: rgba(255, 255, 255, 32);'
            '  border: 1px solid rgba(255, 255, 255, 65);'
            '}'
            'QToolButton:pressed {'
            '  background: rgba(88, 166, 255, 65);'
            '  border: 1px solid rgba(88, 166, 255, 160);'
            '}'
        )
    except RuntimeError:
        pass


def _is_git_outdated():
    try:
        subprocess.call(
            ['git', 'fetch'],
            cwd=MODULE_PATH_POSIX,
            creationflags=SUBPROCESS_NO_WINDOW,
        )
        local_commit = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'],
            cwd=MODULE_PATH_POSIX,
            creationflags=SUBPROCESS_NO_WINDOW,
        ).strip()
        remote_commit = subprocess.check_output(
            ['git', 'rev-parse', '@{u}'],
            cwd=MODULE_PATH_POSIX,
            creationflags=SUBPROCESS_NO_WINDOW,
        ).strip()
        return local_commit != remote_commit
    except Exception as exc:
        cmds.warning('Update check failed: {}'.format(exc))
        return False


def _git_pull():
    try:
        subprocess.check_call(
            ['git', 'pull'],
            cwd=MODULE_PATH_POSIX,
            creationflags=SUBPROCESS_NO_WINDOW,
        )
        return True
    except Exception as exc:
        cmds.warning('Failed to update: {}'.format(exc))
        return False


def _copy_maya_preferences():
    if MAYA_VERSION > 2019:
        prefs_dir = '{}/prefs/2020+'.format(MODULE_PATH_POSIX)
    else:
        prefs_dir = '{}/prefs/2019-'.format(MODULE_PATH_POSIX)

    maya_pref_dir = '{}/{}/prefs'.format(cmds.internalVar(uad=True), MAYA_VERSION)
    if os.path.isdir(prefs_dir):
        copy_tree(prefs_dir, maya_pref_dir)

    hotkey_file = '{}/hotkeys/takTools.mhk'.format(maya_pref_dir)
    if os.path.isfile(hotkey_file):
        if 'takTools' in (cmds.hotkeySet(q=True, hotkeySetArray=True) or []):
            cmds.hotkeySet('takTools', e=True, delete=True)
        cmds.hotkeySet(e=True, ip=hotkey_file)
        cmds.hotkeySet('takTools', e=True, current=True)


def _cleanup_legacy_ui():
    for name in (LEGACY_DOCK_NAME,):
        try:
            if cmds.dockControl(name, exists=True):
                cmds.deleteUI(name)
        except Exception:
            pass
    try:
        if cmds.window(LEGACY_WIN_NAME, exists=True):
            cmds.deleteUI(LEGACY_WIN_NAME)
    except Exception:
        pass


def show_ui(restore=False, if_missing=False):
    """Show or restore the dockable Tak Tools Qt UI."""
    global _ACTIVE_DOCK_INSTANCE

    if if_missing and not restore:
        if cmds.workspaceControl(WORKSPACE_CONTROL_NAME, exists=True) and is_valid(
            _ACTIVE_DOCK_INSTANCE
        ):
            inst = _ACTIVE_DOCK_INSTANCE
            inst.schedule_initial_layout()
            return inst

    if restore:
        if _ACTIVE_DOCK_INSTANCE is not None:
            try:
                _ACTIVE_DOCK_INSTANCE.cleanup()
            except Exception:
                pass
            _ACTIVE_DOCK_INSTANCE = None
        _ACTIVE_DOCK_INSTANCE = TakToolsDockWidget()
        restored_ctrl = omui.MQtUtil.getCurrentParent()
        if not restored_ctrl and cmds.workspaceControl(WORKSPACE_CONTROL_NAME, exists=True):
            restored_ctrl = omui.MQtUtil.findControl(WORKSPACE_CONTROL_NAME)
        widget_ptr = omui.MQtUtil.findControl(_ACTIVE_DOCK_INSTANCE.objectName())
        if not widget_ptr:
            widget_ptr = get_cpp_pointer(_ACTIVE_DOCK_INSTANCE)
        if restored_ctrl and widget_ptr:
            omui.MQtUtil.addWidgetToMayaLayout(int(widget_ptr), int(restored_ctrl))
        _ACTIVE_DOCK_INSTANCE.embed_outliner()
        inst = _ACTIVE_DOCK_INSTANCE
        inst.schedule_initial_layout()
        return inst

    _cleanup_legacy_ui()

    if _ACTIVE_DOCK_INSTANCE is not None:
        try:
            _ACTIVE_DOCK_INSTANCE.cleanup()
        except Exception:
            pass
        _ACTIVE_DOCK_INSTANCE = None

    if cmds.workspaceControl(WORKSPACE_CONTROL_NAME, exists=True):
        try:
            cmds.deleteUI(WORKSPACE_CONTROL_NAME, control=True)
        except Exception:
            cmds.deleteUI(WORKSPACE_CONTROL_NAME)

    if cmds.workspaceControlState(WORKSPACE_CONTROL_NAME, exists=True):
        try:
            cmds.workspaceControlState(WORKSPACE_CONTROL_NAME, remove=True)
        except Exception:
            pass

    main_win = get_maya_main_window()
    _ACTIVE_DOCK_INSTANCE = TakToolsDockWidget(parent=main_win)

    init_w = _ACTIVE_DOCK_INSTANCE.compute_preferred_width()
    _ACTIVE_DOCK_INSTANCE.show(
        dockable=True,
        area='left',
        allowedArea='all',
        width=init_w,
        widthSizingProperty='free',
        retain=False,
        uiScript='from takTools import tak_tools; tak_tools.UI(restore=True)',
        closeCallback='from takTools.shelf_dock import main_window; main_window.on_workspace_closed()',
    )
    _ACTIVE_DOCK_INSTANCE.embed_outliner()
    inst = _ACTIVE_DOCK_INSTANCE
    inst.schedule_initial_layout()
    return inst


def on_workspace_closed():
    """Callback invoked when Maya workspaceControl closes."""
    global _ACTIVE_DOCK_INSTANCE
    if _ACTIVE_DOCK_INSTANCE is not None:
        try:
            _ACTIVE_DOCK_INSTANCE.cleanup()
        except Exception:
            pass


def cleanup_active_instance():
    """Clean up active dock instance and workspace control before module reload."""
    global _ACTIVE_DOCK_INSTANCE
    if _ACTIVE_DOCK_INSTANCE is not None:
        try:
            _ACTIVE_DOCK_INSTANCE.cleanup()
        except Exception:
            pass
        _ACTIVE_DOCK_INSTANCE = None
    if cmds.workspaceControl(WORKSPACE_CONTROL_NAME, exists=True):
        try:
            cmds.deleteUI(WORKSPACE_CONTROL_NAME, control=True)
        except Exception:
            try:
                cmds.deleteUI(WORKSPACE_CONTROL_NAME)
            except Exception:
                pass


def get_active_instance():
    """Return the active TakToolsDockWidget instance if created."""
    return _ACTIVE_DOCK_INSTANCE
