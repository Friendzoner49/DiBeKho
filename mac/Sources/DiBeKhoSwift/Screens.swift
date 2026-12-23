import AppKit
import DiBeKhoCore
import GRDB
import SwiftUI

/// The page windows of the Python app (PageWindow): opened beside the main window from Tra cứu and Kiểm kê.
@MainActor
enum Screens {
    static func orders(_ model: AppModel) {
        Windows.show(t("nav.orders"), width: 1200, height: 760, modal: false, key: "orders") { _ in OrdersPage(model: model) }
    }

    static func customers(_ model: AppModel) {
        Windows.show(t("nav.customers"), width: 1200, height: 760, modal: false, key: "customers") { _ in CustomersPage(model: model) }
    }

    static func stats(_ model: AppModel) {
        Windows.show(t("nav.stats"), width: 1200, height: 760, modal: false, key: "stats") { _ in StatsPage(model: model) }
    }

    /// Phiếu chuyển hàng… / Phiếu dùng thử… / Phiếu kiểm kê… (OrdersPage(fixed_kind=…) of the Python app)
    static func history(_ kind: String, _ model: AppModel) {
        Windows.show(t("kind.\(kind)_plural"), width: 1200, height: 760, modal: false, key: "history-\(kind)") { _ in
            OrdersPage(model: model, fixedKind: kind)
        }
    }

    /// key: "order-12", "customer-3"…: one window for each
    static func detail(_ data: DetailData, _ model: AppModel, key: String) {
        Windows.show(data.title, width: 1100, height: 700, modal: false, key: key, refresh: true) { _ in DetailView(data: data, model: model) }
    }

    /// For the screenshots of the build workflow (DIBEKHO_WINDOW).
    static func open(_ name: String, _ model: AppModel) {
        switch name {
        case "orders": orders(model)
        case "customers": customers(model)
        case "stats": stats(model)
        case "transfers": history("transfer", model)
        case "transfer": Forms.transfer(model)
        case "trial": Forms.trial(model)
        case "receipt": ReceiptForm.open(model)
        case "issue": IssueForm.open(model)
        case "online-form": IssueForm.open(model, online: true)
        case "online-order":
            let id = model.read { try Int64.fetchOne($0, sql: "SELECT id FROM documents WHERE is_online(code) ORDER BY id LIMIT 1") }
            if let id = id ?? nil { model.openOrder(id) }
        case "online-return-form": ReceiptForm.open(model, online: true)
        case "order": model.openOrder(2)
        case "receipt-detail":
            let id = model.read { try Int64.fetchOne($0, sql: "SELECT id FROM documents WHERE kind = 'receipt' AND receipt_source <> 'return' AND status = 'active' ORDER BY id LIMIT 1") }
            if let id = id ?? nil { model.openOrder(id) }
        case "customer": model.openCustomer(1)
        case "product": model.openProduct(1)
        case "trials": history("trial", model)
        default: break
        }
    }
}

// ---- Đơn hàng (ui/orders_page.OrdersPage); with a fixed kind also Phiếu chuyển hàng… / Phiếu dùng thử… /
// Phiếu kiểm kê… (OrdersPage(fixed_kind=…)): the same filters, minus the kind, customer and currency boxes

struct OrdersPage: View {
    @ObservedObject var model: AppModel
    let fixedKind: String?
    /// the Bán online tab: online orders only (kind "receipt": the goods sent back from them, a list apart), both currencies side by side, no places or fees
    let online: Bool
    @State private var kind: String
    /// a transfer or a count is rare: don't hide one past 90 days (orders_page: all_time checked with a fixed kind)
    @State private var allTime: Bool
    @State private var from = Dates.iso(Calendar.current.date(byAdding: .day, value: -90, to: Date()) ?? Date())
    @State private var to = Dates.today
    @State private var customerId: Int64 = 0
    @State private var productId: Int64 = 0
    @State private var text = ""
    @State private var includeClosed = false
    @State private var currency = ""
    @State private var selected: Int?
    /// the orders chosen (their ids), to download several originals at once
    @State private var chosen: [Int64] = []
    @StateObject private var originals = OriginalsDownloader()

    static let kinds = ["delivery", "receipt", "stock_count", "transfer", "trial"]

    init(model: AppModel, fixedKind: String? = nil, online: Bool = false) {
        self.model = model
        self.fixedKind = fixedKind
        self.online = online
        // DIBEKHO_ONLINE_TAB=1: the returns first, for the screenshots of the build workflow
        let returnsFirst = online && ProcessInfo.processInfo.environment["DIBEKHO_ONLINE_TAB"] == "1"
        _kind = State(initialValue: fixedKind ?? (returnsFirst ? "receipt" : "delivery"))
        _allTime = State(initialValue: fixedKind != nil)
    }

