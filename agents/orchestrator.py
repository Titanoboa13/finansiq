"""FinansIQ agent akışı (LangGraph).

Bütün sayfalar run_workflow() ile aynı grafiği çalıştırır. Supervisor isteği uzman
agent'a yönlendirir; sohbette hangi uzmanın gerektiğine Gemini karar verir.
"""
import logging
import operator
import os
import sys
from typing import Annotated, Literal, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.expense_agent import run_expense_agent
from agents.market_watcher import run_market_watcher
from agents.portfolio_agent import run_portfolio_agent
from agents.profile_agent import run_profile_agent
from agents.scenario_agent import SCENARIO_DEFINITIONS, describe_scenario, run_scenario_agent
from utils.gemini_client import generate_structured, safe_generate
from utils.market_data import REFERENCE_DATA
from utils.rag_system import get_rag_context

logger = logging.getLogger(__name__)

RISK_KEYWORDS = [
    "kripto", "bitcoin", "ethereum", "tüm param", "bütün param",
    "hepsini", "tek hisse", "borç al", "kredi çek", "mortgage",
    "kaldıraç", "leverage", "margin"
]

def detect_risk(message: str) -> bool:
    message_lower = message.lower()
    return any(kw in message_lower for kw in RISK_KEYWORDS)


# ── DURUM ────────────────────────────────────────────────────────────────────
class WorkflowState(TypedDict, total=False):
    # Girdiler
    task: Literal["profile", "watch", "portfolio", "scenario", "expense", "report", "chat"]
    user_id: int
    profile: dict
    market_data: dict
    expenses: list
    scenario_type: str
    scenario_value: float
    message: str
    chat_history: list
    # Agent çıktıları
    route: str
    profile_summary: str
    alerts: list
    portfolio_result: dict
    scenario_result: dict
    expense_result: dict
    rag_context: str
    is_risky: bool
    reply: str
    advice: str
    # Çalışan adımlar, sırasıyla
    trace: Annotated[list, operator.add]


# ── SUPERVISOR ───────────────────────────────────────────────────────────────
class ChatRoute(BaseModel):
    """Sohbet mesajını hangi uzmanın yanıtlayacağı."""
    route: Literal["portfolio", "scenario", "expense", "general"]
    scenario_type: Optional[Literal[
        "usd_increase", "bist_crash", "inflation_drop", "extra_monthly", "gold_increase"
    ]] = None
    scenario_value: Optional[float] = Field(
        default=None, description="Yüzde değişim (pozitif), inflation_drop için puan veya extra_monthly için aylık TL"
    )

def _route_by_keywords(message: str) -> ChatRoute:
    """Gemini'ye ulaşılamazsa kullanılan basit yönlendirme."""
    text = message.lower()
    if any(kw in text for kw in ["harcama", "masraf", "bütçe", "tasarruf oran"]):
        return ChatRoute(route="expense")
    if any(kw in text for kw in ["portföy", "hedefim", "olasılı", "dağılım"]):
        return ChatRoute(route="portfolio")
    return ChatRoute(route="general")

def classify_message(message: str, market_data: dict) -> ChatRoute:
    """Mesajı Gemini ile sınıflandırır; hata çağırana iletilir."""
    prompt = f"""
Bir finans asistanının yönlendiricisisin. Kullanıcı mesajını tek bir uzmana yönlendir.

- portfolio: kullanıcının kendi portföyü, parasını hangi yatırıma ne kadar ayıracağı, birikiminin gelecekte ne kadar olacağı veya hedefine ulaşıp ulaşamayacağı
- scenario: "X olursa portföyüm ne olur?" türü sayısal bir varsayım
- expense: kullanıcının kendi harcamaları veya bütçesi
- general: kullanıcının kendi hesaplarını gerektirmeyen her şey (genel finans bilgisi, piyasa, vergi, kripto, selamlaşma)

scenario seçersen scenario_type ve scenario_value alanlarını da doldur:
usd_increase (dolar yüzde artışı), bist_crash (borsa yüzde düşüşü), gold_increase (altın yüzde
artışı), inflation_drop (yıllık enflasyonun kaç puan düşeceği), extra_monthly (her ay ek TL tasarruf).
Kullanıcı hedef fiyat verdiyse güncel fiyata göre yüzde değişimi hesapla.
Güncel USD/TL: {market_data.get('usd_try', {}).get('value', '-')}, gram altın: {market_data.get('gold_gram_try', {}).get('value', '-')} TL, BIST100: {market_data.get('bist100', {}).get('value', '-')}, yıllık enflasyon: %{REFERENCE_DATA['inflation_rate']['value']}
Tür veya sayı belirsizse ya da değişim bu türlerin tersi yönündeyse general seç.

Kullanıcı mesajı: {message}
"""
    decision = generate_structured(prompt, ChatRoute)
    if decision.route == "scenario" and (
        decision.scenario_type is None or not decision.scenario_value or decision.scenario_value <= 0
    ):
        return ChatRoute(route="general")
    return decision

