import Foundation
import GRDB
import XCTest

@testable import DiBeKhoCore

/// Online marketplace orders (22/12/2026): their own numbers (S…), Kho sàn only, stock counted, shop money not.
/// No golden yet: the Python app gets this later (only the file layout is shared so far).
final class OnlineTests: XCTestCase {
    private var temp: URL!
    private var folders: ShopFolders!
    private var q: DatabaseQueue!
    private let day = "2026-12-22"
    private var fm: FileManager { .default }

    override func setUpWithError() throws {
        temp = fm.temporaryDirectory.appendingPathComponent("online-\(UUID().uuidString)")
        folders = ShopFolders(root: temp.appendingPathComponent("work"))
        try fm.createDirectory(at: folders.deliveriesDone, withIntermediateDirectories: true)
        Deliveries.knownRate = { nil }
        q = try DatabaseQueue(configuration: Store.configuration())
        try Schema.migrate(q)
        try q.write { db in
            for statement in Schema.split(Golden.shop) { try db.execute(sql: statement) }
        }
    }

    override func tearDownWithError() throws {
        Deliveries.knownRate = { FXCache.rate() }
        try? fm.removeItem(at: temp)
    }

    private func online(_ qty: Double, price: Double? = 500, ref: String = "2412ABC") -> Issues.Input {
        Issues.Input(date: day, customerName: "Shopee",
                     lines: [Issues.LineInput(productId: 1, unitPrice: price, qtyOnline: qty)], online: true, refCode: ref)
    }

    private func shop(_ qty: Double, price: Double? = 900) -> Issues.Input {
        Issues.Input(date: day, customerName: "Công ty Mẫu",
                     lines: [Issues.LineInput(productId: 1, qtyMain: qty, unitPrice: price)])
    }

    private func save(_ input: Issues.Input) throws -> Int64 {
        try q.write { try Issues.save($0, folders, input).docId }
    }

    private func column(_ sql: String, _ id: Int64) throws -> String {
        try q.read { try String.fetchOne($0, sql: sql, arguments: [id]) ?? "" }
    }

    private func places(_ id: Int64) throws -> [Int64] {
        try q.read { try Int64.fetchAll($0, sql: "SELECT DISTINCT location_id FROM stock_movements WHERE document_id = ?",
                                        arguments: [id]) }
    }

    func testWhichCodesAreOnlineOrders() {
        for code in ["S1", "s12", "SW3", "sw3", " S7 "] { XCTAssertTrue(TextRules.isOnline(code), code) }
        for code in ["", "A1", "W2", "160", "S", "SW", "S12-A", "S 12", "S5#2", "SP008"] {
            XCTAssertFalse(TextRules.isOnline(code), code)
        }
        XCTAssertFalse(TextRules.isOnline(nil))
    }

    func testItsOwnNumbersAndOnlyKhoSan() throws {
        let a = try save(shop(1))
        let s1 = try save(online(2))
        let s2 = try save(online(1))
        let b = try save(shop(1))
        let codes = try [a, s1, s2, b].map { try column("SELECT code FROM documents WHERE id = ?", $0) }
        XCTAssertEqual(codes[1], "S1")
        XCTAssertEqual(codes[2], "S2")
        XCTAssertEqual(Int(codes[3].dropFirst()), Int(codes[0].dropFirst())! + 1)  // S… took no A… number
        XCTAssertEqual(try places(s1), [Ledger.online])
        XCTAssertEqual(try column("SELECT ref_code FROM documents WHERE id = ?", s1), "2412ABC")
        XCTAssertEqual(try column("SELECT location_set FROM documents WHERE id = ?", s1), "1")

        XCTAssertThrowsError(try q.write { try Ledger.setLocation($0, docId: s1, locationId: Ledger.main) })
        XCTAssertThrowsError(try q.write { try Ledger.setLocation($0, docId: a, locationId: Ledger.online) })
        var wrong = shop(1)
        wrong.lines[0].qtyOnline = 1
        XCTAssertEqual(Issues.problems(wrong).map(\.0), ["online.wrong_place"])
        var other = online(1)
        other.lines[0].qtyMain = 1
        XCTAssertEqual(Issues.problems(other).map(\.0), ["online.wrong_place"])
        XCTAssertThrowsError(try q.write { try Issues.edit($0, folders, docId: s1, shop(1)) })
    }

