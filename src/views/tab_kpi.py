"""Onglet 1 (par défaut) : Dashboard KPI & Visualisations Artificial Analysis (Logos SVG transparents & Leaderboard compact)."""

from __future__ import annotations

import html as _html
import math
from pathlib import Path
from typing import Any, Mapping

import pandas as pd
import streamlit as st

from src.queries import (
    compute_summary_kpis_from_exec_df,
    fetch_benchmark_leaderboard,
    fetch_detection_rg08_breakdown,
    fetch_execution_kpis,
    fetch_scenario_matrix_kpis,
    fetch_tariff_history_series,
)
from src.ui.charts import (
    PLOTLY_CONFIG,
    PLOTLY_PARETO_CONFIG,
    build_cost_breakdown_chart,
    build_f1_vs_latency_chart,
    build_figures_zip_bytes,
    build_pareto_f1_cost_chart,
    build_prf1_grouped_chart,
    build_rg08_proofs_chart,
    build_scenario_heatmap_chart,
    build_tariff_history_chart,
    build_top_cost_bar_chart,
    build_top_f1_bar_chart,
    build_top_latency_bar_chart,
    export_all_report_figures,
    is_exportable_figure,
)
from src.ui.logos import get_provider_logo_uri
from src.ui.theme import (
    build_provider_color_map,
    get_provider_color,
    render_focus_model_banner,
    render_kpi_card,
    render_section_title,
)

FIGURES_DIR = Path(__file__).resolve().parent.parent.parent / "figures"


def _fmt_pct(val: Any, empty: str = "-") -> str:
    if val is None or pd.isna(val):
        return empty
    return f"{float(val) * 100:.1f}%"


def _fmt_usd(val: Any) -> str:
    if val is None or pd.isna(val):
        return "-"
    return f"${float(val):.4f}"


def _fmt_int_or_dash(val: Any) -> str:
    if val is None or pd.isna(val):
        return "-"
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


def _sliding_window_from_ordered_ids(
    ordered_ids: list[int],
    target_id: int,
    window_size: int = 7,
) -> set[int]:
    """Extrait une fenêtre glissante de `window_size` IDs centrée sur `target_id` (décalée aux bornes)."""
    if not ordered_ids:
        return {target_id}
    if target_id not in ordered_ids:
        return {target_id}
    idx = ordered_ids.index(target_id)
    half = window_size // 2
    start = max(0, idx - half)
    end = start + window_size
    if end > len(ordered_ids):
        end = len(ordered_ids)
        start = max(0, end - window_size)
    return set(ordered_ids[start:end])


def _select_chart_neighbors_1d(
    df: pd.DataFrame,
    focus_set: set[int],
    metric_col: str,
    ascending: bool = True,
    window_size: int = 7,
    secondary_col: str | None = None,
    secondary_ascending: bool = True,
) -> set[int]:
    """Sélectionne les voisins les plus proches du modèle ciblé selon l'axe 1D propre au graphique."""
    if len(focus_set) > 1 or df.empty:
        return set(focus_set)
    target_id = next(iter(focus_set))
    work = df.copy()
    work["_m1"] = pd.to_numeric(work[metric_col], errors="coerce")
    work = work.dropna(subset=["_m1"])
    if work.empty:
        return {target_id}
    sort_cols = ["_m1"]
    sort_asc = [ascending]
    if secondary_col and secondary_col in work.columns:
        work["_m2"] = pd.to_numeric(work[secondary_col], errors="coerce").fillna(0.0)
        sort_cols.append("_m2")
        sort_asc.append(secondary_ascending)
    work = work.sort_values(sort_cols, ascending=sort_asc, na_position="last")
    ordered_ids = [int(mid) for mid in work["id_modele"]]
    return _sliding_window_from_ordered_ids(ordered_ids, target_id, window_size=window_size)


def _select_chart_neighbors_2d(
    df: pd.DataFrame,
    focus_set: set[int],
    x_series: pd.Series,
    y_series: pd.Series,
    window_size: int = 7,
) -> set[int]:
    """Sélectionne les voisins les plus proches en distance euclidienne normalisée sur un graphe 2D."""
    if len(focus_set) > 1 or df.empty:
        return set(focus_set)
    target_id = next(iter(focus_set))
    work = pd.DataFrame(
        {
            "id_modele": pd.to_numeric(df["id_modele"], errors="coerce"),
            "_x": pd.to_numeric(x_series, errors="coerce"),
            "_y": pd.to_numeric(y_series, errors="coerce"),
        }
    ).dropna()
    if work.empty:
        return {target_id}
    work["id_modele"] = work["id_modele"].astype(int)
    target_rows = work[work["id_modele"] == target_id]
    if target_rows.empty:
        return {target_id}

    tx = float(target_rows.iloc[0]["_x"])
    ty = float(target_rows.iloc[0]["_y"])
    x_span = max(float(work["_x"].max() - work["_x"].min()), 1e-6)
    y_span = max(float(work["_y"].max() - work["_y"].min()), 1e-6)
    work["_dist"] = [
        math.hypot((float(xv) - tx) / x_span, (float(yv) - ty) / y_span)
        for xv, yv in zip(work["_x"], work["_y"])
    ]
    work = work.sort_values(["_dist", "id_modele"], ascending=[True, True])
    return set(int(mid) for mid in work.head(window_size)["id_modele"])


