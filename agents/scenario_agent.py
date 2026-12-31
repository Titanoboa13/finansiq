import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.gemini_client import safe_generate
from utils.calculations import apply_scenario, simulate_goal
from utils.rag_system import get_rag_context

SCENARIO_DEFINITIONS = {
    "usd_increase": {
        "label": "Dolar Artışı",
        "description": "Dolar/TL kuru yükselirse",
        "unit": "% artış",
        "min": 5, "max": 50, "default": 20,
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
        "unit": "% düşüş",
        "min": 5, "max": 40, "default": 15,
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

    prompt = f"""
Sen FinansIQ'nun senaryo analiz uzmanısın. {style} yaz.

Senaryo: {scenario_def.get('description', scenario_type)} ({result['scenario_value']:g} {scenario_def.get('unit', '')})

Mevcut Portföy: {', '.join([f'{k}: %{v*100:.0f}' for k, v in portfolio.items()])}

Sonuçlar:
- Baz durum portföy değeri: {result['base_final_value']:,.0f} TL
- Bu senaryoda portföy değeri: {result['new_final_value']:,.0f} TL
- Değişim: {result['change_amount']:+,.0f} TL (%{result['change_percent']:+.1f})
- Hedefe ulaşma olasılığı: %{result['new_probability']['probability']}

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

    new_probability = simulate_goal(
        initial_savings=scenario_result['shocked_savings'],
        monthly_contribution=scenario_result['monthly_contribution'],
        real_goal_amount=portfolio_result['goal_analysis']['future_amount'],
        annual_return=scenario_result['modified_annual_return'],
        annual_volatility=portfolio_result['volatility'],
        years=goal_years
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
        "new_probability": new_probability,
        "projection_by_year": scenario_result['projection_by_year'],
        "gemini_comment": ""
    }
    if explain:
        result["gemini_comment"] = explain_scenario(result, portfolio, communication_level)
    return result
