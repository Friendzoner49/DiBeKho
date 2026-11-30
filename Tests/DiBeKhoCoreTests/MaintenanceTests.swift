import Foundation
import GRDB
import XCTest

@testable import DiBeKhoCore

/// The clean-up every two weeks, only on files made here.
final class MaintenanceTests: XCTestCase {
    private var temp: URL!

    override func setUpWithError() throws {
        temp = FileManager.default.temporaryDirectory.appendingPathComponent("mt-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: temp.appendingPathComponent("copies/abc"), withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try? FileManager.default.removeItem(at: temp) }

    func testItRunsEveryTwoWeeksAndKeepsTheOtherKeys() throws {
        let config = temp.appendingPathComponent("config.json")
        try Data(#"{"workspace": "/x", "cloud_user": "mau", "last_cleanup": ""}"#.utf8).write(to: config)
        XCTAssertTrue(Maintenance.due(config: config))

        let queue = try DatabaseQueue(path: temp.appendingPathComponent("kho.sqlite").path)
        try queue.write { try $0.execute(sql: "CREATE TABLE a(x); INSERT INTO a VALUES (1)") }
        Maintenance.run(queue, backups: temp.appendingPathComponent("sao-luu"), config: config,
                        copies: temp.appendingPathComponent("copies"), today: "2026-11-30")
        XCTAssertEqual(try queue.read { try Int.fetchOne($0, sql: "SELECT x FROM a") }, 1)
        XCTAssertFalse(FileManager.default.fileExists(atPath: temp.appendingPathComponent("copies/abc").path))
        let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: Any])
        XCTAssertEqual(object["last_cleanup"] as? String, "2026-11-30")
        XCTAssertEqual(object["cloud_user"] as? String, "mau")

        XCTAssertFalse(Maintenance.due(config: config, today: try XCTUnwrap(Dates.parse("2026-12-13"))))
        XCTAssertTrue(Maintenance.due(config: config, today: try XCTUnwrap(Dates.parse("2026-12-14"))))
    }

    func testNoConfigIsNeverMade() throws {
        let config = temp.appendingPathComponent("config.json")
        let queue = try DatabaseQueue(path: temp.appendingPathComponent("kho.sqlite").path)
        Maintenance.run(queue, backups: temp.appendingPathComponent("sao-luu"), config: config,
                        copies: temp.appendingPathComponent("copies"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: config.path))
    }
}
