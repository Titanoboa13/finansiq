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
├── tests/           # Birim testleri
├── data/            # Yerel veri depolama
└── app.py           # Ana uygulama

## 👤 Geliştirici

**Ergin Şen** — Data Scientist  
[LinkedIn](https://linkedin.com/in/ergin-sen) | [GitHub](https://github.com/Titanoboa13)

---
*BTK Akademi Hackathon 2026 — Finans / E-Ticaret Teması*


