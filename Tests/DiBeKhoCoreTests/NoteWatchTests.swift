import Foundation
import GRDB
import XCTest

@testable import DiBeKhoCore

/// The same cases as the Python app's tests/test_watch.py; the files are never opened, so any bytes will do.
final class NoteWatchTests: XCTestCase {
    private var temp: URL!
    private var folders: ShopFolders!
    private var q: DatabaseQueue!

    override func setUpWithError() throws {
        temp = FileManager.default.temporaryDirectory.appendingPathComponent("watch-\(UUID().uuidString)")
        folders = ShopFolders(root: temp)
        try FileManager.default.createDirectory(at: folders.deliveriesDone, withIntermediateDirectories: true)
        q = try DatabaseQueue(configuration: Store.configuration())
        try Schema.migrate(q)
    }

    override func tearDownWithError() throws { try? FileManager.default.removeItem(at: temp) }

    @discardableResult
    private func put(_ rel: String, _ text: String) throws -> URL {
        let url = folders.deliveries.appendingPathComponent(rel)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(text.utf8).write(to: url)
        return url
    }

    func testANewNoteIsReadOnceItStandsStill() throws {
        let w = NoteWatch()
        w.scanning(folders)
        XCTAssertFalse(w.due(q, folders, now: 0))
        try put("thang-10/a.xlsx", "một")  // sub-folders too
        XCTAssertFalse(w.due(q, folders, now: 10))
        XCTAssertFalse(w.due(q, folders, now: 10 + NoteWatch.quiet - 1))
        try put("thang-10/a.xlsx", "một hai ba")  // still being written
        XCTAssertFalse(w.due(q, folders, now: 10 + NoteWatch.quiet))
        XCTAssertTrue(w.due(q, folders, now: 10 + 2 * NoteWatch.quiet))
        w.scanning(folders)
        XCTAssertFalse(w.due(q, folders, now: 1000))  // the note waiting in the folder starts no scan again
    }

    func testANoteOpenInExcelWaits() throws {
        for lock in ["~$a.xlsx", ".~a.xlsx", ".~lock.a.xlsx#"] {
            let w = NoteWatch()
            try? FileManager.default.removeItem(at: folders.deliveries.appendingPathComponent("a.xlsx"))
            w.scanning(folders)
            try put("a.xlsx", "một")
            let mark = try put(lock, "x")
            XCTAssertFalse(w.due(q, folders, now: 0), lock)
            XCTAssertFalse(w.due(q, folders, now: 500), lock)
            try FileManager.default.removeItem(at: mark)
            XCTAssertTrue(w.due(q, folders, now: 501), lock)
        }
    }

    func testAnotherNoteBeingWrittenHoldsTheScan() throws {
        let w = NoteWatch()
        w.scanning(folders)
        try put("a.xlsx", "một")
        XCTAssertFalse(w.due(q, folders, now: 0))
        try put("b.xlsx", "hai")
        XCTAssertFalse(w.due(q, folders, now: NoteWatch.quiet + 1))
        XCTAssertTrue(w.due(q, folders, now: 2 * NoteWatch.quiet + 1))
    }

    func testACopyOfAKnownNoteAndTheMovedFilesStartNothing() throws {
        let w = NoteWatch()
        w.scanning(folders)
        let copy = try put("mau-moi.xlsx", "một")
        let hash = try Deliveries.fileHash(copy)
        try q.write { try $0.execute(sql: "INSERT INTO scanned_files(hash, rel_path, status) VALUES (?, 'a.xlsx', 'imported')",
                                     arguments: [hash]) }
        XCTAssertFalse(w.due(q, folders, now: 0))
        XCTAssertFalse(w.due(q, folders, now: 500))
        try put("mau-moi.xlsx", "phiếu khác")  // the copy is now another note
        XCTAssertFalse(w.due(q, folders, now: 501))
        XCTAssertTrue(w.due(q, folders, now: 501 + NoteWatch.quiet))
        try put("da-xu-ly/cu.xlsx", "cũ")  // da-xu-ly/ is not looked at
        XCTAssertEqual(NoteWatch.snapshot(folders).count, 1)
    }

    func testAFolderThatIsGoneIsNoReasonToScan() throws {
        let w = NoteWatch()
        try put("a.xlsx", "một")
        w.scanning(folders)
        try FileManager.default.removeItem(at: folders.deliveries)
        XCTAssertFalse(w.due(q, folders, now: 0))
        XCTAssertFalse(w.due(q, folders, now: 500))
    }
}
