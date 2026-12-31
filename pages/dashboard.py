import streamlit as st
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime

import plotly.graph_objects as go
import pytz
from database.db import get_profile, get_alarms, mark_alarms_read
from agents.orchestrator import run_workflow
from utils.market_data import get_all_market_data, get_data_status_message

turkey_tz = pytz.timezone('Europe/Istanbul')

# "Simüle Et" düğmesinin açacağı senaryo; listede olmayan alarmlarda düğme gösterilmez
ALARM_SCENARIOS = {
    "usd_spike": "usd_increase",
    "usd_monthly_rise": "usd_increase",
    "gold_spike": "gold_increase",
    "bist_crash": "bist_crash",
}

def show_portfolio_method(result, risk_profile):
    """Dağılımın nasıl hesaplandığını varsayımlarıyla birlikte gösterir."""
    assumptions = result['assumptions']
    with st.expander("📐 Bu dağılım nasıl hesaplandı?"):
        st.markdown(
            f"Dağılım **Modern Portföy Teorisi** ile bulundu: {risk_profile} profilinin risk "
            f"sınırı içinde beklenen getirisi en yüksek portföy seçildi. "
            f"Portföyün beklenen yıllık getirisi **%{result['annual_return']*100:.1f}**, "
            f"yıllık oynaklığı **%{result['volatility']*100:.1f}**."
        )

        frontier = result['frontier']
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=[p['volatility'] * 100 for p in frontier],
            y=[p['annual_return'] * 100 for p in frontier],
            mode='lines', name='Etkin sınır', line=dict(color='#94A3B8', width=2),
            hovertemplate='Risk %%{x:.1f}<br>Getiri %%{y:.1f}<extra></extra>'
        ))
        fig.add_trace(go.Scatter(
            x=[result['volatility'] * 100], y=[result['annual_return'] * 100],
            mode='markers+text', name='Senin portföyün',
            marker=dict(color='#0D9488', size=12, line=dict(color='#FFFFFF', width=2)),
            text=['Senin portföyün'], textposition='bottom right', textfont=dict(color='#0F172A'),
            hovertemplate='Risk %%{x:.1f}<br>Getiri %%{y:.1f}<extra></extra>'
        ))
        fig.update_layout(
            xaxis_title="Yıllık oynaklık (%)", yaxis_title="Beklenen yıllık getiri (%)",
            height=300, showlegend=False,
            paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
            margin=dict(l=10, r=10, t=10, b=10),
            xaxis=dict(gridcolor='#E2E8F0', tickfont=dict(color='#64748B'), automargin=True),
            yaxis=dict(gridcolor='#E2E8F0', tickfont=dict(color='#64748B'), automargin=True)
        )
        st.plotly_chart(fig, use_container_width=True)
        st.caption("Gri çizgi: her risk düzeyinde ulaşılabilen en yüksek beklenen getiri.")

        st.table([
            {
                "Varlık": asset,
                "Ağırlık": f"%{weight*100:.0f}",
                "Beklenen getiri": f"%{assumptions['expected_returns'][asset]*100:.1f}",
                "Oynaklık": f"%{assumptions['volatility'][asset]*100:.1f}",
            }
            for asset, weight in result['portfolio'].items()
        ])
        st.caption(
            f"Altın, döviz ve BIST'in riski {assumptions['months']} aylık gerçek fiyatlardan "
            f"(son veri: {assumptions['as_of']}) hesaplandı. Mevduat ve tahvilin riski ile tüm "
            f"beklenen getiriler varsayımdır, garanti değildir. Aylık tasarrufun her yıl enflasyon "
            f"kadar arttığı kabul edilir."
        )


