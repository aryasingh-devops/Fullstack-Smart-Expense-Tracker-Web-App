# 💲Smart Expense Tracker Web App

---

## 📖 Overview

Orbit is a responsive, browser-based personal expense tracker. It brings transaction entry, spending summaries, monthly budgets, CSV statements, recurring entries, and a receipt-extraction demo into one small application. Transactions and accounts are saved in a local SQLite database.

The supplied project outline proposed React, Express, Prisma, and PostgreSQL. This workspace was empty and the available machine has Python but not Node.js or Docker, so the app uses Python's standard-library HTTP server, SQLite, and plain JavaScript instead. That keeps the complete app runnable here without installing packages, a database server, or editor extensions. The feature goals and `apps/api` / `apps/web` separation are retained.

---

## 📸 Output Screenshots

![alt text](<Screenshot 2026-12-04 224937.png>)
![alt text](<Screenshot 2026-12-04 224946.png>)

---

## 🎥 Demo Video

https://youtu.be/StYr0fGtS_8?si=yOYltrlTDdflW-bS

---

## 🎯 Problem Statement

Spending data is often scattered across bank exports, receipts, and memory. Without a simple way to bring transactions together, people have trouble seeing where money goes, comparing spending against a plan, or noticing trends. Orbit offers a clear, privacy-conscious local workspace for recording and reviewing that activity.

---

## 💼 Industry Relevance

Personal-finance products and expense-management platforms solve related needs: secure account access, transaction ingestion, categorization, budget monitoring, currency handling, and useful reporting. The same building blocks can support student finance coaching, subscription tracking, small-business bookkeeping, and travel-and-expense tools. Orbit is a local portfolio/demo app, not a financial institution or bank integration.

---

## 🛠️ Tech Stack

- **UI:** HTML, CSS, vanilla JavaScript; responsive layouts and native SVG/CSS charts.
- **API:** Python 3.10+ standard library (`http.server`, `json`, `csv`, `urllib`-compatible HTTP).
- **Database:** SQLite, with foreign keys, indexes, and per-user records.
- **Authentication:** PBKDF2-HMAC-SHA256 password hashes and random, expiring bearer sessions.
- **PWA shell:** Web app manifest and service worker for caching the static app shell. API data still requires the server.
- **Testing:** Python `unittest` against a temporary SQLite database and a local HTTP server.
- **External dependencies:** None. No editor extension is required.

Exchange rates are intentionally fixed demo rates in `apps/api/server.py`; they are not live financial data. Supported currencies are INR, USD, EUR, GBP, CAD, and AUD.

---

## 📄 Dataset

No external dataset is bundled or required. On first run, Orbit creates a demo account with a small, clearly illustrative set of transactions and budgets so the dashboard has usable charts immediately. Newly registered accounts start with categories but no transactions. Users can enter their own transactions or import a CSV with a header row. CSV fields support `Date`, `Description` (or `Memo` / `Merchant`), `Amount`, optional `Type`, and `Currency`. `Debit` and `Credit` columns are also supported. Negative amounts are treated as expenses; use `Type=INCOME` or a credit column for income.

Example:

```csv
Date,Description,Amount,Currency,Type
2026-12-03,Coffee shop,180,INR,EXPENSE
2026-12-05,Salary,45000,INR,INCOME
```

Imports are limited to 2,000 rows and 2 MB per file. The receipt OCR endpoint is a clearly labelled stub that returns sample lines; it does not upload or recognize real images.

---

## 🏛️ Architecture

```text
Browser
  ├── apps/web/index.html, styles.css, app.js
  │     ├── Sign in / account creation
  │     ├── Dashboard, transaction list, budgets, CSV import
  │     └── Same-origin JSON requests
  └── apps/api/server.py
        ├── Authentication and validation
        ├── Transaction, category, budget, report, and import endpoints
        └── data/expenses.sqlite3
```

The Python server serves both the static UI and JSON API from one origin on port `8001`. `data/expenses.sqlite3` is created automatically and excluded from version control. Monetary transaction amounts remain positive and carry an explicit `EXPENSE` or `INCOME` type; a converted `amount_base` is stored for reporting and budgets.

---

## ⚙️ Installation

1. Install Python 3.10 or later and open a terminal in the project folder.
2. No `pip`, `npm`, Docker, database service, or VS Code extension installation is needed.
3. Start the server:

   ```powershell
   python apps\api\server.py
   ```

4. Open [http://127.0.0.1:8001](http://127.0.0.1:8001) in a browser.

The initial demo login is **demo@example.com** with password **demo1234**. Create a separate account to try registration and a different base currency. Change the demo password before using the app beyond local evaluation.

To use a different local port or database file:

```powershell
$env:PORT = "8002"
$env:EXPENSE_DB_PATH = "C:\path\to\expenses.sqlite3"
python apps\api\server.py
```

---

## 📊 Usage

- **Overview:** Review this month's income, spending, net cash flow, budget totals, daily spending, and category breakdown. Use the month selector to view another month.
- **Transactions:** Add income or expenses, set currency/date/category, search and filter the list, delete entries, or mark an entry as a monthly recurring rule. Rule occurrences are realized when the server starts and on subsequent authenticated API requests.
- **Budgets:** Set or update a monthly limit for an expense category, or one overall limit. Progress uses transaction values converted into the account's base currency.
- **Import data:** Select a CSV statement to import supported rows. The receipt button demonstrates sample OCR output only.
- **Accounts:** Register with an email, password, and base currency, or use the demo account. Sign out from the profile area.

All data stays in the local SQLite database unless the user chooses to expose the server or database elsewhere. This development server binds to `127.0.0.1` by default and is not hardened for public internet deployment.

---

## 🧩 Results

The app provides:

- A working local login/register flow and per-user data isolation.
- Transaction create/list/delete, keyword-based category suggestions, and multi-currency conversion using clearly identified demo rates.
- Monthly cash-flow summaries and responsive spending visualizations.
- Category and overall monthly budgets.
- CSV import with row-level error reporting, a receipt OCR stub, and monthly recurring rules.
- A responsive interface with a cacheable PWA shell.

Check the app behavior locally by running the test suite. Tests use an isolated temporary database and do not modify the demo user's data:

```powershell
python -m unittest discover -s tests -v
```

---

## 📝 Learning Outcomes

- Structuring a small full-stack app into static UI, JSON API, and persistence layers.
- Designing authenticated, per-user transaction and budget data.
- Validating inputs, protecting password hashes, and handling API errors explicitly.
- Importing and validating statement rows with Python's CSV tools.
- Converting currencies consistently for summaries and budgets.
- Building responsive dashboards and accessible forms without a frontend build tool.
- Testing HTTP endpoints and business behavior against a temporary SQLite database.

---

## 📂 Security and Production Notes

Orbit is for local learning and demonstration, not production finance use. The built-in HTTP server has no TLS, login rate limiting, email verification, bank connection, live exchange-rate provider, or production secret management. Do not expose it directly to the internet or enter real banking credentials. Use HTTPS, a production web server, rate limiting, managed secrets, stronger session controls, backups, and a security review before adapting the project for real users.
