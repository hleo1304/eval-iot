"""Onglet 1 (par défaut) : Dashboard KPI & Visualisations Artificial Analysis (Light Mode)."""

from __future__ import annotations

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
    build_cost_breakdown_chart,
    build_f1_vs_latency_chart,
    build_pareto_f1_cost_chart,
    build_prf1_grouped_chart,
    build_rg08_proofs_chart,
    build_scenario_heatmap_chart,
    build_tariff_history_chart,
    export_all_report_figures,
)
from src.ui.theme import render_kpi_card, render_section_title

FIGURES_DIR = Path(__file__).resolve().parent.parent.parent / "figures"


def _fmt_pct(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"{float(val) * 100:.1f}%"


def _fmt_usd(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return f"${float(val):.4f}"


def _fmt_int_or_dash(val: Any) -> str:
    if val is None or pd.isna(val):
        return "—"
    return str(int(round(float(val))))


def _build_scenario_matrix_dataframe(df_matrix: pd.DataFrame) -> pd.DataFrame:
    """Construit un tableau pivot Modèle × Scénario lisible en lecture seule sans valeurs vides."""
    if df_matrix.empty:
        return pd.DataFrame()

    scenarios_order = (
        df_matrix[["id_scenario", "scenario_label"]]
        .drop_duplicates(subset=["id_scenario", "scenario_label"])
        .sort_values("id_scenario")["scenario_label"]
        .astype(str)
        .tolist()
    )
    work = df_matrix.copy()
    work["f1_num"] = pd.to_numeric(work["f1_score"], errors="coerce")
    models_order = (
        work.groupby("modele_label", as_index=False)["f1_num"]
        .mean()
        .sort_values("f1_num", ascending=False, na_position="last")["modele_label"]
        .astype(str)
        .tolist()
    )

    lookup = {
        (str(r["modele_label"]), str(r["scenario_label"])): r
        for _, r in work.iterrows()
    }
    rows: list[dict[str, str]] = []
    for m_lbl in models_order:
        row_dict: dict[str, str] = {"Modèle": m_lbl}
        for s_lbl in scenarios_order:
            rec = lookup.get((m_lbl, s_lbl))
            nb_runs = int(rec["nb_runs"]) if rec is not None and pd.notna(rec.get("nb_runs")) else 0
            if rec is None or nb_runs == 0:
                row_dict[s_lbl] = "—"
            elif int(rec["nb_attendus"] or 0) == 0:
                fp_n = int(rec["sum_fp"] or 0) if pd.notna(rec["sum_fp"]) else 0
                row_dict[s_lbl] = f"{fp_n} FP (Contrôle)"
            else:
                f1_val = rec["f1_score"]
                f1_pct = 0.0 if f1_val is None or pd.isna(f1_val) else float(f1_val) * 100.0
                vp_n = int(rec["sum_vp"] or 0) if pd.notna(rec["sum_vp"]) else 0
                fp_n = int(rec["sum_fp"] or 0) if pd.notna(rec["sum_fp"]) else 0
                fn_n = int(rec["sum_fn"] or 0) if pd.notna(rec["sum_fn"]) else 0
                row_dict[s_lbl] = f"{f1_pct:.1f}% (VP:{vp_n} FP:{fp_n} FN:{fn_n})"
        rows.append(row_dict)
    return pd.DataFrame(rows)


def _build_leaderboard_latex(lb_view: pd.DataFrame) -> str:
    """Génère un tableau LaTeX booktabs propre sans dépendance Jinja2 ni Pandas4Warning."""
    cols = list(lb_view.columns)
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
                if col == "Coût USD":
                    cells.append(f"\\${val:.4f}")
                elif "%" in col:
                    cells.append(f"{val:.1f}\\%")
                else:
                    cells.append(f"{val:.1f}")
            else:
                cells.append(str(val).replace("_", "\\_").replace("%", "\\%"))
        lines.append(" & ".join(cells) + " \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    return "\n".join(lines)


def render_tab_kpi(filters: dict[str, Any]) -> None:
    """Affiche le Dashboard analytique complet piloté par les vues PostgreSQL."""
    id_benchmark = filters["id_benchmark"]
    id_modeles = filters["id_modeles"]
    mode_utilisation = filters["mode_utilisation"]
    difficultes = filters["difficultes"]
    id_scenarios = filters["id_scenarios"]
    include_zero_exec = bool(filters["include_zero_exec"])
    include_failed_cost = bool(filters["include_failed_cost"])

    summary = fetch_summary_kpis(
        id_benchmark=id_benchmark,
        id_modeles=id_modeles,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )
    df_bench = fetch_benchmark_leaderboard(
        id_benchmark=id_benchmark,
        id_modeles=id_modeles,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
        include_zero_exec=include_zero_exec,
    )
    df_exec = fetch_execution_kpis(
        id_benchmark=id_benchmark,
        id_modeles=id_modeles,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )

    if df_exec.empty and (df_bench.empty or df_bench["nb_executions_terminees"].fillna(0).sum() == 0):
        st.info(
            "Aucune exécution terminée pour ce périmètre de filtrage. "
            "Ajustez les filtres latéraux ou importez les fichiers CSV dans l'onglet **📥 Import CSV**."
        )
        if df_bench.empty:
            return

    # 1. Bandeau de 5 cartes KPI synthétiques (RG-05, RG-06, RG-08)
    nb_term = int(summary.get("nb_terminees") or 0)
    nb_fail = int(summary.get("nb_echouees") or 0)
    nb_run = int(summary.get("nb_en_cours") or 0)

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
    taux_conf_str = f"{float(taux_conf):.1f}%" if taux_conf is not None and pd.notna(taux_conf) else "—"
    total_det = int(summary.get("total_detections") or 0)
    total_conf = int(summary.get("total_confirmees") or 0)

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card(
            "Score F1 global",
            _fmt_pct(summary.get("f1_global")),
            subtitle=f"{nb_term} terminée(s) · {nb_run} en cours",
            badge="Micro-moyenne",
            badge_tone="purple",
        )
    with c2:
        render_kpi_card(
            "Précision globale",
            _fmt_pct(summary.get("precision_globale")),
            subtitle=f"VP={int(summary.get('total_vp') or 0)} · FP={int(summary.get('total_fp') or 0)}",
            badge="VP / (VP + FP)",
            badge_tone="mint",
        )
    with c3:
        rappel_val = summary.get("rappel_global")
        render_kpi_card(
            "Rappel global",
            _fmt_pct(rappel_val) if rappel_val is not None and pd.notna(rappel_val) else "— (Contrôle)",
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

    # 2. Leaderboard comparatif en lecture seule (st.dataframe)
    render_section_title(f"Leaderboard comparatif des modèles — {filters['benchmark_label']}")
    cost_col = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    lb_df = df_bench.copy()
    lb_df["Modèle"] = lb_df["nom_modele"].astype(str) + " " + lb_df["modele_version"].astype(str)
    lb_df["Précision %"] = lb_df["precision_globale"].apply(
        lambda x: round(float(x) * 100.0, 1) if pd.notna(x) else None
    )
    lb_df["Rappel %"] = lb_df["rappel_global"].apply(
        lambda x: round(float(x) * 100.0, 1) if pd.notna(x) else None
    )
    lb_df["Score F1 %"] = lb_df["f1_global"].apply(
        lambda x: round(float(x) * 100.0, 1) if pd.notna(x) else None
    )
    lb_df["Coût USD"] = pd.to_numeric(lb_df[cost_col], errors="coerce")
    lb_df["Confirmées %"] = pd.to_numeric(lb_df["taux_confirmation_pct"], errors="coerce")
    lb_df["Durée moy. (s)"] = pd.to_numeric(lb_df["duree_moyenne_secondes"], errors="coerce")

    display_cols = [
        "Modèle",
        "editeur",
        "mode_utilisation",
        "nb_executions_terminees",
        "nb_executions_echouees",
        "total_vp",
        "total_fp",
        "total_fn",
        "Précision %",
        "Rappel %",
        "Score F1 %",
        "Coût USD",
        "Confirmées %",
        "Durée moy. (s)",
    ]
    lb_view = lb_df[display_cols].rename(
        columns={
            "editeur": "Éditeur",
            "mode_utilisation": "Mode",
            "nb_executions_terminees": "Terminées",
            "nb_executions_echouees": "Échecs",
            "total_vp": "VP",
            "total_fp": "FP",
            "total_fn": "FN",
        }
    )
    st.dataframe(
        lb_view,
        width="stretch",
        hide_index=True,
        column_config={
            "Précision %": st.column_config.ProgressColumn(
                "Précision %", min_value=0.0, max_value=100.0, format="%.1f%%"
            ),
            "Rappel %": st.column_config.ProgressColumn(
                "Rappel %", min_value=0.0, max_value=100.0, format="%.1f%%"
            ),
            "Score F1 %": st.column_config.ProgressColumn(
                "Score F1 %", min_value=0.0, max_value=100.0, format="%.1f%%"
            ),
            "Coût USD": st.column_config.NumberColumn("Coût USD", format="$%.4f"),
            "Confirmées %": st.column_config.NumberColumn("Confirmées %", format="%.1f%%"),
            "Durée moy. (s)": st.column_config.NumberColumn("Durée moy. (s)", format="%.1f s"),
        },
    )

    # 3. Visualisations Plotly (plotly_white, légendes sous les graphiques, displayModeBar=False)
    render_section_title("Analyses graphiques & Frontière d'efficience")
    df_matrix = fetch_scenario_matrix_kpis(
        id_benchmark=id_benchmark,
        id_modeles=id_modeles,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
        include_zero_exec=include_zero_exec,
    )
    df_rg08 = fetch_detection_rg08_breakdown(
        id_benchmark=id_benchmark,
        id_modeles=id_modeles,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )
    df_tariffs = fetch_tariff_history_series(id_modeles=id_modeles)

    opt_col1, _ = st.columns([1, 3])
    with opt_col1:
        log_x = st.toggle("Échelle logarithmique (Coût X)", value=False)

    fig_pareto = build_pareto_f1_cost_chart(df_bench, include_failed_cost=include_failed_cost, log_x=log_x)
    fig_prf1 = build_prf1_grouped_chart(df_bench)
    fig_heatmap = build_scenario_heatmap_chart(df_matrix)
    fig_latency = build_f1_vs_latency_chart(df_bench)
    fig_rg08 = build_rg08_proofs_chart(df_rg08)
    fig_costs = build_cost_breakdown_chart(df_tariffs)
    fig_tariffs = build_tariff_history_chart(df_tariffs)

    r1_c1, r1_c2 = st.columns(2)
    with r1_c1:
        st.plotly_chart(fig_pareto, width="stretch", theme=None, config=PLOTLY_CONFIG)
    with r1_c2:
        st.plotly_chart(fig_prf1, width="stretch", theme=None, config=PLOTLY_CONFIG)

    r2_c1, r2_c2 = st.columns(2)
    with r2_c1:
        st.plotly_chart(fig_heatmap, width="stretch", theme=None, config=PLOTLY_CONFIG)
    with r2_c2:
        st.plotly_chart(fig_latency, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # Matrice de scénarios tabulaire en lecture seule (garantit une lisibilité complète)
    matrix_table_df = _build_scenario_matrix_dataframe(df_matrix)
    if not matrix_table_df.empty:
        render_section_title("Matrice détaillée Modèle × Scénario (F1 % & Contrôle FP)")
        st.dataframe(matrix_table_df, width="stretch", hide_index=True)

    r3_c1, r3_c2 = st.columns(2)
    with r3_c1:
        st.plotly_chart(fig_rg08, width="stretch", theme=None, config=PLOTLY_CONFIG)
    with r3_c2:
        st.plotly_chart(fig_costs, width="stretch", theme=None, config=PLOTLY_CONFIG)

    st.plotly_chart(fig_tariffs, width="stretch", theme=None, config=PLOTLY_CONFIG)

    # Export vers LaTeX (figures/ + tableau booktabs)
    with st.expander("📤 Exporter les figures (PNG HD) et le tableau LaTeX pour Rapport Latex.tex"):
        ex_c1, ex_c2 = st.columns(2)
        with ex_c1:
            if st.button("🖼️ Générer les graphiques PNG dans figures/", type="primary"):
                try:
                    with st.spinner("Export haute définition via Kaleido..."):
                        saved = export_all_report_figures(
                            [
                                ("fig_pareto_f1_cost.png", fig_pareto),
                                ("fig_prf1_grouped.png", fig_prf1),
                                ("fig_heatmap_scenarios.png", fig_heatmap),
                                ("fig_f1_latency.png", fig_latency),
                                ("fig_proofs_rg08.png", fig_rg08),
                                ("fig_cost_breakdown.png", fig_costs),
                                ("fig_tariff_history.png", fig_tariffs),
                            ],
                            FIGURES_DIR,
                        )
                    st.success(f"{len(saved)} figures exportées dans `figures/`.")
                except Exception as exc:
                    st.warning(f"Export PNG indisponible dans cet environnement ({exc}).")
        with ex_c2:
            latex_str = _build_leaderboard_latex(lb_view)
            st.download_button(
                "📄 Télécharger le tableau Leaderboard (.tex)",
                data=latex_str.encode("utf-8"),
                file_name="leaderboard_benchmark.tex",
                mime="text/plain",
            )

    # 4. Détail ligne par ligne des exécutions (v_kpi_execution) en lecture seule (st.dataframe)
    render_section_title("Journal détaillé des exécutions (v_kpi_execution)")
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
                "— (Contrôle)"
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
        st.dataframe(exec_view, width="stretch", hide_index=True)

    st.caption(
        "Note RG-06 : Les exécutions au statut `echouee` ou `en_cours` conservent leurs métriques de score à `—` (NULL) "
        "et sont exclues du calcul F1 des benchmarks ; sur le scénario de contrôle (`0` faille attendue), le Rappel vaut `— (Contrôle)`."
    )
