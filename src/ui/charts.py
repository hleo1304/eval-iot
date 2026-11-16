"""Fabrique de graphiques Plotly thémés Artificial Analysis + export LaTeX."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd
import plotly.graph_objects as go

from src.ui.theme import AA_TOKENS, MONO_STACK, PROVIDER_COLORS, get_provider_color


def apply_aa_layout(
    fig: go.Figure,
    title: str = "",
    height: int = 430,
    show_legend: bool = True,
    xaxis_title: str = "",
    yaxis_title: str = "",
) -> go.Figure:
    """Applique la charte visuelle sombre Artificial Analysis à une figure Plotly."""
    fig.update_layout(
        title=dict(
            text=title,
            font=dict(size=15, color=AA_TOKENS["text"], family="Inter, sans-serif"),
            x=0.01,
            y=0.96,
        )
        if title
        else None,
        height=height,
        margin=dict(l=48, r=24, t=58 if title else 36, b=46),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor=AA_TOKENS["ring"],
        font=dict(color=AA_TOKENS["muted"], family="Inter, sans-serif", size=12),
        showlegend=show_legend,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=11, color=AA_TOKENS["muted"]),
        ),
        hoverlabel=dict(
            bgcolor=AA_TOKENS["ring"],
            bordercolor=AA_TOKENS["border_strong"],
            font=dict(color=AA_TOKENS["text"], family=MONO_STACK, size=12),
        ),
    )
    fig.update_xaxes(
        title_text=xaxis_title,
        automargin=True,
        showgrid=True,
        gridcolor=AA_TOKENS["grid"],
        griddash="dot",
        zeroline=False,
        showline=False,
        tickfont=dict(color=AA_TOKENS["subtle"], family=MONO_STACK, size=11),
        title_font=dict(color=AA_TOKENS["muted"], size=12),
    )
    fig.update_yaxes(
        title_text=yaxis_title,
        automargin=True,
        showgrid=True,
        gridcolor=AA_TOKENS["grid"],
        griddash="dot",
        zeroline=False,
        showline=False,
        tickfont=dict(color=AA_TOKENS["subtle"], family=MONO_STACK, size=11),
        title_font=dict(color=AA_TOKENS["muted"], size=12),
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
    valid = df_bench[df_bench["nb_executions_terminees"] > 0].copy()
    valid = valid.dropna(subset=["f1_global", cost_col])
    if valid.empty:
        return apply_aa_layout(fig, "Compromis Score F1 vs Coût Total USD")

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["modele_label"] = valid["nom_modele"] + " " + valid["modele_version"]
    valid["x_plot"] = valid[cost_col].clip(lower=0.001) if log_x else valid[cost_col]

    pareto = _compute_pareto_frontier(valid, "x_plot", "f1_pct")
    if len(pareto) >= 2:
        fig.add_trace(
            go.Scatter(
                x=pareto["x_plot"],
                y=pareto["f1_pct"],
                mode="lines",
                name="Frontière de Pareto",
                line=dict(color=AA_TOKENS["purple_light"], width=2, dash="dash"),
                hoverinfo="skip",
            )
        )

    for editeur, group in valid.groupby("editeur", sort=False):
        symbols = ["diamond" if m == "local" else "circle" for m in group["mode_utilisation"]]
        sizes = [max(13, min(28, 10 + int(n) * 2)) for n in group["nb_executions_terminees"]]
        # Positionnement intelligent des labels pour éviter les chevauchements près de $0-$0.30
        positions = []
        for _, r in group.iterrows():
            lbl = str(r["modele_label"])
            if "4o-mini" in lbl:
                positions.append("bottom right")
            elif "3-14b" in lbl:
                positions.append("bottom right")
            elif "Sonnet 4 " in lbl or lbl.endswith("Sonnet 4"):
                positions.append("bottom center")
            else:
                positions.append("top center")
        fig.add_trace(
            go.Scatter(
                x=group["x_plot"],
                y=group["f1_pct"],
                mode="markers+text",
                name=editeur,
                text=group["modele_label"],
                textposition=positions,
                textfont=dict(size=10, color=AA_TOKENS["text"]),
                marker=dict(
                    size=sizes,
                    symbol=symbols,
                    color=get_provider_color(str(editeur)),
                    line=dict(width=1.5, color=AA_TOKENS["ring"]),
                    opacity=0.92,
                ),
                customdata=group[
                    [
                        "modele_label",
                        "mode_utilisation",
                        cost_col,
                        "precision_globale",
                        "rappel_global",
                        "nb_executions_terminees",
                    ]
                ].values,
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
        height=440,
        xaxis_title="Coût total USD" + (" (échelle log)" if log_x else ""),
        yaxis_title="Score F1 global (%)",
    )
    if log_x:
        fig.update_xaxes(type="log")
    else:
        max_x = float(valid["x_plot"].max() or 1.0)
        fig.update_xaxes(range=[-max_x * 0.06, max_x * 1.14], tickprefix="$")
    fig.update_yaxes(range=[0, 108], ticksuffix="%")
    return fig


def build_prf1_grouped_chart(df_bench: pd.DataFrame) -> go.Figure:
    """Graphe 2 : Barres groupées Précision / Rappel / Score F1 par modèle."""
    fig = go.Figure()
    valid = df_bench[df_bench["nb_executions_terminees"] > 0].copy()
    valid = valid.sort_values("f1_global", ascending=False, na_position="last")
    if valid.empty:
        return apply_aa_layout(fig, "Précision · Rappel · Score F1 par modèle")

    labels = valid["nom_modele"] + " " + valid["modele_version"]
    series = [
        ("Précision", "precision_globale", AA_TOKENS["purple_light"]),
        ("Rappel", "rappel_global", AA_TOKENS["mint"]),
        ("Score F1", "f1_global", AA_TOKENS["purple"]),
    ]
    for name, col, color in series:
        vals = valid[col].fillna(0.0) * 100.0
        fig.add_trace(
            go.Bar(
                name=name,
                x=labels,
                y=vals,
                marker=dict(color=color, line=dict(width=0)),
                text=[f"{v:.1f}%" if pd.notna(raw) else "N/A" for v, raw in zip(vals, valid[col])],
                textposition="outside",
                textfont=dict(size=10, color=AA_TOKENS["muted"], family=MONO_STACK),
                hovertemplate=f"<b>%{{x}}</b><br>{name} : <b>%{{y:.1f}}%</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Précision, Rappel et Score F1 (micro-moyenne)",
        height=440,
        xaxis_title="",
        yaxis_title="Score (%)",
    )
    fig.update_layout(barmode="group", bargap=0.22, bargroupgap=0.08)
    fig.update_yaxes(range=[0, 114], ticksuffix="%")
    return fig


def build_scenario_heatmap_chart(df_matrix: pd.DataFrame) -> go.Figure:
    """Graphe 3 : Heatmap Modèle x Scénario (F1 ou FP sur scénario de contrôle)."""
    fig = go.Figure()
    if df_matrix.empty:
        return apply_aa_layout(fig, "Matrice Modèle × Scénario")

    scenarios_order = (
        df_matrix[["id_scenario", "scenario_label", "nb_attendus"]]
        .drop_duplicates()
        .sort_values("id_scenario")
    )
    models_order = (
        df_matrix.groupby("modele_label", as_index=False)["f1_score"]
        .mean()
        .sort_values("f1_score", ascending=True, na_position="first")["modele_label"]
        .tolist()
    )

    x_labels = scenarios_order["scenario_label"].tolist()
    z_vals: list[list[float | None]] = []
    text_vals: list[list[str]] = []
    hover_vals: list[list[str]] = []

    lookup = {
        (row["modele_label"], row["scenario_label"]): row
        for _, row in df_matrix.iterrows()
    }
    for m_lbl in models_order:
        z_row: list[float | None] = []
        t_row: list[str] = []
        h_row: list[str] = []
        for _, s_row in scenarios_order.iterrows():
            s_lbl = s_row["scenario_label"]
            rec = lookup.get((m_lbl, s_lbl))
            if rec is None:
                z_row.append(None)
                t_row.append("—")
                h_row.append(f"<b>{m_lbl}</b><br>{s_lbl}<br>Aucune exécution terminée")
            elif int(rec["nb_attendus"]) == 0:
                fp_n = int(rec["sum_fp"] or 0)
                # Sur scénario de contrôle (Rappel NULL), score visuel inverse du nombre de FP
                z_row.append(100.0 if fp_n == 0 else max(5.0, 50.0 - fp_n * 15.0))
                t_row.append(f"{fp_n} FP<br>(Ctrl)")
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} (Contrôle sain)<br>"
                    f"Faux Positifs : <b>{fp_n}</b> · Rappel : NULL"
                )
            else:
                f1_pct = float(rec["f1_score"] or 0.0) * 100.0
                z_row.append(f1_pct)
                t_row.append(f"{f1_pct:.1f}%")
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} ({rec['difficulte']})<br>"
                    f"Score F1 : <b>{f1_pct:.1f}%</b><br>"
                    f"VP={int(rec['sum_vp'])} · FP={int(rec['sum_fp'])} · FN={int(rec['sum_fn'])}"
                )
        z_vals.append(z_row)
        text_vals.append(t_row)
        hover_vals.append(h_row)

    fig.add_trace(
        go.Heatmap(
            z=z_vals,
            x=x_labels,
            y=models_order,
            text=text_vals,
            texttemplate="%{text}",
            textfont=dict(size=11, color=AA_TOKENS["text"], family=MONO_STACK),
            customdata=hover_vals,
            hovertemplate="%{customdata}<extra></extra>",
            colorscale=[
                [0.0, "#2A1228"],
                [0.38, AA_TOKENS["plum"]],
                [0.68, AA_TOKENS["purple_dark"]],
                [0.88, AA_TOKENS["purple"]],
                [1.0, AA_TOKENS["blue"]],
            ],
            zmin=0,
            zmax=100,
            xgap=3,
            ygap=3,
            colorbar=dict(
                title=dict(text="F1 %", font=dict(color=AA_TOKENS["muted"], size=11)),
                tickfont=dict(color=AA_TOKENS["subtle"], family=MONO_STACK, size=10),
                ticksuffix="%",
            ),
        )
    )
    apply_aa_layout(
        fig,
        title="Matrice de performance par Scénario (F1 % & Contrôle FP)",
        height=460,
        show_legend=False,
    )
    fig.update_layout(margin=dict(l=150, r=36, t=58, b=95))
    fig.update_xaxes(showgrid=False, tickangle=-18, automargin=True)
    fig.update_yaxes(showgrid=False, automargin=True)
    return fig


def build_f1_vs_latency_chart(df_bench: pd.DataFrame) -> go.Figure:
    """Graphe 4 : Compromis Score F1 vs Durée moyenne d'exécution (s)."""
    fig = go.Figure()
    valid = df_bench[df_bench["nb_executions_terminees"] > 0].copy()
    valid = valid.dropna(subset=["f1_global", "duree_moyenne_secondes"])
    if valid.empty:
        return apply_aa_layout(fig, "Score F1 vs Durée moyenne d'exécution")

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["duree_min"] = valid["duree_moyenne_secondes"] / 60.0
    valid["modele_label"] = valid["nom_modele"] + " " + valid["modele_version"]

    for editeur, group in valid.groupby("editeur", sort=False):
        symbols = ["diamond" if m == "local" else "circle" for m in group["mode_utilisation"]]
        fig.add_trace(
            go.Scatter(
                x=group["duree_min"],
                y=group["f1_pct"],
                mode="markers+text",
                name=editeur,
                text=group["modele_label"],
                textposition="top center",
                textfont=dict(size=10, color=AA_TOKENS["text"]),
                marker=dict(
                    size=14,
                    symbol=symbols,
                    color=get_provider_color(str(editeur)),
                    line=dict(width=1.5, color=AA_TOKENS["ring"]),
                ),
                customdata=group[["modele_label", "duree_moyenne_secondes", "mode_utilisation"]].values,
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
        height=430,
        xaxis_title="Durée moyenne par exécution (minutes)",
        yaxis_title="Score F1 global (%)",
    )
    fig.update_yaxes(range=[0, 108], ticksuffix="%")
    return fig


def build_rg08_proofs_chart(df_rg08: pd.DataFrame) -> go.Figure:
    """Graphe 5 : Audit RG-08 — Qualification VP/FP croisée avec confirmation par preuves."""
    fig = go.Figure()
    if df_rg08.empty:
        return apply_aa_layout(fig, "Audit des détections & confirmation par preuves (RG-08)")

    stacks = [
        ("VP Confirmée", "vp_confirmees", AA_TOKENS["mint"]),
        ("VP Non confirmée", "vp_non_confirmees", AA_TOKENS["purple"]),
        ("FP Confirmé (à auditer)", "fp_confirmes", AA_TOKENS["yellow"]),
        ("FP Non confirmé", "fp_non_confirmes", AA_TOKENS["destructive"]),
    ]
    for label, col, color in stacks:
        fig.add_trace(
            go.Bar(
                name=label,
                x=df_rg08["modele_label"],
                y=df_rg08[col],
                marker=dict(color=color),
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>%{{y}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Qualification VP/FP et Confirmation par les preuves (RG-08)",
        height=420,
        yaxis_title="Nombre brut de détections",
    )
    fig.update_layout(barmode="stack")
    return fig


def build_cost_breakdown_chart(df_tariffs: pd.DataFrame) -> go.Figure:
    """Graphe 6A : Décomposition des coûts API par type de tokens + coût des échecs."""
    fig = go.Figure()
    if df_tariffs.empty:
        return apply_aa_layout(fig, "Décomposition des coûts par type de tokens")

    term = df_tariffs[df_tariffs["statut"] == "terminee"]
    fail = df_tariffs[df_tariffs["statut"] == "echouee"]

    by_model = (
        term.groupby("modele_label", as_index=False)[["cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"]]
        .sum()
    )
    fail_by_model = (
        fail.groupby("modele_label", as_index=False)["cout_total_usd"]
        .sum()
        .rename(columns={"cout_total_usd": "cout_echouees_usd"})
    )
    merged = by_model.merge(fail_by_model, on="modele_label", how="outer").fillna(0.0)
    merged["budget_total"] = merged["cout_total_usd"] + merged["cout_echouees_usd"]
    merged = merged.sort_values("budget_total", ascending=False)

    parts = [
        ("Input hors cache (terminées)", "cout_input_usd", AA_TOKENS["purple"]),
        ("Output (terminées)", "cout_output_usd", AA_TOKENS["orange"]),
        ("Lecture cache (terminées)", "cout_cache_usd", AA_TOKENS["mint"]),
        ("Exécutions échouées", "cout_echouees_usd", AA_TOKENS["destructive"]),
    ]
    for label, col, color in parts:
        fig.add_trace(
            go.Bar(
                name=label,
                x=merged["modele_label"],
                y=merged[col],
                marker=dict(color=color),
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>$%{{y:.4f}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Structure des coûts API par type de tokens & échecs (RG-05)",
        height=420,
        yaxis_title="Coût cumulé (USD)",
    )
    fig.update_layout(barmode="stack")
    fig.update_yaxes(tickprefix="$")
    return fig


def build_tariff_history_chart(df_tariffs: pd.DataFrame) -> go.Figure:
    """Graphe 6B : Évolution historique des tarifs appliqués (preuve RG-05 sur M3 & M5)."""
    fig = go.Figure()
    if df_tariffs.empty:
        return apply_aa_layout(fig, "Historisation des tarifs unitaires (RG-05)")

    api_only = df_tariffs[df_tariffs["mode_utilisation"] == "API"].copy()
    if api_only.empty:
        return apply_aa_layout(fig, "Historisation des tarifs unitaires (RG-05)")

    for (modele_label, editeur), grp in api_only.groupby(["modele_label", "editeur"], sort=False):
        grp = grp.sort_values("date_heure_debut")
        fig.add_trace(
            go.Scatter(
                x=grp["date_heure_debut"],
                y=grp["tarif_input_hors_cache_historique"],
                mode="lines+markers",
                name=str(modele_label),
                line=dict(color=get_provider_color(str(editeur)), width=2, shape="hv"),
                marker=dict(size=7),
                customdata=grp[["tarif_output_historique", "tarif_lecture_cache_historique"]].values,
                hovertemplate=(
                    f"<b>{modele_label}</b><br>"
                    "Date : %{x|%Y-%m-%d}<br>"
                    "Tarif Input : <b>$%{y:.4f}</b>/1M<br>"
                    "Tarif Output : $%{customdata[0]:.4f}/1M · Cache : $%{customdata[1]:.4f}/1M<extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Historisation des tarifs Input/1M tokens au fil des exécutions (RG-05)",
        height=390,
        yaxis_title="Tarif Input ($ / 1M tokens)",
    )
    fig.update_yaxes(tickprefix="$")
    return fig


def export_figure_png(fig: go.Figure, out_path: Path, width: int = 1280, height: int = 680) -> Path:
    """Exporte une figure Plotly en PNG haute définition (fond sombre opaque pour LaTeX)."""
    import kaleido

    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_fig = go.Figure(fig)
    export_fig.update_layout(paper_bgcolor=AA_TOKENS["bg"], width=width, height=height)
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
    batch: list[dict] = []
    paths: list[Path] = []
    for filename, fig in figures:
        out_path = figures_dir / filename
        export_fig = go.Figure(fig)
        export_fig.update_layout(paper_bgcolor=AA_TOKENS["bg"], width=1280, height=680)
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
