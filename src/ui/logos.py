"""Vrais logos vectoriels minimalistes sur fond transparent (style Artificial Analysis) & icônes Lucide."""

from __future__ import annotations

import base64

# Couleurs officielles Artificial Analysis par éditeur
PROVIDER_BADGE_COLORS: dict[str, str] = {
    "Anthropic": "#C27D63",
    "Google": "#22A055",
    "OpenAI": "#18181B",
    "Alibaba": "#FF6A00",
    "Meta": "#0081FB",
    "Mistral": "#E11D48",
    "Default": "#71717A",
}

# Vrais logos vectoriels minimalistes sur fond 100 % transparent (viewBox="0 0 24 24", sans cercle ni carré)
_PROVIDER_TRANSPARENT_SVGS: dict[str, str] = {
    "Google": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M21.8 12.23c0-.72-.06-1.41-.19-2.07H12v3.92h5.5a4.7 4.7 0 0 1-2.04 3.08v2.56h3.3c1.93-1.78 3.04-4.4 3.04-7.49z" fill="#4285F4"/>
        <path d="M12 22.2c2.76 0 5.07-.91 6.76-2.48l-3.3-2.56c-.91.61-2.08.98-3.46.98-2.66 0-4.92-1.8-5.73-4.22H2.86v2.64A10.2 10.2 0 0 0 12 22.2z" fill="#34A853"/>
        <path d="M6.27 13.92A6.12 6.12 0 0 1 5.95 12c0-.67.12-1.31.32-1.92V7.44H2.86A10.2 10.2 0 0 0 1.8 12c0 1.64.39 3.2 1.06 4.56l3.41-2.64z" fill="#FBBC05"/>
        <path d="M12 5.86c1.5 0 2.85.52 3.91 1.53l2.93-2.93C17.06 2.8 14.76 1.8 12 1.8A10.2 10.2 0 0 0 2.86 7.44l3.41 2.64C7.08 7.66 9.34 5.86 12 5.86z" fill="#EA4335"/>
    </svg>""",
    "Anthropic": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M13.82 4.2h2.72L22.2 19.8h-2.78l-1.16-3.42h-5.48l-1.16 3.42H8.88L14.54 4.2h-.72zm1.7 4.24-2.02 5.96h4.04l-2.02-5.96z" fill="#18181B"/>
        <path d="M7.56 4.2h2.78L4.68 19.8H1.9L7.56 4.2z" fill="#18181B"/>
    </svg>""",
    "OpenAI": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <g stroke="#18181B" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 3.2c2.5 0 4.6 1.65 5.15 3.95.45-.12.92-.18 1.4-.18 2.65 0 4.75 2.1 4.75 4.75 0 1.72-.9 3.22-2.25 4.05.12.45.18.92.18 1.4 0 2.8-2.25 5.05-5.05 5.05-1.28 0-2.45-.48-3.33-1.28-.88.8-2.05 1.28-3.33 1.28-2.8 0-5.05-2.25-5.05-5.05 0-.48.06-.95.18-1.4C3.3 14.94 2.4 13.44 2.4 11.72c0-2.65 2.1-4.75 4.75-4.75.48 0 .95.06 1.4.18C9.1 4.85 11.2 3.2 12 3.2z"/>
            <polygon points="12,8.1 15.4,10.05 15.4,13.95 12,15.9 8.6,13.95 8.6,10.05"/>
            <path d="M12 8.1V3.3M15.4 10.05l4.1-2.35M15.4 13.95l4.1 2.35M12 15.9v4.8M8.6 13.95l-4.1 2.35M8.6 10.05l-4.1-2.35"/>
        </g>
    </svg>""",
    "Meta": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M2.2 14.5c0-4.2 2.75-7.8 6.05-7.8 2.4 0 4 1.7 5.75 4.65 1.75-2.95 3.35-4.65 5.75-4.65 3.3 0 6.05 3.6 6.05 7.8 0 2.85-1.6 4.65-3.75 4.65-1.95 0-3.3-1.35-5.1-4.3l-.7-1.15-.7 1.15c-1.8 2.95-3.15 4.3-5.1 4.3-2.15 0-3.75-1.8-3.75-4.65zm6.05-4.65c-1.7 0-3.05 2.15-3.05 4.65 0 1.25.58 2.05 1.48 2.05 1.15 0 2.05-1.02 3.42-3.3l.45-.78c-.8-1.58-1.48-2.62-2.3-2.62zm11.5 0c-.82 0-1.5 1.04-2.3 2.62l.45.78c1.37 2.28 2.27 3.3 3.42 3.3.9 0 1.48-.8 1.48-2.05 0-2.5-1.35-4.65-3.05-4.65z" transform="scale(0.88) translate(1.6, 1.6)" fill="#0081FB"/>
    </svg>""",
    "Alibaba": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M12 2.6 20.2 7.3v9.4L12 21.4 3.8 16.7V7.3L12 2.6z" stroke="#FF6A00" stroke-width="2.2" stroke-linejoin="round"/>
        <path d="M12 7.2 16.2 9.6v4.8L12 16.8 7.8 14.4V9.6L12 7.2z" fill="#FF6A00"/>
        <path d="M14.5 14.5 20.5 20.5" stroke="#FF6A00" stroke-width="2.4" stroke-linecap="round"/>
    </svg>""",
    "Mistral": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <defs>
            <linearGradient id="mistralGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#FF7000"/>
                <stop offset="100%" stop-color="#E11D48"/>
            </linearGradient>
        </defs>
        <rect x="3" y="4" width="4" height="4" fill="#FF7000"/>
        <rect x="17" y="4" width="4" height="4" fill="#FF7000"/>
        <rect x="3" y="8" width="8" height="4" fill="#FF5500"/>
        <rect x="13" y="8" width="8" height="4" fill="#FF5500"/>
        <rect x="3" y="12" width="18" height="4" fill="url(#mistralGrad)"/>
        <rect x="3" y="16" width="4" height="4" fill="#E11D48"/>
        <rect x="10" y="16" width="4" height="4" fill="#E11D48"/>
        <rect x="17" y="16" width="4" height="4" fill="#E11D48"/>
    </svg>""",
    "Default": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <rect x="6" y="6" width="12" height="12" rx="2.5" stroke="#52525B" stroke-width="1.8"/>
        <circle cx="12" cy="12" r="2.5" fill="#52525B"/>
    </svg>""",
}


def _svg_to_data_uri(svg: str) -> str:
    compact = " ".join(svg.strip().split())
    encoded = base64.b64encode(compact.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


PROVIDER_LOGO_URIS: dict[str, str] = {
    key: _svg_to_data_uri(svg)
    for key, svg in _PROVIDER_TRANSPARENT_SVGS.items()
}

# Icônes vectorielles monochromes Lucide (stroke-width="1.75")
_LUCIDE_SVGS: dict[str, str] = {
    "shield": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/></svg>',
    "database": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/></svg>',
    "sliders": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="4" x2="4" y1="21" y2="14"/><line x1="4" x2="4" y1="10" y2="3"/><line x1="12" x2="12" y1="21" y2="12"/><line x1="12" x2="12" y1="8" y2="3"/><line x1="20" x2="20" y1="21" y2="16"/><line x1="20" x2="20" y1="12" y2="3"/><line x1="2" x2="6" y1="14" y2="14"/><line x1="10" x2="14" y1="8" y2="8"/><line x1="18" x2="22" y1="16" y2="16"/></svg>',
    "bar_chart": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="18" x2="18" y1="20" y2="10"/><line x1="12" x2="12" y1="20" y2="4"/><line x1="6" x2="6" y1="20" y2="14"/></svg>',
    "check_circle": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="m9 11 3 3L22 4"/></svg>',
    "focus": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/></svg>',
}


def resolve_provider_key(editeur_or_model: str | None) -> str:
    """Identifie l'éditeur canonique à partir du nom d'éditeur ou du nom de modèle."""
    if not editeur_or_model:
        return "Default"
    low = str(editeur_or_model).lower()
    if "anthropic" in low or "claude" in low:
        return "Anthropic"
    if "google" in low or "gemini" in low:
        return "Google"
    if "openai" in low or "gpt" in low or "o1" in low or "o3" in low:
        return "OpenAI"
    if "alibaba" in low or "qwen" in low:
        return "Alibaba"
    if "meta" in low or "llama" in low:
        return "Meta"
    if "mistral" in low or "mixtral" in low:
        return "Mistral"
    return "Default"


def get_provider_logo_uri(editeur_or_model: str | None) -> str:
    """Retourne le data URI SVG (base64) du vrai logo transparent éditeur pour ImageColumn ou Plotly."""
    key = resolve_provider_key(editeur_or_model)
    return PROVIDER_LOGO_URIS.get(key, PROVIDER_LOGO_URIS["Default"])


def get_provider_logo_html(editeur_or_model: str | None, size: int = 18) -> str:
    """Retourne une balise HTML <img> du vrai logo vectoriel transparent encodé en base64."""
    uri = get_provider_logo_uri(editeur_or_model)
    return (
        f'<img src="{uri}" width="{size}" height="{size}" '
        f'style="vertical-align:middle; flex-shrink:0;" alt="editeur" />'
    )


def get_lucide_svg(name: str, size: int = 16, color: str = "currentColor") -> str:
    """Retourne une icône vectorielle monochrome Lucide (stroke-width=1.75)."""
    template = _LUCIDE_SVGS.get(name, _LUCIDE_SVGS["bar_chart"])
    return template.format(size=size, color=color)