    /// Delivery: taken from; receipt: put in; transfer: from → to; '(?)' while a note waits for its place (_place)
    static func place(_ d: Row) -> String {
        let kind = Details.text(d, "kind")
        let location: Int64? = d["location_id"]
        if kind == "transfer" {
            let to: Int64? = d["to_location_id"]
            return "\(UI.locationName(location)) → \(UI.locationName(to))"
        }
        if kind == "delivery" && ((d["places"] as Int?) ?? 0) > 1 { return t("loc.both") }
        if kind == "delivery" || kind == "receipt" {
            return UI.locationName(location) + (((d["location_set"] as Int?) ?? 1) != 0 ? "" : " (?)")
        }
        if kind == "trial" { return UI.locationName(location) }
        return ""
    }

    private func load() -> [Row] {
        let k = kind
        let start: String? = allTime ? nil : from
        let end: String? = allTime ? nil : to
        let cid = customerId, pid = productId, closed = includeClosed
        let needle = text.trimmingCharacters(in: .whitespaces)
        let apart: Bool? = k == "delivery" || k == "receipt" ? self.online : nil
        let docs = model.read {
            try OrderQueries.documents($0, kind: k, from: start, to: end, customerId: cid, productId: pid,
                                       includeClosed: closed, text: needle, online: apart)
        } ?? []
        var shown = docs
        if online && k == "delivery" {  // all sent back: it stands under «Khách trả lại»
            let gone = model.read { try Receipts.returnedOrders($0) } ?? []
            shown = docs.filter { !gone.contains($0["id"]) }
        }
        let want = kind == "delivery" ? currency : ""
        if want.isEmpty { return shown }
        return shown.filter { (Details.text($0, "currency") == "CNY") == (want == "CNY") }
    }

    var body: some View {
        _ = model.version
        let docs = load()
        return VStack(alignment: .leading, spacing: 6) {
            PageHeader(title: online ? t("nav.online") : fixedKind.map { t("kind.\($0)_plural") } ?? t("nav.orders"),
                       hint: t(online ? "online.hint" : "orders.hint"))
            if online { onlineTop(docs) }
            OrdersFilterRows(model: model, fixedKind: fixedKind, online: online, kind: $kind, allTime: $allTime, from: $from, to: $to,
                             customerId: $customerId, productId: $productId, text: $text,
                             includeClosed: $includeClosed, currency: $currency)
            HStack {
                Text(countText(docs))
                Spacer()
                if returns {
                    Button(t("receipts.edit_selected")) { editReturn(docs) }
                }
                if fixedKind == "transfer" {
                    Button(t("transfer.edit_selected")) { editSelected(docs) }
                }
                if downloads {
                    Button(t("btn.download_original")) { downloadSelected(docs) }
                        .help(t("originals.tip"))
                        .disabled(originals.running)
                }
            }
            OriginalsProgress(downloader: originals)
            table(docs)
        }
    }

    /// Bán online shows the goods customers sent back, not the orders
    private var returns: Bool { online && kind == "receipt" }

