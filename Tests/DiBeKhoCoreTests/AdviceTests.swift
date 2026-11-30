import Foundation
import GRDB
import XCTest

@testable import DiBeKhoCore

/// The same cases as the Python app's tests/test_advice.py (the made-up shop of GoldenWrites is checked too).
final class AdviceTests: XCTestCase {
    private let today = "2026-11-30"
    private var q: DatabaseQueue!
    private var count = 0

    override func setUpWithError() throws {
        count = 0
        q = try DatabaseQueue(configuration: Store.configuration())
        try Schema.migrate(q)
    }

    private func day(_ ago: Int) throws -> String {
        let end = try XCTUnwrap(Dates.parse(today))
        return Dates.iso(try XCTUnwrap(Calendar(identifier: .gregorian).date(byAdding: .day, value: -ago, to: end)))
    }

    private func product(_ db: Database, _ id: Int64, active: Bool = true) throws {
        try db.execute(sql: "INSERT INTO products(id, code, name_vi, active) VALUES (?, ?, ?, ?)",
                       arguments: [id, "SP00\(id)", "Hàng \(id)", active])
    }

    /// One document with one line; its stock movement too (sign: -1 goods out, 1 goods in).
    private func document(_ db: Database, _ kind: String, _ pid: Int64, _ qty: Double, _ ago: Int, sign: Double,
                          customer: Int64? = nil, source: String = "", status: String = "active") throws {
        count += 1
        try db.execute(sql: "INSERT INTO documents(kind, code, code_norm, doc_date, customer_id, status, receipt_source) "
                       + "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       arguments: [kind, "\(count)", "\(count)", try day(ago), customer, status, source])
        let doc = db.lastInsertedRowID
        try db.execute(sql: "INSERT INTO document_lines(document_id, line_no, product_id, qty) VALUES (?, 1, ?, ?)",
                       arguments: [doc, pid, qty])
        if status == "active" {
            try db.execute(sql: "INSERT INTO stock_movements(product_id, qty, document_id, kind, occurred_on, location_id) "
                           + "VALUES (?, ?, ?, 'test', ?, 1)", arguments: [pid, sign * qty, doc, try day(ago)])
        }
    }

    private func sell(_ db: Database, _ pid: Int64, _ qty: Double, _ ago: Int, customer: Int64? = nil,
                      status: String = "active") throws {
        try document(db, "delivery", pid, qty, ago, sign: -1, customer: customer, status: status)
    }

    func testFrequentPutsTheCustomerFirstThenEveryone() throws {
        try q.write { db in
            for id in 1...4 { try product(db, Int64(id)) }
            try product(db, 5, active: false)
            try db.execute(sql: "INSERT INTO customers(id, name) VALUES (1, 'Khách Mẫu')")
            for i in 0..<3 { try sell(db, 1, 1, i) }
            try sell(db, 2, 100, 1)  // the number of orders counts, not the quantity
            try sell(db, 3, 1, 5, customer: 1)
            try sell(db, 4, 1, 90)  // 91 days with today: outside
            for i in 0..<5 { try sell(db, 5, 1, i) }
            for _ in 0..<2 { try sell(db, 2, 1, 1, status: "cancelled") }
        }
        XCTAssertEqual(try q.read { try Advice.frequent($0, today: self.today) }, [1, 2, 3])
        XCTAssertEqual(try q.read { try Advice.frequent($0, customer: "Khách Mẫu", today: self.today) }, [3, 1, 2])
        XCTAssertEqual(try q.read { try Advice.frequent($0, customer: "Không có", today: self.today) }, [1, 2, 3])
    }

    func testGoodsToOrderFromTheSpeedTheySell() throws {
        try q.write { db in
            for id in 1...5 { try product(db, Int64(id)) }
            for (id, qty) in [(1, 60.0), (2, 110.0), (3, 45.0), (4, 500.0), (5, 5.0)] {
                try document(db, "stock_count", Int64(id), qty, 200, sign: 1)
            }
            try sell(db, 1, 1, 150)  // sold for a long time: over 90 days
            try sell(db, 1, 44, 10)
            try sell(db, 2, 90, 9)  // 10 days only: over 30 days, 3 a day
            try sell(db, 3, 45, 89)  // the first of the 90 days
            try sell(db, 4, 90, 80)
            try document(db, "trial", 5, 4, 0, sign: -1)  // not a sale
        }
        let tips = try q.read { try Advice.toOrder($0, today: self.today) }
        XCTAssertEqual(tips.map(\.productId), [3, 2, 1])
        XCTAssertEqual(tips.map(\.daysLeft), [0, 6, 30])
        XCTAssertEqual(tips.map(\.quantity), [45, 250, 29])
        XCTAssertEqual(tips.map(\.stock), [0, 20, 15])
    }

    func testReturnsAndCancelledNotesDoNotCountAsSold() throws {
        try q.write { db in
            try product(db, 1)
            try sell(db, 1, 30, 89)
            try sell(db, 1, 500, 5, status: "cancelled")
            try document(db, "receipt", 1, 10, 0, sign: 1, source: "return")
            try document(db, "receipt", 1, 5, 0, sign: 1, source: "supplier")
        }
        XCTAssertEqual(try q.read { try Advice.toOrder($0, today: self.today) },
                       [Advice.OrderTip(productId: 1, stock: -15, sold: 20, daysLeft: 0, quantity: 35)])
    }
}
