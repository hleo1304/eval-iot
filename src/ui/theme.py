"""Charte graphique dark mode inspirée des tokens CSS d'Artificial Analysis."""

from __future__ import annotations

import html
import streamlit as st

# Tokens officiels extraits de artificialanalysis.ai et adaptés au dark mode
AA_TOKENS: dict[str, str] = {
    "bg": "#111113",
    "ring": "#171717",
    "card": "#1F1F1F",
    "card_hover": "#27272B",
    "border": "#303036",
    "border_strong": "#4C4C4C",
    "text": "#FAFAFA",
    "muted": "#949494",
    "subtle": "#787878",
    "grid": "#2D2D32",
    "purple": "#8842FD",
    "purple_light": "#C394FF",
    "purple_dark": "#741A66",
    "plum": "#43003B",
    "blue": "#6C1BFD",
    "magenta": "#E676FD",
    "mint": "#B1FDEB",
    "lime": "#CEFF73",
    "green_dark": "#004C43",
    "orange": "#FF7734",
    "yellow": "#FDE002",
    "destructive": "#EF4444",
}

PROVIDER_COLORS: dict[str, str] = {
    "Anthropic": AA_TOKENS["orange"],
    "OpenAI": AA_TOKENS["mint"],
    "Google": AA_TOKENS["purple"],
    "Alibaba": AA_TOKENS["magenta"],
    "Meta": AA_TOKENS["lime"],
}

SEVERITY_COLORS: dict[str, str] = {
    "critique": AA_TOKENS["destructive"],
    "haute": AA_TOKENS["orange"],
    "moyenne": AA_TOKENS["yellow"],
    "faible": AA_TOKENS["mint"],
}

STATUS_COLORS: dict[str, str] = {
    "terminee": AA_TOKENS["mint"],
    "acceptee": AA_TOKENS["mint"],
    "echouee": AA_TOKENS["destructive"],
    "rejetee": AA_TOKENS["destructive"],
    "en_cours": AA_TOKENS["yellow"],
    "non_verifiee": AA_TOKENS["muted"],
}

FONT_STACK = "'suisseIntl', 'Inter', ui-sans-serif, system-ui, -apple-system, sans-serif"
MONO_STACK = "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace"


def get_provider_color(editeur: str) -> str:
    """Retourne la couleur hex associée à un éditeur LLM."""
    return PROVIDER_COLORS.get(editeur, AA_TOKENS["purple_light"])


