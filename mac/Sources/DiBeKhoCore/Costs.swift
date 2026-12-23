import Foundation
import GRDB

/// Python core/costs: import prices (giá nhập), what the shop paid for the goods of a goods-in receipt, in dong, yuan
/// or US dollars. Typed by the owner only; sale prices (document_lines.unit_price) are something else.
/// - one currency per receipt; a blank price is "not known", never 0;
/// - the price of a product = that of the newest receipt (date the goods came, then HV number) that has one; a
///   customer's return carries none and is valued at that latest price;
/// - a receipt edited by a staff machine has none of its own: those of the version it replaces, product by product.
public enum Costs {
    public static let currencies = ["VND", "CNY", "USD"]

    public struct Price: Equatable {
        public let cost: Double?
        public let currency: String
    }

    public struct Latest: Equatable {
        public let cost: Double
        public let currency: String
    }

    /// Amounts by currency, never added to each other here.
    public struct Money: Equatable {
        public var sums: [String: Double] = [:]
        public var priced = 0
        public var unpriced = 0
        public init() {}

        public mutating func add(_ amount: Double?, _ currency: String) {
            guard let amount else {
                unpriced += 1
                return
            }
            priced += 1
            sums[currency, default: 0] += amount
        }
    }

    public struct LineCost {
        public let lineId: Int64
        public let cost: Double?
        public let currency: String
        public let amount: Double?
    }

    private static func own(_ db: Database, _ docId: Int64) throws -> [Int64: Price] {
        var out: [Int64: Price] = [:]
        for r in try Row.fetchAll(db, sql: """
            SELECT c.line_id, c.unit_cost, c.currency FROM receipt_costs c JOIN document_lines l ON l.id = c.line_id
            WHERE l.document_id = ? ORDER BY c.id
            """, arguments: [docId]) {
            out[r["line_id"]] = Price(cost: r["unit_cost"], currency: r["currency"])
        }
        return out
    }

    /// line id -> price of a receipt; empty when none was ever written for it.
    public static func ofReceipt(_ db: Database, docId: Int64) throws -> [Int64: Price] {
        let mine = try own(db, docId)
        if !mine.isEmpty { return mine }
        guard let head = try Row.fetchOne(db, sql: "SELECT code, kind FROM documents WHERE id = ?", arguments: [docId])
        else { return [:] }
        let code: String = head["code"] ?? "", kind: String = head["kind"] ?? ""
        if kind != "receipt" || code.isEmpty { return [:] }
        for older in try Int64.fetchAll(db, sql: """
            SELECT id FROM documents WHERE kind = 'receipt' AND code = ? AND status = 'replaced' AND id <> ?
            ORDER BY closed_at DESC, id DESC
            """, arguments: [code, docId]) {
            let before = try own(db, older)
            if before.isEmpty { continue }
            var byProduct: [Int64: Price] = [:]
            for r in try Row.fetchAll(db, sql: "SELECT id, product_id FROM document_lines WHERE document_id = ? ORDER BY line_no",
                                      arguments: [older]) {
                if let price = before[r["id"]], let product = r["product_id"] as Int64? { byProduct[product] = price }
            }
            var out: [Int64: Price] = [:]
            for r in try Row.fetchAll(db, sql: "SELECT id, product_id FROM document_lines WHERE document_id = ?",
                                      arguments: [docId]) {
                if let product = r["product_id"] as Int64?, let price = byProduct[product] { out[r["id"]] = price }
            }
            return out
        }
        return [:]
    }

