"""İnternet ve Gemini gerektirmeyen testler. Çalıştırma: python -m unittest discover tests"""
import os
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents import orchestrator
from agents.orchestrator import ChatRoute, run_workflow
from utils import portfolio_optimizer as optimizer
from utils.calculations import calculate_projection, simulate_goal

PROFILE = {
    "monthly_income": 60000, "monthly_expenses": 40000, "total_savings": 300000,
    "financial_goal": "Araç Alımı", "goal_amount": 1000000, "goal_years": 5,
    "risk_profile": "Dengeli", "communication_level": "orta",
}
MARKET = {"usd_try": {"value": 50.0}, "gold_gram_try": {"value": 5900.0}, "bist100": {"value": 11500.0}}


class OptimizerTest(unittest.TestCase):
    def setUp(self):
        self.assumptions = optimizer.build_assumptions(optimizer.SNAPSHOT)
        self.results = {
            p: optimizer.optimize_portfolio(p, self.assumptions) for p in optimizer.TARGET_VOLATILITY
        }

    def test_weights_are_valid(self):
        for result in self.results.values():
            weights = list(result["weights"].values())
            self.assertAlmostEqual(sum(weights), 1)
            self.assertGreaterEqual(min(weights), optimizer.MIN_WEIGHT - 0.01)
            self.assertLessEqual(max(weights), optimizer.MAX_WEIGHT + 0.01)

    def test_volatility_stays_near_target(self):
        for profile, result in self.results.items():
            self.assertLessEqual(result["volatility"], optimizer.TARGET_VOLATILITY[profile] + 0.005)

    def test_more_risk_means_more_expected_return(self):
        low, mid, high = (self.results[p] for p in ("Muhafazakâr", "Dengeli", "Agresif"))
        self.assertLess(low["annual_return"], mid["annual_return"])
        self.assertLess(mid["annual_return"], high["annual_return"])

    def test_optimum_beats_random_portfolios(self):
        mu = np.array(list(self.assumptions["expected_returns"].values()))
        cov = np.array(self.assumptions["covariance"])
        w = np.random.default_rng(0).dirichlet(np.ones(5), 50000)
        w = w[(w.min(axis=1) >= optimizer.MIN_WEIGHT) & (w.max(axis=1) <= optimizer.MAX_WEIGHT)]
        vol = np.sqrt(np.einsum("ij,jk,ik->i", w, cov, w))
        for profile, result in self.results.items():
            allowed = w[vol <= optimizer.TARGET_VOLATILITY[profile]]
            self.assertGreater(len(allowed), 0)
            # Ağırlıklar tam yüzdeye yuvarlandığı için küçük pay bırakılır
            self.assertGreaterEqual(result["annual_return"], (allowed @ mu).max() - 0.001)

    def test_frontier_is_increasing(self):
        returns = [p["annual_return"] for p in optimizer.efficient_frontier(self.assumptions)]
        self.assertTrue(all(b >= a - 1e-4 for a, b in zip(returns, returns[1:])))

    def test_short_history_is_rejected(self):
        with self.assertRaises(ValueError):
            optimizer._calculate_risk(pd.DataFrame(np.zeros((12, 3)), columns=optimizer.MARKET_ASSETS))

    def test_snapshot_is_used_when_offline(self):
        with patch.object(optimizer, "get_market_cache", return_value=None), \
             patch.object(optimizer, "_download_monthly_returns", side_effect=OSError), \
             self.assertLogs(optimizer.logger, "ERROR"):
            self.assertEqual(optimizer.get_asset_risk(), optimizer.SNAPSHOT)