    private func onlineTop(_ docs: [Row]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                bigButton("online.new") { IssueForm.open(model, online: true) }
                bigButton("online.return_new") { ReceiptForm.open(model, online: true) { show("receipt") } }
                if !returns { bigButton("online.return_all") { returnWhole(docs) }.help(t("online.return_all_tip")) }
                Spacer()
            }
            TabBar(titles: [t("online.tab_orders"), t("online.tab_returns")],
                   selection: Binding(get: { returns ? 1 : 0 }, set: { show($0 == 1 ? "receipt" : "delivery") }))
        }
    }

    private func bigButton(_ key: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(t(key)).font(.system(size: UI.baseSize + 2, weight: .bold))
                .frame(minHeight: 40 * UI.scale).padding(.horizontal, 10)
        }
    }

    private func show(_ list: String) {
        if kind != list { selected = nil }
        kind = list
    }

    private func returnWhole(_ docs: [Row]) {
        guard let i = selected, i < docs.count else { return UI.error(t("online.return_select_one")) }
        let id: Int64 = docs[i]["id"]
        let found: Receipts.Input? = model.read { try Receipts.wholeReturn($0, docId: id, on: Dates.today) } ?? nil
        guard let data = found else { return UI.error(t("online.return_nothing")) }
        ReceiptForm.open(model, online: true, prefill: data) { show("receipt") }
    }

    private func editReturn(_ docs: [Row]) {
        guard let i = selected, i < docs.count else { return UI.error(t("orders.select_first")) }
        if Details.text(docs[i], "status") != "active" { return UI.error(t("receipts.not_active")) }
        ReceiptForm.open(model, docId: docs[i]["id"])
    }

    /// «12 phiếu»; the online tab adds what the orders in force come to, dong and yuan apart
    private func countText(_ docs: [Row]) -> String {
        guard online else { return t("orders.count", ["count": String(docs.count)]) }
        var vnd = 0.0, cny = 0.0
        for d in docs where Details.text(d, "status") == "active" {
            let goods = Details.number(d, "goods_amount") ?? 0
            if Details.text(d, "currency") == "CNY" { cny += goods } else { vnd += goods }
        }
        return t(returns ? "online.return_count" : "online.count", ["count": String(docs.count), "vnd": Format.dong(vnd), "cny": Format.yuan(cny)])
    }

    private func editSelected(_ docs: [Row]) {
        guard let i = selected, i < docs.count else { return UI.error(t("orders.select_first")) }
        if Details.text(docs[i], "status") != "active" { return UI.error(t("orders.not_active")) }
        UI.later { _ = Forms.transfer(model, docId: docs[i]["id"]) }  // never inside the button's handling
    }

    /// The delivery list of a signed-in owner (orders_page.download_button)
    private var downloads: Bool { kind == "delivery" && fixedKind == nil && OriginalsDownloader.allowed }

    private func downloadSelected(_ docs: [Row]) {
        let shown: [Int64] = docs.map { $0["id"] }
        let ids = shown.filter { chosen.contains($0) }  // in the order of the table, none a filter has hidden since
        guard !ids.isEmpty else { return UI.error(t("originals.select_first")) }
        guard let folders = model.folders else { return }
        let found: [OriginalsDownloader.Order] = model.read { db in
            try ids.compactMap { id -> OriginalsDownloader.Order? in
                guard let row = try Row.fetchOne(db, sql: "SELECT code, source_hash FROM documents WHERE id = ?",
                                                 arguments: [id]) else { return nil }
                return (hash: Details.text(row, "source_hash"), code: Details.text(row, "code"))
            }
        } ?? []
        var seen: Set<String> = []
        let wanted = found.filter { !$0.hash.isEmpty && Deliveries.originalCopy(folders, $0.hash) == nil && seen.insert($0.hash).inserted }
        guard !wanted.isEmpty else { return UI.info(t("originals.have_all")) }
        originals.start(model, wanted) { result in
            guard let result else { return UI.error(t("originals.offline")) }
            let text = OriginalsDownloader.summary(result, wanted)
            if result.absent.isEmpty && result.failed.isEmpty { UI.info(text) } else { UI.error(text) }
        }
    }

    private static func cells(_ d: Row, money: Bool, online: Bool) -> [String] {
        let platform = Details.text(d, "platform")
        var cells = [Format.date(Details.text(d, "doc_date")), Details.text(d, "code"),
                     online && !platform.isEmpty ? platform : Details.text(d, "customer_name")]
        if online { cells.append(platform.isEmpty ? "" : Details.text(d, "customer_name")) }
        cells += [online ? Details.text(d, "ref_code") : place(d), String((d["line_count"] as Int?) ?? 0),
                     Format.quantity(Details.number(d, "total_qty"))]
        if money {
            let sale = online || Details.text(d, "kind") == "delivery"
            let cur = Details.text(d, "currency")
            let rate: Double? = d["fx_rate"]
            let goods: Double? = d["goods_amount"]
            let fees: Double? = d["fee_amount"]
            let yuan = cur == "CNY"
            let goodsText = sale ? Format.money(goods, currency: cur, rate: rate) : ""
            let feesText = sale && (fees ?? 0) != 0 ? Format.money(fees, currency: cur, rate: rate, approx: false) : ""
            cells += [yuan ? "" : goodsText, yuan ? goodsText : ""]
            if !online { cells.append(feesText) }
        }
        cells += [t("status.\(Details.text(d, "status"))"), Details.text(d, "source_file")]
        return cells
    }

    private func table(_ docs: [Row]) -> some View {
        // the goods and fees columns are always blank outside delivery notes: hidden in the fixed-kind windows
        let money = fixedKind == nil
        let whoTitle: String = t(online ? "online.platform" : "col.customer")
        let whoWidth: CGFloat = online ? 160 : 240
        let refTitle: String = t(online ? "online.ref" : "col.place")
        var columns = [Column(title: t("col.date"), width: 90), Column(title: t("col.doc_code"), width: 80),
                       Column(title: whoTitle, width: whoWidth), Column(title: refTitle, width: 150),
                       Column(title: t("col.lines"), width: 60, numeric: true),
                       Column(title: t("col.total_qty"), width: 90, numeric: true)]
        if money {
            columns += [Column(title: t("col.goods_vnd"), width: 120, numeric: true),
                        Column(title: t("col.goods_cny"), width: 120, numeric: true)]
            if !online { columns.append(Column(title: t("col.fees"), width: 90, numeric: true)) }
        }
        columns += [Column(title: t("col.status"), width: 110), Column(title: t("col.file"), width: 200)]
        if online { columns.insert(Column(title: t("online.company"), width: 180), at: 3) }
        let rows = docs.map { Self.cells($0, money: money, online: online) }
        let tones: [RowTone] = docs.map { Details.text($0, "status") == "active" ? .normal : .grey }
        // several rows may be selected only where there is something to do with several: downloading
        var pickMany: (([Int]) -> Void)? = nil
        if downloads { pickMany = { picked in chosen = picked.filter { $0 < docs.count }.map { docs[$0]["id"] } } }
        return DataTable(
            columns: columns,
            rows: rows,
            tones: tones,
            onOpen: { i in model.openOrder(docs[i]["id"]) },
            onSelect: { selected = $0 },
            onSelectMany: pickMany,
            stretch: 2,
            rowMenu: { i in menu(docs[i]) })
    }

    /// Right click on a delivery note in force: Đọc lại cả phiếu (orders_page._context_menu)
    private func menu(_ d: Row) -> [(String, () -> Void)] {
        guard Details.text(d, "kind") == "delivery", Details.text(d, "status") == "active", model.writable else { return [] }
        let id: Int64 = d["id"]
        let model = self.model
        return [(t("btn.reread_doc"), { LearnedScreen.rereadOrder(model, docId: id) {} })]
    }
}

