import DiBeKhoCore
import GRDB
import SwiftUI

struct TransferRow: Identifiable {
    let id = UUID()
    var productId: Int64?
    var qty = ""
    /// the quantity of the transfer being edited and how it was put in the box: kept as it is until retyped
    var saved: (value: Double, text: String)?

    var value: Double {
        if let saved, qty == saved.text { return saved.value }
        return max(0, pythonRound2(parseNumber(qty) ?? 0))
    }
}

/// Chuyển hàng (count_page.TransferDialog): a line per product, picked with the search window as on Phiếu xuất kho
/// (customer's request 30/11/2026). docId: edit that transfer (the old one is marked replaced).
struct TransferForm: View {
    @ObservedObject var model: AppModel
    let docId: Int64?
    @EnvironmentObject var box: WindowBox

    @State private var date = Dates.today
    @State private var from = Ledger.main
    @State private var to = Ledger.office
    @State private var note = ""
    @State private var rows: [TransferRow] = []
    @State private var products: [Int64: Product] = [:]
    @State private var levels: [Ledger.PlaceKey: Double] = [:]
    @State private var loaded = false
    /// the transfer being edited, as it was: what the edit is compared with
    @State private var old: (head: [Changes.Field], items: [Changes.Item])?
    @FocusState private var focus: FormCell?

