"""Custom Qt widgets for Tak Tools shelf dock."""

import html
import json

from .constants import (
    COMMON_SHELF_ID,
    DEFAULT_ICON_SIZE,
    MIME_TAK_BUTTON,
    MIME_TAK_TAB,
)
from .executor import (
    extract_maya_shelf_button,
    guess_source_type_from_drop,
    resolve_icon,
    resolve_pixmap,
)
from .flow_layout import FlowLayout
from .qt_compat import (
    QAction,
    QtCore,
    QtGui,
    QtWidgets,
    event_pos,
    exec_drag,
    exec_menu,
    is_valid,
)

SHELF_BUTTON_PAD = 2
SHELF_FLOW_MARGIN = 2
SHELF_FLOW_H_SPACING = 2
SHELF_FLOW_V_SPACING = 2
SHELF_FRAME_BORDER = 1


class ShelfToolButton(QtWidgets.QToolButton):
    """Fixed-size shelf button with overlay label, MMB drag, and rich context menu."""

    executed = QtCore.Signal(str, int)
    editRequested = QtCore.Signal(str, int)
    duplicateRequested = QtCore.Signal(str, int)
    deleteRequested = QtCore.Signal(str, int)
    moveToRequested = QtCore.Signal(str, int, str)
    sendToMayaShelfRequested = QtCore.Signal(str, int)
    copyCommandRequested = QtCore.Signal(str, int)

    def __init__(
        self,
        section_id,
        index,
        tool,
        icon_size=DEFAULT_ICON_SIZE,
        sections_provider=None,
        parent=None,
    ):
        super().__init__(parent)
        self.section_id = section_id
        self.index = index
        self.tool = tool
        self.icon_size = icon_size
        self._sections_provider = sections_provider
        self._drag_start_pos = None

        btn_size = icon_size + SHELF_BUTTON_PAD
        self.setFixedSize(btn_size, btn_size)
        self.setAutoRaise(True)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.setStyleSheet(
            'QToolButton {'
            '  border: 1px solid transparent;'
            '  border-radius: 3px;'
            '  background: transparent;'
            '  padding: 0px;'
            '  margin: 0px;'
            '}'
            'QToolButton:hover {'
            '  background: rgba(255, 255, 255, 32);'
            '  border: 1px solid rgba(255, 255, 255, 75);'
            '}'
            'QToolButton:pressed {'
            '  background: rgba(88, 166, 255, 65);'
            '  border: 1px solid rgba(88, 166, 255, 160);'
            '}'
        )

        self.refresh_appearance()
        self.clicked.connect(self._on_clicked)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def refresh_appearance(self):
        """Apply tooltip and trigger icon/overlay repaint from ToolItem."""
        label_html = html.escape(self.tool.label or 'Tool')
        ann_html = html.escape(self.tool.annotation or '')
        if ann_html and ann_html != label_html:
            self.setToolTip('<b>{}</b><br/>{}'.format(label_html, ann_html))
        else:
            self.setToolTip('<b>{}</b>'.format(label_html))
        self.update()

    def _on_clicked(self):
        self.executed.emit(self.section_id, self.index)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MiddleButton:
            self._drag_start_pos = event_pos(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (
            self._drag_start_pos is not None
            and (event.buttons() & QtCore.Qt.MiddleButton)
        ):
            distance = (event_pos(event) - self._drag_start_pos).manhattanLength()
            if distance >= QtWidgets.QApplication.startDragDistance():
                self._start_drag()
                self._drag_start_pos = None
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.MiddleButton:
            self._drag_start_pos = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _start_drag(self):
        drag = QtGui.QDrag(self)
        mime = QtCore.QMimeData()
        payload = {
            'section_id': self.section_id,
            'index': self.index,
            'tool': self.tool.to_dict(),
        }
        mime.setData(MIME_TAK_BUTTON, json.dumps(payload).encode('utf-8'))
        drag.setMimeData(mime)

        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QtCore.QPoint(pixmap.width() // 2, pixmap.height() // 2))
        exec_drag(
            drag,
            QtCore.Qt.MoveAction | QtCore.Qt.CopyAction,
            QtCore.Qt.MoveAction,
        )

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        dpr = self.devicePixelRatioF() if hasattr(self, 'devicePixelRatioF') else float(self.devicePixelRatio())
        pm = resolve_pixmap(self.tool.image1, self.icon_size, dpr=dpr)
        if not pm.isNull():
            pm_dpr = pm.devicePixelRatio() or 1.0
            lw = pm.width() / pm_dpr
            lh = pm.height() / pm_dpr
            x = int(round((self.width() - lw) * 0.5))
            y = int(round((self.height() - lh) * 0.5))
            painter.drawPixmap(QtCore.QPoint(x, y), pm)

        overlay = (self.tool.imageOverlayLabel or '').strip()
        if overlay:
            bar_height = 11
            rect = QtCore.QRect(1, self.height() - bar_height - 1, self.width() - 2, bar_height)
            painter.fillRect(rect, QtGui.QColor(0, 0, 0, 175))

            font = painter.font()
            font.setPointSize(7)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(245, 245, 245))

            metrics = painter.fontMetrics()
            elided = metrics.elidedText(overlay, QtCore.Qt.ElideRight, rect.width() - 2)
            painter.drawText(rect, QtCore.Qt.AlignCenter, elided)

        painter.end()

    def _show_context_menu(self, local_pos):
        menu = QtWidgets.QMenu(self)

        edit_act = QAction('Edit...', menu)
        edit_act.triggered.connect(lambda: self.editRequested.emit(self.section_id, self.index))
        menu.addAction(edit_act)

        dup_act = QAction('Duplicate', menu)
        dup_act.triggered.connect(lambda: self.duplicateRequested.emit(self.section_id, self.index))
        menu.addAction(dup_act)

        if self._sections_provider is not None:
            sections = self._sections_provider()
            if sections:
                move_menu = menu.addMenu('Move to')
                for sec in sections:
                    if sec.shelf_id == self.section_id:
                        continue
                    act = QAction(sec.display_location, move_menu)
                    target_id = sec.shelf_id
                    act.triggered.connect(
                        lambda checked=False, dst=target_id: self.moveToRequested.emit(
                            self.section_id, self.index, dst
                        )
                    )
                    move_menu.addAction(act)

        send_act = QAction('Send to Maya Shelf', menu)
        send_act.triggered.connect(
            lambda: self.sendToMayaShelfRequested.emit(self.section_id, self.index)
        )
        menu.addAction(send_act)

        copy_act = QAction('Copy Command', menu)
        copy_act.triggered.connect(
            lambda: self.copyCommandRequested.emit(self.section_id, self.index)
        )
        menu.addAction(copy_act)

        menu.addSeparator()

        del_act = QAction('Delete', menu)
        del_act.triggered.connect(lambda: self.deleteRequested.emit(self.section_id, self.index))
        menu.addAction(del_act)

        exec_menu(menu, self.mapToGlobal(local_pos))


class ShelfContainerWidget(QtWidgets.QWidget):
    """Flow-layout container supporting MMB drag/drop reordering and Maya shelf drops."""

    toolExecuted = QtCore.Signal(str, int)
    toolEditRequested = QtCore.Signal(str, int)
    toolDuplicateRequested = QtCore.Signal(str, int)
    toolDeleteRequested = QtCore.Signal(str, int)
    toolMoveToRequested = QtCore.Signal(str, int, str)
    toolSendToMayaShelfRequested = QtCore.Signal(str, int)
    toolCopyCommandRequested = QtCore.Signal(str, int)
    addNewToolRequested = QtCore.Signal(str, int)

    internalDropRequested = QtCore.Signal(str, int, str, int, bool)
    externalToolDropped = QtCore.Signal(str, int, object)
    scriptTextDropped = QtCore.Signal(str, int, str, str)
    sectionActionRequested = QtCore.Signal(str, str)

    def __init__(
        self,
        section,
        icon_size=DEFAULT_ICON_SIZE,
        sections_provider=None,
        bg_color=None,
        parent=None,
    ):
        super().__init__(parent)
        self.section = section
        self.icon_size = icon_size
        self._sections_provider = sections_provider
        self._bg_color = (
            QtGui.QColor(bg_color) if bg_color is not None else QtGui.QColor(64, 64, 64)
        )
        self._buttons = []
        self._drop_index = None
        self._indicator_rect = None

        self._flow = FlowLayout(
            self,
            margin=SHELF_FLOW_MARGIN,
            h_spacing=SHELF_FLOW_H_SPACING,
            v_spacing=SHELF_FLOW_V_SPACING,
            justify=True,
        )
        self.setLayout(self._flow)
        self.setAcceptDrops(True)
        self.setMinimumHeight(icon_size + 8)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_empty_context_menu)

        self.rebuild_buttons()

    @property
    def section_id(self):
        return self.section.shelf_id

    def set_icon_size(self, icon_size):
        self.icon_size = icon_size
        self.setMinimumHeight(icon_size + 8)
        self.rebuild_buttons()

    def rebuild_buttons(self):
        """Recreate ShelfToolButton widgets from self.section.tools."""
        while self._flow.count():
            item = self._flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._buttons = []

        for idx, tool in enumerate(self.section.tools):
            btn = ShelfToolButton(
                section_id=self.section.shelf_id,
                index=idx,
                tool=tool,
                icon_size=self.icon_size,
                sections_provider=self._sections_provider,
                parent=self,
            )
            btn.executed.connect(self.toolExecuted)
            btn.editRequested.connect(self.toolEditRequested)
            btn.duplicateRequested.connect(self.toolDuplicateRequested)
            btn.deleteRequested.connect(self.toolDeleteRequested)
            btn.moveToRequested.connect(self.toolMoveToRequested)
            btn.sendToMayaShelfRequested.connect(self.toolSendToMayaShelfRequested)
            btn.copyCommandRequested.connect(self.toolCopyCommandRequested)
            self._flow.addWidget(btn)
            self._buttons.append(btn)

        self._flow.invalidate()
        self.updateGeometry()
        self.update()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        h = self._flow.heightForWidth(width)
        return max(self.icon_size + 8, h)

    def sizeHint(self):
        w = max(self.width(), (self.icon_size + 4) * 4)
        return QtCore.QSize(w, self.heightForWidth(w))

    def _can_accept_drag(self, event):
        mime = event.mimeData()
        if mime.hasFormat(MIME_TAK_BUTTON):
            return 'internal'
        if extract_maya_shelf_button(event.source()) is not None:
            return 'maya_shelf'
        if mime.hasText() and mime.text().strip():
            return 'script_text'
        return None

    def _compute_drop_position(self, pos):
        if not self._buttons:
            rect = QtCore.QRect(4, 4, 2, self.icon_size + 6)
            return 0, rect

        # Group buttons into visual rows by vertical center
        rows = []
        row_tol = max(8, (self.icon_size + 6) // 2)
        for idx, btn in enumerate(self._buttons):
            g = btn.geometry()
            cy = g.center().y()
            if not rows or abs(cy - rows[-1]['cy']) > row_tol:
                rows.append({'cy': cy, 'items': [(idx, g)]})
            else:
                rows[-1]['items'].append((idx, g))

        target_row = min(rows, key=lambda r: abs(pos.y() - r['cy']))
        items = target_row['items']

        for idx, g in items:
            if pos.x() < g.center().x():
                rect = QtCore.QRect(max(1, g.left() - 2), g.top(), 2, g.height())
                return idx, rect

        last_idx, last_g = items[-1]
        rect = QtCore.QRect(last_g.right() + 1, last_g.top(), 2, last_g.height())
        return last_idx + 1, rect

    def dragEnterEvent(self, event):
        kind = self._can_accept_drag(event)
        if kind is None:
            event.ignore()
            return

        if kind == 'internal':
            copy_mode = bool(event.keyboardModifiers() & QtCore.Qt.ControlModifier)
            event.setDropAction(QtCore.Qt.CopyAction if copy_mode else QtCore.Qt.MoveAction)
            event.accept()
        else:
            # Always force CopyAction for external Maya shelf/script drags so Maya does not delete the source
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()

        self._drop_index, self._indicator_rect = self._compute_drop_position(event_pos(event))
        self.update()

    def dragMoveEvent(self, event):
        kind = self._can_accept_drag(event)
        if kind is None:
            event.ignore()
            return

        if kind == 'internal':
            copy_mode = bool(event.keyboardModifiers() & QtCore.Qt.ControlModifier)
            event.setDropAction(QtCore.Qt.CopyAction if copy_mode else QtCore.Qt.MoveAction)
            event.accept()
        else:
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()

        self._drop_index, self._indicator_rect = self._compute_drop_position(event_pos(event))
        self.update()

    def dragLeaveEvent(self, event):
        self._drop_index = None
        self._indicator_rect = None
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        drop_idx, _ = self._compute_drop_position(event_pos(event))
        self._drop_index = None
        self._indicator_rect = None
        self.update()

        mime = event.mimeData()
        if mime.hasFormat(MIME_TAK_BUTTON):
            try:
                raw = bytes(mime.data(MIME_TAK_BUTTON)).decode('utf-8')
                payload = json.loads(raw)
                src_section_id = payload['section_id']
                src_index = int(payload['index'])
            except Exception:
                event.ignore()
                return

            copy_mode = bool(event.keyboardModifiers() & QtCore.Qt.ControlModifier)
            event.setDropAction(QtCore.Qt.CopyAction if copy_mode else QtCore.Qt.MoveAction)
            event.accept()
            self.internalDropRequested.emit(
                src_section_id, src_index, self.section_id, drop_idx, copy_mode
            )
            return

        maya_tool = extract_maya_shelf_button(event.source())
        if maya_tool is not None:
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()
            self.externalToolDropped.emit(self.section_id, drop_idx, maya_tool)
            return

        if mime.hasText() and mime.text().strip():
            text = mime.text()
            src_type = guess_source_type_from_drop(event.source(), text)
            event.setDropAction(QtCore.Qt.CopyAction)
            event.accept()
            self.scriptTextDropped.emit(self.section_id, drop_idx, text, src_type)
            return

        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), self._bg_color)

        if not self._buttons:
            painter.setPen(QtGui.QColor(135, 135, 135))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            painter.drawText(
                self.rect(),
                QtCore.Qt.AlignCenter,
                'Drop Maya shelf button or right-click to add tool',
            )

        if self._indicator_rect is not None:
            painter.fillRect(self._indicator_rect, QtGui.QColor(88, 166, 255))
            top_cap = QtCore.QRect(
                self._indicator_rect.x() - 2, self._indicator_rect.y(), 6, 3
            )
            bot_cap = QtCore.QRect(
                self._indicator_rect.x() - 2, self._indicator_rect.bottom() - 2, 6, 3
            )
            painter.fillRect(top_cap, QtGui.QColor(88, 166, 255))
            painter.fillRect(bot_cap, QtGui.QColor(88, 166, 255))

        painter.end()

    def _show_empty_context_menu(self, local_pos):
        menu = QtWidgets.QMenu(self)

        add_act = QAction('Add New Tool...', menu)
        add_act.triggered.connect(
            lambda: self.addNewToolRequested.emit(self.section_id, len(self.section.tools))
        )
        menu.addAction(add_act)

        if not self.section.is_common:
            menu.addSeparator()
            rename_act = QAction('Rename Frame...', menu)
            rename_act.triggered.connect(
                lambda: self.sectionActionRequested.emit(self.section_id, 'rename')
            )
            menu.addAction(rename_act)

            up_act = QAction('Move Frame Up', menu)
            up_act.triggered.connect(
                lambda: self.sectionActionRequested.emit(self.section_id, 'move_up')
            )
            menu.addAction(up_act)

            down_act = QAction('Move Frame Down', menu)
            down_act.triggered.connect(
                lambda: self.sectionActionRequested.emit(self.section_id, 'move_down')
            )
            menu.addAction(down_act)

            menu.addSeparator()
            del_act = QAction('Delete Frame', menu)
            del_act.triggered.connect(
                lambda: self.sectionActionRequested.emit(self.section_id, 'delete')
            )
            menu.addAction(del_act)

        exec_menu(menu, self.mapToGlobal(local_pos))


