"""Charte graphique éditoriale Artificial Analysis (Light Mode) : Onglets pilules & Sidebar propre."""

from __future__ import annotations

import html
import inspect
import json
import time
from typing import Any, Iterable, Literal, Mapping
import zlib
import streamlit as st

from src.ui.logos import get_lucide_svg, get_provider_logo_html, resolve_provider_key

_CONTAINER_SUPPORTS_HORIZONTAL = "horizontal" in inspect.signature(st.container).parameters

# Palette éditoriale par éditeur officiel sur fond blanc #FFFFFF
AA_PALETTE: list[str] = [
    "#18181B",  # OpenAI Charcoal
    "#C27D63",  # Anthropic Terracotta
    "#22A055",  # Google Green
    "#FF6A00",  # Alibaba / Qwen Orange
    "#0081FB",  # Meta Blue
    "#FA520F",  # Mistral Orange vif
    "#1D4ED8",  # DeepSeek Bleu roi
    "#334155",  # xAI Ardoise anthracite
    "#15803D",  # Cohere Vert profond
]

AA_TOKENS: dict[str, str] = {
    "bg": "#FFFFFF",
    "secondary": "#F5F5F5",
    "sidebar": "#F8FAFC",
    "pill_bar": "#F4F4F5",
    "ring": "#FFFFFF",
    "card": "#FFFFFF",
    "card_hover": "#F9FAFB",
    "border": "#E5E7EB",
    "border_strong": "#D1D5DB",
    "text": "#18181B",
    "muted": "#52525B",
    "subtle": "#71717A",
    "grid": "#F3F4F6",
    "charcoal": "#18181B",
    "indigo": "#4F46E5",
    "emerald": "#22A055",
    "amber": "#FF6A00",
    "sky": "#0081FB",
    "black": "#000000",
    "purple": "#4F46E5",
    "purple_light": "#818CF8",
    "purple_dark": "#3730A3",
    "plum": "#18181B",
    "blue": "#0081FB",
    "magenta": "#E11D48",
    "mint": "#22A055",
    "lime": "#22A055",
    "green_dark": "#15803D",
    "orange": "#FF6A00",
    "yellow": "#F59E0B",
    "destructive": "#EF4444",
}

PROVIDER_COLORS: dict[str, str] = {
    "Anthropic": "#C27D63",
    "Google": "#22A055",
    "OpenAI": "#18181B",
    "Alibaba": "#FF6A00",
    "Meta": "#0081FB",
    "Mistral": "#FA520F",
    "DeepSeek": "#1D4ED8",
    "xAI": "#334155",
    "Cohere": "#15803D",
}

# Palette de réserve ordonnée pour éditeurs inconnus (attribution sans remise, 0 collision avec PROVIDER_COLORS)
FALLBACK_COLOR_POOL: list[str] = [
    "#9333EA",  # Pourpre
    "#0891B2",  # Cyan
    "#DB2777",  # Rose magenta
    "#CA8A04",  # Jaune moutarde
    "#4F46E5",  # Indigo
    "#0D9488",  # Turquoise
    "#BE123C",  # Bordeaux
    "#65A30D",  # Vert lime
]
FALLBACK_OVERFLOW_COLOR = "#64748B"
FALLBACK_PROVIDER_COLORS = FALLBACK_COLOR_POOL

SEVERITY_COLORS: dict[str, str] = {
    "critique": "#18181B",
    "haute": "#FF6A00",
    "moyenne": "#C27D63",
    "faible": "#22A055",
}

STATUS_COLORS: dict[str, str] = {
    "terminee": "#22A055",
    "acceptee": "#22A055",
    "echouee": "#EF4444",
    "rejetee": "#EF4444",
    "en_cours": "#FF6A00",
    "non_verifiee": "#71717A",
}

FONT_STACK = "'suisseIntl', 'Inter', ui-sans-serif, system-ui, -apple-system, sans-serif"
MONO_STACK = "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace"


def build_provider_color_map(editors: Iterable[str]) -> dict[str, str]:
    """Construit une table éditeur -> couleur avec allocation déterministe sans remise pour les inconnus."""
    mapping: dict[str, str] = {}
    unknown_keys: set[str] = set()
    raw_by_low: dict[str, list[str]] = {}

    for raw in editors:
        if not raw:
            continue
        raw_str = str(raw).strip()
        if not raw_str:
            continue
        low = raw_str.lower()
        canonical = resolve_provider_key(raw_str)
        if canonical != "Default" and canonical in PROVIDER_COLORS:
            col = PROVIDER_COLORS[canonical]
            mapping[raw_str] = col
            mapping[low] = col
        else:
            unknown_keys.add(low)
            raw_by_low.setdefault(low, []).append(raw_str)

    available = list(FALLBACK_COLOR_POOL)
    for low in sorted(unknown_keys):
        chosen = available.pop(0) if available else FALLBACK_OVERFLOW_COLOR
        mapping[low] = chosen
        for raw_str in raw_by_low.get(low, []):
            mapping[raw_str] = chosen

    return mapping


