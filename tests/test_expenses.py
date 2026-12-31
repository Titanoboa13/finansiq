"""Harcama testleri: geçici veritabanı kullanır, internet gerektirmez."""
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.expense_agent import categorize_expense, parse_csv_expenses, run_expense_agent
from database import db
from utils.expense_import import expenses_by_month, month_label, parse_amount, parse_date


def read(text, encoding="utf-8"):
    return parse_csv_expenses(io.BytesIO(text.encode(encoding)))


def amounts(rows):
    return [(row["description"], row["amount"]) for row in rows]


class ParsingTest(unittest.TestCase):
    def test_amount_formats(self):
        cases = {
            "1.234,56": 1234.56, "1,234.56": 1234.56, "1.234.567,89": 1234567.89, "1234.56": 1234.56,
            "1234,5": 1234.5, "15.000": 15000, "15,000": 15000, "250": 250, "0,99": 0.99, "0.125": 0.125,
            "-250,00 TL": -250, "1.250,00 ₺": 1250, "(99,90)": -99.9, "99,90-": -99.9, "+45,00": 45,
            "−12,50": -12.5, "1 234,56": 1234.56, "1.250,00 TRY": 1250,
        }
        for text, expected in cases.items():
            self.assertEqual(parse_amount(text), expected, text)

    def test_unreadable_amounts(self):
        for text in ("", "-", "abc", "12.03.2026", "1,2,3", None):
            self.assertIsNone(parse_amount(text), text)

    def test_dates(self):
        for text in ("05.12.2026", "05/12/2026", "05-12-2026", "2026-12-05", "05.12.2026 14:30", "2026-12-05T14:30:00", "05.12.26"):
            self.assertEqual(str(parse_date(text)), "2026-12-05", text)
        self.assertIsNone(parse_date("yok"))

    def test_categories(self):
        cases = {
            "BİM A.Ş. KADIKÖY": "Market ve Gıda", "MIGROS TICARET": "Market ve Gıda", "ŞOK MARKET": "Market ve Gıda",
            "Sushi Co": "Diğer", "Barbun Balık": "Diğer", "SU FATURASI": "Faturalar ve Abonelikler",
            "ELEKTRİK": "Faturalar ve Abonelikler", "Kirası Aralık": "Kira ve Konut", "Site aidatı": "Kira ve Konut",
        }
        for text, expected in cases.items():
            self.assertEqual(categorize_expense(text), expected, text)


