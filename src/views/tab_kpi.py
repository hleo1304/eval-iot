"""Onglet 1 (par défaut) : Dashboard KPI & Visualisations Artificial Analysis (Logos SVG transparents & Leaderboard compact)."""

from __future__ import annotations

import html as _html
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from src.queries import (
    fetch_benchmark_leaderboard,
    fetch_detection_rg08_breakdown,
    fetch_execution_kpis,
    fetch_scenario_matrix_kpis,
    fetch_summary_kpis,
    fetch_tariff_history_series,
)
from src.ui.charts import (
    PLOTLY_CONFIG,
    PLOTLY_PARETO_CONFIG,
    build_cost_breakdown_chart,
    build_f1_vs_latency_chart,
    build_pareto_f1_cost_chart,
    build_prf1_grouped_chart,
    build_rg08_proofs_chart,
    build_scenario_heatmap_chart,
    build_tariff_history_chart,
    build_top_cost_bar_chart,
    build_top_f1_bar_chart,
    build_top_latency_bar_chart,
    export_all_report_figures,
)
from src.ui.logos import get_provider_logo_uri
from src.ui.theme import (
    render_chart_caption,
    render_focus_model_banner,
    render_kpi_card,
    render_section_title,
)

FIGURES_DIR = Path(__file__).resolve().parent.parent.parent / "figures"


def _fmt_pct(val: Any, empty: str = "—") -> str:
    if val is None or pd.isna(val):
        return empty
    return f"{float(val) * 100:.1f}%"


