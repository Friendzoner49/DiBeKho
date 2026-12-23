import AppKit
import DiBeKhoCore
import GRDB
import SwiftUI

/// '＋ Nhập hàng về…' and 'Sửa phiếu hàng về…' (ui/receipt_form.py): where the goods come from, the date, the lines
/// (3 products suggested, ＋ Thêm dòng, a product not in the catalog yet on its row). Nothing is written until
/// 'Lưu phiếu hàng về'. A new receipt closed half typed is kept for the next time.
/// online (23/12/2026): goods sent back from an online order: the marketplace instead of the customer, always into Kho sàn.
@MainActor
enum ReceiptForm {
    /// saved: called once the receipt is recorded (never when the window is cancelled)
    /// prefill: a whole-order return the app filled in (the user's kept draft stays as it is)
    static func open(_ model: AppModel, docId: Int64? = nil, online: Bool = false, prefill: Receipts.Input? = nil,
                     saved: (() -> Void)? = nil) {
        guard model.writable else { return UI.error(Texts.notOpen) }
        var draft: Receipts.Input? = prefill
        var dropped = 0
        let old = docId.flatMap { id in model.read { try Receipts.load($0, docId: id) } ?? nil }
        let online = old.map { $0.source == Receipts.onlineReturn } ?? online
        if docId == nil, prefill == nil, var kept = online ? model.onlineReturnDraft : model.receiptDraft {
            if online { model.onlineReturnDraft = nil } else { model.receiptDraft = nil }
            if UI.ask(t("receipt_form.resume_draft", ["lines": String(kept.filled.count)])) {
                let ids = Set((model.read { try Catalog.products($0, includeInactive: true) } ?? []).map(\.id))
                let before = kept.lines.count
                kept.lines = kept.lines.filter { $0.productId == nil || ids.contains($0.productId!) || $0.new != nil }
                dropped = before - kept.lines.count
                draft = kept
            }
        }
        if dropped > 0 { UI.info(t("receipt_form.draft_dropped", ["count": String(dropped)])) }
        let new = docId == nil
        let title = online ? t(new ? "online.return_title" : "online.return_edit_title")
            : t(new ? "receipt_form.title" : "receipt_form.title_edit")
        // on the next run-loop turn, as the issue form: a modal session opened from inside a button action
        // left Huỷ bỏ / ✕ dead
        UI.later {
            let done = Windows.show(title, width: 1150, height: 760, modal: true) { _ in
                ReceiptFormView(model: model, docId: docId, draft: draft, title: title, online: online, prefilled: prefill != nil)
            }
            if done { saved?() }
        }
    }
}

struct ReceiptRow: Identifiable {
    let id = UUID()
    var productId: Int64?
    var new: NewProduct?
    /// put there by the app; replaced when the supplier/customer changes
    var suggested = false
    var qty = ""
    var price = ""
    /// the user typed the price: the app no longer fills it in
    var priceTyped = false
    /// the owner, goods that are not a return: the import price per unit as typed; blank = not known
    var cost = ""
    var note = ""

    var qtyValue: Double { max(0, pythonRound2(parseNumber(qty) ?? 0)) }
    var priceValue: Double? {
        guard let v = parseNumber(price), v > 0 else { return nil }
        return pythonRound2(v)
    }
    var costValue: Double? {
        guard let v = parseNumber(cost), v > 0 else { return nil }
        return pythonRound2(v)
    }
    func touched() -> Bool { qtyValue > 0 || !note.trimmingCharacters(in: .whitespaces).isEmpty || !suggested }
}

struct ReceiptFormView: View {
    @ObservedObject var model: AppModel
    let docId: Int64?
    let draft: Receipts.Input?
    let title: String
    let online: Bool
    let prefilled: Bool
    @EnvironmentObject var box: WindowBox

    @State private var source = Receipts.supplier
    @State private var date = Dates.today
    @State private var location = Ledger.main
    @State private var supplier = ""
    @State private var supplierNames: [String] = []
    @State private var recent: [String] = []
    @State private var customerText = ""
    @State private var customerId: Int64?
    @State private var customers: [(Int64, String)] = []
    @State private var order = ""
    @State private var orders: [String] = []
    @State private var note = ""
    @State private var rows: [ReceiptRow] = []
    @State private var currency = CostPrefs.typed
    @State private var products: [Int64: Product] = [:]
    @State private var loading = true
    @State private var saved = false
    /// the saved receipt an edit is compared with
    @State private var old: Receipts.Input?
    /// the boxes of a row: 0 the quantity, 1 the import price
    @FocusState private var focus: FormCell?