/// The filter boxes of the Đơn hàng window, in the three rows of orders_page.py's grid.
struct OrdersFilterRows: View {
    @ObservedObject var model: AppModel
    let fixedKind: String?
    var online = false
    @Binding var kind: String
    @Binding var allTime: Bool
    @Binding var from: String
    @Binding var to: String
    @Binding var customerId: Int64
    @Binding var productId: Int64
    @Binding var text: String
    @Binding var includeClosed: Bool
    @Binding var currency: String
    @State private var customerText = ""
    @State private var productText = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            periodRow
            whoRow
            textRow
        }
    }

    private var periodRow: some View {
        HStack {
            if fixedKind == nil && !online {
                Text(t("orders.kind"))
                Picker("", selection: $kind) {
                    ForEach(OrdersPage.kinds, id: \.self) { k in Text(t("kind.\(k)_plural")).tag(k) }
                }
                .labelsHidden()
                .frame(width: 180 * UI.scale)
            }
            Text(t("filter.from"))
            DateBox(iso: $from).disabled(allTime)
            Text(t("filter.to"))
            DateBox(iso: $to).disabled(allTime)
            Toggle(t("filter.all_time"), isOn: $allTime)
            Spacer()
        }
    }

    private var customerChoices: [FilterChoice] {
        let rows = model.read { try Lookup.customers($0) } ?? []
        return FilterChoice.unique(rows.map { (id: $0["id"], name: Details.text($0, "name"), mark: Details.text($0, "phone")) })
    }

    private var productChoices: [FilterChoice] {
        let products = model.read { try Catalog.products($0, includeInactive: true) } ?? []
        return FilterChoice.unique(products.map { (id: $0.id, name: $0.longLabel, mark: $0.code) })
    }

    /// A filter box to type in: what fits is listed under it. Empty, or only part of a name: every customer (product).
    private func chooser(_ choices: [FilterChoice], text: Binding<String>, id: Binding<Int64>) -> some View {
        ComboField(text: Binding(get: { text.wrappedValue }, set: { typed in
            text.wrappedValue = typed
            let name = TextRules.clean(typed)
            id.wrappedValue = choices.first(where: { TextRules.clean($0.name) == name })?.id ?? 0
        }), placeholder: t("filter.all"), items: choices.map(\.name), suggests: true)
        .frame(maxWidth: 360 * UI.scale)
    }

    private var whoRow: some View {
        let customers = customerChoices
        let products = productChoices
        return HStack {
            if fixedKind == nil && !online {
                Text(t("col.customer"))
                chooser(customers, text: $customerText, id: $customerId)
            }
            Text(t("col.product"))
            chooser(products, text: $productText, id: $productId)
            Toggle(t("orders.include_cancelled"), isOn: $includeClosed)
            Spacer()
        }
    }

    private var textRow: some View {
        HStack {
            ClearableField(placeholder: t(online ? "online.text_filter" : "orders.text_filter"), text: $text)
            if fixedKind == nil && !online {
                Text(t("col.currency"))
                Picker("", selection: $currency) {
                    Text(t("orders.currency_all")).tag("")
                    Text(t("orders.currency_vnd")).tag("VND")
                    Text(t("orders.currency_cny")).tag("CNY")
                }
                .labelsHidden()
                .frame(width: 160 * UI.scale)
            }
        }
    }
}

/// One customer or product of a filter box.
struct FilterChoice: Identifiable {
    let id: Int64
    let name: String

    /// Two of the same name are told apart by their mark (phone number, product code): the box finds one by its name.
    static func unique(_ all: [(id: Int64, name: String, mark: String)]) -> [FilterChoice] {
        var count: [String: Int] = [:]
        for c in all { count[c.name, default: 0] += 1 }
        return all.map { c in
            let twin = (count[c.name] ?? 0) > 1 && !c.mark.isEmpty
            return FilterChoice(id: c.id, name: twin ? c.name + " · " + c.mark : c.name)
        }
    }
}