def _filter_df_by_model_ids(df: pd.DataFrame, allowed_ids: set[int] | None) -> pd.DataFrame:
    if allowed_ids is None or df.empty:
        return df
    return df[df["id_modele"].isin(allowed_ids)].copy()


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


def _build_scenario_matrix_dataframe(
    df_matrix: pd.DataFrame,
    color_map: Mapping[str, str] | None = None,
) -> tuple[pd.DataFrame, list[int]]:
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
        fb_color = get_provider_color(editeur, color_map=color_map)
        row_dict: dict[str, str] = {
            "Logo": get_provider_logo_uri(editeur, fallback_color=fb_color),
            "Modèle": m_lbl,
        }
        for s_lbl in scenarios_order:
            rec = lookup.get((m_lbl, s_lbl))
            nb_runs = int(rec["nb_runs"]) if rec is not None and pd.notna(rec.get("nb_runs")) else 0
            if rec is None or nb_runs == 0:
                row_dict[s_lbl] = "-"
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


def _escape_latex(val: Any) -> str:
    """Échappe les caractères spéciaux LaTeX et supprime tout tiret cadratin ou demi-cadratin."""
    if val is None or pd.isna(val):
        return "-"
    txt = str(val).replace("\u2014", "-").replace("\u2013", "-").strip()
    if not txt:
        return "-"
    return (
        txt.replace("&", "\\&")
        .replace("%", "\\%")
        .replace("$", "\\$")
        .replace("#", "\\#")
        .replace("_", "\\_")
    )


def _build_leaderboard_latex(lb_view: pd.DataFrame, benchmark_label: str = "Tous les scénarios uniques") -> str:
    """Génère le tableau LaTeX booktabs du Leaderboard comparatif des modèles."""
    headers = [
        "Rang",
        "Modèle",
        "Mode",
        "Runs",
        "VP / FP / FN",
        "Précision",
        "Rappel",
        "Score F1",
        "Coût",
        "Confirmées",
        "Latence",
    ]
    col_keys = [
        "Rang",
        "Modèle",
        "Mode",
        "Runs",
        "VP / FP / FN",
        "Précision",
        "Rappel",
        "Score F1",
        "Coût",
        "Confirmées",
        "Latence",
    ]
    align = "lllrrrrrrrr"
    lines = [
        "\\begin{table}[H]",
        "\\centering",
        "\\footnotesize",
        f"\\begin{{tabular}}{{{align}}}",
        "\\toprule",
        " & ".join(_escape_latex(h) for h in headers) + " \\\\",
        "\\midrule",
    ]
    if lb_view.empty:
        lines.append("\\multicolumn{11}{c}{Aucun modèle disponible pour le périmètre sélectionné.} \\\\")
    else:
        for _, row in lb_view.iterrows():
            cells = [_escape_latex(row.get(k, "-")) for k in col_keys]
            lines.append(" & ".join(cells) + " \\\\")
    lines.extend(
        [
            "\\bottomrule",
            "\\end{tabular}",
            f"\\caption{{Leaderboard comparatif des modèles ({_escape_latex(benchmark_label)})}}",
            "\\label{tab:export_leaderboard}",
            "\\end{table}",
        ]
    )
    return "\n".join(lines)


def _build_scenario_matrix_latex(matrix_table_df: pd.DataFrame) -> str:
    """Génère le tableau LaTeX booktabs de la Matrice détaillée Modèle x Scénario : Score F1."""
    scen_cols = [c for c in matrix_table_df.columns if c not in ("Logo", "Modèle")]
    has_finished_data = False
    if not matrix_table_df.empty and scen_cols:
        for _, row in matrix_table_df.iterrows():
            for sc in scen_cols:
                cell_val = str(row.get(sc, "-")).replace("\u2014", "-").strip()
                if cell_val and cell_val != "-":
                    has_finished_data = True
                    break
            if has_finished_data:
                break

    if matrix_table_df.empty or not scen_cols or not has_finished_data:
        return "\n".join(
            [
                "\\begin{table}[H]",
                "\\centering",
                "\\footnotesize",
                "\\begin{tabular}{ll}",
                "\\toprule",
                "Modèle & Scénarios actifs \\\\",
                "\\midrule",
                "\\multicolumn{2}{c}{Aucun run terminé pour les scénarios sélectionnés.} \\\\",
                "\\bottomrule",
                "\\end{tabular}",
                "\\caption{Matrice détaillée Modèle x Scénario : Score F1 et contrôle FP}",
                "\\label{tab:export_scenario_matrix}",
                "\\end{table}",
            ]
        )

    cols = ["Modèle", *scen_cols]
    align = "l" + "r" * len(scen_cols)
    lines = [
        "\\begin{table}[H]",
        "\\centering",
        "\\footnotesize",
        f"\\begin{{tabular}}{{{align}}}",
        "\\toprule",
        " & ".join(_escape_latex(c) for c in cols) + " \\\\",
        "\\midrule",
    ]
    for _, row in matrix_table_df.iterrows():
        cells = [_escape_latex(row.get(c, "-")) for c in cols]
        lines.append(" & ".join(cells) + " \\\\")
    lines.extend(
        [
            "\\bottomrule",
            "\\end{tabular}",
            "\\caption{Matrice détaillée Modèle x Scénario : Score F1 et contrôle FP}",
            "\\label{tab:export_scenario_matrix}",
            "\\end{table}",
        ]
    )
    return "\n".join(lines)


