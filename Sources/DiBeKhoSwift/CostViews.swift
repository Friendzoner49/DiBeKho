import DiBeKhoCore
import SwiftUI

/// ui/cost_switch.py: the import prices are the owner's, seen in ₫ | ¥ | $ at today's rate; the ₫ | ¥ switch at the
/// bottom left (sales) is something else. The choices live in the app's own preferences.
enum CostPrefs {
    static let signs = ["VND": "₫", "CNY": "¥", "USD": "$"]
    /// prices on screen are converted: the currency switch keeps the rate fresh and redraws
    static var rateWanted = false
    static var rateAsked = Date.distantPast

    static var shown: Bool {
        let role = CloudConfig.load()?.role ?? ""
        return role.isEmpty || role == "desktop"
    }

    static var view: String {
        get {
            let value = UserDefaults.standard.string(forKey: "cost_view") ?? "VND"
            return Costs.currencies.contains(value) ? value : "VND"
        }
        set { UserDefaults.standard.set(newValue, forKey: "cost_view") }
    }

    /// the currency the last receipt was typed in
    static var typed: String {
        get {
            let value = UserDefaults.standard.string(forKey: "cost_currency") ?? "VND"
            return Costs.currencies.contains(value) ? value : "VND"
        }
        set { UserDefaults.standard.set(newValue, forKey: "cost_currency") }
    }

    static func text(_ sums: [String: Double]) -> String { FX.costText(sums, view, FX.rate) }

    static func cell(_ value: Double?, _ currency: String) -> String {
        value.map { text([currency: $0]) } ?? "—"
    }

    static func total(_ key: String, _ money: Costs.Money, unpriced: String = "cost.unpriced") -> String {
        var out = t(key, ["total": text(money.sums)])
        if money.unpriced > 0 { out += " · " + t(unpriced, ["count": String(money.unpriced)]) }
        return out
    }

    static func name(_ currency: String) -> String { t("cost.currency_\(currency.lowercased())") }

    /// "1 $ = 25.357 ₫ · … · tỷ giá lúc 09:00 29/11" for what has to be converted; asks for a rate when needed.
    static func rateText(_ used: Set<String>) -> String {
        let chosen = view
        var needed: Set<String> = []
        if !used.subtracting([chosen]).isEmpty { needed = used.union([chosen]).subtracting(["VND"]) }
        if needed.isEmpty { return "" }
        rateWanted = true
        let rate = FX.rate
        let missing = needed.contains { rate?.vndPer($0) == nil }
        // once a minute at most: the answer redraws the screen, which comes back here
        if (missing || !FX.isFresh(rate)) && Date().timeIntervalSince(rateAsked) > 60 {
            rateAsked = Date()
            Task { @MainActor in CurrencyModel.shared?.refresh() }
        }
        var parts: [String] = []
        for currency in ["USD", "CNY"] where needed.contains(currency) {
            if let value = rate?.vndPer(currency) { parts.append("1 \(signs[currency]!) = \(Format.dong(value)) ₫") }
        }
        guard !parts.isEmpty, let rate else { return t("cost.no_rate") }
        let f = DateFormatter()
        f.dateFormat = "HH:mm dd/MM"
        parts.append(t("cost.rate_time", ["when": f.string(from: rate.updated)]))
        return parts.joined(separator: " · ")
    }
}

/// A row of currency buttons (the import prices' view, and the currency a receipt is typed in). Plain buttons: a
/// SwiftUI menu in a modal window does not answer on every macOS.
struct CurrencyButtons: View {
    let selected: String
    let choose: (String) -> Void

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Costs.currencies, id: \.self) { code in
                Button { choose(code) } label: {
                    Text(CostPrefs.signs[code]!).bold(code == selected).frame(width: 44, height: 24 * UI.scale)
                        .background(RoundedRectangle(cornerRadius: 5).fill(code == selected ? Color.primary.opacity(0.18) : Color.clear))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(Color.primary.opacity(0.25)))
                }
                .buttonStyle(.plain).help(CostPrefs.name(code))
            }
        }
    }
}

/// "Xem giá nhập bằng: ₫ | ¥ | $" with the rate used.
struct CostSwitch: View {
    @ObservedObject var model: AppModel
    /// the currencies of the prices on screen
    let used: Set<String>

    var body: some View {
        HStack(spacing: 8) {
            Text(t("cost.view"))
            CurrencyButtons(selected: CostPrefs.view) { code in
                CostPrefs.view = code
                model.changed()
            }
            Text(CostPrefs.rateText(used)).font(.caption).foregroundColor(.secondary)
            Spacer()
        }
    }
}