    /// a note whose file says nothing about the place (or a shop note naming Kho sàn)
    func testReadingAFile() throws {
        func read(_ code: String, places: [(Int64, Double)]) throws -> Int64 {
            let url = folders.deliveriesDone.appendingPathComponent("\(code).xlsx")
            let p = try q.read { try Catalog.product($0, id: 1) }!
            try IssueNote.write(url, IssueNote.Head(code: code, date: day, customer: "Lazada", refCode: "998877"),
                                [IssueNote.Row(code: p.code, nameVi: p.nameVi, nameZh: p.nameZh, spec: p.spec, qty: 2,
                                               places: places, unitPrice: 10, amount: 20, note: "")])
            return try q.write { db in
                _ = try Deliveries.processFile(db, folders, url, "\(code).xlsx", try Deliveries.fileHash(url), false)
                return try Int64.fetchOne(db, sql: "SELECT id FROM documents WHERE code = ?", arguments: [code])!
            }
        }
        let s = try read("S9", places: [])
        XCTAssertEqual(try places(s), [Ledger.online])
        XCTAssertEqual(try column("SELECT ref_code FROM documents WHERE id = ?", s), "998877")
        let shopNote = try read("A900", places: [(Ledger.online, 2)])
        XCTAssertEqual(try places(shopNote), [Ledger.main])
        XCTAssertEqual(try column("SELECT location_set FROM documents WHERE id = ?", shopNote), "0")
    }

    func testStockCountsItShopMoneyDoesNot() throws {
        try q.write {
            _ = try Ledger.transfer($0, date: day, from: Ledger.main, to: Ledger.online, lines: [LedgerLine(1, 5)])
        }
        let before = try q.read { try Ledger.levels($0)[1] ?? 0 }
        let money = try q.read { try Stats.money($0, start: "2000-01-01", end: day) }
        _ = try save(shop(1, price: 900))
        let s1 = try save(online(2, price: 500))
        try q.read { db in
            XCTAssertEqual(try Ledger.levels(db)[1] ?? 0, before - 3)
            XCTAssertEqual(try Ledger.levelsByPlace(db)[Ledger.PlaceKey(1, Ledger.online)], 3)
            let after = try Stats.money(db, start: "2000-01-01", end: day)
            XCTAssertEqual(after.orders, money.orders + 1)
            XCTAssertEqual(after.goods, money.goods + 900)
            let row = try Stats.summary(db, start: "2000-01-01", end: day).first { $0.productId == 1 }!
            XCTAssertEqual((row.opening ?? 0) + row.qtyIn - row.qtyOut + row.adjust, try Ledger.levels(db)[1] ?? 0)

            let shopee = try Lookup.customers(db).first { ($0["name"] as String?) == "Shopee" }!
            XCTAssertEqual(shopee["order_count"] as Int?, 0)
            XCTAssertNil(shopee["revenue"] as Double?)

            let shopOrders = try OrderQueries.documents(db, kind: "delivery", online: false)
            XCTAssertFalse(shopOrders.contains { ($0["id"] as Int64) == s1 })
            let found = try OrderQueries.documents(db, kind: "delivery", text: "2412abc", online: true)
            XCTAssertEqual(found.map { $0["id"] as Int64 }, [s1])

            let detail = try Stats.detailLines(db, start: day, end: day).filter { ($0["code"] as String?) == "S1" }
            XCTAssertEqual(detail.map { $0["qty"] as Double? }, [-2])
            XCTAssertEqual(detail.map { $0["amount"] as Double? }, [nil])

            XCTAssertEqual(try Issues.lastPrice(db, customerName: "", productId: 1), 900)
            XCTAssertEqual(try Issues.lastPrice(db, customerName: "", productId: 1, online: true), 500)
            XCTAssertEqual(try Issues.platforms(db), ["Shopee", "TikTok Shop", "Lazada"])
        }
    }

    func testEditAndDelete() throws {
        let s1 = try save(online(2))
        let loaded = try q.read { try Issues.load($0, docId: s1) }
        XCTAssertTrue(loaded.data.online)
        XCTAssertEqual(loaded.data.refCode, "2412ABC")
        XCTAssertEqual(loaded.data.lines.map(\.qtyOnline), [2])
        var changed = loaded.data
        changed.lines[0].qtyOnline = 3
        changed.refCode = "NEW-1"
        let s1b = try q.write { try Issues.edit($0, folders, docId: s1, changed).docId }
        XCTAssertEqual(try column("SELECT code FROM documents WHERE id = ?", s1b), "S1")
        XCTAssertEqual(try column("SELECT ref_code FROM documents WHERE id = ?", s1b), "NEW-1")
        XCTAssertEqual(try places(s1b), [Ledger.online])
        _ = try q.write { try Issues.delete($0, folders, docId: s1b) }
        XCTAssertEqual(try q.read { try Ledger.levelsByPlace($0)[Ledger.PlaceKey(1, Ledger.online)] ?? 0 }, 0)
    }

    // ---- goods sent back from an online order (23/12/2026)

