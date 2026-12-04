import DiBeKhoCore
import SwiftUI

/// «Ghim cột:» over a table (ui/common.PinBar): Mã and the two names, the first three columns. The ticks are one
/// string ("code,name,zh") each screen keeps on this Mac.
struct PinTicks: View {
    @Binding var pins: String
    /// the boxes shown; nil: all three (Kiểm kê has no Mã column since 04/12/2026: only the two names)
    var only: [String]? = nil

    private static let choices: [(key: String, column: Int, label: String)] = [
        ("code", 0, "col.code"), ("name", 1, "stock.pin_name"), ("zh", 2, "col.name_zh")]

    /// the columns of the table the ticks stand for; at: where each one is when not the first three in this order
    /// (Kiểm kê: the two names first, Mã near the end, 04/12/2026)
    static func columns(_ pins: String, at: [String: Int] = [:]) -> [Int] {
        let chosen = pins.split(separator: ",").map(String.init)
        return choices.filter { chosen.contains($0.key) }.map { at[$0.key] ?? $0.column }.sorted()
    }

    var body: some View {
        HStack {
            Text(t("stock.pin"))
            ForEach(Self.choices.filter { only?.contains($0.key) ?? true }, id: \.key) { choice in Toggle(t(choice.label), isOn: binding(choice.key)) }
        }
        .help(t("stock.pin_tip"))
    }

    private func binding(_ key: String) -> Binding<Bool> {
        Binding(get: { pins.split(separator: ",").map(String.init).contains(key) }, set: { on in
            var chosen = Set(pins.split(separator: ",").map(String.init))
            if on { chosen.insert(key) } else { chosen.remove(key) }
            pins = Self.choices.map(\.key).filter { chosen.contains($0) }.joined(separator: ",")
        })
    }
}
