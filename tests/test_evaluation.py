"""Backtest ve yapay zeka değerlendirmesinin testleri. İnternet ve Gemini gerektirmez."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import httpx
import numpy as np
import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.orchestrator import ChatRoute
from evaluation import backtest, evaluate_ai
from utils.rag_system import _split_knowledge_base


def fake_returns(months=90):
    rng = np.random.default_rng(1)
    index = pd.period_range("2005-02", periods=months, freq="M")
    data = rng.multivariate_normal([0.01] * 3, np.diag([0.05, 0.04, 0.08]) ** 2, months)
    return pd.DataFrame(data, index=index, columns=backtest.MARKET_ASSETS)


class BacktestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.macro = backtest.load_macro()
        cls.returns = backtest.add_deposit(fake_returns(), cls.macro)

    def choose(self, history, month):
        return backtest.optimized_weights("Dengeli", history, self.macro["policy_rate"][month])[0]

    def test_future_data_does_not_change_past_results(self):
        changed = self.returns.copy()
        changed.iloc[80:] = changed.iloc[80:] * -3
        before = backtest.run_strategy(self.returns, self.choose)
        after = backtest.run_strategy(changed, self.choose)
        cutoff = self.returns.index[79]
        pd.testing.assert_series_equal(before[:cutoff], after[:cutoff])

    def test_strategy_sees_only_earlier_months(self):
        seen = []
        def choose(history, month):
            seen.append((history.index[-1], month))
            return np.full(4, 0.25)
        result = backtest.run_strategy(self.returns, choose)
        for (last_seen, month), measured in zip(seen, result.index):
            self.assertEqual(last_seen, month)
            self.assertEqual(month + 1, measured)

    def test_deposit_uses_rate_known_in_previous_month(self):
        month = pd.Period("2006-05", "M")
        rate = self.macro["policy_rate"][month - 1]
        yearly = (1 + self.returns["Mevduat"][month]) ** 12 - 1
        self.assertAlmostEqual(yearly, rate / 100 * (1 - backtest.DEPOSIT_TAX))

    def test_single_asset_pays_cost_once(self):
        result = backtest.run_strategy(self.returns, lambda history, month: np.array([1.0, 0, 0, 0]))
        gold = self.returns["Altın"].iloc[backtest.MIN_MONTHS:]
        self.assertAlmostEqual(result.iloc[0], (1 + gold.iloc[0]) * (1 - backtest.TRADE_COST) - 1)
        np.testing.assert_allclose(result.iloc[1:], gold.iloc[1:])

    def test_summary_values(self):
        index = pd.period_range("2020-01", periods=12, freq="M")
        monthly = pd.Series([0.10, -0.20] + [0.0] * 10, index=index)
        inflation = pd.Series([0.10] + [0.0] * 11, index=index)
        summary = backtest.summarize(monthly, pd.Series(0.0, index=index), inflation)
        self.assertAlmostEqual(summary["annual"], 1.1 * 0.8 - 1)
        self.assertAlmostEqual(summary["real"], 0.8 - 1)
        self.assertAlmostEqual(summary["drawdown"], -0.20)

    def test_interval_contains_constant_difference(self):
        index = pd.period_range("2010-01", periods=60, freq="M")
        diff, low, high = backtest.difference_interval(pd.Series(0.02, index=index), pd.Series(0.01, index=index))
        self.assertAlmostEqual(low, diff)
        self.assertAlmostEqual(high, diff)


class AiEvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = evaluate_ai.load_questions()

    def test_expected_facts_exist_in_knowledge_base(self):
        chunks = _split_knowledge_base()
        for case in self.questions["retrieval"]:
            self.assertTrue(any(case["expected"] in chunk for chunk in chunks), case["expected"])

    def test_holdout_questions_are_separate(self):
        used = {c["question"].lower() for c in self.questions["routing"]}
        self.assertFalse(used & {c["question"].lower() for c in self.questions["routing_holdout"]})

    def test_scenario_needs_correct_type_and_value(self):
        case = {"route": "scenario", "scenario_type": "usd_increase", "scenario_value": 20}
        def check(kind, value):
            return evaluate_ai.is_correct(case, ChatRoute(route="scenario", scenario_type=kind, scenario_value=value))
        self.assertTrue(check("usd_increase", 20.5))
        self.assertFalse(check("usd_increase", 30))
        self.assertFalse(check("gold_increase", 20))
        self.assertFalse(evaluate_ai.is_correct(case, ChatRoute(route="general")))

    def test_missing_answers_are_reported_separately(self):
        cases = [{"question": "a", "route": "general"}, {"question": "b", "route": "general"}]
        def classify(message, market_data):
            if message == "b":
                raise ValueError("bozuk yanıt")
            return ChatRoute(route="general")
        with patch.object(evaluate_ai, "classify_message", side_effect=classify):
            result = evaluate_ai.evaluate_routing(cases, {})
        self.assertEqual((result["correct"], result["total"]), (1, 1))
        self.assertEqual(result["failed"], [("b", "ValueError")])

    def test_temporary_error_is_retried(self):
        call = MagicMock(side_effect=[httpx.ConnectError("x"), "tamam"])
        with patch.object(evaluate_ai.time, "sleep"):
            self.assertEqual(evaluate_ai._with_patience(call), "tamam")

    def test_retrieval_can_fail(self):
        store = MagicMock()
        store.similarity_search.return_value = [MagicMock(page_content="ilgisiz"), MagicMock(page_content="aranan bilgi")]
        cases = [{"question": "a", "expected": "aranan"}, {"question": "b", "expected": "olmayan"}]
        with patch.object(evaluate_ai, "get_vectorstore", return_value=store):
            result = evaluate_ai.evaluate_retrieval(cases)
        self.assertEqual((result["found"], result["first"], result["mistakes"]), (1, 0, ["b"]))


if __name__ == "__main__":
    unittest.main()