// ---- Khách hàng (ui/orders_page.CustomersPage)

struct CustomersPage: View {
    @ObservedObject var model: AppModel
    @State private var selected: [Int] = []

    var body: some View {
        let rows = model.customers
        VStack(alignment: .leading, spacing: 6) {
            PageHeader(title: t("nav.customers"), hint: t("customers.hint"))
            HStack {
                ClearableField(placeholder: t("customers.filter"), text: $model.customerFilter)
                Button(t("cust.merge_button")) {
                    let picked = selected.filter { $0 < rows.count }.map { i -> (id: Int64, name: String, orders: Int) in
                        (rows[i]["id"], Details.text(rows[i], "name"), (rows[i]["order_count"] as Int?) ?? 0)
                    }
                    UI.later { Forms.mergeCustomers(model, picked: picked) }
                }
                .help(t("cust.merge_tip"))
            }
            // columns in the order of orders_page.CustomersPage; Địa chỉ takes the room left (stretch=3)
            DataTable(
                columns: [Column(title: t("col.customer"), width: 240), Column(title: t("col.contact"), width: 120),
                          Column(title: t("col.phone"), width: 110), Column(title: t("col.address"), width: 200),
                          Column(title: t("col.orders"), width: 60, numeric: true),
                          Column(title: t("col.revenue"), width: 240, numeric: true),
                          Column(title: t("col.first_order"), width: 100), Column(title: t("col.last_order"), width: 100),
                          Column(title: t("col.tax_code"), width: 110), Column(title: t("col.email"), width: 170)],
                rows: rows.map { c in
                    [Details.text(c, "name"), Details.text(c, "contact"), Details.text(c, "phone"), Details.text(c, "address"),
                     String((c["order_count"] as Int?) ?? 0),
                     Format.both(Details.number(c, "revenue"), Details.number(c, "revenue_cny"),
                                 approx: Details.number(c, "revenue_approx")),
                     Format.date(Details.text(c, "first_order")), Format.date(Details.text(c, "last_order")),
                     Details.text(c, "tax_code"), Details.text(c, "email")]
                },
                onOpen: { i in model.openCustomer(rows[i]["id"]) },
                onSelectMany: { selected = $0 },
                stretch: 3)
        }
    }
}

// ---- Thống kê (ui/stats_page.py): the period and «Chia theo», the scope (Mặt hàng / Nhóm hàng / Khách hàng) with
// Xuất Excel…, the summary of every product, the most issued beside the chart

