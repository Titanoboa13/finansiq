import streamlit as st
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import plotly.graph_objects as go
from database.db import add_expenses, delete_expenses, get_expenses, get_profile
from agents.expense_agent import parse_csv_expenses, EXPENSE_CATEGORIES
from agents.orchestrator import run_workflow
from utils.expense_import import expenses_by_month, month_label, today

COLUMN_LABELS = {'date': 'Tarih', 'description': 'Açıklama', 'category': 'Kategori', 'amount': 'Tutar (₺)'}

def expense_table(expenses):
    """Kayıtları Türkçe başlıklı tabloya çevirir."""
    columns = [c for c in COLUMN_LABELS if c in expenses[0]]
    return pd.DataFrame(expenses)[columns].rename(columns=COLUMN_LABELS)

def analyze_month(expenses, profile):
    """Aynı veri için Gemini'yi her tıklamada yeniden çağırmaz."""
    key = (tuple(e['id'] for e in expenses), profile.get('updated_at'), profile.get('monthly_income'))
    cached = st.session_state.get('expense_analysis')
    if not cached or cached['key'] != key:
        result = run_workflow("expense", expenses=expenses, profile=profile)['expense_result']
        cached = {'key': key, 'result': result}
        st.session_state.expense_analysis = cached
    return cached['result']

def show_history(months):
    """Ayların toplam harcamasını karşılaştırır."""
    recent = list(reversed(list(months.items())[:12]))
    totals = [sum(e['amount'] for e in items) for _, items in recent]
    fig = go.Figure(data=[go.Bar(
        x=[month_label(month) for month, _ in recent], y=totals,
        marker_color='#0D9488', width=0.5,
        text=[f'{t:,.0f} ₺' for t in totals], textposition='outside',
        textfont=dict(color='#0F172A'), hovertemplate='%{x}: %{y:,.0f} ₺<extra></extra>'
    )])
    fig.update_layout(
        height=280, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=10, r=10, t=20, b=10),
        xaxis=dict(type='category', tickfont=dict(color='#64748B'), automargin=True),
        yaxis=dict(gridcolor='#E2E8F0', tickfont=dict(color='#64748B'), automargin=True,
                   range=[0, max(totals) * 1.15])
    )
    st.markdown("### 📅 Aylara Göre Harcama")
    st.plotly_chart(fig, use_container_width=True)

def show_records(user_id, month, expenses):
    with st.expander(f"🧾 {month_label(month)} kayıtları ({len(expenses)})"):
        st.dataframe(expense_table(expenses), use_container_width=True, hide_index=True)
        labels = {e['id']: f"{e['description']} - {e['amount']:,.2f} ₺ ({e['date'] or 'tarihsiz'})" for e in expenses}
        selected = st.multiselect(
            "Silinecek kayıtlar", list(labels), format_func=labels.get, key=f"delete_{month}"
        )
        if st.button("🗑️ Seçilenleri Sil", disabled=not selected, key=f"delete_btn_{month}"):
            delete_expenses(user_id, selected)
            st.rerun()

