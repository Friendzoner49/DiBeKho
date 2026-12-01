"""Tables: building and filling them, editable cells, columns that stay in view while scrolling sideways."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyledItemDelegate,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from dibekho.i18n import t
from dibekho.ui.cells import text_item
from dibekho.ui.theme import sync_theme_colors


MAX_COLUMN_WIDTH = 520  # long product names: wider columns; the user can still drag any column wider


class _NumericCellDelegate(QStyledItemDelegate):
    """A cell editor restricted to digits/decimals, with the system input method switched off.

    On macOS a Vietnamese or Chinese input source can still treat a typed digit as composing text that
    is only resolved when Enter commits the cell, landing the same keystroke twice in a plain QLineEdit
    editor. There is no `active`/digits-only input method hint applied to a default item-view editor, so
    the OS has no reason to skip composition for it -- this delegate gives it one."""

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QLineEdit):
            editor.setAttribute(Qt.WA_InputMethodEnabled, False)
            editor.setInputMethodHints(Qt.ImhFormattedNumbersOnly)
        return editor


def numeric_cell_delegate(table: QAbstractItemView, column: int) -> None:
    """Make one column's cell editor digits/decimal-only on `table` (a QTableWidget or a FrozenColumns
    pinned overlay -- apply to every view that can open its own editor for that column, they don't share
    delegates even when they share a model).

    Also marks the column so the view's own currentChanged() override (Table/FrozenColumns below) keeps
    WA_InputMethodEnabled off at the VIEW level whenever this column is the current cell -- not just on
    the cell editor. Qt turns the view's input-method attribute back on by itself whenever an editable
    cell becomes current, before any editor exists, so the first keystroke that both selects a numeric
    cell and types into it (the normal one-click-then-type flow, via the AnyKeyPressed edit trigger)
    still reaches a view with IME on and gets composed/doubled by macOS Telex -- the editor-level fix
    alone (createEditor() in _NumericCellDelegate) only protects keystrokes typed AFTER that first one."""
    table.setItemDelegateForColumn(column, _NumericCellDelegate(table))
    table.numeric_cols.add(column)


class Table(QTableWidget):
    """Every column can be dragged wider (or double-click its border to fit its contents).
    The 'stretch' column also takes the spare width when the window is wider than the columns."""

    def __init__(self, rows: int, columns: int, stretch: int | None):
        super().__init__(rows, columns)
        self.stretch = stretch
        self.natural = 0  # width of the stretch column before it took the spare width
        self._frozen: list["FrozenColumns"] = []  # populated by freeze_columns()
        self.numeric_cols: set[int] = set()  # populated by numeric_cell_delegate()

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        self.setAttribute(Qt.WA_InputMethodEnabled, current.column() not in self.numeric_cols)

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        """A cell of a column shown on a pinned pane is already in view: Qt would scroll sideways back to the real
        column as soon as its pinned name is clicked."""
        bar = self.horizontalScrollBar()
        at = bar.value()
        pinned = any(p.isVisible() and index.column() in p.columns for p in self._frozen)
        super().scrollTo(index, hint)
        if pinned:
            bar.setValue(at)

    def fill_spare(self) -> None:
        if self.stretch is None or self.stretch >= self.columnCount():
            return
        others = sum(self.columnWidth(c) for c in range(self.columnCount()) if c != self.stretch)
        self.natural = self.natural or self.columnWidth(self.stretch)
        self.setColumnWidth(self.stretch, max(self.natural, self.viewport().width() - others))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fill_spare()
        for frozen in self._frozen:
            frozen.place()


class FrozenColumns(QTableView):
    """Pins `columns` of `table` to its left or right edge, so they stay in view while the rest of `table`
    scrolls sideways. Hidden automatically whenever `table` is wide enough that nothing needs to scroll.

    This view shares `table`'s own model and selection model -- it shows the very same QTableWidgetItems,
    it never copies them -- so anything already wired to `table` (itemChanged, doubleClicked, fill_table,
    only_editable, row_id, sorting...) keeps working unchanged on both the pinned and the scrolling columns.

    `table`'s edit triggers must already exclude CurrentChanged (make_table()'s default does) before this
    is created: with it included, a click on a shared cell would open an editor on each view at once.

    `sticky=True` is for a pinned column that does NOT touch the table's own edge (e.g. a single column
    in the middle, like Tồn kho's Tồn): drawing it flush against the edge the whole time, as the plain
    (non-sticky) mode does, would permanently cover the real columns in front of it. Sticky mode instead
    behaves like a "position: sticky" table column -- invisible (the real cell shows through normally)
    until scrolling would carry it past the edge, then it snaps to the edge and stays there.
    Several sticky left columns line up side by side: `offset` gives the width of those pinned before this one.
    `active` False switches a pin off (the columns the user may pin or not on Tồn kho)."""

    MIN_SCROLLABLE = 120  # below this much leftover width, not even one narrow scrolling column (Kho tổng,
    # Văn phòng: ~70-80px each on real data) would be readable

    def __init__(self, table: Table, columns: list[int], side: str = "left", editable: bool = False,
                 sticky: bool = False):
        super().__init__(table)
        self.host, self.columns, self.side, self.sticky = table, columns, side, sticky
        self.active = True
        self.offset = lambda: 0  # sticky left only: width taken by the columns pinned before this one
        self._guard = False
        self.numeric_cols: set[int] = set()  # populated by numeric_cell_delegate()
        self.setModel(table.model())
        self.setSelectionModel(table.selectionModel())
        self.setSelectionBehavior(table.selectionBehavior())
        self.setSelectionMode(table.selectionMode())
        self.setAlternatingRowColors(table.alternatingRowColors())
        self.setWordWrap(table.wordWrap())
        # a pane of read-only columns never opens an editor: with Kiểm kê's AllEditTriggers each pane would open its
        # own on the shared current cell
        self.setEditTriggers(table.editTriggers() if editable else QAbstractItemView.NoEditTriggers)
        self.setFocusPolicy(Qt.StrongFocus if editable else Qt.NoFocus)
        self.verticalHeader().hide()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QTableView { border: none; }")
        for c in range(table.columnCount()):
            self.setColumnHidden(c, c not in columns)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().setHighlightSections(False)
        table.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.verticalScrollBar().valueChanged.connect(table.verticalScrollBar().setValue)
        table.horizontalHeader().sectionResized.connect(self._host_resized)
        self.horizontalHeader().sectionResized.connect(self._own_resized)
        self.horizontalHeader().sortIndicatorChanged.connect(self._sort_from_here)
        table.horizontalHeader().sortIndicatorChanged.connect(self._sort_from_host)
        table.horizontalScrollBar().rangeChanged.connect(lambda *_: self.place())
        if sticky:  # visibility depends on the current scroll position, not just whether scrolling is possible
            table.horizontalScrollBar().valueChanged.connect(lambda *_: self.place())
        self.doubleClicked.connect(table.doubleClicked)
        if editable:  # arrowing onto a pinned cell from the host must not leave its (hidden) editor open there
            self.selectionModel().currentChanged.connect(self._follow_focus)
        self.raise_()  # above the table's cells (viewport.stackUnder(self) would lift them over the panes made before)
        self.place()

    def _host_resized(self, col, _old, new) -> None:
        if col in self.columns and self.columnWidth(col) != new:
            self.setColumnWidth(col, new)
        self.place()

    def _own_resized(self, col, _old, new) -> None:
        if self.host.columnWidth(col) != new:
            self.host.setColumnWidth(col, new)  # _host_resized sees the same value already set: no loop
        self.place()

    def _sort_from_here(self, col, order) -> None:
        if self._guard or not self.host.isSortingEnabled():
            return
        self._guard = True
        try:
            self.host.sortByColumn(col, order)
        finally:
            self._guard = False

    def _sort_from_host(self, col, order) -> None:
        if self._guard:
            return
        self._guard = True
        try:
            self.horizontalHeader().setSortIndicator(col, order)
        finally:
            self._guard = False

    def _follow_focus(self, current, _previous) -> None:
        if self.isVisible() and current.column() in self.columns:
            self.setFocus(Qt.OtherFocusReason)

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        self.setAttribute(Qt.WA_InputMethodEnabled, current.column() not in self.numeric_cols)

    def keyPressEvent(self, event):
        """29/10/2026 (mục 9.13): the real bug behind the "digit doubles" report, found with a key/IME
        logger in the real packaged app, not with any Qt-level probe. On an AnyKeyPressed-triggered edit,
        QAbstractItemView.keyPressEvent() opens an editor, forwards the key into it, and then calls
        event.ignore() -- so Qt propagates that same key event to the parent widget. This view's parent IS
        the host `table` (see __init__, super().__init__(table)), which shares the same current index and
        edit triggers, so the host opens a SECOND, independent editor and processes the identical keystroke
        again -- landing "1" in each, which then merge into "11" once the first one commits. Accepting the
        event once an editor is open here stops it from reaching the host table at all."""
        super().keyPressEvent(event)
        if self.state() == QAbstractItemView.State.EditingState:
            event.accept()

    def place(self) -> None:
        """Hidden unless `table` actually needs to scroll sideways, or the pinned columns alone would leave
        less than MIN_SCROLLABLE for the rest of the table (long real names on a very narrow window: at that
        point even one scrolling column could no longer be seen, so plain scrolling serves better). In sticky
        mode, also hidden until the real column has actually scrolled past the edge it sticks to -- otherwise
        visible and positioned over its pinned columns, using the viewport's own geometry (not `table`'s
        outer size, which ignores its frame and scrollbars)."""
        vp = self.host.viewport()
        width = sum(self.host.columnWidth(c) for c in self.columns)
        before = self.offset() if self.side == "left" else 0
        if self.sticky:
            if self.side == "left":
                past_edge = self.host.columnViewportPosition(min(self.columns)) < before
            else:
                last = max(self.columns)
                past_edge = self.host.columnViewportPosition(last) + self.host.columnWidth(last) > vp.width()
            visible = past_edge and vp.width() - before - width >= self.MIN_SCROLLABLE
        else:
            visible = self.host.horizontalScrollBar().maximum() > 0 and vp.width() - width >= self.MIN_SCROLLABLE
        if not (visible and self.active):
            self.setVisible(False)
            return
        self.setVisible(True)
        height = vp.height() + self.host.horizontalHeader().height()
        x = vp.x() + before if self.side == "left" else vp.x() + vp.width() - width
        self.setGeometry(x, 0, width, height)
        # a pane that was hidden while the table scrolled down must show the same rows
        self.updateGeometries()
        self.verticalScrollBar().setValue(self.host.verticalScrollBar().value())


def freeze_columns(table: Table, columns: list[int], side: str = "left", editable: bool = False,
                    sticky: bool = False) -> FrozenColumns:
    """Pin `columns` of `table` (built by make_table()) to its left or right edge. Call once, right after
    the table is built and its edit triggers set. Visibility is left to place() (called in __init__ and on
    every resize/scroll-range change) -- never force .show() here, or a table too narrow to pin anything
    would have its overlay forced visible again, covering the columns it was supposed to leave scrollable.
    `sticky`: see FrozenColumns -- use it when `columns` does not include the table's own edge column."""
    # per-column scrolling (the default on Windows) would only ever line a column's left edge up at x=0,
    # under the overlay -- which column ends up inside the scrollable strip next to it would be down to
    # luck. Per-pixel scrolling lets any column be brought fully into view.
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    frozen = FrozenColumns(table, columns, side, editable, sticky)
    table._frozen.append(frozen)
    return frozen


