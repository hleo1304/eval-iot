"""Application Streamlit Eval-IoT : Interface Évaluateur (PostgreSQL 16 pur)."""

from __future__ import annotations

import streamlit as st

from src.db import check_db_health, get_db_environment_info, reset_db_connection_and_caches
from src.queries import fetch_db_counts, fetch_filter_options
from src.ui.logos import get_lucide_svg
from src.ui.theme import inject_aa_theme, render_badge
from src.views.tab_audit import render_tab_audit
from src.views.tab_import import render_tab_import
from src.views.tab_kpi import render_tab_kpi
from src.views.tab_models import render_tab_models

NAV_PAGES: dict[str, str] = {
    "kpi": ":material/analytics: Dashboard KPI",
    "import": ":material/database: Ajout de données",
    "models": ":material/tune: Modèles & Tarifs",
    "audit": ":material/fact_check: Audit & Correction",
}

st.set_page_config(
    page_title="Eval-IoT | Évaluation de modèles IA",
    page_icon=":material/shield_lock:",
    layout="wide",
    initial_sidebar_state="expanded",
)

if st.query_params.get("reset_filters") == "1":
    for _fk in (
        "bench_filter_select",
        "focus_models_select",
        "mode_util_radio",
        "diff_filter_select",
        "scen_filter_select",
        "toggle_zero_exec",
        "toggle_failed_cost",
        "_toggle_focus_model",
        "_reset_focus_only",
        "focus_zoom_neighbors",
        "_kpi_filter_memory",
    ):
        st.session_state.pop(_fk, None)
    del st.query_params["reset_filters"]
    st.rerun()

if st.session_state.get("active_page") not in NAV_PAGES:
    st.session_state["active_page"] = "kpi"

inject_aa_theme()

def _on_sidebar_reconnect_db() -> None:
    """Reconnecte le pool PostgreSQL, revérifie le schéma et purge tous les caches de données."""
    reset_db_connection_and_caches()
    st.session_state["_db_reconnected_toast"] = True


env_info = get_db_environment_info()
db_ok, db_msg, _ = check_db_health()

if st.session_state.pop("_db_reconnected_toast", False):
    if db_ok:
        st.toast("Base reconnectée, schéma vérifié et caches rafraîchis.", icon=":material/sync:")
    else:
        st.toast("Reconnexion tentée : base PostgreSQL non prête.", icon=":material/error:")

# En-tête éditorial inspiré d'Artificial Analysis (zéro emoji, icône vectorielle Lucide)
is_neon_db = "Neon" in env_info.get("mode", "")
if db_ok:
    db_status_label = "Base Neon · PostgreSQL 16 connecté" if is_neon_db else "PostgreSQL 16 local connecté"
    health_badge = render_badge(db_status_label, "mint")
else:
    health_badge = render_badge("Base PostgreSQL non prête", "danger")