def show_expenses():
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
        <h1>💳 Harcama Analizi</h1>
        <p>Harcamalarını analiz et, tasarruf potansiyelini keşfet</p>
    </div>
    """, unsafe_allow_html=True)

    if 'expense_message' in st.session_state:
        st.success(st.session_state.pop('expense_message'))

    tab1, tab2, tab3 = st.tabs(["📤 Veri Gir", "📊 Analiz", "💡 Öneriler"])

    with tab1:
        st.markdown("### Harcama Verisi Gir")

        input_method = st.radio(
            "Veri Giriş Yöntemi",
            ["📁 CSV Yükle", "✏️ Manuel Giriş"],
            horizontal=True
        )

        if input_method == "📁 CSV Yükle":
            st.info(
                "CSV dosyanda **Açıklama** ve **Tutar** (veya **Borç** / **Alacak**) sütunları olmalı; **Tarih** önerilir. "
                "Virgül veya noktalı virgülle ayrılmış dosyalar ve `1.234,56` biçimi desteklenir. "
                "Gelirler harcamaya eklenmez, aynı ekstreyi yeniden yüklersen kayıtlar çiftlenmez."
            )

            uploaded_file = st.file_uploader(
                "Banka ekstrenizi yükleyin",
                type=['csv'],
                help="Banka hesap hareketlerinizi CSV olarak dışa aktarın"
            )

            if uploaded_file:
                with st.spinner("CSV analiz ediliyor..."):
                    statement = parse_csv_expenses(uploaded_file)
                expenses = statement['expenses']

                if expenses:
                    st.success(f"✅ {len(expenses)} harcama kaydı okundu.")
                    st.dataframe(expense_table(expenses).head(20), use_container_width=True, hide_index=True)

                    if statement['income']:
                        with st.expander(f"💰 {len(statement['income'])} satır gelir veya iade sayıldı, eklenmeyecek"):
                            st.dataframe(expense_table(statement['income']), use_container_width=True, hide_index=True)
                    if statement['unreadable']:
                        st.warning(f"⚠️ {statement['unreadable']} satırın tutarı okunamadı ve atlandı.")
                    undated = sum(1 for e in expenses if not e['date'])
                    if undated:
                        st.warning(f"⚠️ {undated} kaydın tarihi okunamadı; bugünün tarihiyle kaydedilecek.")

                    if st.button("💾 Kaydet ve Analiz Et", type="primary", use_container_width=True):
                        current_date = today().isoformat()
                        added = add_expenses(
                            user_id, [{**e, 'date': e['date'] or current_date} for e in expenses], skip_existing=True
                        )
                        skipped = len(expenses) - added
                        st.session_state.expense_message = f"✅ {added} harcama eklendi." + (
                            f" {skipped} kayıt zaten vardı, tekrar eklenmedi." if skipped else ""
                        )
                        st.rerun()
                else:
                    st.error("CSV dosyasında harcama bulunamadı. Lütfen sütun adlarını kontrol et.")

        else:
            st.markdown("#### Harcamalarını Manuel Gir")

            if 'manual_expenses' not in st.session_state:
                st.session_state.manual_expenses = []

            with st.form("add_expense"):
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    desc = st.text_input("Açıklama", placeholder="Market alışverişi")
                with col2:
                    amount = st.number_input("Tutar (₺)", min_value=0.0, step=10.0)
                with col3:
                    category = st.selectbox("Kategori", EXPENSE_CATEGORIES)
                with col4:
                    day = st.date_input("Tarih", value=today(), max_value=today(), format="DD.MM.YYYY")

                add_btn = st.form_submit_button("➕ Ekle", use_container_width=True)

                if add_btn and desc and amount > 0:
                    st.session_state.manual_expenses.append({
                        'description': desc,
                        'amount': amount,
                        'category': category,
                        'date': day.isoformat()
                    })
                    st.rerun()

            if st.session_state.manual_expenses:
                st.markdown(f"**{len(st.session_state.manual_expenses)} harcama eklendi:**")
                st.dataframe(
                    expense_table(st.session_state.manual_expenses), use_container_width=True, hide_index=True
                )

                total = sum(e['amount'] for e in st.session_state.manual_expenses)
                st.metric("Toplam", f"{total:,.0f} ₺")

                col1, col2 = st.columns(2)
                with col1:
                    if st.button("💾 Kaydet ve Analiz Et", type="primary", use_container_width=True):
                        added = add_expenses(user_id, st.session_state.manual_expenses)
                        st.session_state.manual_expenses = []
                        st.session_state.expense_message = f"✅ {added} harcama eklendi."
                        st.rerun()
                with col2:
                    if st.button("🗑️ Temizle", use_container_width=True):
                        st.session_state.manual_expenses = []
                        st.rerun()

    months = expenses_by_month(get_expenses(user_id))

    with tab2:
        if not months:
            st.info("Henüz harcama verisi yok. 'Veri Gir' sekmesinden harcamalarını ekle.")
        else:
            month = st.selectbox("Ay", list(months), format_func=month_label)
            if month == today().strftime("%Y-%m"):
                st.caption("Bu ay henüz bitmedi; tasarruf oranı ay sonuna kadar değişir.")

            with st.spinner("📊 Harcamalar analiz ediliyor..."):
                expense_result = analyze_month(months[month], profile)

    if not months:
        with tab3:
            st.info("Önce harcama verisi girmen gerekiyor.")
        return

    with tab2:
        analysis = expense_result['analysis']

        # Özet metrikler
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Toplam Harcama</div>
                <div class='value'>{analysis['total_spent']:,.0f} ₺</div>
            </div>
            """, unsafe_allow_html=True)
        with col2:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Aylık Gelir</div>
                <div class='value'>{profile.get('monthly_income', 0):,.0f} ₺</div>
            </div>
            """, unsafe_allow_html=True)
        with col3:
            rate = analysis['savings_rate']
            rate_color = "#68D391" if rate >= 20 else "#F6AD55" if rate >= 10 else "#FC8181"
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Tasarruf Oranı</div>
                <div class='value' style='color:{rate_color};'>%{rate}</div>
            </div>
            """, unsafe_allow_html=True)
        with col4:
            st.markdown(f"""
            <div class='metric-card'>
                <div style='font-size:0.85rem; color:#718096;'>Aylık Tasarruf Potansiyeli</div>
                <div class='value' style='color:#F6AD55;'>{analysis['monthly_savings_potential']:,.0f} ₺</div>
            </div>
            """, unsafe_allow_html=True)

        st.markdown("---")

        # Kategori grafiği
        col1, col2 = st.columns([3, 2])

        with col1:
            if analysis['category_totals']:
                cats = list(analysis['category_totals'].keys())
                amounts = list(analysis['category_totals'].values())

                fig = go.Figure(data=[go.Bar(
                    x=cats,
                    y=amounts,
                    marker_color='#0D9488',
                    text=[f'{a:,.0f} ₺' for a in amounts],
                    textposition='auto',
                    textfont=dict(color='#FFFFFF'),
                )])
                fig.update_layout(
                    title=dict(text="Kategori Bazlı Harcamalar",
                               font=dict(color='#0F172A', size=14)),
                    height=350,
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor='rgba(0,0,0,0)',
                    xaxis=dict(tickangle=-30, gridcolor='#E2E8F0',
                               tickfont=dict(color='#64748B')),
                    yaxis=dict(gridcolor='#E2E8F0',
                               tickfont=dict(color='#64748B')),
                    margin=dict(l=10, r=10, t=40, b=80)
                )
                st.plotly_chart(fig, use_container_width=True)

        with col2:
            if analysis['category_totals']:
                fig2 = go.Figure(data=[go.Pie(
                    labels=list(analysis['category_totals'].keys()),
                    values=list(analysis['category_totals'].values()),
                    hole=0.42,
                    marker=dict(colors=['#0D9488','#0EA5E9','#7C3AED',
                                        '#F59E0B','#EF4444','#22C55E','#EC4899'],
                                line=dict(color='#FFFFFF', width=1)),
                    textinfo='percent',
                    textfont=dict(size=10),
                )])
                fig2.update_layout(
                    title=dict(text="Dağılım", font=dict(color='#0F172A', size=13)),
                    height=350,
                    paper_bgcolor='rgba(0,0,0,0)',
                    margin=dict(l=10, r=10, t=40, b=10),
                    showlegend=False
                )
                st.plotly_chart(fig2, use_container_width=True)

        # Uyarılar
        if analysis['warnings']:
            st.markdown("### ⚠️ Dikkat Çeken Harcamalar")
            for w in analysis['warnings']:
                st.markdown(f"""
                <div class='alarm-card'>
                    <b>{w['category']}</b>: {w['spent']:,.0f} ₺ harcandı
                    (Önerilen max: {w['recommended_max']:,.0f} ₺ |
                    Fazla: <b>{w['excess']:,.0f} ₺</b> |
                    Gelirin %{w['ratio_percent']}'i)
                </div>
                """, unsafe_allow_html=True)

        if len(months) > 1:
            show_history(months)
        show_records(user_id, month, months[month])

    with tab3:
        st.caption(f"{analysis['month']} harcamalarına göre")

        if analysis['annual_savings_potential'] > 0:
            st.markdown(f"""
            <div class='success-card'>
                💡 <b>Yıllık {analysis['annual_savings_potential']:,.0f} ₺ tasarruf potansiyelin var!</b>
                Bu parayı yatırıma yönlendirirsen hedefe ulaşma olasılığın artar.
            </div>
            """, unsafe_allow_html=True)

        st.markdown("### 🤖 Gemini'nin Tasarruf Önerileri")
        st.markdown(expense_result['gemini_comment'])

        if analysis['monthly_savings_potential'] > 0 and st.session_state.portfolio_result:
            st.markdown("---")
            st.markdown("### 📈 Bu Tasarrufu Yatırıma Yönlendirirsen?")
            from utils.calculations import calculate_projection
            extra_projection = calculate_projection(
                initial_savings=profile.get('total_savings', 0),
                monthly_contribution=(
                    st.session_state.portfolio_result['monthly_contribution'] + analysis['monthly_savings_potential']
                ),
                annual_return=st.session_state.portfolio_result['annual_return'],
                years=profile.get('goal_years', 5)
            )
            base_final = st.session_state.portfolio_result['projection']['final_value']
            new_final = extra_projection['final_value']

            col1, col2 = st.columns(2)
            with col1:
                st.metric("Mevcut Projeksiyon", f"{base_final:,.0f} ₺")
            with col2:
                st.metric(
                    "Tasarruf Eklenirse",
                    f"{new_final:,.0f} ₺",
                    delta=f"+{new_final - base_final:,.0f} ₺"
                )