def _route_chat(state: WorkflowState) -> ChatRoute:
    try:
        return classify_message(state["message"], state.get("market_data") or {})
    except Exception:
        logger.exception("Gemini yönlendirmesi başarısız; anahtar kelimeler kullanılıyor")
        return _route_by_keywords(state["message"])

def supervisor(state: WorkflowState) -> dict:
    if state["task"] != "chat":
        return {"route": state["task"], "trace": ["Supervisor"]}

    decision = _route_chat(state)
    update = {
        "route": decision.route,
        "is_risky": detect_risk(state["message"]),
        "trace": ["Supervisor"]
    }
    if decision.route == "scenario":
        # Senaryo Lab ile aynı sınırlar geçerlidir.
        limits = SCENARIO_DEFINITIONS[decision.scenario_type]
        update["scenario_type"] = decision.scenario_type
        update["scenario_value"] = min(max(decision.scenario_value, limits["min"]), limits["max"])
    return update


# ── UZMAN AGENT'LAR ──────────────────────────────────────────────────────────
# Sohbet ve raporda uzmanlar yalnızca hesap yapar; metni tek bir danışman yazar.
def _explains(state: WorkflowState, own_task: str) -> bool:
    return state["task"] == own_task

def profile_node(state: WorkflowState) -> dict:
    return {"profile_summary": run_profile_agent(state["profile"]), "trace": ["Profil Agent"]}

def market_watcher_node(state: WorkflowState) -> dict:
    return {"alerts": run_market_watcher(state["user_id"], state["profile"]), "trace": ["Piyasa Agent"]}

def portfolio_node(state: WorkflowState) -> dict:
    if state.get("portfolio_result"):
        return {"trace": ["Portföy Agent"]}
    result = run_portfolio_agent(
        state["profile"], state.get("market_data"), explain=_explains(state, "portfolio")
    )
    return {"portfolio_result": result, "trace": ["Portföy Agent"]}

def scenario_node(state: WorkflowState) -> dict:
    result = run_scenario_agent(
        state["scenario_type"], state["scenario_value"], state["portfolio_result"],
        state["profile"], explain=_explains(state, "scenario")
    )
    return {"scenario_result": result, "trace": ["Senaryo Agent"]}

def expense_node(state: WorkflowState) -> dict:
    if not state.get("expenses"):
        return {"trace": ["Harcama Agent"]}
    result = run_expense_agent(state["expenses"], state["profile"], explain=_explains(state, "expense"))
    return {"expense_result": result, "trace": ["Harcama Agent"]}


# ── SOHBET ───────────────────────────────────────────────────────────────────
def _style(profile: dict) -> str:
    return {
        "basit": "çok sade Türkçeyle, günlük hayattan örneklerle, teknik terim kullanmadan",
        "teknik": "teknik finansal terminolojiyle, sayısal analizle",
    }.get(profile.get("communication_level"), "anlaşılır Türkçeyle")

def _findings(state: WorkflowState) -> str:
    """Bu mesaj için çalışan uzmanların hesaplarını danışmana aktarır."""
    route, lines = state["route"], []
    if route in ("portfolio", "scenario"):
        result = state["portfolio_result"]
        goal = result["goal_probability"]
        lines += [
            "Önerilen portföy: " + ", ".join(f"{k} %{v*100:.0f}" for k, v in result["portfolio"].items()),
            f"Beklenen yıllık getiri %{result['annual_return']*100:.1f}, yıllık oynaklık %{result['volatility']*100:.1f}",
            f"Hedefin enflasyon düzeltmeli tutarı {goal['real_goal_amount']:,.0f} TL, beklenen birikim {goal['projected_value']:,.0f} TL",
            f"Hedefe ulaşma olasılığı %{goal['probability']}, beklenen birikimi hedefe eşitleyen ek aylık tasarruf {goal['monthly_extra_needed']:,.0f} TL (bu durumda olasılık yaklaşık %50 olur)",
        ]
    if route == "scenario":
        result = state["scenario_result"]
        lines += [
            f"Simüle edilen senaryo: {describe_scenario(result)}",
            f"Vade sonu birikim {result['base_final_value']:,.0f} TL yerine {result['new_final_value']:,.0f} TL (%{result['change_percent']:+.1f})",
            f"Bu senaryoda hedefin enflasyon düzeltmeli tutarı {result['new_goal_amount']:,.0f} TL",
            f"Bu senaryoda hedefe ulaşma olasılığı %{result['new_probability']['probability']}",
        ]
    if route == "expense":
        if state.get("expense_result"):
            analysis = state["expense_result"]["analysis"]
            lines += [
                f"{analysis['month']} toplam harcaması {analysis['total_spent']:,.0f} TL, tasarruf oranı %{analysis['savings_rate']}",
                "Kategoriler: " + ", ".join(f"{k} {v:,.0f} TL" for k, v in analysis["category_totals"].items()),
            ]
            lines += [
                f"{w['category']} önerilen sınırı {w['excess']:,.0f} TL aşıyor" for w in analysis["warnings"]
            ]
        else:
            lines.append("Kullanıcının kayıtlı harcaması yok; Harcama Analizi sayfasından eklemesi gerekiyor.")
    return "\n".join(f"- {line}" for line in lines)

