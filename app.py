"""Application Streamlit Eval-IoT — Squelette multi-onglets."""

import streamlit as st

from src.db import get_connection  # noqa: F401 (prêt pour les phases suivantes)

st.set_page_config(
    page_title="Eval-IoT | Évaluation de modèles IA",
    layout="wide",
)

st.title("Eval-IoT — Évaluation de modèles IA en cybersécurité IoT")
st.caption("Interface Évaluateur (PostgreSQL pur & Streamlit)")

tab_import, tab_audit, tab_kpi = st.tabs(
    ["📥 Import CSV", "🔍 Audit & Correction", "📊 Dashboard KPI"]
)

with tab_import:
    st.subheader("Importation transactionnelle des données client (CSV)")
    st.info(
        "À implémenter (Phase 2) : upload en mémoire via `st.file_uploader` "
        "(aucun CSV stocké sur disque ou Git) avec insertion transactionnelle."
    )

with tab_audit:
    st.subheader("Audit et correction manuelle des détections et preuves")
    st.info(
        "À implémenter (Phase 2) : édition des correspondances `id_occurrence` "
        "(RG-04, protégée par le trigger PL/pgSQL) et validation des preuves (RG-08)."
    )

with tab_kpi:
    st.subheader("Dashboard comparatif des performances et coûts")
    st.info(
        "À implémenter (Phase 2) : métriques Précision, Rappel, Score F1 (RG-06) "
        "et coûts historiques en tokens (RG-05) lus depuis les vues SQL PostgreSQL."
    )
