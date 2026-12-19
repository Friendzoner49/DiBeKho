import AppKit
import DiBeKhoCore
import SwiftUI

/// A column of a DataTable: title, width, numbers right-aligned; editable columns are yellow, as in the Python app.
struct Column {
    let title: String
    let width: CGFloat
    var numeric = false
    var editable = false
    /// at most this wide once fitted to the contents (stock_page: long real names must not push Tồn out of sight);
    /// the rest is elided, hover to read it
    var cap: CGFloat? = nil
    /// only as wide as its title (stock_page: the group is looked at least); the rest is elided, hover to read it
    var narrow = false
    /// always `width`, whatever the contents (stock_page: setColumnWidth(NOTE, 160))
    var fixed = false
    /// the cells in bold (Tồn kho: the stock column stands out, the owner's request 21/11/2026)
    var bold = false
    /// what hovering a cell says, before its text (the note cells)
    var tip: String? = nil
    /// a tick box: the cell's text is "☑ …" or "☐ …", a click goes to onTick
    var tick = false
    /// what hovering the column title says (Kiểm kê: short titles, the full text on hover; count_page._headers)
    var headerTip: String? = nil
}

/// header: a row in bold (an order over its lines in the customer window, the goods used most in the product window)
enum RowTone { case normal, low, negative, grey, header }

/// ⌘C copies the cell last clicked, as a Qt table does.
final class CopyTable: NSTableView {
    private var lastColumn = 0

    override func mouseDown(with event: NSEvent) {
        lastColumn = max(0, column(at: convert(event.locationInWindow, from: nil)))
        super.mouseDown(with: event)
    }

    /// One click on a yellow cell starts typing in it, whether its row was selected or not (AppKit's default lets
    /// only a cell of the selected row take the keyboard, so the first click on another row only selected it and
    /// the numbers typed then went nowhere: Kiểm kê on the customer's Mac, 04/12/2026).
    override func validateProposedFirstResponder(_ responder: NSResponder, for event: NSEvent?) -> Bool {
        if let field = responder as? NSTextField, field.isEditable { return true }
        return super.validateProposedFirstResponder(responder, for: event)
    }

    @objc func copy(_ sender: Any?) {
        guard selectedRow >= 0, lastColumn < numberOfColumns,
              let cell = view(atColumn: lastColumn, row: selectedRow, makeIfNecessary: true) as? NSTextField else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(cell.stringValue, forType: .string)
    }
}

/// A yellow cell: white with a blue frame while it has the keyboard, from the click on (customer, 04/12/2026: a
/// click left no sign of the cell chosen).
final class TypingField: NSTextField {
    private var restColor: NSColor?

    override func becomeFirstResponder() -> Bool {
        let ok = super.becomeFirstResponder()
        if ok && restColor == nil {
            restColor = backgroundColor
            backgroundColor = .white
            textColor = .black
            wantsLayer = true
            layer?.borderWidth = 2
            layer?.borderColor = NSColor.controlAccentColor.cgColor
        }
        return ok
    }

    override func textDidEndEditing(_ notification: Notification) {
        plain()
        super.textDidEndEditing(notification)
    }

    /// back to the cell's own colour (also when a reused cell is drawn for another row)
    func plain() {
        layer?.borderWidth = 0
        if let restColor { backgroundColor = restColor }
        restColor = nil
        textColor = .labelColor
    }
}

