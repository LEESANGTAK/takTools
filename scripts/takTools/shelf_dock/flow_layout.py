"""Responsive Qt FlowLayout with accurate heightForWidth calculation."""

from .qt_compat import QtCore, QtWidgets


class FlowLayout(QtWidgets.QLayout):
    """Arranges child widgets left-to-right and wraps to the next row automatically."""

    def __init__(self, parent=None, margin=4, h_spacing=2, v_spacing=2, justify=False):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self._justify = bool(justify)
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def insertWidget(self, index, widget):
        """Add widget and move its layout item to the requested index."""
        self.addWidget(widget)
        if 0 <= index < len(self._items) - 1:
            item = self._items.pop()
            self._items.insert(index, item)
            self.invalidate()

    def horizontalSpacing(self):
        if self._h_space >= 0:
            return self._h_space
        return self._smart_spacing(QtWidgets.QStyle.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self):
        if self._v_space >= 0:
            return self._v_space
        return self._smart_spacing(QtWidgets.QStyle.PM_LayoutVerticalSpacing)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return QtCore.Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QtCore.QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QtCore.QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        effective_rect = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        space_x = self.horizontalSpacing()
        space_y = self.verticalSpacing()

        if self._justify and self._items:
            widths = {item.sizeHint().width() for item in self._items}
            item_w = next(iter(widths)) if len(widths) == 1 else 0
            if item_w > 0:
                return self._do_justified_grid_layout(
                    rect, effective_rect, margins, item_w, space_x, space_y, test_only
                )

        x = effective_rect.x()
        y = effective_rect.y()
        line_height = 0

        for item in self._items:
            item_size = item.sizeHint()
            next_x = x + item_size.width() + space_x
            if next_x - space_x - 1 > effective_rect.right() and line_height > 0:
                x = effective_rect.x()
                y = y + line_height + space_y
                next_x = x + item_size.width() + space_x
                line_height = 0

            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), item_size))

            x = next_x
            line_height = max(line_height, item_size.height())

        return y + line_height - rect.y() + margins.bottom()

    def _do_justified_grid_layout(
        self, rect, effective_rect, margins, item_w, space_x, space_y, test_only
    ):
        """Arrange uniform-width items in aligned columns spanning effective_rect."""
        avail_w = effective_rect.width()
        cols = max(1, (avail_w + space_x) // (item_w + space_x))
        base_w = cols * item_w + (cols - 1) * space_x
        extra_w = max(0, avail_w - base_w)

        if cols == 1:
            col_xs = [effective_rect.x() + extra_w // 2]
        else:
            total_gap = (cols - 1) * space_x + extra_w
            col_xs = [
                effective_rect.x() + c * item_w + int(round(c * total_gap / float(cols - 1)))
                for c in range(cols)
            ]

        y = effective_rect.y()
        total_items = len(self._items)
        for row_start in range(0, total_items, cols):
            row_items = self._items[row_start : row_start + cols]
            line_height = max(item.sizeHint().height() for item in row_items)
            if not test_only:
                for col_idx, item in enumerate(row_items):
                    item.setGeometry(QtCore.QRect(QtCore.QPoint(col_xs[col_idx], y), item.sizeHint()))
            if row_start + cols < total_items:
                y += line_height + space_y
            else:
                y += line_height

        return y - rect.y() + margins.bottom()

    def _smart_spacing(self, pm):
        parent = self.parent()
        if parent is None:
            return -1
        try:
            if parent.isWidgetType():
                style = parent.style()
                return style.pixelMetric(pm, None, parent) if style is not None else -1
            return parent.spacing()
        except RuntimeError:
            return -1