    private func back(_ qty: Double, price: Double? = 500) -> Receipts.Input {
        Receipts.Input(date: day, source: Receipts.onlineReturn, customerName: "Shopee", refCode: "2412ABC",
                       lines: [Receipts.LineInput(qty, 1, unitPrice: price)])
    }

    private func stockOnline() throws -> Double {
        try q.read {
            try Double.fetchOne($0, sql: "SELECT COALESCE(SUM(qty), 0) FROM stock_movements WHERE product_id = 1 AND location_id = 4") ?? 0
        }
    }

    func testTheCompanyThatBoughtAndAWholeOrderSentBack() throws {
        var bought = online(2)
        bought.customerName = "Công ty Mẫu"
        bought.platform = "Shopee"
        bought.phone = "0900000000"
        let s1 = try save(bought)
        XCTAssertEqual(try column("SELECT platform FROM documents WHERE id = ?", s1), "Shopee")
        XCTAssertEqual(try q.read { try Issues.load($0, docId: s1) }.data.customerName, "Công ty Mẫu")
        XCTAssertFalse(try q.read { try Issues.platforms($0) }.contains("Công ty Mẫu"))
        var bad = online(1)
        bad.phone = "0900000000"
        XCTAssertEqual(Issues.problems(bad).map(\.0), ["online.need_company"])

        let whole = try q.read { try Receipts.wholeReturn($0, docId: s1, on: day) }!
        XCTAssertEqual(whole.customerName, "Shopee")
        XCTAssertEqual(whole.refCode, "2412ABC")
        XCTAssertEqual(whole.lines.map(\.qty), [2])
        let id = try q.write { try Receipts.save($0, whole) }
        XCTAssertEqual(try column("SELECT platform FROM documents WHERE id = ?", id), "Shopee")
        XCTAssertEqual(try q.read { try Receipts.returnedOrders($0) }, [s1])
        XCTAssertNil(try q.read { try Receipts.wholeReturn($0, docId: s1, on: day) })
        try q.write { try Ledger.close($0, docId: id) }
        XCTAssertEqual(try q.read { try Receipts.returnedOrders($0) }, [])
    }

    func testAnOnlineReturnIsApartFromTheShopAndFromGoodsIn() throws {
        _ = try save(online(3))
        let before = try stockOnline()
        let goodsIn = try q.read { try Receipts.nextCode($0) }
        let listed = try q.read { try OrderQueries.documents($0, kind: "receipt", online: false).count }
        let money = try q.read { try Lookup.returnedAmounts($0, "1 = 1", []) }
        let id = try q.write { try Receipts.save($0, back(2)) }
        XCTAssertEqual(try column("SELECT code FROM documents WHERE id = ?", id), "TL001")
        XCTAssertEqual(try column("SELECT receipt_source FROM documents WHERE id = ?", id), "online_return")
        XCTAssertEqual(try places(id), [4])
        XCTAssertEqual(try stockOnline(), before + 2)
        try q.read { db in
            XCTAssertEqual(try Receipts.nextCode(db), goodsIn)
            XCTAssertEqual(try OrderQueries.documents(db, kind: "receipt", online: false).count, listed)
            let mine = try OrderQueries.documents(db, kind: "receipt", text: "2412abc", online: true)
            XCTAssertEqual(mine.map { $0["code"] as String }, ["TL001"])
            let after = try Lookup.returnedAmounts(db, "1 = 1", [])
            XCTAssertEqual(after.0, money.0)
            XCTAssertEqual(after.1, money.1)
            let customer = try Int64.fetchOne(db, sql: "SELECT customer_id FROM documents WHERE id = ?", arguments: [id])
            XCTAssertEqual(try Receipts.returnPrice(db, customerId: customer, productId: 1, refCode: "2412ABC", online: true), 500)
            XCTAssertNil(try Receipts.returnPrice(db, customerId: customer, productId: 1))
            XCTAssertEqual(try Receipts.customerOrders(db, customerId: customer ?? 0, online: true), ["2412ABC"])
        }
    }

    func testEditingAnOnlineReturnKeepsItsCodeAndPlace() throws {
        let before = try stockOnline()
        let old = try q.write { try Receipts.save($0, back(2)) }
        let loaded = try q.read { try Receipts.load($0, docId: old) }
        var data = try XCTUnwrap(loaded)
        XCTAssertEqual(data.source, Receipts.onlineReturn)
        data.lines[0].qty = 5
        let edited = data
        let new = try q.write { try Receipts.save($0, edited, replaces: old) }
        XCTAssertEqual(try column("SELECT code FROM documents WHERE id = ?", new), "TL001")
        XCTAssertEqual(try stockOnline(), before + 5)
        XCTAssertEqual(try q.read { try Receipts.nextCode($0, prefix: "TL") }, "TL002")
    }
}
