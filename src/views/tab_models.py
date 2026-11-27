"""Page 3 : Modèles & Tarifs : catalogue lecture seule et mise à jour sécurisée."""

from __future__ import annotations

from decimal import Decimal
import time
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd
import psycopg
import streamlit as st

from src.crud import (
    fetch_distinct_values,
    fetch_dropdown_modeles,
    update_single_entity_optimistic,
)
from src.db import clear_data_caches
from src.importer import translate_db_error
from src.ui.logos import get_provider_logo_uri
from src.ui.theme import (
    build_provider_color_map,
    get_provider_color,
    render_empty_state_import_notice,
    render_scroll_anchor,
    render_section_title,
    trigger_scroll_to_anchor,
)
from src.unit_import import (
    MET1_EDITEUR_WARNING,
    TABLE_SPECS,
    ConcurrencyConflictError,
    FieldDiff,
    UnitImportError,
    blank_to_none,
    norm_int,
    norm_numeric_4,
    resolve_canonical_option,
    validate_safe_label,
)
from src.views.import_forms import (
    TARIFF_STEP_CACHE,
    TARIFF_STEP_INPUT,
    TARIFF_STEP_OUTPUT,
    _CANONICAL_PROVIDERS,
    _merge_distinct_options,
    format_context_window_option,
    parse_context_window_tokens,
    render_context_window_selectbox,
)

_MODEL_FIELD_LABELS: dict[str, str] = {
    "editeur": "Éditeur",
    "taille_contexte_tokens": "Taille de contexte",
    "mode_utilisation": "Mode d'utilisation",
    "tarif_input_hors_cache_million": "Tarif Input",
    "tarif_output_million": "Tarif Output",
    "tarif_lecture_cache_million": "Tarif lecture cache",
}

_TARIFF_COLUMNS: frozenset[str] = frozenset(
    {
        "tarif_input_hors_cache_million",
        "tarif_output_million",
        "tarif_lecture_cache_million",
    }
)

_MODEL_WIDGET_KEY_PREFIXES: tuple[str, ...] = (
    "upd_model_ro_nom_",
    "upd_model_ro_ver_",
    "upd_model_tarif_in_",
    "upd_model_tarif_out_",
    "upd_model_tarif_cache_",
    "upd_model_ctx_",
    "upd_model_mode_",
    "upd_model_editeur_",
)


def _format_tariff_4(val: Any) -> str:
    """Formate un tarif Decimal en chaîne exacte à 4 décimales sans passage par float (SQL-4)."""
    dec = norm_numeric_4(val, field_name="tarif", min_value=Decimal("0.0000"))
    return f"{(dec if dec is not None else Decimal('0.0000')):.4f}"


def format_model_update_success_message(
    nom_modele: str,
    version: str,
    diffs: Sequence[FieldDiff],
) -> str:
    """Construit un message de confirmation lisible en français sans aucun nom de colonne SQL brut."""
    model_name = f"{str(nom_modele).strip()} {str(version).strip()}".strip()
    parts: list[str] = []
    for d in diffs:
        label = _MODEL_FIELD_LABELS.get(d.column, d.column.replace("_", " ").capitalize())
        if d.column in _TARIFF_COLUMNS:
            val_txt = f"{_format_tariff_4(d.new_value).replace('.', ',')} $/1M"
        elif d.column == "taille_contexte_tokens":
            val_txt = f"{format_context_window_option(int(d.new_value))} tokens"
        else:
            val_txt = str(d.new_value)
        parts.append(f"{label} ({val_txt})")
    if not parts:
        return f"Modèle {model_name} mis à jour."
    return f"Modèle {model_name} mis à jour : {', '.join(parts)}."


