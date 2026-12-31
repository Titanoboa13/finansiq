"""Portföy yönteminin geçmiş verilerle sınanması (walk-forward backtest).

Her ay sonunda yalnızca o güne kadar bilinen verilerle portföy kurulur ve bir sonraki ayın
gerçek getirisi ölçülür. Tahvilin ücretsiz fiyat geçmişi olmadığı için tahvil dışarıda bırakılır.

Fiyatlar yfinance'ten iner; politika faizi ve TÜFE data/turkey_monthly.csv dosyasındadır (kaynak: BIS).
Çalıştırma:  python evaluation/backtest.py
"""
import os
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import yfinance as yf

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.portfolio_optimizer import (
    DEPOSIT_TAX, MARKET_ASSETS, TARGET_VOLATILITY, _calculate_risk, build_assumptions, optimize_portfolio
)

FOLDER = os.path.dirname(os.path.abspath(__file__))
ASSETS = MARKET_ASSETS + ["Mevduat"]
WINDOW_MONTHS = 120   # Uygulamadaki gibi en fazla 10 yıllık geçmiş
MIN_MONTHS = 60
TRADE_COST = 0.002    # Alınıp satılan tutarın %0,2'si (varsayım)
BOOTSTRAP_COUNT = 5000
BLOCK_MONTHS = 12


def load_macro() -> pd.DataFrame:
    macro = pd.read_csv(os.path.join(FOLDER, "data", "turkey_monthly.csv"))
    macro.index = pd.PeriodIndex(macro.pop("month"), freq="M")
    return macro


def download_returns() -> pd.DataFrame:
    prices = yf.download(
        ["USDTRY=X", "EURTRY=X", "GC=F", "XU100.IS"],
        start="2005-01-01", interval="1d", progress=False, auto_adjust=True
    )["Close"]
    monthly = prices.ffill().resample("ME").last().dropna()
    change = monthly.pct_change()
    returns = pd.DataFrame({
        "Altın": (monthly["GC=F"] * monthly["USDTRY=X"]).pct_change(),
        "Dolar/Euro": (change["USDTRY=X"] + change["EURTRY=X"]) / 2,
        "BIST Hisseleri": change["XU100.IS"],
    }).dropna()
    returns.index = returns.index.to_period("M")
    return returns


def add_deposit(returns: pd.DataFrame, macro: pd.DataFrame) -> pd.DataFrame:
    """Mevduat getirisi: önceki ay sonunda bilinen politika faizinin aylık, stopaj sonrası karşılığı."""
    known_rate = macro["policy_rate"].shift(1)
    deposit = (1 + known_rate / 100 * (1 - DEPOSIT_TAX)) ** (1 / 12) - 1
    return returns.assign(Mevduat=deposit).loc[:macro.index[-1]].dropna()


def optimized_weights(risk_profile: str, history: pd.DataFrame, policy_rate: float) -> tuple:
    """Uygulamadaki yöntemle ağırlıklar ve beklenen yıllık getiri."""
    risk = _calculate_risk(history.assign(date=history.index.to_timestamp()).set_index("date"))
    result = optimize_portfolio(risk_profile, build_assumptions(risk, policy_rate, ASSETS))
    return np.array([result["weights"][a] for a in ASSETS]), result["annual_return"]


def run_strategy(returns: pd.DataFrame, choose_weights) -> pd.Series:
    """choose_weights(geçmiş, ay) her ay sonunda çağrılır; yalnızca o ana kadarki getirileri görür."""
    held = np.zeros(len(ASSETS))
    results = {}
    for i in range(MIN_MONTHS, len(returns)):
        history = returns.iloc[max(0, i - WINDOW_MONTHS):i]
        weights = choose_weights(history, returns.index[i - 1])
        cost = np.abs(weights - held).sum() * TRADE_COST
        month_returns = returns.iloc[i].to_numpy()
        growth = 1 + weights @ month_returns
        results[returns.index[i]] = growth * (1 - cost) - 1
        held = weights * (1 + month_returns) / growth
    return pd.Series(results)


def summarize(monthly: pd.Series, deposit: pd.Series, inflation: pd.Series) -> dict:
    years = len(monthly) / 12
    wealth = (1 + monthly).cumprod()
    real_wealth = wealth / (1 + inflation).cumprod()
    excess = monthly - deposit
    return {
        "annual": wealth.iloc[-1] ** (1 / years) - 1,
        "real": real_wealth.iloc[-1] ** (1 / years) - 1,
        "volatility": monthly.std() * np.sqrt(12),
        "drawdown": (wealth / wealth.cummax().clip(lower=1) - 1).min(),
        "sharpe": excess.mean() / excess.std() * np.sqrt(12) if excess.std() > 1e-3 else float("nan"),
    }


def difference_interval(strategy: pd.Series, benchmark: pd.Series) -> tuple:
    """Yıllık logaritmik getiri farkının %95 güven aralığı (12 aylık bloklarla bootstrap)."""
    diff = (np.log1p(strategy) - np.log1p(benchmark)).to_numpy()
    rng = np.random.default_rng(42)
    block_count = int(np.ceil(len(diff) / BLOCK_MONTHS))
    starts = rng.integers(0, len(diff) - BLOCK_MONTHS + 1, (BOOTSTRAP_COUNT, block_count))
    samples = diff[(starts[..., None] + np.arange(BLOCK_MONTHS)).reshape(BOOTSTRAP_COUNT, -1)[:, :len(diff)]]
    low, high = np.percentile(samples.mean(axis=1) * 12, [2.5, 97.5])
    return diff.mean() * 12, low, high


