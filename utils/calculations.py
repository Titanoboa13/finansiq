import os
import sys
from datetime import datetime

import numpy as np
import pytz

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils.market_data import REFERENCE_DATA

turkey_tz = pytz.timezone('Europe/Istanbul')

SIMULATION_COUNT = 10_000
SIMULATION_SEED = 42

def get_annual_inflation() -> float:
    return REFERENCE_DATA["inflation_rate"]["value"] / 100

def calculate_real_goal_amount(
    current_amount: float, goal_type: str, years: int, inflation: float = None
) -> dict:
    rate = get_annual_inflation() if inflation is None else inflation
    multiplier = (1 + rate) ** years
    return {
        "current_amount": current_amount,
        "future_amount": round(current_amount * multiplier, 2),
        "inflation_rate": rate,
        "years": years,
        "goal_type": goal_type,
        "multiplier": round(multiplier, 2)
    }

def _monthly_contributions(monthly_contribution: float, years: int, inflation: float = None) -> np.ndarray:
    """Aylık katkılar: gelir gibi tasarrufun da her yıl enflasyon kadar arttığı varsayılır."""
    rate = get_annual_inflation() if inflation is None else inflation
    growth = (1 + rate) ** np.arange(years)
    return np.repeat(monthly_contribution * growth, 12)

def calculate_projection(
    initial_savings: float,
    monthly_contribution: float,
    annual_return: float,
    years: int,
    inflation: float = None
) -> dict:
    """Her yıl tam beklenen getiri elde edilirse birikimin seyri."""
    monthly_return = (1 + annual_return) ** (1 / 12) - 1
    contributions = _monthly_contributions(monthly_contribution, years, inflation)
    projection_by_year = []
    current_value = initial_savings

    for month, contribution in enumerate(contributions, 1):
        current_value = current_value * (1 + monthly_return) + contribution
        if month % 12 == 0:
            projection_by_year.append({
                "year": datetime.now(turkey_tz).year + month // 12,
                "value": round(float(current_value), 2)
            })

    return {
        "final_value": round(float(current_value), 2),
        "projection_by_year": projection_by_year,
        "annual_return": annual_return,
        "total_contributed": round(float(contributions.sum()), 2)
    }

def simulate_goal(
    initial_savings: float,
    monthly_contribution: float,
    real_goal_amount: float,
    annual_return: float,
    annual_volatility: float,
    years: int,
    inflation: float = None
) -> dict:
    """Monte Carlo: hedefe ulaşan senaryoların oranı ve yıllara göre olası aralık.

    Aylık getiriler lognormal dağılımdan çekilir; ortalaması annual_return'e eşittir.
    Sabit tohum sayesinde aynı girdiler aynı sonucu verir ve senaryolar karşılaştırılabilir.
    """
    log_variance = np.log(1 + (annual_volatility / (1 + annual_return)) ** 2)
    monthly_mean = (np.log(1 + annual_return) - log_variance / 2) / 12
    monthly_std = np.sqrt(log_variance / 12)

    rng = np.random.default_rng(SIMULATION_SEED)
    values = np.full(SIMULATION_COUNT, float(initial_savings))
    range_by_year = []

    for month, contribution in enumerate(_monthly_contributions(monthly_contribution, years, inflation), 1):
        values = values * np.exp(rng.normal(monthly_mean, monthly_std, SIMULATION_COUNT)) + contribution
        if month % 12 == 0:
            low, median, high = np.percentile(values, [10, 50, 90])
            range_by_year.append({
                "year": datetime.now(turkey_tz).year + month // 12,
                "low": round(float(low), 2),
                "median": round(float(median), 2),
                "high": round(float(high), 2)
            })

    success_rate = float((values >= real_goal_amount).mean() * 100)
    projected_value = calculate_projection(
        initial_savings, monthly_contribution, annual_return, years, inflation
    )["final_value"]
    shortage = max(0, real_goal_amount - projected_value)
    # Ayda 1 TL ek katkının vade sonundaki değeri
    value_per_extra_lira = calculate_projection(0, 1, annual_return, years, inflation)["final_value"]

    return {
        # Model belirsizliği nedeniyle hiçbir sonuç kesin (%0 veya %100) gösterilmez.
        "probability": round(min(99.0, max(1.0, success_rate)), 1),
        "projected_value": round(projected_value, 2),
        "real_goal_amount": round(real_goal_amount, 2),
        "shortage": round(shortage, 2),
        "monthly_extra_needed": round(shortage / value_per_extra_lira, 2),
        "on_track": projected_value >= real_goal_amount,
        "range_by_year": range_by_year
    }

