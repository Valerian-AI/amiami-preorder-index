# Changelog

## 2.0.0

**New**
- **Good Smile Company** support next to AmiAmi. Paste a product link from either shop; the app
  detects which one it is.
- **Price history chart** for every item, with price-change badges on the cards.
- **Payment reminders**: a banner for payments that are due soon or overdue, optional desktop
  notifications while the app is open, and a calendar file (.ics) with all payment deadlines.
- **Configurable currencies**: choose up to three display currencies in Settings.
- **Spanish translation** of the whole app (English and Spanish; switch with EN/ES).
- **Windows program**: a single `FigurePreOrderIndexer.exe`, no Python needed.
- Works fully offline: styles and scripts are bundled, nothing is loaded from the internet.
- Automated tests and GitHub Actions (tests on Windows and Linux, Windows build on release).

**Improved**
- A page that cannot be read (for example a security check) never overwrites your saved price,
  name or release month, and the app tells you what was missing.
- Release months and prices are read more carefully; invalid product codes are rejected.
- Prices are only added to the history when they change.
- Totals have a year picker; order months are stored as `YYYY-MM`.
- Exchange rates remember the last good values and say clearly when they are offline.
- The app refuses requests that come from other websites.

**Upgrading from 1.x**: your database is upgraded automatically. Back it up first (Backup button).

## 1.x

- First public versions: AmiAmi tracking, ledger, monthly totals, GBP and MXN conversion.