class StatementTest(unittest.TestCase):
    def test_semicolon_bank_statement_with_preamble(self):
        result = read(
            "Hesap Özeti;;;\nMüşteri;T K;;\n\n"
            "İşlem Tarihi;Açıklama;İşlem Tutarı;Bakiye\n"
            "01.12.2026;MAAŞ ÖDEMESİ;60.000,00;65.000,00\n"
            "02.12.2026;Kira;-18.000,00;47.000,00\n"
            "03.12.2026;MİGROS;-1.234,56;45.765,44\n", "cp1254"
        )
        self.assertEqual(amounts(result["expenses"]), [("Kira", 18000), ("MİGROS", 1234.56)])
        self.assertEqual(amounts(result["income"]), [("MAAŞ ÖDEMESİ", 60000)])
        self.assertEqual(result["expenses"][1]["date"], "2026-12-03")
        self.assertEqual(result["unreadable"], 0)

    def test_comma_separated_with_quoted_amounts(self):
        result = read('Tarih,Açıklama,Tutar\n01.12.2026,Migros,"1.234,56"\n02.12.2026,Maaş,50000\n03.12.2026,Taksi,250\n')
        self.assertEqual(amounts(result["expenses"]), [("Migros", 1234.56), ("Taksi", 250)])
        self.assertEqual(amounts(result["income"]), [("Maaş", 50000)])

    def test_card_statement_payment_is_not_expense(self):
        result = read("Tarih;İşlem;Tutar\n01.12.2026;Migros;500,00\n02.12.2026;Netflix;200,00\n05.12.2026;Ödeme;-700,00\n")
        self.assertEqual(amounts(result["expenses"]), [("Migros", 500), ("Netflix", 200)])
        self.assertEqual(amounts(result["income"]), [("Ödeme", 700)])

    def test_outgoing_salary_payment_is_expense(self):
        result = read("Tarih;Açıklama;Tutar\n01.12.2026;Bakıcı maaş;-9.000,00\n02.12.2026;Migros;-500,00\n03.12.2026;Gelen EFT;60.000,00\n")
        self.assertEqual(amounts(result["expenses"]), [("Bakıcı maaş", 9000), ("Migros", 500)])

    def test_debit_and_credit_columns(self):
        result = read("Tarih;Açıklama;Borç;Alacak;Bakiye\n01.12.2026;Maaş;;60.000,00;60.000,00\n02.12.2026;Kira;18.000,00;;42.000,00\n03.12.2026;Taksi;150,00;0,00;41.850,00\n")
        self.assertEqual(amounts(result["expenses"]), [("Kira", 18000), ("Taksi", 150)])
        self.assertEqual(amounts(result["income"]), [("Maaş", 60000)])

    def test_debit_credit_flag_column(self):
        result = read("Tarih;Açıklama;Tutar;Borç/Alacak\n01.12.2026;Havale;900,00;A\n02.12.2026;Kira;18.000,00;B\n")
        self.assertEqual(amounts(result["expenses"]), [("Kira", 18000)])
        self.assertEqual(amounts(result["income"]), [("Havale", 900)])

    def test_unreadable_rows_are_reported(self):
        result = read("Açıklama;Tutar\nMigros;500\nBozuk;abc\n")
        self.assertEqual(len(result["expenses"]), 1)
        self.assertEqual(result["unreadable"], 1)

    def test_empty_and_unrelated_files(self):
        for text in ("", "\n\n", "merhaba"):
            self.assertEqual(read(text)["expenses"], [])


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, "DB_PATH", os.path.join(folder.name, "test.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()

    @staticmethod
    def expense(day, amount, description="Migros", category="Market ve Gıda"):
        return {"date": day, "amount": amount, "description": description, "category": category}

    def test_new_records_keep_old_ones(self):
        db.add_expenses(1, [self.expense("2026-11-05", 100)])
        db.add_expenses(1, [self.expense("2026-12-05", 200)])
        self.assertEqual(list(expenses_by_month(db.get_expenses(1))), ["2026-12", "2026-11"])

    def test_same_statement_is_not_duplicated(self):
        coffee = self.expense("2026-12-05", 90, "Kahve")
        statement = [coffee, coffee, self.expense("2026-12-06", 500)]  # Aynı gün iki kahve gerçek
        self.assertEqual(db.add_expenses(1, statement, skip_existing=True), 3)
        self.assertEqual(db.add_expenses(1, statement, skip_existing=True), 0)
        longer = statement + [self.expense("2026-12-07", 50)]
        self.assertEqual(db.add_expenses(1, longer, skip_existing=True), 1)
        self.assertEqual(len(db.get_expenses(1)), 4)

    def test_manual_repeat_is_allowed(self):
        db.add_expenses(1, [self.expense("2026-12-05", 90)])
        self.assertEqual(db.add_expenses(1, [self.expense("2026-12-05", 90)]), 1)

    def test_delete_only_own_records(self):
        db.add_expenses(1, [self.expense("2026-12-05", 90)])
        db.add_expenses(2, [self.expense("2026-12-05", 90)])
        ids = [e["id"] for e in db.get_expenses(1) + db.get_expenses(2)]
        db.delete_expenses(1, ids)
        self.assertEqual((len(db.get_expenses(1)), len(db.get_expenses(2))), (0, 1))

    def test_analysis_uses_only_latest_month(self):
        db.add_expenses(1, [self.expense("2026-11-05", 40000), self.expense("2026-12-05", 20000)])
        analysis = run_expense_agent(db.get_expenses(1), {"monthly_income": 50000}, explain=False)["analysis"]
        self.assertEqual((analysis["month"], analysis["total_spent"], analysis["savings_rate"]), ("Aralık 2026", 20000, 60.0))

    def test_old_records_use_creation_month(self):
        rows = [{"date": "", "created_at": "2026-05-18 12:39:13"}, {"date": "01.04.2026", "created_at": "2026-05-18 12:39:13"}]
        self.assertEqual([month_label(m) for m in expenses_by_month(rows)], ["Mayıs 2026", "Nisan 2026"])


if __name__ == "__main__":
    unittest.main()
