import Foundation
import GRDB

/// Python core/watch: a delivery note dropped into phieu-giao-hang/ is read without 'Quét lại phiếu'. Only looked at
/// here; the app decides when a scan is safe (AppModel.watchTick). A scan records a note and moves its file, so:
/// - a file is ready once it has not changed for `quiet` seconds (being copied, saved, downloaded);
/// - never while it is open in Excel, WPS or LibreOffice (their lock file stands beside it);
/// - a copy of a note already known starts nothing.
public final class NoteWatch {
    /// seconds without a change before a new file is read
    public static let quiet: TimeInterval = 30
    /// seconds between two looks
    public static let period: TimeInterval = 15

    struct Stamp: Equatable {
        let size: UInt64
        let modified: Date
    }

    /// as the folder was when the last scan began
    private var scanned: [String: Stamp] = [:]
    /// what each file is, and when it was first seen like that
    private var since: [String: (stamp: Stamp, at: TimeInterval)] = [:]

    public init() {}

    /// The notes outside da-xu-ly/ by path (.xls too: the scan says it cannot be read); what cannot be read now is left out.
    static func snapshot(_ f: ShopFolders) -> [String: Stamp] {
        var found: [String: Stamp] = [:]
        for note in Deliveries.deliveryFiles(f) + Deliveries.notes(f, ext: "xls") where !Deliveries.inDone(note.rel) {
            guard let about = try? FileManager.default.attributesOfItem(atPath: note.url.path),
                  let size = about[.size] as? NSNumber, let modified = about[.modificationDate] as? Date else { continue }
            found[note.url.path] = Stamp(size: size.uint64Value, modified: modified)
        }
        return found
    }

    /// Excel ('~$name.xlsx'), WPS ('.~name.xlsx') or LibreOffice ('.~lock.name.xlsx#') has the file open.
    static func isOpen(_ path: String) -> Bool {
        let url = URL(fileURLWithPath: path)
        let (folder, name) = (url.deletingLastPathComponent(), url.lastPathComponent)
        return ["~$" + name, ".~" + name, ".~lock." + name + "#"].contains {
            FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path)
        }
    }

    /// Call just before every scan: what is there now needs no scan of its own.
    public func scanning(_ f: ShopFolders) { scanned = Self.snapshot(f) }

    /// Is there a new note, and is every new file ready to be read?
    public func due(_ queue: DatabaseQueue, _ f: ShopFolders,
                    now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> Bool {
        let files = Self.snapshot(f)
        var seen: [String: (stamp: Stamp, at: TimeInterval)] = [:]
        for (path, stamp) in files {
            if let was = since[path], was.stamp == stamp {
                seen[path] = was
            } else {
                seen[path] = (stamp: stamp, at: now)
            }
        }
        since = seen
        let new = files.filter { scanned[$0.key] != $0.value }
        if new.isEmpty { return false }
        for path in new.keys {
            let first = seen[path]?.at ?? now
            if now - first < Self.quiet || Self.isOpen(path) { return false }
        }
        var unknown = false
        for (path, stamp) in new {
            do {
                let hash = try Deliveries.fileHash(URL(fileURLWithPath: path))
                let known = try queue.read { db in
                    try Int.fetchOne(db, sql: "SELECT 1 FROM scanned_files WHERE hash = ?", arguments: [hash])
                }
                if known != nil {
                    scanned[path] = stamp  // a copy: not looked at again until it changes
                } else {
                    unknown = true
                }
            } catch {
                return false  // locked or not downloaded yet: later
            }
        }
        return unknown
    }
}