def build_models_catalog_rows(modeles: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Construit les lignes du tableau lecture seule du catalogue des modèles LLM avec logo éditeur."""
    active_editors = [str(m["editeur"]) for m in modeles if m.get("editeur")]
    color_map = build_provider_color_map(active_editors)
    rows: list[dict[str, Any]] = []
    for m in modeles:
        ed_str = str(m["editeur"])
        rows.append(
            {
                "Logo": get_provider_logo_uri(
                    ed_str,
                    fallback_color=get_provider_color(ed_str, color_map=color_map),
                ),
                "Éditeur": ed_str,
                "Modèle": str(m["nom_modele"]),
                "Version": str(m["version"]),
                "Mode": str(m["mode_utilisation"]),
                "Contexte (tokens)": int(m["taille_contexte_tokens"]),
                "Tarif Input ($/1M)": _format_tariff_4(m["tarif_input_hors_cache_million"]),
                "Tarif Output ($/1M)": _format_tariff_4(m["tarif_output_million"]),
                "Tarif Cache ($/1M)": _format_tariff_4(m["tarif_lecture_cache_million"]),
            }
        )
    return rows


def prepare_model_update(
    current_model: Mapping[str, Any],
    form_values: Mapping[str, Any],
    canonical_editors: Iterable[str] = (),
) -> tuple[tuple[Any, ...], list[FieldDiff]]:
    """Valide/normalise les valeurs saisies et calcule (expected_snapshot, diffs) pour update_single_entity_optimistic.

    Garantit :
    - L'ordre exact de TABLE_SPECS['modele'].mutable_cols pour expected_snapshot (CONC-1).
    - La normalisation Decimal à 4 décimales (SQL-4), entier >= 1, label sûr (SEC-2) et éditeur canonique (ST-3).
    - Zéro modification de la clé naturelle (nom_modele, version) (SQL-1).
    """
    spec = TABLE_SPECS["modele"]

    # 1. Validation et normalisation des nouvelles valeurs saisies
    safe_editeur = validate_safe_label(form_values.get("editeur"), "editeur")
    cleaned_editeur = blank_to_none(safe_editeur)
    if cleaned_editeur is None:
        raise UnitImportError("Champ 'editeur' obligatoire.")
    new_editeur = resolve_canonical_option(cleaned_editeur, canonical_editors) or cleaned_editeur

    new_ctx = parse_context_window_tokens(
        form_values.get("taille_contexte_tokens"),
        field_name="taille_contexte_tokens",
    )

    new_mode = blank_to_none(form_values.get("mode_utilisation"))
    allowed_modes = spec.check_values["mode_utilisation"]
    if new_mode not in allowed_modes:
        raise UnitImportError(
            f"Champ 'mode_utilisation' invalide ({new_mode!r}). "
            f"Valeurs autorisées : {', '.join(allowed_modes)}."
        )

    new_tarif_in = norm_numeric_4(
        form_values.get("tarif_input_hors_cache_million"),
        field_name="tarif_input_hors_cache_million",
        min_value=Decimal("0.0000"),
    )
    if new_tarif_in is None:
        raise UnitImportError("Champ 'tarif_input_hors_cache_million' obligatoire.")

    new_tarif_out = norm_numeric_4(
        form_values.get("tarif_output_million"),
        field_name="tarif_output_million",
        min_value=Decimal("0.0000"),
    )
    if new_tarif_out is None:
        raise UnitImportError("Champ 'tarif_output_million' obligatoire.")

    new_tarif_cache = norm_numeric_4(
        form_values.get("tarif_lecture_cache_million"),
        field_name="tarif_lecture_cache_million",
        min_value=Decimal("0.0000"),
    )
    if new_tarif_cache is None:
        raise UnitImportError("Champ 'tarif_lecture_cache_million' obligatoire.")

    normalized_new: dict[str, Any] = {
        "editeur": new_editeur,
        "taille_contexte_tokens": new_ctx,
        "mode_utilisation": new_mode,
        "tarif_input_hors_cache_million": new_tarif_in,
        "tarif_output_million": new_tarif_out,
        "tarif_lecture_cache_million": new_tarif_cache,
    }

    # 2. Normalisation canonique du snapshot actuel en base (ordre strict de mutable_cols)
    normalized_old: dict[str, Any] = {
        "editeur": blank_to_none(current_model.get("editeur")),
        "taille_contexte_tokens": norm_int(
            current_model.get("taille_contexte_tokens"),
            field_name="taille_contexte_tokens",
            min_value=1,
        ),
        "mode_utilisation": blank_to_none(current_model.get("mode_utilisation")),
        "tarif_input_hors_cache_million": norm_numeric_4(
            current_model.get("tarif_input_hors_cache_million"),
            field_name="tarif_input_hors_cache_million",
            min_value=Decimal("0.0000"),
        ),
        "tarif_output_million": norm_numeric_4(
            current_model.get("tarif_output_million"),
            field_name="tarif_output_million",
            min_value=Decimal("0.0000"),
        ),
        "tarif_lecture_cache_million": norm_numeric_4(
            current_model.get("tarif_lecture_cache_million"),
            field_name="tarif_lecture_cache_million",
            min_value=Decimal("0.0000"),
        ),
    }

    expected_snapshot = tuple(normalized_old[col] for col in spec.mutable_cols)
    diffs: list[FieldDiff] = [
        FieldDiff(column=col, old_value=normalized_old[col], new_value=normalized_new[col])
        for col in spec.mutable_cols
        if normalized_old[col] != normalized_new[col]
    ]
    return expected_snapshot, diffs


def _clear_model_widget_keys(id_modele: int) -> None:
    """Supprime les clés Streamlit des champs d'édition d'un modèle afin de recharger les valeurs fraîches."""
    for prefix in _MODEL_WIDGET_KEY_PREFIXES:
        st.session_state.pop(f"{prefix}{id_modele}", None)


@st.fragment
def render_tab_models() -> None:
    """Affiche le catalogue lecture seule des modèles LLM et le panneau de mise à jour optimiste (Opt. 8)."""
    render_scroll_anchor("aa-models-top")
    render_section_title("Catalogue des modèles LLM & Tarifs courants", icon="database")

    if st.session_state.get("models_flash_success"):
        flash_msg = str(st.session_state.pop("models_flash_success"))
        st.success(flash_msg.replace("$", "\\$"))
    if st.session_state.get("models_flash_warning"):
        st.warning(st.session_state.pop("models_flash_warning"))
    scroll_nonce = st.session_state.pop("models_scroll_top", None)
    if scroll_nonce is not None:
        trigger_scroll_to_anchor("aa-models-top", nonce=scroll_nonce)

    modeles = fetch_dropdown_modeles()
    if not modeles:
        render_empty_state_import_notice(
            "Aucun modèle LLM enregistré en base. Créez-en un depuis ",
            link_label="l'onglet Ajout de données",
            suffix_text=".",
        )
        return

    # ------------------------------------------------------------------------
    # Bloc 1 : Catalogue des modèles LLM (st.dataframe lecture seule)
    # ------------------------------------------------------------------------
    catalog_rows = build_models_catalog_rows(modeles)
    st.dataframe(
        pd.DataFrame(catalog_rows),
        width="stretch",
        hide_index=True,
        column_config={"Logo": st.column_config.ImageColumn("", width="small")},
    )

    # ------------------------------------------------------------------------
    # Bloc 2 : Mettre à jour un modèle & ses tarifs
    # ------------------------------------------------------------------------
    render_section_title(
        "Mettre à jour un modèle & ses tarifs",
        icon="sliders",
        help_text="La modification des tarifs s'applique uniquement aux futures exécutions.",
        help_placement="right",
    )

    with st.expander(
        ":material/tune: Modifier les paramètres et tarifs courants d'un modèle",
        expanded=True,
    ):
        models_by_id: dict[int, dict[str, Any]] = {int(m["id_modele"]): m for m in modeles}
        selected_id = st.selectbox(
            "Modèle à mettre à jour",
            options=list(models_by_id.keys()),
            format_func=lambda mid: models_by_id[mid]["label"],
            key="models_target_select",
        )
        selected = models_by_id[int(selected_id)]
        id_modele = int(selected["id_modele"])

        # Identifiant naturel non modifiable
        ro_c1, ro_c2 = st.columns(2)
        with ro_c1:
            st.text_input(
                "Nom du modèle",
                value=str(selected["nom_modele"]),
                disabled=True,
                key=f"upd_model_ro_nom_{id_modele}",
            )
        with ro_c2:
            st.text_input(
                "Version",
                value=str(selected["version"]),
                disabled=True,
                key=f"upd_model_ro_ver_{id_modele}",
            )
        st.caption("Le nom et la version identifient le modèle et ne peuvent pas être modifiés.")

        # Champs modifiables pré-remplis (clés incluant id_modele pour éviter ST-1)
        existing_editors = fetch_distinct_values("modele", "editeur")
        editor_options = _merge_distinct_options(
            existing_editors,
            _CANONICAL_PROVIDERS,
            prefill_val=str(selected["editeur"]),
        )
        current_editeur_canonical = (
            resolve_canonical_option(str(selected["editeur"]), editor_options)
            or str(selected["editeur"])
        )
        editeur_default_idx = (
            editor_options.index(current_editeur_canonical)
            if current_editeur_canonical in editor_options
            else 0
        )

        # Sélecteur d'éditeur hors st.form afin d'afficher instantanément l'alerte orange MET-1 (Opt. 8)
        raw_editeur = st.selectbox(
            "Éditeur",
            options=editor_options,
            index=editeur_default_idx,
            accept_new_options=True,
            key=f"upd_model_editeur_{id_modele}",
        )

        # Alerte si l'éditeur saisi diffère de la valeur actuelle en base
        preview_editeur = resolve_canonical_option(blank_to_none(raw_editeur), editor_options)
        current_editeur_db = blank_to_none(selected["editeur"])
        if preview_editeur is not None and preview_editeur != current_editeur_db:
            st.warning(MET1_EDITEUR_WARNING)

        # Champs numériques / mode regroupés dans un st.form : zéro rerun pendant la frappe (Opt. 8, ST-1)
        with st.form(
            key=f"form_upd_model_{id_modele}",
            border=False,
            enter_to_submit=False,
        ):
            m_c2, m_c3 = st.columns([1.0, 1.2])
            with m_c2:
                mode_options: tuple[str, str] = ("API", "local")
                mode_default_idx = 0 if selected["mode_utilisation"] == "API" else 1
                new_mode = st.selectbox(
                    "Mode d'utilisation",
                    options=mode_options,
                    index=mode_default_idx,
                    key=f"upd_model_mode_{id_modele}",
                )
            with m_c3:
                new_ctx = render_context_window_selectbox(
                    "Taille de contexte (tokens)",
                    default_tokens=int(selected["taille_contexte_tokens"]),
                    key=f"upd_model_ctx_{id_modele}",
                )

            t_c1, t_c2, t_c3 = st.columns(3)
            with t_c1:
                new_tarif_in = st.number_input(
                    "Tarif Input hors cache ($/1M)",
                    min_value=0.0,
                    max_value=999999.9999,
                    value=float(selected["tarif_input_hors_cache_million"]),
                    step=TARIFF_STEP_INPUT,
                    format="%.4f",
                    key=f"upd_model_tarif_in_{id_modele}",
                )
            with t_c2:
                new_tarif_out = st.number_input(
                    "Tarif Output ($/1M)",
                    min_value=0.0,
                    max_value=999999.9999,
                    value=float(selected["tarif_output_million"]),
                    step=TARIFF_STEP_OUTPUT,
                    format="%.4f",
                    key=f"upd_model_tarif_out_{id_modele}",
                )
            with t_c3:
                new_tarif_cache = st.number_input(
                    "Tarif lecture cache ($/1M)",
                    min_value=0.0,
                    max_value=999999.9999,
                    value=float(selected["tarif_lecture_cache_million"]),
                    step=TARIFF_STEP_CACHE,
                    format="%.4f",
                    key=f"upd_model_tarif_cache_{id_modele}",
                )

            save_clicked = st.form_submit_button(
                ":material/save: Enregistrer les modifications",
                type="primary",
            )

        if save_clicked:
            form_values = {
                "editeur": raw_editeur,
                "taille_contexte_tokens": new_ctx,
                "mode_utilisation": new_mode,
                "tarif_input_hors_cache_million": new_tarif_in,
                "tarif_output_million": new_tarif_out,
                "tarif_lecture_cache_million": new_tarif_cache,
            }
            try:
                expected_snapshot, diffs = prepare_model_update(
                    selected,
                    form_values,
                    canonical_editors=editor_options,
                )
                if not diffs:
                    st.info("Aucune modification détectée sur ce modèle.")
                else:
                    update_single_entity_optimistic(
                        "modele",
                        id_modele,
                        diffs,
                        expected_snapshot,
                    )
                    _clear_model_widget_keys(id_modele)
                    st.session_state["models_flash_success"] = format_model_update_success_message(
                        str(selected["nom_modele"]),
                        str(selected["version"]),
                        diffs,
                    )
                    st.session_state["models_scroll_top"] = time.time_ns()
                    st.rerun()
            except ConcurrencyConflictError as exc:
                clear_data_caches(("modele",))
                _clear_model_widget_keys(id_modele)
                st.session_state["models_flash_warning"] = (
                    f"Conflit de concurrence détecté : {exc} "
                    "Les valeurs actuelles en base ont été rechargées."
                )
                st.session_state["models_scroll_top"] = time.time_ns()
                try:
                    st.rerun(scope="fragment")
                except Exception:
                    st.rerun()
            except UnitImportError as exc:
                st.error(f"Validation refusée : {exc}")
            except psycopg.Error as exc:
                st.error("Erreur d'enregistrement : " + translate_db_error(exc))