def apply_scenario(
    base_portfolio: dict,
    expected_returns: dict,
    scenario_type: str,
    scenario_value: float,
    initial_savings: float,
    years: int,
    monthly_contribution: float = 0
) -> dict:
    modified_returns = expected_returns.copy()
    instant_multiplier = 1.0
    inflation = get_annual_inflation()

    if scenario_type == "usd_increase":
        usd_weight = base_portfolio.get("Dolar/Euro", 0)
        gold_weight = base_portfolio.get("Altın", 0)
        bist_weight = base_portfolio.get("BIST Hisseleri", 0)
        mevduat_weight = base_portfolio.get("Mevduat", 0)
        instant_multiplier = 1.0 + (
            usd_weight * (scenario_value / 100) +
            gold_weight * (scenario_value / 100 * 0.5) -
            bist_weight * (scenario_value / 100 * 0.1) -
            mevduat_weight * (scenario_value / 100 * 0.05)
        )

    elif scenario_type == "bist_crash":
        bist_weight = base_portfolio.get("BIST Hisseleri", 0)
        crash_rate = min(scenario_value / 100, 0.50)
        instant_multiplier = 1.0 - (bist_weight * crash_rate)

    elif scenario_type == "inflation_drop":
        # Varsayım: TL faizi enflasyonla aynı puanda düşer. Bütün beklenen getiriler bu faizin
        # üzerine kurulu olduğu için hepsi birlikte düşer.
        drop = min(scenario_value / 100, inflation)
        inflation -= drop
        modified_returns = {a: r - drop for a, r in modified_returns.items()}

    elif scenario_type == "gold_increase":
        gold_weight = base_portfolio.get("Altın", 0)
        instant_multiplier = 1.0 + (gold_weight * scenario_value / 100)

    elif scenario_type == "extra_monthly":
        monthly_contribution = monthly_contribution + scenario_value

    scenario_return = sum(
        base_portfolio.get(asset, 0) * modified_returns[asset]
        for asset in base_portfolio
    )

    shocked_savings = initial_savings * instant_multiplier

    projection = calculate_projection(
        initial_savings=shocked_savings,
        monthly_contribution=monthly_contribution,
        annual_return=scenario_return,
        years=years,
        inflation=inflation
    )

    return {
        "scenario_type": scenario_type,
        "scenario_value": scenario_value,
        "shocked_savings": round(shocked_savings, 2),
        "monthly_contribution": monthly_contribution,
        "modified_annual_return": round(scenario_return, 4),
        "inflation_rate": inflation,
        "final_value": projection["final_value"],
        "projection_by_year": projection["projection_by_year"]
    }

EXPENSE_THRESHOLDS = {
    "Market ve Gıda": 0.25,
    "Kira ve Konut": 0.35,
    "Faturalar ve Abonelikler": 0.10,
    "Ulaşım": 0.10,
    "Eğlence": 0.10,
    "Sağlık": 0.08,
    "Eğitim": 0.10,
    "Diğer": 0.10,
}

def analyze_expenses(expenses: list, monthly_income: float) -> dict:
    category_totals = {}
    total_spent = 0

    for exp in expenses:
        cat = exp.get("category", "Diğer")
        amount = exp.get("amount", 0)
        category_totals[cat] = category_totals.get(cat, 0) + amount
        total_spent += amount

    warnings = []
    savings_potential = 0

    for cat, total in category_totals.items():
        threshold = EXPENSE_THRESHOLDS.get(cat, 0.10)
        if monthly_income > 0:
            ratio = total / monthly_income
            if ratio > threshold:
                excess = total - (threshold * monthly_income)
                warnings.append({
                    "category": cat,
                    "spent": round(total, 2),
                    "recommended_max": round(threshold * monthly_income, 2),
                    "excess": round(excess, 2),
                    "ratio_percent": round(ratio * 100, 1)
                })
                savings_potential += excess

    return {
        "category_totals": {k: round(v, 2) for k, v in category_totals.items()},
        "total_spent": round(total_spent, 2),
        "savings_rate": round((monthly_income - total_spent) / monthly_income * 100, 1) if monthly_income > 0 else 0,
        "warnings": warnings,
        "annual_savings_potential": round(savings_potential * 12, 2),
        "monthly_savings_potential": round(savings_potential, 2)
    }

def format_currency(amount: float) -> str:
    return f"{amount:,.0f} ₺".replace(",", ".")