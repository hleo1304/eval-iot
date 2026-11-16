"""Application Streamlit Eval-IoT — Interface Évaluateur (PostgreSQL 16 pur)."""

from __future__ import annotations

import html
import streamlit as st

from src.db import check_db_health, get_db_environment_info
from src.queries import fetch_db_counts, fetch_filter_options
from src.ui.theme import inject_aa_theme, render_badge
from src.views.tab_audit import render_tab_audit
from src.views.tab_import import render_tab_import
from src.views.tab_kpi import render_tab_kpi

st.set_page_config(
    page_title="Eval-IoT | Évaluation de modèles IA",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_aa_theme()

env_info = get_db_environment_info()
db_ok, db_msg, _ = check_db_health()

# En-tête stylisé inspiré d'Artificial Analysis
env_badge = render_badge(env_info["mode"], "purple" if db_ok else "danger")
health_badge = render_badge("PostgreSQL 16 connecté" if db_ok else "Schéma non prêt", "mint" if db_ok else "danger")
st.markdown(
    f"""
    <div class="aa-hero">
        <div>
            <h1 class="aa-hero-title">Eval-IoT — Benchmark Cybersécurité IoT par LLM</h1>
            <div class="aa-hero-sub">
                Analyse dynamique depuis vues PostgreSQL 16 (RG-01 à RG-08 · Micro-moyenne · Tarifs historiques)
            </div>
        </div>
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
            {env_badge}
            {health_badge}
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# Sidebar : état base + filtres analytiques globaux
with st.sidebar:
    st.markdown("### 🔌 Connexion & État Base")
    st.caption(f"Cible : `{html.escape(env_info['host'])}` / `{html.escape(env_info['dbname'])}`")
    if db_ok:
        counts = fetch_db_counts()
        c_a, c_b = st.columns(2)
        c_a.metric("Modèles", counts.get("modeles", 0))
        c_b.metric("Scénarios", counts.get("scenarios", 0))
        c_c, c_d = st.columns(2)
        c_c.metric("Exéc. terminées", counts.get("exec_terminees", 0))
        c_d.metric("Échecs / En cours", counts.get("exec_echouees", 0) + counts.get("exec_en_cours", 0))
        c_e, c_f = st.columns(2)
        c_e.metric("Détections", counts.get("detections", 0))
        c_f.metric("Preuves", counts.get("preuves", 0))
    else:
        st.error(db_msg)

    st.divider()
    st.markdown("### 🎛️ Filtres Dashboard KPI")

    filters: dict[str, object] = {
        "id_benchmark": None,
        "benchmark_label": "Tous les scénarios (dédupliqués)",
        "id_modeles": None,
        "mode_utilisation": "Tous",
        "difficultes": None,
        "id_scenarios": None,
        "include_zero_exec": True,
        "include_failed_cost": False,
    }

    if db_ok:
        opts = fetch_filter_options()
        df_b = opts["benchmarks"]
        bench_choices: list[tuple[int | None, str]] = [
            (None, "Tous les scénarios (dédupliqués)"),
            *[(int(r["id_benchmark"]), str(r["label"])) for _, r in df_b.iterrows()],
        ]

        selected_bench = st.selectbox(
            "Benchmark",
            options=bench_choices,
            format_func=lambda item: item[1],
            index=0,
        )
        filters["id_benchmark"] = selected_bench[0]
        filters["benchmark_label"] = selected_bench[1]

        df_m = opts["modeles"]
        if not df_m.empty:
            model_map = {int(r["id_modele"]): str(r["label"]) for _, r in df_m.iterrows()}
            sel_models = st.multiselect(
                "Modèles",
                options=list(model_map.keys()),
                format_func=lambda mid: model_map[mid],
                placeholder="Tous les modèles",
            )
            filters["id_modeles"] = tuple(sel_models) if sel_models else None

        filters["mode_utilisation"] = st.radio(
            "Mode d'utilisation",
            options=["Tous", "API", "local"],
            horizontal=True,
        )

        df_s = opts["scenarios"]
        df_bs = opts.get("benchmark_scenarios", None)
        if filters["id_benchmark"] is not None and df_bs is not None and not df_bs.empty:
            allowed_scens = set(
                df_bs[df_bs["id_benchmark"] == filters["id_benchmark"]]["id_scenario"].astype(int).tolist()
            )
            df_s = df_s[df_s["id_scenario"].isin(allowed_scens)]

        if not df_s.empty:
            diff_opts = sorted(df_s["difficulte"].dropna().unique().tolist())
            sel_diffs = st.multiselect(
                "Difficulté",
                options=diff_opts,
                placeholder="Toutes difficultés",
            )
            filters["difficultes"] = tuple(sel_diffs) if sel_diffs else None

            if filters["difficultes"]:
                df_s_scen = df_s[df_s["difficulte"].isin(filters["difficultes"])]
            else:
                df_s_scen = df_s

            scen_map = {int(r["id_scenario"]): str(r["label"]) for _, r in df_s_scen.iterrows()}
            sel_scens = st.multiselect(
                "Scénarios",
                options=list(scen_map.keys()),
                format_func=lambda sid: scen_map[sid],
                placeholder="Tous les scénarios",
            )
            filters["id_scenarios"] = tuple(sel_scens) if sel_scens else None

        filters["include_zero_exec"] = st.toggle(
            "Inclure modèles à 0 exécution (ex. M8)",
            value=True,
        )
        filters["include_failed_cost"] = st.toggle(
            "Inclure coûts des exécutions échouées",
            value=False,
            help="Ajoute le coût des tokens consommés par les exécutions 'echouee' au budget USD (les scores F1/P/R restent strictement sur 'terminee').",
        )

if not db_ok:
    st.stop()

# Ordre des onglets validé : Dashboard KPI en premier par défaut -> Import CSV -> Audit & Correction
tab_kpi, tab_import, tab_audit = st.tabs(
    ["📊 Dashboard KPI", "📥 Import CSV", "🔍 Audit & Correction"]
)

with tab_kpi:
    render_tab_kpi(filters)

with tab_import:
    render_tab_import()

with tab_audit:
    render_tab_audit()
