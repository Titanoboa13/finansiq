import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.gemini_client import safe_generate

LITERACY_QUESTIONS = [
    {
        "id": 1,
        "question": "Merkez Bankası faiz oranlarını artırdığında hisse senetleri genellikle ne yönde hareket eder?",
        "options": ["A) Yükselir", "B) Düşer", "C) Değişmez", "D) Tahmin edilemez"],
        "correct": "B",
        "explanation": "Faiz artışı şirketlerin borçlanma maliyetini artırır ve yatırımcıları tahvil gibi sabit getirili araçlara yönlendirir. Bu nedenle hisse senetleri genellikle düşer."
    },
    {
        "id": 2,
        "question": "Enflasyon birikimini nasıl etkiler?",
        "options": ["A) Artırır", "B) Değiştirmez", "C) Reel değerini düşürür", "D) İkiye katlar"],
        "correct": "C",
        "explanation": "Enflasyon paranın satın alma gücünü azaltır. Birikiminizdeki nominal miktar aynı kalsa bile reel değeri düşer."
    },
    {
        "id": 3,
        "question": "Portföy çeşitlendirmesinin temel amacı nedir?",
        "options": ["A) Getiriyi maksimize etmek", "B) Riski azaltmak", "C) Vergi ödemekten kaçınmak", "D) Daha fazla hisse almak"],
        "correct": "B",
        "explanation": "Farklı varlık sınıflarına yatırım yaparak tek bir varlıktaki kayıpların tüm portföyü etkilemesi önlenir."
    },
    {
        "id": 4,
        "question": "Dolar/TL kuru yükseldiğinde ithalat maliyetleri ne olur?",
        "options": ["A) Düşer", "B) Değişmez", "C) Artar", "D) Yarıya iner"],
        "correct": "C",
        "explanation": "TL'nin değer kaybetmesi, dövizle yapılan ithalatı pahalılaştırır ve enflasyona katkıda bulunur."
    },
    {
        "id": 5,
        "question": "Tahvil ile hisse senedi arasındaki temel fark nedir?",
        "options": [
            "A) Tahvil daha yüksek getiri sağlar",
            "B) Tahvil sabit getiri sunar, hisse senedi değişken",
            "C) İkisi aynı şeydir",
            "D) Hisse senedi daha güvenlidir"
        ],
        "correct": "B",
        "explanation": "Tahvil belirli bir faiz oranıyla borç senedidir. Hisse senedi ise şirkete ortak olmaktır ve getirisi değişkendir."
    },
    {
        "id": 6,
        "question": "FED (ABD Merkez Bankası) faiz artırdığında Türkiye'ye etkisi ne olur?",
        "options": [
            "A) TL değer kazanır",
            "B) Dolar güçlenir, TL değer kaybedebilir",
            "C) Türkiye etkilenmez",
            "D) Altın fiyatı düşer"
        ],
        "correct": "B",
        "explanation": "FED faiz artışı doları güçlendirir. Güçlü dolar gelişen piyasalardan sermaye çıkışına ve TL'nin değer kaybetmesine yol açabilir."
    },
    {
        "id": 7,
        "question": "Altın neden güvenli liman olarak görülür?",
        "options": [
            "A) Her zaman değer kazanır",
            "B) Devlet güvencesi vardır",
            "C) Küresel belirsizlik dönemlerinde değerini korur",
            "D) Faiz geliri sağlar"
        ],
        "correct": "C",
        "explanation": "Altın, hiçbir ülkenin para birimine bağlı olmadığı için kriz dönemlerinde yatırımcıların sığındığı güvenli bir değer deposudur."
    },
    {
        "id": 8,
        "question": "Bileşik faiz nedir?",
        "options": [
            "A) İki bankadan aynı anda faiz almak",
            "B) Faizin üzerine tekrar faiz işlemesi",
            "C) Sabit oranlı faiz",
            "D) Devlet tarafından belirlenen faiz"
        ],
        "correct": "B",
        "explanation": "Bileşik faizde kazanılan faiz ana paraya eklenir ve bir sonraki dönem daha büyük tutar üzerinden faiz hesaplanır. Uzun vadede güçlü servet artışı sağlar."
    },
    {
        "id": 9,
        "question": "Acil durum fonu ne kadar olmalıdır?",
        "options": [
            "A) 1 aylık gider",
            "B) 3-6 aylık gider",
            "C) 1 yıllık gider",
            "D) 10 yıllık gider"
        ],
        "correct": "B",
        "explanation": "Finansal uzmanlar beklenmedik durumlar için 3-6 aylık gideri karşılayacak likit bir acil durum fonu bulundurmayı önerir."
    },
    {
        "id": 10,
        "question": "DCA (Düzenli Maliyet Ortalaması) stratejisi nedir?",
        "options": [
            "A) Tüm parayı tek seferde yatırmak",
            "B) Her ay sabit miktarda yatırım yapmak",
            "C) Sadece düşüşte almak",
            "D) Sadece yüksekte satmak"
        ],
        "correct": "B",
        "explanation": "DCA stratejisinde her ay sabit miktar yatırılır. Bu yöntem piyasa zamanlaması riskini azaltır ve uzun vadede maliyet ortalamasını dengeler."
    }
]

