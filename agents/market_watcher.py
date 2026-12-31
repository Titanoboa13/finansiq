import json
import logging
import os
import sys
from datetime import datetime, timedelta

import pytz

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.db import get_market_cache, has_recent_alarm, save_alarm, save_market_cache
from utils.market_data import get_all_market_data, get_usd_monthly_change

logger = logging.getLogger(__name__)
turkey_tz = pytz.timezone('Europe/Istanbul')

# Yüzde değişim eşikleri. Fiyat seviyesi değil değişim kullanılır; böylece eşikler eskimez.
THRESHOLDS = {
    "usd_move": 2.0,
    "gold_spike": 3.0,
    "bist_crash": -3.0,
    "usd_monthly_rise": 5.0,
}

PRICE_KEYS = ("usd_try", "gold_gram_try", "bist100")
RATE_NAMES = {"tcmb_rate": "TCMB politika faizi", "fed_rate": "FED faizi (üst sınır)"}

# Fiyatlar bu kadar eski bir kayıtla karşılaştırılır, ardından kayıt yenilenir.
BASELINE_HOURS = 24
# Daha eski kayıt "ani hareket" göstermez; alarm üretilmeden yenilenir.
BASELINE_MAX_DAYS = 7

# Aynı türde alarm bu süre dolmadan tekrar kaydedilmez.
DEFAULT_COOLDOWN_HOURS = 24
COOLDOWN_HOURS = {
    "usd_monthly_rise": 24 * 7,
    "high_inflation": 24 * 30,
    "rate_differential": 24 * 30,
    # Faiz değişikliği zaten yalnızca bir kez algılanır.
    "tcmb_rate_change": 0,
    "fed_rate_change": 0,
}

def _is_reliable(item: dict) -> bool:
    """Yedek veya önbellek değerleri gerçek bir piyasa hareketi sayılmaz."""
    return item.get('source') in ('live', 'reference') and item.get('value', 0) > 0

def _percent_change(current: float, previous: float) -> float:
    return (current - previous) / previous * 100

def check_price_changes(current: dict, previous: dict) -> list:
    """current ve previous: {varlık: fiyat}. Yalnızca ikisinde de bulunanlar karşılaştırılır."""
    changes = {
        key: _percent_change(current[key], previous[key])
        for key in PRICE_KEYS if current.get(key) and previous.get(key)
    }
    alerts = []

    usd = changes.get("usd_try", 0)
    if usd >= THRESHOLDS["usd_move"]:
        alerts.append({
            "type": "usd_spike",
            "message": f"⚠️ Dolar/TL kısa sürede %{usd:.1f} artarak {current['usd_try']:.2f} TL oldu. "
                       f"Portföyüne etkisini simüle etmek ister misin?"
        })
    elif usd <= -THRESHOLDS["usd_move"]:
        alerts.append({
            "type": "usd_drop",
            "message": f"ℹ️ Dolar/TL kısa sürede %{abs(usd):.1f} düşerek {current['usd_try']:.2f} TL oldu."
        })

    gold = changes.get("gold_gram_try", 0)
    if gold >= THRESHOLDS["gold_spike"]:
        alerts.append({
            "type": "gold_spike",
            "message": f"🥇 Gram altın kısa sürede %{gold:.1f} artarak {current['gold_gram_try']:.0f} TL oldu. "
                       f"Portföyüne etkisini simüle etmek ister misin?"
        })

    bist = changes.get("bist100", 0)
    if bist <= THRESHOLDS["bist_crash"]:
        alerts.append({
            "type": "bist_crash",
            "message": f"⚠️ BIST100 kısa sürede %{abs(bist):.1f} düştü. "
                       f"Portföyüne etkisini simüle etmek ister misin?"
        })

    return alerts

def check_rate_changes(current: dict, previous: dict) -> list:
    alerts = []
    for key, name in RATE_NAMES.items():
        old, new = previous.get(key), current.get(key)
        if not old or not new or old == new:
            continue
        direction = "yükseldi" if new > old else "düştü"
        effect = (
            "Faiz artışı genellikle mevduat getirisini yükseltir, hisseleri baskılar."
            if new > old else
            "Faiz indirimi genellikle mevduat getirisini düşürür, hisseleri destekler."
        ) if key == "tcmb_rate" else (
            "FED faizinin artması doları güçlendirebilir." if new > old
            else "FED faizinin düşmesi doları zayıflatabilir."
        )
        alerts.append({
            "type": f"{key}_change",
            "message": f"⚠️ {name} %{old:g} seviyesinden %{new:g} seviyesine {direction}. {effect}"
        })
    return alerts

