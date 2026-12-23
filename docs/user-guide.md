# DiBeKho user guide (detailed)

**English** · [Tiếng Việt](huong-dan-su-dung.md) · [中文](user-guide.zh.md) · [← Back to the main page](../README.md)

This guide goes step by step, using the exact button names on screen. Not installed yet? See [Download and install](../README.md#download-and-install).

> **Don't worry about mistakes.** A wrong product match: **Reread the whole note**; a wrong document: **Cancel document** (issue notes: **Edit stock issue note…** or **Delete entirely**) and make it again; the app also backs up every day (see [section 11](#11-mistakes-fixing-and-backups)).

**Contents**
1. [Getting to know the screen](#1-getting-to-know-the-screen)
2. [The first day](#2-the-first-day)
3. [Every day: reading delivery notes](#3-every-day-reading-delivery-notes) · [Stock issue note](#35-stock-issue-note) · [Amounts in dong or yuan](#36-amounts-in-dong-or-yuan)
4. [Stock, low stock and notes](#4-stock-low-stock-and-notes) · [Pin columns](#45-pin-columns-to-read-a-name-across-to-its-numbers)
5. [Goods in](#5-goods-in)
6. [Counting stock at each place](#6-counting-stock-at-each-place)
7. [Transfer between the main warehouse and the offices](#7-transfer-between-the-main-warehouse-and-the-offices) · [Trial use](#7b-trial-use)
8. [Customers, revenue and selling prices](#8-customers-revenue-and-selling-prices) · [Merge customers](#84-merge-customers)
9. [Orders](#9-orders)
10. [Statistics and Excel export](#10-statistics-and-excel-export)
11. [Mistakes: fixing and backups](#11-mistakes-fixing-and-backups)
12. [Product catalog and alert level](#12-product-catalog-and-alert-level)
13. [Moving to another computer](#13-moving-to-another-computer)
14. [Common situations](#14-common-situations)
15. [Account and shared data on the Cloud](#15-account-and-shared-data-on-the-cloud)

---

## 1. Getting to know the screen

On the left are **6 items**. Click one to open it:

| Item | Used for |
|---|---|
| **Stock** | How much is left, where, and what is running low |
| **To do** | Things the app needs you to decide. A number in brackets, e.g. **To do (2)**, means something is waiting |
| **Search** | Find anything; opens the **Order list**, **Customer list**, **Statistics and Excel export**; the **Product catalog** tab |
| **Goods in** | Record goods arriving |
| **Stock count** | Record what you counted; move goods between the places |
| **Settings** | Language, text size, learned names on notes, backups, data transfer |

At the top are 3 buttons:
- **⟳ Rescan notes** (key **F5**): read new delivery notes.
- **Open delivery notes folder**: the folder to copy notes into.
- **📤 Stock issue note…**: goods out to a customer (section 3.5).
- The **Cloud** status line (right): synced or not, what is waiting.

**Colours in the tables:**
- **Orange** + **⚠ Running low — order more**: the product is running low.
- **Red**: negative stock (usually a goods in or a stock count is missing).
- **Yellow**: cells for you to type in (Stock count, Transfer).

**Four places:** the app splits the stock between the **Main warehouse**, the **Hanoi office**, the **Bac Ninh office** and the **Online warehouse** (marketplace goods, section 3.7). "Stock" is the total of all four.

**Tips:**
- A long name is cut off? Hover over the cell, or drag the edge of the column header.
- Scrolling with the mouse wheel **never** changes a choice or a number.
- Text too small? **Settings → General → Text and button size**, choose 130% or 150%, then restart the app.
- New version: from 0.5.7 the app checks when it opens and asks **Update now?** (your data is kept). Turn it off or check by hand: **Settings → General → New version**.

---

## 2. The first day

Do this once, in order.

**Step 1. Open the app for the first time.**
1. Choose the language.
2. Choose the **working folder**: the default `Documents/DiBeKho` is fine. Do **not** choose a folder in OneDrive, iCloud or Google Drive (cloud sync can damage the data).
3. Click **Start**. The app creates its sub-folders (see [section 14](#where-the-data-is)).
4. **Sign in** with the account and password the owner gave you. The app connects to the shared data on the Cloud (see [section 15](#15-account-and-shared-data-on-the-cloud)); a computer that has data of its own is asked first and backed up before it uses the Cloud data.

**Step 2. Bring your data in.** Choose **one** of these:

| You have | Do this |
|---|---|
| Your shop's data is already on the Cloud (a second computer, a staff computer, a new computer) | Nothing: signing in at step 1 brings the shared data down. Skip steps 2 and 3 |
| A `.dibekho` file exported from another computer running DiBeKho | Copy it into the `input/` folder → **To do** → **Import data** (Windows only; owner accounts only; replaces the shared data for every computer). Done; skip step 3 |
| The monthly stock spreadsheet (Excel) | **Stock** page → **Import catalog from Excel…** → choose the file → check the preview (double-click a cell to edit, untick rows you don't need) → keep **Use the stock in the file (column F)… as of** ticked and pick the date → **Import selected rows** |
| Nothing yet | Skip. Products are created as delivery notes are read ([section 3](#3-every-day-reading-delivery-notes)) |

> Stock imported from an Excel file counts as being in the **main warehouse**. If some goods are in the **Hanoi office** or the **Bac Ninh office**, do step 3 too.

**Step 3. Opening count.** Open **Stock count**, count the goods at each place and type the numbers in the 2 yellow columns ([section 6](#6-counting-stock-at-each-place)). From now on the app matches the real stock.

**Step 4. (Recommended) Check the alert level.** By default the app warns when stock is **below 30**. If many products usually have only a few boxes, lower it ([section 12](#12-product-catalog-and-alert-level)).

---

## 3. Every day: reading delivery notes

Each delivery note (Excel file) **lowers** the stock. The app reads the product name, packing, quantity, note, unit price, amount and shipping fee on the note.

### 3.1. Copy the notes and scan

1. Click **Open delivery notes folder** and copy the day's notes into it (monthly sub-folders are fine).
2. Wait about a minute: the app **reads new notes by itself**. To read them now, click **⟳ Rescan notes** (or **F5**). The app also scans each time it opens.
   - It reads a file by itself only once it is fully copied (unchanged for 30 seconds) and no longer open in Excel. Still writing a note? Leave it open; the app reads it after you close Excel.
   - It waits while you are on **To do** or **Stock count**, have an entry window open, or are typing a note in a table.
3. The top line shows how many new notes were read.
   - Notes fully recorded are **moved into** `phieu-giao-hang/da-xu-ly/`. A note still outside is **not finished**.
   - The same note dropped twice, renamed or moved: the app recognises it and **never subtracts it twice**.

### 3.2. Choose where each new order was taken from

A note does not say where the goods came from, so each new order shows in **To do → Orders without a place yet**.

![To do](images/en/can-xu-ly.png)

1. Open **To do**.
2. In the **Taken from** column of each order, choose **Main warehouse**, **Hanoi office** or **Bac Ninh office**.
3. Click **Save places**.

Until you choose, the goods are **taken from the main warehouse**, so the total is right at once. Chose wrong? Open the order ([section 9](#9-orders)) and change **Taken from**.

### 3.3. Lines the app does not recognise yet

The first time a product name appears, the app does not know which product it is. The note shows in **To do → Product names not in the catalog**, grouped by order. Every line of the order is shown (✓ = already recognised) so you can compare with the paper note.

In the **Is product** column of each line, choose:

| The line is | Choose |
|---|---|
| A product already in stock | One of the suggestions (2–3 closest products). Not there: **🔍 Choose another product…** and type a few letters (accents optional, Chinese works) |
| A new product | **＋ Create new product**. Type what was in stock **before this note** in **Opening stock** (empty = 0) |
| Shipping or service fee | **✕ Not goods…** (usually pre-selected). Its money is recorded as a **fee apart** of the order |
| Not sure | **⏸ Later (keep waiting)**. The other lines are recorded, this one waits |

Then click **Apply and read notes again**, read the summary and agree.

- The app **remembers**: next time it recognises that name by itself.
- The same name in several orders: choose it in one, the others follow.
- A wrong choice made long ago? See [section 14](#14-common-situations), "Wrong product chosen for a line long ago".

### 3.4. Other messages in To do

| Message | Meaning | Click |
|---|---|---|
| **Edited note** | A note already read was edited | **Use new version** or **Keep old version** |
| **Edited note** with "có thể là ĐƠN KHÁC trùng mã" | Same order code, but another customer or a date far from the recorded order: usually another order reusing the code | **Import as a separate order** (the old order stays). Click **Use new version** only if it really is an edit |
| **Orders read after a stock count** | An order dated on or before a stock count, read by the app only after that count | Goods had already left when you counted: **Keep the counted stock** (not subtracted twice). Goods left after the count: **Subtract this order too** |
| **File deleted/moved** | The note file is gone. Stock is **unchanged** | **Restore file** (the app keeps a copy), **Cancel document**, or **Ignore** |
| **Cannot read** | Not a delivery note, or information is missing | Read the reason; fix the file and rescan, or **Hide** |
| **Input folder** | A data package, an old goods-in file or a catalog file is waiting | **Import data** (data package, Windows only) / **Review & import** |


### 3.5. Stock issue note

Use it when goods leave for a customer and there is no delivery note file yet: the app writes the note for you.

1. Click **📤 Stock issue note…** in the top bar.
2. Pick the customer from the list (phone, contact, address, tax code and email fill in). Typing a few letters of the name — accents optional, part of the phone number works too — brings up the customers that fit, right under the box. Or click **＋ New customer…** to type every detail of a new customer: name, phone, contact, address, **tax code**, **email**. If the name or phone number is already in the list, the app asks whether to pick that customer. The new customer joins the list when the note is saved; the tax code and email are printed on the note.
3. On each row: click to pick a product, then type how many to **Take from Main warehouse**, **Take from Hanoi office** and/or **Take from Bac Ninh office** (several may be filled). The **In …** columns show what each place has; asking for more turns the number red. One product sold at **two prices** (another quantity, another price)? Put it on **two rows**, one price each. Goods **not in the catalog yet**: click the product cell → **★ New product (not in the catalog)…**, type the name, packing and unit. Saving the note adds it to the catalog and its stock goes **below zero**; when the goods arrive, enter them in **Goods in** (pick that same product) and the stock balances again. If the name looks like a product you already have, the app asks whether to use that one instead of making a duplicate.
4. The **Unit price** comes from the customer's latest order (a new customer: the product's latest order). Change it if the price is different. With the switch at the bottom left on **¥**, the column says **Unit price (¥)**: type the price in yuan. The note is saved as a **yuan note**: its Excel file has the prices and total in ¥ (the words say "… NHÂN DÂN TỆ") and its revenue counts with the yuan. The question before saving shows the ¥ with the approximate ₫. This works in the Vietnamese and the Chinese interface alike: only the switch on **¥** matters. Editing a saved note keeps the currency it was saved in, wherever the switch is.
5. Click **Save** → check → **Yes**. The stock goes down **at once**; the order appears in **Orders** and in the customer's revenue.

The app writes an Excel file `output/phieu-xuat/PhieuXuat_A160.xlsx` to print or send. Its code is **A** + the number after the highest order number (latest order 159: the new note is **A160**); a note made on the web page starts with **W** (W160). It has **the same layout as a delivery note**: the company name and address (taken from the latest delivery note the app read), the customer block, the 7 columns STT · Name · Packing · Quantity · Unit price · Amount · Note, the total in words, the signatures. Only the title differs: **PHIẾU XUẤT KHO**. Where the goods are taken from is not printed: the app remembers it. Putting that file (or a copy of it) back in the notes folder **never counts it twice**; the line under the top bar says "… copies of a note already read". Edit the file in Excel (say, a quantity) and put it in the folder: the app asks **Replace with the new version?** as for a delivery note. If you changed the quantity of an item taken from both places, the app asks again where it was taken from. An issue note saved on the web page (with Cloud) with the **owner's account** takes the stock at once (code W…); made with a staff account it is only a file, and the stock goes down once you put that file in the delivery notes folder and click **⟳ Rescan notes**. A mistake: **Cancel document** in the order's details. For an issue note (code A… or W…), after Cancel document the app also asks **Delete the note entirely?**: Yes and it disappears, the stock comes back and its code is used again for the next issue note, so the order numbers have no gap at the end of the quarter.

**Most used products first:** the product window puts up to 10 products in **bold** at the top: what this customer buys most often, then what is sent out most often (last 90 days). Pick the customer before the products. The web page uses the same order, without the bold.

**Correcting an issued note** (prices, quantities, goods, customer): open the order in **Orders** → **Edit stock issue note…** → change it as when making it → **Save**. The question before saving starts with **WHAT CHANGES (old → new)**, then shows the whole note: read it before you agree. The note keeps its code (A160 stays A160), the stock is worked out again and the Excel file is made again; the old file is kept in `output/phieu-xuat/da-sua`. Only notes made by this app or the web page (codes **A…**, **W…**) can be edited; the shop's own delivery notes are corrected in their Excel file and read again.

**Draft order** (the customer has not confirmed yet): fill in the note as above, then click **Save as draft** instead of Save. The app only makes the Excel file `output/phieu-xuat/nhap/PhieuXuat_NHAP_N1.xlsx` (the title says **(NHÁP)**, codes N1, N2…): **no stock is taken, no revenue counted**, no new product added. When the customer confirms: **📤 Stock issue note…** → **From a draft…** → pick the draft file. The window opens with the draft's content; change it if needed and click **Save**: it becomes a real stock issue note (a new A… code, stock taken, revenue counted) and the draft file moves to `output/phieu-xuat/nhap/da-chot`. To keep working on it, click **Save as draft** again (same N code). A draft file dropped into the delivery notes folder by mistake is never recorded; **To do** says it is a draft.

### 3.6. Amounts in dong or yuan

The **₫ | ¥** switch is at the bottom left. Click **¥**: every amount in the app (revenue, prices, totals, Statistics, order and customer details…) shows in yuan at **the market rate of the moment**, old orders included. Click **₫** to go back to dong. The data and the exported files (statistics Excel, data packages) stay in VND. Only a **stock issue note** made while ¥ is shown is a yuan note: prices typed in ¥ and the note file in ¥ (section 3.5). The rate in use and its time are shown under the switch; the app fetches a new rate every 10 minutes while ¥ is shown, and when you click **⟳** or **⟳ Rescan notes** (F5). The rate is for reference only (not a bank's buy/sell price); without internet the app uses the last rate. The web page (with Cloud) has the same switch in the same place.

**Orders sold in yuan.** A delivery note priced in yuan (price cells formatted as CNY/¥, or the total in words saying "nhân dân tệ" / 人民币) is taken as a **yuan order**: its amounts stay as printed, shown with **¥**, followed in brackets by the approximate value in ₫ at the rate when the app read the note, e.g. `¥4.800 (≈ 17.280.000 ₫)`. Yuan revenue is **kept apart**, never added to the dong: `2.100.000 ₫ + ¥4.800 (≈ 19.380.000 ₫)`. In **Orders** the goods of dong orders and of yuan orders stand in two columns, **Goods (VND)** and **Goods (CNY)**; the **Currency** filter lists only the dong orders or only the yuan orders. Exported Excel files get a **Revenue (¥)** column when the period has yuan orders. Goods sent back from a yuan order come off the yuan revenue.

---

### 3.7. Marketplace orders (the «Online sales» tab)

Orders from Shopee, TikTok Shop, Lazada… are kept apart. Goods come from the **Online warehouse**, a place of its own like an office. Their money is **not** added to the shop's revenue, order count or customers.

**First time and every restock:** move goods into the Online warehouse **first** (**Stock count → Transfer…**, destination **Online warehouse**), then make online orders.

**Make an order:** **Online sales → New online order…**
1. Pick the **Marketplace** (or type another) and type the **Marketplace order no.**
   If you know the buyer, type the **Company name**, contact person, phone, address and email (all optional; contact details need a company name). The order list shows the company; open the order and click the company name to see how to reach it.
2. Pick the products, type the quantity in **Take from Online warehouse** and the price (filled from the latest online order).
3. Press **Save**. The Online warehouse stock goes down and an Excel file is written. Orders are numbered **S1, S2…**

**On the web page** (shown in Vietnamese or Chinese): the form button reads **Tạo file phiếu xuất** (when editing: **Lưu phiếu đã sửa**), orders are numbered **SW…**, and an order cannot be cancelled there (cancel in the app). A staff account only makes the file: stock goes down once the file is put in the main computer’s delivery-note folder.

**Change or cancel:** open the order, then **Edit online order…** or cancel it.

**The whole order sent back:** under **Sales**, select the order and press **Whole order returned…**. Every item and price is filled in; check and save. The order leaves the sales list and stands under **Customer returns**. Cancel the return and the order comes back. (In the app only, not on the web page.)

**Part of an order sent back:** **Online sales → Enter returned goods…**
1. Pick the **Marketplace**; pick or type the **Marketplace order no.** (optional).
2. Pick the products and type the quantity sent back. The return price is filled from the online order and can be changed.
3. Save. The goods go into the **Online warehouse** and the receipt is numbered **TL001, TL002…**

They are listed under **Customer returns** in the Online sales tab, with their own count and total. To correct one, select it and press **Edit selected…**, or open it and cancel it. These returns are apart from **Goods in** and from the count and money of the online sales, and take nothing off the shop's revenue. The web page only shows them.

⚠ Once part of an order is entered as returned, do **not** also cancel the order or lower its quantity: the goods would be added back twice. Do not use **Customer return** in Goods in for an online order either: it is taken off the shop's revenue.

⚠ Every computer must have the new version **before** the first online order: an old version still counts online orders as revenue and does not show the Online warehouse (the total stock stays right).

## 4. Stock, low stock and notes

![Stock](images/en/ton-kho.png)

### 4.1. Reading the Stock table

Column order: Code, Product, Chinese name, Packing, Type/colour, Category, Unit, Stock, Stock note, Main warehouse, Hanoi office, Bac Ninh office, Last out.

| Column | Meaning |
|---|---|
| **Stock** | Total on hand (main warehouse + Hanoi office + Bac Ninh office) |
| **Stock note** | The product's own note (damaged, misprinted, expired boxes…); a narrow column, hover to read it in full |
| **Main warehouse**, **Hanoi office**, **Bac Ninh office** | Stock at each place |
| **Last out** | Date of the last delivery |

- A product running low (below its alert level) is shaded **orange**; negative stock is **red**. The line at the top of the page says how many products are running low.
- Drag the scrollbar under the table to see Main warehouse, Hanoi office, Bac Ninh office and Last out. The **Stock** column stays at the left edge, so the total stays in sight. To keep the product names too, [pin columns](#45-pin-columns-to-read-a-name-across-to-its-numbers).
- The **Filter by name…** box finds products quickly. **Category** shows one group only.
- The **Category** column is only as wide as its title: hover a cell to read the full name.
- The owner account also has **Stock value** (after Stock) and the stock's total value. **Hover a number in Stock value** to see that product's import price. See [Import prices and stock value](#import-prices-and-stock-value-owner-account-only).

### 4.2. Making the list to order

Tick **Only low stock**: only orange (running low) and red (negative) products remain. That is your list to order.

### 4.3. A note for a product

For things like "3 boxes misprinted", "2 boxes expire 12/2026", "1 roll torn".

1. **Double-click** the product's **Stock note** cell (or select it and start typing).
2. Type the note and press **Enter**. It is saved at once.
3. To clear it: double-click, delete the text, press Enter.

This note is **shared** with the note column on the Stock count page, and shows in the product window, Statistics, the Excel files, and **goes with the data package** to another computer.

### 4.4. A product's details

**Double-click** a row (anywhere except the note cell). The window shows:
- Current stock and **By place: Main warehouse … + Hanoi office … + Bac Ninh office …**, e.g. "Main warehouse 39 + Hanoi office 1 + Bac Ninh office 0".
- The stock note, if any.
- **History**: every delivery, goods in, count and transfer, with the place and the balance after each. Double-click a row to open that document.
- The **customers who take the most** of it, with revenue.

---

### 4.5. Pin columns to read a name across to its numbers

The table is wide: scrolling right to the stock at each place pushes the product names off the screen. Pin them:

1. Above the **Stock** table find **Pin columns:**.
2. Tick **Code**, **Vietnamese name (Product)** or **Chinese name**. One, two or all three.
3. Scroll the table sideways. The ticked columns stay on the left, side by side, with **Stock** next to them.
4. To stop pinning, untick.

- Until a column is about to leave the screen the table looks as usual.
- Clicking or double-clicking a pinned cell selects and opens that product.
- In a narrow window not every column is pinned, so that the numbers keep some room: make the window wider or untick one.
- The app remembers the choice on each computer. **Stock count** has the same row and remembers its own.
- The web page (computer, iPad) has the row on Stock (**Code** ticked at first) and Stock count (nothing ticked at first). A phone shows one card per product, so nothing needs pinning.

---

## 5. Goods in

![Goods in](images/en/hang-ve.png)

1. Open **Goods in**, click **＋ Goods in…**.
2. Where the goods come from:
   - **Border gate / parent company**: type the supplier, or pick one used before.
   - **Customer return**: pick the customer, and the order if you know it. The **Refund unit price** column is filled in with what the customer paid (on that order, or their latest purchase); change it if you refund a different amount, or leave it empty to take nothing off the revenue.
   - **Another supplier**: type the supplier's name, or click one of the 3 most recent names shown below it.
3. Choose **Date in** and **Put in**: **Main warehouse**, **Hanoi office** or **Bac Ninh office**.
4. Three products are suggested (what usually comes from this supplier, or what is running low). Type a **quantity** on each row; rows without a quantity are skipped.
   - Another product: click its name → **🔍 Choose a product from the catalog…**. The search box takes **any words, no accents or dashes needed**, e.g. `fs101 xam 10kg`; packing, type/colour, Chinese name and stock have their own columns to tell same-named products apart. One match left: press Enter to take it. The products sent out most often in the last 90 days are in **bold** at the top.
   - A brand-new product: click the name → **★ New product (not in the catalog)…**, fill in name and packing. It is created only when the receipt is saved.
   - More rows: **＋ Add row**. Remove a row: **✕** at its end.
   - After typing a quantity, **Enter** moves to the next row (Enter never saves).
   - Picking a product that is already on another row: the app says so at once and moves to that row.
5. Click **Save goods in**, read the summary and agree.
   - The supplier box is **where the goods came from** (border gate, parent company), not "Main warehouse". **To correct a wrong stock figure, use Stock count**, not Goods in.

Had to close the window while typing (e.g. to fix a product's name in Search → Product catalog)? The unsaved receipt **is kept**: click **＋ Goods in…** next time and choose **Yes** to go on. It is kept until the app is closed.

Result: the stock goes up at the chosen place, the receipt gets a code **HV001, HV002…**, and an Excel file of it is saved in `output/hang-ve/` (to print or send).

- **Order soon:** a few small lines on the **Goods in** page name up to 2 products to order first. They are worked out from the sales of the last 90 days (less customer returns; trial use is not counted) and suggest enough for 90 days. It is only a suggestion: the app orders nothing. The web page has it too.
- A mistake: select the receipt in the list → **Edit selected…**. The question before saving starts with **WHAT CHANGES (old → new)** (the old one stays in the history as "replaced").
- Old goods-in files (the filled-in template) still import with **Choose a file to import…**.

### Import prices and stock value (owner account only)

Type what the goods cost you to see what the stock is worth. This has nothing to do with selling prices or revenue. Staff and view-only accounts do not see it.

- **New receipt:** in the Goods in window choose **Currency of the import prices** (dong ₫, yuan ¥ or dollar $; one currency per receipt), then type the **Import price** column. It is optional: leave a row empty if you do not know.
- **Older receipts:** select one → **Edit selected…** → type the prices → **Save goods in**. On the web page: open the receipt under **Goods in** → the **Sửa giá nhập** (edit import prices) button, which changes only the currency and the import prices (no thousands separator: 25000, not 25.000). The web page is in Vietnamese or Chinese.
- **Several prices for one product:** the receipt with the newest **date in** wins. If it has no price, the next older priced one is used. Cancelled and replaced receipts do not count.
- **Where to see it:** **Goods in so far** has an **Import value** column; double-click a receipt for each line. The **Stock** page has **Stock value** (hover a number for the import price; on the web page on a phone, it is written on the product's card) and the line **Stock value at import prices** (over the rows shown; negative stock left out; products without an import price are counted beside it).
- **Show import prices in: ₫ | ¥ | $** (on Goods in and Stock) converts at today's rate; **≈** marks a converted figure. Without a rate, each currency is shown apart. The **₫ | ¥** switch at the bottom left is still for sales only.
- A **customer return** takes no import price: returned goods are valued at the latest one. The **Refund unit price** is still the money given back, taken off the revenue.
- Excel files do not carry import prices.

---

## 6. Counting stock at each place

A stock count = count the real goods and record them. The app records only the **difference** between your count and its own number, so the history stays clear.

![Stock count](images/en/kiem-ke.png)

1. Open **Stock count**. Pick the **Count date** (the day you counted).
2. The table shows **all four places at once**: **Main**, **Hanoi**, **Bac Ninh**, **Online**. Scroll sideways to see each place. Each place has 3 columns:
   - **App**: what the app has at that place.
   - A yellow **Count** column: type what you counted.
   - **Diff**: the difference, shown at once; red means a difference.
3. Column titles are short to save room. **Hover over a column title** for its full name (e.g. "Counted Bac Ninh office"). Only **Product**, **Chinese name** and **Packing** (to tell apart products of the same name) are left as columns; **hover over a product name** (Vietnamese or Chinese) to see its **Code**, **Unit**, **Variant** and **Category**. The rows are in product code order; **click a column title** to sort by that column, click again for the reverse order.
4. The **Search product or code…** box: type part of a name (accents not needed) or a code to show only those products. Clear the box to see them all again. Numbers typed in rows that are hidden **are still saved**.
5. Fill only the cells of the places and products you counted. **An empty cell leaves that place as it is.** Counting the main warehouse? Type only in its **Count** column; Hanoi and Bac Ninh do not change.
6. (Optional) type a **Note** for the count, e.g. "end of month".
7. Click **Save count**. The question lists each place and how many products will be saved; agree to save.

**Example:** the app has Main warehouse 25. Type 20 in the main warehouse's **Count** column and save. The app records −5 at the main warehouse; the new stock is 20. Hanoi and Bac Ninh were left empty, so they stay as they are.

- The **Stock note** column at the end is the same as on the Stock page: double-click to note damaged or expired boxes while counting. It is saved at once and does **not** clear the numbers you are typing.
- A wide table: tick **Pin columns:** to keep **Vietnamese name (Product)** or **Chinese name** in place while scrolling sideways (see [4.5](#45-pin-columns-to-read-a-name-across-to-its-numbers)).
- The app scans delivery notes before showing the numbers, so no note is counted twice.
- Two buttons at the top, **Transfers…** and **Stock counts…**, open a list of past ones (double-click to view).

---

## 7. Transfer between the main warehouse and the offices

For goods carried from one place to the other, e.g. 5 boxes of paint from the main warehouse to the Hanoi office. **The total does not change**, only each place.

![Transfer](images/en/chuyen-hang.png)

1. Open **Stock count**, click **Transfer…** (top right).
2. Choose the **Date**, **From** and **To** (always two different places; any two of the four).
3. On the first row click **— Click to choose a product —**. A search window opens (as on the stock issue note): type a few letters of the Vietnamese or Chinese name, the code or the packing, then **double-click** the product.
4. Check **On hand at the source**, then type the number in the yellow **Quantity to move** box.
5. More products go on the empty rows below; press **＋ Add row** when you run out.
6. (Optional) type a **Note**.
7. Click **Save transfer**, read the summary and agree. Transfers get codes **CH001, CH002…**

- When you edit an older transfer, the question before saving starts with **WHAT CHANGES (old → new)**.
- To remove a row press **✕** at its end.
- Enter never saves: only **Save transfer** and your agreement do.
- Not enough at the source according to the app: **On hand** turns red. You can still save, with a warning; that place goes negative until its next count.

| The app says | Meaning | What to do |
|---|---|---|
| “… is already on row …” | A product stands on one row only | Change the quantity on that row |
| “No quantity entered for: …” | A product is chosen but the quantity is empty | Type it, or press **✕** |
| “A row has a quantity but no product” | A number was typed on an empty row | Choose the product, or press **✕** |

To see, edit or cancel a transfer: **Stock count → Transfers…** (or **Search → Order list**, set **Document type** to **Transfers**). Double-click it to see the details, with an **Edit…** button (reopens it with its rows to change them, the old one stays in the history) and **Cancel document**; the list also has an **Edit selected…** button for the highlighted row.

### 7b. Trial use

For goods opened for in-house trial/testing, **not sold to a customer** — instead of making a sham delivery note just to deduct stock. This quantity is **not** counted as a sale in Thống kê.

1. Open **Stock count**, click **Record trial use…** (next to Transfer).
2. Choose the **Date** and **Place** (main warehouse, Hanoi office or Bac Ninh office).
3. Type the quantity in the yellow **Qty used for trial** column for each product. (Optional) type a **Note** with the reason.
4. Click **Save trial-use note**, read the summary and agree. These get codes **DT001, DT002…**

Typed the wrong quantity or product? Open that note (order details) and **Cancel document**, then record a fresh one.

To see trial-use notes: **Stock count → Trial-use notes…** (or **Search → Order list**, set **Document type** to **Trial use**).

---

## 8. Customers, revenue and selling prices

Prices come from the **unit price / amount** columns of the delivery notes.

- **Revenue counts the goods only.** Shipping and other fees are recorded **apart** and never added to revenue.
- **Goods customers send back come off the revenue** (at the Refund unit price, on the day of the return). The app shows "less goods customers sent back: …". Cancelling the return puts the revenue back.
- A note without prices: the price cells stay empty (—) and do not count; the app says how many orders lack a price.
- The app values the stock at the import prices the owner types, but it **does not compute profit**.

### 8.1. A customer

1. **Search → Customer list** (or type a name or phone number in the Search box).
   The list has each customer's **Revenue**.
2. **Double-click** a customer. The window shows:
   - Contact details (contact, phone, address, **tax code**, **email**), number of orders, first and last order. Click **Edit customer details…** (top right) to change them. What you change stays: notes read later only fill in empty fields. Customers recorded before have no tax code or email until you add them or a new note has them (the new delivery note template has **MST** and **email** cells).
   - **Revenue**: goods total and number of orders; shipping and other fees apart next to it.
   - **Products this customer buys**: total quantity, **Revenue**, **Selling price** (one price, or "low – high" if it changed), times bought, last bought.
   - **The customer's orders and prices**: each order (newest first) open with every line's **Unit price** and **Amount**, then the fees apart (if any). Double-click an order for its details.

![Customer](images/en/chi-tiet-khach.png)

### 8.2. A period

1. In the customer window, **untick All time**.
2. Choose **From** … **to** …
3. Everything in the window (revenue, products, orders) covers that period only.

### 8.3. Excel file for one customer

Click **Export to Excel…** in the customer window. A file `KhachHang_<name>_<period>_….xlsx` is saved in `output/`, for the period chosen, with 2 sheets:
- **Orders**: each order (oldest first), every line with unit price and amount; **Goods of the order** in bold; fees apart in italics.
- **Products bought**: quantity, revenue, lowest and highest price, times bought.

Useful to send to the customer for checking, or to work out a salesperson's commission.

### 8.4. Merge customers

For tidying up duplicate or unneeded customers — for example sham "customers" that were used to self-deduct stock for trial use before trial-use notes existed ([section 7b](#7b-trial-use)) — merge them all into one shared customer, e.g. "DiBeKho office".

1. **Search → Customer list.**
2. Select 2 or more customers (hold **Ctrl** on Windows, **⌘ Command** on a Mac, or **Shift** while clicking), then click **Merge customers…**.
3. Type the shared name (e.g. "DiBeKho office") or pick one of the names shown, then click **Save**.
4. Read the summary and agree. Every order of the selected customers moves to the shared one; the old customers are deleted (orders and history stay the same).

A merge cannot be split again: check before clicking.

---

## 9. Orders

**Search → Order list**: every document, newest first.
- Filter by **Document type** (delivery notes, goods in, stock counts, transfers), dates, customer, product; tick **Include cancelled** to see cancelled ones.
- **Place** column: where goods were taken from / put in ("(?)" = not chosen yet). The goods of a dong order are in the **Goods (VND)** column, those of a yuan order in **Goods (CNY)** (with the ≈ ₫ value); **Fees (apart)** column. The **Currency** filter lists only dong orders or only yuan orders.
- **Right-click an order** (an active delivery note) → **Reread the whole note**: see section 12.

**Double-click an order** for its details:

![Order](images/en/chi-tiet-don.png)

- Customer (click the name to open it), contact, phone, address.
- **Taken from**: change main warehouse / Hanoi office / Bac Ninh office if it was wrong. (If a count was made after the order's date, changing the place moves each place away from what was counted: count that place again.)
- Lines with **Unit price**, **Amount**; the line "Goods · other fees · total" (the total matches "Tổng cộng" on the paper note).
- **Open original file** (a read-only copy of the note), **Reread the whole note** (see section 12), **Cancel document** (gives the stock back, keeps the history).
- If this computer lacks the original file (made on another computer, or a new computer), **Open original file** downloads it first, with a progress bar; or press **Download original from Cloud**. Several at once: in the **order list**, select the orders (Ctrl or Shift) and press **Download original from Cloud**. Owner accounts only.
- **Not on the Cloud yet**: the computer that made the order has not sent the file. Open DiBeKho there, **Settings → Cloud → Sync now**, then download again. (The app also sends files after each sync.)

> **Deleting a note file does not cancel it.** To drop an order, open it and click **Cancel document**.

---

## 10. Statistics and Excel export

![Statistics](images/en/thong-ke.png)

1. **Search → Statistics and Excel export**.
2. Choose the **Period**: day, month, quarter, year or **Custom range**. A long period can be **Split by** day or month.
3. Narrow it with the **Product**, **Category** and **Customer** buttons (default: All).
4. For each product the table shows opening, in, out, count ±, closing, **Revenue** and **Stock note**. The line above it gives the **revenue of the period (goods only)** and the shipping and other fees apart. Below: the most delivered products and a chart.
5. Click **Export to Excel…**, choose the sheets, export. The file `ThongKe_….xlsx` is in `output/`; the app offers to open it.

The Excel file:

| Sheet | Content |
|---|---|
| **In-Out-Stock** | Each product: opening, in, out, count, closing, revenue, stock note |
| **Document lines** | Every in/out: date, type, code, customer, **place**, product, quantity, **unit price**, **amount**, note |
| **Customer x Product** | Total quantity, revenue, times bought |
| **Most delivered** | Ranking with revenue |

Choosing customers filters only the **out** quantities. Transfers between places are neither in nor out.

---

## 11. Mistakes: fixing and backups

The app has no Undo button any more. Fix a mistake where it is:
- The wrong product picked for an order: open it → **Reread the whole note** (only that order is read again).
- A wrong order, goods in, transfer, trial use or stock count: open it → **Cancel document** (or **Edit**) and make it again. A stock issue note: **Edit stock issue note…** (keeps the code), or **Cancel document → Delete entirely**, its code is used again.
- A product edited by mistake: **Edit product…** again.

**Automatic backups:** every day when the app opens, the newest **10** are kept in `sao-luu/`, and anything over **30 days** old is dropped to save space (the app also tidies itself up every two weeks). In **Settings → Data transfer and backups**:
- **Back up now**.
- **Restore selected** (Windows only): go back to that day's data. ⚠ It replaces the shared data for **every computer**: owner accounts only, internet needed (section 15).
- **Restore a deleted product…**: deleted a product by mistake? The app looks through the backups for one no longer in the catalog (it must still be in a backup from the last 30 days). If it was already re-created by hand, the app offers to **merge them into one** (every document moves onto the smaller code) or **keep them separate**.

**Company information:** **Settings → Company information** (its own tab) holds **Company name** and **Address**, printed on top of stock issue notes and draft orders. Edit, then **Save company information** (owner accounts only; shared by every computer and the web page). Notes made from now on use it. To change a note already made, open it, press **Edit stock issue note…** and save it again.

**Start over:** **Settings → General → Reset data** (Windows only; always backed up first; owner accounts only, applies to **every computer**):
- **Reset stock (keep products)…**: keeps the catalog and learned names; clears notes, goods in, counts, customers; reads every note again. The orders read again need their **places chosen again**.
- **Delete all data…**: the app as just installed.

Your own files (delivery notes, `input/`, `output/`, backups) are **never** deleted.

---

## 12. Product catalog and alert level

**Search → Product catalog** (the second tab of the Search page, filling the page; **Ctrl+F** (Mac: **⌘F**) goes back to the search box):

**Common alert level — Alert when stock is below** (default **30**):
- For **every product**. Stock **below** it turns the row orange with "⚠ Running low — order more".
- **0** turns it off.
- It goes with the data package to another computer.

**Other buttons:**
- **Add product**, **Edit product…** (or double-click a row): Vietnamese and Chinese name, packing, type/colour, unit, category. When **adding** one, if it looks like a product that already exists (checked by Vietnamese and Chinese name and packing), the app asks before creating it, to avoid a duplicate. The same prompt can appear when choosing "Create new product" in To do, or when entering goods in.
- **Merge duplicate products…**: if one product was typed twice, select one row, click this, then pick the other in the list. Every document, stock figure and learned name goes to the one with the smaller code; the other disappears. A merge cannot be split again.
- **Delete product**: only for products in no document. A product already used can be set *inactive* (hidden, old documents unchanged). Codes of deleted products are never given again.
- **Import catalog from Excel…**: add products from the monthly sheet.
- **Learned names on notes**: names the app has learned, grouped by order. Click an order to see them; **Forget and read again…** to choose the product for **one name** again: the app reads **that order alone** again, other orders stay as they are.
- **Reread the whole note**: want to redo **every line** of an order at once instead of one at a time? Right-click its name here, in the Order list (section 9), or press the same button when an order is open. The app forgets the product match for every line of that order and reads **that order only** again from scratch; it shows up in To do to choose again, other orders stay as they are. Old history stays.
---

## 13. Moving to another computer

**Adding a computer, replacing one, a computer for staff:** install the app (the same latest version as the others) and **sign in**. The app downloads all the shared data from the Cloud, the original notes included; no files to copy. Several computers can work at the same time (section 15).

**Option 1 — `.dibekho` data package (everything):** orders, customers, stock per place, notes, alert level, history… For an archive, or to load the data of a computer that never used the Cloud.
1. **Settings → Data transfer and backups → Export data**. A `.dibekho` file appears in `output/`.
2. To load it (Windows only; the Mac app can only export a package): copy it into the `input/` folder → **To do → Import data**. ⚠ The shared data of **every computer** is **replaced entirely** by the package: owner accounts only; the app asks first, backs up first, and needs the internet.

**Option 2 — Master data in Excel** (catalog, customers, stock, notes; **no** orders):
- **Export master data…** creates an Excel file with 3 sheets: Products, Customers, Stock. The **Stock** sheet has Stock, Main warehouse, Hanoi office, Bac Ninh office and Stock note columns. Files exported by older versions (one Office column) still import.
- Edit **Stock** or the **note** there if needed, then **Import master data…**: products keep their codes; the app's total stock becomes the file's (the difference at the main warehouse); notes are updated. The Main warehouse, Hanoi office and Bac Ninh office columns are for reading only.
- When the app is unsure which product a stock row belongs to, it shows **Check the stock before importing**: yellow rows need you to check.

---

## 14. Common situations

| Situation | What to do |
|---|---|
| Just picked the wrong product for an order | Open it → **Reread the whole note** |
| Wrong product chosen for a line long ago | **Settings → Learned names on notes**: click the order, **Forget and read again…** on the wrong line. The note comes back in **To do** |
| Want to redo a whole order (several lines at once) | Right-click the order's name (Order list, Learned names on notes, or the order's own window) → **Reread the whole note** ([section 12](#12-product-catalog-and-alert-level)) |
| An order recorded by mistake | Open it → **Cancel document** |
| Wrong place for an order | Open it → change **Taken from** |
| Negative stock at one place | Usually the goods came from the other place, or a transfer was not recorded. Fix the order's place, record a **Transfer…**, or count that place |
| After scrolling sideways you cannot tell which product a number belongs to | Tick **Vietnamese name (Product)** or **Chinese name** at **Pin columns:** ([4.5](#45-pin-columns-to-read-a-name-across-to-its-numbers)) |
| Negative total stock | A goods in or a stock count is missing |
| Too many "Running low" | Lower **Alert when stock is below** ([section 12](#12-product-catalog-and-alert-level)) |
| An order without prices (—) | The paper note has no unit price / amount. Fix the file, then **Use new version** in To do |
| A note file deleted by mistake | Stock unchanged. **To do → Restore file** |
| A product deleted by mistake | **Settings → Data transfer and backups → Restore a deleted product…** (section 11) |
| Go back to a day before | **Settings → Data transfer and backups**, choose the backup, **Restore selected** (Windows only; on a Mac use **Settings → Cloud → Restore from cloud…**) |
| Excel export says the file is open | Close the Excel file with that name and export again |
| To do says a quantity cannot be read ("không đọc được số lượng") | The note's quantity cell has words or thousands dots ("3 thùng", "1.500"). Open the note, write only the number (1500 or 2,5), save, then **⟳ Rescan notes** |
| A note priced in yuan sits in the **Goods (VND)** column | Wait about a minute after the first sign-in (the app downloads the original notes from the Cloud), then click **⟳ Rescan notes**. Still in VND: open the app on the owner's computer (the one that has the original note); it corrects the order and sends it to every computer through the Cloud |
| On opening: the Cloud cannot be reached | The first sign-in on a computer needs the internet: check the connection (turn the VPN off/on) and click **Sign in** again |
| To do says "File Excel đời cũ (.xls)" | Open the file in Excel → **Save As** *Excel Workbook (.xlsx)* → **⟳ Rescan notes** |
| On opening: "DiBeKho's data was not found" | The workspace is on a USB stick / network drive that is not plugged in, or the folder was renamed. Plug it in or rename it back, then open the app. Choose **Create new data** only to start over |
| On opening: "DiBeKho is already open" | The app is open in another window: look in the taskbar (Windows) or the Dock (Mac) |

### Where the data is

All in one folder, by default `Documents/DiBeKho`:

```
DiBeKho/
├── phieu-giao-hang/   ← put delivery notes here
│   └── da-xu-ly/      ← notes fully recorded
├── input/             ← data packages from another computer, old goods-in files
│   └── da-xu-ly/      ← files already imported
├── output/            ← Excel exports, goods-in files (hang-ve/), data packages
├── sao-luu/           ← automatic backups
└── data/              ← the app's data (do not edit)
```

---

## 15. Account and shared data on the Cloud

The data on the Cloud (the same as the web page) is **the reference copy**. The app is where the work is done: it asks you to **sign in** when it opens (the account and password the owner gave you) and then connects to the shared data by itself. Later starts do not ask again; without internet the app still opens and works, and sends once the line is back.

**Two kinds of accounts use the app:**
- **Owner** (main-machine role): writes the shared data directly.
- **Staff**: works on the computer as usual, but the changes **wait for the owner's approval**. The Cloud status line says "Waiting for the owner's approval: … changes". If the owner rejects them the line shows the reason; fix them (the app sends again) or use **Settings → Cloud → Give up unapproved changes…** to take the shared data again.
- A **view-only** account is for the web page only.

**The owner approves:** staff changes show in **To do → Staff changes waiting for approval** (hover over the Detail column to see each document, product, customer). **Approve** writes exactly those changes into the shared data; **Reject** sends a reason back. If the owner changed the same thing after the staff sent it, the app says so and does not overwrite; the staff computer updates itself and sends again.

**Every day** you work as before. The app sends and receives changes about every minute, **even without internet**. The status line at the top tells you how it stands, for example "Cloud: synced at 09:30". If it says "click here to type the password again" (password changed, or signed out on the web): click it and type the password.

**The same thing changed in two places** (for example a product note): the status line shows "⚠ … item(s) need a choice". Click it, pick each row and press **Keep this computer's version** or **Take the Cloud version**.

**Settings → Cloud:** the account in use, **Sign out**, **Sync now**, **Restore from cloud…** (owner). **Restoring a backup**, **importing a data package** (Windows only), **Reset / Delete all data** replace the data **for everyone**: only the owner's account can do them; the app asks and backs up first, and needs internet.

**Cloud backups:** the owner's computer sends a full backup to the cloud at each **Sync now** and each time the app closes (the newest 10 are kept, compressed), with the original delivery note files. Every day the app also copies `DiBeKho_dulieu-chung_<date>.sqlite` into `sao-luu/`.

**Web page:** open the address the owner gave you and sign in with your name and password. Pick **Tiếng Việt** or **中文** right on the sign-in page (switch later at the top right or in **Settings → General**). It is laid out **like the app** (same buttons in the same places). The web page **only shows** the data: everything that writes (goods in, stock counts, editing products…) is done in the app. The web page also has:
- **Overview** (main-machine role only; the page it opens on): revenue and orders of the period against the same span before, low and negative stock, revenue of the last 12 months, best sellers, best customers, latest orders. Click a row for its details.
- **📤 Stock issue note…** (main-machine role and staff): like the app's. With the owner's account, saving **takes the stock at once** (code W…, the page reloads) and downloads the Excel file to print; with a staff account it only makes the file, and the stock goes down once that file is in the main machine's delivery notes folder (section 3.5). **＋ New customer** empties the customer boxes to type one not in the list yet (tax code and email boxes too). A product name that is not in the list becomes a **★ new product**; while the page is in **中文**, the typed name is the Chinese name and a **Vietnamese name** must be typed in the box just below. **Editing a note** (owner's account only, notes with code A… or W…): open the order in **Orders** → **Edit stock issue note…** → **Save the corrected note**; the note keeps its code, the stock is worked out again and a new Excel file is downloaded. **Draft orders**: **Save as draft** downloads the draft file (no stock taken, no revenue); when the customer confirms, **From a draft…**, pick the draft file (made in the app or on the web) and **Save**.
- The **₫ | ¥** switch at the bottom left (section 3.6) and **Settings → Backup → Export data** (all the shared data as one `.dibekho` package).

**On a phone:** the owner's account (main machine role) opens on **Overview**: the revenue of the period in large figures, orders, running low, below zero, revenue of 12 months, latest orders, best sellers, best customers; the **☰** button at the top left opens **Stock, Orders, Customers, Statistics** and **Sign out**; on those pages **‹** goes back to Overview. Staff and view-only accounts on a phone see Stock only. A tablet (iPad) gets the whole page, as on a computer.

**Moving between pages:** on a phone or iPad **swipe left** for the next page and **swipe right** for the previous one (in the order of the menu); on a computer press **PgDn** / **PgUp**. It does nothing while a window is open. On a table wider than the screen a swipe scrolls the table first; once the table is at its end, the next swipe turns the page.

**Accounts for staff and managers:** only the main machine's login (**maychinh**) can create them, on the web page; nobody else can: **Settings → Accounts → Create account…**, type the user name, pick the role (**Main machine**, **Staff** or **View only**), type the password. The same tab has **Change role…**, **Reset password…** and **Take access away…** for when someone leaves.

**Usage log:** the app sends to the Cloud the buttons pressed, the screens opened and the errors met, so the developer can fix problems and improve the app. **Customer names, file names, phone numbers and paths are hidden before sending**; what you type is never sent. Only the **maychinh** login can read it (web page: **Settings → Logs**), other owner accounts cannot; kept 30 days. To stop it: **Settings → Cloud**, untick **Send the usage log…**.

<sub>Screenshots use made-up data, not real customer data.</sub>
