-- Online orders (customer, 23/12/2026): the company that bought, apart from the marketplace. customer_id is then that
-- company and platform names the marketplace. '' (every order before this, and one with no company given): the
-- customer is the marketplace itself.
ALTER TABLE documents ADD COLUMN platform TEXT NOT NULL DEFAULT '';