class _CollapsibleHeader(QtWidgets.QWidget):
    """Clickable header bar for CollapsibleFrame with drag-over auto-expand."""

    clicked = QtCore.Signal()
    autoExpandRequested = QtCore.Signal()

    def __init__(self, title, count=0, collapsed=False, parent=None):
        super().__init__(parent)
        self._title = title
        self._count = count
        self._collapsed = collapsed
        self._hovered = False

        self.setFixedHeight(24)
        self.setAcceptDrops(True)
        self.setCursor(QtCore.Qt.PointingHandCursor)

        self._expand_timer = QtCore.QTimer(self)
        self._expand_timer.setSingleShot(True)
        self._expand_timer.setInterval(400)
        self._expand_timer.timeout.connect(self.autoExpandRequested.emit)

    def set_state(self, title, count, collapsed):
        self._title = title
        self._count = count
        self._collapsed = collapsed
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self.rect().contains(event_pos(event)):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if self._collapsed:
            self._expand_timer.start()
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._expand_timer.stop()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._expand_timer.stop()
        event.ignore()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        bg = QtGui.QColor(102, 102, 102) if self._hovered else QtGui.QColor(88, 88, 88)
        painter.fillRect(self.rect(), bg)

        # Subtle top highlight and bottom divider for clear card separation
        painter.fillRect(0, 0, self.width(), 1, QtGui.QColor(106, 106, 106))
        painter.fillRect(0, self.height() - 1, self.width(), 1, QtGui.QColor(44, 44, 44))

        # Disclosure triangle
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(224, 224, 224))
        if self._collapsed:
            pts = [QtCore.QPoint(8, 7), QtCore.QPoint(15, 12), QtCore.QPoint(8, 17)]
        else:
            pts = [QtCore.QPoint(6, 9), QtCore.QPoint(16, 9), QtCore.QPoint(11, 15)]
        painter.drawPolygon(QtGui.QPolygon(pts))

        font = painter.font()
        font.setBold(True)
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QtGui.QColor(242, 242, 242))
        title_rect = QtCore.QRect(22, 0, self.width() - 62, self.height())
        painter.drawText(title_rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self._title)

        font.setBold(False)
        painter.setFont(font)
        count_text = str(self._count)
        metrics = painter.fontMetrics()
        text_w = (
            metrics.horizontalAdvance(count_text)
            if hasattr(metrics, 'horizontalAdvance')
            else metrics.width(count_text)
        )
        badge_w = max(20, text_w + 10)
        badge_rect = QtCore.QRect(self.width() - badge_w - 6, 4, badge_w, self.height() - 8)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(0, 0, 0, 65))
        painter.drawRoundedRect(badge_rect, 3, 3)

        painter.setPen(QtGui.QColor(212, 212, 212))
        painter.drawText(badge_rect, QtCore.Qt.AlignCenter, count_text)
        painter.end()


