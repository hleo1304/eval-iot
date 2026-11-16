"""Charte graphique thème CLAIR (Light Mode) extraite du design system d'Artificial Analysis."""

from __future__ import annotations

import html
import streamlit as st

# Palette exacte Artificial Analysis (Light Mode)
AA_PALETTE: list[str] = [
    "#000000",
    "#8842FD",
    "#741A66",
    "#FF7233",
    "#004C43",
    "#521AFD",
]

AA_TOKENS: dict[str, str] = {
    "bg": "#FFFFFF",
    "secondary": "#F5F5F5",
    "sidebar": "#FAFAFA",
    "pill_bar": "#E7E7E7",
    "ring": "#FFFFFF",
    "card": "#FFFFFF",
    "card_hover": "#F5F5F5",
    "border": "#D9D9D9",
    "border_strong": "#BDBDBD",
    "text": "#000000",
    "muted": "#4A4A4A",
    "subtle": "#6E6E6E",
    "grid": "#E7E7E7",
    "black": "#000000",
    "purple": "#8842FD",
    "purple_light": "#8842FD",
    "purple_dark": "#741A66",
    "plum": "#741A66",
    "blue": "#521AFD",
    "magenta": "#741A66",
    "mint": "#004C43",
    "lime": "#004C43",
    "green_dark": "#004C43",
    "orange": "#FF7233",
    "yellow": "#FF7233",
    "destructive": "#DC2626",
}

PROVIDER_COLORS: dict[str, str] = {
    "OpenAI": "#000000",
    "Google": "#8842FD",
    "Anthropic": "#741A66",
    "Alibaba": "#FF7233",
    "Meta": "#004C43",
}

SEVERITY_COLORS: dict[str, str] = {
    "critique": "#741A66",
    "haute": "#FF7233",
    "moyenne": "#8842FD",
    "faible": "#004C43",
}

STATUS_COLORS: dict[str, str] = {
    "terminee": "#004C43",
    "acceptee": "#004C43",
    "echouee": "#741A66",
    "rejetee": "#741A66",
    "en_cours": "#FF7233",
    "non_verifiee": "#6E6E6E",
}

FONT_STACK = "'suisseIntl', 'Inter', ui-sans-serif, system-ui, -apple-system, sans-serif"
MONO_STACK = "'JetBrains Mono', ui-monospace, SFMono-Regular, monospace"


def get_provider_color(editeur: str) -> str:
    """Retourne la couleur hex officielle associée à un éditeur LLM."""
    return PROVIDER_COLORS.get(editeur, "#521AFD")