    private var isReturn: Bool { online || source == Receipts.customerReturn }
    /// the import prices are typed here: the owner's receipt, not a customer's return
    private var costed: Bool { CostPrefs.shown && !isReturn }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.system(size: UI.baseSize + 5, weight: .bold))
            if online { Hint(t("online.return_form_hint")) } else { sourceChoice }
            Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 6) {
                GridRow {
                    Text(t("receipt_form.date") + ":")
                    DateBox(iso: Binding(get: { date }, set: { date = $0; contextChanged() }))
                }
                if !online {  // always Kho sàn
                    GridRow {
                        Text(t("loc.put_in") + ":")
                        LocationPicker(selection: $location, wide: true)
                    }
                }
                if !isReturn {
                    GridRow {
                        Text(t("receipt_form.supplier") + ":")
                        ComboField(text: Binding(get: { supplier }, set: { supplier = $0; contextChanged() }),
                                   placeholder: t("receipt_form.supplier_placeholder"), items: supplierNames)
                    }
                    if source == Receipts.other && !recent.isEmpty {
                        GridRow {
                            Text("")
                            HStack {
                                Text(t("receipt_form.recent_suppliers"))
                                ForEach(recent, id: \.self) { name in
                                    // not Button(name): its click would put the name in the log (UI.swift)
                                    Button(action: { supplier = name; contextChanged() }, label: { Text(name) })
                                }
                            }
                        }
                    }
                } else {
                    GridRow {
                        Text(whoLabel + ":")
                        ComboField(text: Binding(get: { customerText }, set: { typedCustomer($0) }),
                                   placeholder: whoPlaceholder, items: customers.map(\.1))
                    }
                    GridRow {
                        Text(orderLabel + ":")
                        ComboField(text: Binding(get: { order }, set: { order = $0; contextChanged() }),
                                   placeholder: t("receipt_form.order_placeholder"), items: orders)
                    }
                }
                if costed {
                    GridRow {
                        Text(t("receipt_form.cost_currency") + ":")
                        HStack(spacing: 8) {
                            CurrencyButtons(selected: currency) { currency = $0 }
                            Text(CostPrefs.name(currency))
                        }
                    }
                }
                GridRow {
                    Text(t("col.note") + ":")
                    TextField("", text: $note).textFieldStyle(.roundedBorder)
                }
            }
            Text(t("receipt_form.step_lines"))
            Hint(t("receipt_form.lines_hint"))
            lines
            if isReturn { Hint(priceHint) }
            if costed { Hint(t("receipt_form.cost_hint")) }
            HStack {
                Button(t("receipt_form.add_row")) { rows.append(ReceiptRow()) }
                Spacer()
                let filled = data().filled
                Text(t("receipt_form.summary", ["lines": String(filled.count),
                                                "qty": Format.quantity(filled.reduce(0) { $0 + $1.qty })]))
            }
            HStack {
                Spacer()
                Button(t("btn.cancel")) { if mayClose() { box.close() } }
                Button(t("receipt_form.save")) { save() }.bold()
            }
        }
        .onAppear(perform: load)
    }

    private var whoLabel: String { t(online ? "online.platform" : "receipt_form.customer") }
    private var orderLabel: String { t(online ? "online.ref" : "receipt_form.order") }
    private var whoPlaceholder: String { t(online ? "online.platform_placeholder" : "receipt_form.customer_placeholder") }
    private var priceHint: String { t(online ? "online.return_price_hint" : "receipt_form.return_price_hint") }

    /// Hàng từ đâu về: the three sources of Hàng về
    @ViewBuilder private var sourceChoice: some View {
        Text(t("receipt_form.step_source"))
        HStack(spacing: 18) {
            ForEach([Receipts.supplier, Receipts.customerReturn, Receipts.other], id: \.self) { s in
                Button { setSource(s) } label: {
                    HStack(spacing: 6) {
                        Image(systemName: source == s ? "largecircle.fill.circle" : "circle")
                        Text(t("receipt_form.source_\(s)")).font(.system(size: UI.baseSize + 2, weight: .bold))
                    }
                }
                .buttonStyle(.plain)
            }
            Spacer()
        }
        Hint(t("receipt_form.fix_stock_hint"))
    }

    // ---- the lines

    // ui/receipt_form.py column widths (px); the product takes the room left
    private enum W {
        static let spec: CGFloat = 120, unit: CGFloat = 80, qty: CGFloat = 130, price: CGFloat = 150
        static let note: CGFloat = 200, remove: CGFloat = 50
        static var all: CGFloat { FormTable.numberWidth + 200 * UI.scale + spec + unit + qty + price + note + remove + 8 }
        // a receipt has the refund price (a return) or the import price (the owner), never both
    }

    private var lines: some View {
        FormTableBox(minWidth: W.all) {
            FormGrid {
                GridRow {
                    Text("").formCell(FormTable.numberWidth, header: true)
                    Text(t("col.product")).formHeader(nil)
                    Text(t("col.spec")).formHeader(W.spec)
                    Text(t("col.unit")).formHeader(W.unit)
                    Text(t("col.qty")).formHeader(W.qty)
                    if isReturn { Text(t("receipt_form.return_price")).formHeader(W.price) }
                    if costed { Text(t("col.cost")).formHeader(W.price) }
                    Text(t("col.note")).formHeader(W.note)
                    Text("").formHeader(W.remove)
                }
                ForEach($rows) { $row in
                    GridRow {
                        FormRowNumber(number: (index(row.id) ?? -1) + 1)
                        PopMenuButton(items: {
                            var items = [PopMenu.Item(t("receipt_form.pick_existing")) { pick(row.id) },
                                         PopMenu.Item(t("receipt_form.pick_new")) { newProduct(row.id, draft: nil) }]
                            if row.new != nil { items.append(PopMenu.Item(t("receipt_form.edit_new")) { newProduct(row.id, draft: row.new) }) }
                            if row.productId != nil || row.new != nil {
                                items.append(PopMenu.Item(t("receipt_form.clear_row")) { setProduct(row.id, nil, nil, suggested: false) })
                            }
                            return items
                        }, logs: true) {
                            Text(label(row).isEmpty ? t("receipt_form.pick") : label(row))
                                .foregroundColor(label(row).isEmpty ? UI.hint : .primary)
                                .lineLimit(1)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .help(label(row))
                        .formCell(nil, padded: false)
                        Text(spec(row)).lineLimit(1).formCell(W.spec)
                        Text(unit(row)).lineLimit(1).formCell(W.unit)
                        StepField(text: $row.qty, focus: $focus, cell: FormCell(row: row.id, box: 0),
                                  onEnter: { nextRow(row.id, 0) }).formCell(W.qty, padded: false)
                        if isReturn {
                            StepField(text: Binding(get: { row.price }, set: { row.price = $0; row.priceTyped = true }))
                                .formCell(W.price, padded: false)
                        }
                        if costed {
                            StepField(text: $row.cost, focus: $focus, cell: FormCell(row: row.id, box: 1),
                                      onEnter: { nextRow(row.id, 1) }).formCell(W.price, padded: false)
                        }
                        TextField("", text: $row.note).textFieldStyle(.roundedBorder).formCell(W.note, padded: false)
                        Button("✕") { remove(row.id) }.help(t("receipt_form.remove_row")).formCell(W.remove, .center, padded: false)
                    }
                }
            }
        }
    }

    private func label(_ row: ReceiptRow) -> String {
        if let new = row.new { return "★ " + new.label }
        if let id = row.productId, let p = products[id] { return p.longLabel }
        return ""
    }

    private func spec(_ row: ReceiptRow) -> String { row.new?.spec ?? row.productId.flatMap { products[$0]?.spec } ?? "" }
    private func unit(_ row: ReceiptRow) -> String { row.new?.unit ?? row.productId.flatMap { products[$0]?.unit } ?? "" }

    private func index(_ id: UUID) -> Int? { rows.firstIndex { $0.id == id } }

    /// Enter: the same box of the next row (_enter_in_quantity)
    private func nextRow(_ id: UUID, _ box: Int) {
        guard let i = index(id), i + 1 < rows.count else { return }
        focus = FormCell(row: rows[i + 1].id, box: box)
    }

    private func remove(_ id: UUID) {
        guard let i = index(id) else { return }
        if rows[i].qtyValue > 0 && !UI.ask(t("receipt_form.confirm_remove", ["product": label(rows[i])])) { return }
        rows.remove(at: i)
    }

    private func setProduct(_ id: UUID, _ productId: Int64?, _ new: NewProduct?, suggested: Bool? = nil) {
        guard let i = index(id) else { return }
        if rows[i].productId != productId || rows[i].new != new { rows[i].priceTyped = false }  // another product
        rows[i].productId = productId
        rows[i].new = new
        if let suggested { rows[i].suggested = suggested }
        fillPrice(i)
    }

    private func pick(_ id: UUID) {
        guard let chosen = Forms.pickProduct(model) else { return }
        if products[chosen] == nil, let p = model.read({ try Catalog.product($0, id: chosen) }) ?? nil { products[chosen] = p }
        if let other = rows.first(where: { $0.id != id && $0.productId == chosen }) {
            if other.qtyValue > 0 {
                // the same product on two rows cannot be saved: say so now, not after the whole receipt is typed
                let n = (index(other.id) ?? 0) + 1
                return UI.info(t("receipt_form.already_on_row", ["product": label(other), "row": String(n)]))
            }
            rows.removeAll { $0.id == other.id }  // an empty row with the same product gives way
        }
        setProduct(id, chosen, nil, suggested: false)
    }

    private func newProduct(_ id: UUID, draft: NewProduct?) {
        if let made = Forms.newProduct(model, draft: draft) { setProduct(id, nil, made, suggested: false) }
    }

    private func fillPrice(_ i: Int) {
        guard !rows[i].priceTyped, !loading else { return }
        var price: Double?
        if isReturn, let pid = rows[i].productId {
            let (cid, ref, day) = (online ? nil : customerId, order.trimmingCharacters(in: .whitespaces), date)
            let shop = marketName
            let market = online
            price = model.read {
                try Receipts.returnPrice($0, customerId: cid, productId: pid, refCode: ref, on: day, online: market, market: shop)
            } ?? nil
        }
        rows[i].price = price.map { typedNumber($0) } ?? ""
    }

    // ---- where from

    private func setSource(_ s: String) {
        guard s != source else { return }
        source = s
        if s != Receipts.customerReturn {
            supplierNames = model.read { try Receipts.supplierNames($0, source: s) } ?? []
            supplier = s == Receipts.supplier ? (supplierNames.first ?? "") : ""
        }
        contextChanged()
    }

    private func typedCustomer(_ text: String) {
        customerText = text
        // an id only while the text is exactly one of the listed customers
        customerId = online ? nil : customers.first { $0.1 == text }?.0
        orders = ordersOf(customerId)
        if !orders.contains(order) { order = "" }
        contextChanged()
    }

    /// Online: the marketplace's name (its orders may all be under companies, with no customer row of its own).
    private var marketName: String? {
        let name = TextRules.clean(customerText)
        return online && !name.isEmpty ? name : nil
    }

    private func ordersOf(_ customer: Int64?) -> [String] {
        if customer == nil && marketName == nil { return [] }
        let market = online
        let shop = marketName
        return model.read { try Receipts.customerOrders($0, customerId: customer, online: market, market: shop) } ?? []
    }

    private func contextChanged() {
        guard !loading else { return }
        for i in rows.indices { fillPrice(i) }  // another customer or order: other prices
        if docId == nil { suggest() }
    }

    /// Suggested products on the rows the user has not touched.
    private func suggest() {
        let (s, name, cid, ref) = (source, supplier, online ? nil : customerId, order.trimmingCharacters(in: .whitespaces))
        let shop = marketName
        var ids = model.read { try Receipts.suggestions($0, source: s, supplierName: name, customerId: cid, refCode: ref, market: shop) } ?? []
        let used = Set(rows.filter { $0.touched() }.compactMap(\.productId))
        ids = ids.filter { !used.contains($0) && products[$0] != nil }
        for i in rows.indices where !rows[i].touched() {
            let id = ids.isEmpty ? nil : ids.removeFirst()
            if rows[i].productId != id { rows[i].priceTyped = false }
            rows[i].productId = id
            rows[i].new = nil
            rows[i].suggested = true
            fillPrice(i)
        }
    }

    // ---- state

    private func data() -> Receipts.Input {
        Receipts.Input(date: date, source: source, supplierName: supplier.trimmingCharacters(in: .whitespaces),
                       customerName: customerText.components(separatedBy: " · ")[0].trimmingCharacters(in: .whitespaces),
                       customerId: online ? nil : customerId, refCode: order.trimmingCharacters(in: .whitespaces),
                       note: note.trimmingCharacters(in: .whitespaces),
                       lines: rows.map { r in
                           Receipts.LineInput(r.qtyValue, r.productId, new: r.new, note: r.note,
                                              unitPrice: isReturn ? r.priceValue : nil,
                                              unitCost: costed ? r.costValue : nil)
                       },
                       locationId: online ? Ledger.online : location, costCurrency: costed ? currency : nil)
    }

    private func dirty() -> Bool { rows.contains { $0.qtyValue > 0 } || docId != nil }

    private func shopCustomers() -> [(Int64, String)] {
        return (model.read { db in
            try Row.fetchAll(db, sql: "SELECT id, name, phone FROM customers ORDER BY name").map { r -> (Int64, String) in
                let name: String = r["name"] ?? "", phone: String = r["phone"] ?? ""
                return (r["id"], [name, phone].filter { !$0.isEmpty }.joined(separator: " · "))
            }
        }) ?? []
    }

    private func load() {
        guard loading else { return }
        products = Dictionary(uniqueKeysWithValues: (model.read { try Catalog.products($0, includeInactive: true) } ?? []).map { ($0.id, $0) })
        supplierNames = model.read { try Receipts.supplierNames($0) } ?? []
        recent = model.read { try Receipts.supplierNames($0, source: Receipts.other, limit: Receipts.recentCount) } ?? []
        if online {
            let names = model.read { try Issues.platforms($0) } ?? []
            customers = names.map { (0, $0) }  // the ids are not used: a marketplace goes by its name
        } else {
            customers = shopCustomers()
        }
        let loaded = docId.flatMap { id in model.read { try Receipts.load($0, docId: id) } ?? nil } ?? draft
        if docId != nil { old = loaded }
        if let d = loaded {
            source = d.source
            date = d.date
            location = d.locationId
            supplier = d.supplierName
            if let cid = d.customerId, let c = customers.first(where: { $0.0 == cid }) {
                customerText = c.1
                customerId = cid
            } else {
                customerText = d.customerName
            }
            orders = ordersOf(customerId)
            order = d.refCode
            note = d.note
            if let saved = d.costCurrency { currency = saved }
            rows = d.lines.map { ln in
                // a saved receipt or a kept draft: its prices are the user's
                ReceiptRow(productId: ln.productId, new: ln.new, qty: ln.qty > 0 ? typedNumber(ln.qty) : "",
                           price: ln.unitPrice.map { typedNumber($0) } ?? "", priceTyped: true,
                           cost: ln.unitCost.map { typedNumber($0) } ?? "",
                           note: ln.note)
            }
            loading = false
        } else {
            source = online ? Receipts.onlineReturn : Receipts.supplier
            supplierNames = model.read { try Receipts.supplierNames($0, source: Receipts.supplier) } ?? []
            supplier = supplierNames.first ?? ""
            rows = (0..<Receipts.suggested).map { _ in ReceiptRow(suggested: true) }
            loading = false
            suggest()
        }
        box.shouldClose = { mayClose() }
    }

    // ---- save / close

    private func save() {
        var d = data()
        let found = Receipts.problems(d)
        if !found.isEmpty {
            var texts: [String] = []
            for (key, values) in found {
                var v = values
                if let id = values["id"].flatMap({ Int64($0) }), let p = products[id] { v = ["product": p.longLabel] }
                let line = "• " + t(key, v)
                if !texts.contains(line) { texts.append(line) }
            }
            return UI.error(t("receipt_form.cannot_save") + "\n\n" + texts.joined(separator: "\n"))
        }
        if [Receipts.supplier, Receipts.other].contains(d.source) && Receipts.looksLikePlace(d.supplierName)
            && !UI.ask(t("receipt_form.supplier_is_place", ["name": d.supplierName])) { return }
        // a new product that may already be in the catalog (exact match, or a close one: receipts.same_as_existing)
        for i in rows.indices {
            guard let n = rows[i].new, rows[i].qtyValue > 0,
                  let same = model.read({
                      try Catalog.findPossibleDuplicates($0, nameVi: n.nameVi, nameZh: n.nameZh, spec: n.spec, variant: n.variant).first
                  }) ?? nil
            else { continue }
            if UI.ask(t("receipt_form.already_in_catalog", ["new": n.label, "code": same.code, "product": same.longLabel])) {
                products[same.id] = same
                rows[i].new = nil
                rows[i].productId = same.id
            }
        }
        d = data()
        if d.date > Dates.today && !UI.ask(t("receipt_form.future_date")) { return }
        var text = confirmText(d)
        if let old { text = Changes.question(changes(old, d), text) }
        guard UI.ask(text, title: t("receipt_form.confirm_title")) else { return }
        // the log goes to the developer's machine: without the import prices
        ActivityLog.write("receipt", confirmText(d, costsToo: false).components(separatedBy: "\n\n" + t("receipt_form.confirm_new"))[0])
        let (input, replaces, folder) = (d, docId, model.outputFolder)
        guard let doc = model.write(docId == nil ? "receipt" : "receipt_edit", {
            try Receipts.save($0, input, replaces: replaces, outputFolder: folder)
        }) else { return }
        saved = true
        if let typed = input.costCurrency { CostPrefs.typed = typed }  // offered again next time
        if docId == nil { keepDraft(nil) }
        let code = model.read { try String.fetchOne($0, sql: "SELECT code FROM documents WHERE id = ?", arguments: [doc]) } ?? nil
        // the receipt is recorded; the Excel file to keep or print comes after (a file of the same name open in Excel
        // is no reason to lose the receipt)
        do {
            guard let folders = model.folders, let queue = model.queue else { throw WriteError(Texts.notOpen) }
            let path = try queue.write { try Receipts.exportFile($0, folders, docId: doc) }
            model.changed()
            if UI.ask(t("receipt_form.saved", ["code": code ?? "", "path": path.path])) { UI.open(path) }
        } catch {
            UI.info(t("receipt_form.saved_no_file", ["code": code ?? "", "error": UI.message(error)]))
        }
        box.close(accepted: true)
    }

    /// What the edit changes on the receipt (receipt_form._changes); the import prices are never shown to staff.
    private func changes(_ before: Receipts.Input, _ after: Receipts.Input) -> [Changes.Change] {
        func head(_ d: Receipts.Input) -> [Changes.Field] {
            let back = Receipts.returns.contains(d.source)
            return [Changes.Field(t("receipt_form.date"), dmy(d.date)),
                    Changes.Field(t("loc.put_in"), UI.locationName(d.locationId)),
                    Changes.Field(t("receipt_form.source"), t("receipt_form.source_\(d.source)")),
                    Changes.Field(t("receipt_form.supplier"), back ? "" : TextRules.clean(d.supplierName)),
                    Changes.Field(whoLabel, back ? TextRules.clean(d.customerName) : ""),
                    Changes.Field(orderLabel, back ? TextRules.clean(d.refCode) : ""),
                    Changes.Field(t("col.note"), TextRules.clean(d.note))]
        }
        func items(_ d: Receipts.Input) -> [Changes.Item] {
            let back = Receipts.returns.contains(d.source)
            return d.filled.map { ln -> Changes.Item in
                let price: Double = back ? (ln.unitPrice ?? 0) : 0
                var cost = ""
                if CostPrefs.shown, let money = d.costCurrency, let value = ln.unitCost, value != 0 {
                    cost = FX.ownText(value, money)
                }
                let fields = [Changes.Field(t("col.qty"), Format.quantity(ln.qty)),
                              Changes.Field(t("receipt_form.return_price"), price == 0 ? "" : Format.dong(price)),
                              Changes.Field(t("col.cost"), cost),
                              Changes.Field(t("col.note"), TextRules.clean(ln.note))]
                if let n = ln.new { return Changes.Item("new " + n.key.joined(separator: "|"), "★ " + n.label, fields) }
                let id = ln.productId ?? 0
                return Changes.Item(String(id), products[id]?.longLabel ?? "", fields)
            }
        }
        return Changes.compare(head(before), head(after), items(before), items(after))
    }

    private func confirmText(_ d: Receipts.Input, costsToo: Bool = true) -> String {
        var who: String
        if !Receipts.returns.contains(d.source) {
            who = t("receipt_form.source_\(d.source)") + ": " + d.supplierName
        } else {
            who = t("receipt_form.source_\(d.source)") + ": " + d.customerName
            if !d.refCode.isEmpty { who += " · " + orderLabel + " " + d.refCode }
        }
        who += "\n" + t("loc.put_in") + ": " + UI.locationName(d.locationId)
        let lines = d.filled.map { ln -> String in
            let name = ln.new.map { "★ " + $0.label } ?? products[ln.productId!]?.longLabel ?? ""
            let unit = ln.new?.unit ?? products[ln.productId!]?.unit ?? ""
            var line = "• \(name): \(Format.quantity(ln.qty)) \(unit)".trimmingCharacters(in: .whitespaces)
            if Receipts.returns.contains(d.source), let price = ln.unitPrice, price != 0 {
                line += " × \(Format.dong(price)) = \(Format.dong(Receipts.lineAmount(ln.qty, price) ?? 0))"
            }
            // the sign shows a wrong currency before it is saved
            if costsToo, let money = d.costCurrency, let cost = ln.unitCost {
                line += " × \(FX.ownText(cost, money)) = \(FX.ownText(Costs.amount(ln.qty, cost) ?? 0, money))"
            }
            return line
        }
        let skipped = rows.filter { ($0.productId != nil || $0.new != nil) && $0.qtyValue <= 0 }.count
        var text = t("receipt_form.confirm", ["date": dmy(d.date), "who": who, "lines": lines.joined(separator: "\n"),
                                              "total": Format.quantity(d.filled.reduce(0) { $0 + $1.qty })])
        if d.filled.contains(where: { $0.new != nil }) { text += "\n\n" + t("receipt_form.confirm_new") }
        if skipped > 0 { text += "\n\n" + t("receipt_form.confirm_skipped", ["count": String(skipped)]) }
        if docId != nil { text += "\n\n" + t("receipt_form.confirm_edit") }
        return text
    }

    /// Goods in and online returns never offer each other's unfinished receipt.
    private func keepDraft(_ d: Receipts.Input?) {
        if prefilled { return }
        if online { model.onlineReturnDraft = d } else { model.receiptDraft = d }
    }

    /// Closing without saving: a new receipt is kept (the user often closes it to fix a product first).
    private func mayClose() -> Bool {
        if prefilled { return true }  // nothing typed to lose
        if !saved && docId == nil && dirty() {
            keepDraft(data())
            UI.info(t(online ? "online.return_draft_kept" : "receipt_form.draft_kept"))
            return true
        }
        if !saved && dirty() && !UI.ask(t("receipt_form.confirm_close")) { return false }
        return true
    }
}

