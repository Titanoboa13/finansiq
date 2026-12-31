"""Modern Portföy Teorisi ile portföy optimizasyonu.

- Risk (oynaklık ve korelasyon): altın, döviz ve BIST için 10 yıllık gerçek aylık
  getirilerden hesaplanır. Mevduat ve tahvilin ücretsiz fiyat geçmişi olmadığı için
  bu ikisi varsayımdır (ASSUMED_*).
- Beklenen getiri: geçmiş ortalamalar geleceği iyi tahmin etmediği için kullanılmaz.
  Risksiz getirinin üzerine, varlığın nötr portföydeki riskiyle orantılı bir prim
  eklenir (Black-Litterman'daki denge getirisi). Tahvilde piyasa faizi kullanılır.
- Optimizasyon: her risk profili için, o profilin oynaklık sınırını aşmadan beklenen
  getiriyi en yükseğe çıkaran ağırlıklar bulunur.
"""
import json
import logging
import os
import sys
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytz
import yfinance as yf
from scipy.optimize import minimize

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db import get_market_cache, save_market_cache
from utils.market_data import REFERENCE_DATA

logger = logging.getLogger(__name__)
turkey_tz = pytz.timezone('Europe/Istanbul')

ASSETS = ["Altın", "Dolar/Euro", "BIST Hisseleri", "Devlet Tahvili", "Mevduat"]
MARKET_ASSETS = ASSETS[:3]

# Yıllık oynaklık üst sınırı
TARGET_VOLATILITY = {"Muhafazakâr": 0.06, "Dengeli": 0.11, "Agresif": 0.17}
MIN_WEIGHT, MAX_WEIGHT = 0.05, 0.50

MARKET_SHARPE = 0.35          # Nötr portföyün varsayılan Sharpe oranı
DEPOSIT_TAX = 0.175           # 6 aya kadar vadeli TL mevduat stopajı (kararda bitiş tarihi yok)
BOND_TAX = 0.10               # Temkinli varsayım: %0 stopaj 2027 sonuna kadar uzatıldı, sonrası belirsiz

ASSUMED_VOLATILITY = {"Devlet Tahvili": 0.12, "Mevduat": 0.01}
ASSUMED_CORRELATION = {
    ("Devlet Tahvili", "BIST Hisseleri"): 0.30,
    ("Devlet Tahvili", "Dolar/Euro"): -0.20,
    ("Devlet Tahvili", "Altın"): -0.10,
}

HISTORY_YEARS = 10
MIN_MONTHS = 60
CACHE_KEY = "asset_risk"
CACHE_HOURS = 24

# yfinance'e ulaşılamazsa kullanılan son hesaplama
SNAPSHOT = {
    "volatility": [0.2405, 0.2046, 0.2908],
    "correlation": [[1.0, 0.818, 0.025], [0.818, 1.0, 0.021], [0.025, 0.021, 1.0]],
    "months": 119,
    "as_of": "12.2026",
}


def _download_monthly_returns() -> pd.DataFrame:
    prices = yf.download(
        ["USDTRY=X", "EURTRY=X", "GC=F", "XU100.IS"],
        period=f"{HISTORY_YEARS}y", interval="1d", progress=False, auto_adjust=True
    )["Close"]
    # Tatil günleri farklı olduğu için ay sonundaki son geçerli fiyat alınır.
    monthly = prices.ffill().resample("ME").last().dropna()
    change = monthly.pct_change()
    return pd.DataFrame({
        "Altın": (monthly["GC=F"] * monthly["USDTRY=X"]).pct_change(),
        "Dolar/Euro": (change["USDTRY=X"] + change["EURTRY=X"]) / 2,
        "BIST Hisseleri": change["XU100.IS"],
    }).dropna()


def _calculate_risk(returns: pd.DataFrame) -> dict:
    if len(returns) < MIN_MONTHS:
        raise ValueError(f"Yetersiz fiyat geçmişi: {len(returns)} ay")
    risk = {
        "volatility": [round(float(v), 4) for v in returns[MARKET_ASSETS].std() * np.sqrt(12)],
        "correlation": returns[MARKET_ASSETS].corr().round(3).values.tolist(),
        "months": len(returns),
        "as_of": returns.index[-1].strftime("%m.%Y"),
    }
    if not np.isfinite(risk["volatility"]).all() or not np.isfinite(risk["correlation"]).all():
        raise ValueError("Fiyat geçmişinden geçerli risk hesaplanamadı")
    return risk


def get_asset_risk() -> dict:
    """Piyasa varlıklarının riski: önce günlük önbellek, sonra yfinance, en son kayıtlı değer."""
    cached = None
    try:
        row = get_market_cache(CACHE_KEY)
        if row:
            cached = json.loads(row["data_value"])
            age = datetime.now(turkey_tz) - datetime.fromisoformat(cached["timestamp"])
            if age < timedelta(hours=CACHE_HOURS):
                return cached["risk"]
    except Exception:
        logger.exception("Risk önbelleği okunamadı")
        cached = None

    try:
        risk = _calculate_risk(_download_monthly_returns())
    except Exception:
        logger.exception("Fiyat geçmişi alınamadı; son bilinen risk değerleri kullanılıyor")
        return cached["risk"] if cached else SNAPSHOT

    save_market_cache(CACHE_KEY, json.dumps({
        "risk": risk, "timestamp": datetime.now(turkey_tz).isoformat()
    }))
    return risk


