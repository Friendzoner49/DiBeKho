import AppKit

/// The columns of a DataTable kept in view when it is scrolled sideways (ui/common.FrozenColumns, sticky): each one
/// has a one-column table of its own over the left edge, shown once the real column would scroll past its place. They
/// stand side by side in the table's order, share the rows, the selection and the sorting, and scroll up and down
/// with the table.
@MainActor
final class PinnedPanes: NSObject {
    private final class Pane: NSScrollView {
        weak var host: NSScrollView?
        let table = NSTableView()
        /// the wheel over a pinned column moves the whole table
        override func scrollWheel(with event: NSEvent) { host?.scrollWheel(with: event) }
    }

    /// below this much room left for the rest of the table, a column is not pinned
    private static let minScrollable: CGFloat = 120

    private weak var host: NSScrollView?
    private weak var table: NSTableView?
    private var panes: [Int: Pane] = [:]
    private var pinned: [Int] = []

    func attach(host: NSScrollView, table: NSTableView) {
        self.host = host
        self.table = table
        host.contentView.postsBoundsChangedNotifications = true
        host.contentView.postsFrameChangedNotifications = true
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(place), name: NSView.boundsDidChangeNotification, object: host.contentView)
        center.addObserver(self, selector: #selector(place), name: NSView.frameDidChangeNotification, object: host.contentView)
        center.addObserver(self, selector: #selector(place), name: NSTableView.columnDidResizeNotification, object: table)
    }

    func set(_ columns: [Int], owner: NSTableViewDataSource & NSTableViewDelegate, doubleAction: Selector) {
        guard let host, let table else { return }
        let wanted = columns.filter { $0 >= 0 && $0 < table.tableColumns.count }.sorted()
        guard wanted != pinned else { return }
        pinned = wanted
        for (i, pane) in panes where !wanted.contains(i) {
            pane.removeFromSuperview()
            panes[i] = nil
        }
        for i in wanted where panes[i] == nil {
            let source = table.tableColumns[i]
            let pane = Pane()
            let inner = pane.table
            inner.style = table.style
            inner.usesAlternatingRowBackgroundColors = table.usesAlternatingRowBackgroundColors
            inner.columnAutoresizingStyle = .noColumnAutoresizing
            inner.allowsColumnReordering = false
            inner.allowsColumnResizing = false
            inner.allowsMultipleSelection = table.allowsMultipleSelection
            inner.rowHeight = table.rowHeight
            inner.intercellSpacing = table.intercellSpacing
            inner.gridStyleMask = table.gridStyleMask
            inner.gridColor = table.gridColor
            let column = NSTableColumn(identifier: source.identifier)
            column.title = source.title
            column.width = source.width
            column.headerCell.alignment = .center
            column.headerCell.font = source.headerCell.font
            column.sortDescriptorPrototype = source.sortDescriptorPrototype
            inner.addTableColumn(column)
            inner.dataSource = owner
            inner.delegate = owner
            inner.target = owner
            inner.doubleAction = doubleAction
            pane.host = host
            pane.documentView = inner
            pane.hasVerticalScroller = false
            pane.hasHorizontalScroller = false
            pane.verticalScrollElasticity = .none
            pane.borderType = .noBorder
            host.addSubview(pane)
            panes[i] = pane
        }
        reload()
        // CI only (build.yml, screens): scroll to the right end, so the picture shows the pinned columns
        if !wanted.isEmpty && ProcessInfo.processInfo.environment["DIBEKHO_PIN_SCROLL"] != nil {
            Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                self?.scrollToEnd()
            }
        }
    }

    private func scrollToEnd() {
        guard let host, let table else { return }
        let clip = host.contentView
        clip.scroll(to: NSPoint(x: max(0, table.frame.width - clip.bounds.width), y: clip.bounds.minY))
        host.reflectScrolledClipView(clip)
        place()
    }

    /// after the table's rows changed or were sorted
    func reload() {
        for pane in panes.values { pane.table.reloadData() }
        select()
        place()
    }

    /// the same rows selected as in the table
    func select() {
        guard let table else { return }
        for pane in panes.values where pane.table.selectedRowIndexes != table.selectedRowIndexes {
            pane.table.selectRowIndexes(table.selectedRowIndexes, byExtendingSelection: false)
        }
    }

    @objc func place() {
        guard let host, let table else { return }
        let clip = host.contentView
        var offset: CGFloat = 0
        for i in pinned {
            guard i < table.tableColumns.count, let pane = panes[i] else { continue }
            let width = table.tableColumns[i].width
            let full = width + table.intercellSpacing.width
            let past = table.rect(ofColumn: i).minX - clip.bounds.minX < offset - 0.5
            pane.isHidden = !(past && clip.bounds.width - offset - full >= Self.minScrollable)
            if !pane.isHidden {
                pane.table.tableColumns[0].width = width
                pane.frame = NSRect(x: clip.frame.minX + offset, y: 0, width: full, height: clip.frame.maxY)
                pane.contentView.scroll(to: NSPoint(x: 0, y: clip.bounds.minY))
                pane.reflectScrolledClipView(pane.contentView)
            }
            offset += full
        }
    }
}
