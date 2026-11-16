"""Fabrique de graphiques Plotly en thème clair Artificial Analysis (plotly_white) + export PNG."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import pandas as pd
import plotly.graph_objects as go

from src.ui.theme import AA_PALETTE, AA_TOKENS, MONO_STACK, get_provider_color

PLOTLY_CONFIG: dict[str, Any] = {
    "displayModeBar": False,
    "responsive": True,
}


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    return int(float(val))


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or pd.isna(val):
        return default
    return float(val)


def _add_empty_annotation(fig: go.Figure, message: str = "Aucune donnée disponible pour ce filtre") -> go.Figure:
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=13, color="#4A4A4A", family="Inter, sans-serif"),
    )
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig


def apply_aa_layout(
    fig: go.Figure,
    title: str = "",
    height: int = 450,
    show_legend: bool = True,
    xaxis_title: str = "",
    yaxis_title: str = "",
) -> go.Figure:
    """Applique la charte visuelle claire Artificial Analysis (plotly_white) à une figure Plotly."""
    fig.update_layout(
        template="plotly_white",
        colorway=AA_PALETTE,
        title=dict(
            text=title,
            font=dict(size=14, color="#000000", family="Inter, sans-serif"),
            x=0.0,
            xanchor="left",
            y=0.96,
            yanchor="top",
        )
        if title
        else None,
        height=height,
        margin=dict(
            l=52,
            r=24,
            t=52 if title else 28,
            b=98 if show_legend else 58,
        ),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color="#000000", family="Inter, sans-serif", size=12),
        showlegend=show_legend,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.25,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255, 255, 255, 0)",
            borderwidth=0,
            font=dict(size=11, color="#000000", family="Inter, sans-serif"),
        ),
        hoverlabel=dict(
            bgcolor="#FFFFFF",
            bordercolor="#D9D9D9",
            font=dict(color="#000000", family=MONO_STACK, size=12),
        ),
    )
    fig.update_xaxes(
        title_text=xaxis_title,
        automargin=True,
        showgrid=True,
        gridcolor="#E7E7E7",
        griddash="dot",
        zeroline=False,
        showline=True,
        linecolor="#D9D9D9",
        tickfont=dict(color="#000000", family=MONO_STACK, size=11),
        title_font=dict(color="#000000", size=12),
    )
    fig.update_yaxes(
        title_text=yaxis_title,
        automargin=True,
        showgrid=True,
        gridcolor="#E7E7E7",
        griddash="dot",
        zeroline=False,
        showline=True,
        linecolor="#D9D9D9",
        tickfont=dict(color="#000000", family=MONO_STACK, size=11),
        title_font=dict(color="#000000", size=12),
    )
    return fig


def _compute_pareto_frontier(df: pd.DataFrame, x_col: str, y_col: str) -> pd.DataFrame:
    """Calcule la frontière de Pareto (minimise coût X, maximise F1 Y)."""
    valid = df[[x_col, y_col]].dropna().sort_values([x_col, y_col], ascending=[True, False])
    frontier: list[tuple[float, float]] = []
    best_y = -1.0
    for _, row in valid.iterrows():
        x_val = float(row[x_col])
        y_val = float(row[y_col])
        if y_val > best_y:
            frontier.append((x_val, y_val))
            best_y = y_val
    return pd.DataFrame(frontier, columns=[x_col, y_col])


def build_pareto_f1_cost_chart(
    df_bench: pd.DataFrame,
    include_failed_cost: bool = False,
    log_x: bool = False,
) -> go.Figure:
    """Graphe 1 : Compromis Score F1 vs Coût Total USD (style Intelligence vs Price)."""
    fig = go.Figure()
    cost_col = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    if df_bench.empty:
        apply_aa_layout(fig, "Compromis Qualité / Coût (Score F1 vs Coût USD)", show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid[cost_col] = pd.to_numeric(valid[cost_col], errors="coerce")
    valid = valid.dropna(subset=["f1_global", cost_col])
    if valid.empty:
        apply_aa_layout(fig, "Compromis Qualité / Coût (Score F1 vs Coût USD)", show_legend=False)
        return _add_empty_annotation(fig)

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["modele_label"] = valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)
    valid["x_plot"] = valid[cost_col].clip(lower=0.001) if log_x else valid[cost_col]

    pareto = _compute_pareto_frontier(valid, "x_plot", "f1_pct")
    if len(pareto) >= 2:
        fig.add_trace(
            go.Scatter(
                x=pareto["x_plot"].astype(float).tolist(),
                y=pareto["f1_pct"].astype(float).tolist(),
                mode="lines",
                name="Frontière de Pareto",
                line=dict(color="#8842FD", width=2, dash="dash"),
                hoverinfo="skip",
            )
        )

    for editeur, group in valid.groupby("editeur", sort=False):
        symbols = ["diamond" if m == "local" else "circle" for m in group["mode_utilisation"]]
        sizes = [max(13, min(26, 10 + _safe_int(n) * 2)) for n in group["nb_executions_terminees"]]
        positions = []
        for _, r in group.iterrows():
            lbl = str(r["modele_label"])
            if "4o-mini" in lbl or "3-14b" in lbl:
                positions.append("bottom right")
            elif "Sonnet 4 " in lbl or lbl.endswith("Sonnet 4"):
                positions.append("bottom center")
            else:
                positions.append("top center")

        custom_rows = [
            [
                str(r["modele_label"]),
                str(r["mode_utilisation"]),
                _safe_float(r[cost_col]),
                _safe_float(r["precision_globale"]),
                _safe_float(r["rappel_global"]),
                _safe_int(r["nb_executions_terminees"]),
            ]
            for _, r in group.iterrows()
        ]
        fig.add_trace(
            go.Scatter(
                x=group["x_plot"].astype(float).tolist(),
                y=group["f1_pct"].astype(float).tolist(),
                mode="markers+text",
                name=str(editeur),
                text=group["modele_label"].astype(str).tolist(),
                textposition=positions,
                textfont=dict(size=10, color="#000000"),
                marker=dict(
                    size=sizes,
                    symbol=symbols,
                    color=get_provider_color(str(editeur)),
                    line=dict(width=1.5, color="#FFFFFF"),
                    opacity=0.94,
                ),
                customdata=custom_rows,
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "Score F1 : <b>%{y:.1f}%</b><br>"
                    "Coût total : <b>$%{customdata[2]:.4f}</b><br>"
                    "Précision : %{customdata[3]:.1%} · Rappel : %{customdata[4]:.1%}<br>"
                    "Exécutions terminées : %{customdata[5]}<extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Compromis Qualité / Coût (Score F1 vs Coût USD)",
        height=460,
        xaxis_title="Coût total USD" + (" (échelle log)" if log_x else ""),
        yaxis_title="Score F1 global (%)",
    )
    if log_x:
        fig.update_xaxes(type="log")
    else:
        max_x = float(valid["x_plot"].max() or 1.0)
        if max_x <= 0:
            max_x = 1.0
        fig.update_xaxes(range=[-max_x * 0.08, max_x * 1.16], tickprefix="$")
    fig.update_yaxes(range=[0, 110], ticksuffix="%")
    return fig


def build_prf1_grouped_chart(df_bench: pd.DataFrame) -> go.Figure:
    """Graphe 2 : Barres groupées Précision / Rappel / Score F1 par modèle."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Précision, Rappel et Score F1 (micro-moyenne)", show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid = valid.sort_values("f1_global", ascending=False, na_position="last")
    if valid.empty:
        apply_aa_layout(fig, "Précision, Rappel et Score F1 (micro-moyenne)", show_legend=False)
        return _add_empty_annotation(fig)

    labels = (valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)).tolist()
    series = [
        ("Précision", "precision_globale", "#8842FD"),
        ("Rappel", "rappel_global", "#004C43"),
        ("Score F1", "f1_global", "#000000"),
    ]
    for name, col, color in series:
        raw_series = pd.to_numeric(valid[col], errors="coerce")
        vals = (raw_series.fillna(0.0) * 100.0).astype(float).tolist()
        texts = [f"{v:.1f}%" if pd.notna(raw) else "N/A" for v, raw in zip(vals, raw_series)]
        fig.add_trace(
            go.Bar(
                name=name,
                x=labels,
                y=vals,
                marker=dict(color=color, line=dict(width=0)),
                text=texts,
                textposition="outside",
                textfont=dict(size=10, color="#000000", family=MONO_STACK),
                hovertemplate=f"<b>%{{x}}</b><br>{name} : <b>%{{y:.1f}}%</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Précision, Rappel et Score F1 (micro-moyenne)",
        height=460,
        xaxis_title="",
        yaxis_title="Score (%)",
    )
    fig.update_layout(barmode="group", bargap=0.22, bargroupgap=0.08)
    fig.update_yaxes(range=[0, 115], ticksuffix="%")
    return fig


def build_scenario_heatmap_chart(df_matrix: pd.DataFrame) -> go.Figure:
    """Graphe 3 : Heatmap Modèle x Scénario (F1 % ou FP sur scénario de contrôle)."""
    fig = go.Figure()
    if df_matrix.empty:
        apply_aa_layout(
            fig,
            "Matrice de performance par Scénario (F1 % & Contrôle FP)",
            show_legend=False,
        )
        return _add_empty_annotation(fig, "Aucune exécution terminée pour les scénarios sélectionnés")

    work = df_matrix.copy()
    work["f1_score"] = pd.to_numeric(work["f1_score"], errors="coerce")
    work["nb_attendus"] = pd.to_numeric(work["nb_attendus"], errors="coerce").fillna(0).astype(int)
    work["nb_runs"] = (
        pd.to_numeric(work["nb_runs"], errors="coerce").fillna(0).astype(int)
        if "nb_runs" in work.columns
        else 1
    )

    scenarios_order = (
        work[["id_scenario", "scenario_label", "nb_attendus"]]
        .drop_duplicates(subset=["id_scenario", "scenario_label"])
        .sort_values("id_scenario")
    )
    models_order = (
        work.groupby("modele_label", as_index=False)["f1_score"]
        .mean()
        .sort_values("f1_score", ascending=True, na_position="first")["modele_label"]
        .astype(str)
        .tolist()
    )

    x_labels = scenarios_order["scenario_label"].astype(str).tolist()
    z_vals: list[list[float]] = []
    hover_vals: list[list[str]] = []
    annotations: list[dict[str, Any]] = []

    lookup = {
        (str(row["modele_label"]), str(row["scenario_label"])): row
        for _, row in work.iterrows()
    }
    for m_lbl in models_order:
        z_row: list[float] = []
        h_row: list[str] = []
        for _, s_row in scenarios_order.iterrows():
            s_lbl = str(s_row["scenario_label"])
            rec = lookup.get((m_lbl, s_lbl))
            nb_runs = _safe_int(rec.get("nb_runs"), 0) if rec is not None else 0
            if rec is None or nb_runs == 0:
                z_val = 0.0
                cell_txt = "—"
                h_row.append(f"<b>{m_lbl}</b><br>{s_lbl}<br>Aucune exécution terminée")
            elif _safe_int(rec["nb_attendus"]) == 0:
                fp_n = _safe_int(rec["sum_fp"])
                z_val = 100.0 if fp_n == 0 else max(10.0, 50.0 - fp_n * 15.0)
                cell_txt = f"{fp_n} FP (Ctrl)"
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} (Contrôle sain)<br>"
                    f"Faux Positifs : <b>{fp_n}</b> · Rappel : NULL"
                )
            else:
                f1_pct = _safe_float(rec["f1_score"]) * 100.0
                z_val = f1_pct
                cell_txt = f"{f1_pct:.1f}%"
                vp_n = _safe_int(rec["sum_vp"])
                fp_n = _safe_int(rec["sum_fp"])
                fn_n = _safe_int(rec["sum_fn"])
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} ({rec['difficulte']})<br>"
                    f"Score F1 : <b>{f1_pct:.1f}%</b><br>"
                    f"VP={vp_n} · FP={fp_n} · FN={fn_n}"
                )
            z_row.append(float(z_val))
            annotations.append(
                dict(
                    x=s_lbl,
                    y=m_lbl,
                    xref="x",
                    yref="y",
                    text=f"<b>{cell_txt}</b>",
                    showarrow=False,
                    font=dict(
                        family=MONO_STACK,
                        size=11,
                        color="#FFFFFF" if z_val >= 45.0 else "#000000",
                    ),
                )
            )
        z_vals.append(z_row)
        hover_vals.append(h_row)

    fig.add_trace(
        go.Heatmap(
            z=z_vals,
            x=x_labels,
            y=models_order,
            customdata=hover_vals,
            hovertemplate="%{customdata}<extra></extra>",
            colorscale=[
                [0.0, "#F5F5F5"],
                [0.25, "#E7E7E7"],
                [0.50, "#8842FD"],
                [0.80, "#741A66"],
                [1.0, "#000000"],
            ],
            zmin=0,
            zmax=100,
            xgap=3,
            ygap=3,
            colorbar=dict(
                title=dict(text="F1 %", font=dict(color="#000000", size=11)),
                tickfont=dict(color="#000000", family=MONO_STACK, size=10),
                ticksuffix="%",
            ),
        )
    )
    apply_aa_layout(
        fig,
        title="Matrice de performance par Scénario (F1 % & Contrôle FP)",
        height=470,
        show_legend=False,
    )
    fig.update_layout(
        annotations=annotations,
        margin=dict(l=150, r=36, t=54, b=95),
    )
    fig.update_xaxes(showgrid=False, tickangle=-18, automargin=True)
    fig.update_yaxes(showgrid=False, automargin=True)
    return fig


