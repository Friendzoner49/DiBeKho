import AppKit
import DiBeKhoCore
import Foundation
import GRDB

/// Python ui/sync_runner.py: two-way sync in the background while the app is open. A round = pull (network) → merge
/// (database, only at a safe moment) → push (network). A staff account never pushes: it takes the answer about its
/// request, merges, and sends its queue for the owner's approval when it changed. The window never waits on the network.
/// It runs once the app is signed in and joined to the shared data (AppModel's start, as app.sign_in_and_link).
/// ⚠ Not run against a real Cloud yet.
@MainActor
final class CloudRunner: ObservableObject {
    static let period: TimeInterval = 60      // between rounds when nothing happens here
    static let afterChange: TimeInterval = 5  // several quick edits travel together
    static let retryUnsafe: TimeInterval = 15 // the user was busy on a page
    static let originalsSeconds: TimeInterval = 90

    @Published private(set) var statusText = ""
    @Published private(set) var conflicts: [CloudConflict] = []
    @Published private(set) var staffRequests: [[String: Any]] = [] { didSet { model?.updateBadge() } }
    @Published private(set) var webRequests: [WebRequest] = [] { didSet { model?.updateBadge() } }
    @Published private(set) var lastBackup = ""
    @Published private(set) var busy = false
    /// changes of this machine not on the cloud yet (Bỏ thay đổi chưa duyệt… shows only when there are some)
    @Published private(set) var queued = 0

