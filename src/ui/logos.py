"""Vrais logos vectoriels minimalistes sur fond transparent (style Artificial Analysis) & icônes Lucide."""

from __future__ import annotations

import base64
import functools
import re

# Couleurs officielles par éditeur connu (9 grands éditeurs)
PROVIDER_BADGE_COLORS: dict[str, str] = {
    "Anthropic": "#C27D63",
    "Google": "#22A055",
    "OpenAI": "#18181B",
    "Alibaba": "#FF6A00",
    "Meta": "#0081FB",
    "Mistral": "#FA520F",
    "DeepSeek": "#1D4ED8",
    "xAI": "#334155",
    "Cohere": "#15803D",
    "Default": "#64748B",
}

# Vrais logos vectoriels minimalistes sur fond 100 % transparent (viewBox="0 0 24 24")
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
    "OpenAI": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#111827">
        <path d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"/>
    </svg>""",
    "Meta": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#0081FB" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 12C14.2 8.2 16.2 6.5 18 6.5C20.2 6.5 21.5 9.2 21.5 12.5C21.5 15.8 19.9 17.5 17.9 17.5C15.9 17.5 14.2 15.4 12 12C9.8 8.6 8.1 6.5 6.1 6.5C3.9 6.5 2.5 9.2 2.5 12.5C2.5 15.8 4.1 17.5 6.1 17.5C8.1 17.5 9.8 15.8 12 12Z"/>
    </svg>""",
    "Alibaba": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M12 2.6 20.2 7.3v9.4L12 21.4 3.8 16.7V7.3L12 2.6z" stroke="#FF6A00" stroke-width="2.2" stroke-linejoin="round"/>
        <path d="M12 7.2 16.2 9.6v4.8L12 16.8 7.8 14.4V9.6L12 7.2z" fill="#FF6A00"/>
        <path d="M14.5 14.5 20.5 20.5" stroke="#FF6A00" stroke-width="2.4" stroke-linecap="round"/>
    </svg>""",
    "Mistral": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="3.5" width="4.2" height="3.4" fill="#F59E0B"/>
        <rect x="16.8" y="3.5" width="4.2" height="3.4" fill="#F59E0B"/>
        <rect x="3" y="6.9" width="7.6" height="3.4" fill="#FB923C"/>
        <rect x="13.4" y="6.9" width="7.6" height="3.4" fill="#FB923C"/>
        <rect x="3" y="10.3" width="18" height="3.4" fill="#FA520F"/>
        <rect x="3" y="13.7" width="4.2" height="3.4" fill="#EA580C"/>
        <rect x="9.9" y="13.7" width="4.2" height="3.4" fill="#EA580C"/>
        <rect x="16.8" y="13.7" width="4.2" height="3.4" fill="#EA580C"/>
        <rect x="3" y="17.1" width="4.2" height="3.4" fill="#C2410C"/>
        <rect x="16.8" y="17.1" width="4.2" height="3.4" fill="#C2410C"/>
    </svg>""",
    "DeepSeek": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M3.2 13.4c0-3.7 3.1-6.4 7.3-6.4 3.4 0 5.6 1.7 7.1 3.7.8-1.4 2.1-2.5 3.6-2.9-.5 1.8-.3 3.5.7 5-.9.9-2.2 1.2-3.4.8-1.4 3.1-4.3 4.8-8.1 4.8-4.2 0-7.2-2.1-7.2-5z" fill="#1D4ED8"/>
        <path d="M9.6 6.8c.2-1.4 1.1-2.4 2.2-2.8-.2 1.2.2 2.2 1 2.9" stroke="#1D4ED8" stroke-width="1.6" stroke-linecap="round"/>
        <circle cx="7.4" cy="12.5" r="1.05" fill="#FFFFFF"/>
    </svg>""",
    "xAI": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <path d="M4.2 19.2 15.8 4.4h3.9L8.1 19.2H4.2z" fill="#334155"/>
        <path d="M4.6 4.4h3.8l3.1 4.1-1.9 2.5L4.6 4.4z" fill="#334155"/>
        <path d="M12.7 13.1 14.6 10.6l5.1 8.6h-3.8l-3.2-6.1z" fill="#334155"/>
    </svg>""",
    "Cohere": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">
        <rect x="4" y="4.5" width="11" height="4.8" rx="2.4" fill="#15803D"/>
        <rect x="9" y="10.2" width="11" height="4.6" rx="2.3" fill="#22C55E"/>
        <rect x="4.5" y="15.7" width="9.5" height="4.4" rx="2.2" fill="#166534"/>
    </svg>""",
}

_DEFAULT_BADGE_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
    '<rect x="5.5" y="5.5" width="13" height="13" rx="2.8" stroke="{color}" stroke-width="1.9"/>'
    '<circle cx="12" cy="12" r="2.7" fill="{color}"/>'
    "</svg>"
)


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
    "trash": '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/></svg>',
}


def resolve_provider_key(editeur_or_model: str | None) -> str:
    """Identifie l'éditeur canonique parmi les 9 éditeurs officiels ou retourne 'Default'."""
    if not editeur_or_model:
        return "Default"
    low = str(editeur_or_model).lower()
    if "anthropic" in low or "claude" in low:
        return "Anthropic"
    if "google" in low or "gemini" in low:
        return "Google"
    if "openai" in low or "gpt" in low or "o1" in low or "o3" in low or "o4" in low:
        return "OpenAI"
    if "alibaba" in low or "qwen" in low:
        return "Alibaba"
    if "meta" in low or "llama" in low:
        return "Meta"
    if "mistral" in low or "mixtral" in low:
        return "Mistral"
    if "deepseek" in low:
        return "DeepSeek"
    if "xai" in low or "x.ai" in low or "grok" in low:
        return "xAI"
    if "cohere" in low or "command" in low:
        return "Cohere"
    return "Default"