    /// Replace the prices of a receipt (inside the caller's transaction). byLineNo: line number -> unit cost.
    static func write(_ db: Database, docId: Int64, currency: String, byLineNo: [Int: Double]) throws {
        if !currencies.contains(currency) { throw WriteError("Loại tiền không đúng.") }
        for r in try Row.fetchAll(db, sql: "SELECT id, line_no FROM document_lines WHERE document_id = ? ORDER BY line_no",
                                  arguments: [docId]) {
            let line: Int64 = r["id"], number: Int = r["line_no"]
            let cost = byLineNo[number].flatMap { $0 >= 0 ? $0 : nil }
            let rows = try Int64.fetchAll(db, sql: "SELECT id FROM receipt_costs WHERE line_id = ? ORDER BY id", arguments: [line])
            if let last = rows.last {  // changed in place: other machines see an edit of the same row
                try db.execute(sql: "UPDATE receipt_costs SET currency = ?, unit_cost = ? WHERE id = ?",
                               arguments: [currency, cost, last])
                for extra in rows.dropLast() {
                    try db.execute(sql: "DELETE FROM receipt_costs WHERE id = ?", arguments: [extra])
                }
            } else {
                try db.execute(sql: "INSERT INTO receipt_costs(line_id, currency, unit_cost) VALUES(?, ?, ?)",
                               arguments: [line, currency, cost])
            }
        }
    }

    /// product id -> price on the newest goods-in receipt in force that has one.
    public static func latest(_ db: Database) throws -> [Int64: Latest] {
        var found: [Int64: Latest] = [:]
        for doc in try Int64.fetchAll(db, sql: """
            SELECT id FROM documents WHERE kind = 'receipt' AND status = 'active' AND receipt_source NOT IN ('return', 'online_return')
            ORDER BY doc_date DESC, CAST(SUBSTR(code, 3) AS INTEGER) DESC, id DESC
            """) {
            let prices = try ofReceipt(db, docId: doc)
            if prices.isEmpty { continue }
            for r in try Row.fetchAll(db, sql: "SELECT id, product_id FROM document_lines WHERE document_id = ? ORDER BY line_no DESC",
                                      arguments: [doc]) {
                guard let product = r["product_id"] as Int64?, found[product] == nil,
                      let price = prices[r["id"]], let cost = price.cost else { continue }
                found[product] = Latest(cost: cost, currency: price.currency)
            }
        }
        return found
    }

    public static func amount(_ qty: Double, _ cost: Double?) -> Double? { Receipts.lineAmount(qty, cost) }

    /// Each line of a receipt in line order: its own prices; a customer's return at the latest ones.
    public static func receiptLines(_ db: Database, docId: Int64, newest: [Int64: Latest]? = nil) throws -> [LineCost] {
        let source = try String.fetchOne(db, sql: "SELECT receipt_source FROM documents WHERE id = ?", arguments: [docId])
        let returned = Receipts.returns.contains(source ?? "")
        var latestNow: [Int64: Latest] = newest ?? [:]
        var prices: [Int64: Price] = [:]
        if returned {
            if newest == nil { latestNow = try latest(db) }
        } else {
            prices = try ofReceipt(db, docId: docId)
        }
        return try Row.fetchAll(db, sql: "SELECT id, product_id, qty FROM document_lines WHERE document_id = ? ORDER BY line_no",
                                arguments: [docId]).map { r in
            let id: Int64 = r["id"], qty: Double = r["qty"]
            var cost: Double?
            var currency = ""
            if returned {
                if let product = r["product_id"] as Int64?, let found = latestNow[product] {
                    cost = found.cost
                    currency = found.currency
                }
            } else if let price = prices[id] {
                cost = price.cost
                currency = price.currency
            }
            return LineCost(lineId: id, cost: cost, currency: currency, amount: amount(qty, cost))
        }
    }

    public static func total(_ lines: [LineCost]) -> Money {
        var out = Money()
        for line in lines { out.add(line.amount, line.currency) }
        return out
    }

    /// The goods in stock at their latest price. A negative stock is left out; stock without a price is unpriced.
    public static func stockTotal(_ rows: [(qty: Double, price: Latest?)]) -> Money {
        var out = Money()
        for row in rows where row.qty > 0 {
            out.add(amount(row.qty, row.price?.cost), row.price?.currency ?? "")
        }
        return out
    }
}