def _fmt_usd(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"${float(val):.4f}"


def _fmt_int_or_dash(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return str(int(round(float(val))))


def _style_focus_rows(df: pd.DataFrame, focused_flags: list[bool]) -> Any:
    """Applique la surbrillance Focus comparatif (#F4F4F5, bordure gauche #18181B, gras) et atténue les autres lignes (#9CA3AF)."""
    flag_by_idx = {idx: flag for idx, flag in zip(df.index, focused_flags)}

    def _row_styler(row: pd.Series) -> list[str]:
        if flag_by_idx.get(row.name, False):
            return [
                (
                    "background-color: #F4F4F5; color: #18181B; font-weight: 700; border-left: 3px solid #18181B;"
                    if col_idx == 0
                    else "background-color: #F4F4F5; color: #18181B; font-weight: 700;"
                )
                for col_idx in range(len(row))
            ]
        return ["color: #9CA3AF; font-weight: 400;" for _ in range(len(row))]

    return df.style.apply(_row_styler, axis=1)


def _compute_model_ranks(df_bench_all: pd.DataFrame) -> tuple[dict[int, int], int]:
    """Calcule le rang (#rang / total) de chaque modèle évalué selon le Score F1 décroissant puis Coût croissant."""
    if df_bench_all.empty:
        return {}, 0
    evaluated = df_bench_all[df_bench_all["nb_executions_terminees"].fillna(0) > 0].copy()
    if evaluated.empty:
        return {}, len(df_bench_all)
    evaluated["f1_num"] = pd.to_numeric(evaluated["f1_global"], errors="coerce")
    evaluated["cost_num"] = pd.to_numeric(evaluated["cout_total_usd"], errors="coerce").fillna(0.0)
    evaluated = evaluated.sort_values(
        ["f1_num", "cost_num"],
        ascending=[False, True],
        na_position="last",
    )
    ranks: dict[int, int] = {}
    for rank_idx, (_, r) in enumerate(evaluated.iterrows(), start=1):
        ranks[int(r["id_modele"])] = rank_idx
    return ranks, len(evaluated)


def _render_selectable_model_chart(
    fig: Any,
    base_key: str,
    config: dict[str, Any],
) -> None:
    """Affiche un graphique Plotly interactif où le clic sur une barre ou un point bascule le modèle dans le filtre Focus."""
    rev_key = f"_chart_rev_{base_key}"
    rev = int(st.session_state.get(rev_key, 0))
    chart_key = f"{base_key}_{rev}"
    event = st.plotly_chart(
        fig,
        width="stretch",
        theme=None,
        config=config,
        key=chart_key,
        on_select="rerun",
        selection_mode="points",
    )
    points: list[dict[str, Any]] = []
    if event is not None:
        if hasattr(event, "selection") and event.selection is not None:
            points = list(getattr(event.selection, "points", []) or [])
        elif isinstance(event, dict):
            points = list(event.get("selection", {}).get("points", []) or [])

    if points:
        pt = points[0]
        cdata = pt.get("customdata")
        clicked_model: int | str | None = None
        if isinstance(cdata, (list, tuple)) and len(cdata) > 0:
            last_item = cdata[-1]
            if isinstance(last_item, (int, float)) and not isinstance(last_item, bool):
                clicked_model = int(last_item)
            else:
                clicked_model = str(cdata[0])
        elif pt.get("x") is not None:
            clicked_model = str(pt.get("x"))

        if clicked_model is not None:
            st.session_state[rev_key] = rev + 1
            st.session_state["_toggle_focus_model"] = clicked_model
            st.rerun()


def _has_focused_cost_data(
    df_tariffs: pd.DataFrame,
    focus_set: set[int] | None,
    mode_utilisation: str = "Tous",
) -> bool:
    """Vérifie si au moins un modèle dans le périmètre / Focus possède des coûts API non nuls."""
    if mode_utilisation == "local" or df_tariffs.empty:
        return False
    sub = df_tariffs[df_tariffs["mode_utilisation"] == "API"].copy() if "mode_utilisation" in df_tariffs.columns else df_tariffs.copy()
    if focus_set:
        sub = sub[sub["id_modele"].isin(focus_set)]
    if sub.empty:
        return False
    total = 0.0
    for col in ("cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"):
        if col in sub.columns:
            total += float(pd.to_numeric(sub[col], errors="coerce").fillna(0.0).sum())
    return total > 0.0


def _has_focused_tariff_history(
    df_tariffs: pd.DataFrame,
    focus_set: set[int] | None,
    mode_utilisation: str = "Tous",
) -> bool:
    """Vérifie si au moins un modèle dans le périmètre / Focus possède un historique tarifaire API non nul."""
    if mode_utilisation == "local" or df_tariffs.empty:
        return False
    api_only = df_tariffs[df_tariffs["mode_utilisation"] == "API"].copy()
    if api_only.empty:
        return False
    if not focus_set:
        return True
    sub = api_only[api_only["id_modele"].isin(focus_set)].copy()
    if sub.empty:
        return False
    vals = pd.to_numeric(sub.get("tarif_input_hors_cache_historique"), errors="coerce").dropna()
    return not vals.empty and float(vals.abs().sum()) > 0.0


def _build_scenario_matrix_dataframe(df_matrix: pd.DataFrame) -> tuple[pd.DataFrame, list[int]]:
    """Construit un tableau pivot Modèle × Scénario en lecture seule avec logo éditeur et liste des id_modele."""
    if df_matrix.empty:
        return pd.DataFrame(), []

    scenarios_order = (
        df_matrix[["id_scenario", "scenario_label"]]
        .drop_duplicates(subset=["id_scenario", "scenario_label"])
        .sort_values("id_scenario")["scenario_label"]
        .astype(str)
        .tolist()
    )
    work = df_matrix.copy()
    work["f1_num"] = pd.to_numeric(work["f1_score"], errors="coerce")
    models_df = (
        work.groupby(["id_modele", "modele_label", "editeur"], as_index=False)["f1_num"]
        .mean()
        .sort_values("f1_num", ascending=False, na_position="last")
    )

    lookup = {
        (str(r["modele_label"]), str(r["scenario_label"])): r
        for _, r in work.iterrows()
    }
    rows: list[dict[str, str]] = []
    model_ids: list[int] = []
    for _, m_row in models_df.iterrows():
        mid = int(m_row["id_modele"])
        m_lbl = str(m_row["modele_label"])
        editeur = str(m_row["editeur"])
        model_ids.append(mid)
        row_dict: dict[str, str] = {
            "Logo": get_provider_logo_uri(editeur),
            "Modèle": m_lbl,
        }
        for s_lbl in scenarios_order:
            rec = lookup.get((m_lbl, s_lbl))
            nb_runs = int(rec["nb_runs"]) if rec is not None and pd.notna(rec.get("nb_runs")) else 0
            if rec is None or nb_runs == 0:
                row_dict[s_lbl] = "—"
            elif int(rec["nb_attendus"] or 0) == 0:
                fp_n = int(rec["sum_fp"] or 0) if pd.notna(rec["sum_fp"]) else 0
                row_dict[s_lbl] = f"{fp_n} FP"
            else:
                f1_val = rec["f1_score"]
                f1_pct = 0.0 if f1_val is None or pd.isna(f1_val) else float(f1_val) * 100.0
                vp_n = int(rec["sum_vp"] or 0) if pd.notna(rec["sum_vp"]) else 0
                fp_n = int(rec["sum_fp"] or 0) if pd.notna(rec["sum_fp"]) else 0
                fn_n = int(rec["sum_fn"] or 0) if pd.notna(rec["sum_fn"]) else 0
                row_dict[s_lbl] = f"{f1_pct:.1f}% (VP:{vp_n} FP:{fp_n} FN:{fn_n})"
        rows.append(row_dict)
    return pd.DataFrame(rows), model_ids


def _build_leaderboard_latex(lb_view: pd.DataFrame) -> str:
    """Génère un tableau LaTeX booktabs propre (sans la colonne d'icône Logo)."""
    cols = [c for c in lb_view.columns if c != "Logo"]
    align = "lll" + "r" * max(0, len(cols) - 3)
    header = " & ".join(str(c).replace("%", "\\%") for c in cols) + " \\\\"
    lines = [
        "\\begin{tabular}{" + align + "}",
        "\\toprule",
        header,
        "\\midrule",
    ]
    for _, row in lb_view.iterrows():
        cells: list[str] = []
        for col in cols:
            val = row[col]
            if val is None or pd.isna(val):
                cells.append("—")
            elif isinstance(val, float):
                if col == "Coût":
                    cells.append(f"\\${val:.4f}")
                elif "%" in col:
                    cells.append(f"{val:.1f}\\%")
                else:
                    cells.append(f"{val:.1f}")
            else:
                cells.append(str(val).replace("_", "\\_").replace("%", "\\%").replace("$", "\\$"))
        lines.append(" & ".join(cells) + " \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    return "\n".join(lines)


def render_tab_kpi(filters: dict[str, Any]) -> None:
    """Affiche le Dashboard analytique complet avec mode Focus comparatif étendu aux tableaux et graphiques."""
    id_benchmark = filters["id_benchmark"]
    benchmark_label = str(filters.get("benchmark_label") or "Tous les scénarios uniques").replace(
        "Tous les scénarios (dédupliqués)", "Tous les scénarios uniques"
    )
    focus_tuple = filters["id_modeles"]
    focus_set: set[int] | None = set(focus_tuple) if focus_tuple else None
    mode_utilisation = filters["mode_utilisation"]
    difficultes = filters["difficultes"]
    id_scenarios = filters["id_scenarios"]
    include_zero_exec = bool(filters["include_zero_exec"])
    include_failed_cost = bool(filters["include_failed_cost"])

    # 0. Chargement complet (tous modèles) pour conserver tous les modèles dans les tableaux et graphiques
    df_bench_all = fetch_benchmark_leaderboard(
        id_benchmark=id_benchmark,
        id_modeles=None,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
        include_zero_exec=include_zero_exec,
    )
    summary = fetch_summary_kpis(
        id_benchmark=id_benchmark,
        id_modeles=focus_tuple,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )
    df_exec = fetch_execution_kpis(
        id_benchmark=id_benchmark,
        id_modeles=focus_tuple,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )

    if df_bench_all.empty or df_bench_all["nb_executions_terminees"].fillna(0).sum() == 0:
        st.info(
            "Aucune exécution terminée pour ce périmètre de filtrage. "
            "Ajustez les filtres latéraux ou importez les fichiers CSV dans l'onglet Import CSV."
        )
        if df_bench_all.empty:
            return

    ranks_map, total_ranked = _compute_model_ranks(df_bench_all)

    nb_term = int(summary.get("nb_terminees") or 0)
    nb_fail = int(summary.get("nb_echouees") or 0)
    nb_run = int(summary.get("nb_en_cours") or 0)
    focus_has_zero_exec = bool(focus_set) and (nb_term + nb_fail + nb_run == 0)

    # Construction de la bannière de fiches modèles (Focus comparatif) et du badge de classement
    rank_badge_str = "Micro-moyenne"
    if focus_set:
        focus_rows = df_bench_all[df_bench_all["id_modele"].isin(focus_set)]
        focus_cards: list[dict[str, str]] = []
        for _, f_row in focus_rows.iterrows():
            mid = int(f_row["id_modele"])
            lbl = f"{f_row['nom_modele']} {f_row['modele_version']}"
            rk = ranks_map.get(mid)
            rk_str = f"#{rk} / {total_ranked}" if rk is not None else f"N/C / {total_ranked}"
            focus_cards.append(
                {
                    "label": lbl,
                    "editeur": str(f_row["editeur"]),
                    "rank": rk_str,
                    "f1": _fmt_pct(f_row.get("f1_global"), empty="N/A"),
                }
            )
        fb_col1, fb_col2 = st.columns([0.82, 0.18], vertical_alignment="center")
        with fb_col1:
            render_focus_model_banner(focus_cards)
        with fb_col2:
            if st.button("× Réinitialiser le focus", key="reset_focus_banner_btn", width="stretch"):
                st.session_state["_reset_focus_only"] = True
                st.rerun()

        if len(focus_cards) == 1:
            rank_badge_str = f"Rang {focus_cards[0]['rank']} · {focus_cards[0]['label']}"
        else:
            rank_badge_str = f"Focus ({len(focus_set)} modèles)"

        if focus_has_zero_exec:
            focus_names = ", ".join(f"<b>{_html.escape(c['label'])}</b>" for c in focus_cards) or "la sélection active"
            st.markdown(
                f"""
                <div class="aa-chart-note" style="margin-top:0.55rem;border-left:3px solid #18181B;background-color:#F8FAFC;">
                    Aucune exécution n'est enregistrée pour {focus_names} dans le périmètre actuel.
                </div>
                """,
                unsafe_allow_html=True,
            )

    # 1. Bandeau de 5 cartes KPI synthétiques (RG-05, RG-06, RG-08)
    cout_term = float(summary.get("cout_terminees_usd") or 0.0)
    cout_fail = float(summary.get("cout_echouees_usd") or 0.0)
    cout_all = float(summary.get("cout_avec_echecs_usd") or 0.0)
    budget_val = cout_all if include_failed_cost else cout_term
    budget_badge = "Terminées + Échecs" if include_failed_cost else "Terminées uniquement"
    budget_tone = "orange" if (include_failed_cost and cout_fail > 0) else "mint"
    budget_sub = (
        f"Inclut ${cout_fail:.4f} sur {nb_fail} échec(s)"
        if include_failed_cost
        else f"Hors ${cout_fail:.4f} sur {nb_fail} échec(s)"
    )

    taux_conf = summary.get("taux_confirmation_pct")
    taux_conf_str = f"{float(taux_conf):.1f}%" if taux_conf is not None and pd.notna(taux_conf) else "N/A"
    total_det = int(summary.get("total_detections") or 0)
    total_conf = int(summary.get("total_confirmees") or 0)

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card(
            "Score F1 (Focus)" if focus_set else "Score F1 global",
            _fmt_pct(summary.get("f1_global"), empty="N/A"),
            subtitle=f"{nb_term} terminée(s) · {nb_run} en cours",
            badge=rank_badge_str,
            badge_tone="purple",
        )
    with c2:
        render_kpi_card(
            "Précision",
            _fmt_pct(summary.get("precision_globale"), empty="N/A"),
            subtitle=f"VP={int(summary.get('total_vp') or 0)} · FP={int(summary.get('total_fp') or 0)}",
            badge="VP / (VP + FP)",
            badge_tone="mint",
        )
    with c3:
        rappel_val = summary.get("rappel_global")
        render_kpi_card(
            "Rappel",
            _fmt_pct(rappel_val, empty="N/A") if rappel_val is not None and pd.notna(rappel_val) else "N/A",
            subtitle=f"FN={int(summary.get('total_fn') or 0)}",
            badge="VP / (VP + FN)",
            badge_tone="neutral",
        )
    with c4:
        render_kpi_card(
            "Budget Tokens (USD)",
            f"${budget_val:.4f}",
            subtitle=budget_sub,
            badge=budget_badge,
            badge_tone=budget_tone,
        )
    with c5:
        render_kpi_card(
            "Confirmées (RG-08)",
            taux_conf_str,
            subtitle="Preuves acceptées (hors F1)",
            badge=f"{total_conf}/{total_det} détections",
            badge_tone="purple",
        )

    # 2. Bandeau supérieur de 3 cartes graphiques côte à côte (clic direct sur une barre -> Focus)
    if not focus_has_zero_exec:
        render_section_title("Synthèse visuelle comparative : Score F1, Latence & Coût", icon="bar_chart")
        fig_top_f1 = build_top_f1_bar_chart(df_bench_all, focus_model_ids=focus_set)
        fig_top_lat = build_top_latency_bar_chart(df_bench_all, focus_model_ids=focus_set)
        fig_top_cost = build_top_cost_bar_chart(
            df_bench_all,
            include_failed_cost=include_failed_cost,
            focus_model_ids=focus_set,
        )
        top_c1, top_c2, top_c3 = st.columns(3)
        with top_c1:
            _render_selectable_model_chart(fig_top_f1, "top_f1_chart", PLOTLY_CONFIG)
        with top_c2:
            _render_selectable_model_chart(fig_top_lat, "top_lat_chart", PLOTLY_CONFIG)
        with top_c3:
            _render_selectable_model_chart(fig_top_cost, "top_cost_chart", PLOTLY_CONFIG)

    # 3. Leaderboard comparatif compact en un seul bloc
    render_section_title(f"Leaderboard comparatif des modèles : {benchmark_label}", icon="shield")
    cost_col = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    lb_rows: list[dict[str, Any]] = []
    lb_focus_flags: list[bool] = []

    for _, r in df_bench_all.iterrows():
        mid = int(r["id_modele"])
        if focus_set:
            lb_focus_flags.append(mid in focus_set)
        nb_t = int(r["nb_executions_terminees"] or 0) if pd.notna(r["nb_executions_terminees"]) else 0
        nb_e = int(r["nb_executions_echouees"] or 0) if pd.notna(r["nb_executions_echouees"]) else 0
        has_runs = nb_t > 0
        rk_str = f"#{ranks_map[mid]}/{total_ranked}" if mid in ranks_map else "—"
        dur_val = r["duree_moyenne_secondes"]
        dur_str = f"{float(dur_val):.0f}s" if (has_runs and pd.notna(dur_val)) else "—"
        cost_val = r[cost_col]
        cost_str = f"${float(cost_val):.4f}" if (has_runs or nb_e > 0) and pd.notna(cost_val) else "—"
        conf_val = r["taux_confirmation_pct"]
        conf_str = f"{float(conf_val):.1f}%" if (has_runs and pd.notna(conf_val)) else "—"

        lb_rows.append(
            {
                "Logo": get_provider_logo_uri(str(r["editeur"])),
                "Rang": rk_str,
                "Modèle": f"{r['nom_modele']} {r['modele_version']}",
                "Mode": str(r["mode_utilisation"]),
                "Runs": f"{nb_t} ({nb_e} éch.)" if nb_e > 0 else str(nb_t),
                "VP / FP / FN": (
                    f"{_fmt_int_or_dash(r['total_vp'])} / {_fmt_int_or_dash(r['total_fp'])} / {_fmt_int_or_dash(r['total_fn'])}"
                    if has_runs
                    else "—"
                ),
                "Précision": _fmt_pct(r["precision_globale"]) if has_runs else "—",
                "Rappel": _fmt_pct(r["rappel_global"]) if has_runs else "—",
                "Score F1": _fmt_pct(r["f1_global"]) if has_runs else "—",
                "Coût": cost_str,
                "Confirmées": conf_str,
                "Latence": dur_str,
            }
        )

    lb_view = pd.DataFrame(lb_rows)
    lb_display = _style_focus_rows(lb_view, lb_focus_flags) if focus_set else lb_view
    st.dataframe(
        lb_display,
        width="stretch",
        hide_index=True,
        column_config={
            "Logo": st.column_config.ImageColumn("", width="small"),
            "Rang": st.column_config.TextColumn("Rang", width="small"),
            "Modèle": st.column_config.TextColumn("Modèle", width="medium"),
            "Mode": st.column_config.TextColumn("Mode", width="small"),
            "Runs": st.column_config.TextColumn("Runs", width="small"),
            "VP / FP / FN": st.column_config.TextColumn("VP / FP / FN", width="small"),
            "Précision": st.column_config.TextColumn("Précision", width="small"),
            "Rappel": st.column_config.TextColumn("Rappel", width="small"),
            "Score F1": st.column_config.TextColumn("Score F1", width="small"),
            "Coût": st.column_config.TextColumn("Coût", width="small"),
            "Confirmées": st.column_config.TextColumn("Confirmées", width="small"),
            "Latence": st.column_config.TextColumn("Latence", width="small"),
        },
    )

    fig_pareto = fig_prf1 = fig_heatmap = fig_latency = fig_rg08 = fig_costs = fig_tariffs = None
    if not focus_has_zero_exec:
        # 4. Analyses détaillées : Frontière de Pareto, Précision/Rappel/F1, Heatmap Scénarios & Latence
        render_section_title("Analyses détaillées & Frontière de Pareto", icon="sliders")
        df_matrix_all = fetch_scenario_matrix_kpis(
            id_benchmark=id_benchmark,
            id_modeles=None,
            mode_utilisation=mode_utilisation,
            difficultes=difficultes,
            id_scenarios=id_scenarios,
            include_zero_exec=include_zero_exec,
        )
        df_rg08_all = fetch_detection_rg08_breakdown(
            id_benchmark=id_benchmark,
            id_modeles=None,
            mode_utilisation=mode_utilisation,
            difficultes=difficultes,
            id_scenarios=id_scenarios,
        )
        df_tariffs_all = fetch_tariff_history_series(id_modeles=None)

        opt_col1, _ = st.columns([1, 3])
        with opt_col1:
            log_x = st.toggle("Échelle logarithmique (Coût X)", value=True)

        fig_pareto = build_pareto_f1_cost_chart(
            df_bench_all,
            include_failed_cost=include_failed_cost,
            log_x=log_x,
            focus_model_ids=focus_set,
        )
        fig_prf1 = build_prf1_grouped_chart(df_bench_all, focus_model_ids=focus_set)
        fig_heatmap = build_scenario_heatmap_chart(df_matrix_all, focus_model_ids=focus_set)
        fig_latency = build_f1_vs_latency_chart(df_bench_all, focus_model_ids=focus_set)
        fig_rg08 = build_rg08_proofs_chart(df_rg08_all, focus_model_ids=focus_set)
        fig_costs = build_cost_breakdown_chart(df_tariffs_all, focus_model_ids=focus_set)
        fig_tariffs = build_tariff_history_chart(df_tariffs_all, focus_model_ids=focus_set)

        r1_c1, r1_c2 = st.columns(2)
        with r1_c1:
            _render_selectable_model_chart(fig_pareto, "pareto_chart", PLOTLY_PARETO_CONFIG)
        with r1_c2:
            _render_selectable_model_chart(fig_prf1, "prf1_chart", PLOTLY_CONFIG)

        r2_c1, r2_c2 = st.columns(2)
        with r2_c1:
            st.plotly_chart(fig_heatmap, width="stretch", theme=None, config=PLOTLY_CONFIG)
        with r2_c2:
            _render_selectable_model_chart(fig_latency, "latency_chart", PLOTLY_CONFIG)

        # Matrice de scénarios tabulaire en lecture seule avec mise en valeur Focus comparatif
        matrix_table_df, matrix_model_ids = _build_scenario_matrix_dataframe(df_matrix_all)
        if not matrix_table_df.empty:
            render_section_title("Matrice détaillée Modèle × Scénario : Score F1 & Contrôle FP", icon="database")
            matrix_focus_flags = [mid in focus_set for mid in matrix_model_ids] if focus_set else []
            matrix_display = (
                _style_focus_rows(matrix_table_df, matrix_focus_flags)
                if focus_set
                else matrix_table_df
            )
            st.dataframe(
                matrix_display,
                width="stretch",
                hide_index=True,
                column_config={"Logo": st.column_config.ImageColumn("", width="small")},
            )

        # 5. Graphiques du bas (RG-08 Preuves & RG-05 Coûts/Tarifs) avec masquage intelligent en mode Focus / local
        show_cost_breakdown = _has_focused_cost_data(df_tariffs_all, focus_set, mode_utilisation=mode_utilisation)
        show_tariff_history = _has_focused_tariff_history(df_tariffs_all, focus_set, mode_utilisation=mode_utilisation)

        render_section_title("Audit des Preuves (RG-08) & Gouvernance Budgétaire (RG-05)", icon="check_circle")
        if show_cost_breakdown:
            r3_c1, r3_c2 = st.columns(2)
            with r3_c1:
                _render_selectable_model_chart(fig_rg08, "rg08_chart", PLOTLY_CONFIG)
                render_chart_caption(
                    "Utilité métier (RG-08) : mesure la fiabilité opérationnelle des alertes en séparant les Vrais Positifs "
                    "appuyés par une preuve technique acceptée des Faux Positifs à auditer en priorité (sans modifier le score F1)."
                )
            with r3_c2:
                _render_selectable_model_chart(fig_costs, "costs_chart", PLOTLY_CONFIG)
                render_chart_caption(
                    "Utilité métier (RG-05) : identifie le poids budgétaire respectif des tokens d'entrée, de génération, "
                    "du cache de contexte et du surcoût induit par les exécutions échouées."
                )
        else:
            _render_selectable_model_chart(fig_rg08, "rg08_chart", PLOTLY_CONFIG)
            render_chart_caption(
                "Utilité métier (RG-08) : mesure la fiabilité opérationnelle des alertes en séparant les Vrais Positifs "
                "appuyés par une preuve technique acceptée des Faux Positifs à auditer en priorité (sans modifier le score F1)."
            )

        if show_tariff_history:
            st.plotly_chart(fig_tariffs, width="stretch", theme=None, config=PLOTLY_CONFIG)
            render_chart_caption(
                "Utilité métier (RG-05 : Historisation) : démontre que chaque exécution conserve le tarif unitaire en vigueur "
                "à la date du test (ex. baisse tarifaire sur GPT 4o ou hausse sur Gemini 2.5-flash), préservant l'intégrité comptable historique."
            )

    # 6. Détail ligne par ligne des exécutions en lecture seule (st.dataframe)
    render_section_title("Journal détaillé des exécutions", icon="database")
    if df_exec.empty:
        st.info("Aucune exécution enregistrée pour les critères de filtrage actuels.")
    else:
        exec_rows: list[dict[str, Any]] = []
        for _, r in df_exec.iterrows():
            statut = str(r["statut"] or "")
            is_done = statut == "terminee"
            nb_att = int(float(r["nb_attendus"])) if pd.notna(r["nb_attendus"]) else 0
            debut_val = r["date_heure_debut"]
            debut_str = (
                pd.Timestamp(debut_val).strftime("%Y-%m-%d %H:%M:%S")
                if pd.notna(debut_val)
                else "—"
            )
            duree_val = r["duree_secondes"]
            duree_str = f"{float(duree_val):.0f} s" if pd.notna(duree_val) else "—"
            rappel_str = (
                "N/A"
                if (is_done and nb_att == 0)
                else (_fmt_pct(r["rappel_score"]) if is_done else "—")
            )
            conf_str = (
                f"{_fmt_int_or_dash(r['nb_detections_confirmees'])}/{_fmt_int_or_dash(r['nb_detections_totales'])}"
                if is_done
                else "—"
            )
            exec_rows.append(
                {
                    "Logo": get_provider_logo_uri(str(r["editeur"])),
                    "ID": int(r["id_execution"]),
                    "Début": debut_str,
                    "Modèle": f"{r['nom_modele']} {r['modele_version']}",
                    "Scénario": f"{r['scenario_nom']} v{r['scenario_version']}",
                    "Difficulté": str(r["difficulte"]),
                    "Statut": statut,
                    "Durée": duree_str,
                    "VP": _fmt_int_or_dash(r["vp"]) if is_done else "—",
                    "FP": _fmt_int_or_dash(r["fp"]) if is_done else "—",
                    "FN": _fmt_int_or_dash(r["fn"]) if is_done else "—",
                    "Précision": _fmt_pct(r["precision_score"]) if is_done else "—",
                    "Rappel": rappel_str,
                    "Score F1": _fmt_pct(r["f1_score"]) if is_done else "—",
                    "Coût USD": _fmt_usd(r["cout_total_usd"]),
                    "Confirmées": conf_str,
                }
            )
        exec_view = pd.DataFrame(exec_rows)
        st.dataframe(
            exec_view,
            width="stretch",
            hide_index=True,
            column_config={"Logo": st.column_config.ImageColumn("", width="small")},
        )

    st.caption(
        "Note RG-06 : Les exécutions au statut `echouee` ou `en_cours` conservent leurs métriques de score à `—` (NULL) "
        "et sont exclues du calcul F1 des benchmarks ; dans la colonne Rappel, `N/A` correspond aux scénarios hardened "
        "sans vulnérabilité attendue (`0` faille attendue)."
    )

    # 7. Boutons d'export discrets tout en bas de la page
    with st.expander("Exports & Ressources (PNG & LaTeX)", expanded=False):
        ex_c1, ex_c2 = st.columns(2)
        with ex_c1:
            export_figs = [
                (fname, fig)
                for fname, fig in [
                    ("fig_pareto_f1_cost.png", fig_pareto),
                    ("fig_prf1_grouped.png", fig_prf1),
                    ("fig_heatmap_scenarios.png", fig_heatmap),
                    ("fig_f1_latency.png", fig_latency),
                    ("fig_proofs_rg08.png", fig_rg08),
                    ("fig_cost_breakdown.png", fig_costs),
                    ("fig_tariff_history.png", fig_tariffs),
                ]
                if fig is not None
            ]
            if st.button(":material/image: Exporter les figures PNG HD", type="primary", disabled=not export_figs):
                try:
                    with st.spinner("Export haute définition via Kaleido..."):
                        saved = export_all_report_figures(export_figs, FIGURES_DIR)
                    st.success(f"{len(saved)} figures exportées dans `figures/`.")
                except Exception as exc:
                    st.warning(f"Export PNG indisponible dans cet environnement ({exc}).")
        with ex_c2:
            latex_str = _build_leaderboard_latex(lb_view)
            st.download_button(
                ":material/description: Exporter les tableaux LaTeX",
                data=latex_str.encode("utf-8"),
                file_name="leaderboard_benchmark.tex",
                mime="text/plain",
            )