def get_provider_color(
    editeur: str,
    color_map: Mapping[str, str] | None = None,
) -> str:
    """Retourne la couleur hex officielle de l'éditeur (ou une couleur sans collision si inconnu)."""
    if not editeur:
        return FALLBACK_OVERFLOW_COLOR
    raw_str = str(editeur).strip()
    low = raw_str.lower()
    if color_map is not None:
        if raw_str in color_map:
            return color_map[raw_str]
        if low in color_map:
            return color_map[low]
    canonical = resolve_provider_key(raw_str)
    if canonical != "Default" and canonical in PROVIDER_COLORS:
        return PROVIDER_COLORS[canonical]
    if raw_str in PROVIDER_COLORS:
        return PROVIDER_COLORS[raw_str]
    if color_map is not None:
        return FALLBACK_OVERFLOW_COLOR
    idx = zlib.crc32(low.encode("utf-8")) % len(FALLBACK_COLOR_POOL)
    return FALLBACK_COLOR_POOL[idx]


def inject_aa_theme() -> None:
    """Injecte le design system éditorial clair d'Artificial Analysis."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

        :root {{
            --background: 0 0% 100%;
            --foreground: 240 6% 10%;
            --border: 220 13% 91%;
            --secondary: 0 0% 96.1%;
            --aa-bg: #FFFFFF;
            --aa-secondary: #F5F5F5;
            --aa-sidebar: #F8FAFC;
            --aa-pill-bar: #F4F4F5;
            --aa-border: #E5E7EB;
            --aa-text: #18181B;
            --aa-muted: #52525B;
            --aa-subtle: #71717A;
            --aa-radius: 8px;
            --aa-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}

        /* Masquage de la barre d'outils développeur Streamlit, Deploy, menu et footer */
        [data-testid="stToolbarActions"],
        [data-testid="stDeployButton"],
        .stDeployButton,
        [data-testid="stMainMenu"],
        #MainMenu,
        [data-testid="stDecoration"],
        [data-testid="stStatusWidget"],
        footer,
        [data-testid="stFooter"] {{
            display: none !important;
            visibility: hidden !important;
            height: 0 !important;
            width: 0 !important;
            overflow: hidden !important;
        }}

        header[data-testid="stHeader"] {{
            background: transparent !important;
            border-bottom: none !important;
            height: 2.25rem !important;
        }}

        /* Visibilité permanente du bouton d'ouverture/fermeture de la sidebar */
        [data-testid="collapsedControl"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="stExpandSidebarButton"] {{
            display: flex !important;
            visibility: visible !important;
            opacity: 1 !important;
            z-index: 999999 !important;
            color: #18181B !important;
            background-color: #FFFFFF !important;
            border: 1px solid #E5E7EB !important;
            border-radius: 8px !important;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06) !important;
        }}

        html, body, .stApp {{
            font-family: {FONT_STACK};
            color: #18181B;
            background-color: #FFFFFF !important;
        }}

        /* 2. Sidebar #F8FAFC propre : zéro rectangle blanc parasite et survol doux */
        section[data-testid="stSidebar"] {{
            background-color: #F8FAFC !important;
            border-right: 1px solid #E5E7EB !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
        section[data-testid="stSidebar"] [data-testid="stElementContainer"],
        section[data-testid="stSidebar"] [data-testid="stLayoutWrapper"],
        section[data-testid="stSidebar"] [data-testid="stVerticalBlock"],
        section[data-testid="stSidebar"] [data-testid="stHorizontalBlock"] {{
            overflow: visible !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] .stWidgetLabel {{
            background: transparent !important;
            color: #18181B !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h1,
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h2,
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3 {{
            background: transparent !important;
            color: #18181B !important;
        }}
        section[data-testid="stSidebar"] label:hover,
        section[data-testid="stSidebar"] [data-baseweb="radio"] label:hover {{
            background-color: rgba(15, 23, 42, 0.05) !important;
            border-radius: 8px;
            color: #09090B !important;
        }}

        /* Badge de synchronisation Neon dans la sidebar */
        .aa-sync-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
            width: 100%;
            padding: 0.48rem 0.72rem;
            margin: 0.2rem 0 0.75rem 0;
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 9999px;
            font-size: 0.76rem;
            font-weight: 600;
            color: #18181B;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        .aa-sync-dot {{
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background-color: #22A055;
            box-shadow: 0 0 0 3px rgba(34, 160, 85, 0.16);
            flex-shrink: 0;
        }}

        /* Bouton pilule cliquable de reconnexion BDD dans la sidebar (même design que .aa-sync-badge) */
        .st-key-sidebar_reconnect_db_btn button,
        .st-key-sidebar_reconnect_db_btn_err button {{
            display: inline-flex !important;
            align-items: center !important;
            justify-content: flex-start !important;
            gap: 0.45rem !important;
            width: 100% !important;
            min-height: 0 !important;
            padding: 0.48rem 0.72rem !important;
            margin: 0.15rem 0 0.55rem 0 !important;
            background-color: #FFFFFF !important;
            border: 1px solid #E5E7EB !important;
            border-radius: 9999px !important;
            font-size: 0.76rem !important;
            font-weight: 600 !important;
            color: #18181B !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04) !important;
            transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease !important;
            cursor: pointer !important;
        }}
        .st-key-sidebar_reconnect_db_btn button p,
        .st-key-sidebar_reconnect_db_btn_err button p {{
            font-size: 0.76rem !important;
            font-weight: 600 !important;
            color: #18181B !important;
            margin: 0 !important;
            line-height: 1.25 !important;
            text-align: left !important;
        }}
        .st-key-sidebar_reconnect_db_btn button::before {{
            content: "";
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background-color: #22A055;
            box-shadow: 0 0 0 3px rgba(34, 160, 85, 0.16);
            flex-shrink: 0;
        }}
        .st-key-sidebar_reconnect_db_btn button:hover {{
            border-color: #22A055 !important;
            background-color: #F0FDF4 !important;
            box-shadow: 0 2px 6px rgba(34, 160, 85, 0.14) !important;
        }}
        .st-key-sidebar_reconnect_db_btn_err button {{
            border-color: #FECACA !important;
            background-color: #FEF2F2 !important;
        }}
        .st-key-sidebar_reconnect_db_btn_err button::before {{
            content: "";
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background-color: #DC2626;
            box-shadow: 0 0 0 3px rgba(220, 38, 38, 0.18);
            flex-shrink: 0;
        }}
        .st-key-sidebar_reconnect_db_btn_err button:hover {{
            border-color: #DC2626 !important;
            background-color: #FEE2E2 !important;
        }}

        /* Métriques dans la sidebar */
        section[data-testid="stSidebar"] [data-testid="stMetric"] {{
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 8px;
            padding: 0.48rem 0.65rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        section[data-testid="stSidebar"] [data-testid="stMetricValue"] {{
            font-family: {MONO_STACK};
            font-variant-numeric: tabular-nums;
            font-size: 1.15rem !important;
            font-weight: 700 !important;
            color: #18181B !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMetricLabel"] {{
            color: #52525B !important;
            font-size: 0.74rem !important;
        }}

        .block-container {{
            padding-top: 1.15rem;
            padding-bottom: 2.5rem;
            max-width: 1440px;
        }}

        /* En-tête applicatif éditorial */
        .aa-hero {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            padding: 1.1rem 1.35rem;
            margin-bottom: 1.1rem;
            background-color: #FAFAFA;
            border: 1px solid #E5E7EB;
            border-radius: 10px;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        .aa-hero-title {{
            font-size: 1.45rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            margin: 0;
            color: #18181B !important;
            display: flex;
            align-items: center;
            gap: 0.55rem;
        }}
        .aa-hero-sub {{
            font-size: 0.85rem;
            color: #52525B;
            margin-top: 0.22rem;
        }}

        /* Cartes KPI blanches épurées */
        .aa-kpi-card {{
            position: relative;
            box-sizing: border-box;
            min-width: 0;
            width: 100%;
            overflow: hidden;
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 10px;
            padding: 0.95rem 1.1rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
            transition: border-color 0.2s ease, box-shadow 0.2s ease;
        }}
        .aa-kpi-card:hover {{
            border-color: #18181B;
            box-shadow: 0 4px 12px 0 rgba(0, 0, 0, 0.06);
        }}
        .aa-kpi-label {{
            font-size: 0.71rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #52525B;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .aa-kpi-value {{
            font-family: {MONO_STACK};
            font-variant-numeric: tabular-nums;
            font-size: 1.7rem;
            font-weight: 700;
            color: #18181B;
            line-height: 1.2;
            margin-top: 0.35rem;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}
        .aa-kpi-sub {{
            font-size: 0.75rem;
            color: #52525B;
            margin-top: 0.42rem;
            display: flex;
            align-items: center;
            gap: 0.4rem;
            flex-wrap: wrap;
            min-width: 0;
            max-width: 100%;
        }}
        .aa-kpi-sub > span:not(.aa-badge) {{
            min-width: 0;
            max-width: 100%;
            overflow-wrap: anywhere;
        }}

        /* Fiche Modèle Focus comparatif */
        .aa-focus-strip {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.65rem;
            align-items: center;
            padding: 0.75rem 1rem;
            margin-bottom: 0.95rem;
            background-color: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-left: 4px solid #18181B;
            border-radius: 8px;
        }}
        .aa-model-chip {{
            display: inline-flex;
            align-items: center;
            gap: 0.48rem;
            padding: 0.32rem 0.72rem;
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 9999px;
            font-size: 0.8rem;
            font-weight: 600;
            color: #18181B;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        .aa-rank-pill {{
            background-color: #18181B;
            color: #FFFFFF;
            font-family: {MONO_STACK};
            font-size: 0.7rem;
            font-weight: 700;
            padding: 0.1rem 0.48rem;
            border-radius: 9999px;
        }}

        /* Badges pilules 9999px (troncature propre sans débordement hors carte) */
        .aa-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
            padding: 0.16rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.72rem;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            border: 1px solid transparent;
            box-sizing: border-box;
            max-width: 100%;
            min-width: 0;
            overflow: hidden;
            white-space: nowrap;
        }}
        .aa-badge-text {{
            display: block;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            min-width: 0;
        }}
        .aa-badge-purple {{
            background-color: #F4F4F5;
            color: #18181B;
            border-color: #D4D4D8;
        }}
        .aa-badge-mint {{
            background-color: #ECFDF5;
            color: #15803D;
            border-color: #A7F3D0;
        }}
        .aa-badge-orange {{
            background-color: #FFF7ED;
            color: #C2410C;
            border-color: #FED7AA;
        }}
        .aa-badge-danger {{
            background-color: #FEF2F2;
            color: #DC2626;
            border-color: #FECACA;
        }}
        .aa-badge-neutral {{
            background-color: #F4F4F5;
            color: #18181B;
            border-color: #E4E4E7;
        }}

        /* 1. Onglets pilules propres (statiques, sans animation glissante) */
        [data-baseweb="tab-list"] {{
            display: inline-flex !important;
            align-items: center !important;
            gap: 6px !important;
            background-color: #F4F4F5 !important;
            padding: 4px !important;
            border-radius: 9999px !important;
            border-bottom: none !important;
            width: fit-content !important;
            margin-bottom: 1.15rem !important;
        }}
        [data-baseweb="tab-highlight"],
        [data-baseweb="tab-border"] {{
            display: none !important;
        }}
        button[role="tab"] {{
            background-color: transparent !important;
            color: #52525B !important;
            font-weight: 500 !important;
            border: none !important;
            border-radius: 9999px !important;
            padding: 8px 20px !important;
            min-height: 38px !important;
            box-shadow: none !important;
            white-space: nowrap !important;
            transition: background-color 0.15s ease, color 0.15s ease !important;
        }}
        button[role="tab"] p,
        button[role="tab"] span,
        button[role="tab"] div {{
            color: inherit !important;
            font-weight: inherit !important;
            background: transparent !important;
            margin: 0 !important;
        }}
        button[role="tab"]:hover:not([aria-selected="true"]) {{
            background-color: rgba(0, 0, 0, 0.05) !important;
            color: #18181B !important;
        }}
        button[role="tab"][aria-selected="true"] {{
            background-color: #18181B !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}
        button[role="tab"][aria-selected="true"] p,
        button[role="tab"][aria-selected="true"] span,
        button[role="tab"][aria-selected="true"] div {{
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}

        /* Barre de navigation principale pilules (st.segmented_control, charte Artificial Analysis) */
        [data-testid="stButtonGroup"] {{
            margin-bottom: 1.05rem !important;
        }}
        [data-testid="stButtonGroup"] [data-baseweb="button-group"] {{
            display: inline-flex !important;
            flex-wrap: wrap !important;
            align-items: center !important;
            gap: 6px !important;
            background-color: #F4F4F5 !important;
            padding: 4px !important;
            border-radius: 9999px !important;
            border: 1px solid #E5E7EB !important;
            width: fit-content !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_control"],
        [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] {{
            border-radius: 9999px !important;
            border: none !important;
            padding: 8px 18px !important;
            min-height: 38px !important;
            box-shadow: none !important;
            white-space: nowrap !important;
            transition: background-color 0.15s ease, color 0.15s ease !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_control"] {{
            background-color: transparent !important;
            color: #52525B !important;
            font-weight: 500 !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_control"]:hover {{
            background-color: rgba(0, 0, 0, 0.05) !important;
            color: #18181B !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] {{
            background-color: #18181B !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] p,
        [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] span,
        [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] div {{
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}
        [data-testid="stButtonGroup"] button[kind="segmented_control"] p,
        [data-testid="stButtonGroup"] button[kind="segmented_control"] span,
        [data-testid="stButtonGroup"] button[kind="segmented_control"] div {{
            color: inherit !important;
            font-weight: inherit !important;
            margin: 0 !important;
        }}

        /* Filtres radio horizontaux dans la sidebar (sans fond ovale gris parasite) */
        section[data-testid="stSidebar"] [role="radiogroup"] {{
            background: transparent !important;
            padding: 0 !important;
            box-shadow: none !important;
            display: flex !important;
            flex-wrap: nowrap !important;
            gap: 6px !important;
            border: none !important;
            width: 100% !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label {{
            flex: 1 1 auto;
            justify-content: center;
            background-color: #FFFFFF !important;
            color: #52525B !important;
            border: 1px solid #E5E7EB !important;
            border-radius: 9999px !important;
            padding: 6px 12px !important;
            min-height: 32px !important;
            margin: 0 !important;
            font-size: 0.82rem !important;
            font-weight: 500 !important;
            cursor: pointer;
            transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label > div:first-child {{
            display: none !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label p {{
            color: inherit !important;
            font-weight: inherit !important;
            font-size: 0.82rem !important;
            margin: 0 !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label:hover:not(:has(input:checked)) {{
            background-color: rgba(0, 0, 0, 0.05) !important;
            color: #18181B !important;
            border-radius: 9999px !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked) {{
            background-color: #18181B !important;
            border-color: #18181B !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
            font-weight: 600 !important;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08) !important;
        }}
        section[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked) p,
        section[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked) span {{
            color: #FFFFFF !important;
            font-weight: 600 !important;
        }}

        /* Tags des multiselect en pills noires */
        span[data-baseweb="tag"] {{
            background-color: #18181B !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
            font-weight: 500 !important;
        }}
        span[data-baseweb="tag"] span {{
            color: #FFFFFF !important;
        }}

        /* Inputs, Selectboxes, Multiselects */
        div[data-baseweb="select"] > div {{
            background-color: #FFFFFF !important;
            border-color: #E5E7EB !important;
            border-radius: 8px !important;
            color: #18181B !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.03);
        }}
        div[data-baseweb="select"] > div:hover,
        div[data-baseweb="select"] > div:focus-within {{
            border-color: #18181B !important;
        }}

        /* Boutons actifs & désactivés (button:disabled gris clair #E5E7EB, texte #6B7280) */
        .stButton > button, .stDownloadButton > button {{
            border-radius: 8px !important;
            border: 1px solid #E5E7EB !important;
            background-color: #FFFFFF !important;
            color: #18181B !important;
            font-weight: 600 !important;
            padding: 0.48rem 1rem !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
            transition: background-color 0.2s cubic-bezier(0.4, 0, 0.2, 1), color 0.2s ease !important;
        }}
        .stButton > button:hover:not(:disabled),
        .stDownloadButton > button:hover:not(:disabled) {{
            border-color: #18181B !important;
            background-color: #F4F4F5 !important;
            color: #18181B !important;
        }}
        .stButton > button[kind="primary"]:not(:disabled),
        .stDownloadButton > button[kind="primary"]:not(:disabled) {{
            background-color: #18181B !important;
            border-color: #18181B !important;
            color: #FFFFFF !important;
            border-radius: 8px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.08) !important;
        }}
        .stButton > button[kind="primary"]:not(:disabled) p,
        .stButton > button[kind="primary"]:not(:disabled) span,
        .stDownloadButton > button[kind="primary"]:not(:disabled) p,
        .stDownloadButton > button[kind="primary"]:not(:disabled) span {{
            color: #FFFFFF !important;
        }}
        .stButton > button[kind="primary"]:hover:not(:disabled),
        .stDownloadButton > button[kind="primary"]:hover:not(:disabled) {{
            background-color: #000000 !important;
            border-color: #000000 !important;
            color: #FFFFFF !important;
        }}
        .stButton > button:disabled,
        .stButton > button[disabled],
        .stButton > button[kind="primary"]:disabled,
        .stButton > button[kind="primary"][disabled],
        .stDownloadButton > button:disabled {{
            background: #E5E7EB !important;
            background-color: #E5E7EB !important;
            border: 1px solid #D1D5DB !important;
            color: #6B7280 !important;
            cursor: not-allowed !important;
            opacity: 1 !important;
            box-shadow: none !important;
        }}
        .stButton > button:disabled p,
        .stButton > button:disabled span,
        .stButton > button[disabled] p,
        .stButton > button[disabled] span,
        .stButton > button[kind="primary"]:disabled p,
        .stButton > button[kind="primary"]:disabled span {{
            color: #6B7280 !important;
        }}
        .st-key-del_exec_btn button:not(:disabled) {{
            background-color: #DC2626 !important;
            border-color: #DC2626 !important;
            color: #FFFFFF !important;
        }}
        .st-key-del_exec_btn button:not(:disabled) p,
        .st-key-del_exec_btn button:not(:disabled) span {{
            color: #FFFFFF !important;
        }}
        .st-key-del_exec_btn button:hover:not(:disabled) {{
            background-color: #B91C1C !important;
            border-color: #B91C1C !important;
            color: #FFFFFF !important;
        }}

        /* 3. Cadre droit net sur les cartes graphiques et suppression des scrollbars internes */
        [data-testid="stDataFrame"] {{
            border: 1px solid #E5E7EB;
            border-radius: 8px;
            overflow: hidden;
            font-variant-numeric: tabular-nums;
            background-color: #FFFFFF;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}

        [data-testid="stVerticalBlockBorderWrapper"],
        [data-testid="stVerticalBlockBorderWrapper"] > div,
        [data-testid="stPlotlyChart"] {{
            overflow: visible !important;
            height: auto !important;
            max-height: none !important;
        }}
        [data-testid="stVerticalBlockBorderWrapper"] {{
            box-sizing: border-box !important;
            border: 1px solid #E5E7EB !important;
            border-radius: 10px !important;
            background-color: #FFFFFF !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04) !important;
        }}
        [data-testid="stPlotlyChart"] {{
            box-sizing: border-box !important;
            width: 100% !important;
            background-color: #FFFFFF !important;
            border: 1px solid #E5E7EB;
            border-radius: 10px;
            padding: 0.4rem 0.5rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        [data-testid="stPlotlyChart"] > div,
        .stPlotlyChart {{
            box-sizing: border-box !important;
            width: 100% !important;
            height: auto !important;
            max-height: none !important;
            overflow: visible !important;
        }}
        [data-testid="stPlotlyChart"] ::-webkit-scrollbar,
        [data-testid="stVerticalBlockBorderWrapper"] ::-webkit-scrollbar {{
            display: none !important;
            width: 0 !important;
            height: 0 !important;
        }}

        /* Halo gris DERRIÈRE la barre au survol façon Artificial Analysis */
        .js-plotly-plot .plot .barlayer .trace:first-child .point path {{
            fill: rgba(0, 0, 0, 0) !important;
            transition: fill 0.12s ease;
        }}
        .js-plotly-plot .plot .barlayer .trace:first-child .point path:hover {{
            fill: rgba(15, 23, 42, 0.06) !important;
        }}

        [data-testid="stExpander"] {{
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB !important;
            border-radius: 8px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.04);
        }}
        [data-testid="stExpanderDetails"],
        [data-testid="stExpanderDetails"] [data-testid="stElementContainer"],
        [data-testid="stExpanderDetails"] [data-testid="stLayoutWrapper"],
        [data-testid="stExpanderDetails"] [data-testid="stMarkdownContainer"] {{
            overflow: visible !important;
        }}

        .aa-section-title {{
            font-size: 1.04rem;
            font-weight: 700;
            color: #18181B;
            letter-spacing: -0.01em;
            margin: 1.25rem 0 0.65rem 0;
            display: flex;
            align-items: center;
            gap: 0.45rem;
            flex-wrap: wrap;
        }}
        .aa-sidebar-heading {{
            position: relative;
            display: flex;
            align-items: center;
            gap: 0.45rem;
            font-size: 1.05rem;
            font-weight: 700;
            color: #18181B;
            letter-spacing: -0.01em;
            margin: 0.25rem 0 0.55rem 0;
            line-height: 1.3;
        }}
        .aa-toggle-label-wrap {{
            position: relative;
            display: flex;
            align-items: center;
            gap: 0.4rem;
            flex-wrap: wrap;
            font-size: 0.875rem;
            font-weight: 400;
            color: #18181B;
            line-height: 1.35;
            min-width: 0;
        }}
        .aa-help-tip {{
            position: relative;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 17px;
            height: 17px;
            border-radius: 9999px;
            border: 1px solid #D4D4D8;
            background-color: #FFFFFF;
            color: #71717A;
            font-family: {FONT_STACK};
            font-size: 0.68rem;
            font-weight: 600;
            line-height: 1;
            vertical-align: middle;
            cursor: help;
            flex-shrink: 0;
            user-select: none;
            transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
        }}
        .aa-help-tip:hover,
        .aa-help-tip:focus {{
            border-color: #18181B;
            color: #18181B;
            background-color: #F4F4F5;
            outline: none;
        }}
        .aa-help-tip .aa-help-bubble {{
            visibility: hidden;
            opacity: 0;
            pointer-events: none;
            position: absolute;
            width: max-content;
            max-width: min(320px, 44vw);
            padding: 0.45rem 0.68rem;
            border-radius: 8px;
            background-color: #18181B !important;
            color: #FFFFFF !important;
            font-size: 0.75rem;
            font-weight: 400;
            line-height: 1.4;
            letter-spacing: 0;
            text-align: left;
            white-space: normal;
            box-shadow: 0 6px 18px rgba(0, 0, 0, 0.16);
            z-index: 99999;
            transition: opacity 0.12s ease;
        }}
        .aa-help-tip--top .aa-help-bubble {{
            left: 50%;
            bottom: calc(100% + 8px);
            transform: translateX(-50%);
        }}
        .aa-help-tip--right .aa-help-bubble {{
            left: calc(100% + 10px);
            top: 50%;
            bottom: auto;
            transform: translateY(-50%);
        }}
        .aa-help-tip--bottom .aa-help-bubble {{
            left: 50%;
            top: calc(100% + 8px);
            bottom: auto;
            transform: translateX(-50%);
        }}
        .aa-help-tip--sidebar-top {{
            position: static;
        }}
        .aa-help-tip--sidebar-top .aa-help-bubble {{
            left: 0;
            right: 0;
            bottom: calc(100% + 8px);
            top: auto;
            transform: none;
            width: auto;
            max-width: 100%;
            box-sizing: border-box;
        }}
        .aa-help-tip--sidebar-bottom {{
            position: static;
        }}
        .aa-help-tip--sidebar-bottom .aa-help-bubble {{
            left: -40px;
            right: 0;
            top: calc(100% + 8px);
            bottom: auto;
            transform: none;
            width: auto;
            max-width: none;
            box-sizing: border-box;
        }}
        .aa-help-tip:hover .aa-help-bubble,
        .aa-help-tip:focus .aa-help-bubble {{
            visibility: visible;
            opacity: 1;
        }}
        div[data-testid="stElementContainer"]:has(iframe[height="0"]) {{
            height: 0 !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden !important;
        }}
        .aa-section-dot {{
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background: #18181B;
            display: inline-block;
            flex-shrink: 0;
        }}
        .aa-chart-note {{
            font-size: 0.8rem;
            color: #52525B;
            background-color: #FAFAFA;
            border: 1px solid #E5E7EB;
            border-radius: 8px;
            padding: 0.5rem 0.75rem;
            margin-top: -0.35rem;
            margin-bottom: 0.85rem;
            line-height: 1.4;
        }}
        @media (max-width: 768px) {{
            [data-testid="stPlotlyChart"] {{
                overflow-x: auto;
                -webkit-overflow-scrolling: touch;
            }}
            [data-testid="stPlotlyChart"] .js-plotly-plot,
            [data-testid="stPlotlyChart"] .plot-container {{
                min-width: 680px;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_badge(text: str, tone: str = "neutral") -> str:
    """Construit le HTML d'un badge pilule sécurisé avec troncature propre et infobulle complète."""
    safe_text = html.escape(text, quote=True)
    tone_cls = (
        f"aa-badge-{tone}"
        if tone in {"purple", "mint", "orange", "danger", "neutral"}
        else "aa-badge-neutral"
    )
    return (
        f'<span class="aa-badge {tone_cls}" title="{safe_text}">'
        f'<span class="aa-badge-text">{safe_text}</span>'
        f'</span>'
    )


