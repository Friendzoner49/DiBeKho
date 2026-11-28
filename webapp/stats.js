/* DiBeKho statistics for the web: the same numbers as the app's core/stats.py, computed from the mirror tables.
   Pure functions, no DOM: tests/test_web_stats.py runs this file under node against the Python module, because
   the owner stops trusting both screens the day they disagree.

   data = { products, customers, documents, lines, movements }   (the mirror_* rows; dates are 'YYYY-MM-DD')
   filters = { productIds: [..] | null, categories: [..] | null, customerIds: [..] | null }
   Transfers are neither in nor out; trial use is an adjustment, not a sale; revenue is the goods of ACTIVE
   delivery notes only (fees apart); a line without a price counts nothing. */

(function (root) {
  "use strict";

  const IN_KINDS = ["receipt_in", "receipt_reverse"];
  const OUT_KINDS = ["delivery_out", "delivery_reverse"];
  const ADJ_KINDS = ["count_adjust", "count_reverse", "trial_out", "trial_reverse"];

  const has = (list) => list && list.length > 0;

  function productMatches(p, f) {
    if (has(f.productIds) && !f.productIds.includes(p.id)) return false;
    if (has(f.categories) && !f.categories.includes(p.category)) return false;
    return true;
  }

  function customerMatches(doc, f) {
    return !has(f.customerIds) || f.customerIds.includes(doc.customer_id);
  }

  // ---- periods (the app's day/month/quarter/year ranges and buckets) -------------------------------------------

  const pad = (n) => String(n).padStart(2, "0");
  const iso = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;
  const lastDay = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();

  function monthRange(y, m) { return [iso(y, m, 1), iso(y, m, lastDay(y, m))]; }
  function quarterRange(y, q) {
    const first = 3 * (q - 1) + 1;
    return [iso(y, first, 1), monthRange(y, first + 2)[1]];
  }
  function yearRange(y) { return [iso(y, 1, 1), iso(y, 12, 31)]; }

  function addDays(day, n) {
    const d = new Date(day + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }

  /** by: 'day' | 'month' | 'none'. Labels like the app: dd/mm and mm/yyyy. */
  function buckets(start, end, by) {
    const out = [];
    if (by === "day") {
      for (let d = start; d <= end; d = addDays(d, 1)) out.push({ label: `${d.slice(8, 10)}/${d.slice(5, 7)}`, start: d, end: d });
    } else if (by === "month") {
      let y = Number(start.slice(0, 4)), m = Number(start.slice(5, 7));
      while (iso(y, m, 1) <= end) {
        const [s, e] = monthRange(y, m);
        out.push({ label: `${pad(m)}/${y}`, start: s > start ? s : start, end: e < end ? e : end });
        if (m === 12) { y += 1; m = 1; } else { m += 1; }
      }
    }
    return out;
  }

  // ---- summary -------------------------------------------------------------------------------------------------

  function summary(data, start, end, filters, by) {
    const f = filters || {};
    const docById = new Map(data.documents.map((d) => [d.id, d]));
    const byProduct = new Map();
    for (const m of data.movements) {
      if (!byProduct.has(m.product_id)) byProduct.set(m.product_id, []);
      byProduct.get(m.product_id).push(m);
    }
    const customerFiltered = has(f.customerIds);
    const rows = [];
    for (const p of data.products) {
      if (!productMatches(p, f)) continue;
      const moves = byProduct.get(p.id) || [];
      if (!p.active && moves.length === 0) continue;  // a stopped product shows only if it ever moved
      let opening = 0, qtyIn = 0, qtyOut = 0, adjust = 0;
      for (const m of moves) {
        const inRange = m.occurred_on >= start && m.occurred_on <= end;
        if (m.occurred_on < start) opening += m.qty;
        if (!inRange) continue;
        if (IN_KINDS.includes(m.kind)) qtyIn += m.qty;
        else if (OUT_KINDS.includes(m.kind) && customerMatches(docById.get(m.document_id) || {}, f)) qtyOut -= m.qty;
        else if (ADJ_KINDS.includes(m.kind)) adjust += m.qty;
      }
      rows.push({
        product_id: p.id, code: p.code, name_vi: p.name_vi, name_zh: p.name_zh, spec: p.spec, variant: p.variant,
        unit: p.unit, category: p.category, stock_note: p.stock_note,
        opening: customerFiltered ? null : opening, qty_in: qtyIn, qty_out: qtyOut, adjust,
        closing: customerFiltered ? null : opening + qtyIn - qtyOut + adjust,
        per_bucket: {}, revenue: null, revenue_cny: null, revenue_approx: null,
      });
    }
    const revenue = revenueByProduct(data, start, end, f);
    for (const r of rows) {
      const m = revenue.get(r.product_id);
      if (m) { r.revenue = m.vnd; r.revenue_cny = m.cny; r.revenue_approx = m.approx; }
    }
    let result = customerFiltered ? rows.filter((r) => r.qty_out) : rows;
    if (by && by !== "none" && result.length) fillBuckets(data, result, buckets(start, end, by), f, docById);
    return result;
  }

  /** A receipt of goods a customer sent back: its lines carry the money given back (stats.py, queries.RETURNED). */
  function isReturn(d) { return d.kind === "receipt" && d.receipt_source === "return"; }

  /** A note priced in yuan (documents.currency, app migration 011): its money is never added to the dong. Every sum
      is kept three ways, like core/queries.py: vnd (notes in dong), cny (notes in yuan) and approx (the yuan as dong
      at the rate kept with each note, for "about ..."); null = no priced line of that currency. */
  function isCny(d) { return !!d && d.currency === "CNY"; }
  function addMoney(acc, d, amount) {
    if (isCny(d)) {
      acc.cny = (acc.cny || 0) + amount;
      acc.approx = (acc.approx || 0) + amount * (d.fx_rate || 0);
    } else acc.vnd = (acc.vnd || 0) + amount;
    return acc;
  }
  const noMoney = () => ({ vnd: null, cny: null, approx: null });

  function revenueByProduct(data, start, end, f) {
    const docById = new Map(data.documents.map((d) => [d.id, d]));
    const productById = new Map(data.products.map((p) => [p.id, p]));
    const out = new Map();
    for (const l of data.lines) {
      const d = docById.get(l.document_id), p = productById.get(l.product_id);
      if (!d || !p || (d.kind !== "delivery" && !isReturn(d)) || d.status !== "active") continue;
      if (d.doc_date < start || d.doc_date > end || l.amount === null || l.amount === undefined) continue;
      if (!productMatches(p, f) || !customerMatches(d, f)) continue;
      out.set(l.product_id, addMoney(out.get(l.product_id) || noMoney(), d, isReturn(d) ? -l.amount : l.amount));  // goods sent back come off
    }
    return out;
  }

  function fillBuckets(data, rows, bks, f, docById) {
    const ids = new Set(rows.map((r) => r.product_id));
    const byId = new Map(rows.map((r) => [r.product_id, r]));
    for (const r of rows) for (const b of bks) r.per_bucket[b.label] = [0, 0];
    for (const m of data.movements) {
      if (!ids.has(m.product_id)) continue;
      for (const b of bks) {
        if (m.occurred_on < b.start || m.occurred_on > b.end) continue;
        const cell = byId.get(m.product_id).per_bucket[b.label];
        if (IN_KINDS.includes(m.kind)) cell[0] += m.qty;
        else if (OUT_KINDS.includes(m.kind) && customerMatches(docById.get(m.document_id) || {}, f)) cell[1] -= m.qty;
      }
    }
  }

  // ---- money ---------------------------------------------------------------------------------------------------

  /** Revenue of the period = goods less what customers sent back (total); fees apart (null when products or groups
      are filtered). goods = sold, returned = sent back. These are the notes in dong; goods_cny, fees_cny,
      returned_cny and total_cny are the same of the notes in yuan, approx = total_cny as dong at the notes' rates. */
  function money(data, start, end, filters) {
    const f = filters || {};
    const docById = new Map(data.documents.map((d) => [d.id, d]));
    const productById = new Map(data.products.map((p) => [p.id, p]));
    const orders = new Set(), unpriced = new Set();
    const sold = { vnd: 0, cny: 0, approx: 0 }, back = { vnd: 0, cny: 0, approx: 0 };
    for (const l of data.lines) {
      const d = docById.get(l.document_id), p = productById.get(l.product_id);
      if (!d || !p || d.status !== "active") continue;
      if (d.doc_date < start || d.doc_date > end || !productMatches(p, f) || !customerMatches(d, f)) continue;
      if (isReturn(d)) { addMoney(back, d, l.amount || 0); continue; }
      if (d.kind !== "delivery") continue;
      orders.add(d.id);
      if (l.amount === null || l.amount === undefined) unpriced.add(d.id); else addMoney(sold, d, l.amount);
    }
    let fees = null, feesCny = null;
    if (!has(f.productIds) && !has(f.categories)) {
      fees = 0; feesCny = 0;
      for (const d of data.documents) {
        if (d.kind === "delivery" && d.status === "active" && d.doc_date >= start && d.doc_date <= end &&
            customerMatches(d, f)) { if (isCny(d)) feesCny += d.fee_amount || 0; else fees += d.fee_amount || 0; }
      }
    }
    return { orders: orders.size, goods: sold.vnd, fees, unpriced: unpriced.size, returned: back.vnd, total: sold.vnd - back.vnd,
             goods_cny: sold.cny, fees_cny: feesCny, returned_cny: back.cny, total_cny: sold.cny - back.cny,
             approx: sold.approx - back.approx };
  }

  function topOut(data, start, end, filters, limit) {
    return summary(data, start, end, filters, "none").filter((r) => r.qty_out > 0)
      .sort((a, b) => b.qty_out - a.qty_out).slice(0, limit || 10);
  }

  /** Total outgoing quantity per day, for the chart. */
  function dailyOut(data, start, end, filters) {
    const f = filters || {};
    const docById = new Map(data.documents.map((d) => [d.id, d]));
    const productById = new Map(data.products.map((p) => [p.id, p]));
    const perDay = new Map();
    for (const m of data.movements) {
      if (!OUT_KINDS.includes(m.kind) || m.occurred_on < start || m.occurred_on > end) continue;
      const p = productById.get(m.product_id), d = docById.get(m.document_id);
      if (!p || !d || !productMatches(p, f) || !customerMatches(d, f)) continue;
      perDay.set(m.occurred_on, (perDay.get(m.occurred_on) || 0) - m.qty);
    }
    const out = [];
    for (let d = start; d <= end; d = addDays(d, 1)) out.push([d, perDay.get(d) || 0]);
    return out;
  }

  // ---- what a goods-in receipt is worth, to look at (core/receipts.py: latest_prices, line_values, total_value) -----

  /** product_id -> {price, currency} on the newest order in force with a price for the product, whoever bought it
      (the app breaks a tie of dates by its row number, the web by the time the order came in, like lastPrice). */
  function latestPrices(data) {
    const docById = new Map(data.documents.map((d) => [d.id, d]));
    const best = new Map();
    for (const l of data.lines) {
      const d = docById.get(l.document_id);
      if (!d || d.kind !== "delivery" || d.status !== "active" || l.unit_price === null || l.unit_price === undefined) continue;
      const was = best.get(l.product_id);
      const newer = !was || d.doc_date > was.d.doc_date || (d.doc_date === was.d.doc_date &&
        (String(d.created_at) > String(was.d.created_at) ||
         (String(d.created_at) === String(was.d.created_at) && l.line_no < was.l.line_no)));
      if (newer) best.set(l.product_id, { d, l });
    }
    return new Map([...best].map(([id, x]) => [id, { price: x.l.unit_price, currency: isCny(x.d) ? "CNY" : "VND" }]));
  }

  /** {price, amount, currency} of each line of receipt d: estimated at latest, except a customer return, which has
      its own saved refund prices in the receipt's currency. null = no price. */
  function receiptLines(d, lines, latest) {
    return lines.map((l) => {
      const found = isReturn(d) ? { price: l.unit_price, currency: d.currency } : latest.get(l.product_id) || {};
      const price = found.price === undefined ? null : found.price;
      return { price, amount: price === null ? null : Math.round(l.qty * price * 100) / 100,
               currency: found.currency === "CNY" ? "CNY" : "VND" };
    });
  }

  /** Dong and yuan are never added together. */
  function receiptValue(values) {
    const total = { vnd: 0, cny: 0, priced: 0, unpriced: 0 };
    for (const v of values) {
      if (v.amount === null) { total.unpriced++; continue; }
      total.priced++;
      if (v.currency === "CNY") total.cny += v.amount; else total.vnd += v.amount;
    }
    return total;
  }

  const api = { latestPrices, receiptLines, receiptValue, IN_KINDS, OUT_KINDS, ADJ_KINDS, monthRange, quarterRange, yearRange, addDays, buckets, summary,
                money, topOut, dailyOut };
  root.DibeStats = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
