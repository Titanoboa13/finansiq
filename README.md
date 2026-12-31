# 💎 FinansIQ — Türkiye'nin Tarafsız Finansal Danışmanı

[![Testler](https://github.com/Titanoboa13/finansiq/actions/workflows/tests.yml/badge.svg)](https://github.com/Titanoboa13/finansiq/actions/workflows/tests.yml)

> BTK Akademi & Google & Girişimcilik Vakfı — Hackathon 2026

🌐 Canlı Demo: https://finansiq.streamlit.app

## 🎯 Proje Hakkında

FinansIQ, Türkiye'deki bireylerin enflasyon, kur krizi ve yüksek faiz ortamında doğru finansal kararlar almasına yardımcı olan yapay zeka destekli kişisel finansal danışman platformudur.

Hiçbir bankadan komisyon almaz. Yalnızca kullanıcının çıkarı için çalışır.

## 🚀 Özellikler

- **Kişisel Profil ve Risk Analizi** — Risk toleransı, yaş, gelir, birikim, vade ve finansal okuryazarlığa göre kişiye özel risk profili
- **Piyasa Verileri** — Döviz, altın, BIST100 ve FED faizi canlı; TCMB faizi ve enflasyon son açıklanan resmi değerlerle, tarihiyle birlikte
- **Enflasyon Düzeltmeli Hedef** — Gerçekçi hedef hesaplama (bugünkü değil, gelecekteki fiyat)
- **Portföy Önerisi** — Modern Portfolio Theory ile risk profiline göre optimize edilen yatırım dağılımı
- **Hedefe Ulaşma Olasılığı** — 10.000 senaryolu Monte Carlo simülasyonu
- **Senaryo Laboratuvarı** — "Dolar 60 TL olursa?" gibi senaryoları simüle et; hedef kuru kendin gir
- **Harcama Analizi** — Banka ekstresi (CSV) veya manuel giriş, otomatik kategori, gelir/gider ayrımı ve aylık harcama geçmişi
- **Alarm Sistemi** — Ana sayfa açıldığında dolar, altın ve BIST'teki sert hareketleri ve faiz değişikliklerini kontrol edip uyarır (FED faizi canlı; TCMB faizi referans değer güncellenince)
- **Finansal Asistan** — Soruyu ilgili uzman agent'a yönlendiren, RAG destekli Gemini sohbeti
- **PDF Rapor** — Grafik ve analizleri içeren profesyonel rapor

## 🤖 Teknik Mimari

- **LLM:** Google Gemini 3.5 Flash-Lite
- **Agent Framework:** LangGraph (5 Agent)
- **Optimizasyon:** SciPy (SLSQP), NumPy
- **RAG:** LangChain + ChromaDB
- **Arayüz:** Streamlit
- **Veri:** yfinance, New York Fed API; TCMB faizi ve TÜİK enflasyonu sabit referans değer
- **PDF:** ReportLab + Plotly + Kaleido
- **Veritabanı:** SQLite

### Agent akışı

Bütün sayfalar aynı LangGraph grafiğini çalıştırır. Sohbette hangi uzmanın gerektiğine Gemini karar verir.

```mermaid
graph LR
    S[Supervisor] --> PR[Profil Agent]
    S --> M[Piyasa Agent]
    S --> P[Portföy Agent]
    S --> H[Harcama Agent]
    S --> B[Bilgi Tabanı - RAG]
    P --> SC[Senaryo Agent]
    P -- rapor --> H
    P -- sohbet --> B
    SC -- sohbet --> B
    H -- sohbet --> B
    H -- rapor --> R[Rapor Danışmanı]
    B --> D[Danışman]
    B -- riskli soru --> K[Risk Koçu]
```

### Risk profili nasıl belirleniyor?

Risk profili, kullanıcının **almak istediği** risk (tolerans soruları) ile **alabileceği** riskin (vade, yaş, tasarruf oranı, birikimin kaç aylık gideri karşıladığı) düşüğüdür. Hedefe 2 yıl veya daha az kaldıysa profil her zaman Muhafazakâr olur.

### Portföy nasıl hesaplanıyor?

1. **Risk:** Altın, döviz ve BIST'in oynaklığı ve korelasyonu 10 yıllık gerçek fiyatlardan hesaplanır.
2. **Beklenen getiri:** Geçmiş ortalamalar geleceği iyi tahmin etmediği için kullanılmaz. Risksiz getirinin üzerine, varlığın riskiyle orantılı bir prim eklenir (Black-Litterman denge yaklaşımı).
3. **Optimizasyon:** Risk profilinin oynaklık sınırı (%6, %11, %17) içinde beklenen getirisi en yüksek dağılım bulunur. Her varlığın ağırlığı %5-50 arasındadır.
4. **Hedef olasılığı:** 10.000 olası birikim yolu simüle edilir.

**Varsayımlar:** Mevduat ve tahvilin oynaklığı ile korelasyonları, risk primi ve vergi oranları varsayımdır. Enflasyon ve faiz vade boyunca sabit, aylık tasarrufun ise her yıl enflasyon kadar arttığı kabul edilir. Enflasyon düşüşü senaryosunda faizlerin ve beklenen getirilerin enflasyonla aynı puanda düştüğü varsayılır. Sonuçlar yatırım tavsiyesi değildir.

## 📏 Ne kadar iyi çalışıyor?

### Yapay zeka

| Ölçüm | Sonuç |
|---|---|
| Soru doğru uzmana gitti (yeni 20 soru) | **19/20** (istem iyileştirilmeden önce 18/20) |
| Soru doğru uzmana gitti (geliştirmede kullanılan 50 soru) | 50/50 (önce 47/50) |
| Gemini yerine anahtar kelime yedeği | 10/20 ve 23/50 |
| RAG doğru bilgiyi ilk parçada buldu | 25/25 |

Senaryo sorularında türün ve sayının da doğru çıkarılması gerekir ("Dolar 60 olursa" → yaklaşık %16 artış). Yeni 20 soru, istem değiştirilmeden önce yazıldı ve geliştirmede kullanılmadı. Aradaki bir soruluk fark küçüktür; kesin bir iyileşme kanıtı sayılmaz.

Soruları geliştirici hazırladı; gerçek kullanıcı sorularıyla ölçülmedi. Bilgi tabanı 15 parçadan oluştuğu için RAG araması kolay bir testtir. Üretilen cevapların doğruluğu ayrıca ölçülmedi.

### Portföy (backtest)

Her ay sonunda yalnızca o güne kadar bilinen verilerle portföy kuruldu ve sonraki ayın gerçek getirisi ölçüldü (Şubat 2010 - Kasım 2026, 202 ay).

| Strateji | Yıllık getiri | Reel getiri | Oynaklık | En büyük düşüş | Sharpe |
|---|---|---|---|---|---|
| FinansIQ Muhafazakâr | %20,3 | -%0,8 | %8,4 | -%6,5 | 0,80 |
| **FinansIQ Dengeli** | **%24,4** | **%2,5** | **%12,9** | **-%13,9** | **0,81** |
| FinansIQ Agresif | %25,6 | %3,5 | %15,8 | -%20,6 | 0,75 |
| Eşit dağılım | %23,0 | %1,4 | %11,1 | -%10,3 | 0,83 |
| Yalnızca altın | %32,5 | %9,2 | %22,3 | -%27,3 | 0,83 |
| Yalnızca dolar/euro | %22,5 | %1,0 | %17,0 | -%24,1 | 0,55 |
| Yalnızca BIST | %19,5 | -%1,6 | %26,6 | -%28,1 | 0,34 |
| Yalnızca mevduat | %12,9 | -%6,9 | %2,8 | %0,0 | - |

![Enflasyondan arındırılmış birikim](evaluation/backtest.png)

- Dengeli portföy mevduatı açık farkla geçti: yılda +9,6 puan (%95 güven aralığı +4,4 ile +17,5).
- Eşit dağılıma karşı üstünlüğü **kanıtlanmadı**: +1,1 puan, ama güven aralığı sıfırı içeriyor (-0,7 ile +2,2) ve Sharpe oranı biraz daha düşük.
- Yalnızca altın tutmak daha çok kazandırdı, ama en büyük düşüşü iki kat büyüktü.
- Oynaklık, tahvil olmadığı için Muhafazakâr ve Dengeli profillerin sınırını (%6 ve %11) aştı.

**Sınırlar:** Tahvilin ücretsiz fiyat geçmişi olmadığı için backtest'te tahvil yok; uygulama ise portföyün önemli bir kısmını tahvile ayırabiliyor. Mevduat getirisi politika faizinden hesaplandı, gerçek mevduat faizleri bazı dönemlerde farklıydı. BIST getirisi temettüleri içermiyor. İşlem maliyeti %0,2 ve stopaj %17,5 varsayıldı. Geçmiş sonuçlar geleceği garanti etmez.

Politika faizi ve TÜFE verisi: [BIS](https://data.bis.org). Fiyatlar: Yahoo Finance.

```bash
python evaluation/backtest.py       # internet gerekir
python evaluation/evaluate_ai.py    # Gemini API anahtarı gerekir
```

## 🏗️ Kurulum

```bash
# Repoyu klonla
git clone https://github.com/Titanoboa13/finansiq.git
cd finansiq

# Sanal ortam oluştur
python -m venv venv
venv\Scripts\activate

# Kütüphaneleri yükle
pip install -r requirements.txt

# API anahtarını ayarla
# .streamlit/secrets.toml dosyasına ekle:
# GEMINI_API_KEY = "your_api_key"

# Uygulamayı başlat
streamlit run app.py

# Testleri çalıştır (internet ve API anahtarı gerekmez)
python -m unittest discover tests
```

## 📁 Proje Yapısı

finansiq/
├── agents/          # LangGraph agent'ları
├── pages/           # Streamlit sayfa bileşenleri
├── utils/           # Yardımcı modüller
├── database/        # SQLite veritabanı katmanı
├── evaluation/      # Yapay zeka değerlendirmesi ve backtest
├── tests/           # Birim testleri
├── data/            # Yerel veri depolama
└── app.py           # Ana uygulama

## 👤 Geliştirici

**Ergin Şen** — Data Scientist  
[LinkedIn](https://linkedin.com/in/ergin-sen) | [GitHub](https://github.com/Titanoboa13)

---
*BTK Akademi Hackathon 2026 — Finans / E-Ticaret Teması*


