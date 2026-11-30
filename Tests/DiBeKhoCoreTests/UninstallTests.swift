import Foundation
import XCTest

@testable import DiBeKhoCore

/// Gỡ app: only on folders made here.
final class UninstallTests: XCTestCase {
    private var temp: URL!
    private let fm = FileManager.default

    override func setUpWithError() throws {
        temp = fm.temporaryDirectory.appendingPathComponent("un-\(UUID().uuidString)")
        try fm.createDirectory(at: temp, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try? fm.removeItem(at: temp) }

    private func file(_ path: String) throws -> URL {
        let url = temp.appendingPathComponent(path)
        try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("x".utf8).write(to: url)
        return url
    }

    private func exists(_ path: String) -> Bool { fm.fileExists(atPath: temp.appendingPathComponent(path).path) }

    func testTheConfigGoesWithTheSessionSetAside() throws {
        let config = try file("cfg/config.json")
        _ = try file("cfg/config.json.cu")
        _ = try file("cfg/fx.json")
        try Uninstall.removeConfig(config)
        XCTAssertFalse(exists("cfg"))
        XCTAssertNoThrow(try Uninstall.removeConfig(config), "nothing left to remove")
    }

    func testAnotherFileBesideTheConfigStays() throws {
        let config = try file("cfg/config.json")
        _ = try file("cfg/other.txt")
        try Uninstall.removeConfig(config)
        XCTAssertFalse(exists("cfg/config.json"))
        XCTAssertTrue(exists("cfg/other.txt"))
    }

    func testAWorkFolderGoesWhole() throws {
        for path in ["home/Documents/DiBeKho/data/kho.sqlite", "home/Documents/DiBeKho/input/a.xlsx",
                     "home/Documents/DiBeKho/.DS_Store"] { _ = try file(path) }
        var gone: [String] = []
        try Uninstall.removeData(root: temp.appendingPathComponent("home/Documents/DiBeKho"),
                                 home: temp.appendingPathComponent("home")) {
            gone.append($0.lastPathComponent)
            try self.fm.removeItem(at: $0)
        }
        XCTAssertEqual(gone, ["input", "data"], "the database last")
        XCTAssertFalse(exists("home/Documents/DiBeKho"))
        XCTAssertTrue(exists("home/Documents"))
    }

    func testDocumentsItselfAsTheWorkFolderKeepsEverythingElse() throws {
        for path in ["home/Documents/data/kho.sqlite", "home/Documents/anh/me.jpg"] { _ = try file(path) }
        let root = temp.appendingPathComponent("home/Documents")
        let home = temp.appendingPathComponent("home")
        try Uninstall.removeData(root: root, home: home) { try self.fm.removeItem(at: $0) }
        XCTAssertFalse(exists("home/Documents/data"))
        XCTAssertTrue(exists("home/Documents/anh/me.jpg"))

        // and with nothing else in it, the folder itself still stays
        try fm.removeItem(at: root.appendingPathComponent("anh"))
        _ = try file("home/Documents/data/kho.sqlite")
        try Uninstall.removeData(root: root, home: home) { try self.fm.removeItem(at: $0) }
        XCTAssertTrue(exists("home/Documents"))
    }

    func testAFolderWithoutTheDatabaseIsNotTouched() throws {
        _ = try file("x/input/a.xlsx")
        XCTAssertThrowsError(try Uninstall.removeData(root: temp.appendingPathComponent("x"), home: temp) {
            try self.fm.removeItem(at: $0)
        })
        XCTAssertTrue(exists("x/input/a.xlsx"))
    }
}
