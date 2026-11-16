"""Onglet 2 : Importation transactionnelle multi-CSV en mémoire (Zéro emoji)."""

from __future__ import annotations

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


def render_tab_import() -> None:
    """Affiche l'interface d'upload en mémoire et d'import transactionnel."""
    render_section_title("Importation transactionnelle des données client (CSV)", icon="database")
    st.caption(
        "Confidentialité RGPD/Client : les fichiers CSV sont lus exclusivement en mémoire "
        "et insérés dans une transaction PostgreSQL atomique (aucun fichier écrit sur disque ou Git)."
    )

    uploaded_files = st.file_uploader(
        "Déposez simultanément les 9 fichiers CSV (modeles.csv à preuves.csv)",
        type=["csv"],
        accept_multiple_files=True,
    )

    files_by_name = {f.name: f.getvalue() for f in (uploaded_files or [])}

    # Pré-diagnostic des 9 fichiers attendus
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
                    "Taille": "—",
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
            ":material/cloud_upload: Importer en base (Transaction atomique)",
            type="primary",
            disabled=not can_import,
        )
    with col_info:
        if not can_import:
            st.info("Sélectionnez les 9 fichiers CSV requis pour activer l'importation.")

    if trigger_import:
        try:
            parse_uploaded_csvs(files_by_name)
            with st.spinner("Exécution de la transaction PostgreSQL (résolution code_* -> id_* & UPSERT)..."):
                report = import_csv_bundle(files_by_name)
            st.session_state["last_import_report"] = report.to_rows()
            st.session_state["last_import_error"] = None
            st.rerun()
        except CsvImportError as exc:
            st.session_state["last_import_error"] = f"Validation CSV échouée (aucune donnée écrite) : {exc}"
        except psycopg.Error as exc:
            st.session_state["last_import_error"] = (
                "Transaction annulée (ROLLBACK complet) — " + translate_db_error(exc)
            )
        except Exception as exc:
            st.session_state["last_import_error"] = f"Erreur inattendue (ROLLBACK) : {exc}"

    if st.session_state.get("last_import_error"):
        st.error(st.session_state["last_import_error"])

    if st.session_state.get("last_import_report"):
        st.success("Importation transactionnelle réussie et caches analytiques rafraîchis.")
        st.dataframe(
            pd.DataFrame(st.session_state["last_import_report"]),
            width="stretch",
            hide_index=True,
        )