def show_dashboard():
    user = st.session_state.user
    user_id = user['id']
    _name = user.get('name', '')
    _surname = user.get('surname', '')

    profile = get_profile(user_id)
    if not profile:
        st.warning("⚠️ Henüz finansal profilin oluşturulmamış.")
        if st.button("👤 Profil Oluştur", type="primary"):
            st.session_state.page = 'profile_setup'
            st.rerun()
        return

    st.session_state.profile = profile

    # ── WELCOME HEADER ────────────────────────────────────────────────────────
    st.markdown(f"""
    <div class='fiq-header'>
        <svg width="48" height="48" viewBox="0 0 96 96"
             xmlns="http://www.w3.org/2000/svg" style="flex-shrink:0;">
            <circle cx="48" cy="48" r="46" fill="#0F1923"
                    stroke="#0D9488" stroke-width="2.5"/>
            <text x="48" y="68" text-anchor="middle" font-size="52"
                  font-weight="900" fill="#0D9488"
                  font-family="Arial Black, Arial, sans-serif">F</text>
        </svg>
        <div>
            <h2>Hoş Geldin, {_name} {_surname}</h2>
            <p>Sana son dönemin önemli alarmlarını aşağıda sıraladım.</p>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # ── MARKET WATCHER ────────────────────────────────────────────────────────
    run_workflow("watch", user_id=user_id, profile=profile)

    # ── ALARMS ───────────────────────────────────────────────────────────────
    unread = get_alarms(user_id, unread_only=True)
    all_alarms = get_alarms(user_id, unread_only=False)
    display_alarms = (unread if unread else all_alarms)[:3]

    st.markdown("### 🔔 Piyasa Alarmları")
    if display_alarms:
        for alarm in display_alarms:
            msg = alarm.get('message', '')
            if not msg:
                continue
            severity = "high" if '⚠️' in msg else ""
            # created_at UTC olarak kaydedilir
            created_at = datetime.fromisoformat(alarm['created_at']).replace(tzinfo=pytz.utc)
            alarm_date = created_at.astimezone(turkey_tz).strftime("%d.%m.%Y %H:%M")
            scenario = ALARM_SCENARIOS.get(alarm['alarm_type'])
            col_msg, col_btn = st.columns([6, 1])
            with col_msg:
                st.markdown(f"""
                <div class='alarm-card {severity}'>
                    {msg}
                    <div style='font-size:0.7rem;color:#64748B;margin-top:0.25rem;'>{alarm_date}</div>
                </div>
                """, unsafe_allow_html=True)
            with col_btn:
                if scenario and st.button("Simüle Et", key=f"sim_{alarm['id']}"):
                    st.session_state.selected_scenario = scenario
                    st.session_state.page = 'scenarios'
                    st.rerun()
        if unread:
            mark_alarms_read(user_id)
    else:
        st.markdown("""
        <div class='alarm-card'>
            📭 Son 7 günde piyasa alarmı yok.
        </div>
        """, unsafe_allow_html=True)
    st.divider()

    # ── LIVE MARKET DATA ──────────────────────────────────────────────────────
    with st.spinner("📡 Piyasa verileri güncelleniyor..."):
        market_data = get_all_market_data()
        st.session_state.market_data = market_data

    status_msg = get_data_status_message(market_data)
    if status_msg:
        st.warning(status_msg)

    st.markdown("### 📊 Canlı Piyasa")
    col1, col2, col3, col4, col5, col6, col7 = st.columns(7)

    metrics = [
        (col1, "💵 USD/TL",     market_data['usd_try'],        "₺"),
        (col2, "💶 EUR/TL",     market_data['eur_try'],        "₺"),
        (col3, "🥇 Altın",      market_data['gold_gram_try'],  "₺/gr"),
        (col4, "📈 BIST100",    market_data['bist100'],        ""),
        (col5, "🏦 TCMB Faiz",  market_data['tcmb_rate'],      "%"),
        (col6, "🔥 Enflasyon",  market_data['inflation_rate'], "%"),
        (col7, "🏛️ FED Faiz",   market_data['fed_rate'],       "%"),
    ]

    for col, label, item, unit in metrics:
        value = item['value']
        as_of = item.get('as_of', '')
        with col:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.72rem; color:#64748B;'>{label}</div>
                <div class='value' style='font-size:1.05rem; color:#0D9488;'>
                    {value:,.2f} {unit}
                </div>
                <div style='font-size:0.65rem; color:#94A3B8; min-height:1rem;'>{as_of}</div>
            </div>
            """, unsafe_allow_html=True)

    st.markdown(
        f"<p style='color:#94A3B8;font-size:0.75rem;margin-top:0.5rem;'>"
        f"Son güncelleme: {market_data['fetched_at']}</p>",
        unsafe_allow_html=True
    )
    st.divider()

    # ── PORTFOLIO ANALYSIS ────────────────────────────────────────────────────
    st.markdown("### 💼 Portföy Analizi")

    if st.session_state.portfolio_result is None:
        with st.spinner(""):
            steps_placeholder = st.empty()
            for step in [
                "📊 Piyasa verileri çekiliyor...",
                "💼 Portföy analiz ediliyor...",
                "🎯 Hedef analizi yapılıyor...",
                "📈 Projeksiyon hesaplanıyor...",
                "🤖 Gemini öneriler üretiyor...",
            ]:
                steps_placeholder.info(step)
                import time; time.sleep(0.3)

            portfolio_result = run_workflow(
                "portfolio", profile=profile, market_data=market_data
            )['portfolio_result']
            st.session_state.portfolio_result = portfolio_result
            steps_placeholder.success("✅ Analiz tamamlandı!")
            import time; time.sleep(0.5)
            steps_placeholder.empty()

    result = st.session_state.portfolio_result
    col1, col2 = st.columns([1, 1])

    with col1:
        portfolio = result['portfolio']
        labels = list(portfolio.keys())
        values = [v * 100 for v in portfolio.values()]
        colors = ['#0D9488', '#0EA5E9', '#7C3AED', '#F59E0B', '#EF4444']

        fig = go.Figure(data=[go.Pie(
            labels=labels,
            values=values,
            hole=0.42,
            marker=dict(colors=colors, line=dict(color='#FFFFFF', width=2)),
            textinfo='label+percent',
            textfont=dict(size=12),
        )])
        fig.update_layout(
            title=dict(text="Önerilen Portföy Dağılımı",
                       font=dict(color='#0F172A', size=14)),
            showlegend=True,
            legend=dict(font=dict(color='#0F172A', size=11)),
            height=500,
            margin=dict(l=10, r=10, t=50, b=10),
            paper_bgcolor='rgba(0,0,0,0)',
        )
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        goal_prob = result['goal_probability']
        goal_analysis = result['goal_analysis']
        prob = goal_prob['probability']
        prob_color = "#22C55E" if prob >= 70 else "#F59E0B" if prob >= 40 else "#EF4444"

        st.markdown(f"""
        <div class='metric-card' style='margin-bottom:1rem;'>
            <div style='font-size:0.85rem;color:#64748B;'>Hedefe Ulaşma Olasılığı</div>
            <div style='font-size:2.5rem;font-weight:800;color:{prob_color};'>%{prob}</div>
            <div style='font-size:0.8rem;color:#94A3B8;'>
                {profile.get('financial_goal')} • {profile.get('goal_years')} yıl
            </div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown(f"""
        <div class='metric-card' style='margin-bottom:1rem;'>
            <div style='font-size:0.85rem;color:#64748B;'>Bugünkü Hedef</div>
            <div style='font-size:1.2rem;font-weight:700;color:#0F172A;'>
                {goal_analysis['current_amount']:,.0f} ₺
            </div>
            <div style='font-size:0.75rem;color:#EF4444;'>
                → {goal_analysis['future_amount']:,.0f} ₺
                ({goal_analysis.get('years', profile.get('goal_years', 5))} yıl sonra,
                enflasyon dahil)
            </div>
        </div>
        """, unsafe_allow_html=True)

        if goal_prob['monthly_extra_needed'] > 0:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem;color:#64748B;'>Ek Aylık Tasarruf İhtiyacı</div>
                <div style='font-size:1.2rem;font-weight:700;color:#F59E0B;'>
                    {goal_prob['monthly_extra_needed']:,.0f} ₺
                </div>
            </div>
            """, unsafe_allow_html=True)
        else:
            st.markdown("""
            <div class='success-card'>
                ✅ Beklenen getiri gerçekleşirse mevcut planınla hedefe ulaşırsın.
            </div>
            """, unsafe_allow_html=True)

    show_portfolio_method(result, profile.get('risk_profile', 'Dengeli'))

    if result.get('gemini_explanation'):
        with st.expander("🤖 Gemini'nin Portföy Açıklaması"):
            st.markdown(result['gemini_explanation'])

    st.divider()

    # ── PROJECTION CHART ──────────────────────────────────────────────────────
    st.markdown(f"### 📈 {len(result['projection']['projection_by_year'])} Yıllık Birikim Projeksiyonu")

    projection = result['projection']
    goal_analysis = result['goal_analysis']

    years  = [p['year']  for p in projection['projection_by_year']]
    values = [p['value'] for p in projection['projection_by_year']]
    goal_line = [goal_analysis['future_amount']] * len(years)

    fig2 = go.Figure()
    likely_range = result['goal_probability']['range_by_year']
    fig2.add_trace(go.Scatter(
        x=years, y=[r['high'] for r in likely_range],
        mode='lines', line=dict(width=0),
        name='İyi senaryo', showlegend=False,
        hovertemplate='%{y:,.0f} ₺'
    ))
    fig2.add_trace(go.Scatter(
        x=years, y=[r['low'] for r in likely_range],
        mode='lines', line=dict(width=0),
        name='Olası aralık (senaryoların %80\'i)',
        fill='tonexty', fillcolor='rgba(13,148,136,0.15)',
        hovertemplate='%{y:,.0f} ₺'
    ))
    fig2.add_trace(go.Scatter(
        x=years, y=values,
        mode='lines+markers',
        name='Beklenen birikim',
        line=dict(color='#0D9488', width=2),
        marker=dict(size=8, color='#0D9488'),
        hovertemplate='%{y:,.0f} ₺'
    ))
    fig2.add_trace(go.Scatter(
        x=years, y=goal_line,
        mode='lines',
        name=f'Hedef ({profile.get("financial_goal")})',
        line=dict(color='#EF4444', width=2, dash='dash'),
        hovertemplate='%{y:,.0f} ₺'
    ))
    fig2.update_layout(
        xaxis_title="Yıl",
        yaxis_title="Değer (₺)",
        height=380,
        hovermode='x unified',
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        legend=dict(orientation='h', x=0, y=1.12, font=dict(color='#0F172A', size=12)),
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(gridcolor='#E2E8F0', tickformat='d', automargin=True,
                   dtick=1 if len(years) <= 10 else 5,
                   color='#64748B', tickfont=dict(color='#64748B')),
        yaxis=dict(gridcolor='#E2E8F0', color='#64748B', automargin=True,
                   tickfont=dict(color='#64748B'))
    )
    st.plotly_chart(fig2, use_container_width=True)

    if st.button("🔄 Analizi Yenile", use_container_width=True):
        st.session_state.portfolio_result = None
        st.rerun()