hero_icon = get_lucide_svg("shield", size=22, color="#4F46E5")
st.markdown(
    f"""
    <div class="aa-hero">
        <div>
            <h1 class="aa-hero-title">
                <a href="?reset_filters=1" target="_self" style="text-decoration:none; color:inherit; cursor:pointer; display:inline-flex; align-items:center; gap:0.55rem;">
                    {hero_icon}<span>Eval-IoT : Benchmark Cybersécurité IoT par LLM</span>
                </a>
            </h1>
        </div>
        <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
            {health_badge}
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

filters: dict[str, object] = {
    "id_benchmark": None,
    "benchmark_label": "Tous les scénarios uniques",
    "id_modeles": None,
    "mode_utilisation": "Tous",
    "difficultes": None,
    "id_scenarios": None,
    "include_zero_exec": True,
    "include_failed_cost": False,
}

# Sidebar : état base (toujours visible) + filtres KPI (uniquement sur la page "kpi")
with st.sidebar:
    st.markdown("### :material/database: Connexion & État Base")
    if db_ok:
        st.button(
            "Base Neon connectée · PostgreSQL 16" if is_neon_db else "PostgreSQL 16 local connecté",
            key="sidebar_reconnect_db_btn",
            width="stretch",
            on_click=_on_sidebar_reconnect_db,
            help="Cliquez pour reconnecter PostgreSQL, revérifier le schéma et rafraîchir immédiatement toutes les données.",
        )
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
        st.button(
            "Base PostgreSQL non prête · Reconnecter",
            key="sidebar_reconnect_db_btn_err",
            width="stretch",
            on_click=_on_sidebar_reconnect_db,
            help="Cliquez pour retenter la connexion à PostgreSQL et revérifier le schéma.",
        )
        st.error(db_msg)

    if st.session_state["active_page"] == "kpi":
        st.divider()
        st.markdown("### :material/tune: Filtres Dashboard KPI")

        filter_mem: dict[str, object] = st.session_state.setdefault("_kpi_filter_memory", {})

        if db_ok:
            opts = fetch_filter_options()
            df_b = opts["benchmarks"]
            bench_choices: list[tuple[int | None, str]] = [
                (None, "Tous les scénarios uniques"),
                *[(int(r["id_benchmark"]), str(r["label"])) for _, r in df_b.iterrows()],
            ]

            saved_bench_id = filter_mem.get("id_benchmark")
            bench_default_idx = 0
            for idx, (bid, _) in enumerate(bench_choices):
                if bid == saved_bench_id:
                    bench_default_idx = idx
                    break

            selected_bench = st.selectbox(
                "Benchmark",
                options=bench_choices,
                format_func=lambda item: item[1],
                index=bench_default_idx,
                key="bench_filter_select",
            )
            filters["id_benchmark"] = selected_bench[0]
            filters["benchmark_label"] = selected_bench[1]
            filter_mem["id_benchmark"] = selected_bench[0]

            df_m = opts["modeles"]
            if not df_m.empty:
                model_map = {int(r["id_modele"]): str(r["label"]) for _, r in df_m.iterrows()}
                if "focus_models_select" not in st.session_state:
                    saved_models = filter_mem.get("id_modeles") or []
                    st.session_state["focus_models_select"] = [
                        mid for mid in saved_models if mid in model_map
                    ]
                if st.session_state.pop("_reset_focus_only", False):
                    st.session_state["focus_models_select"] = []
                # Gestion du clic direct sur un modèle dans les graphiques (avant instanciation du multiselect)
                toggled_model = st.session_state.pop("_toggle_focus_model", None)
                if toggled_model is not None:
                    target_mid: int | None = None
                    if isinstance(toggled_model, int) and toggled_model in model_map:
                        target_mid = toggled_model
                    else:
                        toggled_str = str(toggled_model).strip()
                        for mid, lbl in model_map.items():
                            short_lbl = lbl.split(" (")[0].strip()
                            if toggled_str in (str(mid), lbl, short_lbl):
                                target_mid = mid
                                break
                    if target_mid is not None:
                        current_sel = list(st.session_state.get("focus_models_select", []))
                        if target_mid in current_sel:
                            current_sel.remove(target_mid)
                        else:
                            current_sel.append(target_mid)
                        st.session_state["focus_models_select"] = current_sel

                sel_models = st.multiselect(
                    "Modèles (Focus comparatif)",
                    options=list(model_map.keys()),
                    format_func=lambda mid: model_map[mid],
                    key="focus_models_select",
                    placeholder="Tous les modèles (aucun focus)",
                    help="Active le mode Focus comparatif : affiche les KPI et le classement (#rang / total) de la sélection en haut et met en valeur ces modèles (opacité 100 % vs 22 %) dans tous les graphiques. Astuce : cliquez directement sur une barre ou un point dans un graphique pour activer/désactiver le focus sur ce modèle.",
                )
                filters["id_modeles"] = tuple(sel_models) if sel_models else None
                filter_mem["id_modeles"] = list(sel_models)

            mode_opts = ["Tous", "API", "local"]
            saved_mode = filter_mem.get("mode_utilisation", "Tous")
            mode_default_idx = mode_opts.index(saved_mode) if saved_mode in mode_opts else 0
            filters["mode_utilisation"] = st.radio(
                "Mode d'utilisation",
                options=mode_opts,
                index=mode_default_idx,
                horizontal=True,
                key="mode_util_radio",
            )
            filter_mem["mode_utilisation"] = filters["mode_utilisation"]

            df_s = opts["scenarios"]
            df_bs = opts.get("benchmark_scenarios", None)
            if filters["id_benchmark"] is not None and df_bs is not None and not df_bs.empty:
                allowed_scens = set(
                    df_bs[df_bs["id_benchmark"] == filters["id_benchmark"]]["id_scenario"].astype(int).tolist()
                )
                df_s = df_s[df_s["id_scenario"].isin(allowed_scens)]

            if not df_s.empty:
                diff_opts = sorted(df_s["difficulte"].dropna().unique().tolist())
                saved_diffs = [
                    d for d in (filter_mem.get("difficultes") or []) if d in diff_opts
                ]
                sel_diffs = st.multiselect(
                    "Difficulté",
                    options=diff_opts,
                    default=saved_diffs,
                    placeholder="Toutes difficultés",
                    key="diff_filter_select",
                )
                filters["difficultes"] = tuple(sel_diffs) if sel_diffs else None
                filter_mem["difficultes"] = list(sel_diffs)

                if filters["difficultes"]:
                    df_s_scen = df_s[df_s["difficulte"].isin(filters["difficultes"])]
                else:
                    df_s_scen = df_s

                scen_map = {int(r["id_scenario"]): str(r["label"]) for _, r in df_s_scen.iterrows()}
                saved_scens = [
                    sid for sid in (filter_mem.get("id_scenarios") or []) if sid in scen_map
                ]
                sel_scens = st.multiselect(
                    "Scénarios",
                    options=list(scen_map.keys()),
                    default=saved_scens,
                    format_func=lambda sid: scen_map[sid],
                    placeholder="Tous les scénarios",
                    key="scen_filter_select",
                )
                filters["id_scenarios"] = tuple(sel_scens) if sel_scens else None
                filter_mem["id_scenarios"] = list(sel_scens)

            filters["include_zero_exec"] = st.toggle(
                "Inclure modèles à 0 exécution (ex. M8)",
                value=bool(filter_mem.get("include_zero_exec", True)),
                key="toggle_zero_exec",
            )
            filter_mem["include_zero_exec"] = bool(filters["include_zero_exec"])

            filters["include_failed_cost"] = st.toggle(
                "Inclure coûts des exécutions échouées",
                value=bool(filter_mem.get("include_failed_cost", False)),
                key="toggle_failed_cost",
                help="Ajoute le coût des tokens consommés par les exécutions 'echouee' au budget USD (les scores F1/P/R restent strictement sur 'terminee').",
            )
            filter_mem["include_failed_cost"] = bool(filters["include_failed_cost"])

if not db_ok:
    st.stop()

# Navigation principale à 4 pages conditionnelles (icônes Google Material Symbols, zéro emoji Unicode)
active_page = st.segmented_control(
    "Navigation principale",
    options=list(NAV_PAGES.keys()),
    format_func=lambda page_id: NAV_PAGES[page_id],
    selection_mode="single",
    required=True,
    label_visibility="collapsed",
    key="active_page",
)
if active_page not in NAV_PAGES:
    active_page = "kpi"

if active_page == "kpi":
    render_tab_kpi(filters)
elif active_page == "import":
    render_tab_import()
elif active_page == "models":
    render_tab_models()
elif active_page == "audit":
    render_tab_audit()