def _build_executions_journal_latex(df_exec: pd.DataFrame) -> str:
    """Génère le tableau LaTeX booktabs du Journal détaillé des exécutions et contrôle FP (RG-08)."""
    headers = [
        "ID / Date",
        "Modèle",
        "Scénario",
        "Statut",
        "VP",
        "FP",
        "FN",
        "Score F1",
        "Confirmées / Contrôle FP",
        "Coût USD",
        "Latence",
    ]
    align = "llllrrrrlrr"
    lines = [
        "\\begin{table}[H]",
        "\\centering",
        "\\footnotesize",
        f"\\begin{{tabular}}{{{align}}}",
        "\\toprule",
        " & ".join(_escape_latex(h) for h in headers) + " \\\\",
        "\\midrule",
    ]
    if df_exec.empty:
        lines.append("\\multicolumn{11}{c}{Aucune exécution enregistrée pour le périmètre sélectionné.} \\\\")
    else:
        for _, r in df_exec.iterrows():
            statut = str(r.get("statut") or "")
            is_done = statut == "terminee"
            nb_att = int(float(r["nb_attendus"])) if pd.notna(r.get("nb_attendus")) else 0
            debut_val = r.get("date_heure_debut")
            debut_str = (
                pd.Timestamp(debut_val).strftime("%Y-%m-%d %H:%M")
                if pd.notna(debut_val)
                else "-"
            )
            id_date_str = f"#{int(r['id_execution'])} ({debut_str})"
            modele_str = f"{r['nom_modele']} {r['modele_version']}"
            scen_str = f"{r['scenario_nom']} v{r['scenario_version']}"
            vp_str = _fmt_int_or_dash(r.get("vp")) if is_done else "-"
            fp_str = _fmt_int_or_dash(r.get("fp")) if is_done else "-"
            fn_str = _fmt_int_or_dash(r.get("fn")) if is_done else "-"
            if is_done and nb_att == 0 and pd.isna(r.get("f1_score")):
                f1_str = "N/A (contrôle)"
            elif is_done:
                f1_str = _fmt_pct(r.get("f1_score"))
            else:
                f1_str = "-"

            nb_conf = _fmt_int_or_dash(r.get("nb_detections_confirmees"))
            nb_tot = _fmt_int_or_dash(r.get("nb_detections_totales"))
            nb_fp_conf = int(float(r.get("nb_fp_confirmes") or 0)) if pd.notna(r.get("nb_fp_confirmes")) else 0
            if not is_done:
                rg08_str = "-"
            elif nb_att == 0:
                rg08_str = f"{nb_conf}/{nb_tot} (Contrôle: {fp_str} FP)"
            else:
                rg08_str = f"{nb_conf}/{nb_tot} (FP conf.: {nb_fp_conf})"

            cost_str = _fmt_usd(r.get("cout_total_usd"))
            duree_val = r.get("duree_secondes")
            lat_str = f"{float(duree_val):.0f}s" if pd.notna(duree_val) else "-"

            row_cells = [
                id_date_str,
                modele_str,
                scen_str,
                statut,
                vp_str,
                fp_str,
                fn_str,
                f1_str,
                rg08_str,
                cost_str,
                lat_str,
            ]
            lines.append(" & ".join(_escape_latex(c) for c in row_cells) + " \\\\")
    lines.extend(
        [
            "\\bottomrule",
            "\\end{tabular}",
            "\\caption{Journal détaillé des exécutions et contrôle FP}",
            "\\label{tab:export_executions_journal}",
            "\\end{table}",
        ]
    )
    return "\n".join(lines)


def _build_all_tables_latex(
    lb_view: pd.DataFrame,
    matrix_table_df: pd.DataFrame,
    df_exec: pd.DataFrame,
    benchmark_label: str = "Tous les scénarios uniques",
) -> str:
    """Assemble les 3 tableaux LaTeX complets (Leaderboard, Matrice Scénarios, Journal Exécutions)."""
    parts = [
        "% Export LaTeX dynamique Eval-IoT (3 tableaux complets - booktabs)",
        _build_leaderboard_latex(lb_view, benchmark_label=benchmark_label),
        "",
        _build_scenario_matrix_latex(matrix_table_df),
        "",
        _build_executions_journal_latex(df_exec),
    ]
    return "\n".join(parts) + "\n"


_SUPPORTS_DEFERRED_DOWNLOAD = "callable" in (st.download_button.__doc__ or "").lower()


def _on_toggle_focus_zoom() -> None:
    """Bascule le mode Focus voisins en 1 seul rerun Streamlit (Opt. 6)."""
    st.session_state["focus_zoom_neighbors"] = not bool(
        st.session_state.get("focus_zoom_neighbors", False)
    )


def _on_reset_focus_banner() -> None:
    """Réinitialise le Focus comparatif en 1 seul rerun Streamlit (Opt. 6)."""
    st.session_state["focus_zoom_neighbors"] = False
    st.session_state["_reset_focus_only"] = True


