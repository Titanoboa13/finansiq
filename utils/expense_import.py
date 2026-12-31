"""Banka ekstresi (CSV) okuma: Türkçe sayı ve tarih biçimleri, gelir/gider ayrımı."""
import csv
import io
import re
from datetime import datetime

import pytz

turkey_tz = pytz.timezone('Europe/Istanbul')

DELIMITERS = (";", ",", "\t", "|")
DATE_FORMATS = ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d.%m.%y", "%d/%m/%y")
MONTH_NAMES = (
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"
)
HEADER_SEARCH_LINES = 30

# Sütun adlarında aranır; önce gelen kelime önceliklidir
AMOUNT_WORDS = ("tutar", "miktar", "amount", "fiyat", "borc", "harcama")
DESCRIPTION_WORDS = ("aciklama", "description", "detay", "isyeri", "islem")
DATE_WORDS = ("tarih", "date", "zaman")

INCOME_WORDS = (
    "maas", "gelen havale", "gelen eft", "gelen fast", "gelen transfer", "iade",
    "faiz geliri", "kira geliri", "temettu", "emekli ayligi", "burs odemesi"
)

_FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")

def fold(text: str) -> str:
    """Büyük/küçük harf ve Türkçe karakter farkını kaldırır ("BİM" ve "bim" eşleşir)."""
    return str(text).replace("İ", "i").replace("I", "ı").lower().translate(_FOLD).strip()

def parse_amount(text) -> float:
    """'1.234,56', '1,234.56', '-250 TL', '(99,90)' gibi tutarları okur; okunamazsa None."""
    value = re.sub(r"(?i)try|tl|₺|\s", "", str(text)).replace("−", "-")
    negative = value.startswith("-") or value.endswith("-") or (value.startswith("(") and value.endswith(")"))
    value = value.strip("+-()")
    if not re.fullmatch(r"[\d.,]*\d[\d.,]*", value):
        return None

    if "," in value and "." in value:
        # Sonda gelen ayraç ondalıktır
        decimal = max(",", ".", key=value.rfind)
        value = value.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+", value) and not value.startswith("0"):
        value = re.sub(r"[.,]", "", value)  # 15.000 → 15000
    else:
        value = value.replace(",", ".")
    try:
        amount = float(value)
    except ValueError:
        return None
    return -amount if negative else amount

def parse_date(text):
    """Tarihi date olarak döndürür; okunamazsa None. Belirsiz tarihlerde gün önce kabul edilir."""
    parts = re.split(r"[ T]", str(text or "").strip())
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(parts[0], date_format).date()
        except ValueError:
            continue
    return None

def today():
    """Türkiye'deki bugünün tarihi (sunucu UTC'de çalışabilir)."""
    return datetime.now(turkey_tz).date()

def month_label(month: str) -> str:
    """'2026-12' → 'Aralık 2026'"""
    year, number = month.split("-")
    return f"{MONTH_NAMES[int(number) - 1]} {year}"

def expenses_by_month(expenses: list) -> dict:
    """Harcamaları {'2026-12': [...]} biçiminde, yeniden eskiye gruplar.

    Tarihi olmayan eski kayıtlarda kaydın oluşturulduğu ay kullanılır.
    """
    months = {}
    for expense in expenses:
        day = parse_date(expense.get("date")) or parse_date(expense.get("created_at")) or today()
        months.setdefault(day.strftime("%Y-%m"), []).append(expense)
    return dict(sorted(months.items(), reverse=True))

def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1254"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")

def _find_column(headers: list, words: tuple, exclude: tuple = ()) -> int:
    for word in words:
        for i, header in enumerate(headers):
            if word in header and not any(e in header for e in exclude):
                return i
    return None

