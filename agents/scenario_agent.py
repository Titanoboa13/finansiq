import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.gemini_client import safe_generate
from utils.calculations import apply_scenario, calculate_real_goal_amount, simulate_goal
from utils.rag_system import get_rag_context

SCENARIO_DEFINITIONS = {
    "usd_increase": {
        "label": "Dolar Artışı",
        "description": "Dolar/TL kuru yükselirse",
        "unit": "% artış",
        "min": 1, "max": 100, "default": 20,
        "icon": "💵"
    },
    "bist_crash": {
        "label": "BIST Düşüşü",
        "description": "Borsa sert düşerse",
        "unit": "% düşüş",
        "min": 5, "max": 50, "default": 20,
        "icon": "📉"
    },
    "inflation_drop": {
        "label": "Enflasyon Düşüşü",
        "description": "Enflasyon gerilerse",
        "unit": "puan düşüş",
        "min": 5, "max": 25, "default": 15,
        "icon": "📊"
    },
    "extra_monthly": {
        "label": "Ek Aylık Tasarruf",
        "description": "Her ay ek birikim yaparsam",
        "unit": "TL/ay",
        "min": 500, "max": 50000, "default": 2000,
        "icon": "💰"
    },
    "gold_increase": {
        "label": "Altın Artışı",
        "description": "Altın fiyatı yükselirse",
        "unit": "% artış",
        "min": 5, "max": 50, "default": 20,
        "icon": "🥇"
    },
}

def describe_scenario(result: dict) -> str:
    """'Dolar Artışı (%16 artış, 51.71 → 60.00 TL)' gibi kısa açıklama."""
    value = result['scenario_value']
    if result['scenario_type'] == "extra_monthly":
        detail = f"{value:,.0f} TL/ay"
    elif result['scenario_type'] == "inflation_drop":
        detail = f"{value:g} puan düşüş, yıllık %{result['inflation_rate']*100:.1f}"
    else:
        unit = SCENARIO_DEFINITIONS[result['scenario_type']]['unit'].replace("% ", "")
        detail = f"%{value:.1f} {unit}"
    if result.get('usd_target'):
        detail += f", {result['usd_current']:.2f} → {result['usd_target']:.2f} TL"
    return f"{result['scenario_label']} ({detail})"

def explain_scenario(result: dict, portfolio: dict, communication_level: str) -> str:
    scenario_type = result['scenario_type']
    scenario_def = SCENARIO_DEFINITIONS.get(scenario_type, {})
    rag_query = f"Türkiye'de {scenario_def.get('description', scenario_type)} durumunda yatırım stratejisi"
    rag_context = get_rag_context(rag_query)

    if communication_level == 'basit':
        style = "çok sade Türkçeyle, teknik terim kullanmadan, günlük hayattan örneklerle"
    elif communication_level == 'teknik':
        style = "teknik finansal terminolojiyle, sayısal analizle"
    else:
        style = "anlaşılır Türkçeyle"

    note = ""
    if scenario_type == "inflation_drop":
        note = (
            "\nÖnemli: Portföy değer kaybetmiyor; faizler ve getiriler enflasyonla birlikte düştüğü için birikim "
            "TL olarak daha yavaş büyüyor. Hedefin fiyatı da düştüğü için sonucu olasılıktaki değişime göre yorumla.\n"
        )

    prompt = f"""
Sen FinansIQ'nun senaryo analiz uzmanısın. {style} yaz.

Senaryo: {describe_scenario(result)}

Mevcut Portföy: {', '.join([f'{k}: %{v*100:.0f}' for k, v in portfolio.items()])}

Sonuçlar:
- Baz durum portföy değeri: {result['base_final_value']:,.0f} TL
- Bu senaryoda portföy değeri: {result['new_final_value']:,.0f} TL
- Değişim: {result['change_amount']:+,.0f} TL (%{result['change_percent']:+.1f})
- Enflasyon düzeltmeli hedef tutar: {result['base_goal_amount']:,.0f} TL yerine {result['new_goal_amount']:,.0f} TL
- Hedefe ulaşma olasılığı: %{result['base_probability']} yerine %{result['new_probability']['probability']}
{note}
Finansal Bilgi:
{rag_context}

Bu senaryo gerçekleşirse portföye etkisini 3 cümleyle açıkla.
Ne yapılması gerektiğini öner.
Türkçe yaz.
"""

    return safe_generate(
        prompt=prompt,
        fallback="Senaryo yorumu şu an üretilemiyor."
    )

def run_scenario_agent(
    scenario_type: str,
    scenario_value: float,
    portfolio_result: dict,
    profile_data: dict,
    explain: bool = True
) -> dict:

    total_savings = profile_data.get('total_savings', 0)
    goal_years = profile_data.get('goal_years', 5)
    portfolio = portfolio_result['portfolio']
    communication_level = profile_data.get('communication_level', 'orta')

    scenario_result = apply_scenario(
        base_portfolio=portfolio,
        expected_returns=portfolio_result['assumptions']['expected_returns'],
        scenario_type=scenario_type,
        scenario_value=scenario_value,
        initial_savings=total_savings,
        years=goal_years,
        monthly_contribution=portfolio_result['monthly_contribution']
    )

    goal = portfolio_result['goal_analysis']
    new_goal_amount = calculate_real_goal_amount(
        goal['current_amount'], goal['goal_type'], goal_years, scenario_result['inflation_rate']
    )['future_amount']

    new_probability = simulate_goal(
        initial_savings=scenario_result['shocked_savings'],
        monthly_contribution=scenario_result['monthly_contribution'],
        real_goal_amount=new_goal_amount,
        annual_return=scenario_result['modified_annual_return'],
        annual_volatility=portfolio_result['volatility'],
        years=goal_years,
        inflation=scenario_result['inflation_rate']
    )

    base_final = portfolio_result['projection']['final_value']
    new_final = scenario_result['final_value']
    change_amount = new_final - base_final
    change_percent = (change_amount / base_final * 100) if base_final > 0 else 0

    scenario_def = SCENARIO_DEFINITIONS.get(scenario_type, {})
    result = {
        "scenario_type": scenario_type,
        "scenario_value": scenario_value,
        "scenario_label": scenario_def.get('label', scenario_type),
        "base_final_value": base_final,
        "new_final_value": new_final,
        "change_amount": change_amount,
        "change_percent": change_percent,
        "base_goal_amount": goal['future_amount'],
        "new_goal_amount": new_goal_amount,
        "inflation_rate": scenario_result['inflation_rate'],
        "base_probability": portfolio_result['goal_probability']['probability'],
        "new_probability": new_probability,
        "projection_by_year": scenario_result['projection_by_year'],
        "gemini_comment": ""
    }
    usd_current = portfolio_result.get('market_data', {}).get('usd_try', {}).get('value')
    if scenario_type == "usd_increase" and usd_current:
        result["usd_current"] = usd_current
        result["usd_target"] = usd_current * (1 + scenario_value / 100)
    if explain:
        result["gemini_comment"] = explain_scenario(result, portfolio, communication_level)
    return result
