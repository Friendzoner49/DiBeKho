import Foundation

/// Python core/changes and ui/common.changes_text: what an edit changes on a note, shown before it is saved. Compares
/// texts as the form shows them, so it knows nothing of databases or windows.
public enum Changes {
    /// One text of a note: what it is, how it is shown ("" = nothing there).
    public struct Field: Equatable {
        public let what: String
        public let text: String
        public init(_ what: String, _ text: String) {
            self.what = what
            self.text = text
        }
    }

    /// One line of a note. key: which product it is; fields: the same order in the old and the new note.
    public struct Item: Equatable {
        public let key: String
        public let name: String
        public let fields: [Field]
        public init(_ key: String, _ name: String, _ fields: [Field]) {
            self.key = key
            self.name = name
            self.fields = fields
        }
    }

    public struct Difference: Equatable {
        public let what: String
        public let old: String
        public let new: String
        public init(_ what: String, _ old: String, _ new: String) {
            self.what = what
            self.old = old
            self.new = new
        }
    }

    public enum Kind: Equatable { case head, changed, added, removed }

    public struct Change: Equatable {
        public let kind: Kind
        /// the product; "" for the head
        public let name: String
        public let fields: [Difference]
        public init(_ kind: Kind, _ name: String, _ fields: [Difference]) {
            self.kind = kind
            self.name = name
            self.fields = fields
        }
    }

    private static func differences(_ old: [Field], _ new: [Field]) -> [Difference] {
        zip(old, new).filter { $0.text != $1.text }.map { Difference($0.what, $0.text, $1.text) }
    }

    /// A product may stand on several lines: the lines that did not change are matched first, the others of the same
    /// product in their order.
    public static func compare(_ oldHead: [Field], _ newHead: [Field], _ oldItems: [Item], _ newItems: [Item]) -> [Change] {
        var out: [Change] = []
        let head = differences(oldHead, newHead)
        if !head.isEmpty { out.append(Change(.head, "", head)) }
        var left = oldItems
        var match: [Int: Item] = [:]
        for same in [true, false] {
            for (i, item) in newItems.enumerated() where match[i] == nil {
                if let found = left.firstIndex(where: { $0.key == item.key && (!same || $0.fields == item.fields) }) {
                    match[i] = left.remove(at: found)
                }
            }
        }
        for (i, item) in newItems.enumerated() {
            if let old = match[i] {
                let fields = differences(old.fields, item.fields)
                if !fields.isEmpty { out.append(Change(.changed, item.name, fields)) }
            } else {
                let fields = item.fields.filter { !$0.text.isEmpty }.map { Difference($0.what, "", $0.text) }
                out.append(Change(.added, item.name, fields))
            }
        }
        for old in left {
            let fields = old.fields.filter { !$0.text.isEmpty }.map { Difference($0.what, $0.text, "") }
            out.append(Change(.removed, old.name, fields))
        }
        return out
    }

    /// The changes in words, for the question before saving.
    public static func text(_ found: [Change]) -> String {
        if found.isEmpty { return t("changes.none") }
        let empty = t("changes.empty")
        var lines = [t("changes.title")]
        for c in found {
            switch c.kind {
            case .added, .removed:
                let parts = c.fields.map { "\($0.what): \($0.new.isEmpty ? $0.old : $0.new)" }
                let start = c.kind == .added ? t("changes.added", ["name": c.name]) : t("changes.removed", ["name": c.name])
                lines.append(parts.isEmpty ? start : start + " — " + parts.joined(separator: ", "))
            case .head, .changed:
                let parts = c.fields.map { f -> String in
                    let (old, new) = (f.old.isEmpty ? empty : f.old, f.new.isEmpty ? empty : f.new)
                    return "\(f.what): \(old) → \(new)"
                }
                if c.name.isEmpty {
                    lines += parts.map { "• " + $0 }
                } else {
                    lines.append("• \(c.name): " + parts.joined(separator: "; "))
                }
            }
        }
        return lines.joined(separator: "\n")
    }

    /// The question before saving an edit: first what it changes, then the whole note.
    public static func question(_ found: [Change], _ whole: String) -> String {
        text(found) + "\n\n" + t("changes.after") + "\n" + whole
    }
}