def inject_aa_theme() -> None:
    """Injecte le design system clair d'Artificial Analysis et masque la barre développeur Streamlit."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

        :root {{
            --background: 0 0% 100%;
            --foreground: 0 0% 0%;
            --border: 0 0% 85%;
            --secondary: 0 0% 96.1%;
            --brand-purple-dark: #741A66;
            --brand-purple: #8842FD;
            --aa-bg: #FFFFFF;
            --aa-secondary: #F5F5F5;
            --aa-sidebar: #FAFAFA;
            --aa-pill-bar: #E7E7E7;
            --aa-border: #D9D9D9;
            --aa-text: #000000;
            --aa-muted: #4A4A4A;
            --aa-subtle: #6E6E6E;
            --aa-purple: #8842FD;
            --aa-purple-dark: #741A66;
            --aa-radius: 8px;
            --aa-radius-pill: 24px;
            --aa-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
            --aa-transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1);
        }}

        /* Masquage complet de la barre d'outils développeur Streamlit, Deploy, menu et footer */
        [data-testid="stToolbar"],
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

        html, body, .stApp, [class*="css"] {{
            font-family: {FONT_STACK};
            color: #000000;
            background-color: #FFFFFF;
        }}

        .stApp {{
            background-color: #FFFFFF !important;
            color: #000000 !important;
        }}

        /* Sidebar #FAFAFA avec bordure fine #D9D9D9 */
        section[data-testid="stSidebar"] {{
            background-color: #FAFAFA !important;
            border-right: 1px solid #D9D9D9 !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h1,
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h2,
        section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3,
        section[data-testid="stSidebar"] label {{
            color: #000000 !important;
        }}

        /* Métriques dans la sidebar */
        section[data-testid="stSidebar"] [data-testid="stMetric"] {{
            background-color: #FFFFFF;
            border: 1px solid #D9D9D9;
            border-radius: 8px;
            padding: 0.5rem 0.65rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}
        section[data-testid="stSidebar"] [data-testid="stMetricValue"] {{
            font-family: {MONO_STACK};
            font-variant-numeric: tabular-nums;
            font-size: 1.2rem !important;
            font-weight: 700 !important;
            color: #000000 !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stMetricLabel"] {{
            color: #4A4A4A !important;
            font-size: 0.75rem !important;
        }}

        .block-container {{
            padding-top: 1.25rem;
            padding-bottom: 2.5rem;
            max-width: 1440px;
        }}

        /* En-tête applicatif style Artificial Analysis Light */
        .aa-hero {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            padding: 1.15rem 1.4rem;
            margin-bottom: 1.2rem;
            background-color: #F5F5F5;
            border: 1px solid #D9D9D9;
            border-radius: 8px;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}
        .aa-hero-title {{
            font-size: 1.5rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            margin: 0;
            color: #000000 !important;
        }}
        .aa-hero-sub {{
            font-size: 0.86rem;
            color: #4A4A4A;
            margin-top: 0.25rem;
        }}

        /* Cartes KPI blanches épurées */
        .aa-kpi-card {{
            position: relative;
            overflow: hidden;
            background-color: #FFFFFF;
            border: 1px solid #D9D9D9;
            border-radius: 8px;
            padding: 1.0rem 1.1rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1);
            height: 100%;
        }}
        .aa-kpi-card:hover {{
            border-color: #8842FD;
            background-color: #F5F5F5;
            box-shadow: 0 4px 12px 0 rgba(136, 66, 253, 0.08);
            transform: translateY(-1px);
        }}
        .aa-kpi-label {{
            font-size: 0.72rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #4A4A4A;
        }}
        .aa-kpi-value {{
            font-family: {MONO_STACK};
            font-variant-numeric: tabular-nums;
            font-size: 1.75rem;
            font-weight: 700;
            color: #000000;
            line-height: 1.2;
            margin-top: 0.35rem;
        }}
        .aa-kpi-sub {{
            font-size: 0.75rem;
            color: #4A4A4A;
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
            padding: 0.16rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.72rem;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            border: 1px solid transparent;
            white-space: nowrap;
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1);
        }}
        .aa-badge-purple {{
            background-color: rgba(136, 66, 253, 0.10);
            color: #741A66;
            border-color: rgba(136, 66, 253, 0.30);
        }}
        .aa-badge-mint {{
            background-color: rgba(0, 76, 67, 0.08);
            color: #004C43;
            border-color: rgba(0, 76, 67, 0.25);
        }}
        .aa-badge-orange {{
            background-color: rgba(255, 114, 51, 0.12);
            color: #FF7233;
            border-color: rgba(255, 114, 51, 0.35);
        }}
        .aa-badge-danger {{
            background-color: rgba(220, 38, 38, 0.10);
            color: #B91C1C;
            border-color: rgba(220, 38, 38, 0.30);
        }}
        .aa-badge-neutral {{
            background-color: #F5F5F5;
            color: #000000;
            border-color: #D9D9D9;
        }}

        /* Onglets en "pills" Artificial Analysis : barre #E7E7E7 (24px), actif #000000 texte #FFFFFF (9999px) */
        .stTabs [data-baseweb="tab-list"] {{
            display: inline-flex;
            gap: 0.25rem;
            background-color: #E7E7E7 !important;
            border: 1px solid #D9D9D9 !important;
            border-radius: 24px !important;
            padding: 0.25rem !important;
            margin-bottom: 1rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}
        .stTabs [data-baseweb="tab"] {{
            background-color: transparent !important;
            border-radius: 9999px !important;
            color: #000000 !important;
            padding: 0.42rem 1.1rem !important;
            font-weight: 600 !important;
            font-size: 0.88rem !important;
            border: none !important;
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }}
        .stTabs [data-baseweb="tab"] p,
        .stTabs [data-baseweb="tab"] span {{
            color: inherit !important;
            font-weight: 600 !important;
        }}
        .stTabs [data-baseweb="tab"]:hover {{
            background-color: rgba(0, 0, 0, 0.06) !important;
            color: #000000 !important;
        }}
        .stTabs [aria-selected="true"] {{
            background-color: #000000 !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
        }}
        .stTabs [aria-selected="true"] p,
        .stTabs [aria-selected="true"] span,
        .stTabs [aria-selected="true"] div {{
            color: #FFFFFF !important;
        }}
        .stTabs [data-baseweb="tab-highlight"],
        .stTabs [data-baseweb="tab-border"] {{
            display: none !important;
        }}

        /* Filtres radio horizontaux en "pills" (#E7E7E7 -> actif #000000 texte #FFFFFF) */
        div[role="radiogroup"] {{
            display: inline-flex !important;
            flex-wrap: wrap;
            gap: 0.2rem !important;
            background-color: #E7E7E7 !important;
            border: 1px solid #D9D9D9 !important;
            border-radius: 24px !important;
            padding: 0.2rem !important;
            width: 100%;
            justify-content: space-between;
        }}
        div[role="radiogroup"] > label {{
            flex: 1 1 auto;
            justify-content: center;
            background-color: transparent !important;
            color: #000000 !important;
            border-radius: 9999px !important;
            padding: 0.3rem 0.65rem !important;
            margin: 0 !important;
            font-size: 0.82rem !important;
            font-weight: 600 !important;
            cursor: pointer;
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }}
        div[role="radiogroup"] > label > div:first-child {{
            display: none !important;
        }}
        div[role="radiogroup"] > label p {{
            color: #000000 !important;
            font-weight: 600 !important;
            font-size: 0.82rem !important;
            margin: 0 !important;
        }}
        div[role="radiogroup"] > label:hover {{
            background-color: rgba(0, 0, 0, 0.06) !important;
        }}
        div[role="radiogroup"] > label:has(input:checked) {{
            background-color: #000000 !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
        }}
        div[role="radiogroup"] > label:has(input:checked) p,
        div[role="radiogroup"] > label:has(input:checked) span,
        div[role="radiogroup"] > label:has(input:checked) div {{
            color: #FFFFFF !important;
        }}

        /* Tags des multiselect en pills noires */
        span[data-baseweb="tag"] {{
            background-color: #000000 !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
            font-weight: 500 !important;
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }}
        span[data-baseweb="tag"] span {{
            color: #FFFFFF !important;
        }}

        /* Inputs, Selectboxes, Multiselects */
        div[data-baseweb="select"] > div {{
            background-color: #FFFFFF !important;
            border-color: #D9D9D9 !important;
            border-radius: 8px !important;
            color: #000000 !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1);
        }}
        div[data-baseweb="select"] > div:hover,
        div[data-baseweb="select"] > div:focus-within {{
            border-color: #8842FD !important;
        }}

        /* Boutons primaires / accents : #741A66 et #8842FD, border-radius 8px, ombre subtile */
        .stButton > button, .stDownloadButton > button {{
            border-radius: 8px !important;
            border: 1px solid #D9D9D9 !important;
            background-color: #FFFFFF !important;
            color: #000000 !important;
            font-weight: 600 !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
            transition: all 0.15s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }}
        .stButton > button:hover, .stDownloadButton > button:hover {{
            border-color: #741A66 !important;
            background-color: #F5F5F5 !important;
            color: #000000 !important;
        }}
        .stButton > button[kind="primary"],
        .stDownloadButton > button[kind="primary"] {{
            background-color: #741A66 !important;
            border-color: #741A66 !important;
            color: #FFFFFF !important;
            border-radius: 8px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05) !important;
        }}
        .stButton > button[kind="primary"] p,
        .stButton > button[kind="primary"] span,
        .stDownloadButton > button[kind="primary"] p,
        .stDownloadButton > button[kind="primary"] span {{
            color: #FFFFFF !important;
        }}
        .stButton > button[kind="primary"]:hover,
        .stDownloadButton > button[kind="primary"]:hover {{
            background-color: #8842FD !important;
            border-color: #8842FD !important;
            color: #FFFFFF !important;
            box-shadow: 0 2px 6px 0 rgba(136, 66, 253, 0.25) !important;
        }}
        .stButton > button:disabled {{
            background-color: #F5F5F5 !important;
            border-color: #D9D9D9 !important;
            color: #6E6E6E !important;
            opacity: 0.65;
        }}
        .stButton > button:disabled p,
        .stButton > button:disabled span {{
            color: #6E6E6E !important;
        }}

        /* Tableaux st.dataframe et conteneurs Plotly */
        [data-testid="stDataFrame"] {{
            border: 1px solid #D9D9D9;
            border-radius: 8px;
            overflow: hidden;
            font-variant-numeric: tabular-nums;
            background-color: #FFFFFF;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}

        [data-testid="stPlotlyChart"] {{
            background-color: #FFFFFF;
            border: 1px solid #D9D9D9;
            border-radius: 8px;
            padding: 0.35rem 0.5rem;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}

        [data-testid="stExpander"] {{
            background-color: #FFFFFF;
            border: 1px solid #D9D9D9 !important;
            border-radius: 8px !important;
            box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        }}

        .aa-section-title {{
            font-size: 1.05rem;
            font-weight: 700;
            color: #000000;
            letter-spacing: -0.01em;
            margin: 1.25rem 0 0.65rem 0;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }}
        .aa-section-dot {{
            width: 8px;
            height: 8px;
            border-radius: 9999px;
            background: #8842FD;
            display: inline-block;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_badge(text: str, tone: str = "neutral") -> str:
    """Construit le HTML d'un badge pilule sécurisé."""
    safe_text = html.escape(text)
    tone_cls = (
        f"aa-badge-{tone}"
        if tone in {"purple", "mint", "orange", "danger", "neutral"}
        else "aa-badge-neutral"
    )
    return f'<span class="aa-badge {tone_cls}">{safe_text}</span>'


def render_kpi_card(
    label: str,
    value: str,
    subtitle: str = "",
    badge: str = "",
    badge_tone: str = "purple",
) -> None:
    """Affiche une carte KPI claire avec bordure fine #D9D9D9 et typographie tabular-nums."""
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
    """Affiche un intertitre de section avec point brand purple."""
    st.markdown(
        f'<div class="aa-section-title"><span class="aa-section-dot"></span>{html.escape(title)}</div>',
        unsafe_allow_html=True,
    )