/// An editable combo box (QComboBox.setEditable): type freely or pick one of the listed texts.
/// It is the Mac's own NSComboBox: a SwiftUI text box with a Menu beside it never handed a pick from the menu to the
/// form (user, 21/11/2026: picking an old customer filled nothing; seen again on CI with real clicks).
struct ComboField: View {
    @Binding var text: String
    let placeholder: String
    let items: [String]
    /// while a name is typed, the list keeps only what fits and opens itself (Phiếu xuất kho's customer box;
    /// user's request 24/11/2026)
    var suggests: Bool = false

    var body: some View {
        NativeCombo(text: $text, placeholder: placeholder, items: items, suggests: suggests)
            .frame(minWidth: 300 * UI.scale, maxWidth: .infinity)
    }
}

private struct NativeCombo: NSViewRepresentable {
    @Binding var text: String
    let placeholder: String
    let items: [String]
    var suggests: Bool = false

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSComboBox {
        let box = NSComboBox()
        box.usesDataSource = false
        box.isEditable = true
        box.completes = false  // a typed old name is matched whole by the form, not completed under the user's hands
        box.numberOfVisibleItems = 20
        box.font = NSFont.systemFont(ofSize: UI.baseSize)
        box.delegate = context.coordinator
        return box
    }

    func updateNSView(_ box: NSComboBox, context: Context) {
        let coordinator = context.coordinator
        coordinator.parent = self
        if coordinator.all != items {  // the customers themselves changed: the whole list again
            coordinator.all = items
            coordinator.show(items, in: box)
        }
        if box.stringValue != text { box.stringValue = text }
        box.placeholderString = placeholder
    }