    weak var model: AppModel?
    private var lastOk: Date?
    private var lastError = ""
    /// the saved session ended (password changed, signed out on the web): the status button asks for the password again
    @Published private(set) var signedOut = false
    /// core/cloud/logs.LogUploader: this machine's app.log, anonymized, every 10 minutes at most
    private let logs = CloudLogs.Uploader()
    /// what the log rows on the cloud carry as the app version (the Python app sends its own number)
    static var version: String {
        "swift-" + (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0")
    }
    private var timer: Timer?
    private var soon: Timer?
    /// every stored copy this Mac lacks was asked from the cloud this run (fetchMissingOriginals)
    private var originalsDone = false
    /// the original files not yet on the cloud: sent once after opening, then after each push of ours (sendOriginals)
    private var originalsDue = true
    private var sendingOriginals = false
    private var originalsError = ""
    /// the app is quitting: only send, no downloads, no waiting for a safe moment (flushBeforeQuit)
    private var closing = false
    /// s per request while quitting (Python CLOSE_TIMEOUT), and for the original files then
    private static let closeTimeout: TimeInterval = 8
    /// s: signing in already took this long while quitting: the full backup waits for next time. Python's CLOSE_SLOW is
    /// 12; here the whole quit is capped at 15 s (AppDelegate)
    private static let closeSlow: TimeInterval = 4

    /// true once the app is signed in and joined (start, firstRound); nothing here touches the network before
    private var active = false

    func start() {
        active = true
        AppModel.running = model
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: Self.period, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.round() }
        }
        Task { await refreshState() }
        schedule(after: 3)
    }

    func stop() { active = false; timer?.invalidate(); timer = nil; soon?.invalidate(); soon = nil }

    func schedule(after seconds: TimeInterval) {
        soon?.invalidate()
        soon = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
            Task { @MainActor in self?.round() }
        }
    }

    /// Called after every change made here.
    func changedHere() {
        guard active, !busy, model?.live == true else { return }
        schedule(after: Self.afterChange)
    }

    /// A round or an upload of original files is on its way (Gỡ app waits for neither: it asks to try again)
    var working: Bool { busy || sendingOriginals }

    /// Is there a signed-in, running sync to say goodbye to?
    var flushNeeded: Bool {
        active && model?.live == true && model?.queue != nil && CloudConfig.load()?.hasSavedSession == true
    }

    /// Quitting: one last round for what is still queued, then (the owner) the original files the Cloud lacks. The
    /// app delegate caps the whole wait. Python send_before_closing + _cloud_backup_on_close.
    func flushBeforeQuit() async {
        closing = true
        model?.stopWatching()
        timer?.invalidate()
        soon?.invalidate()
        ActivityLog.write("cloud", "quit: sending what is left")
        while busy { try? await Task.sleep(nanoseconds: 200_000_000) }  // a round already on its way
        await run(tries: 2)
        guard let cfg = CloudConfig.load(), !cfg.isStaff, let queue = model?.queue, let originals = model?.folders?.originals else { return }
        while sendingOriginals { try? await Task.sleep(nanoseconds: 200_000_000) }
        do {
            let started = Date()
            guard let (client, token) = try await CloudAccount.session(timeout: Self.closeTimeout) else { return }
            // the full backup of the shop, when the data changed since the last one (main_window._cloud_backup_on_close)
            if Date().timeIntervalSince(started) > Self.closeSlow {
                ActivityLog.write("cloud", "slow line on quit: full backup skipped, the next quit makes it")
            } else if try await queue.read({ try CloudBackup.hasUnpushed($0) }) {
                do {
                    try await backUp(queue, cfg, client, token)
                } catch {
                    ActivityLog.write("error", "quit: full backup: \(error)")
                }
            }
            let (sent, left) = try await CloudBackup.uploadOriginals(originals, client, token, maxSeconds: Self.closeTimeout)
            ActivityLog.write("cloud", "quit: originals \(sent) uploaded, \(left) left for next time")
        } catch {
            ActivityLog.write("error", "quit: originals: \(error)")
        }
    }

    /// A full backup of the database on the cloud, and when it was made.
    private func backUp(_ queue: DatabaseQueue, _ cfg: CloudConfig, _ client: CloudClient, _ token: String) async throws {
        let name = try await CloudBackup.uploadSnapshot(queue, deviceName: cfg.deviceName, client, token)
        try await queue.write { db in
            try Meta.set(db, "cloud_last_push_at", Self.iso(Date()))
            try Meta.log(db, "cloud_backup", name)
        }
    }

    // ---- what the screens show

    /// May rows change under the user now? Not while a dialog is open or on a page where they type.
    var safe: Bool {
        guard let model else { return false }
        return NSApp.modalWindow == nil && model.page != .count && model.page != .pending
    }

    func refreshState() async {
        guard let queue = model?.queue, model?.live == true else { statusText = ""; conflicts = []; return }
        let cfg = CloudConfig.load()
        let info: (Bool, [CloudConflict], Int, String, [String: Any], String)? = try? await queue.read { db in
            let enabled = try Replica.enabled(db)
            return (enabled, try TwoWay.conflicts(db), try TwoWay.queuedCount(db),
                    try Meta.get(db, "cloud_last_push_at", ""), try CloudApproval.state(db), "")
        }
        guard let (enabled, found, queued, push, state, _) = info, enabled else { statusText = ""; conflicts = []; return }
        conflicts = found
        self.queued = queued
        lastBackup = push
        var parts: [String] = []
        if !found.isEmpty { parts.append(t("sync.conflicts", ["n": String(found.count)])) }
        let at = lastOk.map { Self.clock($0) } ?? ""
        if cfg?.isStaff == true && !signedOut && lastError.isEmpty {
            switch state["status"] as? String ?? "" {
            case "rejected": parts.append(t("staff.status_rejected", ["reason": (state["reason"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "—"]))
            case "pending" where queued > 0: parts.append(t("staff.status_pending", ["n": String(queued)]))
            default:
                if queued > 0 { parts.append(t("staff.status_unsent", ["n": String(queued)])) }
                else if lastOk != nil { parts.append(t("sync.ok", ["at": at])) }
                else { parts.append(t("sync.waiting")) }
            }
        } else if signedOut {
            parts.append(t("sync.signed_out", ["n": String(queued)]))
        } else if !lastError.isEmpty {
            parts.append(t("sync.offline", ["n": String(queued)]))
        } else if lastOk != nil {
            parts.append(t("sync.ok", ["at": at]) + (queued > 0 ? " · " + t("sync.queued", ["n": String(queued)]) : ""))
        } else {
            parts.append(t("sync.waiting"))
        }
        statusText = parts.joined(separator: " · ")
    }

    private static func clock(_ date: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f.string(from: date)
    }

    // ---- a round

    func round(tries: Int = 3) {
        Task { await run(tries: tries) }
    }

    private func failed(_ error: Error) async {
        busy = false
        let text = (error as? CloudError)?.message ?? "\(error)"
        if text != lastError { ActivityLog.write("error", "cloud sync: \(text)") }  // offline for hours: one line, not one a minute
        lastError = text
        signedOut = (error as? CloudError)?.kind == .sessionExpired
        await refreshState()
    }

    private func run(tries: Int) async {
        guard active, !busy, let model, model.live, let queue = model.queue else { return }
        guard let cfg = CloudConfig.load(), cfg.hasSavedSession else { return }
        busy = true
        let staff = cfg.isStaff
        do {
            guard try await queue.read({ try Replica.enabled($0) }) else { busy = false; return }
            let after = try await queue.read { try TwoWay.cursor($0) }
            let catchUp = try await queue.read { try TwoWay.costsBehind($0) }
            guard let (client, token) = try await CloudAccount.session(timeout: closing ? Self.closeTimeout : 15) else { busy = false; return }
            let request: [String: Any]?
            if staff { request = try await CloudApproval.mine(client, token, device: cfg.deviceId) } else { request = nil }
            let pulled = try await CloudAccount.fetch(client, token, after: after, catchUp: catchUp)
            if !closing {
                await logs.maybeUpload(logFile: ActivityLog.file, deviceName: cfg.deviceName, deviceId: cfg.deviceId,
                                       version: Self.version, sendLogs: cfg.sendLogs, client, token)
            }
            // the data was replaced meanwhile (restore, reset): this pull is stale
            guard model.queue === queue, try await queue.read({ try TwoWay.cursor($0) }) == after else { busy = false; return }
            if !closing && !safe && !TwoWay.nothingNew(pulled) {  // rows from elsewhere wait until the user is not typing
                busy = false
                schedule(after: Self.retryUnsafe)
                return
            }
            let folders = model.folders
            let (merged, answered): (Merged, Bool) = try await queue.write { db in
                var answered = false
                if staff { answered = try CloudApproval.takeAnswer(db, request) }
                let merged = try TwoWay.merge(db, pulled)
                if let folders { try TwoWay.exportRenamed(db, folders, merged) }
                return (merged, answered)
            }
            tell(merged)
            if merged.applied > 0 || !merged.renamed.isEmpty || answered { model.changed() }
            let (batch, seq, hold) = try await queue.write { try TwoWay.prepare($0, cloudHasCosts: pulled.costs != nil) }
            if staff {
                try await sendForApproval(queue, client, token, batch: batch, seq: seq, device: cfg.deviceId)
            } else if TwoWay.isEmpty(batch) {
                try await ownerExtras(client, token)
            } else {
                let expected = try await queue.read { try TwoWay.cursor($0) }
                let answer = try await CloudAccount.send(client, token, device: cfg.deviceId, expected: expected, batch: batch)
                if (answer["ok"] as? Bool) == true {
                    let rev = (answer["max_rev"] as? NSNumber)?.intValue ?? expected
                    originalsDue = true  // what was just sent may be a new order with its file
                    try await queue.write { try TwoWay.finish($0, seq: seq, maxRev: rev, hold: hold) }
                    try await ownerExtras(client, token)
                } else {  // someone wrote in between: pull again
                    busy = false
                    if tries > 1 { await run(tries: tries - 1) }
                    return
                }
            }
            if !staff && !closing { await fetchMissingOriginals(queue, client, token) }
            await finished()
        } catch {
            await failed(error)
        }
    }

    /// The stored copies behind 'Mở file gốc' that this Mac lacks (signed in for the first time, or the app was removed:
    /// the shared data came down, the files did not; user, 21/11/2026), downloaded from the owner's backups once per run,
    /// at most originalsSeconds a round (the rest next round). Python main_window._fetch_copies.
    private func fetchMissingOriginals(_ queue: DatabaseQueue, _ client: CloudClient, _ token: String) async {
        guard !originalsDone, let folders = model?.folders else { return }
        let names = (try? await queue.read { try Deliveries.missingOriginals($0, folders) }) ?? []
        if names.isEmpty { originalsDone = true; return }
        let (got, failed) = await CloudBackup.fetchNamed(folders.originals, client, token, names, maxSeconds: Self.originalsSeconds)
        ActivityLog.write("cloud", "originals fetched: \(got) downloaded, \(failed) not found, \(names.count - got - failed) next round")
        if got + failed == names.count { originalsDone = true }  // the ones the cloud lacks are not asked again this run
        if got > 0, let model, await model.settleCurrencies() { model.changed() }  // the files that came say the currency
    }

    /// 'Mở file gốc' / 'Tải file gốc từ Cloud': the chosen files (<hash>.xlsx), with progress. nil: the cloud could not
    /// be reached.
    func downloadOriginals(_ names: [String], progress: @escaping @MainActor (Int, Int, String) -> Void) async -> OriginalsDownload? {
        guard let folders = model?.folders else { return nil }
        do {
            guard let (client, token) = try await CloudAccount.session(timeout: 15) else { return nil }
            let result = try await CloudBackup.downloadOriginals(folders.originals, client, token, names, progress: progress)
            ActivityLog.write("cloud", "originals asked: \(result.got.count) downloaded, \(result.absent.count) not on cloud, \(result.failed.count) failed")
            return result
        } catch {
            ActivityLog.write("error", "original download: \(error)")
            return nil
        }
    }

    /// The original files behind 'Mở file gốc' go to the cloud as soon as their orders do (user, 27/11/2026: they went
    /// only on 'Đồng bộ ngay', so an order made on a machine left open all day had no file for the others). Beside the
    /// round: it never holds up the sync. Python SyncRunner._send_originals.
    private func sendOriginals(_ client: CloudClient, _ token: String) {
        guard originalsDue, !sendingOriginals, let originals = model?.folders?.originals else { return }
        originalsDue = false
        sendingOriginals = true
        Task { @MainActor in
            defer { sendingOriginals = false }
            do {
                let (sent, left) = try await CloudBackup.uploadOriginals(originals, client, token, maxSeconds: Self.originalsSeconds)
                if left > 0 { originalsDue = true }
                originalsError = ""
                if sent > 0 || left > 0 { ActivityLog.write("cloud", "originals: \(sent) uploaded, \(left) left for next time") }
            } catch {
                originalsDue = true  // again after the next round
                let text = "\(error)"
                if text != originalsError { ActivityLog.write("error", "cloud originals: \(text)") }
                originalsError = text
            }
        }
    }

    private func sendForApproval(_ queue: DatabaseQueue, _ client: CloudClient, _ token: String,
                                 batch: [String: [CloudRow]], seq: Int, device: String) async throws {
        try await queue.write { try CloudApproval.forgetAnswerIfIdle($0) }
        guard try await queue.read({ try CloudApproval.needsSending($0, batch) }) else { return }
        let (base, summary): (Int, [[String: Any]]) = try await queue.read { (try TwoWay.cursor($0), try CloudApproval.summarize($0, batch)) }
        let answer = try await CloudApproval.send(client, token, device: device, baseRev: base, batch: batch, summary: summary)
        try await queue.write { try CloudApproval.sent($0, batch: batch, seq: seq, answer: answer) }
    }

    /// The owner's machine, after a round: the web requests whose documents are now on the cloud are confirmed (or
    /// forgotten when undone), the ones recorded and then lost go back to pending, then the staff and web requests waiting.
    private func ownerExtras(_ client: CloudClient, _ token: String) async throws {
        if !closing { sendOriginals(client, token) }  // quitting: flushBeforeQuit sends them and waits
        if let queue = model?.queue {
            do {
                // a request is shown as recorded only once its document is on the cloud (nothing left to send)
                let waiting = try await queue.read { try TwoWay.queuedCount($0) }
                if waiting == 0 { try await WebInbox.finishApplied(queue, client, token) }
                try await WebInbox.reconcileApplied(queue, client, token)
            } catch {
                ActivityLog.write("error", "web requests confirm: \(error)")
            }
        }
        if closing { return }  // nothing is shown any more
        do {
            staffRequests = try await CloudApproval.pending(client, token)
        } catch {
            ActivityLog.write("error", "staff requests: \(error)")
        }
        await fetchWeb(client, token)
    }

    private func fetchWeb(_ client: CloudClient, _ token: String) async {
        guard let queue = model?.queue else { return }
        do {
            let seen = try await queue.read { try WebInbox.appliedMap($0) }
            webRequests = try await WebInbox.fetchPending(client, token, seen: seen)
        } catch {
            ActivityLog.write("error", "web requests: \(error)")
        }
    }

    private func finished() async {
        busy = false
        lastOk = Date()
        lastError = ""
        signedOut = false
        if !closing, let queue = model?.queue, let folder = model?.workFolder?.backups {
            // once a day, a full copy of the shared data as it now is (also for an app left open for days)
            do {
                try Backups.daily(queue, folder: folder, prefix: Backups.sharedPrefix)
            } catch {
                ActivityLog.write("error", "daily copy of the shared data: \(error)")
            }
        }
        await refreshState()
    }

    private func tell(_ merged: Merged) {
        var lines = merged.renamed.map { t("sync.renamed", ["old": $0.old, "new": $0.new]) }
        lines += merged.separated.map { t("sync.separated", ["code": $0]) }
        if merged.duplicates > 0 { lines.append(t("sync.duplicates", ["n": String(merged.duplicates)])) }
        if !merged.conflicts.isEmpty { lines.append(t("sync.new_conflicts", ["n": String(merged.conflicts.count)])) }
        if !lines.isEmpty {
            ActivityLog.write("cloud", lines.joined(separator: "; "))
            let text = lines.joined(separator: "\n")
            if !closing { UI.later { UI.info(text) } }
        }
    }

    // ---- the buttons of the Cloud tab

    /// "Đồng bộ ngay": a round now; on the owner's machine also the full backup (and kept notes) in Storage.
    func syncNow() async {
        guard let model, model.live, let queue = model.queue else { UI.error(Texts.noLive); return }
        guard let cfg = CloudConfig.load(), cfg.hasSavedSession else { UI.error(t("cloud.need_password")); return }
        if timer == nil { start() }
        let first = await linkIfNeeded(queue, cfg)
        if !first { return }
        await run(tries: 3)
        if cfg.isStaff { UI.info(t("cloud.sync_started")); return }
        do {
            guard let (client, token) = try await CloudAccount.session(timeout: 30) else { return }
            try await backUp(queue, cfg, client, token)
            // sendOriginals may be sending already (a second sender would only get "duplicate" for its files)
            if !sendingOriginals, let originals = model.folders?.originals {
                sendingOriginals = true
                defer { sendingOriginals = false }
                let (sent, left) = try await CloudBackup.uploadOriginals(originals, client, token, maxSeconds: Self.originalsSeconds)
                if sent > 0 || left > 0 { ActivityLog.write("cloud", "originals: \(sent) uploaded, \(left) left for next time") }
            }
            await refreshState()
            UI.info(t("cloud.push_ok"))
        } catch {
            UI.error(t("cloud.backup_failed", ["reason": (error as? CloudError)?.message ?? "\(error)"]))
        }
    }

    nonisolated static func iso(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f.string(from: date)
    }

    /// Join the shared data once per machine. False when the user declined or nothing could be joined.
    private func linkIfNeeded(_ queue: DatabaseQueue, _ cfg: CloudConfig) async -> Bool {
        do {
            let session = try await CloudAccount.resume(timeout: 20)
            guard let backups = model?.workFolder?.backups else { return false }
            let result = try await CloudAccount.link(queue, backups: backups, session) {
                await MainActor.run { UI.ask(t("login.confirm_adopt")) }
            }
            switch result {
            case .refused: return false
            case .emptyCloud: UI.info(t("login.empty_cloud")); return false
            default: model?.changed(); return true
            }
        } catch {
            UI.error((error as? CloudError)?.message ?? "\(error)")
            return false
        }
    }

    /// What signing in leads to (app.sign_in_and_link): stay on the login with the reason in red, quit the app (the
    /// message was shown already), or open the window, after a first round when the machine has just joined.
    enum Joined: Equatable { case problem(String), quit, ready(firstRound: Bool) }

    /// Sign in with the account typed in the login window (login_dialog.py), then join the shared data.
    func signIn(user: String, password: String, url: String, key: String) async -> Joined {
        guard let model, model.live, let queue = model.queue else { return .problem(Texts.noLive) }
        // read before signing in, which writes the new account into config.json (app.sign_in_and_link)
        let previousUser = CloudConfig.load()?.user ?? ""
        let queuedBefore: Int = (try? await queue.read { db -> Int in
            guard try Replica.enabled(db) else { return 0 }
            return try TwoWay.queuedCount(db)
        }) ?? 0
        let session: CloudSession
        do {
            session = try await CloudAccount.signIn(username: user, password: password, url: url, key: key)
        } catch {
            return .problem((error as? CloudError)?.message ?? "\(error)")
        }
        return await join(session, previousUser: previousUser, queuedBefore: queuedBefore)
    }

    /// app.sign_in_and_link once there is a session: changes another account left here are never sent under this one
    /// (dropped only when the user says so, else signed out and the app quits); the machine joins the shared data; an
    /// empty cloud on a staff machine or a refused takeover quits, as in the Python app.
    func join(_ session: CloudSession, previousUser: String, queuedBefore: Int) async -> Joined {
        guard let model, model.live, let queue = model.queue, let backups = model.workFolder?.backups else {
            return .problem(Texts.noLive)
        }
        let current = CloudConfig.load()?.user ?? ""
        ActivityLog.write("start", "signed in as \(current) (\(session.role))")
        var firstRound = false
        if queuedBefore > 0 && !previousUser.isEmpty && previousUser != current {
            let text = t("login.other_queue", ["n": String(queuedBefore), "user": previousUser])
            guard Self.dropOtherQueue(text) else {
                try? CloudAccount.signOut()
                return .quit
            }
            do {
                _ = try Backups.named(queue, folder: backups, label: "truoc-bo-thay-doi-tai-khoan-khac")
                try await queue.write { try CloudApproval.discard($0) }
            } catch {
                try? CloudAccount.signOut()
                UI.error(UI.message(error))
                return .quit
            }
            firstRound = true
        }
        let linked: CloudAccount.Link
        do {
            linked = try await CloudAccount.link(queue, backups: backups, session) {
                await MainActor.run { UI.ask(t("login.confirm_adopt")) }
            }
        } catch {
            UI.error((error as? CloudError)?.message ?? "\(error)")
            return .quit
        }
        switch linked {
        case .emptyCloud: UI.info(t("login.empty_cloud")); return .quit
        case .refused: UI.info(t("login.refused")); return .quit
        case .uploaded, .adopted: firstRound = true
        case .already: break
        }
        ActivityLog.write("cloud", "shared data: \(linked)")
        signedOut = false
        lastError = ""
        return .ready(firstRound: firstRound)
    }

    /// The first round right after joining, before the window scans the notes folder: the notes must find their
    /// documents. The reason when it failed (the app then quits, as the Python app does).
    func firstRound() async -> String? {
        active = true
        await run(tries: 3)
        return lastError.isEmpty ? nil : lastError
    }

    /// Đăng xuất (cloud_tab.sign_out): asked first (changes not on the cloud yet are named), then the app quits; the
    /// next start opens on the login.
    func signOut() {
        guard let model, let queue = model.queue else { return }
        let queued = (try? queue.read { try TwoWay.queuedCount($0) }) ?? 0
        let extra = queued > 0 ? t("login.queued_warning", ["n": String(queued)]) : ""
        if !UI.ask(t("login.confirm_sign_out", ["queued": extra])) { return }
        ActivityLog.write("click", "sign_out")
        do { try CloudAccount.signOut() } catch { UI.error((error as? CloudError)?.message ?? "\(error)"); return }
        UI.info(t("login.signed_out"))
        UI.quit()
    }

    /// login.other_queue: true when the user chose «Bỏ các thay đổi đó»; the safe answer is the default one.
    private static func dropOtherQueue(_ text: String) -> Bool {
        let alert = NSAlert()
        alert.messageText = t("app.name")
        alert.informativeText = text
        alert.alertStyle = .warning
        alert.addButton(withTitle: t("btn.cancel"))
        alert.addButton(withTitle: t("login.other_queue_drop"))
        let drop = alert.runModal() == .alertSecondButtonReturn
        ActivityLog.write("ask", "other account's changes → \(drop ? "drop" : "keep")")
        return drop
    }

    /// Cài đặt → Cloud → Gửi nhật ký sử dụng (cloud_tab.set_send_logs)
    func setSendLogs(_ on: Bool) {
        ActivityLog.write("click", "send_logs \(on ? "on" : "off")")
        do { try CloudConfig.saveSendLogs(on) } catch { UI.error(UI.message(error)) }
    }

    static func shown(_ date: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "dd/MM/yyyy HH:mm"
        return f.string(from: date)
    }

    private static func text(_ error: Error) -> String {
        if let e = error as? CloudError { return e.message }
        if let e = error as? CloudAdmin.NotReady { return e.message }
        return UI.message(error)
    }

    /// Cài đặt → Cloud → Khôi phục từ Cloud… (cloud_tab.restore_from_cloud): the owner picks a full backup kept on the
    /// cloud; it is downloaded and checked, the current data is backed up, then
    /// - shared data (shared_admin.replace_shared_data): asked once more, the cloud takes the backup first in one push,
    ///   only then is the file on this computer replaced;
    /// - data of this machine only: the file is replaced, as restoring a local backup.
    /// Afterwards the kept delivery notes this machine lacks are downloaded. ⚠ Not run against a real Cloud yet.
    func restoreFromCloud() async {
        ActivityLog.write("click", "cloud_restore")
        guard let model, model.live, let queue = model.queue, let backups = model.workFolder?.backups,
              let cfg = CloudConfig.load() else { UI.error(Texts.noLive); return }
        if cfg.isStaff { UI.error(t("staff.not_for_staff")); return }
        let client: CloudClient, token: String
        do {
            guard let pair = try await CloudAccount.session(timeout: 30) else { UI.error(t("admin.need_cloud")); return }
            client = pair.0
            token = pair.1
        } catch {
            UI.error(Self.text(error))
            return
        }
        let items: [CloudBackupItem]
        do { items = try await CloudBackup.listBackups(client, token) } catch { UI.error(Self.text(error)); return }
        if items.isEmpty { UI.info(t("cloud.restore_none")); return }
        guard let chosen = CloudScreens.pickBackup(items) else { return }
        if !UI.ask(t("cloud.restore_confirm", ["device": chosen.device, "at": Self.shown(chosen.at)])) { return }
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("dibekho-cloud-restore-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let shared: Bool
        do {
            shared = try await queue.read { try Replica.enabled($0) }
        } catch {  // never taken for data of this machine only
            UI.error(Self.text(error))
            return
        }
        if shared {
            let deviceName = cfg.deviceName
            let replaced = await replaceShared(model, queue, cfg, backups, what: t("admin.what_restore")) { client, token in
                let path = try await CloudBackup.fetch(client, token, name: chosen.name, into: tmp)
                let new = try DatabaseQueue(path: path.path, configuration: Store.configuration())
                try await new.write { try CloudBackup.afterRestore($0, deviceName: deviceName, chosen) }
                try new.close()
                return path
            }
            guard replaced else { return }
        } else {
            do {
                let unpushed = try await queue.read { try CloudBackup.hasUnpushed($0) }
                if unpushed && !UI.ask(t("cloud.restore_unpushed")) { return }
                let path = try await CloudBackup.fetch(client, token, name: chosen.name, into: tmp)
                _ = try Backups.named(queue, folder: backups, label: "truoc-khoi-phuc-cloud")
                ActivityLog.write("data", "restore")
                try Reset.restore(queue, from: path)
                try await queue.write { try CloudBackup.afterRestore($0, deviceName: cfg.deviceName, chosen) }
            } catch {
                UI.error(Self.text(error))
                return
            }
        }
        model.changed()
        await refreshState()
        // the kept delivery notes come back too (Mở file gốc / Khôi phục file); one that fails is only reported
        var failed = 0
        if let originals = model.folders?.originals {
            let (got, missed) = await CloudBackup.fetchOriginals(originals, client, token)
            if got > 0 { ActivityLog.write("cloud", "originals downloaded after restore: \(got)") }
            failed = missed
        }
        UI.info(t("cloud.restored") + (failed > 0 ? "\n\n" + t("cloud.originals_failed", ["n": String(failed)]) : ""))
    }

    /// Cần xử lý → Nhập dữ liệu on shared data: the cloud takes the package first (pending_page.import_package).
    func replaceWithPackage(_ package: URL, _ folders: ShopFolders) async -> Bool {
        guard let model, model.live, let queue = model.queue, let backups = model.workFolder?.backups,
              let cfg = CloudConfig.load() else { UI.error(Texts.noLive); return false }
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("dibekho-package-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let replaced = await replaceShared(model, queue, cfg, backups, what: t("admin.what_package")) { _, _ in
            try Transfer.build(folders, package, into: tmp)
        }
        if replaced { await refreshState() }
        return replaced
    }

    /// shared_admin.replace_shared_data: build makes the new database as a separate file. True when the shared data was
    /// replaced (also when only the file on this computer could not be replaced: the next sync brings the cloud's data
    /// here). Meanwhile nothing is written or scanned (AppModel.replacing): the Python app is blocked there, here the
    /// window would stay usable and what was typed would be lost.
    private func replaceShared(_ model: AppModel, _ queue: DatabaseQueue, _ cfg: CloudConfig, _ backups: URL, what: String,
                               build: (CloudClient, String) async throws -> URL) async -> Bool {
        if cfg.isStaff { UI.error(t("staff.not_for_staff")); return false }
        if !UI.ask(t("admin.confirm", ["what": what])) { return false }
        if busy || model.scanning || model.replacing { UI.error(t("admin.busy")); return false }
        busy = true  // no background round meanwhile
        model.replacing = true
        defer {
            busy = false
            model.replacing = false
        }
        var onCloud = false
        do {
            try await queue.read { try CloudAdmin.checkReady($0) }
            guard let (client, token) = try await CloudAccount.session(timeout: 30) else {
                UI.error(t("admin.need_cloud"))
                return false
            }
            _ = try Backups.named(queue, folder: backups, label: "truoc-thay-du-lieu-chung")
            let path = try await build(client, token)
            try await CloudAdmin.replaceShared(queue, newPath: path, client, token, device: cfg.deviceId)
            onCloud = true
            ActivityLog.write("data", "shared data replaced: \(what)")
            try Reset.restore(queue, from: path)
            model.onlineReturnDraft = nil
            model.receiptDraft = nil  // its products and customer were those of the old data
            try? await queue.write { try Meta.touch($0) }  // ctx.reopen: the next quit puts a full backup on the cloud
        } catch let error as CloudAdmin.NotReady {
            UI.error(error.message)
            return false
        } catch let error as CloudError where !onCloud {
            UI.error(error.message)
            return false
        } catch {
            // a broken backup: the cloud and this computer are unchanged; once the cloud holds the new data, the next
            // sync brings it here even if replacing the file failed
            ActivityLog.write("error", "replacing shared data: \(error)")
            UI.error(t(onCloud ? "admin.local_failed" : "admin.failed", ["error": Self.text(error)]))
            return onCloud
        }
        return true
    }

    func resolve(_ conflict: CloudConflict, keepMine: Bool) async {
        guard let queue = model?.queue else { return }
        do {
            try await queue.write { try TwoWay.resolve($0, conflict, keepMine: keepMine) }
            model?.changed()
            if keepMine { schedule(after: 1) }
            await refreshState()
        } catch { UI.error(UI.message(error)) }
    }

    /// A staff machine gives its unapproved changes up and takes the shared data again.
    func discard() async {
        guard let model, let queue = model.queue, let backups = model.workFolder?.backups else { return }
        let n = (try? await queue.read { try TwoWay.queuedCount($0) }) ?? 0
        if n == 0 || !UI.ask(t("staff.confirm_discard", ["n": String(n)])) { return }
        if busy { UI.error(t("admin.busy")); return }
        do {
            _ = try Backups.named(queue, folder: backups, label: "truoc-bo-thay-doi-chua-duyet")
            try await queue.write { try CloudApproval.discard($0) }
            if let cfg = CloudConfig.load(), let (client, token) = try? await CloudAccount.session(timeout: 15) {
                try? await CloudApproval.cancel(client, token, device: cfg.deviceId)
            }
            model.changed()
            round()
        } catch { UI.error(UI.message(error)) }
    }

    /// The owner approves or refuses a staff request (the owner's machine). The documents arrive through the next round.
    func decide(_ item: [String: Any], approve: Bool, reason: String = "") async {
        guard let id = item["id"] as? String else { return }
        do {
            guard let (client, token) = try await CloudAccount.session(timeout: 30) else { return }
            let answer = try await CloudApproval.decide(client, token, id: id, approve: approve, reason: reason)
            if (answer["ok"] as? Bool) != true {
                UI.info(t((answer["reason"] as? String) == "stale" ? "staff.stale" : "staff.gone"))
            } else if approve {
                UI.info(t("staff.approved"))
            }
            staffRequests = try await CloudApproval.pending(client, token)
            round()
        } catch { UI.error((error as? CloudError)?.message ?? "\(error)") }
    }

    // ---- web requests (the owner's machine): the screens ask first, these do the work

    private func forget(_ item: WebRequest) { webRequests.removeAll { $0.id == item.id } }

    /// What the owner reads before approving a receipt; the reasons it cannot be applied come back as the failure.
    func webReceiptText(_ item: WebRequest) -> Result<String, WriteError> {
        let read = model?.read { db -> (String, [String], String, String) in
            let (data, errors) = try WebInbox.receiptInput(db, item.payload)
            var source = data.supplierName
            if data.source == Receipts.customerReturn {  // goods a customer sent back: say who
                var name = data.customerName
                if name.isEmpty, let id = data.customerId {
                    name = try String.fetchOne(db, sql: "SELECT name FROM customers WHERE id = ?", arguments: [id]) ?? ""
                }
                let order = data.refCode.isEmpty ? "" : " · \(t("receipt_form.order")) \(data.refCode)"
                source = t("receipt_form.source_return") + ": " + name + order
            }
            let lines = try WebInbox.describe(db, item)
            return (data.date, errors, source, lines)
        }
        guard let r = read else { return .failure(WriteError(Texts.noLive)) }
        if !r.1.isEmpty { return .failure(WriteError(r.1.joined(separator: " "))) }
        return .success(t("pending.web_confirm", ["date": Format.date(r.0), "source": r.2, "lines": r.3]))
    }

    func webCount(_ item: WebRequest) -> (day: String, place: Int64, problems: [String], rows: [CountLine])? {
        model?.read { db -> (day: String, place: Int64, problems: [String], rows: [CountLine]) in
            let (day, place, _, problems) = try WebInbox.checkCount(db, item)
            let rows = try WebInbox.countPreview(db, item)
            return (day, place, problems, rows)
        }
    }

    func approveWeb(_ item: WebRequest) async {
        guard let model, let queue = model.queue, let folders = model.folders, model.writable else { UI.error(Texts.notOpen); return }
        ActivityLog.write("click", "web_request \(item.kind)")
        do {
            switch item.kind {
            case WebInbox.receipt:
                _ = try WebInbox.applyReceipt(queue, folders, item)
            case WebInbox.deliveryFile:
                guard let (client, token) = try await CloudAccount.session(timeout: 30) else { UI.error(t("cloud.need_password")); return }
                let result = try await WebInbox.applyDelivery(queue, folders, client, token, item)
                if result.placed == nil { UI.info(t("web.file_already", ["status": result.status ?? ""])) }
            default:
                _ = try WebInbox.applyCount(queue, item)
            }
            forget(item)
            model.changed()
            if item.kind == WebInbox.deliveryFile { model.rescan(quiet: true) }
        } catch { UI.error(UI.message(error)) }
    }

    /// End of day: every receipt and delivery file in one go (counts are approved one by one).
    func approveAllWeb() async {
        guard let model, let queue = model.queue, let folders = model.folders, model.writable else { UI.error(Texts.notOpen); return }
        let todo = webRequests.filter { $0.kind != WebInbox.stockCount }
        var failed: [String] = []
        var session: (CloudClient, String)?
        for item in todo {
            do {
                if item.kind == WebInbox.receipt {
                    _ = try WebInbox.applyReceipt(queue, folders, item)
                } else {
                    if session == nil { session = try await CloudAccount.session(timeout: 30) }
                    guard let (client, token) = session else { throw CloudError(t("cloud.need_password")) }
                    _ = try await WebInbox.applyDelivery(queue, folders, client, token, item)
                }
                forget(item)
            } catch {
                failed.append("• \(Self.webKind(item.kind)) · \(Self.webDetail(item)): \(UI.message(error))")
            }
        }
        model.changed()
        model.rescan(quiet: true)
        if !failed.isEmpty { UI.error(t("web.apply_all_failed", ["n": String(failed.count), "list": failed.joined(separator: "\n")])) }
    }

    func rejectWeb(_ item: WebRequest) async {
        do {
            guard let (client, token) = try await CloudAccount.session(timeout: 30) else { UI.error(t("cloud.need_password")); return }
            try await WebInbox.reject(client, token, item)
            ActivityLog.write("action", "web_inbox_rejected")
            forget(item)
        } catch { UI.error(UI.message(error)) }
    }

    /// web.kind_receipt / web.kind_delivery_file / web.kind_stock_count
    static func webKind(_ kind: String) -> String { t("web.kind_\(kind)") }

    /// web_requests.WebRequestsPanel.detail
    static func webDetail(_ item: WebRequest) -> String {
        let p = item.payload
        func text(_ k: String) -> String { (p[k] as? String) ?? "" }
        let n = String(((p["lines"] as? [Any]) ?? []).count)
        switch item.kind {
        case WebInbox.receipt:
            return t("web.detail_receipt", ["date": Format.date(text("doc_date")), "source": text("supplier_name"), "n": n])
        case WebInbox.deliveryFile:
            let size = (p["size"] as? NSNumber)?.intValue ?? 0
            return t("web.detail_file", ["name": text("file_name"), "kb": String(max(1, Int((Double(size) / 1024).rounded())))])
        default:
            let place = UI.locationName((p["location_id"] as? NSNumber)?.int64Value)
            return t("web.detail_count", ["date": Format.date(text("count_date")), "place": place, "n": n])
        }
    }
}
