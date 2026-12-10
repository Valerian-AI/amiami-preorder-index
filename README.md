# AmiAmi Pre-Order Indexer

Local FastAPI + SQLite dashboard for tracking AmiAmi figure pre-orders, shipping estimates, payment deadlines, order statuses, and multi-currency spending across **JPY**, **GBP**, and **MXN**.

Everything runs on your own computer. Your orders are stored in a local SQLite file and never leave it.

> Unofficial personal tool, not affiliated with AmiAmi. It only loads a product page when you add or sync an item, one at a time.

## Features

- **Automated AmiAmi Scraping:** Indexes figure titles, product codes (`gcode`), prices, release months, and product images using Playwright with a persistent browser profile (`.pw-profile/`).
- **Safe re-syncs:** If a page can't be read (for example a security check), the app keeps your saved price and name instead of overwriting them, and tells you what was missing.
- **Standalone Currency Converter:** `JPY → GBP → MXN` calculator in the header. Rates come from the Frankfurter API; if they can't be fetched the header says **Offline rates (may be outdated)**.
- **Per-Figure, Monthly & Yearly Totals:** Totals (base + shipping) on each card, totals by order month, and a **Year** picker for the bottom total (All years, or a single year), all in three currencies, with an **Unpaid Only** filter.
- **Order Status & Custom Ledger:** Tracks status (`Pre-Ordered`, `Invoice Ready`, `Paid`, `Shipped`, `Delivered`), AmiAmi order numbers, order dates, custom titles, and notes directly in SQLite (`amiami.db`). Order months are stored as `YYYY-MM` so they sort correctly.
- **One-Click Database Backup:** Downloads a timestamped SQLite snapshot (`amiami_backup_YYYY-MM-DD_HH-MM-SS.db`) via `/api/backup` while saving a local copy to `backups/`.

## Requirements

- Python 3.12 or newer (the versions pinned in `requirements.txt` need it; check with `python --version`)
- Windows is the setup this project was built on. The app is plain Python, so macOS/Linux should work too with the equivalent commands (see the note below).

## Setup & Running (Windows)

1. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   If PowerShell blocks the script, run `Set-ExecutionPolicy -Scope Process Bypass` first, or use `.venv\Scripts\activate.bat` in Command Prompt.

2. **Install the dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Download the browser Playwright uses (one time):**
   ```powershell
   playwright install chromium
   ```

4. **Start the app:**
   ```powershell
   uvicorn main:app --host 127.0.0.1 --port 8000
   ```
   or double-click `start.bat` (it also opens your browser).

5. Open <http://127.0.0.1:8000>.

**macOS / Linux:** activate with `source .venv/bin/activate`, then use the same `pip`, `playwright` and `uvicorn` commands. `start.bat` is Windows-only.

## Using it

1. Paste an AmiAmi product URL (for example `https://www.amiami.com/eng/detail/?gcode=FIGURE-123456`), add your estimated shipping and order details, and click **Index Item**.
2. A Chromium window opens to load the page. Leave it open until it closes by itself.
3. If AmiAmi shows a security check, complete it in that window and try again. The browser profile in `.pw-profile/` remembers it for next time. Don't run the browser hidden (headless) for this reason.
4. Use **Sync** on a card to refresh price and release month later. A price history is kept in the database.

If a price, name or release month can't be read, you'll get a message saying so. You can edit those fields by hand in the ledger table.

## Settings

Optional settings go in a local `.env` file, which git ignores. Copy `.env.example` to `.env` and edit it:

| Setting | What it does | Default |
| --- | --- | --- |
| `AMIAMI_DEFAULT_ORDERED_BY` | Name pre-filled in the "Ordered By" field | `Me` |
| `AMIAMI_FX_API_URL` | Exchange-rate endpoint | `https://api.frankfurter.app/latest` |

## Your data

- `amiami.db` (your orders), `backups/`, `.pw-profile/` (browser session) and `.env` are listed in `.gitignore`, so they are not uploaded to GitHub.
- Downloaded product images in `static/images/` are also ignored. Remove that line from `.gitignore` if you want them in the repo.
- Use the backup button before upgrading or moving the project.

## Project layout

| File | Purpose |
| --- | --- |
| `main.py` | FastAPI app and API routes |
| `scraper.py` | Playwright scraper and page parsing |
| `database.py` | SQLite schema, migrations and month normalization |
| `config.py` | Settings (`.env` support) |
| `templates/index.html` | Dashboard (Alpine.js + Tailwind from CDN) |
| `start.bat` | Windows launcher |

## Troubleshooting

- **"Virtual environment not found":** run steps 1 to 3 above once in this folder.
- **Playwright says the browser is missing:** run `playwright install chromium`.
- **Price shows 0 or the name is just the product code:** the page layout may have changed or a security check blocked it. Sync again with the browser visible, or fill the fields in by hand.
- **Header says "Offline rates":** the exchange-rate service couldn't be reached. Totals use the last known (or built-in) rates until it can.