@st.fragment
def _render_pareto_chart_fragment(
    df_bench_all: pd.DataFrame,
    bench_eval: pd.DataFrame,
    cost_col_check: str,
    include_failed_cost: bool,
    zoom_active: bool,
    focus_set: set[int] | None,
    provider_color_map: Mapping[str, str],
) -> None:
    """Isole le toggle Échelle logarithmique (Coût X) et le graphique Pareto : basculer l'axe X ne met à jour que ce graphe."""
    log_x = st.toggle(
        "Échelle logarithmique (Coût X)",
        value=True,
        key="kpi_pareto_log_x",
    )

    if zoom_active and focus_set:
        if not bench_eval.empty:
            p_cost = pd.to_numeric(bench_eval[cost_col_check], errors="coerce")
            p_x = p_cost.clip(lower=0.05).map(math.log10) if log_x else p_cost
            p_y = pd.to_numeric(bench_eval["f1_global"], errors="coerce") * 100.0
            pareto_ids: set[int] | None = _select_chart_neighbors_2d(
                bench_eval, focus_set, p_x, p_y
            )
        else:
            pareto_ids = set(focus_set)
    else:
        pareto_ids = None

    fig_pareto = build_pareto_f1_cost_chart(
        _filter_df_by_model_ids(df_bench_all, pareto_ids),
        include_failed_cost=include_failed_cost,
        log_x=log_x,
        focus_model_ids=focus_set,
        provider_color_map=provider_color_map,
    )
    st.session_state["_kpi_latest_fig_pareto"] = fig_pareto
    _render_selectable_model_chart(fig_pareto, "pareto_chart", PLOTLY_PARETO_CONFIG)