/// An AppKit NSTableView (fast with thousands of rows, columns the user can drag wider) inside SwiftUI.
/// Editable cells: typed text is handed to onEdit(row, column, text) when the cell is left; Enter goes on to the
/// same cell of the next row (as Enter moves down the quantities in the Python app).
struct DataTable: NSViewRepresentable {
    let columns: [Column]
    let rows: [[String]]
    var tones: [RowTone] = []
    /// a double click on a row (its index in rows)
    var onOpen: ((Int) -> Void)? = nil
    var onSelect: ((Int?) -> Void)? = nil
    /// more than one row can be selected (⌘ or Shift click); the rows chosen, as indexes in rows, go to onSelectMany
    var onSelectMany: (([Int]) -> Void)? = nil
    var onEdit: ((Int, Int, String) -> Void)? = nil
    /// a tick box clicked: its row (index in rows) and whether it is ticked now
    var onTick: ((Int, Bool) -> Void)? = nil
    /// cells of one row painted red (a difference after a count)
    var redCells: Set<[Int]> = []
    /// what hovering one cell ([row, column]) says instead of its text (Tồn kho: the import price on the value)
    var cellTips: [[Int]: String] = [:]
    /// columns shrink to the window's width when the table has cells to type in
    var fitWidth = true
    /// a click on a column title sorts by it (qt: setSortingEnabled); off for the tables whose rows are typed into
    var sortable = true
    /// the column that takes the room left once the others fit their contents (common.make_table stretch=1);
    /// nil: none. Tables with cells to type in share the width instead (fitWidth).
    var stretch: Int? = 1
    /// right click on a row (its index in rows): the menu's items, title and action; none: no menu for that row
    var rowMenu: ((Int) -> [(String, () -> Void)])? = nil
    /// columns kept in view when the table is scrolled sideways (PinnedColumns.swift); only with fitWidth false
    var pinned: [Int] = []
    /// what each row is (a product's id): after the rows changed, the same one stays selected wherever it went, and
    /// one that is gone is not replaced by its neighbour (one row selected at most)
    var ids: [Int64] = []
    /// with ids: when the selected row is gone, the first one is selected (ProductDialog._filter)
    var selectsFirst = false

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSScrollView {
        let table = CopyTable()
        // rows from edge to edge under their titles, as QTableWidget (the macOS 11+ default 'inset' style pads the
        // rows but not the header, so the columns looked shifted under their titles)
        table.style = .fullWidth
        table.usesAlternatingRowBackgroundColors = true
        table.columnAutoresizingStyle = .noColumnAutoresizing
        table.allowsColumnReordering = false
        table.rowHeight = UI.rowHeight
        table.intercellSpacing = NSSize(width: 6, height: 2)
        // QTableWidget draws its grid lines
        table.gridStyleMask = [.solidVerticalGridLineMask, .solidHorizontalGridLineMask]
        table.gridColor = UI.themed(0xD8D8D8, 0x444444)
        for (i, column) in columns.enumerated() {
            let tableColumn = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("c\(i)"))
            tableColumn.title = column.title
            tableColumn.width = column.width * UI.scale
            tableColumn.minWidth = 40
            tableColumn.headerCell.alignment = .center
            tableColumn.headerCell.font = UI.font(bold: true)
            tableColumn.headerToolTip = column.headerTip
            if sortable {
                tableColumn.sortDescriptorPrototype = NSSortDescriptor(key: "c\(i)", ascending: true)
            }
            table.addTableColumn(tableColumn)
        }
        table.dataSource = context.coordinator
        table.delegate = context.coordinator
        table.target = context.coordinator
        table.doubleAction = #selector(Coordinator.doubleClicked(_:))
        context.coordinator.table = table
        if rowMenu != nil {
            let menu = NSMenu()
            menu.delegate = context.coordinator
            table.menu = menu
        }
        let scroll = SoftScrollView()  // rounded corners (UI.swift)
        scroll.documentView = table
        scroll.hasVerticalScroller = true
        scroll.hasHorizontalScroller = true
        scroll.autohidesScrollers = false
        context.coordinator.panes.attach(host: scroll, table: table)
        if fitWidth && columns.contains(where: \.editable) {
            // a table with yellow cells to type in shares the visible width between its columns, so those cells are
            // always in sight (the Python app pins them to the right edge)
            context.coordinator.baseWidths = columns.map { $0.width * UI.scale }
            scroll.contentView.postsFrameChangedNotifications = true
            NotificationCenter.default.addObserver(context.coordinator, selector: #selector(Coordinator.fit),
                                                   name: NSView.frameDidChangeNotification, object: scroll.contentView)
            scroll.hasHorizontalScroller = false
        } else if stretch != nil {
            // the stretch column takes what the window gives beyond the contents (common.Table.fill_spare)
            context.coordinator.stretch = stretch
            context.coordinator.columns = columns
            scroll.contentView.postsFrameChangedNotifications = true
            NotificationCenter.default.addObserver(context.coordinator, selector: #selector(Coordinator.fillSpare),
                                                   name: NSView.frameDidChangeNotification, object: scroll.contentView)
        }
        return scroll
    }

    func updateNSView(_ view: NSScrollView, context: Context) {
        let coordinator = context.coordinator
        coordinator.columns = columns
        coordinator.onOpen = onOpen
        coordinator.onSelect = onSelect
        coordinator.onSelectMany = onSelectMany
        (view.documentView as? NSTableView)?.allowsMultipleSelection = onSelectMany != nil
        coordinator.onEdit = onEdit
        coordinator.onTick = onTick
        coordinator.rowMenu = rowMenu
        coordinator.selectsFirst = selectsFirst
        coordinator.retitle(columns)
        if coordinator.rows != rows || coordinator.ids != ids || coordinator.tones != tones || coordinator.redCells != redCells
            || coordinator.cellTips != cellTips {
            let selectedId = coordinator.selectedId
            let sameIdsBefore = coordinator.ids == ids
            coordinator.ids = ids
            let sameShape = coordinator.rows.count == rows.count
            // widths follow the contents when data first arrives, not at each letter typed in a filter box (the
            // Python pages hide rows there, so their columns keep their widths)
            let measure = coordinator.rows.isEmpty || coordinator.natural.isEmpty
            // a row is drawn again when its text, colour, red cells or hover texts changed
            func looks(_ tones: [RowTone], _ red: Set<[Int]>, _ tips: [[Int]: String]) -> [Int: String] {
                var out: [Int: String] = [:]
                for (i, tone) in tones.enumerated() where tone != .normal { out[i, default: ""] += "t\(tone)" }
                for cell in red.sorted(by: { $0.lexicographicallyPrecedes($1) }) where cell.count == 2 { out[cell[0], default: ""] += "r\(cell[1])" }
                for (cell, tip) in tips.sorted(by: { $0.key.lexicographicallyPrecedes($1.key) }) where cell.count == 2 {
                    out[cell[0], default: ""] += "h\(cell[1])=\(tip)"
                }
                return out
            }
            let (before, after) = (looks(coordinator.tones, coordinator.redCells, coordinator.cellTips), looks(tones, redCells, cellTips))
            let changed = sameShape ? IndexSet(rows.indices.filter { coordinator.rows[$0] != rows[$0] || before[$0] != after[$0] })
                : IndexSet()
            let sameIds = sameIdsBefore
            coordinator.rows = rows
            coordinator.tones = tones
            coordinator.redCells = redCells
            coordinator.cellTips = cellTips
            if sameShape && sameIds && columns.contains(where: \.editable) {
                // the same rows with other contents (a number typed, a note saved): only the rows that changed are drawn
                // again, so a cell being typed in, or one just clicked to type in, keeps the keyboard (drawing the whole
                // table threw away the cell clicked while leaving another: Kiểm kê, CI 04/12/2026)
                let shown = changed.compactMap { coordinator.order.isEmpty ? $0 : coordinator.order.firstIndex(of: $0) }
                coordinator.table?.reloadData(forRowIndexes: IndexSet(shown), columnIndexes: IndexSet(columns.indices))
                coordinator.panes.reload()
            } else {
                if ids.isEmpty {
                    coordinator.reloadKeepingSelection()
                } else {
                    coordinator.reload(selecting: selectedId)
                }
                if measure && !rows.isEmpty { coordinator.fitContents() }
            }
        }
        coordinator.panes.set(pinned, owner: coordinator, doubleAction: #selector(Coordinator.doubleClicked(_:)))
    }

    @MainActor
    final class Coordinator: NSObject, NSTableViewDataSource, NSTableViewDelegate, NSTextFieldDelegate, NSMenuDelegate {
        let panes = PinnedPanes()
        var rowMenu: ((Int) -> [(String, () -> Void)])?
        private var menuActions: [() -> Void] = []

        /// The right-click menu of the row under the mouse (orders_page._context_menu). Only in a plain window: an
        /// NSMenuItem's action is not delivered inside a dialog's modal session (see PopMenu in UI.swift); a table
        /// in a dialog needs the same watcher.
        func menuNeedsUpdate(_ menu: NSMenu) {
            menu.removeAllItems()
            menuActions = []
            guard let table, let rowMenu, table.clickedRow >= 0, table.clickedRow < rows.count else { return }
            for (title, action) in rowMenu(dataRow(table.clickedRow)) {
                let item = NSMenuItem(title: title, action: #selector(menuPicked(_:)), keyEquivalent: "")
                item.target = self
                item.tag = menuActions.count
                menuActions.append(action)
                menu.addItem(item)
            }
        }

        @objc func menuPicked(_ sender: NSMenuItem) {
            guard sender.tag >= 0, sender.tag < menuActions.count else { return }
            let action = menuActions[sender.tag]
            ActivityLog.write("menu", sender.title)
            // after the menu has closed (the action may open a message box)
            UI.later { action() }  // also inside a dialog's modal session
        }

        var columns: [Column] = []
        var rows: [[String]] = []
        var tones: [RowTone] = []
        var redCells: Set<[Int]> = []
        var cellTips: [[Int]: String] = [:]
        var baseWidths: [CGFloat] = []
        var stretch: Int?
        /// the widths that fit the contents (common.fill_table: resizeColumnsToContents, at most 520)
        var natural: [CGFloat] = []
        weak var table: NSTableView?
        /// the row of `rows` shown at each place of the table (the order the query gave until a title is clicked)
        var order: [Int] = []

        func dataRow(_ displayed: Int) -> Int { displayed < order.count ? order[displayed] : displayed }

        /// What a cell is sorted by: a date as year-month-day, a number as its value ('—' and empty first), else the text.
        enum Key: Equatable, Comparable {
            case number(Double)
            case text(String)

            static func < (a: Key, b: Key) -> Bool {
                switch (a, b) {
                case let (.number(x), .number(y)): return x < y
                case let (.text(x), .text(y)): return x.localizedStandardCompare(y) == .orderedAscending
                case (.number, .text): return true
                case (.text, .number): return false
                }
            }
        }

        static func key(_ text: String, numeric: Bool) -> Key {
            let t = text.trimmingCharacters(in: .whitespaces)
            if let m = t.range(of: #"^(\d{2})/(\d{2})/(\d{4})"#, options: .regularExpression) {
                let d = t[m].split(separator: "/").compactMap { Double($0) }
                if d.count == 3 { return .number(d[2] * 10000 + d[1] * 100 + d[0]) }
            }
            guard numeric else { return .text(t) }
            if t.isEmpty || t == "—" { return .number(-Double.greatestFiniteMagnitude) }
            if let amount = Format.sortAmount(t) { return .number(amount) }
            if let m = t.range(of: #"^-?[\d.]+(,\d+)?"#, options: .regularExpression) {
                let plain = t[m].replacingOccurrences(of: ".", with: "").replacingOccurrences(of: ",", with: ".")
                if let v = Double(plain) { return .number(v) }
            }
            return .text(t)
        }

        /// The order of the rows after the title last clicked (its arrow); ties keep the order of the query.
        func resort() {
            guard let descriptor = table?.sortDescriptors.first, let key = descriptor.key,
                  let column = Int(key.dropFirst()), column < columns.count else {
                order = []
                return
            }
            let numeric = columns[column].numeric
            let keys = rows.map { Self.key(column < $0.count ? $0[column] : "", numeric: numeric) }
            order = rows.indices.sorted { a, b in
                if keys[a] == keys[b] { return a < b }
                return descriptor.ascending ? keys[a] < keys[b] : keys[b] < keys[a]
            }
        }

        /// Sorts again and draws every row; the row that was selected stays selected wherever the sort puts it (the parent
        /// holds its index in `rows`, and a button such as 'Sửa phiếu đã chọn…' acts on it).
        func reloadKeepingSelection() {
            guard let table else { return }
            let before = table.selectedRow >= 0 ? dataRow(table.selectedRow) : nil
            resort()
            table.reloadData()
            panes.reload()
            guard let before, before < rows.count else { return }
            let shown = order.isEmpty ? before : (order.firstIndex(of: before) ?? before)
            if table.selectedRow != shown {
                // not while SwiftUI is updating its views (the selection tells the parent)
                UI.later { [weak table] in
                    table?.selectRowIndexes(IndexSet(integer: shown), byExtendingSelection: false)
                }
            }
        }

        var ids: [Int64] = []
        var selectsFirst = false

        var selectedId: Int64? {
            guard let table, table.selectedRow >= 0 else { return nil }
            let row = dataRow(table.selectedRow)
            return row < ids.count ? ids[row] : nil
        }

        /// The rows changed: the row with this id is selected again; gone: the first one (selectsFirst) or none. The
        /// parent is always told, as the same place in the table may now be another row.
        func reload(selecting id: Int64?) {
            guard let table else { return }
            resort()
            table.reloadData()
            panes.reload()
            UI.later { [weak self] in  // not while SwiftUI is updating its views
                guard let self, let table = self.table else { return }
                var wanted = id.flatMap { self.ids.firstIndex(of: $0) }
                if wanted == nil && self.selectsFirst && !self.rows.isEmpty { wanted = self.dataRow(0) }
                if let wanted {
                    let shown = self.order.isEmpty ? wanted : (self.order.firstIndex(of: wanted) ?? wanted)
                    if table.selectedRow != shown {
                        table.selectRowIndexes(IndexSet(integer: shown), byExtendingSelection: false)
                        table.scrollRowToVisible(shown)
                    }
                } else {
                    table.deselectAll(nil)
                }
                self.panes.select()
                self.onSelect?(wanted)
            }
        }

        func tableView(_ tableView: NSTableView, sortDescriptorsDidChange oldDescriptors: [NSSortDescriptor]) {
            if tableView !== table {  // a title clicked on a pinned column: the table sorts, and tells us again
                table?.sortDescriptors = tableView.sortDescriptors
                return
            }
            reloadKeepingSelection()
        }

        /// The columns in proportion to their widths, together as wide as the visible part of the table.
        @objc func fit() {
            guard let table, let clip = table.enclosingScrollView?.contentView, !baseWidths.isEmpty else { return }
            let spacing = table.intercellSpacing.width * CGFloat(baseWidths.count)
            let available = clip.bounds.width - spacing - 2
            let total = baseWidths.reduce(0, +)
            guard available > 100, total > 0 else { return }
            let factor = available / total
            for (column, base) in zip(table.tableColumns, baseWidths) {
                column.minWidth = 20
                column.width = floor(base * factor)
            }
        }

        /// Titles that changed since the table was made (Kiểm kê: «Theo app Kho tổng» → «Theo app Văn phòng Hà Nội»
        /// when another place is picked; count_page: setHorizontalHeaderLabels). Before, the titles were only set in
        /// makeNSView, so the header kept the first place (customer, 04/12/2026). A column narrower than its new
        /// title grows to fit it; the others keep the width they have.
        func retitle(_ columns: [Column]) {
            guard let table else { return }
            let bold = UI.font(bold: true)
            var changed = false
            for (i, column) in columns.enumerated() where i < table.tableColumns.count {
                let tableColumn = table.tableColumns[i]
                guard tableColumn.title != column.title else { continue }
                tableColumn.title = column.title
                let need = ceil((column.title as NSString).size(withAttributes: [.font: bold]).width + 26)
                if !column.narrow && !column.fixed && baseWidths.isEmpty && tableColumn.width < need {
                    tableColumn.width = need
                    if i < natural.count { natural[i] = max(natural[i], need) }
                }
                panes.retitle(i, column.title)
                changed = true
            }
            guard changed else { return }
            table.headerView?.needsDisplay = true
            if stretch != nil && baseWidths.isEmpty { fillSpare() }
        }

        /// Every column as wide as its title and cells (at most 520, as MAX_COLUMN_WIDTH), then fillSpare.
        func fitContents() {
            guard let table, baseWidths.isEmpty, table.tableColumns.count == columns.count else { return }
            let font = UI.font(), bold = UI.font(bold: true)
            let sample = rows.prefix(1000)  // as Qt's resize-to-contents precision
            natural = columns.indices.map { c in
                var width = (columns[c].title as NSString).size(withAttributes: [.font: bold]).width + 26  // sort arrow
                if columns[c].narrow { return ceil(width) }
                for (i, row) in sample.enumerated() where c < row.count && !row[c].isEmpty {
                    let strong = columns[c].bold || (i < tones.count && tones[i] == .header)
                    width = max(width, (row[c] as NSString).size(withAttributes: [.font: strong ? bold : font]).width + 14)
                }
                if columns[c].fixed { return columns[c].width * UI.scale }
                return min(ceil(width), 520, (columns[c].cap ?? 520) * UI.scale)
            }
            for (column, width) in zip(table.tableColumns, natural) {
                column.minWidth = 30
                column.width = width
            }
            fillSpare()
        }

        @objc func fillSpare() {
            guard let table, let stretch, stretch < table.tableColumns.count,
                  let clip = table.enclosingScrollView?.contentView else { return }
            // before any row has come (an empty Tra cứu), the width the screen gave the column; the table is still
            // filled to its right edge, as a Qt table with a stretched section
            let least: CGFloat
            if stretch < natural.count {
                least = natural[stretch]
            } else if stretch < columns.count {
                least = columns[stretch].width * UI.scale
            } else {
                least = 40
            }
            let spacing = table.intercellSpacing.width * CGFloat(table.tableColumns.count)
            let others = table.tableColumns.enumerated().filter { $0.offset != stretch }.reduce(CGFloat(0)) { $0 + $1.element.width }
            table.tableColumns[stretch].width = max(least, floor(clip.bounds.width - others - spacing - 2))
        }

        var onOpen: ((Int) -> Void)?
        var onSelect: ((Int?) -> Void)?
        var onSelectMany: (([Int]) -> Void)?
        var onEdit: ((Int, Int, String) -> Void)?
        var onTick: ((Int, Bool) -> Void)?

        @objc func ticked(_ sender: NSButton) {
            guard let table else { return }
            let row = table.row(for: sender)
            guard row >= 0 && row < rows.count else { return }
            let (shown, on) = (dataRow(row), sender.state == .on)
            UI.endTyping()  // a cell being typed in is kept first: the row is drawn again after the tick
            onTick?(shown, on)
        }

        /// The tick box of a cell; its whole width can be clicked.
        private func tickBox(_ tableView: NSTableView, _ identifier: NSUserInterfaceItemIdentifier, _ text: String) -> NSButton {
            let button: NSButton
            if let reused = tableView.makeView(withIdentifier: identifier, owner: self) as? NSButton {
                button = reused
            } else {
                button = NSButton(checkboxWithTitle: "", target: self, action: #selector(ticked(_:)))
                button.identifier = identifier
                button.font = UI.font()
            }
            button.title = String(text.dropFirst(2))
            button.state = text.hasPrefix("☑") ? .on : .off
            return button
        }

        @objc func doubleClicked(_ sender: NSTableView) {
            let row = sender.clickedRow
            // a pinned column's table has one column, never an editable one
            let column = sender === table ? sender.clickedColumn : -1
            if column >= 0 && column < columns.count && columns[column].editable {
                // a double click on a yellow cell: typing there, the cursor at the end of its text
                if row >= 0, let field = sender.view(atColumn: column, row: row, makeIfNecessary: true) as? NSTextField,
                   field.isEditable {
                    if field.currentEditor() == nil { sender.window?.makeFirstResponder(field) }
                    field.currentEditor()?.moveToEndOfDocument(nil)
                }
                return
            }
            if row >= 0 && row < rows.count { onOpen?(dataRow(row)) }
        }

        func numberOfRows(in tableView: NSTableView) -> Int { rows.count }

        func tableViewSelectionDidChange(_ notification: Notification) {
            guard let table else { return }
            if let pane = notification.object as? NSTableView, pane !== table {
                // a row clicked on a pinned column is selected in the table, which then tells the parent
                if pane.selectedRowIndexes != table.selectedRowIndexes {
                    table.selectRowIndexes(pane.selectedRowIndexes, byExtendingSelection: false)
                }
                return
            }
            panes.select()
            onSelect?(table.selectedRow >= 0 ? dataRow(table.selectedRow) : nil)
            onSelectMany?(table.selectedRowIndexes.map { dataRow($0) })
        }

        func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
            guard let identifier = tableColumn?.identifier,
                  let index = Int(identifier.rawValue.dropFirst()), index < columns.count, row < rows.count else { return nil }
            let column = columns[index]
            if column.tick {
                let cells = rows[dataRow(row)]
                return tickBox(tableView, identifier, index < cells.count ? cells[index] : "")
            }
            let field: NSTextField
            if let reused = tableView.makeView(withIdentifier: identifier, owner: self) as? NSTextField {
                field = reused
            } else {
                field = column.editable ? TypingField(string: "") : NSTextField(labelWithString: "")
                field.identifier = identifier
                field.lineBreakMode = .byTruncatingTail
                field.font = UI.font()
                if column.editable {
                    field.isBordered = false
                    field.drawsBackground = true
                    field.backgroundColor = UI.yellow
                    field.focusRingType = .none
                    field.delegate = self
                    field.cell?.isScrollable = true
                }
            }
            let shown = dataRow(row)
            let text = index < rows[shown].count ? rows[shown][index] : ""
            field.stringValue = text
            if let own = cellTips[[shown, index]] {
                field.toolTip = own
            } else if let tip = column.tip {
                field.toolTip = text.isEmpty ? tip : tip + "\n" + text
            } else {
                field.toolTip = !text.isEmpty && (text.count > 18 || column.cap != nil || column.narrow) ? text : nil
            }
            field.alignment = column.numeric ? .right : .left
            if field.currentEditor() == nil { (field as? TypingField)?.plain() }  // a reused cell drops the typing frame
            if column.editable {
                // a note cell in a low / negative row takes the row's colour (Python: the whole row), else yellow
                let tone = shown < tones.count ? tones[shown] : .normal
                field.backgroundColor = redCells.contains([shown, index]) ? UI.red
                    : tone == .negative ? UI.red : tone == .low ? UI.orange : UI.yellow
            } else if redCells.contains([shown, index]) {
                field.drawsBackground = true
                field.backgroundColor = UI.red
            } else {
                field.drawsBackground = false
            }
            let rowTone = shown < tones.count ? tones[shown] : .normal
            field.textColor = rowTone == .grey ? .secondaryLabelColor : .labelColor
            field.font = UI.font(bold: rowTone == .header || column.bold)
            return field
        }

        /// Rows running low are orange, below zero red: the whole row's background, as in the Python app.
        func tableView(_ tableView: NSTableView, didAdd rowView: NSTableRowView, forRow row: Int) {
            let shown = dataRow(row)
            switch shown < tones.count ? tones[shown] : .normal {
            case .negative: rowView.backgroundColor = UI.red
            case .low: rowView.backgroundColor = UI.orange
            default: rowView.backgroundColor = .clear  // row views are reused: drop the colour of the previous row
            }
        }

        // ---- typing in a yellow cell

        func controlTextDidEndEditing(_ notification: Notification) {
            guard let field = notification.object as? NSTextField, let table else { return }
            let row = table.row(for: field)
            let column = table.column(for: field)
            guard row >= 0, column >= 0, row < rows.count else { return }
            let text = field.stringValue
            let shown = dataRow(row)
            if column < rows[shown].count && rows[shown][column] != text {
                onEdit?(shown, column, text)
            }
            let movement = notification.userInfo?["NSTextMovement"] as? Int
            if movement == NSTextMovement.return.rawValue, row + 1 < rows.count {
                // Enter: the same column of the next row, never a button of the window
                UI.later {
                    table.scrollRowToVisible(row + 1)
                    if let next = table.view(atColumn: column, row: row + 1, makeIfNecessary: true) as? NSTextField {
                        table.window?.makeFirstResponder(next)
                    }
                }
            }
        }
    }
}