struct StatsPage: View {
    @ObservedObject var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            PageHeader(title: t("nav.stats"), hint: t("stats.hint"))
            StatsPeriodRow(model: model)
            HStack(spacing: 8) {
                ForEach([StatsScope.Kind.products, .categories, .customers], id: \.self) { kind in
                    Button(StatsScope.buttonText(model, kind)) { UI.later { StatsScope.pick(model, kind) } }
                }
                Spacer()
                Button(t("stats.export")) { UI.later { StatsExport.run(model) } }
            }
            Text(caption).fixedSize(horizontal: false, vertical: true)
            // the summary over the most issued and the chart, in splitters (stats_page.py: QSplitter)
            VSplitView {
                summaryTable.frame(minHeight: 150)
                HSplitView {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(t("stats.top_title"))
                        topTable
                    }
                    .frame(minWidth: 260)
                    StatsChart(daily: model.daily).frame(minWidth: 260)
                }
                .frame(minHeight: 160)
            }
        }
    }

    /// '11/2026 · 9 mặt hàng · nhập 0 · xuất 0' and the money line under it (StatsPage.run, common.money_text)
    private var caption: String {
        let rows = model.summary
        let totalIn = rows.reduce(0.0) { $0 + $1.qtyIn }, totalOut = rows.reduce(0.0) { $0 + $1.qtyOut }
        var text = t("stats.caption", ["period": StatsExport.periodLabel(model), "products": String(rows.count),
                                       "qty_in": Format.quantity(totalIn), "qty_out": Format.quantity(totalOut)])
        if let m = model.money { text += "\n" + Self.moneyText(m) }
        return text
    }

    static func moneyText(_ m: Stats.Money) -> String {
        let total = Format.both(m.total, m.totalCny, approx: m.approx)
        var text: String
        if m.fees == nil {
            text = t("stats.money_goods", ["goods": total, "orders": String(m.orders)])
        } else {
            text = t("stats.money", ["total": total, "goods": Format.both(m.goods, m.goodsCny, approx: nil, brackets: false),
                                     "fees": Format.both(m.fees, m.feesCny, approx: nil, brackets: false),
                                     "orders": String(m.orders)])
        }
        if m.returned != 0 || m.returnedCny != 0 {
            text += t("money.returned", ["returned": Format.both(m.returned, m.returnedCny, approx: nil, brackets: false)])
        }
        if m.unpriced > 0 { text += " · " + t("stats.unpriced", ["count": String(m.unpriced)]) }
        return text
    }

    /// num_item(x or None): nothing in the cell for 0
    private static func blankZero(_ v: Double) -> String { v == 0 ? "" : Format.quantity(v) }

    /// _revenue_item: blank when the product has no priced line
    private static func revenue(_ r: Stats.SummaryRow) -> String {
        r.revenue == nil && r.revenueCny == nil ? "" : Format.both(r.revenue, r.revenueCny, approx: r.revenueApprox)
    }

    /// Tồn đầu / cuối kỳ are left out when customers are chosen; «Chia theo» adds 'Nhập dd/MM', 'Xuất dd/MM'… (run)
    private var summaryColumns: [Column] {
        let stock = !model.statsFilters.customerFiltered
        var columns = [Column(title: t("col.code"), width: 70), Column(title: t("col.product"), width: 240),
                       Column(title: t("col.name_zh"), width: 130), Column(title: t("col.spec"), width: 100),
                       Column(title: t("col.variant"), width: 90), Column(title: t("col.unit"), width: 60)]
        if stock { columns.append(Column(title: t("col.opening"), width: 90, numeric: true)) }
        columns += [Column(title: t("col.in"), width: 70, numeric: true), Column(title: t("col.out"), width: 70, numeric: true),
                    Column(title: t("col.adjust"), width: 90, numeric: true)]
        if stock { columns.append(Column(title: t("col.closing"), width: 90, numeric: true)) }
        columns += [Column(title: t("col.revenue"), width: 200, numeric: true), Column(title: t("col.stock_note"), width: 150)]
        for label in bucketLabels {
            columns += [Column(title: "\(t("col.in")) \(label)", width: 80, numeric: true),
                        Column(title: "\(t("col.out")) \(label)", width: 80, numeric: true)]
        }
        return columns
    }

    private var bucketLabels: [String] {
        let (start, end) = model.periodRange
        return Stats.buckets(start: start, end: end, by: model.statsSplit).map(\.label)
    }

    private var summaryTable: some View {
        let rows = model.summary
        let columns = summaryColumns
        let stock = !model.statsFilters.customerFiltered
        let labels = bucketLabels
        let cells: [[String]] = rows.map { r in
            var c = [r.code, r.nameVi, r.nameZh, r.spec, r.variant, r.unit]
            if stock { c.append(Format.quantity(r.opening)) }
            c += [Self.blankZero(r.qtyIn), Self.blankZero(r.qtyOut), Self.blankZero(r.adjust)]
            if stock { c.append(Format.quantity(r.closing)) }
            c += [Self.revenue(r), r.stockNote]
            for label in labels {
                c += [Self.blankZero(r.perBucket[label]?.qtyIn ?? 0), Self.blankZero(r.perBucket[label]?.qtyOut ?? 0)]
            }
            return c
        }
        let tones: [RowTone] = rows.map { ($0.closing ?? 0) < 0 ? .negative : .normal }
        // the columns are made with the table: a new set of columns makes a new table
        return DataTable(columns: columns, rows: cells, tones: tones,
                         onOpen: { model.openProduct(rows[$0].productId) },
                         stretch: nil)
            .id(columns.map(\.title).joined(separator: "|"))
    }

    private var topTable: some View {
        let rows = Stats.topOut(model.summary)
        return DataTable(
            columns: [Column(title: t("col.rank"), width: 50, numeric: true), Column(title: t("col.product"), width: 240),
                      Column(title: t("col.name_zh"), width: 130), Column(title: t("col.spec"), width: 100),
                      Column(title: t("col.variant"), width: 90), Column(title: t("col.out"), width: 80, numeric: true),
                      Column(title: t("col.unit"), width: 60), Column(title: t("col.revenue"), width: 200, numeric: true)],
            rows: rows.enumerated().map { i, r in
                [String(i + 1), r.nameVi, r.nameZh, r.spec, r.variant, Format.quantity(r.qtyOut), r.unit, Self.revenue(r)]
            },
            onOpen: { model.openProduct(rows[$0].productId) })
    }
}

/// Kỳ: [Ngày | Tháng | Quý | Năm | Khoảng tự chọn] and the boxes of that period, «Chia theo» on the right.
struct StatsPeriodRow: View {
    @ObservedObject var model: AppModel

    static let splits = ["none", "day", "month"]

