/* DiBeKho web: the two small helps of core/advice.py, by the same rules (tests/test_web_advice.py keeps them identical):
   frequent() = the products offered first when one is picked; toOrder() = the goods to order soon (Hàng về).
   model = {products, customers, documents, lines, movements}; today = "YYYY-MM-DD". Nothing here writes. */
(function (root) {
  "use strict";
  const DAYS = 90, FREQUENT = 10;
  const MIN_DAYS = 30;  // a product sold for less than this: its speed is still taken over 30 days
  const COVER_DAYS = 90;  // goods come in once or twice a quarter: enough for this long

  const dayNumber = (iso) => Date.parse(String(iso).slice(0, 10) + "T00:00:00Z") / 864e5;
  const since = (today) => new Date((dayNumber(today) - (DAYS - 1)) * 864e5).toISOString().slice(0, 10);
  const byCode = (a, b) => a.length - b.length || (a < b ? -1 : a > b ? 1 : 0);
  const round6 = (x) => Math.round(x * 1e6) / 1e6;
  const inUse = (model) => new Map(model.products.filter((p) => p.active).map((p) => [p.id, p]));

  /** At most FREQUENT product ids: this customer's first (when named), then the whole shop's; by number of orders. */
  function frequent(model, customerName, today) {
    const products = inUse(model), from = since(today);
    const most = (name) => {
      const theirs = name ? new Set(model.customers.filter((c) => c.name === name).map((c) => c.id)) : null;
      const docs = new Set(model.documents.filter((d) => d.kind === "delivery" && d.status === "active" &&
        d.doc_date >= from && d.doc_date <= today && (!theirs || theirs.has(d.customer_id))).map((d) => d.id));
      const orders = new Map();
      for (const l of model.lines) {
        if (!docs.has(l.document_id) || !products.has(l.product_id)) continue;
        if (!orders.has(l.product_id)) orders.set(l.product_id, new Set());
        orders.get(l.product_id).add(l.document_id);
      }
      return [...orders.keys()].sort((a, b) => orders.get(b).size - orders.get(a).size ||
        byCode(products.get(a).code, products.get(b).code)).slice(0, FREQUENT);
    };
    const own = customerName ? most(customerName) : [];
    return [...own, ...most("").filter((p) => !own.includes(p))].slice(0, FREQUENT);
  }

  /** {product_id, stock, sold, days_left, quantity} of the goods whose stock does not last COVER_DAYS, the soonest first. */
  function toOrder(model, today) {
    const products = inUse(model), from = since(today);
    const docs = new Map(model.documents.filter((d) => d.status === "active" && d.doc_date <= today &&
      (d.kind === "delivery" || (d.kind === "receipt" && ["return", "online_return"].includes(d.receipt_source)))).map((d) => [d.id, d]));
    const sold = new Map(), first = new Map(), stock = new Map();
    for (const l of model.lines) {
      const d = docs.get(l.document_id);
      if (!d || !products.has(l.product_id)) continue;
      const out = d.kind === "delivery";
      if (d.doc_date >= from) sold.set(l.product_id, (sold.get(l.product_id) || 0) + (out ? l.qty : -l.qty));
      if (out && (!first.has(l.product_id) || d.doc_date < first.get(l.product_id))) first.set(l.product_id, d.doc_date);
    }
    for (const m of model.movements) stock.set(m.product_id, (stock.get(m.product_id) || 0) + m.qty);
    const tips = [];
    for (const [id, qty] of sold) {
      if (!(qty > 0) || !first.has(id)) continue;
      const days = Math.min(DAYS, Math.max(MIN_DAYS, dayNumber(today) - dayNumber(first.get(id)) + 1));
      const speed = qty / days, have = stock.get(id) || 0;
      const need = Math.ceil(round6(speed * COVER_DAYS - have));
      if (need > 0) tips.push({ product_id: id, stock: have, sold: qty, days_left: Math.floor(round6(Math.max(have, 0) / speed)), quantity: need });
    }
    return tips.sort((a, b) => a.days_left - b.days_left || b.quantity - a.quantity ||
      byCode(products.get(a.product_id).code, products.get(b.product_id).code));
  }

  const api = { DAYS, FREQUENT, frequent, toOrder };
  root.DibeAdvice = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