def get_static_alerts(market_data: dict, usd_monthly_change: float = None) -> list:
    """Tek bir andaki değerlere bakan alarmlar."""
    alerts = []
    inflation = market_data.get('inflation_rate', {}).get('value', 0)
    tcmb_rate = market_data.get('tcmb_rate', {}).get('value', 0)
    fed_rate = market_data.get('fed_rate', {}).get('value', 0)

    if usd_monthly_change is not None and usd_monthly_change >= THRESHOLDS["usd_monthly_rise"]:
        alerts.append({
            "type": "usd_monthly_rise",
            "message": f"⚠️ Dolar/TL son bir ayda %{usd_monthly_change:.1f} arttı; bu alışılmışın üzerinde bir "
                       f"yükseliş. Portföyüne etkisini simüle etmek ister misin?"
        })

    if inflation > 50:
        alerts.append({
            "type": "high_inflation",
            "message": f"⚠️ Yıllık enflasyon %{inflation:.0f} seviyesinde. Birikiminin alım gücünü korumak için "
                       f"portföyünü gözden geçirmek ister misin?"
        })

    if tcmb_rate > 0 and fed_rate > 0 and tcmb_rate - fed_rate > 30:
        alerts.append({
            "type": "rate_differential",
            "message": f"📊 TCMB faizi (%{tcmb_rate:g}) ile FED faizi (%{fed_rate:g}) arasındaki fark yüksek. "
                       f"TL mevduat dövize göre yüksek faiz sunuyor, ancak kur riski devam ediyor."
        })

    return alerts

def _load_snapshot(cache_key: str) -> dict:
    row = get_market_cache(cache_key)
    if not row:
        return {}
    try:
        return json.loads(row['data_value'])
    except ValueError:
        logger.warning("Önceki piyasa kaydı okunamadı, yenisi oluşturulacak")
        return {}

def _snapshot_age(snapshot: dict, now: datetime):
    if not snapshot.get('timestamp'):
        return None
    saved_at = datetime.fromisoformat(snapshot['timestamp'])
    if saved_at.tzinfo is None:  # Eski kayıtlarda saat dilimi yok
        saved_at = turkey_tz.localize(saved_at)
    return now - saved_at

def run_market_watcher(user_id: int, profile_data: dict) -> list:
    """Piyasayı son kayıtla karşılaştırır ve yalnızca yeni alarmları kaydedip döndürür."""
    market_data = get_all_market_data()
    current = {
        key: market_data[key]['value']
        for key in (*PRICE_KEYS, *RATE_NAMES) if _is_reliable(market_data.get(key, {}))
    }

    cache_key = f"prev_market_{user_id}"
    snapshot = _load_snapshot(cache_key)
    now = datetime.now(turkey_tz)
    age = _snapshot_age(snapshot, now)

    candidates = check_rate_changes(current, snapshot)
    if age is not None and age <= timedelta(days=BASELINE_MAX_DAYS):
        candidates += check_price_changes(current, snapshot)
    candidates += get_static_alerts(market_data, get_usd_monthly_change())

    # Faizler her seferinde, fiyatlar günde bir güncellenir. Güvenilir yeni değer yoksa eskisi korunur.
    updated = dict(snapshot)
    updated.update({key: current[key] for key in RATE_NAMES if key in current})
    if age is None or age >= timedelta(hours=BASELINE_HOURS):
        updated.update({key: current[key] for key in PRICE_KEYS if key in current})
        updated['timestamp'] = now.isoformat()
    save_market_cache(cache_key, json.dumps(updated))

    new_alerts = []
    for alert in candidates:
        cooldown = COOLDOWN_HOURS.get(alert['type'], DEFAULT_COOLDOWN_HOURS)
        if cooldown and has_recent_alarm(user_id, alert['type'], cooldown):
            continue
        save_alarm(user_id, alert['type'], alert['message'])
        new_alerts.append(alert)
    return new_alerts