class PinBar(QWidget):
    """'Ghim cột:' tick boxes of a table (Tồn kho, Kiểm kê; customer, 30/11/2026): the ticked columns stay on the left
    while the table is scrolled sideways, side by side in the table's order.

    columns: (key kept in config.json, column, label of the tick box, widest it may stay when pinned or None).
    always: columns that stick without a box (Tồn kho: Tồn). field: the Config attribute that remembers the ticks."""

    def __init__(self, ctx, table: Table, field: str, columns: list[tuple], always: tuple = ()):
        super().__init__()
        self.ctx, self.table, self.field, self.columns = ctx, table, field, columns
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel(t("stock.pin"))
        label.setToolTip(t("stock.pin_tip"))
        row.addWidget(label)
        chosen = getattr(ctx.cfg, field).split(",")
        self.boxes: dict[str, QCheckBox] = {}
        for key, _col, text, _cap in columns:
            box = self.boxes[key] = QCheckBox(t(text))
            box.setToolTip(t("stock.pin_tip"))
            box.setChecked(key in chosen)
            box.toggled.connect(self._changed)
            row.addWidget(box)
        row.addStretch()
        cols = sorted([c for _k, c, _t, _cap in columns] + list(always))
        self.panes = {col: freeze_columns(table, [col], side="left", sticky=True) for col in cols}
        for col, pane in self.panes.items():
            pane.offset = lambda col=col: sum(table.columnWidth(c) for c, p in self.panes.items()
                                              if c < col and p.active)
        self.apply()

    def apply(self) -> None:
        """Call again after the table is filled: the widths of the pinned columns follow the contents."""
        capped = False
        for key, col, _text, cap in self.columns:
            self.panes[col].active = self.boxes[key].isChecked()
            # a very long name pinned would leave no room for the numbers beside it
            if cap and self.panes[col].active and self.table.columnWidth(col) > cap:
                self.table.setColumnWidth(col, cap)
                capped = capped or col == self.table.stretch
        if capped:
            self.table.natural = 0  # the width to keep when the window is wide is now the capped one
        for pane in self.panes.values():
            pane.place()

    def _changed(self) -> None:
        setattr(self.ctx.cfg, self.field, ",".join(key for key, box in self.boxes.items() if box.isChecked()))
        try:
            self.ctx.cfg.save()
        except OSError:
            pass  # only a preference
        self.apply()