class SimulationTest(unittest.TestCase):
    def test_projection_compounds_annual_return(self):
        self.assertAlmostEqual(calculate_projection(1000, 0, 0.35, 2)["final_value"], 1000 * 1.35 ** 2, places=1)

    def test_simulated_mean_matches_expected_return(self):
        result = simulate_goal(1000, 0, 1350, 0.35, 0.10, 1)
        # Lognormal dağılımda medyan ortalamanın altındadır: olasılık %50'den biraz düşük
        self.assertTrue(44 < result["probability"] < 50, result["probability"])
        self.assertAlmostEqual(result["range_by_year"][0]["median"], 1350, delta=15)

    def test_probability_depends_on_goal_and_savings(self):
        def probability(goal, monthly):
            return simulate_goal(300000, monthly, goal, 0.35, 0.11, 5)["probability"]
        self.assertGreater(probability(2e6, 10000), probability(4e6, 10000))
        self.assertGreater(probability(3e6, 20000), probability(3e6, 10000))

    def test_extra_saving_closes_the_gap(self):
        gap = simulate_goal(300000, 10000, 5e6, 0.35, 0.11, 5)
        closed = calculate_projection(300000, 10000 + gap["monthly_extra_needed"], 0.35, 5)
        self.assertAlmostEqual(closed["final_value"], 5e6, delta=50)


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.prompts = []
        def fake_generate(prompt, fallback=""):
            self.prompts.append(prompt)
            return "yanıt"
        for target in (
            "agents.orchestrator.safe_generate", "agents.portfolio_agent.safe_generate",
            "agents.scenario_agent.safe_generate", "agents.expense_agent.safe_generate",
        ):
            self._patch(target, side_effect=fake_generate)
        for module in ("orchestrator", "portfolio_agent", "scenario_agent", "expense_agent"):
            self._patch(f"agents.{module}.get_rag_context", return_value="bilgi")
        self._patch("utils.portfolio_optimizer.get_asset_risk", return_value=optimizer.SNAPSHOT)

    def _patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def chat(self, message, decision, **inputs):
        with patch.object(orchestrator, "generate_structured", **decision):
            return run_workflow("chat", message=message, profile=PROFILE, market_data=MARKET, **inputs)

    def test_page_tasks_end_after_their_agent(self):
        result = run_workflow("portfolio", profile=PROFILE, market_data=MARKET)
        self.assertEqual(result["trace"], ["Supervisor", "Portföy Agent"])
        self.assertEqual(result["portfolio_result"]["gemini_explanation"], "yanıt")

        scenario = run_workflow(
            "scenario", profile=PROFILE, portfolio_result=result["portfolio_result"],
            scenario_type="bist_crash", scenario_value=20
        )
        self.assertEqual(scenario["trace"], ["Supervisor", "Portföy Agent", "Senaryo Agent"])
        self.assertLess(scenario["scenario_result"]["change_amount"], 0)

    def test_chat_scenario_uses_specialists_and_one_reply(self):
        result = self.chat("Dolar %200 artarsa ne olur?", {"return_value": ChatRoute(
            route="scenario", scenario_type="usd_increase", scenario_value=200
        )})
        self.assertEqual(
            result["trace"],
            ["Supervisor", "Portföy Agent", "Senaryo Agent", "Bilgi Tabanı", "Danışman"]
        )
        self.assertEqual(result["scenario_value"], 100)  # Senaryo Lab üst sınırı
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("Dolar Artışı", self.prompts[0])

    def test_incomplete_scenario_becomes_general(self):
        result = self.chat("Dolar artarsa?", {"return_value": ChatRoute(route="scenario")})
        self.assertEqual(result["trace"], ["Supervisor", "Bilgi Tabanı", "Danışman"])

    def test_risky_message_goes_to_risk_educator(self):
        result = self.chat("Bütün paramı kriptoya yatırayım mı?", {"return_value": ChatRoute(route="general")})
        self.assertTrue(result["is_risky"])
        self.assertEqual(result["trace"][-1], "Risk Koçu")

    def test_keyword_routing_when_gemini_fails(self):
        with self.assertLogs(orchestrator.logger, "ERROR"):
            result = self.chat("Harcamalarım nasıl?", {"side_effect": OSError}, expenses=[
                {"category": "Eğlence", "amount": 12000}
            ])
        self.assertIn("Harcama Agent", result["trace"])
        self.assertIn("Eğlence 12,000 TL", self.prompts[0])

    def test_report_combines_portfolio_and_expenses(self):
        result = run_workflow("report", profile=PROFILE, market_data=MARKET, expenses=[])
        self.assertEqual(
            result["trace"], ["Supervisor", "Portföy Agent", "Harcama Agent", "Rapor Danışmanı"]
        )
        self.assertEqual(result["advice"], "yanıt")
        self.assertNotIn("expense_result", result)


if __name__ == "__main__":
    unittest.main()
