"""Alarm testleri: geçici veritabanı kullanır, internet gerektirmez."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents import market_watcher as watcher
from database import db

USER = 1


def market(usd=50.0, gold=5900.0, bist=11500.0, tcmb=36.0, fed=4.25, inflation=30.0, source="live"):
    values = {"usd_try": usd, "gold_gram_try": gold, "bist100": bist, "fed_rate": fed}
    data = {key: {"value": value, "source": source} for key, value in values.items()}
    data["tcmb_rate"] = {"value": tcmb, "source": "reference"}
    data["inflation_rate"] = {"value": inflation, "source": "reference"}
    return data


class AlarmTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(db, "DB_PATH", os.path.join(folder.name, "test.db"))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()

    def check(self, data, monthly=1.5):
        with patch.object(watcher, "get_all_market_data", return_value=data), \
             patch.object(watcher, "get_usd_monthly_change", return_value=monthly):
            return [alert["type"] for alert in watcher.run_market_watcher(USER, {})]

    def age_snapshot(self, naive=False, **delta):
        """Kayıtlı fiyatları geçmişe taşır."""
        key = f"prev_market_{USER}"
        snapshot = json.loads(db.get_market_cache(key)["data_value"])
        saved_at = datetime.now(watcher.turkey_tz) - timedelta(**delta)
        snapshot["timestamp"] = (saved_at.replace(tzinfo=None) if naive else saved_at).isoformat()
        db.save_market_cache(key, json.dumps(snapshot))

    def age_alarms(self, days):
        conn = db.get_connection()
        conn.execute("UPDATE alarms SET created_at = datetime(created_at, ?)", (f"-{days} days",))
        conn.commit()
        conn.close()

    def test_calm_market_has_no_alarm(self):
        self.assertEqual(self.check(market(tcmb=30)), [])
        self.assertEqual(self.check(market(tcmb=30, usd=50.3)), [])

    def test_same_alarm_is_saved_once(self):
        self.check(market(tcmb=30))
        self.assertEqual(self.check(market(tcmb=30, usd=52)), ["usd_spike"])
        for _ in range(5):
            self.assertEqual(self.check(market(tcmb=30, usd=52.1)), [])
        self.assertEqual(len(db.get_alarms(USER)), 1)

    def test_slow_rise_across_page_loads_is_detected(self):
        found = [t for usd in (50, 50.4, 50.8, 51.2) for t in self.check(market(tcmb=30, usd=usd))]
        self.assertEqual(found, ["usd_spike"])

    def test_gold_and_bist_moves(self):
        self.check(market(tcmb=30))
        self.assertEqual(self.check(market(tcmb=30, gold=6100, bist=11000)), ["gold_spike", "bist_crash"])

    def test_old_snapshot_does_not_create_price_alarm(self):
        self.check(market(tcmb=30))
        self.age_snapshot(days=90)
        self.assertEqual(self.check(market(tcmb=30, usd=60)), [])
        # Kayıt yenilendi: sonraki hareket yeni fiyata göre ölçülür
        self.assertEqual(self.check(market(tcmb=30, usd=60.5)), [])

    def test_snapshot_without_timezone_is_supported(self):
        self.check(market(tcmb=30))
        self.age_snapshot(naive=True, hours=30)
        self.assertEqual(self.check(market(tcmb=30, usd=52)), ["usd_spike"])

    def test_fallback_prices_are_ignored(self):
        self.check(market(tcmb=30))
        self.assertEqual(self.check(market(tcmb=30, usd=80, fed=9, source="fallback")), [])
        self.assertEqual(self.check(market(tcmb=30)), [])

    def test_rate_decisions_alarm_once_even_after_long_break(self):
        self.check(market(tcmb=30))
        self.age_snapshot(days=60)
        self.assertEqual(self.check(market(tcmb=29, fed=4.5)), ["tcmb_rate_change", "fed_rate_change"])
        self.assertEqual(self.check(market(tcmb=29, fed=4.5)), [])
        messages = " ".join(alarm["message"] for alarm in db.get_alarms(USER))
        self.assertIn("%30 seviyesinden %29 seviyesine düştü", messages)
        self.assertIn("%4.25 seviyesinden %4.5 seviyesine yükseldi", messages)

    def test_dollar_level_alone_is_not_an_alarm(self):
        self.assertEqual(self.check(market(tcmb=30, usd=95)), [])

    def test_unusual_monthly_rise(self):
        self.assertEqual(self.check(market(tcmb=30), monthly=6), ["usd_monthly_rise"])
        self.assertEqual(self.check(market(tcmb=30), monthly=6.2), [])
        self.assertEqual(self.check(market(tcmb=30), monthly=None), [])

    def test_ongoing_condition_repeats_only_after_cooldown(self):
        self.assertEqual(self.check(market()), ["rate_differential"])
        self.age_alarms(10)
        self.assertEqual(self.check(market()), [])
        self.assertEqual(db.get_alarms(USER), [])  # 7 günden eski alarm gösterilmez
        self.age_alarms(25)
        self.assertEqual(self.check(market()), ["rate_differential"])

    def test_alarms_belong_to_one_user(self):
        self.check(market())
        self.assertEqual(db.get_alarms(USER + 1), [])


if __name__ == "__main__":
    unittest.main()
