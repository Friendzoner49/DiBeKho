import AppKit
import DiBeKhoCore
import GRDB
import SwiftUI

/// Settings → Sao lưu (ui/settings_page.py): back up now. Resetting the data and restoring a backup of this computer are
/// left out of the Mac app on purpose (the owner, 30/11/2026): Cài đặt → Cloud → Khôi phục từ Cloud… does that.
@MainActor
enum ResetScreens {
    private static func backupsFolder(_ model: AppModel) -> URL? {
        model.folders?.root.appendingPathComponent("sao-luu", isDirectory: true)
    }

    static func backupNow(_ model: AppModel) {
        guard let queue = model.queue, let folder = backupsFolder(model), model.writable else { return UI.error(Texts.notOpen) }
        do {
            let url = try Backups.named(queue, folder: folder, label: "thu-cong")
            UI.info(tr("Đã sao lưu: \(url.lastPathComponent)", "Backed up: \(url.lastPathComponent)", "已备份：\(url.lastPathComponent)"))
        } catch { UI.error(tr("Không sao lưu được: \(UI.message(error))", "Could not back up: \(UI.message(error))", "无法备份：\(UI.message(error))")) }
    }

}

/// The .dibekho package: hand all data to another machine (Cài đặt), take one in (Cần xử lý).
@MainActor
enum TransferScreens {
    /// Off until the import has been tried with a test Cloud (the owner, 30/11/2026; docs/thu-tren-mac.md, section 31):
    /// it replaces the data of every computer. Set it to true to show the buttons again.
    static let importEnabled = false
    static var importOff: String {
        tr("Bản Mac chưa nhập được gói dữ liệu. Hãy nhập trên máy Windows.",
           "The Mac app cannot import a data package yet. Import it on a Windows computer.",
           "Mac 版暂时无法导入数据包，请在 Windows 电脑上导入。")
    }

    static func export(_ model: AppModel) {
        guard let queue = model.queue, let folders = model.folders, model.writable else { return UI.error(Texts.notOpen) }
        let device = Workspace.device()
        do {
            let url = try Transfer.exportPackage(queue, folders, deviceName: device.name, deviceId: device.id)
            model.changed()
            if UI.ask(t("transfer.exported", ["path": url.path])) { UI.open(url.deletingLastPathComponent()) }
        } catch { UI.error(tr("Không tạo được gói dữ liệu: \(UI.message(error))", "Could not make the data package: \(UI.message(error))", "无法创建数据包：\(UI.message(error))")) }
    }

    /// Cần xử lý → Nhập dữ liệu (pending_page.import_package). On shared data the cloud takes the package first; on
    /// data of this computer only, the file is replaced after a backup. The package leaves input/ only once it is in.
    static func importPackage(_ model: AppModel, _ item: InboxItem) async {
        guard importEnabled else { return UI.error(importOff) }
        ActivityLog.write("click", "import_package")
        guard let m = item.manifest, let queue = model.queue, let folders = model.folders, model.writable else {
            return UI.error(Texts.notOpen)
        }
        var text = t("transfer.confirm_import", ["device": m.deviceName, "at": m.exportedAt.replacingOccurrences(of: "T", with: " "),
                                                 "deliveries": String(m.deliveries), "products": String(m.products)])
        if Transfer.isOlder(m) {
            text += "\n\n" + t("transfer.older_version", ["version": m.appVersion.isEmpty ? "?" : m.appVersion,
                                                           "current": GeneralSettings.version()])
        }
        guard UI.ask(text) else { return }
        do {
            // a failed read stops here: shared data must never be replaced on this computer alone
            let shared = try await queue.read { try Replica.enabled($0) }
            if shared {
                guard await model.cloud.replaceWithPackage(item.url, folders) else { return }
            } else {
                let unsent = try await queue.read { try Transfer.hasUnsentChanges($0) }
                if unsent && !UI.ask(t("transfer.unsent_warning")) { return }
                if model.scanning { return UI.error(t("admin.busy")) }
                _ = try Backups.named(queue, folder: folders.root.appendingPathComponent("sao-luu", isDirectory: true),
                                      label: "truoc-nhap-du-lieu")
                ActivityLog.write("action", "package")
                let manifest = try Transfer.importPackage(queue, folders, item.url)
                try await queue.write { try Transfer.afterImport($0, manifest) }
                model.receiptDraft = nil
                model.onlineReturnDraft = nil
            }
        } catch {
            return UI.error(t("transfer.import_failed", ["error": UI.message(error)]))
        }
        do {
            try Transfer.moveToProcessed(folders, item.url)
        } catch {  // the data is in; the file left in input/ must not look like something still to import
            ActivityLog.write("error", "package not moved: \(error)")
        }
        model.changed()
        model.rescan()
        UI.info(t("transfer.imported", ["device": m.deviceName]))
    }
}