TOLERANCE_QUESTIONS = [
    {
        "id": 1,
        "question": "Yatırımın bir ayda %20 değer kaybetti. Ne yaparsın?",
        "options": [
            "A) Daha fazla kaybetmemek için hepsini satarım",
            "B) Bir kısmını satarım",
            "C) Beklerim, planımı değiştirmem",
            "D) Fiyat düştüğü için biraz daha alırım"
        ]
    },
    {
        "id": 2,
        "question": "100.000 TL'yi bir yıllığına yatıracaksın. Hangisini seçersin?",
        "options": [
            "A) Kaybetme ihtimali yok, en fazla 30.000 TL kazanç",
            "B) En kötü 5.000 TL kayıp, en iyi 45.000 TL kazanç",
            "C) En kötü 15.000 TL kayıp, en iyi 65.000 TL kazanç",
            "D) En kötü 30.000 TL kayıp, en iyi 100.000 TL kazanç"
        ]
    },
    {
        "id": 3,
        "question": "Yatırımının değeri bir yıl boyunca aldığın fiyatın altında kalsa ne hissedersin?",
        "options": [
            "A) Çok rahatsız olurum, uykum kaçar",
            "B) Endişelenirim, sık sık kontrol ederim",
            "C) Hoşuma gitmez ama katlanabilirim",
            "D) Uzun vadede normal karşılarım"
        ]
    }
]

RISK_LEVELS = ["Muhafazakâr", "Dengeli", "Agresif"]

def _points(value: float, limits: tuple) -> int:
    """Değerin geçtiği sınır sayısı (0-3)."""
    return sum(value >= limit for limit in limits)

def _risk_level(points: list) -> int:
    """0-3 arası puanların ortalamasını risk seviyesine çevirir (0: düşük, 2: yüksek)."""
    average = sum(points) / len(points)
    return 0 if average < 1 else 1 if average < 2.5 else 2

