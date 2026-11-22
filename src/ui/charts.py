"""Fabrique de graphiques Plotly style Artificial Analysis (survol pleine colonne overlay, palettes douces RG-08/RG-05)."""

from __future__ import annotations

import io
import math
from pathlib import Path
import tempfile
from typing import Any, Iterable, Mapping
import zipfile

import pandas as pd
import plotly.graph_objects as go

from src.ui.logos import get_provider_logo_uri
from src.ui.theme import AA_PALETTE, MONO_STACK, build_provider_color_map, get_provider_color

# Configuration statique par défaut : modebar masquée et zoom désactivé (barres, lignes, heatmaps)
PLOTLY_CONFIG: dict[str, Any] = {
    "displayModeBar": False,
    "scrollZoom": False,
    "doubleClick": False,
    "responsive": True,
}

# Configuration dédiée au scatter Pareto : pan + scrollZoom + 3 boutons uniquement
PLOTLY_PARETO_CONFIG: dict[str, Any] = {
    "displayModeBar": True,
    "scrollZoom": True,
    "displaylogo": False,
    "modeBarButtons": [["zoomIn2d", "zoomOut2d", "resetScale2d"]],
    "responsive": True,
}


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    return int(round(float(val)))


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or pd.isna(val):
        return default
    return float(val)


def _model_opacity(id_modele: Any, focus_model_ids: set[int] | None, default_opacity: float = 1.0) -> float:
    if not focus_model_ids:
        return default_opacity
    return 1.0 if _safe_int(id_modele, -1) in focus_model_ids else 0.22


def _add_empty_annotation(fig: go.Figure, message: str = "Aucune donnée disponible pour ce périmètre") -> go.Figure:
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=13, color="#52525B", family="Inter, sans-serif"),
    )
    fig.update_xaxes(visible=False, fixedrange=True)
    fig.update_yaxes(visible=False, fixedrange=True)
    return fig


def apply_aa_layout(
    fig: go.Figure,
    title: str = "",
    subtitle: str = "",
    height: int = 490,
    show_legend: bool = True,
    xaxis_title: str = "",
    yaxis_title: str = "",
    lock_axes: bool = True,
) -> go.Figure:
    """Applique la charte visuelle claire Artificial Analysis (plotly_white) à une figure."""
    full_title = (
        f"<b>{title}</b><br><span style='font-size:11.5px;color:#52525B;font-weight:400;'>{subtitle}</span>"
        if (title and subtitle)
        else (f"<b>{title}</b>" if title else "")
    )
    top_margin = 64 if (title and subtitle) else (46 if title else 20)
    fig.update_layout(
        template="plotly_white",
        colorway=AA_PALETTE,
        hovermode="closest",
        title=dict(
            text=full_title,
            font=dict(size=14, color="#18181B", family="Inter, sans-serif"),
            x=0.0,
            xanchor="left",
            y=0.96,
            yanchor="top",
        )
        if full_title
        else None,
        height=height,
        margin=dict(
            l=48,
            r=18,
            t=top_margin,
            b=92 if show_legend else 62,
        ),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font=dict(color="#18181B", family="Inter, sans-serif", size=12),
        showlegend=show_legend,
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.24,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255, 255, 255, 0)",
            borderwidth=0,
            font=dict(size=11, color="#18181B", family="Inter, sans-serif"),
        ),
        hoverlabel=dict(
            bgcolor="#FFFFFF",
            bordercolor="#D4D4D8",
            font=dict(size=12, color="#18181B", family=MONO_STACK),
        ),
    )
    fig.update_xaxes(
        title_text=xaxis_title,
        automargin=True,
        fixedrange=lock_axes,
        showspikes=False,
        showgrid=True,
        gridcolor="#F3F4F6",
        griddash="solid",
        zeroline=False,
        showline=True,
        linecolor="#E5E7EB",
        tickfont=dict(color="#18181B", family=MONO_STACK, size=11),
        title_font=dict(color="#52525B", size=12),
    )
    fig.update_yaxes(
        title_text=yaxis_title,
        automargin=True,
        fixedrange=lock_axes,
        showspikes=False,
        showgrid=True,
        gridcolor="#F3F4F6",
        griddash="solid",
        zeroline=False,
        showline=True,
        linecolor="#E5E7EB",
        tickfont=dict(color="#18181B", family=MONO_STACK, size=11),
        title_font=dict(color="#52525B", size=12),
    )
    return fig


def _apply_top_bar_column_hover(fig: go.Figure) -> None:
    """Configure barmode='overlay' et hovermode='closest' sans spikes (le halo derrière la barre est géré par la trace 0 + CSS)."""
    fig.update_layout(
        barmode="overlay",
        hovermode="closest",
        hoverlabel=dict(
            bgcolor="#FFFFFF",
            bordercolor="#D4D4D8",
            font=dict(size=12, color="#18181B", family=MONO_STACK),
        ),
    )
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(showspikes=False)


def _add_bar_provider_logos(
    fig: go.Figure,
    labels: list[str],
    editeurs: list[str],
    opacities: list[float] | None = None,
    sizex: float = 0.46,
    color_map: Mapping[str, str] | None = None,
) -> None:
    """Place le petit logo SVG de l'éditeur (ou badge carré coloré) juste sous chaque barre."""
    for idx, (lbl, ed) in enumerate(zip(labels, editeurs)):
        ed_str = str(ed)
        fb_color = get_provider_color(ed_str, color_map=color_map)
        uri = get_provider_logo_uri(ed_str, fallback_color=fb_color)
        op = opacities[idx] if opacities and idx < len(opacities) else 1.0
        fig.add_layout_image(
            dict(
                source=uri,
                xref="x",
                yref="paper",
                x=lbl,
                y=-0.02,
                sizex=sizex,
                sizey=0.062,
                xanchor="center",
                yanchor="top",
                opacity=op,
                layer="above",
            )
        )