    static let startRows = 3

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Hint(t("transfer.hint_4"))
            Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 6) {
                GridRow {
                    Text(t("transfer.date") + ":")
                    DateBox(iso: $date)
                }
                GridRow {
                    Text(t("transfer.from") + ":")
                    LocationPicker(selection: Binding(get: { from }, set: { value in
                        from = value
                        if to == value { to = Ledger.locations.first { $0 != value }! }
                    }), wide: true)
                }
                GridRow {
                    Text(t("transfer.to") + ":")
                    LocationPicker(selection: Binding(get: { to }, set: { value in
                        to = value
                        if from == value { from = Ledger.locations.first { $0 != value }! }
                    }), wide: true)
                }
                GridRow {
                    Text(t("col.note") + ":")
                    TextField("", text: $note).textFieldStyle(.roundedBorder)
                }
            }
            FormTableBox(minWidth: W.all) { grid }
            Button(t("receipt_form.add_row")) { rows.append(TransferRow()) }
            HStack {
                Spacer()
                Button(t("transfer.save")) { UI.afterTyping { save() } }
                Button(t("btn.cancel")) { box.close() }
            }
        }
        .onAppear(perform: load)
    }

    // count_page.py column widths (px); the product takes the room left
    private enum W {
        static let spec: CGFloat = 130, unit: CGFloat = 80, have: CGFloat = 150, qty: CGFloat = 130, remove: CGFloat = 44
        static var all: CGFloat { FormTable.numberWidth + 200 * UI.scale + spec + unit + have + qty + remove + 6 }
    }

    private var grid: some View {
        FormGrid {
            GridRow {
                Text("").formCell(FormTable.numberWidth, header: true)
                Text(t("col.product")).formHeader(nil)
                Text(t("col.spec")).formHeader(W.spec)
                Text(t("col.unit")).formHeader(W.unit)
                Text(t("transfer.available")).formHeader(W.have)
                Text(t("transfer.qty")).formHeader(W.qty)
                Text("").formHeader(W.remove)
            }
            ForEach($rows) { $row in
                GridRow {
                    FormRowNumber(number: (rows.firstIndex(where: { $0.id == row.id }) ?? -1) + 1)
                    // later: a dialog opened from inside a button's own handling comes up dead (UI.later)
                    Button(action: { let id = row.id; UI.later { pick(id) } }) {
                        Text(label(row).isEmpty ? t("receipt_form.pick") : label(row))
                            .foregroundColor(label(row).isEmpty ? UI.hint : .primary)
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .help(label(row))
                    .formCell(nil, padded: false)
                    Text(product(row)?.spec ?? "").lineLimit(1).formCell(W.spec, grey: true)
                    Text(product(row)?.unit ?? "").lineLimit(1).formCell(W.unit, grey: true)
                    Text(have(row).map { Format.quantity($0) } ?? "")
                        .foregroundColor(over(row) ? Color.red : .primary)
                        .formCell(W.have, .trailing, grey: true)
                    StepField(text: $row.qty, focus: $focus, cell: FormCell(row: row.id, box: 0), onEnter: { nextRow(row.id) })
                        .padding(4)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(Color(nsColor: UI.yellow))
                        .formCell(W.qty, padded: false)
                    Button("✕") { remove(row.id) }.help(t("receipt_form.remove_row")).formCell(W.remove, .center, padded: false)
                }
            }
        }
    }

    private func product(_ row: TransferRow) -> Product? { row.productId.flatMap { products[$0] } }
    private func label(_ row: TransferRow) -> String { product(row)?.longLabel ?? "" }
    private func have(_ row: TransferRow) -> Double? { row.productId.map { levels[Ledger.PlaceKey($0, from)] ?? 0 } }
    private func over(_ row: TransferRow) -> Bool { have(row).map { row.value > $0 + 1e-9 } ?? false }

    private func pick(_ id: UUID) {
        guard let chosen = Forms.pickProduct(model), let i = rows.firstIndex(where: { $0.id == id }) else { return }
        if products[chosen] == nil, let p = model.read({ try Catalog.product($0, id: chosen) }) ?? nil { products[chosen] = p }
        // one line per product
        if let other = rows.firstIndex(where: { $0.id != id && $0.productId == chosen }) {
            return UI.info(t("receipt_form.already_on_row", ["product": label(rows[other]), "row": String(other + 1)]))
        }
        rows[i].productId = chosen
        if i == rows.count - 1 { rows.append(TransferRow()) }
    }

    /// Enter: the quantity of the next row
    private func nextRow(_ id: UUID) {
        guard let i = rows.firstIndex(where: { $0.id == id }), i + 1 < rows.count else { return }
        focus = FormCell(row: rows[i + 1].id, box: 0)
    }

    private func remove(_ id: UUID) {
        guard let i = rows.firstIndex(where: { $0.id == id }) else { return }
        if rows[i].productId != nil && rows[i].value > 0
            && !UI.ask(t("receipt_form.confirm_remove", ["product": label(rows[i])])) { return }
        rows.remove(at: i)
    }

    private func load() {
        guard !loaded else { return }
        loaded = true
        for p in model.read({ try Catalog.products($0) }) ?? [] { products[p.id] = p }
        levels = model.read { try Ledger.levelsByPlace($0) } ?? [:]
        guard let docId, let head = model.read({ try Lookup.documentHead($0, id: docId) }) ?? nil else {
            rows = (0..<Self.startRows).map { _ in TransferRow() }
            return
        }
        // as if this transfer had not happened yet, so editing its own quantities never looks short
        let src: Int64 = head["location_id"] ?? Ledger.main
        let dst: Int64 = head["to_location_id"] ?? Ledger.office
        from = src
        to = dst
        let day: String = head["doc_date"] ?? Dates.today
        let memo: String = head["note"] ?? ""
        date = day
        note = memo
        var items: [Changes.Item] = []
        for ln in model.read({ try OrderQueries.lines($0, docId: docId) }) ?? [] {
            let pid: Int64 = ln["product_id"]
            let qty: Double = ln["qty"] ?? 0
            levels[.init(pid, src), default: 0] += qty
            levels[.init(pid, dst), default: 0] -= qty
            // a product since set to Ngừng dùng still shows, to be edited
            if products[pid] == nil, let p = model.read({ try Catalog.product($0, id: pid) }) ?? nil { products[pid] = p }
            let text = typedNumber(qty)
            rows.append(TransferRow(productId: pid, qty: text, saved: (qty, text)))
            items.append(Self.item(pid, products[pid], qty))
        }
        old = (head: Self.heading(day, src, dst, memo), items: items)
        rows.append(TransferRow())
    }

    private static func heading(_ day: String, _ src: Int64, _ dst: Int64, _ memo: String) -> [Changes.Field] {
        [Changes.Field(t("transfer.date"), dmy(day)), Changes.Field(t("transfer.from"), UI.locationName(src)),
         Changes.Field(t("transfer.to"), UI.locationName(dst)), Changes.Field(t("col.note"), TextRules.clean(memo))]
    }

    private static func item(_ id: Int64, _ product: Product?, _ qty: Double) -> Changes.Item {
        Changes.Item(String(id), product?.longLabel ?? "", [Changes.Field(t("col.qty"), Format.quantity(qty))])
    }

    private func save() {
        // a row half filled in is said, never dropped without a word
        if rows.contains(where: { $0.productId == nil && $0.value > 0 }) { return UI.error(t("transfer.need_product")) }
        let missing = rows.filter { $0.productId != nil && $0.value <= 0 }.map { label($0) }
        if !missing.isEmpty { return UI.error(t("transfer.need_qty", ["names": missing.joined(separator: ", ")])) }
        let quantities = rows.compactMap { row -> (Product, Double)? in
            guard let p = product(row), row.value > 0 else { return nil }
            return (p, row.value)
        }
        if quantities.isEmpty { return UI.error(t("transfer.nothing")) }
        let lines = quantities.map { p, q in "• \(p.longLabel): \(Format.quantity(q)) \(p.unit)".trimmingCharacters(in: .whitespaces) }
            .joined(separator: "\n")
        let short = quantities.filter { $0.1 > (levels[.init($0.0.id, from)] ?? 0) + 1e-9 }.map(\.0.longLabel)
        var text = t("transfer.confirm", ["src": UI.locationName(from), "dst": UI.locationName(to), "lines": lines])
        if !short.isEmpty {
            text += "\n\n" + t("transfer.confirm_short", ["place": UI.locationName(from), "names": short.joined(separator: ", ")])
        }
        if let old {
            let found = Changes.compare(old.head, Self.heading(date, from, to, note), old.items,
                                        quantities.map { Self.item($0.0.id, $0.0, $0.1) })
            text = Changes.question(found, text)
        }
        guard UI.ask(text) else { return }
        let ledger = quantities.map { LedgerLine($0.0.id, $0.1) }
        let (day, src, dst, memo, replaces) = (date, from, to, note.trimmingCharacters(in: .whitespaces), docId)
        let done = model.write(replaces == nil ? "transfer" : "transfer_edit") {
            try Ledger.transfer($0, date: day, from: src, to: dst, lines: ledger, note: memo, replaces: replaces)
        }
        if done != nil {
            UI.info(t("transfer.saved"))
            box.close(accepted: true)
        }
    }
}
