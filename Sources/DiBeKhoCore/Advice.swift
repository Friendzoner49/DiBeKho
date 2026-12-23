import Foundation
import GRDB

/// Python core/advice: two small helps worked out from the sales of the last 90 days; nothing is stored.
/// - frequent: the products offered first in the product window;
/// - toOrder: the goods that will run out before the next ones come in, in small letters on Hàng về.
public enum Advice {
    static let days = 90
    public static let frequentCount = 10
    /// a product sold for less than this: its speed is still taken over 30 days
    static let minDays = 30
    /// goods come in once or twice a quarter: enough for this long
    static let coverDays = 90

    private static func firstDay(_ today: String) -> String {
        guard let end = Dates.parse(today),
              let start = Calendar(identifier: .gregorian).date(byAdding: .day, value: -(days - 1), to: end) else { return today }
        return Dates.iso(start)
    }

    private static func round6(_ value: Double) -> Double { Double(String(format: "%.6f", value)) ?? value }

    /// At most frequentCount products in use: this customer's first (when named), then the whole shop's; each by the
    /// number of orders in the last 90 days, then by code.
    public static func frequent(_ db: Database, customer: String = "", today: String = Dates.today) throws -> [Int64] {
        let start = firstDay(today)
        func most(_ name: String) throws -> [Int64] {
            var args: StatementArguments = [start, today]
            if !name.isEmpty { args += [name] }
            args += [frequentCount]
            let named = name.isEmpty ? "" : "AND c.name = ? "
            return try Int64.fetchAll(db, sql: """
                SELECT p.id FROM document_lines l JOIN documents d ON d.id = l.document_id
                JOIN products p ON p.id = l.product_id LEFT JOIN customers c ON c.id = d.customer_id
                WHERE d.kind = 'delivery' AND d.status = 'active' AND p.active = 1 AND d.doc_date BETWEEN ? AND ? \(named)
                GROUP BY p.id ORDER BY COUNT(DISTINCT d.id) DESC, LENGTH(p.code), p.code LIMIT ?
                """, arguments: args)
        }
        let own: [Int64] = try customer.isEmpty ? [] : most(customer)
        let everyone = try most("")
        return Array((own + everyone.filter { !own.contains($0) }).prefix(frequentCount))
    }

    public struct OrderTip: Equatable {
        public let productId: Int64
        public let stock: Double
        /// in the last 90 days, less what customers sent back
        public let sold: Double
        /// how many days the stock lasts at that speed (0: none left)
        public let daysLeft: Int
        /// to order, so that it lasts coverDays
        public let quantity: Int
    }

    /// Products in use whose stock does not last coverDays at the speed they sell, the soonest to run out first (then
    /// the biggest quantity, then by code). Sales less returns; trial use and stock counts are no sales.
    public static func toOrder(_ db: Database, today: String = Dates.today) throws -> [OrderTip] {
        guard let end = Dates.parse(today) else { return [] }
        var tips: [(code: String, tip: OrderTip)] = []
        for r in try Row.fetchAll(db, sql: """
            SELECT p.id, p.code,
                   (SELECT COALESCE(SUM(m.qty), 0) FROM stock_movements m WHERE m.product_id = p.id) AS stock,
                   SUM(CASE WHEN d.doc_date >= ? THEN CASE WHEN d.kind = 'delivery' THEN l.qty ELSE -l.qty END END) AS sold,
                   MIN(CASE WHEN d.kind = 'delivery' THEN d.doc_date END) AS first_out
            FROM document_lines l JOIN documents d ON d.id = l.document_id JOIN products p ON p.id = l.product_id
            WHERE (d.kind = 'delivery' OR d.receipt_source IN ('return', 'online_return')) AND d.status = 'active' AND p.active = 1 AND d.doc_date <= ?
            GROUP BY p.id
            """, arguments: [firstDay(today), today]) {
            let id: Int64 = r["id"], code: String = r["code"], stock: Double = r["stock"]
            let total: Double? = r["sold"], firstOut: String? = r["first_out"]
            guard let sold = total, sold > 0, let first = firstOut.flatMap({ Dates.parse($0) }) else { continue }
            let between = Calendar(identifier: .gregorian).dateComponents([.day], from: first, to: end).day ?? 0
            let speed = sold / Double(min(days, max(minDays, between + 1)))
            let need = Int(round6(speed * Double(coverDays) - stock).rounded(.up))
            if need <= 0 { continue }
            let left = Int(round6(max(stock, 0) / speed).rounded(.down))
            tips.append((code: code, tip: OrderTip(productId: id, stock: stock, sold: sold, daysLeft: left, quantity: need)))
        }
        tips.sort { a, b in
            if a.tip.daysLeft != b.tip.daysLeft { return a.tip.daysLeft < b.tip.daysLeft }
            if a.tip.quantity != b.tip.quantity { return a.tip.quantity > b.tip.quantity }
            if a.code.count != b.code.count { return a.code.count < b.code.count }
            return a.code < b.code
        }
        return tips.map(\.tip)
    }
}
