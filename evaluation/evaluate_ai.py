"""Sohbet yönlendirmesini ve RAG aramasını doğru cevabı bilinen sorularla ölçer.

Gerçek Gemini çağrısı yapar (GEMINI_API_KEY gerekir):  python evaluation/evaluate_ai.py
Kota yetmezse bölümler ayrı çalıştırılabilir:  python evaluation/evaluate_ai.py routing_holdout
Cevabı alınamayan sorular yanlış sayılmaz, ayrı raporlanır.

routing: yönlendirme istemi geliştirilirken kullanılan sorular.
routing_holdout: istem değiştirilmeden önce yazılan, geliştirmede kullanılmayan sorular.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.orchestrator import _route_by_keywords, classify_message
from utils.gemini_client import is_rate_limit_error, is_temporary_error
from utils.rag_system import get_vectorstore

QUESTIONS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "questions.json")
VALUE_TOLERANCE = 0.05  # Senaryo sayısında kabul edilen oransal fark
TOP_K = 3
WORKERS = 3


def load_questions() -> dict:
    with open(QUESTIONS_PATH, encoding="utf-8") as f:
        return json.load(f)


def is_correct(case: dict, decision) -> bool:
    """Uzman doğru olmalı; senaryoda tür ve sayı da doğru olmalı."""
    if decision.route != case["route"]:
        return False
    if case["route"] != "scenario":
        return True
    expected = case["scenario_value"]
    return (
        decision.scenario_type == case["scenario_type"]
        and decision.scenario_value is not None
        and abs(decision.scenario_value - expected) <= expected * VALUE_TOLERANCE
    )


def _with_patience(call, attempts: int = 4):
    """Geçici hata ve kota aşımında bekleyip yeniden dener."""
    for attempt in range(attempts):
        try:
            return call()
        except Exception as error:
            if attempt == attempts - 1 or not is_temporary_error(error):
                raise
            time.sleep(20 if is_rate_limit_error(error) else 4)


def _collect(cases: list, ask) -> tuple:
    """(soru, cevap) çiftlerini ve cevap alınamayan soruları döndürür."""
    def run(case):
        try:
            return case, _with_patience(lambda: ask(case)), None
        except Exception as error:
            return case, None, type(error).__name__

    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(run, cases))
    return [(c, a) for c, a, e in rows if e is None], [(c["question"], e) for c, _, e in rows if e]


def evaluate_routing(cases: list, market_data: dict) -> dict:
    answers, failed = _collect(cases, lambda case: classify_message(case["question"], market_data))
    by_route = {}
    for case, decision in answers:
        row = by_route.setdefault(case["route"], [0, 0])
        row[0] += is_correct(case, decision)
        row[1] += 1
    return {
        "correct": sum(is_correct(c, d) for c, d in answers), "total": len(answers), "failed": failed,
        "by_route": by_route,
        "keyword_correct": sum(is_correct(c, _route_by_keywords(c["question"])) for c, _ in answers),
        "mistakes": [
            f"{c['question']} → beklenen {c['route']} {c.get('scenario_type', '')} {c.get('scenario_value', '')}, "
            f"gelen {d.route} {d.scenario_type or ''} {d.scenario_value or ''}"
            for c, d in answers if not is_correct(c, d)
        ],
    }


def evaluate_retrieval(cases: list) -> dict:
    store = get_vectorstore()

    def find_rank(case):
        docs = store.similarity_search(case["question"], k=TOP_K)
        return next((i for i, d in enumerate(docs, 1) if case["expected"] in d.page_content), 0)

    answers, failed = _collect(cases, find_rank)
    ranks = [rank for _, rank in answers]
    return {
        "found": sum(r > 0 for r in ranks), "first": sum(r == 1 for r in ranks), "total": len(ranks),
        "failed": failed, "mistakes": [c["question"] for c, rank in answers if not rank],
    }


def print_list(title: str, rows: list) -> None:
    if rows:
        print(f"  {title}:")
        for row in rows:
            print(f"    - {row}")


def report_routing(title: str, cases: list, market_data: dict) -> None:
    result = evaluate_routing(cases, market_data)
    print(f"Yönlendirme, {title}: Gemini {result['correct']}/{result['total']}, "
          f"anahtar kelime yedeği {result['keyword_correct']}/{result['total']}")
    for route, (correct, total) in result["by_route"].items():
        print(f"  {route}: {correct}/{total}")
    print_list("Yanlış", result["mistakes"])
    print_list("Cevap alınamadı", result["failed"])


def report_retrieval(cases: list) -> None:
    result = evaluate_retrieval(cases)
    print(f"RAG: doğru bilgi ilk {TOP_K} parçada {result['found']}/{result['total']}, "
          f"ilk parçada {result['first']}/{result['total']}")
    print_list("Bulunamadı", result["mistakes"])
    print_list("Cevap alınamadı", result["failed"])


def main() -> None:
    questions = load_questions()
    sections = {
        "routing": lambda: report_routing("geliştirme soruları", questions["routing"], questions["market_data"]),
        "routing_holdout": lambda: report_routing("yeni sorular", questions["routing_holdout"], questions["market_data"]),
        "retrieval": lambda: report_retrieval(questions["retrieval"]),
    }
    for name in sys.argv[1:] or sections:
        sections[name]()


if __name__ == "__main__":
    main()
