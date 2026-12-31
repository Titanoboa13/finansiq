"""Risk profili, senaryo, Gemini tekrar deneme ve PDF testleri. İnternet gerektirmez."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import httpx
from google.genai import errors

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.orchestrator import ChatRoute
from agents.portfolio_agent import build_portfolio
from agents.profile_agent import calculate_risk_profile
from agents.scenario_agent import describe_scenario, run_scenario_agent
from utils import gemini_client, pdf_generator
from utils import portfolio_optimizer as optimizer
from utils.calculations import get_annual_inflation

STRONG = {"monthly_income": 100000, "monthly_expenses": 50000, "total_savings": 1000000, "goal_years": 15}
WEAK = {"monthly_income": 40000, "monthly_expenses": 40000, "total_savings": 20000, "goal_years": 3}
PROFILE = {
    "monthly_income": 60000, "monthly_expenses": 40000, "total_savings": 300000,
    "financial_goal": "Araç Alımı", "goal_amount": 1000000, "goal_years": 5, "risk_profile": "Dengeli",
}
MARKET = {"usd_try": {"value": 50.0}}


def answers(letter):
    return {"1": letter, "2": letter, "3": letter}


class RiskProfileTest(unittest.TestCase):
    def profile(self, letter, data, literacy=8, age=30):
        return calculate_risk_profile(answers(letter), literacy, data, age)["risk_profile"]

    def test_lower_of_tolerance_and_capacity_wins(self):
        self.assertEqual(self.profile("D", STRONG), "Agresif")
        self.assertEqual(self.profile("A", STRONG), "Muhafazakâr")
        self.assertEqual(self.profile("D", WEAK, age=65), "Muhafazakâr")
        self.assertEqual(self.profile("B", STRONG), "Dengeli")
        self.assertEqual(self.profile("C", STRONG), "Dengeli")

    def test_knowledge_alone_does_not_make_aggressive(self):
        self.assertEqual(self.profile("A", STRONG, literacy=10), "Muhafazakâr")

    def test_short_horizon_and_low_literacy_limit_risk(self):
        self.assertEqual(self.profile("D", {**STRONG, "goal_years": 2}), "Muhafazakâr")
        self.assertEqual(self.profile("D", STRONG, literacy=2), "Dengeli")

    def test_age_lowers_capacity(self):
        data = {**STRONG, "goal_years": 5, "monthly_expenses": 80000}
        young = calculate_risk_profile(answers("D"), 8, data, 25)
        old = calculate_risk_profile(answers("D"), 8, data, 70)
        self.assertEqual((young["capacity"], old["capacity"]), ("Agresif", "Dengeli"))

    def test_missing_values_do_not_crash(self):
        empty = {"monthly_income": 50000, "monthly_expenses": 0, "total_savings": 0, "goal_years": 5}
        result = calculate_risk_profile(answers("C"), 5, empty, None)
        self.assertIn(result["risk_profile"], optimizer.TARGET_VOLATILITY)
        self.assertTrue(result["reasons"])


class ScenarioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(optimizer, "get_asset_risk", return_value=optimizer.SNAPSHOT):
            cls.portfolio = build_portfolio(PROFILE, MARKET)

    def run_scenario(self, kind, value):
        return run_scenario_agent(kind, value, self.portfolio, PROFILE, explain=False)

    def test_inflation_drop_lowers_goal(self):
        result = self.run_scenario("inflation_drop", 15)
        self.assertAlmostEqual(result["inflation_rate"], get_annual_inflation() - 0.15)
        self.assertAlmostEqual(result["new_goal_amount"], 1000000 * (1 + result["inflation_rate"]) ** 5, delta=1)
        self.assertEqual(result["new_probability"]["real_goal_amount"], result["new_goal_amount"])
        self.assertLess(result["new_goal_amount"], result["base_goal_amount"])
        self.assertLess(result["new_final_value"], result["base_final_value"])
        # Getiriler de düştüğü için olasılık yalnızca ölçülü artar
        gain = result["new_probability"]["probability"] - result["base_probability"]
        self.assertTrue(0 < gain < 25, gain)

    def test_inflation_cannot_become_negative(self):
        self.assertEqual(self.run_scenario("inflation_drop", 90)["inflation_rate"], 0)

    def test_other_scenarios_keep_goal(self):
        for kind, value in (("usd_increase", 20), ("bist_crash", 20), ("gold_increase", 20), ("extra_monthly", 2000)):
            result = self.run_scenario(kind, value)
            self.assertEqual(result["new_goal_amount"], result["base_goal_amount"], kind)
            self.assertTrue(describe_scenario(result))

    def test_usd_target_is_shown(self):
        self.assertIn("50.00 → 60.00 TL", describe_scenario(self.run_scenario("usd_increase", 20)))


class GeminiRetryTest(unittest.TestCase):
    def generate(self, *outcomes):
        """Verilen hata/yanıt sırasıyla safe_generate çalıştırır; (yanıt, beklemeler, deneme sayısı) döner."""
        waits, client = [], MagicMock()
        client.models.generate_content.side_effect = outcomes
        with patch.object(gemini_client.genai, "Client", return_value=client), \
             patch.object(gemini_client, "_cache", {}), \
             patch.object(gemini_client.generate_with_retry.retry, "sleep", waits.append):
            reply = gemini_client.safe_generate("soru", fallback="yedek")
        return reply, waits, client.models.generate_content.call_count

    @staticmethod
    def error(code):
        return errors.APIError(code, {"error": {"message": "hata", "status": "X"}})

    def test_temporary_error_recovers_quickly(self):
        self.assertEqual(self.generate(self.error(503), MagicMock(text="yanıt")), ("yanıt", [2], 2))
        self.assertEqual(self.generate(httpx.ConnectError("x"), MagicMock(text="yanıt")), ("yanıt", [2], 2))

    def test_total_wait_is_limited(self):
        with self.assertLogs(gemini_client.logger, "WARNING"):
            self.assertEqual(self.generate(*[self.error(503)] * 3), ("yedek", [2, 4], 3))
        with self.assertLogs(gemini_client.logger, "WARNING"):
            self.assertEqual(self.generate(*[self.error(429)] * 3), ("yedek", [10, 10], 3))

    def test_permanent_error_is_not_retried(self):
        with self.assertLogs(gemini_client.logger, "WARNING"):
            self.assertEqual(self.generate(self.error(403)), ("yedek", [], 1))

    def test_structured_output_retries_once(self):
        waits, client = [], MagicMock()
        client.models.generate_content.side_effect = [self.error(503), MagicMock(text='{"route": "general"}')]
        with patch.object(gemini_client.genai, "Client", return_value=client), \
             patch.object(gemini_client.generate_structured.retry, "sleep", waits.append):
            decision = gemini_client.generate_structured("soru", ChatRoute)
        self.assertEqual((decision.route, waits), ("general", [2]))


class PdfTest(unittest.TestCase):
    def test_missing_charts_are_reported(self):
        with patch.object(pdf_generator.go.Figure, "to_image", side_effect=RuntimeError("Chrome yok")), \
             self.assertLogs(pdf_generator.logger, "ERROR"):
            pdf, missing = pdf_generator.generate_pdf_report(
                user_data={"name": "Test", "surname": "Kişi"}, profile_data=PROFILE,
                portfolio={"Altın": 0.5, "Mevduat": 0.5}, projection_data=[{"year": 2027, "value": 100.0}],
                goal_analysis={"future_amount": 200, "current_amount": 100, "inflation_rate": 0.3},
                expense_analysis={
                    "category_totals": {"Eğlence": 10}, "month": "Aralık 2026",
                    "monthly_savings_potential": 0, "annual_savings_potential": 0
                },
                gemini_advice="Tavsiye", expected_returns={"Altın": 0.3, "Mevduat": 0.3}
            )
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(missing, ["Portföy dağılımı", "Birikim projeksiyonu", "Harcama"])


if __name__ == "__main__":
    unittest.main()