def _sanitize_hex_color(color: str | None) -> str:
    if color and re.fullmatch(r"#[0-9A-Fa-f]{6}", color.strip()):
        return color.strip()
    return PROVIDER_BADGE_COLORS["Default"]


@functools.lru_cache(maxsize=64)
def get_provider_logo_uri(
    editeur_or_model: str | None,
    fallback_color: str | None = None,
) -> str:
    """Retourne le data URI SVG du logo éditeur officiel, ou un badge carré coloré dynamiquement."""
    key = resolve_provider_key(editeur_or_model)
    if key != "Default" and key in PROVIDER_LOGO_URIS:
        return PROVIDER_LOGO_URIS[key]
    safe_color = _sanitize_hex_color(fallback_color)
    return _svg_to_data_uri(_DEFAULT_BADGE_SVG_TEMPLATE.format(color=safe_color))


def get_provider_logo_html(
    editeur_or_model: str | None,
    size: int = 18,
    fallback_color: str | None = None,
) -> str:
    """Retourne une balise HTML <img> du logo vectoriel éditeur (ou badge carré coloré si inconnu)."""
    uri = get_provider_logo_uri(editeur_or_model, fallback_color=fallback_color)
    return (
        f'<img src="{uri}" width="{size}" height="{size}" '
        f'style="vertical-align:middle; flex-shrink:0;" alt="editeur" />'
    )


def get_lucide_svg(name: str, size: int = 16, color: str = "currentColor") -> str:
    """Retourne une icône vectorielle monochrome Lucide (stroke-width=1.75)."""
    template = _LUCIDE_SVGS.get(name, _LUCIDE_SVGS["bar_chart"])
    return template.format(size=size, color=color)


_APP_LOGO_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none">'
    '<path d="M12 2.2 4.5 5.3v5.9c0 5.1 3.2 9.7 7.5 11.1 4.3-1.4 7.5-6 7.5-11.1V5.3L12 2.2z" '
    'fill="#EEF2FF" stroke="#4F46E5" stroke-width="2" stroke-linejoin="round"/>'
    '<path d="M9.5 11V9.3a2.5 2.5 0 0 1 5 0V11" stroke="#4F46E5" stroke-width="1.8" stroke-linecap="round"/>'
    '<rect x="8.2" y="11" width="7.6" height="5.6" rx="1.4" fill="#4F46E5"/>'
    '<circle cx="12" cy="13.8" r="0.95" fill="#FFFFFF"/>'
    "</svg>"
)


def get_app_logo_svg(size: int = 24) -> str:
    """Retourne le logo officiel Eval-IoT (bouclier + cadenas indigo #4F46E5) pour favicon et en-tête."""
    return _APP_LOGO_SVG_TEMPLATE.format(size=size)
