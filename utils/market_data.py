import yfinance as yf
import requests
import json
from tenacity import retry, stop_after_attempt, wait_fixed
from datetime import datetime, timedelta
import pytz
import sys
import os

turkey_tz = pytz.timezone('Europe/Istanbul')

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db import save_market_cache, get_market_cache

# --- FALLBACK DEĞERLERİ (API çalışmazsa bunlar kullanılır) ---
# Son güncelleme: 31.12.2026
FALLBACK_DATA = {
    "usd_try": 51.71,
    "eur_try": 54.89,
    "gold_gram_try": 5869.0,
    "bist100": 11516.85,
    "fed_rate": 4.25,
}

# --- SON AÇIKLANAN RESMİ DEĞERLER ---
# Otomatik güncellenmez: her PPK kararı ve TÜİK açıklamasından sonra elle güncellenmeli.
REFERENCE_DATA = {
    "tcmb_rate": {"value": 36.0, "as_of": "10.12.2026"},
    "inflation_rate": {"value": 30.08, "as_of": "Kasım 2026"},
    "bond_yield": {"value": 37.62, "as_of": "30.12.2026"},  # 10 yıllık devlet tahvili
}

FED_CACHE_HOURS = 6
USD_CHANGE_CACHE_HOURS = 6

def _save_to_cache(key, value):
    try:
        save_market_cache(key, json.dumps({"value": value, "timestamp": datetime.now(turkey_tz).isoformat()}))
    except:
        pass

def _get_from_cache(key):
    try:
        row = get_market_cache(key)
        if row:
            data = json.loads(row['data_value'])
            return data['value'], data['timestamp']
    except:
        pass
    return None, None

def _get_fresh_from_cache(key, hours):
    """Önbellekteki değer `hours` saatten yeniyse döner, değilse None."""
    value, timestamp = _get_from_cache(key)
    if value is not None and datetime.now(turkey_tz) - datetime.fromisoformat(timestamp) < timedelta(hours=hours):
        return value
    return None

def _fetch_with_fallback(key, fetch_func):
    try:
        value = fetch_func()
        if value and value > 0:
            _save_to_cache(key, value)
            return value, "live"
    except Exception:
        pass
    cached_value, timestamp = _get_from_cache(key)
    if cached_value:
        return cached_value, f"cache:{timestamp}"
    return FALLBACK_DATA.get(key, 0), "fallback"

# --- USD/TRY ---
def get_usd_try():
    def fetch():
        ticker = yf.Ticker("USDTRY=X")
        data = ticker.fast_info
        return round(data.last_price, 2)
    return _fetch_with_fallback("usd_try", fetch)

# --- USD/TRY SON BİR AYLIK DEĞİŞİM (%) ---
def get_usd_monthly_change():
    """Veri alınamazsa None döner."""
    cached_value = _get_fresh_from_cache("usd_monthly_change", USD_CHANGE_CACHE_HOURS)
    if cached_value is not None:
        return cached_value
    try:
        prices = yf.Ticker("USDTRY=X").history(period="1mo")["Close"].dropna()
        change = round(float(prices.iloc[-1] / prices.iloc[0] - 1) * 100, 2)
    except Exception:
        return None
    _save_to_cache("usd_monthly_change", change)
    return change

# --- EUR/TRY ---
def get_eur_try():
    def fetch():
        ticker = yf.Ticker("EURTRY=X")
        data = ticker.fast_info
        return round(data.last_price, 2)
    return _fetch_with_fallback("eur_try", fetch)

# --- ALTIN (Gram/TRY) ---
def get_gold_gram_try():
    def fetch():
        gold_usd = yf.Ticker("GC=F").fast_info.last_price  # Ons altın USD
        usd_try, _ = get_usd_try()
        gram = (gold_usd / 31.1035) * usd_try  # Ons -> Gram dönüşümü
        return round(gram, 2)
    return _fetch_with_fallback("gold_gram_try", fetch)

# --- BIST100 ---
def get_bist100():
    def fetch():
        ticker = yf.Ticker("XU100.IS")
        data = ticker.fast_info
        return round(data.last_price, 2)
    return _fetch_with_fallback("bist100", fetch)

# --- TCMB FAİZ ORANI ---
def get_tcmb_rate():
    return REFERENCE_DATA["tcmb_rate"]["value"], "reference"

# --- ENFLASYON (yıllık TÜFE) ---
def get_inflation_rate():
    return REFERENCE_DATA["inflation_rate"]["value"], "reference"

# --- FED FAİZ ORANI (hedef aralığın üst sınırı) ---
def get_fed_rate():
    cached_value = _get_fresh_from_cache("fed_rate", FED_CACHE_HOURS)
    if cached_value:
        return cached_value, "live"

    def fetch():
        url = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json"
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        return float(response.json()["refRates"][0]["targetRateTo"])
    return _fetch_with_fallback("fed_rate", fetch)

# --- TÜM VERİLERİ TEK SEFERDE ÇEK ---
def get_all_market_data():
    usd, usd_source = get_usd_try()
    eur, eur_source = get_eur_try()
    gold, gold_source = get_gold_gram_try()
    bist, bist_source = get_bist100()
    tcmb, tcmb_source = get_tcmb_rate()
    inflation, inf_source = get_inflation_rate()
    fed, fed_source = get_fed_rate()

    data = {
        "usd_try": {"value": usd, "source": usd_source},
        "eur_try": {"value": eur, "source": eur_source},
        "gold_gram_try": {"value": gold, "source": gold_source},
        "bist100": {"value": bist, "source": bist_source},
        "tcmb_rate": {"value": tcmb, "source": tcmb_source, "as_of": REFERENCE_DATA["tcmb_rate"]["as_of"]},
        "inflation_rate": {"value": inflation, "source": inf_source, "as_of": REFERENCE_DATA["inflation_rate"]["as_of"]},
        "fed_rate": {"value": fed, "source": fed_source},
        "fetched_at": datetime.now(turkey_tz).strftime("%d.%m.%Y %H:%M")
    }
    return data

def get_data_status_message(market_data):
    sources = [v['source'] for k, v in market_data.items() if isinstance(v, dict) and 'source' in v]
    if all(s in ("live", "reference") for s in sources):
        return None
    fallback_count = sum(1 for s in sources if s == "fallback")
    cache_count = sum(1 for s in sources if "cache" in str(s))
    if fallback_count > 0:
        return f"⚠️ {fallback_count} veri kaynağına ulaşılamıyor. Son bilinen veriler kullanılıyor."
    if cache_count > 0:
        return f"ℹ️ Bazı veriler önbellekten yüklendi. ({market_data.get('fetched_at', '')})"
    return None