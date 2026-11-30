/* DiBeKho web: what an edit changes, shown before it is saved -- core/changes.py and ui/common.changes_text by the
   same rules (tests/test_web_advice.py keeps them identical). An item = {key, name, fields: [[what, text], ...]};
   a change = {kind: "head" | "changed" | "added" | "removed", name, fields: [[what, old, new], ...]}. */
(function (root) {
  "use strict";

  const differ = (old, now) => old.map(([what, a], i) => [what, a, now[i][1]]).filter(([, a, b]) => a !== b);

  /** A product may stand on several lines: the unchanged lines are matched first, the others in their order. */
  function compare(oldHead, newHead, oldItems, newItems) {
    const out = [];
    const head = differ(oldHead, newHead);
    if (head.length) out.push({ kind: "head", name: "", fields: head });
    const left = oldItems.slice(), match = new Map();
    for (const same of [true, false]) {
      newItems.forEach((item, i) => {
        if (match.has(i)) return;
        const n = left.findIndex((o) => o.key === item.key && (!same || !differ(o.fields, item.fields).length));
        if (n >= 0) match.set(i, left.splice(n, 1)[0]);
      });
    }
    newItems.forEach((item, i) => {
      if (!match.has(i)) {
        out.push({ kind: "added", name: item.name, fields: item.fields.filter(([, v]) => v).map(([what, v]) => [what, "", v]) });
        return;
      }
      const fields = differ(match.get(i).fields, item.fields);
      if (fields.length) out.push({ kind: "changed", name: item.name, fields });
    });
    for (const o of left) out.push({ kind: "removed", name: o.name, fields: o.fields.filter(([, v]) => v).map(([what, v]) => [what, v, ""]) });
    return out;
  }

  /** The changes in words; tr = the page's texts (i18n.js). */
  function text(found, tr) {
    if (!found.length) return tr("changes.none");
    const lines = [tr("changes.title")];
    for (const c of found) {
      if (c.kind === "added" || c.kind === "removed") {
        const parts = c.fields.map(([what, old, now]) => `${what}: ${now || old}`);
        lines.push(tr(c.kind === "added" ? "changes.added" : "changes.removed", { name: c.name }) + (parts.length ? " — " + parts.join(", ") : ""));
        continue;
      }
      const parts = c.fields.map(([what, old, now]) => `${what}: ${old || tr("changes.empty")} → ${now || tr("changes.empty")}`);
      if (c.name) lines.push(`• ${c.name}: ${parts.join("; ")}`);
      else lines.push(...parts.map((part) => `• ${part}`));
    }
    return lines.join("\n");
  }

  const api = { compare, text };
  root.DibeChanges = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
