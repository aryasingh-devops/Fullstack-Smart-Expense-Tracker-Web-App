import json
import tempfile
import threading
import unittest
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from apps.api import server


class ExpenseApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        server.DB_PATH = Path(cls.temp_dir.name) / "test.sqlite3"
        server.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.ExpenseHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)
        cls.temp_dir.cleanup()

    def request(self, path, method="GET", body=None, token=None):
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def setUp(self):
        with server.database() as connection:
            connection.execute("DELETE FROM transactions")
            connection.execute("DELETE FROM recurring_rules")
            connection.execute("DELETE FROM budgets")
            connection.execute("DELETE FROM sessions")
        status, response = self.request(
            "/api/auth/login",
            "POST",
            {"email": server.DEMO_EMAIL, "password": server.DEMO_PASSWORD},
        )
        self.assertEqual(status, 200)
        self.token = response["token"]

    def test_api_requires_authentication(self):
        status, response = self.request("/api/transactions")
        self.assertEqual(status, 401)
        self.assertIn("error", response)

    def test_creates_transaction_and_reports_converted_totals(self):
        status, transaction = self.request(
            "/api/transactions",
            "POST",
            {
                "amount": 10,
                "currency": "USD",
                "description": "Coffee at cafe",
                "kind": "EXPENSE",
                "date": "2026-12-10",
            },
            self.token,
        )
        self.assertEqual(status, 201)
        self.assertEqual(transaction["categoryName"], "Food & dining")
        self.assertEqual(transaction["amountBase"], 830)

        status, report = self.request("/api/reports/summary?month=2026-12", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(report["monthSpend"], 830)
        self.assertEqual(report["transactionCount"], 1)

    def test_rejects_invalid_amount_without_saving(self):
        status, response = self.request(
            "/api/transactions",
            "POST",
            {"amount": -5, "currency": "INR", "kind": "EXPENSE", "date": "2026-12-10"},
            self.token,
        )
        self.assertEqual(status, 400)
        self.assertIn("greater than zero", response["error"])

    def test_imports_debit_and_credit_columns_with_the_correct_type(self):
        status, result = self.request(
            "/api/import/csv",
            "POST",
            {
                "content": (
                    "Date,Description,Debit,Credit,Currency\n"
                    "2026-12-14,Train fare,75,,INR\n"
                    "2026-12-15,Client payment,,900,INR\n"
                )
            },
            self.token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["imported"], 2)
        status, report = self.request("/api/reports/summary?month=2026-12", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(report["monthSpend"], 75)
        self.assertEqual(report["monthIncome"], 900)

    def test_realizes_due_monthly_recurring_transactions(self):
        today = server.date.today().isoformat()
        status, created = self.request(
            "/api/transactions",
            "POST",
            {
                "amount": 120,
                "currency": "INR",
                "description": "Monthly rent",
                "kind": "EXPENSE",
                "date": today,
                "recurring": True,
                "period": "monthly",
            },
            self.token,
        )
        self.assertEqual(status, 201)
        self.assertTrue(created["recurring"])
        with server.database() as connection:
            connection.execute(
                "UPDATE recurring_rules SET next_date = ? WHERE user_id = (SELECT id FROM users WHERE email = ?)",
                (today, server.DEMO_EMAIL),
            )
        status, response = self.request("/api/transactions", token=self.token)
        self.assertEqual(status, 200)
        recurring_rows = [item for item in response["items"] if item["source"] == "recurring"]
        self.assertEqual(len(recurring_rows), 1)
        self.assertEqual(recurring_rows[0]["amount"], 120)

    def test_imports_signed_and_debit_credit_csv_rows(self):
        status, result = self.request(
            "/api/import/csv",
            "POST",
            {
                "content": (
                    "Date,Description,Amount,Currency,Type\n"
                    "2026-12-11,Metro,-45,INR,EXPENSE\n"
                    "2026-12-12,Payday,2000,INR,INCOME\n"
                    "2026-12-13,Coffee,not-a-number,INR,EXPENSE\n"
                )
            },
            self.token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["imported"], 2)
        self.assertEqual(result["skipped"], 1)
        status, report = self.request("/api/reports/summary?month=2026-12", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(report["monthSpend"], 45)
        self.assertEqual(report["monthIncome"], 2000)

    def test_creates_and_accumulates_a_budget(self):
        category_id = next(
            category["id"]
            for category in self.request("/api/categories", token=self.token)[1]
            if category["name"] == "Food & dining"
        )
        status, _ = self.request(
            "/api/transactions",
            "POST",
            {
                "amount": 300,
                "currency": "INR",
                "description": "Cafe lunch",
                "kind": "EXPENSE",
                "date": server.date.today().isoformat(),
                "categoryId": category_id,
            },
            self.token,
        )
        self.assertEqual(status, 201)
        status, result = self.request(
            "/api/budgets",
            "POST",
            {"categoryId": category_id, "amount": 5000},
            self.token,
        )
        self.assertEqual(status, 201)
        self.assertTrue(result["ok"])
        status, budgets = self.request("/api/budgets", token=self.token)
        self.assertEqual(status, 200)
        budget = next(item for item in budgets if item["categoryId"] == category_id)
        self.assertEqual(budget["amount"], 5000)
        self.assertEqual(budget["spent"], 300)

        status, _ = self.request(
            "/api/budgets",
            "POST",
            {"categoryId": None, "amount": 10_000},
            self.token,
        )
        self.assertEqual(status, 201)
        status, budgets = self.request("/api/budgets", token=self.token)
        self.assertEqual(status, 200)
        overall = next(item for item in budgets if item["categoryId"] is None)
        self.assertEqual(overall["spent"], 300)

    def test_registered_accounts_do_not_see_demo_transactions(self):
        email = f"orbit-test-{uuid.uuid4().hex}@example.com"
        status, response = self.request(
            "/api/auth/register",
            "POST",
            {"email": email, "password": "secure-test-password", "name": "Private Test", "currency": "USD"},
        )
        self.assertEqual(status, 201)
        status, transactions = self.request("/api/transactions", token=response["token"])
        self.assertEqual(status, 200)
        self.assertEqual(transactions["total"], 0)
        status, user = self.request("/api/me", token=response["token"])
        self.assertEqual(status, 200)
        self.assertEqual(user["currency"], "USD")


if __name__ == "__main__":
    unittest.main()