class CollapsibleFrame(QtWidgets.QWidget):
    """Collapsible section wrapping a ShelfContainerWidget."""

    collapseToggled = QtCore.Signal(str, bool)

    def __init__(self, section, icon_size=DEFAULT_ICON_SIZE, sections_provider=None, parent=None):
        super().__init__(parent)
        self.section = section

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(
            SHELF_FRAME_BORDER,
            SHELF_FRAME_BORDER,
            SHELF_FRAME_BORDER,
            SHELF_FRAME_BORDER,
        )
        layout.setSpacing(0)

        self.header = _CollapsibleHeader(
            title=section.frame_name,
            count=len(section.tools),
            collapsed=section.collapse,
            parent=self,
        )
        self.header.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.header.customContextMenuRequested.connect(self._show_header_menu)
        layout.addWidget(self.header)

        self.container = ShelfContainerWidget(
            section=section,
            icon_size=icon_size,
            sections_provider=sections_provider,
            bg_color='#404040',
            parent=self,
        )
        layout.addWidget(self.container)

        self.header.clicked.connect(self.toggle_collapsed)
        self.header.autoExpandRequested.connect(lambda: self.set_collapsed(False))
        self.set_collapsed(section.collapse, emit_signal=False)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setPen(QtGui.QColor(84, 84, 84))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
        painter.end()

    def refresh(self):
        """Refresh button list and header count."""
        self.container.rebuild_buttons()
        self.header.set_state(
            self.section.frame_name, len(self.section.tools), self.section.collapse
        )

    def toggle_collapsed(self):
        self.set_collapsed(not self.section.collapse, emit_signal=True)

    def set_collapsed(self, collapsed, emit_signal=True):
        self.container.setVisible(not collapsed)
        self.header.set_state(self.section.frame_name, len(self.section.tools), collapsed)
        if emit_signal:
            self.collapseToggled.emit(self.section.shelf_id, collapsed)

    def _show_header_menu(self, local_pos):
        menu = QtWidgets.QMenu(self)

        add_act = QAction('Add New Tool...', menu)
        add_act.triggered.connect(
            lambda: self.container.addNewToolRequested.emit(
                self.section.shelf_id, len(self.section.tools)
            )
        )
        menu.addAction(add_act)
        menu.addSeparator()

        rename_act = QAction('Rename Frame...', menu)
        rename_act.triggered.connect(
            lambda: self.container.sectionActionRequested.emit(self.section.shelf_id, 'rename')
        )
        menu.addAction(rename_act)

        up_act = QAction('Move Frame Up', menu)
        up_act.triggered.connect(
            lambda: self.container.sectionActionRequested.emit(self.section.shelf_id, 'move_up')
        )
        menu.addAction(up_act)

        down_act = QAction('Move Frame Down', menu)
        down_act.triggered.connect(
            lambda: self.container.sectionActionRequested.emit(self.section.shelf_id, 'move_down')
        )
        menu.addAction(down_act)

        menu.addSeparator()
        del_act = QAction('Delete Frame', menu)
        del_act.triggered.connect(
            lambda: self.container.sectionActionRequested.emit(self.section.shelf_id, 'delete')
        )
        menu.addAction(del_act)

        exec_menu(menu, self.header.mapToGlobal(local_pos))


