import Foundation

/// Gỡ app (settings_page.uninstall): what goes besides the app itself. Safer than the Python app in one point: only
/// DiBeKho's own sub-folders of the work folder go (a user may have chosen Documents itself as the work folder), and
/// the app moves them to the Trash, so a wrong answer can be undone.
public enum Uninstall {
    /// The folders the app makes in the work folder (Workspace.ensure); the database last
    public static let folders = ["phieu-giao-hang", "input", "output", "sao-luu", "data"]

    /// config.json (with the saved Cloud session), the one set aside by FirstRun (it may hold an old session) and the
    /// exchange rate kept beside it; then their folder when nothing else is in it.
    public static func removeConfig(_ config: URL = Workspace.configFile) throws {
        let fm = FileManager.default
        let folder = config.deletingLastPathComponent()
        for file in [config, config.appendingPathExtension("cu"), folder.appendingPathComponent("fx.json")]
        where fm.fileExists(atPath: file.path) {
            try fm.removeItem(at: file)
        }
        removeIfEmpty(folder)
    }

    /// DiBeKho's folders of a work folder, handed one by one to `remove` (the app: move to the Trash). The work folder
    /// must be closed. A folder without data/kho.sqlite is not a work folder: nothing is touched. Anything else in it
    /// stays; the folder itself goes only when it is empty, and never when it is the home folder or directly in it
    /// (Documents, Desktop…).
    public static func removeData(root: URL, home: URL = FileManager.default.homeDirectoryForCurrentUser,
                                  remove: (URL) throws -> Void) throws {
        let fm = FileManager.default
        guard fm.fileExists(atPath: root.appendingPathComponent("data/kho.sqlite").path) else {
            throw WorkFolder.OpenError.missing(root.path)
        }
        for name in folders {
            let folder = root.appendingPathComponent(name, isDirectory: true)
            if fm.fileExists(atPath: folder.path) { try remove(folder) }
        }
        let own = root.resolvingSymlinksInPath().standardizedFileURL
        let top = home.resolvingSymlinksInPath().standardizedFileURL
        if own.path != top.path && own.deletingLastPathComponent().path != top.path { removeIfEmpty(root) }
    }

    /// An empty folder (Finder's .DS_Store aside) goes; any other stays.
    private static func removeIfEmpty(_ folder: URL) {
        let fm = FileManager.default
        guard let left = try? fm.contentsOfDirectory(atPath: folder.path), left.allSatisfy({ $0 == ".DS_Store" }) else { return }
        try? fm.removeItem(at: folder)
    }
}