def build_assumptions(risk: dict = None, policy_rate: float = None, assets: list = ASSETS) -> dict:
    """Varlıkların beklenen getirisi, oynaklığı ve kovaryans matrisi.

    policy_rate ve assets, backtest'te geçmişteki faizi vermek ve tahvili çıkarmak için kullanılır.
    """
    risk = risk or get_asset_risk()
    if policy_rate is None:
        policy_rate = REFERENCE_DATA["tcmb_rate"]["value"]

    vol = np.array(risk["volatility"] + [ASSUMED_VOLATILITY[a] for a in ASSETS[3:]])
    corr = np.eye(len(ASSETS))
    corr[:3, :3] = risk["correlation"]
    for (a, b), value in ASSUMED_CORRELATION.items():
        i, j = ASSETS.index(a), ASSETS.index(b)
        corr[i, j] = corr[j, i] = value
    keep = [ASSETS.index(a) for a in assets]
    vol, corr = vol[keep], corr[np.ix_(keep, keep)]
    cov = corr * np.outer(vol, vol)

    risk_free = policy_rate / 100 * (1 - DEPOSIT_TAX)
    neutral = np.full(len(assets), 1 / len(assets))
    neutral_vol = np.sqrt(neutral @ cov @ neutral)
    expected = risk_free + MARKET_SHARPE * (cov @ neutral) / neutral_vol
    if "Devlet Tahvili" in assets:
        expected[assets.index("Devlet Tahvili")] = REFERENCE_DATA["bond_yield"]["value"] / 100 * (1 - BOND_TAX)
    expected[assets.index("Mevduat")] = risk_free

    return {
        "expected_returns": {a: round(float(r), 4) for a, r in zip(assets, expected)},
        "volatility": {a: round(float(v), 4) for a, v in zip(assets, vol)},
        "covariance": cov.tolist(),
        "risk_free": round(risk_free, 4),
        "months": risk["months"],
        "as_of": risk["as_of"],
    }


def _portfolio_stats(weights: np.ndarray, assumptions: dict) -> tuple:
    mu = np.array(list(assumptions["expected_returns"].values()))
    cov = np.array(assumptions["covariance"])
    return float(weights @ mu), float(np.sqrt(weights @ cov @ weights))


def _solve(assumptions: dict, max_volatility: float = None) -> np.ndarray:
    """max_volatility verilirse getiriyi en yükseğe, verilmezse riski en aza çıkarır."""
    mu = np.array(list(assumptions["expected_returns"].values()))
    cov = np.array(assumptions["covariance"])
    count = len(mu)
    constraints = [{"type": "eq", "fun": lambda w: w.sum() - 1}]
    if max_volatility is None:
        # Ölçekleme, çözücünün küçük varyans değerlerinde erken durmasını önler.
        objective = lambda w: 100 * (w @ cov @ w)
    else:
        objective = lambda w: -(w @ mu)
        constraints.append({"type": "ineq", "fun": lambda w: 100 * (max_volatility ** 2 - w @ cov @ w)})

    result = minimize(
        objective, np.full(count, 1 / count), method="SLSQP",
        bounds=[(MIN_WEIGHT, MAX_WEIGHT)] * count, constraints=constraints,
        options={"maxiter": 500, "ftol": 1e-10}
    )
    if not result.success:
        raise RuntimeError(f"Portföy optimizasyonu başarısız: {result.message}")
    return result.x


def _round_weights(weights: np.ndarray) -> np.ndarray:
    """Ağırlıkları toplamı %100 kalacak şekilde tam yüzdelere yuvarlar."""
    percent = weights * 100
    rounded = np.floor(percent + 1e-6)
    for i in np.argsort(rounded - percent)[:int(round(100 - rounded.sum()))]:
        rounded[i] += 1
    return rounded / 100


def optimize_portfolio(risk_profile: str, assumptions: dict = None) -> dict:
    assumptions = assumptions or build_assumptions()
    target = TARGET_VOLATILITY.get(risk_profile, TARGET_VOLATILITY["Dengeli"])
    _, lowest_volatility = _portfolio_stats(_solve(assumptions), assumptions)
    weights = _round_weights(_solve(assumptions, max(target, lowest_volatility * 1.001)))
    annual_return, volatility = _portfolio_stats(weights, assumptions)
    return {
        "weights": {a: round(float(w), 2) for a, w in zip(assumptions["expected_returns"], weights)},
        "annual_return": round(annual_return, 4),
        "volatility": round(volatility, 4),
        "sharpe": round((annual_return - assumptions["risk_free"]) / volatility, 2),
    }


def efficient_frontier(assumptions: dict, points: int = 15) -> list:
    """En düşük riskli portföyden en yüksek getiriliye uzanan (oynaklık, getiri) noktaları."""
    _, low = _portfolio_stats(_solve(assumptions), assumptions)
    _, high = _portfolio_stats(_solve(assumptions, 1.0), assumptions)
    frontier = []
    for target in np.linspace(low * 1.001, high, points):
        annual_return, volatility = _portfolio_stats(_solve(assumptions, target), assumptions)
        frontier.append({"volatility": round(volatility, 4), "annual_return": round(annual_return, 4)})
    return frontier