def build_f1_vs_latency_chart(df_bench: pd.DataFrame) -> go.Figure:
    """Graphe 4 : Compromis Score F1 vs Durée moyenne d'exécution (min)."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Score F1 vs Latence moyenne d'inférence", show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid["duree_moyenne_secondes"] = pd.to_numeric(valid["duree_moyenne_secondes"], errors="coerce")
    valid = valid.dropna(subset=["f1_global", "duree_moyenne_secondes"])
    if valid.empty:
        apply_aa_layout(fig, "Score F1 vs Latence moyenne d'inférence", show_legend=False)
        return _add_empty_annotation(fig)

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["duree_min"] = valid["duree_moyenne_secondes"] / 60.0
    valid["modele_label"] = valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)

    for editeur, group in valid.groupby("editeur", sort=False):
        symbols = ["diamond" if m == "local" else "circle" for m in group["mode_utilisation"]]
        custom_rows = [
            [
                str(r["modele_label"]),
                _safe_float(r["duree_moyenne_secondes"]),
                str(r["mode_utilisation"]),
            ]
            for _, r in group.iterrows()
        ]
        fig.add_trace(
            go.Scatter(
                x=group["duree_min"].astype(float).tolist(),
                y=group["f1_pct"].astype(float).tolist(),
                mode="markers+text",
                name=str(editeur),
                text=group["modele_label"].astype(str).tolist(),
                textposition="top center",
                textfont=dict(size=10, color="#000000"),
                marker=dict(
                    size=14,
                    symbol=symbols,
                    color=get_provider_color(str(editeur)),
                    line=dict(width=1.5, color="#FFFFFF"),
                ),
                customdata=custom_rows,
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[2]})<br>"
                    "Durée moy. : <b>%{x:.1f} min</b> (%{customdata[1]:.0f} s)<br>"
                    "Score F1 : <b>%{y:.1f}%</b><extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Score F1 vs Latence moyenne d'inférence",
        height=470,
        xaxis_title="Durée moyenne par exécution (minutes)",
        yaxis_title="Score F1 global (%)",
    )
    fig.update_yaxes(range=[0, 110], ticksuffix="%")
    return fig


def build_rg08_proofs_chart(df_rg08: pd.DataFrame) -> go.Figure:
    """Graphe 5 : Audit RG-08 — Qualification VP/FP croisée avec confirmation par preuves."""
    fig = go.Figure()
    if df_rg08.empty:
        apply_aa_layout(fig, "Qualification VP/FP et Confirmation par les preuves (RG-08)", show_legend=False)
        return _add_empty_annotation(fig)

    x_labels = df_rg08["modele_label"].astype(str).tolist()
    stacks = [
        ("VP Confirmée", "vp_confirmees", "#004C43"),
        ("VP Non confirmée", "vp_non_confirmees", "#8842FD"),
        ("FP Confirmé (à auditer)", "fp_confirmes", "#FF7233"),
        ("FP Non confirmé", "fp_non_confirmes", "#741A66"),
    ]
    for label, col, color in stacks:
        y_vals = pd.to_numeric(df_rg08[col], errors="coerce").fillna(0).astype(int).tolist()
        fig.add_trace(
            go.Bar(
                name=label,
                x=x_labels,
                y=y_vals,
                marker=dict(color=color),
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>%{{y}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Qualification VP/FP et Confirmation par les preuves (RG-08)",
        height=450,
        yaxis_title="Nombre brut de détections",
    )
    fig.update_layout(barmode="stack")
    return fig


def build_cost_breakdown_chart(df_tariffs: pd.DataFrame) -> go.Figure:
    """Graphe 6A : Décomposition des coûts API par type de tokens + coût des échecs."""
    fig = go.Figure()
    if df_tariffs.empty:
        apply_aa_layout(fig, "Structure des coûts API par type de tokens & échecs (RG-05)", show_legend=False)
        return _add_empty_annotation(fig)

    work = df_tariffs.copy()
    for c in ["cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"]:
        work[c] = pd.to_numeric(work[c], errors="coerce").fillna(0.0)

    term = work[work["statut"] == "terminee"]
    fail = work[work["statut"] == "echouee"]

    by_model = (
        term.groupby("modele_label", as_index=False)[
            ["cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"]
        ].sum()
    )
    fail_by_model = (
        fail.groupby("modele_label", as_index=False)["cout_total_usd"]
        .sum()
        .rename(columns={"cout_total_usd": "cout_echouees_usd"})
    )
    merged = by_model.merge(fail_by_model, on="modele_label", how="outer").fillna(0.0)
    if merged.empty:
        apply_aa_layout(fig, "Structure des coûts API par type de tokens & échecs (RG-05)", show_legend=False)
        return _add_empty_annotation(fig)

    merged["budget_total"] = merged["cout_total_usd"] + merged["cout_echouees_usd"]
    merged = merged.sort_values("budget_total", ascending=False)

    x_labels = merged["modele_label"].astype(str).tolist()
    parts = [
        ("Input hors cache (terminées)", "cout_input_usd", "#8842FD"),
        ("Output (terminées)", "cout_output_usd", "#741A66"),
        ("Lecture cache (terminées)", "cout_cache_usd", "#004C43"),
        ("Exécutions échouées", "cout_echouees_usd", "#FF7233"),
    ]
    for label, col, color in parts:
        fig.add_trace(
            go.Bar(
                name=label,
                x=x_labels,
                y=merged[col].astype(float).tolist(),
                marker=dict(color=color),
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>$%{{y:.4f}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Structure des coûts API par type de tokens & échecs (RG-05)",
        height=450,
        yaxis_title="Coût cumulé (USD)",
    )
    fig.update_layout(barmode="stack")
    fig.update_yaxes(tickprefix="$")
    return fig


def build_tariff_history_chart(df_tariffs: pd.DataFrame) -> go.Figure:
    """Graphe 6B : Évolution historique des tarifs appliqués (preuve RG-05 sur M3 & M5)."""
    fig = go.Figure()
    if df_tariffs.empty:
        apply_aa_layout(fig, "Historisation des tarifs Input/1M tokens au fil des exécutions (RG-05)", show_legend=False)
        return _add_empty_annotation(fig)

    api_only = df_tariffs[df_tariffs["mode_utilisation"] == "API"].copy()
    if api_only.empty:
        apply_aa_layout(fig, "Historisation des tarifs Input/1M tokens au fil des exécutions (RG-05)", show_legend=False)
        return _add_empty_annotation(fig)

    for idx, ((modele_label, _editeur), grp) in enumerate(
        api_only.groupby(["modele_label", "editeur"], sort=False)
    ):
        grp = grp.sort_values("date_heure_debut")
        color = AA_PALETTE[idx % len(AA_PALETTE)]
        x_dates = [
            pd.Timestamp(d).strftime("%Y-%m-%d %H:%M:%S") if pd.notna(d) else ""
            for d in grp["date_heure_debut"]
        ]
        y_vals = pd.to_numeric(grp["tarif_input_hors_cache_historique"], errors="coerce").fillna(0.0).astype(float).tolist()
        custom_rows = [
            [
                _safe_float(r["tarif_output_historique"]),
                _safe_float(r["tarif_lecture_cache_historique"]),
            ]
            for _, r in grp.iterrows()
        ]
        fig.add_trace(
            go.Scatter(
                x=x_dates,
                y=y_vals,
                mode="lines+markers",
                name=str(modele_label),
                line=dict(color=color, width=2.2, shape="hv"),
                marker=dict(size=7, color=color, line=dict(width=1, color="#FFFFFF")),
                customdata=custom_rows,
                hovertemplate=(
                    f"<b>{modele_label}</b><br>"
                    "Date : %{x}<br>"
                    "Tarif Input : <b>$%{y:.4f}</b>/1M<br>"
                    "Tarif Output : $%{customdata[0]:.4f}/1M · Cache : $%{customdata[1]:.4f}/1M<extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Historisation des tarifs Input/1M tokens au fil des exécutions (RG-05)",
        height=430,
        yaxis_title="Tarif Input ($ / 1M tokens)",
    )
    fig.update_yaxes(tickprefix="$")
    return fig


def export_figure_png(fig: go.Figure, out_path: Path, width: int = 1280, height: int = 680) -> Path:
    """Exporte une figure Plotly en PNG haute définition (fond blanc pur pour LaTeX)."""
    import kaleido

    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_fig = go.Figure(fig)
    export_fig.update_layout(
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        width=width,
        height=height,
    )
    img_bytes = kaleido.calc_fig_sync(
        export_fig.to_plotly_json(),
        opts={"format": "png", "width": width, "height": height, "scale": 2},
    )
    out_path.write_bytes(img_bytes)
    return out_path


def export_all_report_figures(figures: Iterable[tuple[str, go.Figure]], figures_dir: Path) -> list[Path]:
    """Exporte un lot de figures nommées dans le dossier figures/ pour Rapport Latex.tex."""
    import kaleido

    figures_dir.mkdir(parents=True, exist_ok=True)
    batch: list[dict[str, Any]] = []
    paths: list[Path] = []
    for filename, fig in figures:
        out_path = figures_dir / filename
        export_fig = go.Figure(fig)
        export_fig.update_layout(
            paper_bgcolor="#FFFFFF",
            plot_bgcolor="#FFFFFF",
            width=1280,
            height=680,
        )
        batch.append(
            {
                "fig": export_fig.to_plotly_json(),
                "path": str(out_path),
                "opts": {"format": "png", "width": 1280, "height": 680, "scale": 2},
            }
        )
        paths.append(out_path)
    kaleido.write_fig_from_object_sync(batch)
    return paths