def knowledge_node(state: WorkflowState) -> dict:
    return {"rag_context": get_rag_context(state["message"]), "trace": ["Bilgi Tabanı"]}

def risk_educator_node(state: WorkflowState) -> dict:
    prompt = f"""
Sen FinansIQ'nun finansal koç ve risk uzmanısın. {_style(state['profile'])} yaz.

Kullanıcı şunu söyledi: "{state['message']}"

Finansal Bilgi Tabanı:
{state['rag_context']}

Uzman Hesapları:
{_findings(state)}

Bu yüksek riskli bir finansal karar içeriyor.
Kullanıcıyı eğit ve uyar. Şunları yap:
1. Riskleri 2-3 cümleyle açıkla
2. Alternatif bir yaklaşım öner
3. "Yine de simüle etmemi ister misin?" diye sor

Paternalist olma, kullanıcıya saygılı davran.
Türkçe yaz.
"""
    return {"reply": _generate_reply(prompt), "trace": ["Risk Koçu"]}

def advisor_node(state: WorkflowState) -> dict:
    profile = state["profile"]
    market_data = state.get("market_data") or {}
    history = "\n".join(
        f"{'Kullanıcı' if m['role'] == 'user' else 'FinansIQ'}: {m['content']}"
        for m in (state.get("chat_history") or [])[-6:]
    )

    def market(key, field="value"):
        return market_data.get(key, {}).get(field, "-")

    prompt = f"""
Sen FinansIQ'nun finansal danışmanısın. {_style(profile)} yaz.
Sadece Türkiye finansal piyasaları ve kişisel finans konularında yardım et.
Finans dışı konularda kibarca konu dışı olduğunu belirt.

Kullanıcı Profili:
- Risk Profili: {profile.get('risk_profile', 'Dengeli')}
- Aylık Gelir: {profile.get('monthly_income', 0):,.0f} TL
- Toplam Birikim: {profile.get('total_savings', 0):,.0f} TL
- Hedef: {profile.get('financial_goal', '-')}

Güncel Piyasa:
- USD/TL: {market('usd_try')}
- Altın: {market('gold_gram_try')} TL/gram
- BIST100: {market('bist100')}
- TCMB Faiz: %{market('tcmb_rate')} (son karar: {market('tcmb_rate', 'as_of')})
- Yıllık Enflasyon: %{market('inflation_rate')} (dönem: {market('inflation_rate', 'as_of')})
- FED Faizi (üst sınır): %{market('fed_rate')}

Uzman Hesapları (kullanıcıya özel; varsa yanıtını bunlara dayandır, sayıları değiştirme):
{_findings(state)}

Finansal Bilgi Tabanı:
{state['rag_context']}

Sohbet Geçmişi:
{history}

Kullanıcının Sorusu: {state['message']}

Kısa, net ve yardımcı bir yanıt ver. Türkçe yaz.
"""
    return {"reply": _generate_reply(prompt), "trace": ["Danışman"]}

def _generate_reply(prompt: str) -> str:
    return safe_generate(prompt=prompt, fallback="Şu an yanıt üretemiyorum. Lütfen tekrar deneyin.")


