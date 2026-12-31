import os
import re
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.gemini_client import safe_generate
from utils.calculations import analyze_expenses
from utils.rag_system import get_rag_context
from utils.expense_import import expenses_by_month, fold, month_label, read_statement

EXPENSE_CATEGORIES = [
    "Market ve Gıda",
    "Kira ve Konut",
    "Faturalar ve Abonelikler",
    "Ulaşım",
    "Eğlence",
    "Sağlık",
    "Eğitim",
    "Diğer"
]

CATEGORY_KEYWORDS = {
    "Market ve Gıda": ["market", "migros", "bim", "a101", "şok", "carrefour", "yemek", "restoran", "kafe", "cafe", "burger", "pizza", "gıda", "manav", "kasap"],
    "Kira ve Konut": ["kira", "aidat", "site", "apartman", "konut", "emlak", "tadilat", "mobilya", "ikea"],
    "Faturalar ve Abonelikler": ["elektrik", "su", "doğalgaz", "internet", "telefon", "netflix", "spotify", "youtube", "fatura", "turkcell", "vodafone", "türk telekom"],
    "Ulaşım": ["akbil", "metrobüs", "metro", "otobüs", "taksi", "uber", "benzin", "akaryakıt", "otopark", "araç", "servis"],
    "Eğlence": ["sinema", "tiyatro", "konser", "oyun", "bar", "gece", "tatil", "otel", "seyahat", "uçak", "bilet"],
    "Sağlık": ["eczane", "ilaç", "doktor", "hastane", "klinik", "diş", "göz", "sağlık"],
    "Eğitim": ["kurs", "kitap", "okul", "üniversite", "dershane", "udemy", "eğitim", "öğrenim"],
}

def _matches(keyword: str, text: str) -> bool:
    """Kısa kelimeler tam eşleşmeli: "su" kelimesi "sushi" içinde aranmaz."""
    keyword = re.escape(fold(keyword))
    if len(keyword) <= 3:
        return re.search(rf"\b{keyword}\b", text) is not None
    if len(keyword) == 4:
        return re.search(rf"\b{keyword}", text) is not None
    return keyword in text

def categorize_expense(description: str) -> str:
    text = fold(description)
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(_matches(kw, text) for kw in keywords):
            return category
    return "Diğer"

def parse_csv_expenses(csv_file) -> dict:
    """Ekstreyi okur ve harcamaları kategorilere ayırır (bkz. read_statement)."""
    statement = read_statement(csv_file.read())
    for expense in statement["expenses"]:
        expense["category"] = categorize_expense(expense["description"])
    return statement

def run_expense_agent(
    expenses: list,
    profile_data: dict,
    explain: bool = True
) -> dict:
    """Verilen harcamalardan en son ayı analiz eder; gelir aylık olduğu için aylar toplanmaz."""
    month, expenses = next(iter(expenses_by_month(expenses).items()))

    monthly_income = profile_data.get('monthly_income', 0)
    communication_level = profile_data.get('communication_level', 'orta')

    analysis = analyze_expenses(expenses, monthly_income)
    analysis['month'] = month_label(month)
    if not explain:
        return {
            "analysis": analysis,
            "expenses": expenses,
            "gemini_comment": "",
            "category_list": EXPENSE_CATEGORIES
        }

    rag_context = get_rag_context("Türkiye'de kişisel bütçe yönetimi ve tasarruf yöntemleri")

    if communication_level == 'basit':
        style = "çok sade Türkçeyle, teknik terim kullanmadan"
    elif communication_level == 'teknik':
        style = "detaylı finansal analizle"
    else:
        style = "anlaşılır Türkçeyle"

    warnings_text = ""
    if analysis['warnings']:
        warnings_text = "\n".join([
            f"- {w['category']}: {w['spent']:,.0f} TL harcandı, önerilen maksimum {w['recommended_max']:,.0f} TL"
            for w in analysis['warnings']
        ])
    else:
        warnings_text = "Harcama dağılımı dengeli görünüyor."

    prompt = f"""
Sen FinansIQ'nun harcama analiz uzmanısın. {style} yaz.

Kullanıcının {analysis['month']} Harcama Analizi:
- Toplam harcama: {analysis['total_spent']:,.0f} TL
- Aylık gelir: {monthly_income:,.0f} TL
- Tasarruf oranı: %{analysis['savings_rate']}
- Aylık tasarruf potansiyeli: {analysis['monthly_savings_potential']:,.0f} TL

Dikkat Çeken Harcamalar:
{warnings_text}

Finansal Bilgi:
{rag_context}

Harcama alışkanlıklarını kısaca değerlendir, ardından somut tasarruf önerilerini
numaralı liste formatında, aralarında boş satır bırakarak yaz.
Format:
Kısa değerlendirme cümlesi.

1. **Başlık**: Öneri açıklaması.

2. **Başlık**: Öneri açıklaması.

3. **Başlık**: Öneri açıklaması.

Türkçe yaz.
"""

    gemini_comment = safe_generate(
        prompt=prompt,
        fallback="Harcama analizi yorumu şu an üretilemiyor."
    )

    return {
        "analysis": analysis,
        "expenses": expenses,
        "gemini_comment": gemini_comment,
        "category_list": EXPENSE_CATEGORIES
    }