def _finalize_top_bar_chart(
    fig: go.Figure,
    labels: list[str],
    editeurs: list[str],
    opacities: list[float],
    title: str,
    subtitle: str,
    yaxis_title: str,
    color_map: Mapping[str, str] | None = None,
) -> None:
    """Applique la mise en page commune et adaptative aux cartes graphiques du bandeau supérieur."""
    dense = len(labels) > 8
    apply_aa_layout(
        fig,
        title=title,
        subtitle=subtitle,
        height=445 if dense else 430,
        show_legend=False,
        yaxis_title=yaxis_title,
        lock_axes=True,
    )
    fig.update_layout(margin=dict(l=48, r=18, t=64, b=114 if dense else 88))
    fig.update_xaxes(
        tickangle=-38 if dense else -28,
        showgrid=False,
        ticklabelstandoff=28,
        tickfont=dict(size=9.5 if dense else 11, color="#18181B", family=MONO_STACK),
    )
    _apply_top_bar_column_hover(fig)
    _add_bar_provider_logos(
        fig,
        labels,
        editeurs,
        opacities,
        sizex=0.35 if dense else 0.46,
        color_map=color_map,
    )


def _apply_dense_xaxis_if_needed(fig: go.Figure, n_items: int) -> None:
    """Incline les labels X lorsque plus de 8 modèles sont affichés afin d'éviter les chevauchements."""
    if n_items > 8:
        fig.update_xaxes(
            tickangle=-30,
            tickfont=dict(size=9.5, color="#18181B", family=MONO_STACK),
        )
        fig.update_layout(margin=dict(b=118), legend=dict(y=-0.32))


# ============================================================================
# Bandeau supérieur : 3 cartes graphiques côte à côte (height=430, survol overlay)
# ============================================================================


def build_top_f1_bar_chart(
    df_bench: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Carte 1 (Haut) : Score F1 (%) par modèle avec trace overlay invisible pleine hauteur."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Score F1 (%)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid = valid.dropna(subset=["f1_global"]).sort_values("f1_global", ascending=False)
    if valid.empty:
        apply_aa_layout(fig, "Score F1 (%)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    labels = (valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)).tolist()
    editeurs = valid["editeur"].astype(str).tolist()
    cmap = provider_color_map if provider_color_map is not None else build_provider_color_map(editeurs)
    model_ids = [_safe_int(mid) for mid in valid["id_modele"]]
    colors = [get_provider_color(ed, color_map=cmap) for ed in editeurs]
    vals = (valid["f1_global"] * 100.0).astype(float).tolist()
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in valid["id_modele"]]
    text_colors = [
        "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "#A1A1AA"
        for mid in valid["id_modele"]
    ]
    max_y = 100.0
    hover_customdata = [
        [lbl, ed, f"Score F1 : <b>{v:.1f}%</b>", mid]
        for lbl, ed, v, mid in zip(labels, editeurs, vals, model_ids)
    ]

    # 1re trace (index 0, DERRIÈRE la barre colorée en SVG) : colonne pleine hauteur pour halo CSS au survol + clic Focus
    fig.add_trace(
        go.Bar(
            x=labels,
            y=[max_y * 1.15] * len(labels),
            marker=dict(color="rgba(0,0,0,0)", line=dict(width=0)),
            customdata=hover_customdata,
            hovertemplate="<b>%{customdata[0]}</b> (%{customdata[1]})<br>%{customdata[2]}<extra></extra>",
            showlegend=False,
        )
    )
    # 2e trace (index 1, AU-DESSUS du halo) : barre colorée visible (hoverinfo="skip")
    fig.add_trace(
        go.Bar(
            x=labels,
            y=vals,
            marker=dict(color=colors, opacity=opacities, line=dict(width=0)),
            text=[f"{v:.1f}%" for v in vals],
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=10 if len(labels) > 8 else 12, color=text_colors, family=MONO_STACK),
            customdata=hover_customdata,
            hoverinfo="skip",
            showlegend=False,
        )
    )

    _finalize_top_bar_chart(
        fig,
        labels=labels,
        editeurs=editeurs,
        opacities=opacities,
        title="Score F1 (%)",
        subtitle="Qualité globale de détection",
        yaxis_title="Score F1 (%)",
        color_map=cmap,
    )
    fig.update_yaxes(range=[0, 118], ticksuffix="%")
    return fig


def build_top_latency_bar_chart(
    df_bench: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Carte 2 (Haut) : Latence moyenne (s) par modèle avec trace de fond pleine hauteur en index 0."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Latence moyenne (s)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["duree_moyenne_secondes"] = pd.to_numeric(valid["duree_moyenne_secondes"], errors="coerce")
    valid = valid.dropna(subset=["duree_moyenne_secondes"]).sort_values("duree_moyenne_secondes", ascending=True)
    if valid.empty:
        apply_aa_layout(fig, "Latence moyenne (s)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    labels = (valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)).tolist()
    editeurs = valid["editeur"].astype(str).tolist()
    cmap = provider_color_map if provider_color_map is not None else build_provider_color_map(editeurs)
    model_ids = [_safe_int(mid) for mid in valid["id_modele"]]
    colors = [get_provider_color(ed, color_map=cmap) for ed in editeurs]
    vals = valid["duree_moyenne_secondes"].astype(float).tolist()
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in valid["id_modele"]]
    text_colors = [
        "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "#A1A1AA"
        for mid in valid["id_modele"]
    ]
    max_y = max(vals) if vals else 100.0
    hover_customdata = [
        [lbl, ed, f"Latence moy. : <b>{v:.1f} s</b>", mid]
        for lbl, ed, v, mid in zip(labels, editeurs, vals, model_ids)
    ]

    # 1re trace (index 0, DERRIÈRE la barre colorée en SVG)
    fig.add_trace(
        go.Bar(
            x=labels,
            y=[max_y * 1.15] * len(labels),
            marker=dict(color="rgba(0,0,0,0)", line=dict(width=0)),
            customdata=hover_customdata,
            hovertemplate="<b>%{customdata[0]}</b> (%{customdata[1]})<br>%{customdata[2]}<extra></extra>",
            showlegend=False,
        )
    )
    # 2e trace (index 1, AU-DESSUS du halo)
    fig.add_trace(
        go.Bar(
            x=labels,
            y=vals,
            marker=dict(color=colors, opacity=opacities, line=dict(width=0)),
            text=[f"{v:.0f}s" for v in vals],
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=10 if len(labels) > 8 else 12, color=text_colors, family=MONO_STACK),
            customdata=hover_customdata,
            hoverinfo="skip",
            showlegend=False,
        )
    )

    _finalize_top_bar_chart(
        fig,
        labels=labels,
        editeurs=editeurs,
        opacities=opacities,
        title="Latence moyenne (s)",
        subtitle="Durée moyenne d'une exécution",
        yaxis_title="Secondes (s)",
        color_map=cmap,
    )
    fig.update_yaxes(range=[0, max_y * 1.24], ticksuffix="s")
    return fig


