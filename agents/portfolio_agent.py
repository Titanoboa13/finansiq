import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.gemini_client import safe_generate
from utils.calculations import calculate_projection, calculate_real_goal_amount, simulate_goal
from utils.market_data import get_all_market_data
from utils.portfolio_optimizer import build_assumptions, efficient_frontier, optimize_portfolio
from utils.rag_system import get_rag_context

def build_portfolio(profile_data: dict, market_data: dict = None) -> dict:
    """Portföyü optimize eder ve hedefi simüle eder (Gemini çağrısı yapmaz)."""
    market_data = market_data or get_all_market_data()

    assumptions = build_assumptions()
    optimized = optimize_portfolio(profile_data.get('risk_profile', 'Dengeli'), assumptions)
    annual_return = optimized['annual_return']

    goal_years = profile_data.get('goal_years', 5)
    total_savings = profile_data.get('total_savings', 0)
    monthly_income = profile_data.get('monthly_income', 0)
    monthly_expenses = profile_data.get('monthly_expenses', 0)
    monthly_contribution = max(0, monthly_income - monthly_expenses) * 0.5

    goal_analysis = calculate_real_goal_amount(
        profile_data.get('goal_amount', 0), profile_data.get('financial_goal', 'diğer'), goal_years
    )

    return {
        "portfolio": optimized['weights'],
        "annual_return": annual_return,
        "volatility": optimized['volatility'],
        "sharpe": optimized['sharpe'],
        "assumptions": assumptions,
        "frontier": efficient_frontier(assumptions),
        "market_data": market_data,
        "goal_analysis": goal_analysis,
        "projection": calculate_projection(
            initial_savings=total_savings,
            monthly_contribution=monthly_contribution,
            annual_return=annual_return,
            years=goal_years
        ),
        "goal_probability": simulate_goal(
            initial_savings=total_savings,
            monthly_contribution=monthly_contribution,
            real_goal_amount=goal_analysis['future_amount'],
            annual_return=annual_return,
            annual_volatility=optimized['volatility'],
            years=goal_years
        ),
        "monthly_contribution": monthly_contribution
    }

def explain_portfolio(profile_data: dict, result: dict) -> str:
    risk_profile = profile_data.get('risk_profile', 'Dengeli')
    portfolio = result['portfolio']
    market_data = result['market_data']
    goal_probability = result['goal_probability']
    expected_returns = result['assumptions']['expected_returns']

    rag_context = get_rag_context(f"Türkiye'de {risk_profile} risk profiline uygun portföy önerisi")

    communication_level = profile_data.get('communication_level', 'orta')
    if communication_level == 'basit':
        style = "çok sade Türkçeyle, teknik terim kullanmadan"
    elif communication_level == 'teknik':
        style = "teknik finansal terminolojiyle detaylı olarak"
    else:
        style = "anlaşılır Türkçeyle"

    prompt = f"""
Sen FinansIQ'nun portföy danışmanısın. {style} yaz.

Kullanıcı Profili:
- Risk Profili: {risk_profile}
- Toplam Birikim: {profile_data.get('total_savings', 0):,.0f} TL
- Hedef: {profile_data.get('financial_goal', 'diğer')} - {profile_data.get('goal_amount', 0):,.0f} TL (bugünkü değer)
- Enflasyon düzeltmeli gerçek hedef: {result['goal_analysis']['future_amount']:,.0f} TL
- Süre: {profile_data.get('goal_years', 5)} yıl
- Hedefe ulaşma olasılığı: %{goal_probability['probability']}

Önerilen Portföy Dağılımı (Modern Portföy Teorisi ile optimize edildi):
{chr(10).join([f"- {k}: %{v*100:.0f} (beklenen yıllık getiri %{expected_returns[k]*100:.0f})" for k, v in portfolio.items()])}
- Portföyün beklenen yıllık getirisi: %{result['annual_return']*100:.1f}
- Portföyün yıllık oynaklığı: %{result['volatility']*100:.1f}

Finansal Bilgi Tabanı:
{rag_context}

Güncel Piyasa:
- USD/TL: {market_data['usd_try']['value']}
- Altın: {market_data['gold_gram_try']['value']} TL/gram
- BIST100: {market_data['bist100']['value']}

Bu portföy dağılımını neden önerdiğini 4-5 cümleyle açıkla.
Her yatırım aracı için kısa bir gerekçe ver.
Yalnızca yukarıdaki sayıları kullan; getirilerin garanti değil tahmin olduğunu belirt.
Türkçe yaz.
"""

    return safe_generate(
        prompt=prompt,
        fallback="Portföy açıklaması şu an üretilemiyor."
    )

def run_portfolio_agent(profile_data: dict, market_data: dict = None, explain: bool = True) -> dict:
    result = build_portfolio(profile_data, market_data)
    result['gemini_explanation'] = explain_portfolio(profile_data, result) if explain else ""
    return result