    final class Coordinator: NSObject, NSComboBoxDelegate {
        var parent: NativeCombo
        /// every name of the box, before the letters typed narrow it down
        var all: [String] = []
        private var shown: [String] = []
        /// true while the list is being narrowed: a highlight AppKit makes then is its own, not the user's
        private var filling = false
        /// the name highlighted during that narrowing: ↓ and Return make it the user's choice after all
        private var highlightedWhileFilling: String?
        /// which name the arrow keys are on
        private var keyIndex: Int?

        init(_ parent: NativeCombo) { self.parent = parent }

        /// typed
        func controlTextDidChange(_ note: Notification) {
            guard let box = note.object as? NSComboBox else { return }
            log("typed", box)
            if parent.text != box.stringValue { parent.text = box.stringValue }
            keyIndex = nil  // typing starts the keyboard walk again
            if parent.suggests { suggest(box) }
        }

        /// seen in CI's log and in the app's own window log: which way a name reached the form
        private func log(_ what: String, _ box: NSComboBox) {
            guard parent.suggests else { return }
            FileHandle.standardError.write(Data(
                "combo: \(what), box: \(box.stringValue), form: \(parent.text), selected: \(box.indexOfSelectedItem)\n".utf8))
        }

        /// The names that fit what is being typed, shown under the box (Issues.suggestCustomers, the Python rule).
        /// Nothing typed yet, nothing fitting, or the one name already typed in full: the list stays shut.
        private func suggest(_ box: NSComboBox) {
            // Telex: while a letter is being composed (dấu chưa đặt xong) nothing is touched, or «khach» never
            // becomes «khách»
            if let editor = box.currentEditor() as? NSTextView, editor.hasMarkedText() { return }
            let typed = box.stringValue
            let hits = Issues.suggestCustomers(all, typed).map { all[$0] }
            filling = true
            show(hits, in: box)
            openList(box, hits.count > 0 && !TextRules.clean(typed).isEmpty && hits != [typed])
            filling = false
        }

