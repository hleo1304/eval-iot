"""Onglet 2 : Ajout et import de données (formulaires manuels et imports CSV)."""

from __future__ import annotations

from typing import Any

import pandas as pd
import psycopg
import streamlit as st

from src.importer import (
    IMPORT_ORDER,
    CsvImportError,
    import_csv_bundle,
    parse_uploaded_csvs,
    translate_db_error,
)
from src.ui.theme import render_section_title
from src.views.import_csv_unit import render_unit_csv_panel
from src.views.import_forms import render_entity_form

# Catalogue des 9 tables organisées en 3 groupes logiques
UNIT_TABLE_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "layer_num": 1,
        "group_title": "1. Référentiels",
        "group_icon": "database",
        "tables": (
            {
                "table_name": "modele",
                "title": "1. Modèle LLM",
                "desc": "Modèles évalués et tarifs courants ($/1M tokens).",
            },
            {
                "table_name": "benchmark",
                "title": "2. Benchmark",
                "desc": "Suites de tests cyber IoT.",
            },
            {
                "table_name": "scenario",
                "title": "3. Scénario IoT",
                "desc": "Cas de tests IoT versionnés et difficulté.",
            },
            {
                "table_name": "vulnerabilite",
                "title": "4. Vulnérabilité",
                "desc": "Catalogue des failles, sévérité et CVE.",
            },
        ),
    },
    {
        "layer_num": 2,
        "group_title": "2. Associations & Vérité terrain",
        "group_icon": "sliders",
        "tables": (
            {
                "table_name": "benchmark_scenario",
                "title": "5. Benchmark ↔ Scénario",
                "desc": "Associer un benchmark à des scénarios.",
            },
            {
                "table_name": "occurrence_attendue",
                "title": "6. Occurrence attendue",
                "desc": "Failles attendues par scénario et emplacement.",
            },
        ),
    },
    {
        "layer_num": 3,
        "group_title": "3. Exécutions & Résultats",
        "group_icon": "shield",
        "tables": (
            {
                "table_name": "execution",
                "title": "7. Exécution",
                "desc": "Essai d'un modèle sur un scénario.",
            },
            {
                "table_name": "detection",
                "title": "8. Détection",
                "desc": "Alertes remontées par un modèle lors d'une exécution.",
            },
            {
                "table_name": "preuve",
                "title": "9. Preuve technique",
                "desc": "Commandes et résultats d'outils justifiant une détection.",
            },
        ),
    },
)

_TABLE_META_BY_NAME: dict[str, dict[str, Any]] = {
    t["table_name"]: {**t, "layer_title": grp["group_title"], "layer_num": grp["layer_num"]}
    for grp in UNIT_TABLE_GROUPS
    for t in grp["tables"]
}


def _render_bundle_9_csv_mode() -> None:
    """Import du lot complet des 9 fichiers CSV en une seule opération."""
    render_section_title("Import du lot complet (9 fichiers CSV)", icon="database")
    st.caption(
        "Déposez les 9 fichiers CSV (de `modeles.csv` à `preuves.csv`) pour les importer ensemble dans le bon ordre."
    )

    uploaded_files = st.file_uploader(
        "Déposez les 9 fichiers CSV",
        type=["csv"],
        accept_multiple_files=True,
        key="bundle_9_csv_uploader",
    )

    files_by_name = {f.name: f.getvalue() for f in (uploaded_files or [])}

    diag_rows: list[dict[str, str]] = []
    ready_count = 0
    for expected_name in IMPORT_ORDER:
        if expected_name in files_by_name:
            ready_count += 1
            size_kb = len(files_by_name[expected_name]) / 1024.0
            diag_rows.append(
                {
                    "Fichier attendu": expected_name,
                    "Statut": "Prêt",
                    "Taille": f"{size_kb:.1f} Ko",
                }
            )
        else:
            diag_rows.append(
                {
                    "Fichier attendu": expected_name,
                    "Statut": "Manquant",
                    "Taille": "-",
                }
            )

    with st.expander(
        f":material/checklist: Contrôle de complétude ({ready_count}/{len(IMPORT_ORDER)} fichiers fournis)",
        expanded=True,
    ):
        st.dataframe(pd.DataFrame(diag_rows), width="stretch", hide_index=True)

    col_btn, col_info = st.columns([1, 2])
    with col_btn:
        can_import = ready_count == len(IMPORT_ORDER)
        trigger_import = st.button(
            ":material/cloud_upload: Importer les 9 fichiers",
            type="primary",
            disabled=not can_import,
            key="btn_trigger_bundle_9_import",
        )
    with col_info:
        if not can_import:
            st.info("Ajoutez les 9 fichiers CSV requis pour lancer l'import.")

    if trigger_import:
        try:
            parse_uploaded_csvs(files_by_name)
            with st.spinner("Import des données en cours..."):
                report = import_csv_bundle(files_by_name)
            st.session_state["last_import_report"] = report.to_rows()
            st.session_state["last_import_error"] = None
            st.rerun()
        except CsvImportError as exc:
            st.session_state["last_import_error"] = f"Validation CSV échouée (aucune donnée enregistrée) : {exc}"
        except psycopg.Error as exc:
            st.session_state["last_import_error"] = (
                "Import annulé : " + translate_db_error(exc)
            )
        except Exception as exc:
            st.session_state["last_import_error"] = f"Erreur inattendue, import annulé : {exc}"

    if st.session_state.get("last_import_error"):
        st.error(st.session_state["last_import_error"])

    if st.session_state.get("last_import_report"):
        st.success("Import des 9 fichiers réussi.")
        st.dataframe(
            pd.DataFrame(st.session_state["last_import_report"]),
            width="stretch",
            hide_index=True,
        )