def calculate_risk_profile(tolerance_answers: dict, literacy_score: int, profile_data: dict, age: int = None) -> dict:
    """Risk profili, almak istenen risk (tolerans) ile alınabilecek riskin (kapasite) düşüğüdür.

    Tolerans cevaplardan; kapasite vade, yaş, tasarruf oranı ve birikimin kaç aylık gideri
    karşıladığından hesaplanır.
    """
    tolerance = _risk_level(["ABCD".index(tolerance_answers[str(q["id"])]) for q in TOLERANCE_QUESTIONS])

    income = profile_data.get('monthly_income') or 0
    expenses = profile_data.get('monthly_expenses') or 0
    savings = profile_data.get('total_savings') or 0
    years = profile_data.get('goal_years') or 0
    saving_rate = (income - expenses) / income if income > 0 else 0
    cushion_months = savings / expenses if expenses > 0 else (12 if savings > 0 else 0)

    capacity_points = [
        _points(years, (3, 5, 10)),
        _points(saving_rate, (0.05, 0.20, 0.35)),
        _points(cushion_months, (3, 6, 12)),
    ]
    if age:
        capacity_points.append(3 - _points(age, (35, 50, 60)))
    capacity = _risk_level(capacity_points)

    level = min(tolerance, capacity)
    if tolerance < capacity:
        reasons = ["Mali durumun daha fazla riske izin veriyor; ama cevapların daha az risk istediğini gösteriyor."]
    elif capacity < tolerance:
        reasons = ["Daha fazla riske açıksın; ama vade, yaş ve mali durumun birlikte daha az risk öneriyor."]
    else:
        reasons = ["Almak istediğin risk ile mali durumunun izin verdiği risk aynı seviyede."]

    if years <= 2 and level > 0:
        level = 0
        reasons.append("Hedefine 2 yıl veya daha az kaldığı için kayıpları telafi edecek zaman yok.")
    if literacy_score <= 3 and level > 1:
        level = 1
        reasons.append("Okuryazarlık skorun düşük olduğu için yüksek riskli profil önerilmedi.")

    return {
        "risk_profile": RISK_LEVELS[level],
        "tolerance": RISK_LEVELS[tolerance],
        "capacity": RISK_LEVELS[capacity],
        "reasons": reasons,
    }

def calculate_literacy_score(answers: dict) -> dict:
    correct_count = 0
    results = []

    for q in LITERACY_QUESTIONS:
        qid = str(q['id'])
        user_answer = answers.get(qid, "").upper()
        is_correct = user_answer == q['correct']
        if is_correct:
            correct_count += 1
        results.append({
            "question_id": q['id'],
            "question": q['question'],
            "user_answer": user_answer,
            "correct_answer": q['correct'],
            "is_correct": is_correct,
            "explanation": q['explanation']
        })

    score = correct_count
    if score <= 3:
        communication_level = "basit"
        level_desc = "Başlangıç"
    elif score <= 6:
        communication_level = "orta"
        level_desc = "Orta"
    else:
        communication_level = "teknik"
        level_desc = "İleri"

    return {
        "score": score,
        "total": len(LITERACY_QUESTIONS),
        "correct_count": correct_count,
        "communication_level": communication_level,
        "level_description": level_desc,
        "results": results
    }

def get_profile_summary_prompt(profile_data: dict, communication_level: str) -> str:
    if communication_level == "basit":
        style = "çok sade ve anlaşılır bir dille, teknik terimler kullanmadan"
    elif communication_level == "orta":
        style = "açık ve anlaşılır bir dille, temel finansal terimleri kullanarak"
    else:
        style = "teknik ve detaylı bir dille, finansal terminolojiyi kullanarak"

    return f"""
Sen FinansIQ'nun finansal danışmanısın. Kullanıcının profilini {style} değerlendir.

Kullanıcı Profili:
- Risk Profili: {profile_data.get('risk_profile')} ({' '.join(profile_data.get('risk_reasons', []))})
- Finansal Okuryazarlık: {profile_data.get('literacy_score')}/10
- Aylık Gelir: {profile_data.get('monthly_income', 0):,.0f} TL
- Aylık Gider: {profile_data.get('monthly_expenses', 0):,.0f} TL
- Toplam Birikim: {profile_data.get('total_savings', 0):,.0f} TL
- Finansal Hedef: {profile_data.get('financial_goal')}
- Hedef Süresi: {profile_data.get('goal_years')} yıl

3-4 cümleyle profilin güçlü yönlerini ve dikkat edilmesi gereken noktaları belirt.
Türkçe yaz.
"""

def run_profile_agent(profile_data: dict) -> str:
    communication_level = profile_data.get('communication_level', 'orta')
    prompt = get_profile_summary_prompt(profile_data, communication_level)
    return safe_generate(
        prompt=prompt,
        fallback="Profil analizi şu an yapılamıyor. Lütfen tekrar deneyin."
    )