class DragHoverTabWidget(QtWidgets.QTabWidget):
    """QTabWidget supporting MMB tab reordering, drag-hover switching, and tab context menu."""

    addTabRequested = QtCore.Signal()
    addFrameRequested = QtCore.Signal(str)
    renameTabRequested = QtCore.Signal(str)
    moveTabRequested = QtCore.Signal(str, int)
    tabReorderRequested = QtCore.Signal(str, int)
    deleteTabRequested = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_tab_index = -1
        self._drag_start_pos = None
        self._hover_tab_index = -1
        self._hover_timer = QtCore.QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(350)
        self._hover_timer.timeout.connect(self._switch_to_hovered_tab)

        bar = self.tabBar()
        bar.setAcceptDrops(True)
        bar.installEventFilter(self)
        bar.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._show_tab_context_menu)

        self._drop_indicator = QtWidgets.QFrame(bar)
        self._drop_indicator.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self._drop_indicator.setStyleSheet('background-color: #58A6FF; border: none;')
        self._drop_indicator.hide()

    def _switch_to_hovered_tab(self):
        if not is_valid(self):
            return
        if 0 <= self._hover_tab_index < self.count():
            self.setCurrentIndex(self._hover_tab_index)

    def _start_tab_drag(self, tab_idx):
        bar = self.tabBar()
        if not is_valid(bar) or not (0 <= tab_idx < self.count()):
            return
        tab_name = self.tabText(tab_idx)
        drag = QtGui.QDrag(self)
        mime = QtCore.QMimeData()
        mime.setData(MIME_TAK_TAB, tab_name.encode('utf-8'))
        drag.setMimeData(mime)

        rect = bar.tabRect(tab_idx)
        pixmap = bar.grab(rect)
        drag.setPixmap(pixmap)
        drag.setHotSpot(QtCore.QPoint(pixmap.width() // 2, pixmap.height() // 2))
        exec_drag(drag, QtCore.Qt.MoveAction, QtCore.Qt.MoveAction)

    def _compute_tab_drop_position(self, pos):
        bar = self.tabBar()
        count = self.count()
        if count == 0 or not is_valid(bar):
            return 0, 1
        for i in range(count):
            rect = bar.tabRect(i)
            if pos.x() < rect.center().x():
                return i, max(1, rect.left() - 1)
        last_rect = bar.tabRect(count - 1)
        return count, max(1, last_rect.right() - 1)

    def _show_drop_indicator(self, x):
        bar = self.tabBar()
        if not is_valid(bar) or not is_valid(self._drop_indicator):
            return
        clamped_x = max(1, min(x, max(1, bar.width() - 4)))
        self._drop_indicator.setGeometry(clamped_x, 2, 3, max(8, bar.height() - 4))
        self._drop_indicator.show()
        self._drop_indicator.raise_()

    def _hide_drop_indicator(self):
        if is_valid(self._drop_indicator):
            self._drop_indicator.hide()

    def eventFilter(self, obj, event):
        if not is_valid(self):
            return False
        bar = self.tabBar()
        if obj is bar and is_valid(bar):
            etype = event.type()
            if etype == QtCore.QEvent.MouseButtonPress:
                if event.button() == QtCore.Qt.MiddleButton:
                    tab_idx = bar.tabAt(event_pos(event))
                    if tab_idx >= 0:
                        self._drag_tab_index = tab_idx
                        self._drag_start_pos = event_pos(event)
                        event.accept()
                        return True
            elif etype == QtCore.QEvent.MouseMove:
                if (
                    self._drag_start_pos is not None
                    and self._drag_tab_index >= 0
                    and (event.buttons() & QtCore.Qt.MiddleButton)
                ):
                    distance = (event_pos(event) - self._drag_start_pos).manhattanLength()
                    if distance >= QtWidgets.QApplication.startDragDistance():
                        tab_idx = self._drag_tab_index
                        self._drag_tab_index = -1
                        self._drag_start_pos = None
                        self._start_tab_drag(tab_idx)
                        return True
            elif etype == QtCore.QEvent.MouseButtonRelease:
                if event.button() == QtCore.Qt.MiddleButton:
                    self._drag_tab_index = -1
                    self._drag_start_pos = None
                    event.accept()
                    return True
            elif etype in (QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove):
                pos = event_pos(event)
                if event.mimeData().hasFormat(MIME_TAK_TAB):
                    self._hover_tab_index = -1
                    self._hover_timer.stop()
                    _, indicator_x = self._compute_tab_drop_position(pos)
                    self._show_drop_indicator(indicator_x)
                    event.setDropAction(QtCore.Qt.MoveAction)
                    event.accept()
                    return True

                self._hide_drop_indicator()
                tab_idx = bar.tabAt(pos)
                if tab_idx >= 0 and tab_idx != self.currentIndex():
                    if tab_idx != self._hover_tab_index:
                        self._hover_tab_index = tab_idx
                        self._hover_timer.start()
                else:
                    self._hover_tab_index = -1
                    self._hover_timer.stop()
                event.acceptProposedAction()
                return True
            elif etype == QtCore.QEvent.DragLeave:
                self._hover_tab_index = -1
                self._hover_timer.stop()
                self._hide_drop_indicator()
            elif etype == QtCore.QEvent.Drop:
                self._hover_tab_index = -1
                self._hover_timer.stop()
                self._hide_drop_indicator()
                mime = event.mimeData()
                if mime.hasFormat(MIME_TAK_TAB):
                    try:
                        src_tab = bytes(mime.data(MIME_TAK_TAB)).decode('utf-8')
                    except Exception:
                        event.ignore()
                        return True
                    dst_idx, _ = self._compute_tab_drop_position(event_pos(event))
                    event.setDropAction(QtCore.Qt.MoveAction)
                    event.accept()
                    self.tabReorderRequested.emit(src_tab, dst_idx)
                    return True
        return super().eventFilter(obj, event)

    def _show_tab_context_menu(self, local_pos):
        bar = self.tabBar()
        tab_idx = bar.tabAt(local_pos)
        if tab_idx < 0:
            tab_idx = self.currentIndex()
        tab_name = self.tabText(tab_idx) if tab_idx >= 0 else ''

        menu = QtWidgets.QMenu(self)
        add_tab_act = QAction('Add New Tab...', menu)
        add_tab_act.triggered.connect(self.addTabRequested.emit)
        menu.addAction(add_tab_act)

        if tab_name:
            add_frame_act = QAction('Add Frame to "{}"...'.format(tab_name), menu)
            add_frame_act.triggered.connect(lambda: self.addFrameRequested.emit(tab_name))
            menu.addAction(add_frame_act)

            menu.addSeparator()

            rename_act = QAction('Rename Tab "{}"...'.format(tab_name), menu)
            rename_act.triggered.connect(lambda: self.renameTabRequested.emit(tab_name))
            menu.addAction(rename_act)

            left_act = QAction('Move Tab Left', menu)
            left_act.setEnabled(tab_idx > 0)
            left_act.triggered.connect(lambda: self.moveTabRequested.emit(tab_name, -1))
            menu.addAction(left_act)

            right_act = QAction('Move Tab Right', menu)
            right_act.setEnabled(tab_idx < self.count() - 1)
            right_act.triggered.connect(lambda: self.moveTabRequested.emit(tab_name, 1))
            menu.addAction(right_act)

            menu.addSeparator()

            del_act = QAction('Delete Tab "{}"...'.format(tab_name), menu)
            del_act.triggered.connect(lambda: self.deleteTabRequested.emit(tab_name))
            menu.addAction(del_act)

        exec_menu(menu, bar.mapToGlobal(local_pos))


_NON_KEYPAD_MODIFIERS = (
    QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier | QtCore.Qt.MetaModifier
)
_SEARCH_LIST_NAV_KEYS = (
    QtCore.Qt.Key_Up,
    QtCore.Qt.Key_Down,
    QtCore.Qt.Key_PageUp,
    QtCore.Qt.Key_PageDown,
    QtCore.Qt.Key_Home,
    QtCore.Qt.Key_End,
)
_SEARCH_LIST_CLAIMED_KEYS = (
    QtCore.Qt.Key_Return,
    QtCore.Qt.Key_Enter,
    QtCore.Qt.Key_Escape,
) + _SEARCH_LIST_NAV_KEYS


class _SearchResultsListWidget(QtWidgets.QListWidget):
    """QListWidget that claims Return/Enter/Escape/navigation keys before Maya shortcuts."""

    returnPressed = QtCore.Signal()
    escapePressed = QtCore.Signal()

    def event(self, event):
        if (
            event.type() == QtCore.QEvent.ShortcutOverride
            and event.key() in _SEARCH_LIST_CLAIMED_KEYS
            and not (event.modifiers() & _NON_KEYPAD_MODIFIERS)
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if not (event.modifiers() & _NON_KEYPAD_MODIFIERS):
            key = event.key()
            if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                self.returnPressed.emit()
                event.accept()
                return
            if key == QtCore.Qt.Key_Escape:
                self.escapePressed.emit()
                event.accept()
                return
            if key in _SEARCH_LIST_NAV_KEYS:
                super().keyPressEvent(event)
                event.accept()
                return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if (
            event.key() in _SEARCH_LIST_CLAIMED_KEYS
            and not (event.modifiers() & _NON_KEYPAD_MODIFIERS)
        ):
            event.accept()
            return
        super().keyReleaseEvent(event)


class InlineSearchResultsWidget(QtWidgets.QWidget):
    """Inline search results panel displayed inside the dock when filtering tools."""

    executeRequested = QtCore.Signal(str, int)
    locateRequested = QtCore.Signal(str, int)
    editRequested = QtCore.Signal(str, int)
    copyCommandRequested = QtCore.Signal(str, int)
    escapePressed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._results = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self.status_label = QtWidgets.QLabel('Type to search tools...')
        self.status_label.setStyleSheet('color: #AAAAAA; font-weight: bold; padding: 2px;')
        layout.addWidget(self.status_label)

        self.list_widget = _SearchResultsListWidget()
        self.list_widget.setIconSize(QtCore.QSize(24, 24))
        self.list_widget.setUniformItemSizes(False)
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.list_widget.itemDoubleClicked.connect(self._on_item_activated)
        self.list_widget.returnPressed.connect(self.run_selected_or_first)
        self.list_widget.escapePressed.connect(self.escapePressed)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self.list_widget)

    def set_results(self, query, results):
        """Populate list with search results."""
        self._results = list(results)
        self.list_widget.clear()

        if not self._results:
            self.status_label.setText('No tools found for "{}"'.format(query))
            return

        self.status_label.setText(
            '{} tool(s) found — Double-click or press Enter to run'.format(len(self._results))
        )

        for entry in self._results:
            sec = entry['section']
            idx = entry['index']
            tool = entry['tool']

            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.UserRole, (sec.shelf_id, idx))
            item.setSizeHint(QtCore.QSize(0, 40))

            row_widget = QtWidgets.QWidget()
            row_widget.setFocusPolicy(QtCore.Qt.NoFocus)
            row_layout = QtWidgets.QHBoxLayout(row_widget)
            row_layout.setContentsMargins(6, 3, 6, 3)
            row_layout.setSpacing(8)

            icon_lbl = QtWidgets.QLabel()
            icon_lbl.setFixedSize(26, 26)
            icon_lbl.setPixmap(resolve_icon(tool.image1).pixmap(24, 24))
            row_layout.addWidget(icon_lbl)

            text_col = QtWidgets.QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(1)

            title_lbl = QtWidgets.QLabel(tool.label or 'Unnamed')
            title_lbl.setStyleSheet('font-weight: bold;')
            text_col.addWidget(title_lbl)

            sub_parts = [sec.display_location]
            if tool.annotation and tool.annotation != tool.label:
                sub_parts.append(tool.annotation)
            sub_lbl = QtWidgets.QLabel('  |  '.join(sub_parts))
            sub_lbl.setStyleSheet('color: #9E9E9E; font-size: 11px;')
            text_col.addWidget(sub_lbl)

            row_layout.addLayout(text_col, 1)

            locate_btn = QtWidgets.QPushButton('Locate')
            locate_btn.setFixedWidth(54)
            locate_btn.setFocusPolicy(QtCore.Qt.NoFocus)
            locate_btn.clicked.connect(
                lambda checked=False, sid=sec.shelf_id, i=idx: self.locateRequested.emit(sid, i)
            )
            row_layout.addWidget(locate_btn)

            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, row_widget)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def move_selection(self, delta):
        """Move the current selection row up or down within result bounds."""
        count = self.list_widget.count()
        if count <= 0:
            return
        cur_row = self.list_widget.currentRow()
        if cur_row < 0:
            new_row = 0 if delta >= 0 else count - 1
        else:
            new_row = max(0, min(count - 1, cur_row + delta))
        self.list_widget.setCurrentRow(new_row)
        item = self.list_widget.item(new_row)
        if item is not None:
            self.list_widget.scrollToItem(item)

    def run_selected_or_first(self):
        """Run the currently selected item or the top result."""
        item = self.list_widget.currentItem()
        if item is None:
            selected = self.list_widget.selectedItems()
            if selected:
                item = selected[0]
        if item is None and self.list_widget.count() > 0:
            item = self.list_widget.item(0)
        if item is None:
            return False
        sid, idx = item.data(QtCore.Qt.UserRole)
        self.executeRequested.emit(sid, idx)
        return True

    def _on_item_activated(self, item):
        sid, idx = item.data(QtCore.Qt.UserRole)
        self.executeRequested.emit(sid, idx)

    def _show_context_menu(self, local_pos):
        item = self.list_widget.itemAt(local_pos)
        if item is None:
            return
        sid, idx = item.data(QtCore.Qt.UserRole)

        menu = QtWidgets.QMenu(self)
        run_act = QAction('Run Tool', menu)
        run_act.triggered.connect(lambda: self.executeRequested.emit(sid, idx))
        menu.addAction(run_act)

        locate_act = QAction('Locate in Shelf', menu)
        locate_act.triggered.connect(lambda: self.locateRequested.emit(sid, idx))
        menu.addAction(locate_act)

        edit_act = QAction('Edit...', menu)
        edit_act.triggered.connect(lambda: self.editRequested.emit(sid, idx))
        menu.addAction(edit_act)

        copy_act = QAction('Copy Command', menu)
        copy_act.triggered.connect(lambda: self.copyCommandRequested.emit(sid, idx))
        menu.addAction(copy_act)

        exec_menu(menu, self.list_widget.mapToGlobal(local_pos))