def inject_aa_theme() -> None:
    """Injecte le CSS Artificial Analysis (dark theme, glow, pilules, tabular-nums)."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

        :root {{
            --aa-bg: {AA_TOKENS['bg']};
            --aa-ring: {AA_TOKENS['ring']};
            --aa-card: {AA_TOKENS['card']};
            --aa-card-hover: {AA_TOKENS['card_hover']};
            --aa-border: {AA_TOKENS['border']};
            --aa-border-strong: {AA_TOKENS['border_strong']};
            --aa-text: {AA_TOKENS['text']};
            --aa-muted: {AA_TOKENS['muted']};
            --aa-subtle: {AA_TOKENS['subtle']};
            --aa-purple: {AA_TOKENS['purple']};
            --aa-purple-light: {AA_TOKENS['purple_light']};
            --aa-purple-dark: {AA_TOKENS['purple_dark']};
            --aa-plum: {AA_TOKENS['plum']};
            --aa-radius: 0.5rem;
            --aa-radius-pill: 24px;
        }}

        html, body, .stApp, [class*="css"] {{
            font-family: {FONT_STACK};
            color: var(--aa-text);
        }}

        .stApp {{
            background: radial-gradient(circle at 12% 0%, rgba(136, 66, 253, 0.08) 0%, transparent 38%),
                        radial-gradient(circle at 88% 4%, rgba(67, 0, 59, 0.14) 0%, transparent 35%),
                        var(--aa-bg);
        }}

        section[data-testid="stSidebar"] {{
            background-color: #161619;
            border-right: 1px solid var(--aa-border);
        }}

        .block-container {{
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1440px;
        }}

        /* En-tête applicatif */
        .aa-hero {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            padding: 1.15rem 1.4rem;
            margin-bottom: 1.25rem;
            background: linear-gradient(135deg, rgba(136, 66, 253, 0.12) 0%, rgba(31, 31, 31, 0.92) 55%, rgba(67, 0, 59, 0.25) 100%);
            border: 1px solid var(--aa-border);
            border-radius: var(--aa-radius);
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.25);
        }}
        .aa-hero-title {{
            font-size: 1.55rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            margin: 0;
            color: var(--aa-text);
        }}
        .aa-hero-sub {{
            font-size: 0.88rem;
            color: var(--aa-muted);
            margin-top: 0.25rem;
        }}

        /* Cartes KPI avec glow radial & transition 0.15s cubic-bezier */
        .aa-kpi-card {{
            position: relative;
            overflow: hidden;
            background: linear-gradient(180deg, #242429 0%, var(--aa-card) 100%);
            border: 1px solid var(--aa-border);
            border-radius: var(--aa-radius);
            padding: 1.05rem 1.15rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.25);
            transition: color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        background-color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        border-color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        box-shadow 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        transform 0.15s cubic-bezier(0.4, 0, 0.2, 1);
            height: 100%;
        }}
        .aa-kpi-card::before {{
            content: "";
            position: absolute;
            top: -38px;
            right: -38px;
            width: 112px;
            height: 112px;
            border-radius: 9999px;
            background: radial-gradient(circle, rgba(136, 66, 253, 0.22) 0%, rgba(67, 0, 59, 0.10) 48%, transparent 72%);
            pointer-events: none;
        }}
        .aa-kpi-card:hover {{
            transform: translateY(-2px);
            border-color: var(--aa-purple);
            box-shadow: 0 10px 26px -8px rgba(136, 66, 253, 0.32), 0 0 0 1px rgba(195, 148, 255, 0.22);
        }}
        .aa-kpi-label {{
            font-size: 0.72rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: var(--aa-muted);
        }}
        .aa-kpi-value {{
            font-family: {MONO_STACK};
            font-variant-numeric: tabular-nums;
            font-size: 1.8rem;
            font-weight: 700;
            color: var(--aa-text);
            line-height: 1.18;
            margin-top: 0.4rem;
        }}
        .aa-kpi-sub {{
            font-size: 0.76rem;
            color: var(--aa-muted);
            margin-top: 0.45rem;
            display: flex;
            align-items: center;
            gap: 0.4rem;
            flex-wrap: wrap;
        }}

        /* Badges pilules 9999px */
        .aa-badge {{
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
            padding: 0.16rem 0.58rem;
            border-radius: 9999px;
            font-size: 0.72rem;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            border: 1px solid transparent;
            white-space: nowrap;
        }}
        .aa-badge-purple {{
            background: rgba(136, 66, 253, 0.18);
            color: {AA_TOKENS['purple_light']};
            border-color: rgba(136, 66, 253, 0.42);
        }}
        .aa-badge-mint {{
            background: rgba(0, 76, 67, 0.55);
            color: {AA_TOKENS['mint']};
            border-color: rgba(177, 253, 235, 0.35);
        }}
        .aa-badge-orange {{
            background: rgba(255, 119, 52, 0.16);
            color: {AA_TOKENS['orange']};
            border-color: rgba(255, 119, 52, 0.38);
        }}
        .aa-badge-danger {{
            background: rgba(239, 68, 68, 0.16);
            color: {AA_TOKENS['destructive']};
            border-color: rgba(239, 68, 68, 0.38);
        }}
        .aa-badge-neutral {{
            background: rgba(148, 148, 148, 0.14);
            color: {AA_TOKENS['text']};
            border-color: var(--aa-border);
        }}

        /* Segmented tabs style pilule 24px inspiré d'Artificial Analysis */
        .stTabs [data-baseweb="tab-list"] {{
            display: inline-flex;
            gap: 0.25rem;
            background-color: var(--aa-card);
            border: 1px solid var(--aa-border);
            border-radius: var(--aa-radius-pill);
            padding: 0.25rem;
            margin-bottom: 0.85rem;
        }}
        .stTabs [data-baseweb="tab"] {{
            background-color: transparent;
            border-radius: var(--aa-radius-pill);
            color: var(--aa-muted);
            padding: 0.45rem 1.05rem;
            font-weight: 600;
            font-size: 0.88rem;
            border-bottom: none !important;
            transition: color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        background-color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        box-shadow 0.15s cubic-bezier(0.4, 0, 0.2, 1);
        }}
        .stTabs [data-baseweb="tab"]:hover {{
            color: var(--aa-text);
            background-color: rgba(255, 255, 255, 0.06);
        }}
        .stTabs [aria-selected="true"] {{
            color: var(--aa-text) !important;
            background-color: var(--aa-purple) !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.35), 0 0 14px rgba(136, 66, 253, 0.38);
        }}
        .stTabs [data-baseweb="tab-highlight"] {{
            display: none !important;
        }}

        /* Boutons, inputs et dataframes */
        .stButton > button, .stDownloadButton > button {{
            border-radius: var(--aa-radius);
            border: 1px solid var(--aa-border);
            font-weight: 600;
            transition: color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        background-color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        border-color 0.15s cubic-bezier(0.4, 0, 0.2, 1),
                        box-shadow 0.15s cubic-bezier(0.4, 0, 0.2, 1);
        }}
        .stButton > button[kind="primary"] {{
            background-color: var(--aa-purple);
            border-color: var(--aa-purple);
            color: var(--aa-text);
        }}
        .stButton > button[kind="primary"]:hover {{
            background-color: #7732EC;
            box-shadow: 0 0 16px rgba(136, 66, 253, 0.42);
        }}

        [data-testid="stDataFrame"], [data-testid="stDataEditor"] {{
            border: 1px solid var(--aa-border);
            border-radius: var(--aa-radius);
            overflow: hidden;
            font-variant-numeric: tabular-nums;
        }}

        .aa-section-title {{
            font-size: 1.05rem;
            font-weight: 600;
            color: var(--aa-text);
            letter-spacing: -0.01em;
            margin: 1.1rem 0 0.55rem 0;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }}
        .aa-section-dot {{
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background: var(--aa-purple);
            box-shadow: 0 0 8px var(--aa-purple);
            display: inline-block;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_badge(text: str, tone: str = "neutral") -> str:
    """Construit le HTML d'un badge pilule sécurisé."""
    safe_text = html.escape(text)
    tone_cls = f"aa-badge-{tone}" if tone in {"purple", "mint", "orange", "danger", "neutral"} else "aa-badge-neutral"
    return f'<span class="aa-badge {tone_cls}">{safe_text}</span>'


def render_kpi_card(
    label: str,
    value: str,
    subtitle: str = "",
    badge: str = "",
    badge_tone: str = "purple",
) -> None:
    """Affiche une carte KPI sombre avec glow radial et typographie tabular-nums."""
    badge_html = render_badge(badge, badge_tone) if badge else ""
    sub_html = html.escape(subtitle) if subtitle else ""
    st.markdown(
        f"""
        <div class="aa-kpi-card">
            <div class="aa-kpi-label">{html.escape(label)}</div>
            <div class="aa-kpi-value">{html.escape(value)}</div>
            <div class="aa-kpi-sub">{badge_html}<span>{sub_html}</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_section_title(title: str) -> None:
    """Affiche un intertitre de section avec point lumineux brand purple."""
    st.markdown(
        f'<div class="aa-section-title"><span class="aa-section-dot"></span>{html.escape(title)}</div>',
        unsafe_allow_html=True,
    )