def make_table(headers: list[str], stretch: int | None = 1) -> QTableWidget:
    table = Table(0, len(headers), stretch)
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.setWordWrap(False)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.Interactive)
    header.setHighlightSections(False)
    # Keep the order the query returns until the user clicks a column header.
    header.setSortIndicator(-1, Qt.AscendingOrder)
    return table


def enter_moves_down(dialog: QDialog, table: QTableWidget, event) -> bool:
    """For a dialog where many quantities are typed into a table: Enter goes to the next visible row (same
    column) and never presses the save button, which Qt would otherwise do (tester log 07/11/2026: Enter after a
    quantity opened "save?", and Enter again saved a half-typed form). Call from keyPressEvent; True = handled.
    Also make the dialog's buttons non-default (no_default_buttons)."""
    if event.key() not in (Qt.Key_Return, Qt.Key_Enter):
        return False
    r, c = table.currentRow(), table.currentColumn()
    for nxt in range(r + 1, table.rowCount()):
        if not table.isRowHidden(nxt):
            table.setCurrentCell(nxt, c)
            break
    event.accept()
    return True


def no_default_buttons(dialog: QDialog) -> None:
    for b in dialog.findChildren(QPushButton):
        b.setAutoDefault(False)
        b.setDefault(False)


def fill_table(table: QTableWidget, rows: list[list], ids: list | None = None, colors: list | None = None) -> None:
    """rows: list of cell lists; a cell is a QTableWidgetItem or a plain value."""
    sync_theme_colors()  # the user may switch light/dark while the app runs
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = value if isinstance(value, QTableWidgetItem) else text_item(value)
            if ids is not None and c == 0:
                item.setData(Qt.UserRole, ids[r])
            if colors and colors[r] is not None:
                item.setBackground(QBrush(colors[r]))
            if len(item.text()) > 20 and not item.toolTip():
                item.setToolTip(item.text())  # hover shows the whole name even in a narrow column
            table.setItem(r, c, item)
    table.setSortingEnabled(True)
    table.resizeColumnsToContents()
    for c in range(table.columnCount()):
        if table.columnWidth(c) > MAX_COLUMN_WIDTH:
            table.setColumnWidth(c, MAX_COLUMN_WIDTH)
    if isinstance(table, Table):
        table.natural = 0  # the width that fits the new contents
        table.fill_spare()


def only_editable(table: QTableWidget, columns) -> None:
    """After fill_table: cells of these columns can be typed into (double-click, or start typing), the
    others stay read-only."""
    table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                          | QAbstractItemView.AnyKeyPressed)
    tip = t("note.edit_tip")
    read_only = {}  # flags -> the same without 'editable': combining Qt flags is slow, and nearly every cell has the same
    for r in range(table.rowCount()):
        for c in range(table.columnCount()):
            item = table.item(r, c)
            if item is None:
                continue
            flags = item.flags()
            if c in columns:
                item.setFlags(flags | Qt.ItemIsEditable)
                item.setToolTip(tip + ("\n" + item.text() if item.text() else ""))
            else:
                if flags not in read_only:
                    read_only[flags] = flags & ~Qt.ItemIsEditable
                item.setFlags(read_only[flags])


def selected_id(table: QTableWidget):
    row = table.currentRow()
    if row < 0:
        return None
    item = table.item(row, 0)
    return item.data(Qt.UserRole) if item else None


def row_id(table: QTableWidget, row: int):
    item = table.item(row, 0)
    return item.data(Qt.UserRole) if item else None
