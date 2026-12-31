import streamlit as st
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plotly.graph_objects as go
from database.db import get_profile
from agents.orchestrator import run_workflow
from agents.scenario_agent import SCENARIO_DEFINITIONS, describe_scenario

def show_scenarios():
    user_id = st.session_state.user['id']

    profile = get_profile(user_id)
    if not profile:
        st.warning("⚠️ Önce finansal profilini oluşturman gerekiyor.")
        if st.button("👤 Profile Git", type="primary"):
            st.session_state.page = 'profile_setup'
            st.rerun()
        return

    st.markdown("""
    <div class='main-header'>
        <h1>🔬 Senaryo Laboratuvarı</h1>
        <p>Farklı ekonomik senaryoları simüle et ve portföyüne etkisini gör</p>
    </div>
    """, unsafe_allow_html=True)

    # Portföy sonucu kontrolü
    if st.session_state.portfolio_result is None:
        with st.spinner("Portföy analizi yükleniyor..."):
            st.session_state.portfolio_result = run_workflow("portfolio", profile=profile)['portfolio_result']

    result = st.session_state.portfolio_result
    base_projection = result['projection']
    goal_analysis = result['goal_analysis']

    # --- MEVCUT DURUM ---
    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown(f"""
        <div class='metric-card'>
            <div style='font-size:0.85rem; color:#718096;'>Mevcut Birikim</div>
            <div class='value'>{profile.get('total_savings', 0):,.0f} ₺</div>
        </div>
        """, unsafe_allow_html=True)
    with col2:
        st.markdown(f"""
        <div class='metric-card'>
            <div style='font-size:0.85rem; color:#718096;'>Baz Durum Projeksiyon</div>
            <div class='value'>{base_projection['final_value']:,.0f} ₺</div>
        </div>
        """, unsafe_allow_html=True)
    with col3:
        prob = result['goal_probability']['probability']
        color = "#68D391" if prob >= 70 else "#F6AD55" if prob >= 40 else "#FC8181"
        st.markdown(f"""
        <div class='metric-card'>
            <div style='font-size:0.85rem; color:#718096;'>Mevcut Olasılık</div>
            <div class='value' style='color:{color};'>%{prob}</div>
        </div>
        """, unsafe_allow_html=True)

    st.divider()

    # --- SENARYO SEÇİMİ ---
    st.markdown("### 🎛️ Senaryo Seç ve Parametreyi Ayarla")

    scenario_cols = st.columns(len(SCENARIO_DEFINITIONS))
    selected_scenario = st.session_state.get('selected_scenario', 'usd_increase')

    for col, (key, scenario) in zip(scenario_cols, SCENARIO_DEFINITIONS.items()):
        with col:
            is_selected = selected_scenario == key
            if st.button(
                f"{scenario['icon']} {scenario['label']}",
                use_container_width=True,
                type="primary" if is_selected else "secondary",
                key=f"scen_{key}"
            ):
                st.session_state.selected_scenario = key
                st.rerun()

    st.markdown("---")

    scenario_def = SCENARIO_DEFINITIONS[selected_scenario]
    st.markdown(f"#### {scenario_def['icon']} {scenario_def['label']}: *{scenario_def['description']}*")

    usd_current = result['market_data'].get('usd_try', {}).get('value')
    if selected_scenario == "usd_increase" and usd_current:
        def rate_after(percent):
            return round(usd_current * (1 + percent / 100), 2)

        target_rate = st.number_input(
            "Hedef Dolar/TL kuru",
            min_value=rate_after(scenario_def['min']), max_value=rate_after(scenario_def['max']),
            value=float(round(rate_after(scenario_def['default']))), step=1.0, format="%.2f",
            # Kur değişince sınırlar da değiştiği için alan yeniden oluşturulur
            key=f"usd_target_{usd_current}"
        )
        scenario_value = (target_rate / usd_current - 1) * 100
        st.caption(f"Güncel kur {usd_current:.2f} TL; bu hedef %{scenario_value:.1f} artış demek.")
    else:
        scenario_value = st.slider(
            f"Değer ({scenario_def['unit']})",
            min_value=float(scenario_def['min']),
            max_value=float(scenario_def['max']),
            value=float(scenario_def['default']),
            step=float(scenario_def['min']),
            key=f"slider_{selected_scenario}"
        )
    if selected_scenario == "inflation_drop":
        st.caption(
            f"Güncel yıllık enflasyon %{goal_analysis['inflation_rate']*100:.1f}. Enflasyon düşünce hedefin "
            f"gelecekteki fiyatı da düşer; faizlerin ve beklenen getirilerin de aynı puanda düşeceği varsayılır."
        )

    if st.button("🚀 Senaryoyu Çalıştır", type="primary", use_container_width=True):
        with st.spinner(""):
            steps = [
                "📊 Senaryo hesaplanıyor...",
                "📈 Projeksiyon güncelleniyor...",
                "🤖 Gemini analiz yapıyor..."
            ]
            placeholder = st.empty()
            import time
            for step in steps:
                placeholder.info(step)
                time.sleep(0.4)

            scenario_result = run_workflow(
                "scenario",
                scenario_type=selected_scenario,
                scenario_value=scenario_value,
                portfolio_result=result,
                profile=profile
            )['scenario_result']
            st.session_state.scenario_result = scenario_result
            placeholder.empty()

    # --- SENARYO SONUÇLARI ---
    if 'scenario_result' in st.session_state and st.session_state.scenario_result:
        sr = st.session_state.scenario_result
        st.divider()
        st.markdown(f"### 📊 {describe_scenario(sr)}")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Baz Durum</div>
                <div class='value'>{sr['base_final_value']:,.0f} ₺</div>
            </div>
            """, unsafe_allow_html=True)
        with col2:
            change_color = "#68D391" if sr['change_amount'] >= 0 else "#FC8181"
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Bu Senaryoda</div>
                <div class='value' style='color:{change_color};'>{sr['new_final_value']:,.0f} ₺</div>
                <div style='font-size:0.8rem; color:{change_color};'>{sr['change_amount']:+,.0f} ₺ (%{sr['change_percent']:+.1f})</div>
            </div>
            """, unsafe_allow_html=True)
        with col3:
            new_prob = sr['new_probability']['probability']
            prob_color = "#68D391" if new_prob >= 70 else "#F6AD55" if new_prob >= 40 else "#FC8181"
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Yeni Olasılık</div>
                <div class='value' style='color:{prob_color};'>%{new_prob}</div>
            </div>
            """, unsafe_allow_html=True)

        goal_changed = sr['new_goal_amount'] != sr['base_goal_amount']
        if goal_changed:
            st.info(
                f"🎯 Hedefin gelecekteki fiyatı da değişiyor: {sr['base_goal_amount']:,.0f} ₺ yerine "
                f"**{sr['new_goal_amount']:,.0f} ₺**. Birikimin TL olarak azalması bu yüzden tek başına kötü haber değil; "
                f"olasılığa bak."
            )

        # Karşılaştırmalı grafik
        st.markdown("#### 📈 Baz Durum vs Senaryo Karşılaştırması")

        base_years = [p['year'] for p in base_projection['projection_by_year']]
        base_values = [p['value'] for p in base_projection['projection_by_year']]
        scen_years = [p['year'] for p in sr['projection_by_year']]
        scen_values = [p['value'] for p in sr['projection_by_year']]
        goal_line = [goal_analysis['future_amount']] * len(base_years)

        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=base_years, y=base_values,
            mode='lines+markers',
            name='Baz Durum',
            line=dict(color='#94A3B8', width=2, dash='dot'),
            marker=dict(size=6, color='#94A3B8')
        ))
        fig.add_trace(go.Scatter(
            x=scen_years, y=scen_values,
            mode='lines+markers',
            name=f'Senaryo: {sr["scenario_label"]}',
            line=dict(color='#0D9488', width=3),
            marker=dict(size=8, color='#0D9488')
        ))
        fig.add_trace(go.Scatter(
            x=base_years, y=goal_line,
            mode='lines',
            name='Hedef',
            line=dict(color='#EF4444', width=2, dash='dash')
        ))
        if goal_changed:
            fig.add_trace(go.Scatter(
                x=base_years, y=[sr['new_goal_amount']] * len(base_years),
                mode='lines',
                name='Senaryodaki hedef',
                line=dict(color='#7C3AED', width=2, dash='dash')
            ))
        fig.update_layout(
            height=380,
            paper_bgcolor='rgba(0,0,0,0)',
            plot_bgcolor='rgba(0,0,0,0)',
            legend=dict(orientation='h', x=0, y=1.02, yanchor='bottom', font=dict(color='#0F172A', size=12)),
            xaxis=dict(gridcolor='#E2E8F0', title="Yıl",
                       tickformat='d', dtick=1, tickfont=dict(color='#64748B'), automargin=True),
            yaxis=dict(gridcolor='#E2E8F0', title="Değer (₺)",
                       tickfont=dict(color='#64748B'), automargin=True),
            margin=dict(l=10, r=10, t=20, b=10)
        )
        st.plotly_chart(fig, use_container_width=True)

        # Gemini yorumu
        st.markdown("#### 🤖 Gemini'nin Senaryo Yorumu")
        if sr.get('gemini_comment'):
            st.markdown(sr['gemini_comment'])
        else:
            st.info("⏳ Gemini yorumu yüklenemedi. Tekrar deneyin.")