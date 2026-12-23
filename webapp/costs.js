/* DiBeKho web: import prices (gia nhap) -- the same rules as core/costs.py and core/fx.py (cost_text);
   tests/test_web_costs.py keeps them identical. data.costs = the receipt_costs rows (the owner only: cloud 025).
   Nothing here writes. */
(function (root) {
  "use strict";
  const CURRENCIES = ["VND", "CNY", "USD"];

  function index(data) {
    const lines = new Map(), rows = new Map();
    for (const l of data.lines) { if (!lines.has(l.document_id)) lines.set(l.document_id, []); lines.get(l.document_id).push(l); }
    for (const list of lines.values()) list.sort((a, b) => a.line_no - b.line_no);
    for (const c of data.costs || []) {  // the newest row of a line wins
      const was = rows.get(c.line_id);
      if (!was || Number(c.rev || 0) >= Number(was.rev || 0)) rows.set(c.line_id, c);
    }
    return { docs: data.documents, lines, rows };
  }

  function own(ix, docId) {
    const out = new Map();
    for (const l of ix.lines.get(docId) || []) {
      const c = ix.rows.get(l.id);
      if (c) out.set(l.id, { cost: c.unit_cost === null || c.unit_cost === undefined ? null : c.unit_cost, currency: c.currency });
    }
    return out;
  }

  /** line id -> {cost, currency} of a receipt; those of the version it replaces when it has none of its own. */
  function ofReceipt(ix, doc) {
    const mine = own(ix, doc.id);
    if (mine.size || doc.kind !== "receipt" || !doc.code) return mine;
    const older = ix.docs.filter((d) => d.kind === "receipt" && d.code === doc.code && d.status === "replaced" && d.id !== doc.id)
      .sort((a, b) => String(b.closed_at || "").localeCompare(String(a.closed_at || "")) || String(b.created_at).localeCompare(String(a.created_at)));
    for (const d of older) {
      const before = own(ix, d.id);
      if (!before.size) continue;
      const byProduct = new Map();
      for (const l of ix.lines.get(d.id) || []) if (before.has(l.id)) byProduct.set(l.product_id, before.get(l.id));
      return new Map((ix.lines.get(doc.id) || []).filter((l) => byProduct.has(l.product_id)).map((l) => [l.id, byProduct.get(l.product_id)]));
    }
    return mine;
  }

  /** Sent back by a customer, of the shop or of an online order: no import price of its own. */
  const isReturn = (d) => ["return", "online_return"].includes(d.receipt_source);
  const codeNumber = (d) => parseInt(String(d.code || "").slice(2), 10) || 0;

  /** product id -> {cost, currency} of the newest goods-in receipt in force that has one. */
  function latest(ix) {
    const found = new Map();
    const docs = ix.docs.filter((d) => d.kind === "receipt" && d.status === "active" && !isReturn(d))
      .sort((a, b) => b.doc_date.localeCompare(a.doc_date) || codeNumber(b) - codeNumber(a) || String(b.created_at).localeCompare(String(a.created_at)));
    for (const d of docs) {
      const prices = ofReceipt(ix, d);
      for (const l of (ix.lines.get(d.id) || []).slice().reverse()) {
        const p = prices.get(l.id);
        if (p && p.cost !== null && !found.has(l.product_id)) found.set(l.product_id, p);
      }
    }
    return found;
  }

  const amount = (qty, cost) => (cost === null ? null : Math.round(qty * cost * 100) / 100);

  /** {line_id, cost, currency, amount} of each line in line order; a customer's return at the latest prices. */
  function receiptLines(ix, doc, newest) {
    const returned = isReturn(doc);
    const prices = returned ? null : ofReceipt(ix, doc);
    return (ix.lines.get(doc.id) || []).map((l) => {
      const p = (returned ? newest.get(l.product_id) : prices.get(l.id)) || { cost: null, currency: "" };
      return { line_id: l.id, cost: p.cost, currency: p.currency, amount: amount(l.qty, p.cost) };
    });
  }

  /** {sums: {currency: amount}, priced, unpriced} of {amount, currency} values. */
  function total(values) {
    const out = { sums: {}, priced: 0, unpriced: 0 };
    for (const v of values) {
      if (v.amount === null) { out.unpriced++; continue; }
      out.priced++;
      out.sums[v.currency] = (out.sums[v.currency] || 0) + v.amount;
    }
    return out;
  }

  /** rows: {qty, cost, currency}; a negative stock is left out. */
  const stockTotal = (rows) => total(rows.filter((r) => r.qty > 0).map((r) => ({ amount: amount(r.qty, r.cost), currency: r.currency })));

  function vndPer(rate, currency) {
    if (currency === "VND") return 1;
    if (!rate) return null;
    if (currency === "CNY") return rate.vnd_per_cny;
    return rate.usd_per_cny ? rate.vnd_per_cny / rate.usd_per_cny : null;
  }

  function converted(sums, view, rate) {
    let out = 0;
    for (const [currency, value] of Object.entries(sums)) {
      if (currency === view) { out += value; continue; }
      const here = vndPer(rate, currency), there = vndPer(rate, view);
      if (!here || !there) return null;
      out += value * here / there;
    }
    return out;
  }

  function ownText(value, currency, locale = "vi-VN") {
    if (currency === "VND") return Math.round(value).toLocaleString("vi-VN") + " ₫";
    return (currency === "CNY" ? "¥" : "$") + Number(value).toLocaleString(locale, { maximumFractionDigits: 2 });
  }

  function text(sums, view, rate, locale) {
    const have = CURRENCIES.filter((c) => c in sums);
    if (!have.length) return "—";
    const all = converted(sums, view, rate);
    if (all === null) return have.map((c) => ownText(sums[c], c, locale)).join(" + ");
    return (have.length === 1 && have[0] === view ? "" : "≈ ") + ownText(all, view, locale);
  }

  /** A typed price like the app's box: '.' or ',' is the decimal point, two decimals, no thousands separator.
      "" -> null; NaN = not a price. */
  function parsePrice(raw) {
    const s = String(raw ?? "").normalize("NFKC").trim();
    if (!s) return null;
    return /^([0-9]+([.,][0-9]{0,2})?|[.,][0-9]{1,2})$/.test(s) ? Number(s.replace(",", ".")) : NaN;
  }

  const api = { CURRENCIES, index, ofReceipt, latest, receiptLines, total, stockTotal, vndPer, converted, ownText, text, parsePrice };
  root.DibeCosts = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