def build_top_cost_bar_chart(
    df_bench: pd.DataFrame,
    include_failed_cost: bool = False,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Carte 3 (Haut) : Coût total (USD) par modèle avec trace de fond pleine hauteur en index 0."""
    fig = go.Figure()
    cost_col = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    if df_bench.empty:
        apply_aa_layout(fig, "Coût total (USD)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid[cost_col] = pd.to_numeric(valid[cost_col], errors="coerce").fillna(0.0)
    valid = valid.sort_values(cost_col, ascending=True)
    if valid.empty:
        apply_aa_layout(fig, "Coût total (USD)", height=430, show_legend=False)
        return _add_empty_annotation(fig)

    labels = (valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)).tolist()
    editeurs = valid["editeur"].astype(str).tolist()
    cmap = provider_color_map if provider_color_map is not None else build_provider_color_map(editeurs)
    model_ids = [_safe_int(mid) for mid in valid["id_modele"]]
    colors = [get_provider_color(ed, color_map=cmap) for ed in editeurs]
    vals = valid[cost_col].astype(float).tolist()
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in valid["id_modele"]]
    text_colors = [
        "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "#A1A1AA"
        for mid in valid["id_modele"]
    ]
    max_y = max(vals) if vals and max(vals) > 0 else 1.0
    hover_customdata = [
        [lbl, ed, f"Coût total : <b>${v:.4f}</b>", mid]
        for lbl, ed, v, mid in zip(labels, editeurs, vals, model_ids)
    ]

    # 1re trace (index 0, DERRIÈRE la barre colorée en SVG)
    fig.add_trace(
        go.Bar(
            x=labels,
            y=[max_y * 1.15] * len(labels),
            marker=dict(color="rgba(0,0,0,0)", line=dict(width=0)),
            customdata=hover_customdata,
            hovertemplate="<b>%{customdata[0]}</b> (%{customdata[1]})<br>%{customdata[2]}<extra></extra>",
            showlegend=False,
        )
    )
    # 2e trace (index 1, AU-DESSUS du halo)
    fig.add_trace(
        go.Bar(
            x=labels,
            y=vals,
            marker=dict(color=colors, opacity=opacities, line=dict(width=0)),
            text=[f"${v:.2f}" for v in vals],
            textposition="outside",
            cliponaxis=False,
            textfont=dict(size=10 if len(labels) > 8 else 12, color=text_colors, family=MONO_STACK),
            customdata=hover_customdata,
            hoverinfo="skip",
            showlegend=False,
        )
    )

    _finalize_top_bar_chart(
        fig,
        labels=labels,
        editeurs=editeurs,
        opacities=opacities,
        title="Coût total (USD)",
        subtitle="Budget cumulé",
        yaxis_title="Coût (USD)",
        color_map=cmap,
    )
    fig.update_yaxes(range=[0, max_y * 1.24], tickprefix="$")
    return fig


# ============================================================================
# Graphiques analytiques détaillés (height=490)
# ============================================================================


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


def _compute_smart_text_positions(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    log_x: bool = True,
) -> dict[Any, str]:
    """Calcule dynamiquement textposition selon la proximité entre points voisins pour éviter tout chevauchement."""
    if df.empty:
        return {}
    xs = [
        math.log10(max(float(v), 0.04)) if log_x else float(v)
        for v in df[x_col]
    ]
    ys = [float(v) for v in df[y_col]]
    x_span = max(max(xs) - min(xs), 1e-3)
    y_span = max(max(ys) - min(ys), 1.0)
    norm_pts = [((x - min(xs)) / x_span, (y - min(ys)) / y_span) for x, y in zip(xs, ys)]
    idxs = list(df.index)

    candidates = [
        "top center",
        "bottom center",
        "top right",
        "bottom right",
        "top left",
        "middle right",
        "bottom left",
    ]
    order = sorted(range(len(idxs)), key=lambda i: (norm_pts[i][0], -norm_pts[i][1]))
    assigned: dict[Any, str] = {}
    used_near: list[tuple[float, float, str]] = []

    for i in order:
        nx, ny = norm_pts[i]
        preferred = (
            ["bottom center", "middle right", "top center", "bottom right", "top left"]
            if ny > 0.88
            else candidates
        )
        chosen = preferred[0]
        for cand in preferred:
            conflict = False
            for ux, uy, upos in used_near:
                dist = math.hypot(nx - ux, ny - uy)
                if dist < 0.24 and cand == upos:
                    conflict = True
                    break
                if abs(nx - ux) < 0.16 and 0 < (uy - ny) < 0.22 and cand.startswith("top"):
                    conflict = True
                    break
                if abs(nx - ux) < 0.16 and 0 < (ny - uy) < 0.22 and cand.startswith("bottom"):
                    conflict = True
                    break
            if not conflict:
                chosen = cand
                break
        assigned[idxs[i]] = chosen
        used_near.append((nx, ny, chosen))
    return assigned


def build_pareto_f1_cost_chart(
    df_bench: pd.DataFrame,
    include_failed_cost: bool = False,
    log_x: bool = True,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Graphe Pareto : points circulaires uniformes (size=10), couleurs éditeur, Quadrant optimal & marges 12 %."""
    fig = go.Figure()
    cost_col = "cout_total_avec_echecs_usd" if include_failed_cost else "cout_total_usd"
    pareto_subtitle = "Score F1 selon le coût total (frontière de Pareto en pointillés)"
    if df_bench.empty:
        apply_aa_layout(
            fig,
            "Compromis Qualité / Coût (Score F1 vs Coût USD)",
            subtitle=pareto_subtitle,
            height=490,
            show_legend=False,
            lock_axes=False,
        )
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid[cost_col] = pd.to_numeric(valid[cost_col], errors="coerce")
    valid = valid.dropna(subset=["f1_global", cost_col])
    if valid.empty:
        apply_aa_layout(
            fig,
            "Compromis Qualité / Coût (Score F1 vs Coût USD)",
            subtitle=pareto_subtitle,
            height=490,
            show_legend=False,
            lock_axes=False,
        )
        return _add_empty_annotation(fig)

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["modele_label"] = valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)
    valid["x_plot"] = valid[cost_col].clip(lower=0.05) if log_x else valid[cost_col]

    # Rectangle vert doux rgba(34, 197, 94, 0.08) pour le Quadrant optimal en haut à gauche
    q_x0 = 0.04 if log_x else 0.0
    q_x1 = 1.25
    fig.add_shape(
        type="rect",
        xref="x",
        yref="y",
        x0=q_x0,
        x1=q_x1,
        y0=72.0,
        y1=102.0,
        fillcolor="rgba(34, 197, 94, 0.08)",
        line=dict(color="rgba(34, 197, 94, 0.28)", width=1, dash="dot"),
        layer="below",
    )
    fig.add_annotation(
        x=math.log10(0.052) if log_x else 0.06,
        y=99.5,
        xref="x",
        yref="y",
        text="<b>Quadrant optimal</b> (F1 élevé · coût maîtrisé)",
        showarrow=False,
        xanchor="left",
        yanchor="top",
        font=dict(size=11, color="#15803D", family="Inter, sans-serif"),
    )

    pareto = _compute_pareto_frontier(valid, "x_plot", "f1_pct")
    if len(pareto) >= 2:
        fig.add_trace(
            go.Scatter(
                x=pareto["x_plot"].astype(float).tolist(),
                y=pareto["f1_pct"].astype(float).tolist(),
                mode="lines",
                name="Frontière de Pareto",
                line=dict(color="#52525B", width=1.8, dash="dash"),
                opacity=0.45 if focus_model_ids else 0.75,
                hoverinfo="skip",
            )
        )

    pos_map = _compute_smart_text_positions(valid, "x_plot", "f1_pct", log_x=log_x)
    cmap = (
        provider_color_map
        if provider_color_map is not None
        else build_provider_color_map(valid["editeur"].astype(str).tolist())
    )

    for editeur, group in valid.groupby("editeur", sort=False):
        opacities = [_model_opacity(mid, focus_model_ids, 0.96) for mid in group["id_modele"]]
        text_colors = [
            "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "rgba(24, 24, 27, 0.25)"
            for mid in group["id_modele"]
        ]
        positions = [pos_map.get(idx, "top center") for idx in group.index]

        custom_rows = [
            [
                str(r["modele_label"]),
                str(r["mode_utilisation"]),
                _safe_float(r[cost_col]),
                _safe_float(r["precision_globale"]),
                _safe_float(r["rappel_global"]),
                _safe_int(r["nb_executions_terminees"]),
                _safe_int(r["id_modele"]),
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
                cliponaxis=False,
                textfont=dict(size=11, color=text_colors),
                marker=dict(
                    size=10,
                    symbol="circle",
                    color=get_provider_color(str(editeur), color_map=cmap),
                    opacity=opacities,
                    line=dict(width=1.5, color="#FFFFFF"),
                ),
                customdata=custom_rows,
                hovertemplate=(
                    "<b>%{customdata[0]}</b> (%{customdata[1]})<br>"
                    "Score F1 : <b>%{y:.1f}%</b><br>"
                    "Coût réel : <b>$%{customdata[2]:.4f}</b><br>"
                    "Précision : %{customdata[3]:.1%} · Rappel : %{customdata[4]:.1%}<br>"
                    "Exécutions terminées : %{customdata[5]}<extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Compromis Qualité / Coût (Score F1 vs Coût USD)",
        subtitle=pareto_subtitle,
        height=490,
        xaxis_title="Coût total USD" + (" (échelle logarithmique)" if log_x else ""),
        yaxis_title="Score F1 global (%)",
        lock_axes=False,
    )
    fig.update_layout(dragmode="pan")
    if log_x:
        log_min = math.log10(0.05)
        log_max = math.log10(10.0)
        pad = (log_max - log_min) * 0.12
        fig.update_xaxes(
            type="log",
            tickmode="array",
            tickvals=[0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10],
            ticktext=["$0.05", "$0.10", "$0.20", "$0.50", "$1", "$2", "$5", "$10"],
            range=[log_min - pad, log_max + pad],
            fixedrange=False,
        )
    else:
        max_x = float(valid["x_plot"].max() or 1.0)
        if max_x <= 0:
            max_x = 1.0
        fig.update_xaxes(range=[-max_x * 0.12, max_x * 1.12], tickprefix="$", fixedrange=False)
    fig.update_yaxes(range=[0, 105], ticksuffix="%", fixedrange=False)
    return fig


def build_prf1_grouped_chart(
    df_bench: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
) -> go.Figure:
    """Graphe Barres groupées Précision / Rappel / Score F1 par modèle (height=490, hovermode='closest')."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Précision, Rappel et Score F1 (micro-moyenne)", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid = valid.sort_values("f1_global", ascending=False, na_position="last")
    if valid.empty:
        apply_aa_layout(fig, "Précision, Rappel et Score F1 (micro-moyenne)", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    labels = (valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)).tolist()
    model_ids = [_safe_int(mid) for mid in valid["id_modele"]]
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in valid["id_modele"]]
    text_colors = [
        "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "rgba(24, 24, 27, 0.25)"
        for mid in valid["id_modele"]
    ]
    custom_rows = [[lbl, mid] for lbl, mid in zip(labels, model_ids)]
    # Trace 0 neutre pour isoler la règle CSS .barlayer .trace:first-child réservée aux 3 bar charts du haut
    fig.add_trace(go.Bar(x=[], y=[], showlegend=False, hoverinfo="skip"))
    series = [
        ("Précision", "precision_globale", "#7C9EB2"),
        ("Rappel", "rappel_global", "#2E7D6B"),
        ("Score F1", "f1_global", "#334155"),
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
                marker=dict(color=color, opacity=opacities, line=dict(width=0)),
                text=texts,
                textposition="outside",
                cliponaxis=False,
                textfont=dict(size=10, color=text_colors, family=MONO_STACK),
                customdata=custom_rows,
                hovertemplate=f"<b>%{{x}}</b><br>{name} : <b>%{{y:.1f}}%</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Précision, Rappel et Score F1 (micro-moyenne)",
        subtitle="Comparaison des métriques de détection par modèle",
        height=490,
        xaxis_title="",
        yaxis_title="Score (%)",
        lock_axes=True,
    )
    fig.update_layout(barmode="group", bargap=0.22, bargroupgap=0.08, hovermode="closest")
    fig.update_xaxes(showgrid=False, showspikes=False)
    fig.update_yaxes(range=[0, 116], ticksuffix="%")
    _apply_dense_xaxis_if_needed(fig, len(labels))
    return fig


def build_scenario_heatmap_chart(
    df_matrix: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
) -> go.Figure:
    """Graphe Heatmap Modèle x Scénario : dégradé #EEF2FF -> #4F46E5 et affichage compact '0 FP' / '1 FP'."""
    fig = go.Figure()
    if df_matrix.empty:
        apply_aa_layout(
            fig,
            "Matrice de performance par Scénario (F1 % & Contrôle FP)",
            height=490,
            show_legend=False,
            lock_axes=True,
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
    models_df = (
        work.groupby(["id_modele", "modele_label"], as_index=False)["f1_score"]
        .mean()
        .sort_values("f1_score", ascending=True, na_position="first")
    )
    models_order = models_df["modele_label"].astype(str).tolist()
    model_id_by_label = {
        str(r["modele_label"]): _safe_int(r["id_modele"]) for _, r in models_df.iterrows()
    }

    x_labels = scenarios_order["scenario_label"].astype(str).tolist()
    z_vals: list[list[float]] = []
    hover_vals: list[list[str]] = []
    annotations: list[dict[str, Any]] = []

    n_cols = len(x_labels)
    n_rows = len(models_order)
    cell_font_size = 11 if n_cols <= 6 else (9.5 if n_cols <= 8 else 8.5)
    dyn_height = max(490, n_rows * 34 + 190)
    cell_gap = 4 if n_cols <= 7 else 2
    x_tick_angle = -18 if n_cols <= 6 else -35
    x_tick_size = 11 if n_cols <= 6 else 9.5
    max_model_len = max((len(m) for m in models_order), default=12)
    left_margin = 146 if max_model_len <= 22 else 178

    lookup = {
        (str(row["modele_label"]), str(row["scenario_label"])): row
        for _, row in work.iterrows()
    }
    for m_lbl in models_order:
        z_row: list[float] = []
        h_row: list[str] = []
        mid = model_id_by_label.get(m_lbl, -1)
        is_focused = (not focus_model_ids) or (mid in focus_model_ids)
        for _, s_row in scenarios_order.iterrows():
            s_lbl = str(s_row["scenario_label"])
            rec = lookup.get((m_lbl, s_lbl))
            nb_runs = _safe_int(rec.get("nb_runs"), 0) if rec is not None else 0
            if rec is None or nb_runs == 0:
                z_val = 0.0
                cell_txt = "-"
                h_row.append(f"<b>{m_lbl}</b><br>{s_lbl}<br>Aucune exécution terminée")
            elif _safe_int(rec["nb_attendus"]) == 0:
                fp_n = _safe_int(rec["sum_fp"])
                z_val = 100.0 if fp_n == 0 else max(12.0, 50.0 - fp_n * 15.0)
                cell_txt = f"{fp_n} FP"
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} (Scénario de contrôle sain)<br>"
                    f"Faux Positifs : <b>{fp_n} FP</b> · Rappel : NULL"
                )
            else:
                f1_pct = _safe_float(rec["f1_score"]) * 100.0
                z_val = f1_pct
                cell_txt = f"{f1_pct:.0f}%" if n_cols > 8 else f"{f1_pct:.1f}%"
                vp_n = _safe_int(rec["sum_vp"])
                fp_n = _safe_int(rec["sum_fp"])
                fn_n = _safe_int(rec["sum_fn"])
                h_row.append(
                    f"<b>{m_lbl}</b><br>{s_lbl} ({rec['difficulte']})<br>"
                    f"Score F1 : <b>{f1_pct:.1f}%</b><br>"
                    f"VP={vp_n} · FP={fp_n} · FN={fn_n}"
                )
            effective_z = float(z_val) if is_focused else float(z_val) * 0.28
            z_row.append(effective_z)
            if is_focused:
                txt_color = "#FFFFFF" if effective_z >= 58.0 else "#18181B"
            else:
                txt_color = "rgba(24, 24, 27, 0.35)"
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
                        size=cell_font_size,
                        color=txt_color,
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
                [0.0, "#EEF2FF"],
                [0.35, "#C7D2FE"],
                [0.70, "#818CF8"],
                [1.0, "#4F46E5"],
            ],
            zmin=0,
            zmax=100,
            xgap=cell_gap,
            ygap=cell_gap,
            colorbar=dict(
                title=dict(text="F1 %", font=dict(color="#18181B", size=11)),
                tickfont=dict(color="#18181B", family=MONO_STACK, size=10),
                ticksuffix="%",
            ),
        )
    )
    apply_aa_layout(
        fig,
        title="Matrice de performance par Scénario (F1 % & Contrôle FP)",
        subtitle="Score F1 (%) par scénario et Faux Positifs sur contrôle",
        height=dyn_height,
        show_legend=False,
        lock_axes=True,
    )
    fig.update_layout(
        annotations=annotations,
        margin=dict(l=left_margin, r=18, t=64, b=120 if n_cols > 6 else 88),
    )
    fig.update_xaxes(
        showgrid=False,
        tickangle=x_tick_angle,
        tickfont=dict(size=x_tick_size, color="#18181B", family=MONO_STACK),
        automargin=True,
        fixedrange=True,
        showspikes=False,
    )
    fig.update_yaxes(showgrid=False, automargin=True, fixedrange=True, showspikes=False)
    return fig