def _read_rows(text: str) -> tuple:
    """Başlık satırını ve ayracı bulur; (başlıklar, satırlar) döndürür."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return [], []
    header_index = 0
    for i, line in enumerate(lines[:HEADER_SEARCH_LINES]):
        folded = fold(line)
        has_amount = any(w in folded for w in AMOUNT_WORDS)
        if has_amount and any(w in folded for w in DESCRIPTION_WORDS + DATE_WORDS) \
                and any(d in line for d in DELIMITERS):
            header_index = i
            break
    delimiter = max(DELIMITERS, key=lines[header_index].count)
    rows = [r for r in csv.reader(io.StringIO("\n".join(lines[header_index:])), delimiter=delimiter) if any(c.strip() for c in r)]
    if not rows:
        return [], []
    return [fold(h) for h in rows[0]], rows[1:]

def read_statement(content: bytes) -> dict:
    """CSV ekstresini okur.

    expenses: [{description, amount, date}], income: gelir/iade sayılan satırlar,
    unreadable: tutarı okunamayan satır sayısı.
    """
    result = {"expenses": [], "income": [], "unreadable": 0}
    headers, rows = _read_rows(_decode(content))
    if len(headers) < 2:
        return result

    type_col = next((i for i, h in enumerate(headers) if "borc" in h and "alacak" in h), None)
    credit_col = next((i for i, h in enumerate(headers) if "alacak" in h and i != type_col), None)
    debit_col = next((i for i, h in enumerate(headers) if "borc" in h and i != type_col), None)
    two_columns = credit_col is not None and debit_col is not None
    date_col = _find_column(headers, DATE_WORDS)
    description_col = _find_column(headers, DESCRIPTION_WORDS, exclude=DATE_WORDS + AMOUNT_WORDS + ("tur", "tip", " no"))
    amount_col = debit_col if two_columns else _find_column(headers, AMOUNT_WORDS, exclude=("alacak", "bakiye"))
    if amount_col is None:
        amount_col = 1
    if description_col is None:
        description_col = next((i for i in range(len(headers)) if i not in (amount_col, date_col)), 0)

    entries = []
    for row in rows:
        def cell(index):
            return row[index].strip() if index is not None and index < len(row) else ""

        day = parse_date(cell(date_col))
        entry = {"description": cell(description_col) or "Diğer", "date": day.isoformat() if day else ""}

        if two_columns:
            debit, credit = parse_amount(cell(debit_col)), parse_amount(cell(credit_col))
            if debit:
                result["expenses"].append({**entry, "amount": abs(debit)})
            elif credit:
                result["income"].append({**entry, "amount": abs(credit)})
            elif debit is None and credit is None:
                result["unreadable"] += 1
            continue

        amount = parse_amount(cell(amount_col))
        if amount is None:
            result["unreadable"] += 1
        elif amount and type_col is not None and fold(cell(type_col))[:1] in ("a", "b"):
            target = "income" if fold(cell(type_col)).startswith("a") else "expenses"
            result[target].append({**entry, "amount": abs(amount)})
        elif amount:
            entries.append({**entry, "amount": amount, "is_income_text": any(
                w in fold(entry["description"]) for w in INCOME_WORDS
            )})

    _split_by_sign(entries, result)
    return result

def _split_by_sign(entries: list, result: dict) -> None:
    """Tek tutar sütununda geliri giderden ayırır.

    Hesap ekstresinde giderler eksi, kart ekstresinde artı yazılır. Bir ekstrede giderler
    gelirlerden çok olduğu için çoğunluğun işareti gider sayılır.
    """
    votes = [e["amount"] < 0 for e in entries if not e["is_income_text"]]
    has_negative = any(e["amount"] < 0 for e in entries)
    expense_is_negative = has_negative and votes.count(True) >= votes.count(False)

    for entry in entries:
        is_income_text = entry.pop("is_income_text")
        if expense_is_negative:
            is_income = entry["amount"] > 0
        else:
            is_income = entry["amount"] < 0 or is_income_text
        entry["amount"] = abs(entry["amount"])
        result["income" if is_income else "expenses"].append(entry)