        func show(_ list: [String], in box: NSComboBox) {
            guard shown != list else { return }
            shown = list
            box.removeAllItems()
            box.addItems(withObjectValues: list)
        }

        /// opens the narrowed list under the box and watches what the user picks in it
        private func openList(_ box: NSComboBox, _ open: Bool) {
            // an open list must stay open: the cell's action is a toggle, so asking again on the next letter
            // would shut it
            guard open, !box.isAccessibilityExpanded() else { return }
            toggleList(box)
            watchList(box)
        }

        /// A list opened this way is not the box's own: picking a name in it changes the box's text without a word
        /// to the delegate (CI 23/11/2026). So while it is open the text is watched, and what it ends up holding
        /// is what the user picked.
        private func watchList(_ box: NSComboBox) {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak box] in
                guard let box else { return }
                if box.stringValue != self.parent.text {
                    self.log("list", box)
                    self.parent.text = box.stringValue
                }
                if box.isAccessibilityExpanded() { self.watchList(box) }
            }
        }

        /// closes the list once a name has been picked with the keyboard (the same toggle)
        func closeList(_ box: NSComboBox) {
            guard box.isAccessibilityExpanded() else { return }
            toggleList(box)
        }

        /// AppKit has no public way to open or close a combo box's list; this is the cell's own action, asked for
        /// by name and only when it answers to it. Without it the names are still there: the ▾ shows the list.
        private func toggleList(_ box: NSComboBox) {
            guard let cell = box.cell else { return }
            let popUp = NSSelectorFromString("popUp:")
            if cell.responds(to: popUp) { _ = cell.perform(popUp, with: nil) }
        }

        /// picked from the list (the box's own text is not updated yet when this arrives)
        func comboBoxSelectionDidChange(_ note: Notification) {
            guard let box = note.object as? NSComboBox, box.indexOfSelectedItem >= 0,
                  let item = box.itemObjectValue(at: box.indexOfSelectedItem) as? String else { return }
            // the highlight AppKit itself makes while the list is being filled is not a choice: writing it into
            // the box would type over the user (Phiếu xuất kho, «Khách» and one more letter). It is kept, though:
            // ↓ then Return picks that very item, and then only the box's text says so.
            if filling {
                highlightedWhileFilling = item
                return
            }
            log("picked", box)
            box.stringValue = item
            if parent.text != item { parent.text = item }
        }

        /// ↓ ↑ and Return on the list of names. A list opened by the app itself does not take the keyboard
        /// (CI 23/11/2026: ↓ and Return sent nothing at all), so the keys are answered here.
        func control(_ control: NSControl, textView: NSTextView, doCommandBy command: Selector) -> Bool {
            guard parent.suggests, let box = control as? NSComboBox, box.numberOfItems > 0 else { return false }
            switch command {
            case #selector(NSResponder.moveDown(_:)), #selector(NSResponder.moveUp(_:)):
                let step = command == #selector(NSResponder.moveDown(_:)) ? 1 : -1
                let next = min(max((keyIndex ?? -1) + step, 0), box.numberOfItems - 1)
                keyIndex = next
                box.selectItem(at: next)  // the row lights up, and the box shows that name
                if let item = box.itemObjectValue(at: next) as? String {
                    box.stringValue = item
                    if parent.text != item { parent.text = item }
                }
                log("key", box)
                return true
            case #selector(NSResponder.insertNewline(_:)):
                guard let i = keyIndex, let item = box.itemObjectValue(at: i) as? String else { return false }
                keyIndex = nil
                box.stringValue = item
                if parent.text != item { parent.text = item }
                closeList(box)  // the name is picked: the list has nothing more to show
                box.window?.makeFirstResponder(nil)  // ends the editing, which shuts that list for good
                log("return", box)
                return true
            default:
                keyIndex = nil
                return false
            }
        }

        func controlTextDidEndEditing(_ note: Notification) {
            guard let box = note.object as? NSComboBox else { return }
            log("done", box)
            // ↓ and Return on the list of names: the box holds the name picked, and this is where the form hears
            // of it (the choice itself landed while the list was being narrowed)
            if parent.suggests, let picked = highlightedWhileFilling, box.stringValue == picked {
                highlightedWhileFilling = nil
                if parent.text != picked { parent.text = picked }
                return
            }
            highlightedWhileFilling = nil
            guard parent.text != box.stringValue else { return }
            parent.text = box.stringValue
        }
    }
}
