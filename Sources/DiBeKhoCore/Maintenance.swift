import Foundation
import GRDB

/// core/backup.run_maintenance: every two weeks (last_cleanup in config.json, shared with the Python app) the old
/// backups go, the database file is shrunk, and the read-only copies left by «Mở file gốc» are cleared. Never touches
/// phieu-goc/, input/ or output/.
public enum Maintenance {
    static let days = 14

    public static func due(config: URL = Workspace.configFile, today: Date = Date()) -> Bool {
        guard let last = read(config)?["last_cleanup"] as? String, let day = Dates.parse(last) else { return true }
        let calendar = Calendar.current
        let passed = calendar.dateComponents([.day], from: calendar.startOfDay(for: day), to: calendar.startOfDay(for: today)).day
        return (passed ?? days) >= days
    }

    /// Called while nothing else uses the database (the app opens). A step that fails does not stop the others, nor
    /// the app.
    public static func run(_ queue: DatabaseQueue, backups: URL, config: URL = Workspace.configFile,
                           copies: URL = FileManager.default.temporaryDirectory.appendingPathComponent("DiBeKho", isDirectory: true),
                           today: String = Dates.today) {
        Backups.prune(backups)
        try? queue.writeWithoutTransaction { try $0.execute(sql: "VACUUM") }
        let fm = FileManager.default
        for item in (try? fm.contentsOfDirectory(at: copies, includingPropertiesForKeys: nil)) ?? [] {
            try? fm.removeItem(at: item)
        }
        // read-modify-write: every other key stays; a config.json that cannot be read is never replaced
        guard var object = read(config) else { return }
        object["last_cleanup"] = today
        if let data = try? JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]) {
            try? data.write(to: config, options: .atomic)
        }
    }

    private static func read(_ config: URL) -> [String: Any]? {
        guard let data = try? Data(contentsOf: config) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }
}