def render_sync_badge(label: str = "Base Neon synchronisée • PostgreSQL 16") -> None:
    """Affiche le badge de synchronisation PostgreSQL 16 dans la sidebar (sans URL brute)."""
    st.markdown(
        f"""
        <div class="aa-sync-badge">
            <span class="aa-sync-dot"></span>
            <span>{html.escape(label)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str,
    subtitle: str = "",
    badge: str = "",
    badge_tone: str = "purple",
) -> None:
    """Affiche une carte KPI claire avec bordure fine et typographie tabular-nums."""
    badge_html = render_badge(badge, badge_tone) if badge else ""
    safe_label = html.escape(label, quote=True)
    safe_value = html.escape(value, quote=True)
    sub_html = html.escape(subtitle, quote=True) if subtitle else ""
    st.markdown(
        f"""
        <div class="aa-kpi-card">
            <div class="aa-kpi-label" title="{safe_label}">{safe_label}</div>
            <div class="aa-kpi-value" title="{safe_value}">{safe_value}</div>
            <div class="aa-kpi-sub">{badge_html}<span title="{sub_html}">{sub_html}</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_scroll_anchor(anchor_id: str) -> None:
    """Place une ancre HTML invisible (avec marge haute) pour le scroll automatique fluide."""
    safe_id = html.escape(anchor_id, quote=True)
    st.markdown(
        f'<div id="{safe_id}" style="scroll-margin-top: 4rem; height: 0; margin: 0; padding: 0;"></div>',
        unsafe_allow_html=True,
    )


def trigger_scroll_to_anchor(anchor_id: str, nonce: Any = None) -> None:
    """Déclenche un défilement fluide (scrollIntoView) vers une ancre HTML via components.html."""
    import streamlit.components.v1 as components

    safe_id = json.dumps(str(anchor_id))
    safe_nonce = json.dumps(str(nonce if nonce is not None else time.time_ns()))
    components.html(
        f"""
        <script>
        (function() {{
            const anchorId = {safe_id};
            const scrollNonce = {safe_nonce};
            void scrollNonce;
            function scrollToTarget() {{
                try {{
                    const doc = (window.parent && window.parent.document) ? window.parent.document : document;
                    const target = doc.getElementById(anchorId);
                    if (target && typeof target.scrollIntoView === "function") {{
                        target.scrollIntoView({{ behavior: "smooth", block: "start" }});
                        return true;
                    }}
                }} catch (err) {{}}
                return false;
            }}
            window.requestAnimationFrame(function() {{
                window.setTimeout(function() {{
                    if (!scrollToTarget()) {{
                        window.setTimeout(scrollToTarget, 120);
                    }}
                }}, 50);
            }});
        }})();
        </script>
        """,
        height=0,
        scrolling=False,
    )


HelpPlacement = Literal["top", "right", "bottom", "sidebar-top", "sidebar-bottom"]


def build_help_tip_html(
    help_text: str | None,
    *,
    placement: HelpPlacement = "right",
) -> str:
    """Construit le HTML du composant unifié d'icône '?' et de son infobulle positionnée."""
    if not help_text:
        return ""
    safe_tip = html.escape(help_text, quote=True)
    pos_cls = (
        f"aa-help-tip--{placement}"
        if placement in {"top", "right", "bottom", "sidebar-top", "sidebar-bottom"}
        else "aa-help-tip--right"
    )
    return (
        f'<span class="aa-help-tip {pos_cls}" tabindex="0" aria-label="{safe_tip}">?'
        f'<span class="aa-help-bubble">{safe_tip}</span></span>'
    )


def render_sidebar_heading(
    title: str,
    *,
    icon: str = "database",
    help_text: str | None = None,
) -> None:
    """Affiche un titre de section dans la sidebar avec l'icône '?' unifiée ouvrant au-dessus."""
    svg_html = get_lucide_svg(icon, size=17, color="#18181B")
    tip_html = build_help_tip_html(help_text, placement="sidebar-top")
    st.markdown(
        f'<div class="aa-sidebar-heading">{svg_html}<span>{html.escape(title)}</span>{tip_html}</div>',
        unsafe_allow_html=True,
    )


def render_toggle_with_help(
    label: str,
    *,
    value: bool = False,
    key: str,
    help_text: str | None = None,
    placement: HelpPlacement = "right",
    icon_prefix: str = "",
) -> bool:
    """Affiche un st.toggle accompagné de l'icône '?' unifiée sans recourir au tooltip natif débordant."""
    tip_html = build_help_tip_html(help_text, placement=placement)
    if placement == "sidebar-bottom":
        if _CONTAINER_SUPPORTS_HORIZONTAL:
            with st.container(
                horizontal=True,
                wrap=False,
                vertical_alignment="center",
                gap="small",
                border=False,
            ):
                toggled = st.toggle(
                    label,
                    value=value,
                    key=key,
                    label_visibility="collapsed",
                    width="content",
                )
                st.markdown(
                    f'<div class="aa-toggle-label-wrap"><span>{html.escape(label)}</span>{tip_html}</div>',
                    unsafe_allow_html=True,
                    width="stretch",
                )
            return toggled
        c_sw, c_lbl = st.columns([0.22, 0.78], vertical_alignment="center")
        with c_sw:
            toggled = st.toggle(label, value=value, key=key, label_visibility="collapsed")
        with c_lbl:
            st.markdown(
                f'<div class="aa-toggle-label-wrap"><span>{html.escape(label)}</span>{tip_html}</div>',
                unsafe_allow_html=True,
            )
        return toggled

    full_label = f"{icon_prefix}{label}" if icon_prefix else label
    if _CONTAINER_SUPPORTS_HORIZONTAL:
        with st.container(
            horizontal=True,
            wrap=True,
            vertical_alignment="center",
            gap="small",
            border=False,
        ):
            toggled = st.toggle(full_label, value=value, key=key, width="content")
            if tip_html:
                st.markdown(tip_html, unsafe_allow_html=True, width="content")
        return toggled
    c_sw, c_tip = st.columns([0.92, 0.08], vertical_alignment="center")
    with c_sw:
        toggled = st.toggle(full_label, value=value, key=key)
    with c_tip:
        if tip_html:
            st.markdown(tip_html, unsafe_allow_html=True)
    return toggled


def render_section_title(
    title: str,
    icon: str = "bar_chart",
    help_text: str | None = None,
    help_placement: HelpPlacement = "right",
) -> None:
    """Affiche un intertitre de section avec icône vectorielle monochrome Lucide et info-bulle unifiée."""
    svg_html = get_lucide_svg(icon, size=17, color="#18181B")
    tip_html = build_help_tip_html(help_text, placement=help_placement)
    st.markdown(
        f'<div class="aa-section-title">{svg_html}<span>{html.escape(title)}</span>{tip_html}</div>',
        unsafe_allow_html=True,
    )


def render_chart_caption(text: str) -> None:
    """Affiche un sous-titre explicatif métier sous un graphique."""
    st.markdown(
        f'<div class="aa-chart-note">{html.escape(text)}</div>',
        unsafe_allow_html=True,
    )


def render_empty_state_import_notice(
    prefix_text: str,
    *,
    link_label: str = "l'onglet Ajout de données",
    suffix_text: str = ".",
) -> None:
    """Affiche un bandeau d'information avec lien cliquable direct vers la page Ajout de données."""
    safe_prefix = html.escape(prefix_text)
    safe_link = html.escape(link_label)
    safe_suffix = html.escape(suffix_text)
    st.markdown(
        f"""
        <div style="background-color:rgba(28, 131, 225, 0.1); color:rgb(0, 66, 128); border-radius:0.5rem; padding:1rem 1.1rem; font-size:0.9rem; line-height:1.5; margin-bottom:1rem;">
            {safe_prefix}<a href="?page=import" target="_self" style="color:rgb(0, 66, 128); font-weight:700; text-decoration:underline; cursor:pointer;">{safe_link}</a>{safe_suffix}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_focus_model_banner(
    focus_cards: list[dict[str, str]],
    color_map: Mapping[str, str] | None = None,
) -> None:
    """Affiche la bande de fiches modèles avec vrais logos éditeurs SVG et rang en mode Focus comparatif."""
    if not focus_cards:
        return
    chips_html: list[str] = []
    for item in focus_cards:
        ed_raw = item.get("editeur", "")
        fb_color = item.get("color") or get_provider_color(ed_raw, color_map=color_map)
        logo = get_provider_logo_html(ed_raw, size=18, fallback_color=fb_color)
        name = html.escape(item.get("label", ""))
        editeur = html.escape(item.get("editeur", ""))
        rank_txt = html.escape(item.get("rank", ""))
        f1_txt = html.escape(item.get("f1", "N/A"))
        chips_html.append(
            f'<div class="aa-model-chip">'
            f"{logo}"
            f"<span>{name}</span>"
            f'<span style="color:#71717A;font-weight:500;">({editeur})</span>'
            f'<span class="aa-rank-pill">{rank_txt}</span>'
            f'<span style="color:#18181B;font-family:{MONO_STACK};font-size:0.75rem;">F1 {f1_txt}</span>'
            f"</div>"
        )
    focus_svg = get_lucide_svg("focus", size=16, color="#18181B")
    st.markdown(
        f"""
        <div class="aa-focus-strip" style="margin-bottom:0;">
            <div style="display:flex;align-items:center;gap:0.4rem;font-size:0.78rem;font-weight:700;color:#18181B;text-transform:uppercase;letter-spacing:0.04em;">
                {focus_svg}
                <span>Focus comparatif actif :</span>
            </div>
            {''.join(chips_html)}
        </div>
        """,
        unsafe_allow_html=True,
    )