class LocatePopupOverlay(QtWidgets.QWidget):
    """Floating overlay that pops an icon up to 2x size and returns it into place."""

    finished = QtCore.Signal()

    def __init__(self, tool, icon_size, start_rect, parent=None):
        super().__init__(parent)
        self._tool = tool
        self._base_icon_size = icon_size
        self._start_rect = QtCore.QRect(start_rect)
        self._pad = 6

        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)

        orig_geom = self._start_rect.adjusted(
            -self._pad, -self._pad, self._pad, self._pad
        )
        peak_w = self._start_rect.width() * 2 + self._pad * 2
        peak_h = self._start_rect.height() * 2 + self._pad * 2
        center = self._start_rect.center()
        peak_x = center.x() - peak_w // 2
        peak_y = center.y() - peak_h // 2

        if parent is not None:
            max_x = max(2, parent.width() - peak_w - 2)
            max_y = max(2, parent.height() - peak_h - 2)
            peak_x = max(2, min(peak_x, max_x))
            peak_y = max(2, min(peak_y, max_y))

        peak_geom = QtCore.QRect(peak_x, peak_y, peak_w, peak_h)
        self._orig_geom = orig_geom
        self._peak_geom = peak_geom
        self.setGeometry(orig_geom)

        self._anim_group = QtCore.QSequentialAnimationGroup(self)

        anim_out = QtCore.QPropertyAnimation(self, b'geometry', self)
        anim_out.setDuration(220)
        anim_out.setStartValue(orig_geom)
        anim_out.setEndValue(peak_geom)
        anim_out.setEasingCurve(QtCore.QEasingCurve.OutBack)

        pause = QtCore.QPauseAnimation(380, self)

        anim_in = QtCore.QPropertyAnimation(self, b'geometry', self)
        anim_in.setDuration(240)
        anim_in.setStartValue(peak_geom)
        anim_in.setEndValue(orig_geom)
        anim_in.setEasingCurve(QtCore.QEasingCurve.InOutCubic)

        self._anim_group.addAnimation(anim_out)
        self._anim_group.addAnimation(pause)
        self._anim_group.addAnimation(anim_in)
        self._anim_group.finished.connect(self._on_finished)

    def start_animation(self):
        """Show overlay above siblings and start the 2x pop-up/return sequence."""
        self.show()
        self.raise_()
        self._anim_group.start()

    def stop_and_close(self):
        """Stop animation immediately and schedule cleanup."""
        if self._anim_group.state() != QtCore.QAbstractAnimation.Stopped:
            self._anim_group.stop()
        self.hide()
        self.deleteLater()

    def _on_finished(self):
        self.hide()
        self.finished.emit()
        self.deleteLater()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

        card = self.rect().adjusted(self._pad, self._pad, -self._pad, -self._pad)

        # Soft outer glow rings
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(88, 166, 255, 55))
        painter.drawRoundedRect(QtCore.QRectF(card.adjusted(-4, -4, 4, 4)), 9.0, 9.0)
        painter.setBrush(QtGui.QColor(88, 166, 255, 110))
        painter.drawRoundedRect(QtCore.QRectF(card.adjusted(-2, -2, 2, 2)), 7.5, 7.5)

        # Highlighted backdrop card + crisp border
        painter.setBrush(QtGui.QColor(38, 52, 68, 235))
        painter.setPen(QtGui.QPen(QtGui.QColor(88, 166, 255), 2.0))
        painter.drawRoundedRect(
            QtCore.QRectF(card).adjusted(0.5, 0.5, -0.5, -0.5), 6.0, 6.0
        )

        dpr = (
            self.devicePixelRatioF()
            if hasattr(self, 'devicePixelRatioF')
            else float(self.devicePixelRatio())
        )
        pm = resolve_pixmap(self._tool.image1, self._base_icon_size * 2, dpr=dpr)
        if not pm.isNull():
            inner = card.adjusted(3, 3, -3, -3)
            pm_dpr = pm.devicePixelRatio() or 1.0
            pm_w = max(1.0, pm.width() / pm_dpr)
            pm_h = max(1.0, pm.height() / pm_dpr)
            ratio = min(inner.width() / pm_w, inner.height() / pm_h)
            draw_w = max(1, int(round(pm_w * ratio)))
            draw_h = max(1, int(round(pm_h * ratio)))
            draw_x = inner.x() + (inner.width() - draw_w) // 2
            draw_y = inner.y() + (inner.height() - draw_h) // 2
            painter.drawPixmap(QtCore.QRect(draw_x, draw_y, draw_w, draw_h), pm)

        overlay = (self._tool.imageOverlayLabel or '').strip()
        if overlay:
            scale = max(1.0, card.width() / float(max(1, self._start_rect.width())))
            bar_h = max(11, int(round(11 * scale)))
            bar_rect = QtCore.QRect(
                card.left() + 2, card.bottom() - bar_h - 1, card.width() - 4, bar_h
            )
            painter.fillRect(bar_rect, QtGui.QColor(0, 0, 0, 185))

            font = painter.font()
            font.setPointSizeF(7.0 * scale)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(245, 245, 245))

            elided = painter.fontMetrics().elidedText(
                overlay, QtCore.Qt.ElideRight, max(1, bar_rect.width() - 4)
            )
            painter.drawText(bar_rect, QtCore.Qt.AlignCenter, elided)

        painter.end()