def run_backtest(returns: pd.DataFrame, macro: pd.DataFrame) -> dict:
    """returns: ASSETS sütunlu aylık getiriler. Bütün stratejiler aynı aylarda ölçülür."""
    expected = {profile: [] for profile in TARGET_VOLATILITY}

    def optimized(profile):
        def choose(history, month):
            weights, annual_return = optimized_weights(profile, history, macro["policy_rate"][month])
            expected[profile].append(annual_return)
            return weights
        return choose

    def fixed(weights):
        return lambda history, month: np.array(weights, dtype=float)

    series = {f"FinansIQ {profile}": run_strategy(returns, optimized(profile)) for profile in TARGET_VOLATILITY}
    series["Eşit dağılım"] = run_strategy(returns, fixed([0.25] * 4))
    for i, asset in enumerate(ASSETS):
        series[f"Yalnızca {asset}"] = run_strategy(returns, fixed(np.eye(4)[i]))

    months = series["Eşit dağılım"].index
    inflation = macro["cpi"].pct_change()[months]
    return {
        "series": series, "inflation": inflation,
        "summary": {name: summarize(s, returns["Mevduat"][months], inflation) for name, s in series.items()},
        "expected": {profile: float(np.mean(values)) for profile, values in expected.items()},
    }


def save_chart(result: dict, path: str) -> None:
    """Enflasyondan arındırılmış birikim; öne çıkan tek çizgi Dengeli portföydür."""
    names = ["Yalnızca Altın", "Yalnızca BIST Hisseleri", "Yalnızca Dolar/Euro", "Yalnızca Mevduat", "FinansIQ Dengeli"]
    fig = go.Figure()
    for name in names:
        real = 100 * (1 + result["series"][name]).cumprod() / (1 + result["inflation"]).cumprod()
        main_line = name == "FinansIQ Dengeli"
        fig.add_trace(go.Scatter(
            x=[str(month) for month in real.index], y=real.tolist(), mode="lines", showlegend=False,
            line=dict(color="#0D9488" if main_line else "#94A3B8", width=3.5 if main_line else 1.5)
        ))
        fig.add_annotation(
            x=str(real.index[-1]), y=float(np.log10(real.iloc[-1])), text=name.replace("Yalnızca ", ""),
            xanchor="left", xshift=6, showarrow=False,
            font=dict(size=13, color="#0F172A" if main_line else "#64748B")
        )
    fig.add_hline(y=100, line=dict(color="#CBD5E1", width=1, dash="dot"))
    fig.update_layout(
        title=dict(text="100 TL'nin alım gücü (enflasyondan arındırılmış, logaritmik ölçek)", font=dict(size=16, color="#0F172A")),
        width=950, height=460, paper_bgcolor="white", plot_bgcolor="white", margin=dict(l=50, r=150, t=60, b=40),
        xaxis=dict(type="date", range=[str(real.index[0]), str(real.index[-1])], gridcolor="#F1F5F9", tickfont=dict(color="#64748B")),
        yaxis=dict(type="log", gridcolor="#E2E8F0", tickfont=dict(color="#64748B"), tickvals=[50, 75, 100, 150, 200, 300, 400, 600])
    )
    fig.write_image(path, scale=2)


def main() -> None:
    macro = load_macro()
    result = run_backtest(add_deposit(download_returns(), macro), macro)
    months = result["inflation"].index
    def percent(value):
        return f"{'-' if value < 0 else ''}%{abs(value) * 100:.1f}"

    print(f"{months[0]} - {months[-1]} ({len(months)} ay)\n")
    print("| Strateji | Yıllık getiri | Reel getiri | Oynaklık | En büyük düşüş | Sharpe |\n|---|---|---|---|---|---|")
    for name, s in result["summary"].items():
        sharpe = "-" if np.isnan(s["sharpe"]) else f"{s['sharpe']:.2f}"
        values = " | ".join(percent(s[key]) for key in ("annual", "real", "volatility", "drawdown"))
        print(f"| {name} | {values} | {sharpe} |")
    print("\nBeklenen ve gerçekleşen yıllık getiri:")
    for profile, value in result["expected"].items():
        print(f"  {profile}: %{value*100:.1f} beklendi, %{result['summary'][f'FinansIQ {profile}']['annual']*100:.1f} gerçekleşti")
    print("\nDengeli portföyün yıllık (log) getiri farkı ve %95 güven aralığı:")
    for name in ("Eşit dağılım", "Yalnızca Mevduat", "Yalnızca Altın"):
        diff, low, high = difference_interval(result["series"]["FinansIQ Dengeli"], result["series"][name])
        print(f"  {name}: {diff*100:+.1f} puan [{low*100:+.1f}, {high*100:+.1f}]")
    save_chart(result, os.path.join(FOLDER, "backtest.png"))


if __name__ == "__main__":
    main()
