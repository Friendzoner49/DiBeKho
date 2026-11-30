import XCTest

@testable import DiBeKhoCore

/// The same cases as the Python app's tests/test_changes.py.
final class ChangesTests: XCTestCase {
    private typealias F = Changes.Field
    private typealias D = Changes.Difference

    override func setUp() { L10n.language = "vi" }

    private func line(_ key: Int, _ qty: String, _ price: String = "") -> Changes.Item {
        Changes.Item("\(key)", "Hàng \(key)", [F("SL", qty), F("Giá", price)])
    }

    func testNothingChanged() {
        let head = [F("Ngày", "01/11/2026")]
        XCTAssertEqual(Changes.compare(head, head, [line(1, "2")], [line(1, "2")]), [])
        XCTAssertEqual(Changes.text([]), t("changes.none"))
    }

    func testHeadLinesAddedRemovedAndChanged() {
        let found = Changes.compare([F("Ngày", "01/11"), F("Ghi chú", "")], [F("Ngày", "02/11"), F("Ghi chú", "gấp")],
                                    [line(1, "2", "100"), line(2, "5")], [line(1, "3", "100"), line(3, "1")])
        XCTAssertEqual(found, [
            Changes.Change(.head, "", [D("Ngày", "01/11", "02/11"), D("Ghi chú", "", "gấp")]),
            Changes.Change(.changed, "Hàng 1", [D("SL", "2", "3")]),
            Changes.Change(.added, "Hàng 3", [D("SL", "", "1")]),
            Changes.Change(.removed, "Hàng 2", [D("SL", "5", "")]),
        ])
        XCTAssertEqual(Changes.text(found), [
            "PHẦN THAY ĐỔI (cũ → mới):", "• Ngày: 01/11 → 02/11", "• Ghi chú: (trống) → gấp", "• Hàng 1: SL: 2 → 3",
            "＋ Thêm Hàng 3 — SL: 1", "－ Bỏ Hàng 2 — SL: 5",
        ].joined(separator: "\n"))
    }

    func testAProductOnSeveralLinesKeepsItsUnchangedLines() {
        let old = [line(1, "2", "100"), line(1, "5", "90")]
        XCTAssertEqual(Changes.compare([], [], old, [line(1, "5", "90")]),
                       [Changes.Change(.removed, "Hàng 1", [D("SL", "2", ""), D("Giá", "100", "")])])
        XCTAssertEqual(Changes.compare([], [], old, [line(1, "5", "90"), line(1, "3", "100")]),
                       [Changes.Change(.changed, "Hàng 1", [D("SL", "2", "3")])])
        XCTAssertEqual(Changes.compare([], [], old, Array(old.reversed())), [])  // only the order
    }
}