def build_f1_vs_latency_chart(
    df_bench: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Graphe 4 : Compromis Score F1 vs Durée moyenne d'exécution (min) : points circulaires & couleurs éditeurs."""
    fig = go.Figure()
    if df_bench.empty:
        apply_aa_layout(fig, "Score F1 vs Latence moyenne d'inférence", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    valid = df_bench[df_bench["nb_executions_terminees"].fillna(0) > 0].copy()
    valid["f1_global"] = pd.to_numeric(valid["f1_global"], errors="coerce")
    valid["duree_moyenne_secondes"] = pd.to_numeric(valid["duree_moyenne_secondes"], errors="coerce")
    valid = valid.dropna(subset=["f1_global", "duree_moyenne_secondes"])
    if valid.empty:
        apply_aa_layout(fig, "Score F1 vs Latence moyenne d'inférence", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    valid["f1_pct"] = valid["f1_global"] * 100.0
    valid["duree_min"] = valid["duree_moyenne_secondes"] / 60.0
    valid["modele_label"] = valid["nom_modele"].astype(str) + " " + valid["modele_version"].astype(str)
    pos_map = _compute_smart_text_positions(valid, "duree_min", "f1_pct", log_x=False)
    cmap = (
        provider_color_map
        if provider_color_map is not None
        else build_provider_color_map(valid["editeur"].astype(str).tolist())
    )

    for editeur, group in valid.groupby("editeur", sort=False):
        opacities = [_model_opacity(mid, focus_model_ids, 0.96) for mid in group["id_modele"]]
        text_colors = [
            "#18181B" if (not focus_model_ids or _safe_int(mid) in focus_model_ids) else "rgba(24, 24, 27, 0.25)"
            for mid in group["id_modele"]
        ]
        positions = [pos_map.get(idx, "top center") for idx in group.index]
        custom_rows = [
            [
                str(r["modele_label"]),
                _safe_float(r["duree_moyenne_secondes"]),
                str(r["mode_utilisation"]),
                _safe_int(r["id_modele"]),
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
                textposition=positions,
                cliponaxis=False,
                textfont=dict(size=11, color=text_colors),
                marker=dict(
                    size=10,
                    symbol="circle",
                    color=get_provider_color(str(editeur), color_map=cmap),
                    opacity=opacities,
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
        subtitle="Précision de l'audit selon la durée moyenne d'analyse",
        height=490,
        xaxis_title="Durée moyenne par exécution (minutes)",
        yaxis_title="Score F1 global (%)",
        lock_axes=True,
    )
    min_x = float(valid["duree_min"].min() or 0.0)
    max_x = float(valid["duree_min"].max() or 10.0)
    span_x = max(max_x - min_x, 1.0)
    fig.update_xaxes(range=[min_x - span_x * 0.12, max_x + span_x * 0.12])
    fig.update_yaxes(range=[0, 105], ticksuffix="%")
    return fig


def build_rg08_proofs_chart(
    df_rg08: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
) -> go.Figure:
    """Graphe 5 : Audit RG-08 : Palette éditoriale douce (vert sauge, bleu-gris, corail doux, ardoise clair)."""
    fig = go.Figure()
    if df_rg08.empty:
        apply_aa_layout(fig, "Détections par modèle et statut de preuve", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    x_labels = df_rg08["modele_label"].astype(str).tolist()
    model_ids = [_safe_int(mid) for mid in df_rg08["id_modele"]]
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in df_rg08["id_modele"]]
    custom_rows = [[lbl, mid] for lbl, mid in zip(x_labels, model_ids)]
    # Trace 0 neutre pour isoler la règle CSS .barlayer .trace:first-child réservée aux 3 bar charts du haut
    fig.add_trace(go.Bar(x=[], y=[], showlegend=False, hoverinfo="skip"))
    stacks = [
        ("VP Confirmée", "vp_confirmees", "#2E7D6B"),
        ("VP Non confirmée", "vp_non_confirmees", "#7C9EB2"),
        ("FP Confirmé (à auditer)", "fp_confirmes", "#D97757"),
        ("FP Non confirmé", "fp_non_confirmes", "#CBD5E1"),
    ]
    for label, col, color in stacks:
        y_vals = pd.to_numeric(df_rg08[col], errors="coerce").fillna(0).astype(int).tolist()
        fig.add_trace(
            go.Bar(
                name=label,
                x=x_labels,
                y=y_vals,
                marker=dict(color=color, opacity=opacities),
                customdata=custom_rows,
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>%{{y}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Détections par modèle et statut de preuve",
        subtitle="Vrais positifs confirmés vs faux positifs à auditer",
        height=490,
        yaxis_title="Détections",
        lock_axes=True,
    )
    fig.update_layout(barmode="stack", hovermode="closest")
    fig.update_xaxes(showgrid=False, showspikes=False)
    _apply_dense_xaxis_if_needed(fig, len(x_labels))
    return fig


def build_cost_breakdown_chart(
    df_tariffs: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
) -> go.Figure:
    """Graphe 6A : Structure des coûts API (RG-05) : Palette douce (ardoise, indigo doux, bleu ciel, rose corail)."""
    fig = go.Figure()
    if df_tariffs.empty:
        apply_aa_layout(fig, "Coût cumulé par modèle et type de tokens", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    work = df_tariffs.copy()
    for c in ["cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"]:
        work[c] = pd.to_numeric(work[c], errors="coerce").fillna(0.0)

    term = work[work["statut"] == "terminee"]
    fail = work[work["statut"] == "echouee"]

    by_model = (
        term.groupby(["id_modele", "modele_label"], as_index=False)[
            ["cout_input_usd", "cout_output_usd", "cout_cache_usd", "cout_total_usd"]
        ].sum()
    )
    fail_by_model = (
        fail.groupby(["id_modele", "modele_label"], as_index=False)["cout_total_usd"]
        .sum()
        .rename(columns={"cout_total_usd": "cout_echouees_usd"})
    )
    merged = by_model.merge(fail_by_model, on=["id_modele", "modele_label"], how="outer").fillna(0.0)
    if merged.empty:
        apply_aa_layout(fig, "Coût cumulé par modèle et type de tokens", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    merged["budget_total"] = merged["cout_total_usd"] + merged["cout_echouees_usd"]
    merged = merged.sort_values("budget_total", ascending=False)

    x_labels = merged["modele_label"].astype(str).tolist()
    model_ids = [_safe_int(mid) for mid in merged["id_modele"]]
    opacities = [_model_opacity(mid, focus_model_ids, 1.0) for mid in merged["id_modele"]]
    custom_rows = [[lbl, mid] for lbl, mid in zip(x_labels, model_ids)]
    # Trace 0 neutre pour isoler la règle CSS .barlayer .trace:first-child réservée aux 3 bar charts du haut
    fig.add_trace(go.Bar(x=[], y=[], showlegend=False, hoverinfo="skip"))
    parts = [
        ("Input hors cache (terminées)", "cout_input_usd", "#334155"),
        ("Output (terminées)", "cout_output_usd", "#6366F1"),
        ("Lecture cache (terminées)", "cout_cache_usd", "#38BDF8"),
        ("Exécutions échouées", "cout_echouees_usd", "#FB7185"),
    ]
    for label, col, color in parts:
        fig.add_trace(
            go.Bar(
                name=label,
                x=x_labels,
                y=merged[col].astype(float).tolist(),
                marker=dict(color=color, opacity=opacities),
                customdata=custom_rows,
                hovertemplate=f"<b>%{{x}}</b><br>{label} : <b>$%{{y:.4f}}</b><extra></extra>",
            )
        )

    apply_aa_layout(
        fig,
        title="Coût cumulé par modèle et type de tokens",
        subtitle="Entrée, génération, cache et exécutions échouées",
        height=490,
        yaxis_title="Coût cumulé (USD)",
        lock_axes=True,
    )
    fig.update_layout(barmode="stack", hovermode="closest")
    fig.update_xaxes(showgrid=False, showspikes=False)
    fig.update_yaxes(tickprefix="$")
    _apply_dense_xaxis_if_needed(fig, len(x_labels))
    return fig


def build_tariff_history_chart(
    df_tariffs: pd.DataFrame,
    focus_model_ids: set[int] | None = None,
    provider_color_map: Mapping[str, str] | None = None,
) -> go.Figure:
    """Graphe 6B : Évolution historique des tarifs appliqués avec couleurs par éditeur."""
    fig = go.Figure()
    if df_tariffs.empty:
        apply_aa_layout(fig, "Tarifs API au fil des exécutions", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    api_only = df_tariffs[df_tariffs["mode_utilisation"] == "API"].copy()
    if api_only.empty:
        apply_aa_layout(fig, "Tarifs API au fil des exécutions", height=490, show_legend=False)
        return _add_empty_annotation(fig)

    seen_providers: dict[str, int] = {}
    dash_styles = ["solid", "dash", "dot"]
    cmap = (
        provider_color_map
        if provider_color_map is not None
        else build_provider_color_map(api_only["editeur"].astype(str).tolist())
    )

    for (id_modele, modele_label, editeur), grp in api_only.groupby(
        ["id_modele", "modele_label", "editeur"], sort=False
    ):
        grp = grp.sort_values("date_heure_debut")
        ed_str = str(editeur)
        occ_idx = seen_providers.get(ed_str, 0)
        seen_providers[ed_str] = occ_idx + 1
        color = get_provider_color(ed_str, color_map=cmap)
        dash = dash_styles[occ_idx % len(dash_styles)]
        trace_opacity = _model_opacity(id_modele, focus_model_ids, 1.0)
        x_dates = [
            pd.Timestamp(d).strftime("%Y-%m-%d %H:%M:%S") if pd.notna(d) else ""
            for d in grp["date_heure_debut"]
        ]
        y_vals = (
            pd.to_numeric(grp["tarif_input_hors_cache_historique"], errors="coerce")
            .fillna(0.0)
            .astype(float)
            .tolist()
        )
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
                opacity=trace_opacity,
                line=dict(color=color, width=2.4, shape="hv", dash=dash),
                marker=dict(size=7, color=color, symbol="circle", line=dict(width=1.2, color="#FFFFFF")),
                customdata=custom_rows,
                hovertemplate=(
                    f"<b>{modele_label}</b> ({ed_str})<br>"
                    "Date : %{x}<br>"
                    "Tarif Input : <b>$%{y:.4f}</b>/1M<br>"
                    "Tarif Output : $%{customdata[0]:.4f}/1M · Cache : $%{customdata[1]:.4f}/1M<extra></extra>"
                ),
            )
        )

    apply_aa_layout(
        fig,
        title="Tarifs API au fil des exécutions",
        subtitle="Prix Input ($/1M tokens) appliqué à la date de chaque test",
        height=490,
        yaxis_title="Tarif Input ($ / 1M tokens)",
        lock_axes=True,
    )
    fig.update_yaxes(tickprefix="$")
    return fig


def is_exportable_figure(fig: go.Figure | None) -> bool:
    """Vérifie qu'une figure Plotly existe et contient au moins une trace de données non vide."""
    if fig is None or not hasattr(fig, "data") or len(fig.data) == 0:
        return False
    for trace in fig.data:
        for attr in ("x", "y", "z"):
            vals = getattr(trace, attr, None)
            if vals is not None and len(vals) > 0:
                return True
    return False


_KALEIDO_CHROME_ATTEMPTED = False


def _ensure_kaleido_chrome() -> None:
    """Télécharge Chromium via Kaleido une seule fois si aucun navigateur système n'est détecté."""
    global _KALEIDO_CHROME_ATTEMPTED
    if _KALEIDO_CHROME_ATTEMPTED:
        return
    _KALEIDO_CHROME_ATTEMPTED = True
    try:
        from choreographer.browsers.chromium import Chromium

        if Chromium.find_browser(skip_local=False):
            return
    except Exception:
        pass
    try:
        import kaleido

        kaleido.get_chrome_sync()
    except Exception:
        pass


def render_figure_png_bytes(
    fig: go.Figure,
    width: int = 1280,
    height: int = 680,
    scale: int = 2,
) -> bytes:
    """Convertit une figure Plotly en bytes PNG haute définition en mémoire."""
    export_fig = go.Figure(fig)
    export_fig.update_layout(
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        width=width,
        height=height,
    )
    try:
        return export_fig.to_image(format="png", width=width, height=height, scale=scale)
    except Exception:
        _ensure_kaleido_chrome()
        import kaleido

        return kaleido.calc_fig_sync(
            export_fig.to_plotly_json(),
            opts={"format": "png", "width": width, "height": height, "scale": scale},
        )


def _render_figures_batch_png_bytes(
    valid_figures: list[tuple[str, go.Figure]],
    width: int,
    height: int,
    scale: int,
) -> dict[str, bytes]:
    """Rend un lot de figures Plotly en PNG HD en 1 seul appel Kaleido Chromium (Opt. 6)."""
    import kaleido

    if not hasattr(kaleido, "write_fig_from_object_sync"):
        raise RuntimeError("API batch Kaleido indisponible")

    with tempfile.TemporaryDirectory(prefix="eval_iot_figs_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        batch: list[dict[str, Any]] = []
        out_items: list[tuple[str, Path]] = []
        for idx, (filename, fig) in enumerate(valid_figures):
            export_fig = go.Figure(fig)
            export_fig.update_layout(
                paper_bgcolor="#FFFFFF",
                plot_bgcolor="#FFFFFF",
                width=width,
                height=height,
            )
            out_path = tmp_root / f"{idx:03d}_{Path(filename).name}"
            batch.append(
                {
                    "fig": export_fig.to_plotly_json(),
                    "path": str(out_path),
                    "opts": {"format": "png", "width": width, "height": height, "scale": scale},
                }
            )
            out_items.append((filename, out_path))

        try:
            kaleido.write_fig_from_object_sync(batch)
        except Exception:
            _ensure_kaleido_chrome()
            kaleido.write_fig_from_object_sync(batch)

        rendered: dict[str, bytes] = {}
        for filename, out_path in out_items:
            if out_path.is_file() and out_path.stat().st_size > 0:
                rendered[filename] = out_path.read_bytes()
        return rendered


def build_figures_zip_bytes(
    figures: Iterable[tuple[str, go.Figure | None]],
    width: int = 1280,
    height: int = 680,
    scale: int = 2,
    errors_out: list[str] | None = None,
) -> tuple[bytes, list[str]]:
    """Génère en mémoire une archive ZIP contenant les figures PNG HD valides (rendu batch Kaleido, Opt. 6)."""
    valid_figures: list[tuple[str, go.Figure]] = [
        (filename, fig)
        for filename, fig in figures
        if fig is not None and is_exportable_figure(fig)
    ]

    rendered_map: dict[str, bytes] = {}
    if valid_figures:
        try:
            rendered_map = _render_figures_batch_png_bytes(
                valid_figures,
                width=width,
                height=height,
                scale=scale,
            )
        except Exception:
            rendered_map = {}

    buf = io.BytesIO()
    exported_names: list[str] = []
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, fig in valid_figures:
            png_bytes = rendered_map.get(filename)
            if not png_bytes:
                try:
                    png_bytes = render_figure_png_bytes(fig, width=width, height=height, scale=scale)
                except Exception as exc:
                    if errors_out is not None:
                        errors_out.append(f"{filename}: {type(exc).__name__}: {exc}")
                    continue
            if png_bytes:
                zf.writestr(filename, png_bytes)
                exported_names.append(filename)
    buf.seek(0)
    return buf.getvalue(), exported_names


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
