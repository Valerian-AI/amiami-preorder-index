# Figure Pre-Order Indexer

[![Support on Ko-fi](https://img.shields.io/badge/Ko--fi-Support-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/valerianai)
[![CI](https://github.com/Valerian-AI/amiami-preorder-index/actions/workflows/ci.yml/badge.svg)](https://github.com/Valerian-AI/amiami-preorder-index/actions/workflows/ci.yml)

Keep track of your figure pre-orders from **AmiAmi** and **Good Smile Company** in one place:
prices, release months, payment deadlines, order status and your spending in the currencies
you care about. Everything runs on your own computer.

**Free to use and ad-free.** If it helps you, you can [leave a tip on Ko-fi](https://ko-fi.com/valerianai).
*Español: [README.es.md](README.es.md)*

![Dashboard](docs/screenshots/dashboard.png)

## Features

- **Two shops:** paste an AmiAmi or Good Smile Company product link and the app reads the name,
  price, release month and picture.
- **Your own currencies:** prices are kept in yen and converted into up to three currencies you
  choose (USD, EUR, GBP, MXN, CAD, and about 25 more). Exchange rates come from the free
  [Frankfurter](https://frankfurter.dev) service; offline, the last known rates are used and the
  app says so.
- **Price history:** every price change is recorded. Open the chart on any card to see how the
  price moved, and spot drops at a glance.
- **Payment reminders:** a banner shows payments that are due soon or overdue. You can also turn on
  desktop notifications, or download a calendar file (.ics) with all deadlines and let your
  calendar app remind you, even when this app is closed.
- **Ledger and totals:** status, order number, order month, deadlines, notes, per-month totals and
  a grand or per-year total, with an "unpaid only" filter.
- **English and Spanish**, switchable at any time.
- **Private:** no account, no ads, no tracking. Your orders stay in a file on your computer.
- **Backup** button for your database.

| Price history | Settings |
| --- | --- |
| ![Price history](docs/screenshots/price-history.png) | ![Settings](docs/screenshots/settings.png) |

## Download (Windows)

1. Go to the [latest release](https://github.com/Valerian-AI/amiami-preorder-index/releases/latest)
   and download **FigurePreOrderIndexer.exe**.
2. Double-click it. A window opens and your browser shows the app. Keep the window open while you
   use the app; close it to quit.

You need Windows 10 or 11 with **Microsoft Edge** (already installed) or Google Chrome.

> **Windows may warn you the first time.** The program is not code-signed (certificates cost money),
> so SmartScreen can show "Windows protected your PC". Click **More info**, then **Run anyway**.
> Some antivirus tools also distrust new unsigned programs; this is a common false alarm. To check
> the download, compare its SHA-256 with `SHA256SUMS.txt` from the same release
> (`Get-FileHash FigurePreOrderIndexer.exe` in PowerShell).

Your data is stored in `%LOCALAPPDATA%\FigurePreOrderIndexer`. Use the **Backup** button before
updating, and replace the `.exe` with the newer one to update.

## Using it

1. Paste a product link and click **Index item**.
   - **AmiAmi:** a browser window opens to load the page. Leave it until it closes by itself. If
     AmiAmi shows a security check, complete it in that window and try again. The browser
     remembers it for next time.
   - **Good Smile Company:** read in the background; a browser window only opens if the page
     cannot be read otherwise.
2. Fill in shipping, order date and payment deadline if you know them. For Good Smile Company the
   deadline is pre-filled with an *estimate* (cards are charged about 2 to 3 weeks before
   shipping); edit it when you know the real date.
3. Click **Sync** on a card from time to time to refresh the price and release month. If a page
   cannot be read, your saved values are kept and you are told what was missing.
4. Open **Settings** to choose language, currencies and reminders.

## Troubleshooting

- **"No supported browser was found":** install Microsoft Edge or Google Chrome. To test it, open
  Command Prompt in the folder with the program and run `FigurePreOrderIndexer.exe --check-browser`.
- **The shop shows a security check:** complete it in the browser window that opened, then try again.
- **The page cannot be reached from another device:** on purpose, the app only answers on the
  computer it runs on.
- **Something else:** run `FigurePreOrderIndexer.exe --self-test` and include its output when you
  report the problem.

## Known limits

- Prices and dates come from the shops' web pages, so a redesign can break reading them. The app
  warns you instead of guessing. Please report problems in the
  [issues](https://github.com/Valerian-AI/amiami-preorder-index/issues).
- Good Smile Company pages are read as the Japanese store shows them (prices in yen, shipping
  month rather than an exact day).
- Reminders only pop up while the app is open. The calendar file works anytime.
- Windows only for now; macOS and Linux users can run it from source (below).

## Run from source (developers, macOS, Linux)

Python 3.12 or newer is required.

```
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python launcher.py
```

On Linux/macOS, Microsoft Edge is not assumed: set `FPI_BROWSER=chrome`, or run
`playwright install chromium` once, or point `FPI_BROWSER_PATH` at a Chromium-based browser.
See `.env.example` for all advanced options.

Useful commands:

```
pip install -r requirements-dev.txt
python -m pytest -m "not e2e"          # tests
playwright install chromium && python -m pytest -m e2e    # browser tests
python -m ruff check .                 # lint
npm install && npm run build:css       # rebuild static/css/app.css after changing styles
python tools/make_screenshots.py       # regenerate docs/screenshots from fake demo data
build_exe.bat                          # build dist\FigurePreOrderIndexer.exe on Windows
```

Releases are built by GitHub Actions: pushing a tag such as `v2.0.0` runs the tests, builds the
Windows program, smoke-tests it and attaches it to a release.

## Privacy

No accounts, no analytics, no ads. The only internet traffic is the shop pages you ask it to load
and the exchange-rate lookup. Your orders never leave your computer. The app only accepts
requests from the computer it runs on.

## License

Free to use, **not open source**. See [LICENSE](LICENSE): you may use the program freely, but you
may not copy, redistribute or modify it. Third-party components are listed in
[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). This is an unofficial tool, not affiliated
with AmiAmi or Good Smile Company.
