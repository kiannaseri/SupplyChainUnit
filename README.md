# SupplyChainUnit

Standalone purchasing app for the supply chain unit (Persian, right-to-left, works on phones as an installable PWA).
It is separate from the ERP project and shares nothing with it.

**Persian step-by-step guide for getting and running it: [RUN_FA.md](RUN_FA.md).**

## What it does (stage 1 of a purchase)

1. **Manager** records a need: item code, item name, date the need was announced, quantity, unit, person responsible for
   follow-up (drop-down), priority, description. Typing a known item code fills name, unit and the usual buyer, and shows the
   item's last purchase and last inquiry. The request appears in that buyer's panel at once, with an alert.
2. **Buyer** (person responsible for follow-up) records one or more price inquiries: inquiry date, supplier, unit price,
   payment terms (cash; daily 1–29 days; monthly 1–4 months), freight (yes/no and estimated cost per kg), delivery time in
   working days to the factory gate and what it is counted from (proforma payment; cheque payment for the proforma; design
   announcement or sample approval), and a required note. Then sends them to the manager.
3. **Manager** decides per inquiry: approve, reject (reason required) or temporary, each with the management approval date.
   Approving one closes the others and adds it to purchase history.

Both roles see the last purchases and last inquiries of the item on every request, and a searchable history page.
Alerts: bell with unread count, an alert card and a tone within 30 seconds, and system notifications once allowed on the
device. Items, suppliers and purchase history can be loaded from the company's Excel files (header rows are detected; bank
details, national ids and addresses are never read).

## All tabs (right-hand sidebar, same layout as the approved design)

Dashboard · MRP (need = production target × BOM − stock − on order + safety stock; reorder point; rounded to MOQ/pack; one
click turns a shortage into a purchase request) · Purchase requests · Price inquiries · Purchase orders and follow-up (expected
date from the delivery basis in working days, delay counter, follow-up log with reminders) · Samples and tests · Inbound and
quality control (5 steps, damage %, final decision by the manager; damage and returns open a defect file automatically) ·
Damage and returns (defect follow-up with deadlines, warehouse returns) · Outsourcing (mill / contractor: weight loss and cost
per kg) · Suppliers · Performance (supplier and buyer scores, adjustable weights) · Daily work report (built automatically from
the day's work) · Reminders and alerts (calendar; fires on time in the app and as a device notification) · Reports (about 20
charts on one filter). Tools: new request, purchase history, item parameters (stock, average/max monthly use, lead time, MOQ),
Excel import.

## Test groups (samples and inbound QC)

Every item has a kind — raw material (مواد اولیه), packaging (ملزومات) or product — taken from the company's item coding
(1002/1008/1011 packaging, other 10xx raw, 2xxx–4xxx and 8xxx products) and editable on the item parameters page.
Each kind has test groups. The 26 raw-material groups (creamer, foamer, cocoa, chocolate, coffee, vanilla, spices, herbal,
flavours…) are the sheets of «بایگانی نمونه های ارسالی از واحد زنجیره تامین»; there is also a lab group for bulk materials
(moisture, ash, acid-insoluble ash, colour strength… each against a standard), a packaging group and a final-product group.
Typing an item code picks the group by the item's kind and name; the group used once is remembered for that item. The
manager can edit any group as plain text (Samples → «گروه‌های آزمون»). Importing the archive workbook loads past samples
with their results. `purchasing/data/test_profiles.json` holds only test names and common short answers.

### Incoming QC by item group

The workbook «گروه بندی کالا برای آزمون» defines 18 QC groups (spices, raw tea, herbs, legumes, saffron, coffee/cocoa/mixes,
additives and flavours, cellophane, cartons, boxes, cans and lids, labels, saffron cards/packets, hologram, plastic bags,
glue, tea-bag paper, thread/staples/filters). Each has «بررسی‌های قبل از خرید» (done on the sample: تأیید شد / ناقص / نامربوط)
and «آزمون‌های بعد از خرید» (inbound stage 4: result, unit, limit, قبول / مردود / مشروط, final result, inspector, test date,
corrective action). `purchasing/data/qc_groups.json` bundles the generic test definitions; importing the workbook through
«ورود از اکسل» refreshes them and gives each listed item its group by name (sub-groups mapped to QC groups in `qc.py`).
Items not in the list get a group from their name. A numeric limit (حداکثر ۱۲، حداقل ۳۰، ۱۰-۱۲) suggests the status; the
limits used last time come back for the next load of the same item. A failed load cannot be plainly accepted.

The same import loads the whole «لیست کالاها» (472 products, raw materials and packaging, with main group, sub-group, family
and group code) into a catalog. On «نمونه و آزمون» the user picks گروه کالایی → زیرگروه → محصول (each list filtered by the one
before, plus a name search); the product brings its QC group, and the tests are shown by stage (قبل از خرید by default, or بعد
از خرید, or both) with their description and acceptance criteria. «گروه‌های کالا و آزمون‌ها» shows the «خلاصه گروه‌ها» table
with live counts and every group's tests. Tests are defined per QC group, so products in one sub-group, and sub-groups mapped to
one QC group, share them. Sub-groups 03-xx (رب، نبات، نوشیدنی، کمپوت) have no tests in the workbook.

Damage files and warehouse returns take photos from the camera or the gallery/files. Photos are shrunk on the phone,
re-encoded on the server (EXIF and GPS removed), stored in `data/media/` and shown only to signed-in users.

Accounts created on first run: `tadayon` (manager), `pourhasan`, `akhavan`, `alipour` (buyers). Random first passwords are
printed once and saved to `data/initial-passwords.txt` on that computer only.

## Run

- Windows: double-click `START.bat` (needs Python 3.12 with "Add to PATH"). Update: `UPDATE.bat`.
- macOS / Linux: `./start.sh`.
- Open http://localhost:8000. Data lives in `data/` (SQLite database and `media/` photos); back that folder up.

## Develop

```
python -m venv .venv && .venv/bin/pip install -r requirements.txt
SCU_DEBUG=1 .venv/bin/python manage.py runserver
.venv/bin/python manage.py test purchasing
```

Settings by environment variable: `SCU_DATA_DIR`, `SCU_SECRET_KEY`, `SCU_DEBUG`, `SCU_TRUSTED_ORIGINS` (comma-separated, needed
when served behind HTTPS on a domain). Installing the app on a phone's home screen needs HTTPS (or `localhost`).