    var body: some View {
        HStack(spacing: 8) {
            Text(t("stats.period"))
            Picker("", selection: $model.periodKind) {
                ForEach(AppModel.PeriodKind.allCases) { k in Text(k.label).tag(k) }
            }
            .labelsHidden()
            .frame(width: 170 * UI.scale)
            inputs
            Spacer()
            Text(t("stats.split"))
            Picker("", selection: $model.statsSplit) {
                ForEach(Self.splits, id: \.self) { s in Text(t("split.\(s)")).tag(s) }
            }
            .labelsHidden()
            .frame(width: 150 * UI.scale)
        }
    }

    @ViewBuilder private var inputs: some View {
        switch model.periodKind {
        case .day:
            DateBox(iso: $model.statsDay)
        case .month:
            Picker("", selection: $model.month) {
                ForEach(1...12, id: \.self) { n in Text(t("stats.month_n", ["n": String(n)])).tag(n) }
            }
            .labelsHidden()
            .frame(width: 130 * UI.scale)
            yearBox
        case .quarter:
            Picker("", selection: $model.quarter) {
                ForEach(1...4, id: \.self) { n in Text(t("stats.quarter_n", ["n": String(n)])).tag(n) }
            }
            .labelsHidden()
            .frame(width: 110 * UI.scale)
            yearBox
        case .year:
            yearBox
        case .range:
            Text(t("filter.from"))
            DateBox(iso: $model.rangeFrom)
            Text(t("filter.to"))
            DateBox(iso: $model.rangeTo)
        }
    }

    /// the year as a number with ▲▼ (QSpinBox)
    private var yearBox: some View {
        Stepper(value: $model.year, in: 2000...2100) {
            Text(String(model.year)).monospacedDigit()
        }
    }
}

// ---- Kiểm kê (ui/count_page.CountPage)

/// The three places side by side (customer, 04/12/2026: no «Đếm ở» picker, scrolled through with the mouse): for
/// Kho tổng, Hà Nội and Bắc Ninh an 'in the app', a yellow 'counted' and a difference column. A cell left empty is
/// not counted, so each office still counts only its own goods (count_page.py).
struct CountPage: View {
    @ObservedObject var model: AppModel
    @State private var date = Dates.today
    @State private var note = ""
    /// typed counts, by product and place
    @State private var counted: [Ledger.PlaceKey: String] = [:]
    /// the search box: only hides rows, the numbers typed in the others stay and are saved too
    @State private var search = ""
    /// the columns pinned here, kept on this Mac (count_page: pinned_count)
    @AppStorage("countPins") private var pins = ""

    /// The two names, Quy cách, then for each place in app / counted / difference, then the stock note; no Mã, Đơn vị
    /// or Loại/màu columns: they show on hover over either name, with Nhóm hàng (count_page.py; Quy cách back as a
    /// column 08/12/2026, to tell apart products of the same name). Code order until a title is clicked.
    static let places = Ledger.locations
    static let firstPlaceCol = 3
    static func appCol(_ i: Int) -> Int { firstPlaceCol + 3 * i }
    static let noteCol = firstPlaceCol + 3 * places.count
    static let pinAt = ["name": 0, "zh": 1]

    /// hover text of the two names (count_page._details)
    static func details(_ p: Product) -> String {
        [("col.code", p.code), ("col.unit", p.unit), ("col.variant", p.variant), ("col.category", p.category)]
            .filter { !$0.1.isEmpty }.map { "\(t($0.0)): \($0.1)" }.joined(separator: "\n")
    }

    /// (short title, full text on hover) of every column (count_page._headers)
    static func columns() -> [Column] {
        var cols = [Column(title: t("col.product"), width: 200, cap: 260, headerTip: t("col.product")),
                    Column(title: t("col.name_zh"), width: 130, cap: 180, headerTip: t("col.name_zh")),
                    Column(title: t("col.spec"), width: 100, headerTip: t("col.spec"))]
        for loc in places {
            let place = UI.locationName(loc), short = t("count.short_\(Ledger.locationCodes[loc] ?? "main")")
            cols += [Column(title: "\(short) \(t("count.h_app"))", width: 72, numeric: true,
                            headerTip: t("count.in_app_at", ["place": place]).replacingOccurrences(of: "\n", with: " ")),
                     Column(title: "\(short) \(t("count.h_counted"))", width: 72, numeric: true, editable: true,
                            headerTip: t("count.counted_at", ["place": place]).replacingOccurrences(of: "\n", with: " ")),
                     Column(title: "\(short) \(t("count.h_diff"))", width: 72, numeric: true,
                            headerTip: t("count.diff_at", ["place": place]))]
        }
        return cols + [Column(title: t("count.h_note"), width: 180, editable: true, tip: t("note.edit_tip"),
                              headerTip: t("col.stock_note"))]
    }

