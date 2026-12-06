from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "apps" / "web"
DB_PATH = Path(os.environ.get("EXPENSE_DB_PATH", ROOT / "data" / "expenses.sqlite3"))
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8001"))
PASSWORD_ITERATIONS = 310_000
MAX_REQUEST_BYTES = 2_500_000
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo1234"

DEFAULT_CATEGORIES = [
    ("Food & dining", "EXPENSE", "🍜"),
    ("Transport", "EXPENSE", "🚕"),
    ("Housing", "EXPENSE", "🏠"),
    ("Shopping", "EXPENSE", "🛍️"),
    ("Utilities", "EXPENSE", "💡"),
    ("Health", "EXPENSE", "💊"),
    ("Entertainment", "EXPENSE", "🎟️"),
    ("Other expenses", "EXPENSE", "✦"),
    ("Salary", "INCOME", "↗"),
    ("Freelance", "INCOME", "✳"),
    ("Other income", "INCOME", "＋"),
]

CATEGORY_RULES = [
    (("uber", "ola", "taxi", "metro", "bus", "fuel", "petrol"), "Transport"),
    (("zomato", "swiggy", "cafe", "coffee", "restaurant", "grocery", "food"), "Food & dining"),
    (("amazon", "flipkart", "shopping", "store"), "Shopping"),
    (("rent", "landlord", "mortgage"), "Housing"),
    (("electricity", "internet", "water", "mobile", "utility"), "Utilities"),
    (("pharmacy", "doctor", "hospital", "clinic"), "Health"),
    (("movie", "netflix", "concert", "game"), "Entertainment"),
]

FX_TO_INR = {"INR": 1.0, "USD": 83.0, "EUR": 90.0, "GBP": 105.0, "CAD": 61.0, "AUD": 55.0}


class APIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@contextmanager
def database() -> Any:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def password_hash(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return salt, derived


def init_db() -> None:
    with database() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT 'INR',
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS demo_seeded (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('EXPENSE', 'INCOME')),
                icon TEXT NOT NULL DEFAULT '✦',
                UNIQUE(user_id, name, type)
            );
            CREATE TABLE IF NOT EXISTS recurring_rules (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                amount REAL NOT NULL CHECK(amount > 0),
                currency TEXT NOT NULL,
                category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                description TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('EXPENSE', 'INCOME')),
                period TEXT NOT NULL CHECK(period IN ('weekly', 'monthly')),
                next_date TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                amount REAL NOT NULL CHECK(amount > 0),
                amount_base REAL NOT NULL CHECK(amount_base > 0),
                currency TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                kind TEXT NOT NULL CHECK(kind IN ('EXPENSE', 'INCOME')),
                date TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'manual' CHECK(source IN ('manual', 'csv', 'recurring')),
                recurring_id INTEGER REFERENCES recurring_rules(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                category_id INTEGER REFERENCES categories(id) ON DELETE CASCADE,
                amount REAL NOT NULL CHECK(amount > 0),
                currency TEXT NOT NULL,
                period TEXT NOT NULL DEFAULT 'monthly' CHECK(period = 'monthly'),
                start_on TEXT NOT NULL,
                UNIQUE(user_id, category_id, period)
            );
            CREATE INDEX IF NOT EXISTS transactions_user_date ON transactions(user_id, date DESC);
            CREATE INDEX IF NOT EXISTS budgets_user ON budgets(user_id);
            """
        )
        user = connection.execute("SELECT id FROM users WHERE email = ?", (DEMO_EMAIL,)).fetchone()
        if user is None:
            salt, hashed = password_hash(DEMO_PASSWORD)
            cursor = connection.execute(
                "INSERT INTO users (email, name, currency, password_salt, password_hash) VALUES (?, ?, 'INR', ?, ?)",
                (DEMO_EMAIL, "Demo User", salt, hashed),
            )
            user_id = cursor.lastrowid
            connection.executemany(
                "INSERT INTO categories (user_id, name, type, icon) VALUES (?, ?, ?, ?)",
                [(user_id, *category) for category in DEFAULT_CATEGORIES],
            )
        else:
            user_id = user["id"]
            connection.executemany(
                "INSERT OR IGNORE INTO categories (user_id, name, type, icon) VALUES (?, ?, ?, ?)",
                [(user_id, *category) for category in DEFAULT_CATEGORIES],
            )
        seeded = connection.execute("SELECT user_id FROM demo_seeded WHERE user_id = ?", (user_id,)).fetchone()
        if seeded is None:
            demo_user = connection.execute(
                "SELECT currency FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            categories = {
                row["name"]: row["id"]
                for row in connection.execute(
                    "SELECT id, name FROM categories WHERE user_id = ?", (user_id,)
                ).fetchall()
            }
            today = date.today()
            examples = [
                (72_000, "Monthly salary", "Salary", "INCOME", 0),
                (18_500, "Monthly rent", "Housing", "EXPENSE", 1),
                (1_320, "Fresh produce & groceries", "Food & dining", "EXPENSE", 2),
                (340, "Metro recharge", "Transport", "EXPENSE", 0),
                (560, "Lunch at Zomato", "Food & dining", "EXPENSE", 1),
                (1_890, "Electricity bill", "Utilities", "EXPENSE", 2),
                (799, "Streaming subscription", "Entertainment", "EXPENSE", 3),
                (2_499, "Online order", "Shopping", "EXPENSE", 0),
            ]
            for amount, description, category, kind, offset in examples:
                transaction_date = today - timedelta(days=offset)
                if (transaction_date.year, transaction_date.month) != (today.year, today.month):
                    transaction_date = today.replace(day=1)
                amount_base = convert_to_base(amount, demo_user["currency"], demo_user["currency"])
                connection.execute(
                    """INSERT INTO transactions
                       (user_id, amount, amount_base, currency, description, category_id, kind, date, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'manual')""",
                    (
                        user_id,
                        amount,
                        amount_base,
                        demo_user["currency"],
                        description,
                        categories[category],
                        kind,
                        transaction_date.isoformat(),
                    ),
                )
            for category, amount in (("Food & dining", 8_000), ("Transport", 2_500), ("Housing", 20_000)):
                connection.execute(
                    """INSERT INTO budgets (user_id, category_id, amount, currency, start_on)
                       VALUES (?, ?, ?, ?, ?)""",
                    (user_id, categories[category], amount, demo_user["currency"], today.replace(day=1).isoformat()),
                )
            connection.execute("INSERT INTO demo_seeded (user_id) VALUES (?)", (user_id,))


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def parse_iso_date(value: Any) -> str:
    if not isinstance(value, str):
        raise APIError(400, "A valid date is required.")
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError as error:
        raise APIError(400, "Date must use YYYY-MM-DD format.") from error


def parse_amount(value: Any) -> float:
    if isinstance(value, bool):
        raise APIError(400, "Amount must be a positive number.")
    try:
        amount = float(value)
    except (TypeError, ValueError) as error:
        raise APIError(400, "Amount must be a positive number.") from error
    if not (0 < amount <= 1_000_000_000):
        raise APIError(400, "Amount must be greater than zero and at most 1,000,000,000.")
    return round(amount, 2)


def convert_to_base(amount: float, currency: str, base_currency: str) -> float:
    if currency not in FX_TO_INR or base_currency not in FX_TO_INR:
        raise APIError(400, "That currency is not supported.")
    return round(amount * FX_TO_INR[currency] / FX_TO_INR[base_currency], 2)


def choose_category(connection: sqlite3.Connection, user_id: int, description: str, kind: str) -> int | None:
    lowered = description.casefold()
    for keywords, category_name in CATEGORY_RULES:
        if any(keyword in lowered for keyword in keywords):
            row = connection.execute(
                "SELECT id FROM categories WHERE user_id = ? AND type = 'EXPENSE' AND name = ?",
                (user_id, category_name),
            ).fetchone()
            if row:
                return int(row["id"])
    row = connection.execute(
        "SELECT id FROM categories WHERE user_id = ? AND type = ? AND name = ?",
        (user_id, kind, "Other expenses" if kind == "EXPENSE" else "Other income"),
    ).fetchone()
    return int(row["id"]) if row else None


def transaction_json(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "amount": row["amount"],
        "amountBase": row["amount_base"],
        "currency": row["currency"],
        "description": row["description"],
        "categoryId": row["category_id"],
        "categoryName": row["category_name"],
        "categoryIcon": row["category_icon"],
        "kind": row["kind"],
        "date": row["date"],
        "source": row["source"],
        "recurring": row["recurring_id"] is not None,
    }


class ExpenseHandler(BaseHTTPRequestHandler):
    server_version = "SmartExpenseTracker/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def send_bytes(self, status: int, content: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status: int, value: Any) -> None:
        self.send_bytes(status, json_bytes(value), "application/json; charset=utf-8")

    def read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise APIError(400, "Invalid request length.") from error
        if length > MAX_REQUEST_BYTES:
            raise APIError(413, "Request is too large.")
        if length <= 0:
            return {}
        try:
            value = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise APIError(400, "Request body must be valid JSON.") from error
        if not isinstance(value, dict):
            raise APIError(400, "Request body must be a JSON object.")
        return value

    def authenticate(self) -> sqlite3.Row:
        authorization = self.headers.get("Authorization", "")
        if not authorization.startswith("Bearer "):
            raise APIError(401, "Please sign in to continue.")
        token = authorization[7:].strip()
        if not token or len(token) > 256:
            raise APIError(401, "Your session is invalid or has expired.")
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with database() as connection:
            user = connection.execute(
                """SELECT users.id, users.email, users.name, users.currency
                   FROM sessions JOIN users ON users.id = sessions.user_id
                   WHERE sessions.token_hash = ? AND sessions.expires_at > ?""",
                (token_hash, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            ).fetchone()
        if user is None:
            raise APIError(401, "Your session is invalid or has expired.")
        return user

    def do_GET(self) -> None:
        try:
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                self.handle_get_api(path, parse_qs(urlsplit(self.path).query))
            else:
                self.serve_static(path)
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
        except (sqlite3.Error, OSError) as error:
            sys.stderr.write(f"GET failed: {error}\n")
            self.send_json(500, {"error": "The request could not be completed. Please try again."})

    def do_POST(self) -> None:
        try:
            path = urlsplit(self.path).path
            body = self.read_json()
            if path in ("/api/auth/login", "/api/auth/register"):
                self.handle_auth(path, body)
                return
            user = self.authenticate()
            realize_recurring_transactions()
            if path == "/api/auth/logout":
                token = self.headers.get("Authorization", "")[7:].strip()
                with database() as connection:
                    connection.execute(
                        "DELETE FROM sessions WHERE token_hash = ?",
                        (hashlib.sha256(token.encode("utf-8")).hexdigest(),),
                    )
                self.send_json(200, {"ok": True})
            elif path == "/api/transactions":
                self.create_transaction(user, body)
            elif path == "/api/categories":
                self.create_category(user, body)
            elif path == "/api/budgets":
                self.save_budget(user, body)
            elif path == "/api/import/csv":
                self.import_csv(user, body)
            elif path == "/api/import/ocr":
                self.send_json(
                    200,
                    {
                        "lines": [
                            "Café Latte — 180.00 INR",
                            "GST — 9.00 INR",
                            "Total — 189.00 INR",
                        ],
                        "notice": "Demo preview only. Connect an OCR provider to read real receipts.",
                    },
                )
            else:
                raise APIError(404, "Endpoint not found.")
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
        except sqlite3.IntegrityError as error:
            message = "That item already exists or refers to an invalid category."
            if "UNIQUE constraint failed: users.email" in str(error):
                message = "An account with that email already exists."
            self.send_json(409, {"error": message})
        except (sqlite3.Error, OSError) as error:
            sys.stderr.write(f"POST failed: {error}\n")
            self.send_json(500, {"error": "The request could not be completed. Please try again."})

    def do_DELETE(self) -> None:
        try:
            user = self.authenticate()
            realize_recurring_transactions()
            match = re.fullmatch(r"/api/transactions/(\d+)", urlsplit(self.path).path)
            if not match:
                raise APIError(404, "Endpoint not found.")
            with database() as connection:
                result = connection.execute(
                    "DELETE FROM transactions WHERE id = ? AND user_id = ?",
                    (int(match.group(1)), user["id"]),
                )
            if result.rowcount == 0:
                raise APIError(404, "Transaction not found.")
            self.send_json(200, {"ok": True})
        except APIError as error:
            self.send_json(error.status, {"error": str(error)})
        except sqlite3.Error as error:
            sys.stderr.write(f"DELETE failed: {error}\n")
            self.send_json(500, {"error": "The request could not be completed. Please try again."})

    def serve_static(self, path: str) -> None:
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
            "/icon.svg": ("icon.svg", "image/svg+xml"),
            "/service-worker.js": ("service-worker.js", "text/javascript; charset=utf-8"),
        }
        asset = files.get(path)
        if asset is None:
            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
            return
        filename, content_type = asset
        try:
            content = (WEB_ROOT / filename).read_bytes()
        except OSError:
            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
            return
        self.send_bytes(200, content, content_type)

    def handle_auth(self, path: str, body: dict[str, Any]) -> None:
        email = body.get("email")
        password = body.get("password")
        if not isinstance(email, str) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()) or len(email) > 254:
            raise APIError(400, "Enter a valid email address.")
        if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
            raise APIError(400, "Password must be between 8 and 128 characters.")
        email = email.strip().lower()
        with database() as connection:
            if path == "/api/auth/register":
                name = body.get("name", "")
                currency = body.get("currency", "INR")
                if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
                    raise APIError(400, "Name must be between 1 and 60 characters.")
                if currency not in FX_TO_INR:
                    raise APIError(400, "Choose a supported base currency.")
                salt, hashed = password_hash(password)
                cursor = connection.execute(
                    "INSERT INTO users (email, name, currency, password_salt, password_hash) VALUES (?, ?, ?, ?, ?)",
                    (email, name.strip(), currency, salt, hashed),
                )
                user_id = cursor.lastrowid
                connection.executemany(
                    "INSERT INTO categories (user_id, name, type, icon) VALUES (?, ?, ?, ?)",
                    [(user_id, *category) for category in DEFAULT_CATEGORIES],
                )
            else:
                account = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
                if account is None:
                    raise APIError(401, "Email or password is incorrect.")
                candidate = hashlib.pbkdf2_hmac(
                    "sha256", password.encode("utf-8"), account["password_salt"], PASSWORD_ITERATIONS
                )
                if not hmac.compare_digest(candidate, account["password_hash"]):
                    raise APIError(401, "Email or password is incorrect.")
                user_id = account["id"]
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(timespec="seconds")
            connection.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (token_hash, user_id, expires),
            )
            user = connection.execute(
                "SELECT id, email, name, currency FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        self.send_json(
            200 if path.endswith("login") else 201,
            {"token": token, "user": dict(user)},
        )

    def handle_get_api(self, path: str, query: dict[str, list[str]]) -> None:
        if path == "/api/health":
            self.send_json(200, {"ok": True})
            return
        user = self.authenticate()
        realize_recurring_transactions()
        if path == "/api/me":
            self.send_json(200, dict(user))
            return
        if path == "/api/categories":
            with database() as connection:
                rows = connection.execute(
                    "SELECT id, name, type, icon FROM categories WHERE user_id = ? ORDER BY type, name",
                    (user["id"],),
                ).fetchall()
            self.send_json(200, [dict(row) for row in rows])
            return
        if path == "/api/transactions":
            self.list_transactions(user, query)
            return
        if path == "/api/reports/summary":
            self.report_summary(user, query)
            return
        if path == "/api/budgets":
            self.list_budgets(user)
            return
        raise APIError(404, "Endpoint not found.")

    def list_transactions(self, user: sqlite3.Row, query: dict[str, list[str]]) -> None:
        conditions = ["t.user_id = ?"]
        params: list[Any] = [user["id"]]
        search = query.get("q", [""])[0].strip()[:100]
        if search:
            conditions.append("(t.description LIKE ? OR c.name LIKE ?)")
            params.extend((f"%{search}%", f"%{search}%"))
        kind = query.get("type", [""])[0].upper()
        if kind in ("INCOME", "EXPENSE"):
            conditions.append("t.kind = ?")
            params.append(kind)
        month = query.get("month", [""])[0]
        if month:
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                raise APIError(400, "Month must use YYYY-MM format.")
            conditions.append("substr(t.date, 1, 7) = ?")
            params.append(month)
        try:
            page = max(1, min(int(query.get("page", ["1"])[0]), 10_000))
        except ValueError as error:
            raise APIError(400, "Page must be a positive integer.") from error
        limit = 100
        where = " AND ".join(conditions)
        with database() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM transactions t LEFT JOIN categories c ON c.id = t.category_id WHERE {where}",
                params,
            ).fetchone()[0]
            rows = connection.execute(
                f"""SELECT t.*, c.name AS category_name, c.icon AS category_icon
                    FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
                    WHERE {where} ORDER BY t.date DESC, t.id DESC LIMIT ? OFFSET ?""",
                [*params, limit, (page - 1) * limit],
            ).fetchall()
        self.send_json(200, {"items": [transaction_json(row) for row in rows], "total": total, "page": page})

    def report_summary(self, user: sqlite3.Row, query: dict[str, list[str]]) -> None:
        month = query.get("month", [date.today().strftime("%Y-%m")])[0]
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise APIError(400, "Month must use YYYY-MM format.")
        try:
            start = date.fromisoformat(month + "-01")
        except ValueError as error:
            raise APIError(400, "Month is invalid.") from error
        end = date(start.year + (start.month == 12), 1 if start.month == 12 else start.month + 1, 1)
        with database() as connection:
            rows = connection.execute(
                """SELECT t.*, c.name AS category_name, c.icon AS category_icon
                   FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
                   WHERE t.user_id = ? AND t.date >= ? AND t.date < ? ORDER BY t.date""",
                (user["id"], start.isoformat(), end.isoformat()),
            ).fetchall()
            budget_rows = connection.execute(
                """SELECT b.amount, c.name AS category_name
                   FROM budgets b LEFT JOIN categories c ON c.id = b.category_id
                   WHERE b.user_id = ?""",
                (user["id"],),
            ).fetchall()
        income = sum(row["amount_base"] for row in rows if row["kind"] == "INCOME")
        expense = sum(row["amount_base"] for row in rows if row["kind"] == "EXPENSE")
        category_totals: dict[str, float] = {}
        daily_totals: dict[str, float] = {}
        for row in rows:
            if row["kind"] != "EXPENSE":
                continue
            category = row["category_name"] or "Uncategorised"
            category_totals[category] = category_totals.get(category, 0) + row["amount_base"]
            daily_totals[row["date"]] = daily_totals.get(row["date"], 0) + row["amount_base"]
        budget_total = sum(row["amount"] for row in budget_rows)
        self.send_json(
            200,
            {
                "month": month,
                "currency": user["currency"],
                "monthIncome": round(income, 2),
                "monthSpend": round(expense, 2),
                "net": round(income - expense, 2),
                "transactionCount": len(rows),
                "budgetTotal": round(budget_total, 2),
                "categoryBreakdown": [
                    {"name": name, "amount": round(amount, 2)}
                    for name, amount in sorted(category_totals.items(), key=lambda item: -item[1])
                ],
                "dailySpend": [{"date": key, "amount": round(value, 2)} for key, value in sorted(daily_totals.items())],
            },
        )

    def list_budgets(self, user: sqlite3.Row) -> None:
        month = date.today().strftime("%Y-%m")
        with database() as connection:
            rows = connection.execute(
                """SELECT b.id, b.category_id, b.amount, b.currency, b.period, b.start_on,
                          c.name AS category_name, c.icon AS category_icon,
                          COALESCE(SUM(CASE WHEN t.kind = 'EXPENSE' THEN t.amount_base ELSE 0 END), 0) AS spent
                   FROM budgets b LEFT JOIN categories c ON c.id = b.category_id
                   LEFT JOIN transactions t ON t.user_id = b.user_id
                     AND (b.category_id IS NULL OR t.category_id = b.category_id)
                     AND t.date >= ? AND t.date < date(?, '+1 month')
                   WHERE b.user_id = ? GROUP BY b.id ORDER BY c.name""",
                (month + "-01", month + "-01", user["id"]),
            ).fetchall()
        self.send_json(
            200,
            [
                {
                    "id": row["id"],
                    "categoryId": row["category_id"],
                    "categoryName": row["category_name"] or "All categories",
                    "categoryIcon": row["category_icon"] or "✦",
                    "amount": row["amount"],
                    "currency": row["currency"],
                    "period": row["period"],
                    "startOn": row["start_on"],
                    "spent": round(row["spent"], 2),
                }
                for row in rows
            ],
        )

    def create_category(self, user: sqlite3.Row, body: dict[str, Any]) -> None:
        name = body.get("name")
        kind = body.get("type")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40:
            raise APIError(400, "Category name must be between 1 and 40 characters.")
        if kind not in ("EXPENSE", "INCOME"):
            raise APIError(400, "Category type must be EXPENSE or INCOME.")
        icon = body.get("icon", "✦")
        if not isinstance(icon, str) or len(icon) > 8:
            raise APIError(400, "Category icon is invalid.")
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO categories (user_id, name, type, icon) VALUES (?, ?, ?, ?)",
                (user["id"], name.strip(), kind, icon),
            )
            row = connection.execute(
                "SELECT id, name, type, icon FROM categories WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        self.send_json(201, dict(row))

    def create_transaction(self, user: sqlite3.Row, body: dict[str, Any]) -> None:
        amount = parse_amount(body.get("amount"))
        currency = body.get("currency", user["currency"])
        if not isinstance(currency, str):
            raise APIError(400, "Currency must be a three-letter code.")
        currency = currency.upper()
        if currency not in FX_TO_INR:
            raise APIError(400, "That currency is not supported.")
        kind = body.get("kind", "EXPENSE")
        if kind not in ("EXPENSE", "INCOME"):
            raise APIError(400, "Transaction type must be EXPENSE or INCOME.")
        description = body.get("description", "")
        if not isinstance(description, str) or len(description) > 160:
            raise APIError(400, "Description must be at most 160 characters.")
        transaction_date = parse_iso_date(body.get("date", date.today().isoformat()))
        recurring = body.get("recurring", False)
        period = body.get("period", "monthly")
        if not isinstance(recurring, bool) or (recurring and period not in ("weekly", "monthly")):
            raise APIError(400, "Recurring transactions must be weekly or monthly.")
        amount_base = convert_to_base(amount, currency, user["currency"])
        with database() as connection:
            category_id = body.get("categoryId")
            if category_id in (None, ""):
                category_id = choose_category(connection, user["id"], description, kind)
            else:
                try:
                    category_id = int(category_id)
                except (TypeError, ValueError) as error:
                    raise APIError(400, "Category is invalid.") from error
                category = connection.execute(
                    "SELECT id FROM categories WHERE id = ? AND user_id = ? AND type = ?",
                    (category_id, user["id"], kind),
                ).fetchone()
                if category is None:
                    raise APIError(400, "Choose a category matching this transaction type.")
            recurring_id = None
            if recurring:
                next_date = date.fromisoformat(transaction_date)
                next_date = next_date + timedelta(days=7 if period == "weekly" else 0)
                if period == "monthly":
                    next_date = add_month(next_date)
                cursor = connection.execute(
                    """INSERT INTO recurring_rules
                       (user_id, amount, currency, category_id, description, kind, period, next_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (user["id"], amount, currency, category_id, description.strip(), kind, period, next_date.isoformat()),
                )
                recurring_id = cursor.lastrowid
            cursor = connection.execute(
                """INSERT INTO transactions
                   (user_id, amount, amount_base, currency, description, category_id, kind, date, recurring_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user["id"],
                    amount,
                    amount_base,
                    currency,
                    description.strip(),
                    category_id,
                    kind,
                    transaction_date,
                    recurring_id,
                ),
            )
            row = connection.execute(
                """SELECT t.*, c.name AS category_name, c.icon AS category_icon
                   FROM transactions t LEFT JOIN categories c ON c.id = t.category_id WHERE t.id = ?""",
                (cursor.lastrowid,),
            ).fetchone()
        self.send_json(201, transaction_json(row))

    def save_budget(self, user: sqlite3.Row, body: dict[str, Any]) -> None:
        amount = parse_amount(body.get("amount"))
        category_id = body.get("categoryId")
        if category_id not in (None, ""):
            try:
                category_id = int(category_id)
            except (TypeError, ValueError) as error:
                raise APIError(400, "Category is invalid.") from error
            with database() as connection:
                category = connection.execute(
                    "SELECT id FROM categories WHERE id = ? AND user_id = ? AND type = 'EXPENSE'",
                    (category_id, user["id"]),
                ).fetchone()
            if category is None:
                raise APIError(400, "Choose one of your expense categories.")
        else:
            category_id = None
        start_on = parse_iso_date(body.get("startOn", date.today().replace(day=1).isoformat()))
        with database() as connection:
            existing = connection.execute(
                "SELECT id FROM budgets WHERE user_id = ? AND category_id IS ? AND period = 'monthly'",
                (user["id"], category_id),
            ).fetchone()
            if existing:
                connection.execute(
                    "UPDATE budgets SET amount = ?, currency = ?, start_on = ? WHERE id = ?",
                    (amount, user["currency"], start_on, existing["id"]),
                )
            else:
                connection.execute(
                    "INSERT INTO budgets (user_id, category_id, amount, currency, start_on) VALUES (?, ?, ?, ?, ?)",
                    (user["id"], category_id, amount, user["currency"], start_on),
                )
        self.send_json(201, {"ok": True})

    def import_csv(self, user: sqlite3.Row, body: dict[str, Any]) -> None:
        content = body.get("content")
        if not isinstance(content, str) or not content.strip():
            raise APIError(400, "Choose a CSV file with transaction rows.")
        if len(content.encode("utf-8")) > 2_000_000:
            raise APIError(413, "CSV files must be smaller than 2 MB.")
        try:
            reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
            if not reader.fieldnames:
                raise APIError(400, "CSV must have a header row.")
            headers = {header.strip().casefold() for header in reader.fieldnames if header}
            if not ({"amount", "debit", "credit"} & headers):
                raise APIError(400, "CSV needs an Amount, Debit, or Credit column.")
            rows = list(reader)
        except csv.Error as error:
            raise APIError(400, "Could not read this CSV file.") from error
        if len(rows) > 2000:
            raise APIError(413, "Import up to 2,000 transactions at a time.")
        imported = 0
        errors: list[str] = []
        with database() as connection:
            for index, row in enumerate(rows, start=2):
                normalized = {str(key).strip().casefold(): value for key, value in row.items() if key}
                try:
                    raw_kind = str(normalized.get("type") or "").strip().upper()
                    debit = str(normalized.get("debit") or "").strip()
                    credit = str(normalized.get("credit") or "").strip()
                    if debit and not credit:
                        raw_amount, raw_kind = debit, "EXPENSE"
                    elif credit and not debit:
                        raw_amount, raw_kind = credit, "INCOME"
                    else:
                        raw_amount = normalized.get("amount")
                    parsed_amount = float(str(raw_amount).replace(",", "").replace("$", "").replace("₹", "").strip())
                    if parsed_amount < 0 and raw_kind not in ("INCOME", "EXPENSE"):
                        raw_kind = "EXPENSE"
                    amount = parse_amount(abs(parsed_amount))
                    raw_date = normalized.get("date") or normalized.get("transaction date") or date.today().isoformat()
                    transaction_date = parse_iso_date(str(raw_date).strip())
                    currency = str(normalized.get("currency") or user["currency"]).strip().upper()
                    if currency not in FX_TO_INR:
                        raise APIError(400, "unsupported currency")
                    description = str(normalized.get("description") or normalized.get("memo") or normalized.get("merchant") or "Imported transaction").strip()[:160]
                    kind = raw_kind if raw_kind in ("EXPENSE", "INCOME") else "EXPENSE"
                    category_id = choose_category(connection, user["id"], description, kind)
                    amount_base = convert_to_base(amount, currency, user["currency"])
                    connection.execute(
                        """INSERT INTO transactions
                           (user_id, amount, amount_base, currency, description, category_id, kind, date, source)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'csv')""",
                        (user["id"], amount, amount_base, currency, description, category_id, kind, transaction_date),
                    )
                    imported += 1
                except (APIError, ValueError, TypeError) as error:
                    errors.append(f"Row {index}: {str(error) or 'invalid data'}")
                    if len(errors) == 5:
                        break
        self.send_json(200, {"imported": imported, "errors": errors, "skipped": max(0, len(rows) - imported)})


def add_month(value: date) -> date:
    year = value.year + (value.month == 12)
    month = 1 if value.month == 12 else value.month + 1
    last_day = (date(year + (month == 12), 1 if month == 12 else month + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(value.day, last_day))


def realize_recurring_transactions() -> None:
    today = date.today()
    with database() as connection:
        rules = connection.execute(
            "SELECT * FROM recurring_rules WHERE active = 1 AND next_date <= ?",
            (today.isoformat(),),
        ).fetchall()
        for rule in rules:
            next_date = date.fromisoformat(rule["next_date"])
            created = 0
            while next_date <= today and created < 100:
                user = connection.execute(
                    "SELECT currency FROM users WHERE id = ?", (rule["user_id"],)
                ).fetchone()
                if user is None:
                    break
                amount_base = convert_to_base(rule["amount"], rule["currency"], user["currency"])
                connection.execute(
                    """INSERT INTO transactions
                       (user_id, amount, amount_base, currency, description, category_id, kind, date, source, recurring_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'recurring', ?)""",
                    (
                        rule["user_id"],
                        rule["amount"],
                        amount_base,
                        rule["currency"],
                        rule["description"],
                        rule["category_id"],
                        rule["kind"],
                        next_date.isoformat(),
                        rule["id"],
                    ),
                )
                next_date = next_date + timedelta(days=7) if rule["period"] == "weekly" else add_month(next_date)
                created += 1
            connection.execute(
                "UPDATE recurring_rules SET next_date = ? WHERE id = ?",
                (next_date.isoformat(), rule["id"]),
            )


def main() -> None:
    init_db()
    realize_recurring_transactions()
    server = ThreadingHTTPServer((HOST, PORT), ExpenseHandler)
    server.daemon_threads = True
    print(f"Smart Expense Tracker running at http://{HOST}:{PORT}")
    print(f"Demo sign-in: {DEMO_EMAIL} / {DEMO_PASSWORD}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Smart Expense Tracker.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
