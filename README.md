# AmiAmi Pre-Order Indexer

Local FastAPI + SQLite dashboard for tracking AmiAmi figure pre-orders, shipping estimates, payment deadlines, order statuses, and multi-currency spending across **JPY**, **GBP**, and **MXN**.

## Features

- **Automated AmiAmi Scraping:** Indexes figure titles, product codes (`gcode`), prices, release windows, and product images using Playwright with a persistent browser profile (`.pw-profile/`).
- **Standalone Currency Converter:** Live `JPY → GBP → MXN` conversion calculator in the header using live exchange rates.
- **Per-Figure, Monthly & Yearly Totals:** Displays individual figure totals (base + shipping) on each card, aggregates totals by order month, and calculates yearly totals across all three currencies with an **Unpaid Only** filter toggle.
- **Order Status & Custom Ledger:** Tracks status (`Pre-Ordered`, `Invoice Ready`, `Paid`, `Shipped`, `Delivered`), AmiAmi order numbers, order dates, custom titles, and notes directly in SQLite (`amiami.db`).
- **One-Click Database Backup:** Downloads a timestamped SQLite snapshot (`amiami_backup_YYYY-MM-DD_HH-MM-SS.db`) via `/api/backup` while saving a local copy to `backups/`.

## Setup & Running (Windows)

1. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1