# ── RAPOR ────────────────────────────────────────────────────────────────────
def report_advisor_node(state: WorkflowState) -> dict:
    profile = state["profile"]
    result = state["portfolio_result"]
    goal = result["goal_probability"]
    expense_text = "Harcama kaydı yok."
    if state.get("expense_result"):
        analysis = state["expense_result"]["analysis"]
        expense_text = (
            f"{analysis['month']} toplam harcaması {analysis['total_spent']:,.0f} TL, "
            f"aylık tasarruf potansiyeli {analysis['monthly_savings_potential']:,.0f} TL"
        )

    prompt = f"""
Sen FinansIQ'nun baş finansal danışmanısın. {_style(profile)} yaz.

Kullanıcı Özeti:
- Risk Profili: {profile.get('risk_profile')}
- Hedef: {profile.get('financial_goal')} - {profile.get('goal_amount', 0):,.0f} TL
- Süre: {profile.get('goal_years')} yıl
- Hedefe ulaşma olasılığı: %{goal['probability']}
- Beklenen birikimi hedefe eşitleyen ek aylık tasarruf: {goal['monthly_extra_needed']:,.0f} TL (bu durumda olasılık yaklaşık %50 olur)
- Harcamalar: {expense_text}

Portföy: {', '.join(f'{k}: %{v*100:.0f}' for k, v in result['portfolio'].items())}

Bu kullanıcıya özel 4-5 maddelik kişisel finansal tavsiye listesi oluştur.
Her maddeyi numaralı liste formatında, aralarında boş satır bırakarak yaz.
Format:
1. **Başlık**: Açıklama cümlesi.

2. **Başlık**: Açıklama cümlesi.

Her madde somut ve uygulanabilir olsun.
Yalnızca yukarıdaki sayıları kullan; yeni olasılık, getiri veya tutar uydurma.
Portföy dağılımı kullanıcının risk profiline göre optimize edildi; dağılımı değiştirmeyi önerme.
Türkçe yaz.
"""
    advice = safe_generate(prompt=prompt, fallback="Kişisel tavsiyeler şu an üretilemiyor.")
    return {"advice": advice, "trace": ["Rapor Danışmanı"]}


# ── GRAFİK ───────────────────────────────────────────────────────────────────
FIRST_AGENT = {
    "profile": "profile_agent",
    "watch": "market_watcher",
    "portfolio": "portfolio_agent",
    "scenario": "portfolio_agent",   # senaryo, portföy sonucunun üzerine kurulur
    "report": "portfolio_agent",
    "expense": "expense_agent",
    "general": "knowledge_base",
}

def _after_supervisor(state: WorkflowState) -> str:
    return FIRST_AGENT[state["route"]]

def _after_portfolio(state: WorkflowState) -> str:
    if state["route"] == "scenario":
        return "scenario_agent"
    if state["route"] == "report":
        return "expense_agent"
    return "knowledge_base" if state["task"] == "chat" else END

def _after_scenario(state: WorkflowState) -> str:
    return "knowledge_base" if state["task"] == "chat" else END

def _after_expense(state: WorkflowState) -> str:
    if state["task"] == "report":
        return "report_advisor"
    return "knowledge_base" if state["task"] == "chat" else END

def _after_knowledge(state: WorkflowState) -> str:
    return "risk_educator" if state["is_risky"] else "advisor"

def build_graph():
    graph = StateGraph(WorkflowState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("profile_agent", profile_node)
    graph.add_node("market_watcher", market_watcher_node)
    graph.add_node("portfolio_agent", portfolio_node)
    graph.add_node("scenario_agent", scenario_node)
    graph.add_node("expense_agent", expense_node)
    graph.add_node("knowledge_base", knowledge_node)
    graph.add_node("risk_educator", risk_educator_node)
    graph.add_node("advisor", advisor_node)
    graph.add_node("report_advisor", report_advisor_node)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", _after_supervisor, sorted(set(FIRST_AGENT.values())))
    graph.add_conditional_edges(
        "portfolio_agent", _after_portfolio, ["scenario_agent", "expense_agent", "knowledge_base", END]
    )
    graph.add_conditional_edges("scenario_agent", _after_scenario, ["knowledge_base", END])
    graph.add_conditional_edges("expense_agent", _after_expense, ["report_advisor", "knowledge_base", END])
    graph.add_conditional_edges("knowledge_base", _after_knowledge, ["risk_educator", "advisor"])
    for node in ("profile_agent", "market_watcher", "risk_educator", "advisor", "report_advisor"):
        graph.add_edge(node, END)
    return graph.compile()

workflow = build_graph()

def run_workflow(task: str, **inputs) -> WorkflowState:
    """Grafiği çalıştırır ve son durumu döndürür. Örnek: run_workflow("portfolio", profile=profil)"""
    return workflow.invoke({"task": task, "trace": [], **inputs})