@st.fragment
def _render_exports_fragment(
    export_figs_before_pareto: list[tuple[str, Any]],
    export_figs_after_pareto: list[tuple[str, Any]],
    has_pareto_context: bool,
    filter_sig_base: tuple[Any, ...],
    lb_view: pd.DataFrame,
    matrix_table_df: pd.DataFrame,
    df_exec: pd.DataFrame,
    benchmark_label: str,
) -> None:
    """Isole la section Exports & Ressources (ZIP PNG batch Kaleido + LaTeX différé) dans un @st.fragment (Opt. 6)."""
    with st.expander("Exports & Ressources (PNG & LaTeX)", expanded=False):
        ex_c1, ex_c2 = st.columns(2)
        with ex_c1:
            current_log_x = bool(st.session_state.get("kpi_pareto_log_x", True))
            latest_pareto = st.session_state.get("_kpi_latest_fig_pareto") if has_pareto_context else None
            candidate_export_figs: list[tuple[str, Any]] = [
                *export_figs_before_pareto,
                ("fig_pareto_f1_cost.png", latest_pareto),
                *export_figs_after_pareto,
            ]
            export_figs = [
                (fname, fig)
                for fname, fig in candidate_export_figs
                if is_exportable_figure(fig)
            ]

            filter_sig = (
                *filter_sig_base,
                current_log_x,
                tuple(fname for fname, _ in export_figs),
            )
            if st.session_state.get("_export_zip_sig") != filter_sig:
                st.session_state.pop("_export_zip_bytes", None)
                st.session_state.pop("_export_zip_names", None)
                st.session_state["_export_zip_sig"] = filter_sig

            if not export_figs:
                st.info("Aucune figure exportable pour le périmètre sélectionné.")
            else:
                if st.button(
                    ":material/folder_zip: Préparer l'archive ZIP (figures HD)",
                    type="primary",
                    width="stretch",
                ):
                    zip_errors: list[str] = []
                    with st.spinner("Génération de l'archive ZIP des figures PNG HD en mémoire..."):
                        zip_bytes, zip_names = build_figures_zip_bytes(export_figs, errors_out=zip_errors)
                    if zip_bytes and zip_names:
                        st.session_state["_export_zip_bytes"] = zip_bytes
                        st.session_state["_export_zip_names"] = zip_names
                    else:
                        st.session_state.pop("_export_zip_bytes", None)
                        st.session_state.pop("_export_zip_names", None)
                        if zip_errors:
                            st.error(
                                "Échec du rendu PNG (Kaleido/Chromium requis) : "
                                + zip_errors[0]
                            )
                        else:
                            st.info("Aucune figure exportable pour le périmètre sélectionné.")

                ready_zip_bytes = st.session_state.get("_export_zip_bytes")
                ready_zip_names = st.session_state.get("_export_zip_names") or []
                if ready_zip_bytes and ready_zip_names:
                    st.download_button(
                        f":material/download: Télécharger eval_iot_figures_hd.zip ({len(ready_zip_names)} figures)",
                        data=ready_zip_bytes,
                        file_name="eval_iot_figures_hd.zip",
                        mime="application/zip",
                        on_click="ignore",
                        width="stretch",
                    )

        with ex_c2:
            def _build_latex_bytes() -> bytes:
                return _build_all_tables_latex(
                    lb_view=lb_view,
                    matrix_table_df=matrix_table_df,
                    df_exec=df_exec,
                    benchmark_label=benchmark_label,
                ).encode("utf-8")

            latex_data: Any = _build_latex_bytes if _SUPPORTS_DEFERRED_DOWNLOAD else _build_latex_bytes()
            st.download_button(
                ":material/description: Télécharger eval_iot_tableaux.tex",
                data=latex_data,
                file_name="eval_iot_tableaux.tex",
                mime="text/plain",
                on_click="ignore",
                width="stretch",
            )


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
    df_exec = fetch_execution_kpis(
        id_benchmark=id_benchmark,
        id_modeles=focus_tuple,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
    )
    # Opt. 6 : agrégation synthétique calculée en mémoire depuis df_exec (évite 1 requête SQL redondante)
    summary = compute_summary_kpis_from_exec_df(df_exec)

    if df_bench_all.empty or df_bench_all["nb_executions_terminees"].fillna(0).sum() == 0:
        st.info(
            "Aucune exécution terminée pour ce périmètre de filtrage. "
            "Ajustez les filtres latéraux ou importez des données dans l'onglet Ajout de données."
        )
        if df_bench_all.empty:
            return

    ranks_map, total_ranked = _compute_model_ranks(df_bench_all)
    active_editors: list[str] = []
    if not df_bench_all.empty and "editeur" in df_bench_all.columns:
        active_editors.extend(df_bench_all["editeur"].dropna().astype(str).tolist())
    if not df_exec.empty and "editeur" in df_exec.columns:
        active_editors.extend(df_exec["editeur"].dropna().astype(str).tolist())
    provider_color_map = build_provider_color_map(active_editors)

    nb_term = int(summary.get("nb_terminees") or 0)
    nb_fail = int(summary.get("nb_echouees") or 0)
    nb_run = int(summary.get("nb_en_cours") or 0)
    focus_has_zero_exec = bool(focus_set) and (nb_term + nb_fail + nb_run == 0)

    # Construction de la bannière de fiches modèles (Focus comparatif) et du badge de classement
    rank_badge_str = "Micro-moyenne"
    zoom_active = False
    zoom_model_ids: set[int] | None = None
    if not focus_set:
        st.session_state["focus_zoom_neighbors"] = False
    else:
        focus_rows = df_bench_all[df_bench_all["id_modele"].isin(focus_set)]
        focus_cards: list[dict[str, str]] = []
        for _, f_row in focus_rows.iterrows():
            mid = int(f_row["id_modele"])
            ed_str = str(f_row["editeur"])
            lbl = f"{f_row['nom_modele']} {f_row['modele_version']}"
            rk = ranks_map.get(mid)
            rk_str = f"#{rk} / {total_ranked}" if rk is not None else f"N/C / {total_ranked}"
            focus_cards.append(
                {
                    "label": lbl,
                    "editeur": ed_str,
                    "color": get_provider_color(ed_str, color_map=provider_color_map),
                    "rank": rk_str,
                    "f1": _fmt_pct(f_row.get("f1_global"), empty="N/A"),
                }
            )

        zoom_active = bool(st.session_state.get("focus_zoom_neighbors", False))
        if zoom_active:
            zoom_btn_label = "Vue complète"
        elif len(focus_set) == 1:
            zoom_btn_label = "Focus voisins"
        else:
            zoom_btn_label = "Isoler la sélection"

        fb_col1, fb_col2, fb_col3 = st.columns([0.66, 0.17, 0.17], vertical_alignment="center")
        with fb_col1:
            render_focus_model_banner(focus_cards, color_map=provider_color_map)
        with fb_col2:
            st.button(
                zoom_btn_label,
                key="toggle_focus_zoom_btn",
                type="primary" if zoom_active else "secondary",
                width="stretch",
                on_click=_on_toggle_focus_zoom,
                help=(
                    "Affiche pour chaque graphique uniquement les 6 modèles les plus proches du modèle ciblé "
                    "selon l'indicateur propre à ce graphique (Score F1, latence, coût, distance 2D sur les nuages de points, "
                    "volume de détections ou tarif). Les tableaux (Leaderboard et Matrice) restent complets."
                ),
            )
        with fb_col3:
            st.button(
                "× Réinitialiser le focus",
                key="reset_focus_banner_btn",
                width="stretch",
                on_click=_on_reset_focus_banner,
            )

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

        st.markdown('<div style="height:0.85rem;"></div>', unsafe_allow_html=True)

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
            "Confirmées",
            taux_conf_str,
            subtitle="Preuves acceptées (hors F1)",
            badge=f"{total_conf}/{total_det} détections",
            badge_tone="purple",
        )

    # 2. Bandeau supérieur de 2 ou 3 cartes graphiques côte à côte (masque Coût total en mode local)
    fig_top_f1 = fig_top_lat = fig_top_cost = None
    cost_col_check = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    if not df_bench_all.empty and mode_utilisation != "local":
        bench_scope = df_bench_all[df_bench_all["id_modele"].isin(focus_set)] if focus_set else df_bench_all
        show_top_cost = float(pd.to_numeric(bench_scope[cost_col_check], errors="coerce").fillna(0.0).sum()) > 0.0
    else:
        show_top_cost = False

    if not focus_has_zero_exec:
        top_title = (
            "Synthèse visuelle comparative : Score F1, Latence & Coût"
            if show_top_cost
            else "Synthèse visuelle comparative : Score F1 & Latence"
        )
        render_section_title(top_title, icon="bar_chart")
        bench_eval = (
            df_bench_all[df_bench_all["nb_executions_terminees"].fillna(0) > 0]
            if not df_bench_all.empty
            else df_bench_all
        )
        if zoom_active and focus_set:
            f1_ids = _select_chart_neighbors_1d(bench_eval, focus_set, "f1_global", ascending=False)
            lat_ids = _select_chart_neighbors_1d(bench_eval, focus_set, "duree_moyenne_secondes", ascending=True)
            cost_ids = _select_chart_neighbors_1d(bench_eval, focus_set, cost_col_check, ascending=True)
        else:
            f1_ids = lat_ids = cost_ids = None

        fig_top_f1 = build_top_f1_bar_chart(
            _filter_df_by_model_ids(df_bench_all, f1_ids),
            focus_model_ids=focus_set,
            provider_color_map=provider_color_map,
        )
        fig_top_lat = build_top_latency_bar_chart(
            _filter_df_by_model_ids(df_bench_all, lat_ids),
            focus_model_ids=focus_set,
            provider_color_map=provider_color_map,
        )
        if show_top_cost:
            fig_top_cost = build_top_cost_bar_chart(
                _filter_df_by_model_ids(df_bench_all, cost_ids),
                include_failed_cost=include_failed_cost,
                focus_model_ids=focus_set,
                provider_color_map=provider_color_map,
            )
            top_c1, top_c2, top_c3 = st.columns(3)
            with top_c1:
                _render_selectable_model_chart(fig_top_f1, "top_f1_chart", PLOTLY_CONFIG)
            with top_c2:
                _render_selectable_model_chart(fig_top_lat, "top_lat_chart", PLOTLY_CONFIG)
            with top_c3:
                _render_selectable_model_chart(fig_top_cost, "top_cost_chart", PLOTLY_CONFIG)
        else:
            top_c1, top_c2 = st.columns(2)
            with top_c1:
                _render_selectable_model_chart(fig_top_f1, "top_f1_chart", PLOTLY_CONFIG)
            with top_c2:
                _render_selectable_model_chart(fig_top_lat, "top_lat_chart", PLOTLY_CONFIG)

    # 3. Leaderboard comparatif compact en un seul bloc (toujours complet pour permettre le défilement)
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
        rk_str = f"#{ranks_map[mid]}/{total_ranked}" if mid in ranks_map else "-"
        dur_val = r["duree_moyenne_secondes"]
        dur_str = f"{float(dur_val):.0f}s" if (has_runs and pd.notna(dur_val)) else "-"
        cost_val = r[cost_col]
        cost_str = f"${float(cost_val):.4f}" if (has_runs or nb_e > 0) and pd.notna(cost_val) else "-"
        conf_val = r["taux_confirmation_pct"]
        conf_str = f"{float(conf_val):.1f}%" if (has_runs and pd.notna(conf_val)) else "-"

        ed_str = str(r["editeur"])
        lb_rows.append(
            {
                "Logo": get_provider_logo_uri(
                    ed_str,
                    fallback_color=get_provider_color(ed_str, color_map=provider_color_map),
                ),
                "Rang": rk_str,
                "Modèle": f"{r['nom_modele']} {r['modele_version']}",
                "Mode": str(r["mode_utilisation"]),
                "Runs": f"{nb_t} ({nb_e} éch.)" if nb_e > 0 else str(nb_t),
                "VP / FP / FN": (
                    f"{_fmt_int_or_dash(r['total_vp'])} / {_fmt_int_or_dash(r['total_fp'])} / {_fmt_int_or_dash(r['total_fn'])}"
                    if has_runs
                    else "-"
                ),
                "Précision": _fmt_pct(r["precision_globale"]) if has_runs else "-",
                "Rappel": _fmt_pct(r["rappel_global"]) if has_runs else "-",
                "Score F1": _fmt_pct(r["f1_global"]) if has_runs else "-",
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

    fig_prf1 = fig_heatmap = fig_latency = fig_rg08 = fig_costs = fig_tariffs = None
    df_matrix_all = fetch_scenario_matrix_kpis(
        id_benchmark=id_benchmark,
        id_modeles=None,
        mode_utilisation=mode_utilisation,
        difficultes=difficultes,
        id_scenarios=id_scenarios,
        include_zero_exec=include_zero_exec,
    )
    matrix_table_df, matrix_model_ids = _build_scenario_matrix_dataframe(
        df_matrix_all,
        color_map=provider_color_map,
    )
    show_cost_breakdown = False
    show_tariff_history = False

    if focus_has_zero_exec:
        st.session_state.pop("_kpi_latest_fig_pareto", None)

    if not focus_has_zero_exec:
        # 4. Analyses détaillées : Frontière de Pareto, Précision/Rappel/F1, Heatmap Scénarios & Latence
        render_section_title("Analyses détaillées & Frontière de Pareto", icon="sliders")
        df_rg08_all = fetch_detection_rg08_breakdown(
            id_benchmark=id_benchmark,
            id_modeles=None,
            mode_utilisation=mode_utilisation,
            difficultes=difficultes,
            id_scenarios=id_scenarios,
        )
        # Opt. 6 : ne pas requêter l'historique tarifaire API lorsque le filtre est sur 'local'
        df_tariffs_all = (
            fetch_tariff_history_series(id_modeles=None)
            if mode_utilisation != "local"
            else pd.DataFrame()
        )

        bench_eval = (
            df_bench_all[df_bench_all["nb_executions_terminees"].fillna(0) > 0].copy()
            if not df_bench_all.empty
            else df_bench_all
        )
        if zoom_active and focus_set:
            if not bench_eval.empty:
                lat_2d_x = pd.to_numeric(bench_eval["duree_moyenne_secondes"], errors="coerce") / 60.0
                lat_2d_y = pd.to_numeric(bench_eval["f1_global"], errors="coerce") * 100.0
                latency_2d_ids = _select_chart_neighbors_2d(bench_eval, focus_set, lat_2d_x, lat_2d_y)
                prf1_ids = _select_chart_neighbors_1d(bench_eval, focus_set, "f1_global", ascending=False)
            else:
                latency_2d_ids = prf1_ids = set(focus_set)

            # Heatmap : voisins selon le score F1 moyen sur les scénarios actifs
            if not df_matrix_all.empty:
                m_avg = df_matrix_all.copy()
                m_avg["f1_score"] = pd.to_numeric(m_avg["f1_score"], errors="coerce")
                m_avg = m_avg.groupby("id_modele", as_index=False)["f1_score"].mean()
                heatmap_ids = _select_chart_neighbors_1d(m_avg, focus_set, "f1_score", ascending=True)
            else:
                heatmap_ids = set(focus_set)

            # RG-08 : voisins selon le volume brut total de détections
            rg08_ids = _select_chart_neighbors_1d(df_rg08_all, focus_set, "total_brut", ascending=False)

            # Coûts API RG-05 : voisins selon le budget cumulé
            if not df_tariffs_all.empty:
                t_work = df_tariffs_all.copy()
                t_work["cout_total_usd"] = pd.to_numeric(t_work["cout_total_usd"], errors="coerce").fillna(0.0)
                t_budget = t_work.groupby("id_modele", as_index=False)["cout_total_usd"].sum()
                costs_ids = _select_chart_neighbors_1d(t_budget, focus_set, "cout_total_usd", ascending=False)

                api_t = df_tariffs_all[df_tariffs_all["mode_utilisation"] == "API"].copy()
                if not api_t.empty:
                    api_t["tarif_in"] = pd.to_numeric(api_t["tarif_input_hors_cache_historique"], errors="coerce")
                    api_avg = api_t.groupby("id_modele", as_index=False)["tarif_in"].mean()
                    tariffs_ids = _select_chart_neighbors_1d(api_avg, focus_set, "tarif_in", ascending=True)
                else:
                    tariffs_ids = set(focus_set)
            else:
                costs_ids = tariffs_ids = set(focus_set)
        else:
            prf1_ids = heatmap_ids = latency_2d_ids = rg08_ids = costs_ids = tariffs_ids = None

        df_matrix_chart = _filter_df_by_model_ids(df_matrix_all, heatmap_ids)
        df_rg08_chart = _filter_df_by_model_ids(df_rg08_all, rg08_ids)
        df_costs_chart = _filter_df_by_model_ids(df_tariffs_all, costs_ids)
        df_tariffs_chart = _filter_df_by_model_ids(df_tariffs_all, tariffs_ids)

        fig_prf1 = build_prf1_grouped_chart(
            _filter_df_by_model_ids(df_bench_all, prf1_ids),
            focus_model_ids=focus_set,
        )
        fig_heatmap = build_scenario_heatmap_chart(df_matrix_chart, focus_model_ids=focus_set)
        fig_latency = build_f1_vs_latency_chart(
            _filter_df_by_model_ids(df_bench_all, latency_2d_ids),
            focus_model_ids=focus_set,
            provider_color_map=provider_color_map,
        )
        fig_rg08 = build_rg08_proofs_chart(df_rg08_chart, focus_model_ids=focus_set)
        fig_costs = build_cost_breakdown_chart(df_costs_chart, focus_model_ids=focus_set) if mode_utilisation != "local" else None
        fig_tariffs = (
            build_tariff_history_chart(
                df_tariffs_chart,
                focus_model_ids=focus_set,
                provider_color_map=provider_color_map,
            )
            if mode_utilisation != "local"
            else None
        )

        r1_c1, r1_c2 = st.columns(2)
        with r1_c1:
            _render_pareto_chart_fragment(
                df_bench_all=df_bench_all,
                bench_eval=bench_eval,
                cost_col_check=cost_col_check,
                include_failed_cost=include_failed_cost,
                zoom_active=zoom_active,
                focus_set=focus_set,
                provider_color_map=provider_color_map,
            )
        with r1_c2:
            # Aligne verticalement le sommet du graphique P/R/F1 avec celui du graphique Pareto (hauteur du toggle)
            st.markdown('<div style="height:2.4rem;"></div>', unsafe_allow_html=True)
            _render_selectable_model_chart(fig_prf1, "prf1_chart", PLOTLY_CONFIG)

        n_scen_mat = int(df_matrix_chart["id_scenario"].nunique()) if not df_matrix_chart.empty else 0
        n_mod_mat = int(df_matrix_chart["id_modele"].nunique()) if not df_matrix_chart.empty else 0
        if n_scen_mat > 6 or n_mod_mat > 9:
            st.plotly_chart(fig_heatmap, width="stretch", theme=None, config=PLOTLY_CONFIG, key="heatmap_chart")
            _render_selectable_model_chart(fig_latency, "latency_chart", PLOTLY_CONFIG)
        else:
            r2_c1, r2_c2 = st.columns(2)
            with r2_c1:
                st.plotly_chart(fig_heatmap, width="stretch", theme=None, config=PLOTLY_CONFIG, key="heatmap_chart")
            with r2_c2:
                _render_selectable_model_chart(fig_latency, "latency_chart", PLOTLY_CONFIG)

        # Matrice de scénarios tabulaire en lecture seule avec mise en valeur Focus comparatif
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

        # 5. Fiabilité des détections & Coûts API (masquage automatique des coûts en mode local)
        show_cost_breakdown = _has_focused_cost_data(df_costs_chart, focus_set, mode_utilisation=mode_utilisation)
        show_tariff_history = _has_focused_tariff_history(df_tariffs_chart, focus_set, mode_utilisation=mode_utilisation)

        render_section_title(
            "Fiabilité des détections & Coûts API",
            icon="check_circle",
            help_text=(
                "Les preuves validées mesurent la fiabilité opérationnelle sans modifier le score F1. "
                "Chaque exécution conserve le tarif en vigueur à sa date."
            ),
        )
        if show_cost_breakdown:
            r3_c1, r3_c2 = st.columns(2)
            with r3_c1:
                _render_selectable_model_chart(fig_rg08, "rg08_chart", PLOTLY_CONFIG)
            with r3_c2:
                _render_selectable_model_chart(fig_costs, "costs_chart", PLOTLY_CONFIG)
        else:
            _render_selectable_model_chart(fig_rg08, "rg08_chart", PLOTLY_CONFIG)

        if show_tariff_history:
            st.plotly_chart(fig_tariffs, width="stretch", theme=None, config=PLOTLY_CONFIG, key="tariffs_chart")

    # 6. Historique des exécutions en lecture seule (st.dataframe)
    render_section_title("Historique des exécutions", icon="database")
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
                else "-"
            )
            duree_val = r["duree_secondes"]
            duree_str = f"{float(duree_val):.0f} s" if pd.notna(duree_val) else "-"
            rappel_str = (
                "N/A"
                if (is_done and nb_att == 0)
                else (_fmt_pct(r["rappel_score"]) if is_done else "-")
            )
            conf_str = (
                f"{_fmt_int_or_dash(r['nb_detections_confirmees'])}/{_fmt_int_or_dash(r['nb_detections_totales'])}"
                if is_done
                else "-"
            )
            ed_exec = str(r["editeur"])
            exec_rows.append(
                {
                    "Logo": get_provider_logo_uri(
                        ed_exec,
                        fallback_color=get_provider_color(ed_exec, color_map=provider_color_map),
                    ),
                    "ID": int(r["id_execution"]),
                    "Début": debut_str,
                    "Modèle": f"{r['nom_modele']} {r['modele_version']}",
                    "Scénario": f"{r['scenario_nom']} v{r['scenario_version']}",
                    "Difficulté": str(r["difficulte"]),
                    "Statut": statut,
                    "Durée": duree_str,
                    "VP": _fmt_int_or_dash(r["vp"]) if is_done else "-",
                    "FP": _fmt_int_or_dash(r["fp"]) if is_done else "-",
                    "FN": _fmt_int_or_dash(r["fn"]) if is_done else "-",
                    "Précision": _fmt_pct(r["precision_score"]) if is_done else "-",
                    "Rappel": rappel_str,
                    "Score F1": _fmt_pct(r["f1_score"]) if is_done else "-",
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
        "Exécutions échouées ou en cours exclues des moyennes globales ; "
        "« N/A » indique un scénario sécurisé sans faille attendue."
    )

    # 7. Boutons d'export discrets tout en bas de la page (isolés en @st.fragment, Opt. 6)
    _render_exports_fragment(
        export_figs_before_pareto=[
            ("fig_top_f1.png", fig_top_f1),
            ("fig_top_latency.png", fig_top_lat),
            ("fig_top_cost.png", fig_top_cost),
        ],
        export_figs_after_pareto=[
            ("fig_prf1_grouped.png", fig_prf1),
            ("fig_heatmap_scenarios.png", fig_heatmap),
            ("fig_f1_latency.png", fig_latency),
            ("fig_proofs_rg08.png", fig_rg08),
            ("fig_cost_breakdown.png", fig_costs if (mode_utilisation != "local" and show_cost_breakdown) else None),
            ("fig_tariff_history.png", fig_tariffs if (mode_utilisation != "local" and show_tariff_history) else None),
        ],
        has_pareto_context=not focus_has_zero_exec,
        filter_sig_base=(
            id_benchmark,
            tuple(sorted(focus_set)) if focus_set else (),
            bool(zoom_active),
            mode_utilisation,
            tuple(difficultes) if difficultes else (),
            tuple(id_scenarios) if id_scenarios else (),
            include_zero_exec,
            include_failed_cost,
        ),
        lb_view=lb_view,
        matrix_table_df=matrix_table_df,
        df_exec=df_exec,
        benchmark_label=benchmark_label,
    )
