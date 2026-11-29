-- Import prices (29/11/2026): what the shop paid per unit on a goods-in line, typed by the owner. Kept apart from
-- document_lines because every account reads that table on the cloud and only the owner may see these.
-- currency: one per receipt, repeated on each of its rows. unit_cost NULL = left blank (not inherited again).
CREATE TABLE IF NOT EXISTS receipt_costs (
    id          INTEGER PRIMARY KEY,
    line_id     INTEGER NOT NULL REFERENCES document_lines(id) ON DELETE CASCADE,
    currency    TEXT NOT NULL DEFAULT 'VND' CHECK (currency IN ('VND', 'CNY', 'USD')),
    unit_cost   REAL
);
CREATE INDEX IF NOT EXISTS ix_costs_line ON receipt_costs(line_id);