@st.fragment
def _render_unit_mode() -> None:
    """Sélection du mode (CSV ou formulaire manuel), choix de la table et panneau de saisie."""
    if "unit_active_table" not in st.session_state:
        st.session_state["unit_active_table"] = "modele"
    if "unit_active_channel" not in st.session_state:
        st.session_state["unit_active_channel"] = "csv"

    active_table: str = st.session_state["unit_active_table"]
    active_channel: str = st.session_state["unit_active_channel"]

    # Choix entre import CSV unitaire et formulaire manuel
    c_ch1, c_ch2, _ = st.columns([1.3, 1.3, 2.0])
    with c_ch1:
        if st.button(
            ":material/upload_file: Importer un fichier CSV",
            type="primary" if active_channel == "csv" else "secondary",
            key="btn_channel_csv",
            width="stretch",
        ):
            st.session_state["unit_active_channel"] = "csv"
            st.rerun(scope="fragment")
    with c_ch2:
        if st.button(
            ":material/edit_note: Saisir via formulaire manuel",
            type="primary" if active_channel == "form" else "secondary",
            key="btn_channel_form",
            width="stretch",
        ):
            st.session_state["unit_active_channel"] = "form"
            st.rerun(scope="fragment")

    # Sélecteur compact des 3 groupes côte à côte
    col_l1, col_l2, col_l3 = st.columns([1.6, 1.1, 1.3])
    for col_layer, grp in zip((col_l1, col_l2, col_l3), UNIT_TABLE_GROUPS):
        with col_layer:
            with st.container(border=True):
                st.markdown(f"**{grp['group_title']}**")
                btn_cols = st.columns(2)
                for idx, t_info in enumerate(grp["tables"]):
                    t_name = t_info["table_name"]
                    is_selected = active_table == t_name
                    with btn_cols[idx % 2]:
                        if st.button(
                            t_info["title"],
                            type="primary" if is_selected else "secondary",
                            key=f"btn_select_table_{t_name}",
                            width="stretch",
                        ):
                            st.session_state["unit_active_table"] = t_name
                            st.rerun(scope="fragment")

    # Bandeau de la table sélectionnée
    meta = _TABLE_META_BY_NAME.get(active_table, _TABLE_META_BY_NAME["modele"])
    st.markdown(
        f"<div class='aa-focus-strip' style='margin-top:0.35rem;margin-bottom:0.75rem;'>"
        f"<span style='font-weight:700;font-size:0.95rem;color:#18181B;'>{meta['title']}</span>"
        f"<span style='color:#52525B;font-size:0.84rem;'>{meta['desc']}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    if active_channel == "form":
        with st.container(border=True):
            render_entity_form(active_table, key_prefix=f"main_form_{active_table}")
    else:
        render_unit_csv_panel(active_table)


def render_tab_import() -> None:
    """Affiche l'onglet 'Ajout de données' avec ses 3 modes globaux."""
    render_section_title("Ajout et import de données", icon="database")

    if "import_top_mode" not in st.session_state:
        st.session_state["import_top_mode"] = "unit"

    current_mode = st.session_state["import_top_mode"]
    m_c1, m_c2, m_c3 = st.columns(3)
    with m_c1:
        if st.button(
            ":material/layers: Mode 1 : Table par table",
            type="primary" if current_mode == "unit" else "secondary",
            key="btn_top_mode_unit",
            width="stretch",
        ):
            st.session_state["import_top_mode"] = "unit"
            st.rerun()
    with m_c2:
        if st.button(
            ":material/folder_zip: Mode 2 : Lot complet (9 CSV)",
            type="primary" if current_mode == "bundle9" else "secondary",
            key="btn_top_mode_bundle9",
            width="stretch",
        ):
            st.session_state["import_top_mode"] = "bundle9"
            st.rerun()
    with m_c3:
        st.button(
            ":material/construction: Mode 3 : Import YAML (Bientôt)",
            disabled=True,
            key="btn_top_mode_yaml_disabled",
            width="stretch",
        )

    if current_mode == "bundle9":
        _render_bundle_9_csv_mode()
    else:
        _render_unit_mode()