    var body: some View {
        _ = model.version
        // code order (count_page.code_key): SP9 before SP10
        let all = (model.read { try Catalog.products($0) } ?? [])
            .sorted { $0.code.localizedStandardCompare($1.code) == .orderedAscending }
        let products = all.filter { search.isEmpty || TextRules.matchesWords(search, "\($0.code) \($0.nameVi) \($0.nameZh) \($0.spec) \($0.variant)") }
        let levels = model.read { try Ledger.levelsByPlace($0, asOf: date) } ?? [:]
        var red: Set<[Int]> = []
        var tips: [[Int]: String] = [:]
        let rows: [[String]] = products.enumerated().map { i, p in
            var row = [p.nameVi, p.nameZh, p.spec]
            for (k, loc) in Self.places.enumerated() {
                let key = Ledger.PlaceKey(p.id, loc)
                let had = levels[key] ?? 0
                let typed = counted[key] ?? ""
                var diffText = ""
                if let v = parseNumber(typed) {
                    let diff = v - had
                    if abs(diff) > 1e-9 { red.insert([i, Self.appCol(k) + 2]) }
                    diffText = (diff > 0 ? "+" : "") + Format.quantity(diff)
                }
                row += [Format.quantity(had), typed, diffText]
            }
            let tip = Self.details(p)
            if !tip.isEmpty { tips[[i, 0]] = tip; tips[[i, 1]] = tip }
            return row + [p.stockNote]
        }
        let typedCount = Set(counted.filter { parseNumber($0.value) != nil }.keys.map(\.productId)).count
        return VStack(alignment: .leading, spacing: 6) {
            PageHeader(title: t("nav.count"), hint: t("count.hint_4"))
                .onAppear { model.rescan(quiet: true) }  // notes dated before the count must be in first
            HStack {
                Text(t("count.date"))
                DateBox(iso: $date)
                Text(t("col.note"))
                TextField("", text: $note).textFieldStyle(.roundedBorder)
                Button(t("transfer.button")) { UI.later { _ = Forms.transfer(model) } }.help(t("transfer.tip"))
                Button(t("trial.button")) { UI.later { _ = Forms.trial(model) } }.help(t("trial.tip"))
            }
            HStack {
                // the search first on its own row, so the note box keeps its room (count_page.py)
                TextField(t("count.search"), text: $search)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 260)
                Spacer().frame(width: 16)
                Button(t("count.transfers_btn")) { Screens.history("transfer", model) }
                Button(t("count.trials_btn")) { Screens.history("trial", model) }
                Button(t("count.counts_btn")) { Screens.history("stock_count", model) }
                Spacer()
            }
            PinTicks(pins: $pins, only: ["name", "zh"])
            DataTable(
                columns: Self.columns(),
                rows: rows,
                onEdit: { row, col, text in
                    guard row < products.count else { return }
                    let p = products[row]
                    if col == Self.noteCol {
                        model.write("stock_note") { try Catalog.saveStockNote($0, productId: p.id, text: text) }
                        return
                    }
                    let at = col - Self.firstPlaceCol
                    guard at >= 0, at % 3 == 1, at / 3 < Self.places.count else { return }
                    let key = Ledger.PlaceKey(p.id, Self.places[at / 3])
                    let clean = text.trimmingCharacters(in: .whitespaces)
                    counted[key] = clean.isEmpty || parseNumber(clean) != nil ? clean : ""
                },
                redCells: red,
                cellTips: tips,
                // count_page.py: columns as wide as their contents, Mặt hàng takes the room left, the table scrolls
                // sideways (no squeezed columns there, unlike Dùng thử)
                fitWidth: false,
                // a click on a title sorts by it (customer, 08/12/2026); a count typed redraws only its row, which
                // stays where it is (DataTable: no sort again while typing)
                sortable: true,
                stretch: 0,  // Mặt hàng takes the room left
                pinned: PinTicks.columns(pins, at: Self.pinAt))
            HStack {
                Text(t("count.summary", ["counted": String(typedCount), "total": String(all.count)]))
                Spacer()
                Button(t("count.save")) { UI.afterTyping { save() } }
            }
        }
    }

    /// every product and place typed (also rows the search hides); an empty cell is not counted
    private func save() {
        var lines: [Ledger.Counted] = []
        for (key, text) in counted.sorted(by: { $0.key < $1.key }) {
            if let v = parseNumber(text) { lines.append(.init(key.productId, key.locationId, v)) }
        }
        if lines.isEmpty { return UI.error(t("count.nothing")) }
        let perPlace = Self.places.compactMap { loc -> String? in
            let n = lines.filter { $0.locationId == loc }.count
            return n == 0 ? nil : t("count.confirm_line", ["place": UI.locationName(loc), "count": String(n)])
        }
        guard UI.ask(t("count.confirm_places", ["date": dmy(date), "lines": perPlace.joined(separator: "\n")])) else { return }
        let day = date, text = note.trimmingCharacters(in: .whitespaces)
        if model.write("stock_count", { try Ledger.stockCount($0, date: day, counted: lines, note: text) }) != nil {
            counted = [:]
            note = ""
            UI.info(t("count.saved"))
        }
    }
}
