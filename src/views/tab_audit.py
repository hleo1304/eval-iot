"""Onglet 3 : Audit & Correction manuelle (RG-04 Trigger PL/pgSQL & RG-08 Preuves)."""

from __future__ import annotations

import pandas as pd
import psycopg
import streamlit as st

from src.importer import translate_db_error
from src.queries import (
    fetch_audit_executions,
    fetch_detection_proofs,
    fetch_execution_detections,
    fetch_occurrence_choices,
    update_detection_occurrences,
    update_proof_statuses,
)
from src.ui.theme import render_kpi_card, render_section_title

FP_LABEL = "NULL — Faux Positif (aucune occurrence)"


def render_tab_audit() -> None:
    """Affiche les outils de correction des correspondances et validation des preuves."""
    render_section_title("Audit & Correction manuelle des détections et preuves")

    df_execs = fetch_audit_executions()
    if df_execs.empty:
        st.info("Aucune exécution disponible en base. Importez les CSV dans **📥 Import CSV**.")
        return

    if st.session_state.get("audit_flash_success"):
        st.success(st.session_state.pop("audit_flash_success"))

    # Filtres rapides pour cibler les anomalies métier
    f_c1, f_c2 = st.columns([1, 2])
    with f_c1:
        filter_mode = st.selectbox(
            "Filtrer les exécutions",
            [
                "Toutes les exécutions",
                "Anomalies : FP avec preuve acceptée (RG-08)",
                "Anomalies : VP sans preuve acceptée",
                "Statut : terminée uniquement",
                "Statut : échouée / en cours",
            ],
        )

    filtered = df_execs.copy()
    if filter_mode == "Anomalies : FP avec preuve acceptée (RG-08)":
        filtered = filtered[filtered["nb_fp_confirmes"] > 0]
    elif filter_mode == "Anomalies : VP sans preuve acceptée":
        filtered = filtered[(filtered["vp"].fillna(0) > filtered["nb_vp_confirmees"])]
    elif filter_mode == "Statut : terminée uniquement":
        filtered = filtered[filtered["statut"] == "terminee"]
    elif filter_mode == "Statut : échouée / en cours":
        filtered = filtered[filtered["statut"] != "terminee"]

    if filtered.empty:
        st.warning("Aucune exécution ne correspond à ce filtre.")
        return

    def _exec_label(row: pd.Series) -> str:
        f1_txt = f"F1={float(row['f1_score']) * 100:.1f}%" if pd.notna(row["f1_score"]) else f"Statut={row['statut']}"
        return (
            f"#{int(row['id_execution'])} | {row['modele_label']} → {row['scenario_label']} "
            f"[{row['statut']}] ({f1_txt} · {int(row['nb_detections_totales'])} dét.)"
        )

    exec_options = {int(r["id_execution"]): _exec_label(r) for _, r in filtered.iterrows()}
    with f_c2:
        selected_exec_id = st.selectbox(
            "Exécution sélectionnée",
            options=list(exec_options.keys()),
            format_func=lambda eid: exec_options[eid],
        )

    exec_row = filtered[filtered["id_execution"] == selected_exec_id].iloc[0]
    id_scenario = int(exec_row["id_scenario"])

    # Rappel synthétique de l'exécution auditée
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        render_kpi_card("Statut exécution", str(exec_row["statut"]), subtitle=str(exec_row["scenario_label"]))
    with m2:
        vp_txt = f"{int(exec_row['vp'])}/{int(exec_row['nb_attendus'])}" if pd.notna(exec_row["vp"]) else "—"
        render_kpi_card("VP / Attendus", vp_txt, subtitle=f"FP={int(exec_row['fp']) if pd.notna(exec_row['fp']) else '—'}")
    with m3:
        f1_txt = f"{float(exec_row['f1_score']) * 100:.1f}%" if pd.notna(exec_row["f1_score"]) else "—"
        render_kpi_card("Score F1 actuel", f1_txt, subtitle="Recalculé dynamiquement par SQL")
    with m4:
        render_kpi_card(
            "Confirmées (RG-08)",
            f"{int(exec_row['nb_detections_confirmees'])}/{int(exec_row['nb_detections_totales'])}",
            subtitle=f"Dont {int(exec_row['nb_fp_confirmes'])} FP confirmé(s)",
            badge_tone="orange" if int(exec_row["nb_fp_confirmes"]) > 0 else "mint",
            badge="À vérifier" if int(exec_row["nb_fp_confirmes"]) > 0 else "Cohérent",
        )

    # ========================================================================
    # Bloc A : Correction VP/FP (DETECTION.id_occurrence + Trigger PL/pgSQL)
    # ========================================================================
    render_section_title("1. Qualification des détections (VP ↔ FP) — Protégé par Trigger PL/pgSQL")
    demo_trigger = st.toggle(
        "🧪 Mode test Trigger (piège en diamant) : afficher les occurrences de TOUS les scénarios",
        value=False,
        help="Permet de tenter volontairement une association inter-scénarios afin de vérifier le blocage par trg_check_detection_scenario (ERRCODE 23514).",
    )

    df_dets = fetch_execution_detections(selected_exec_id)
    df_occs = fetch_occurrence_choices(None if demo_trigger else id_scenario)

    occ_id_to_label: dict[int, str] = {}
    label_to_occ_id: dict[str, int | None] = {FP_LABEL: None}
    for _, o_row in df_occs.iterrows():
        oid = int(o_row["id_occurrence"])
        prefix = f"[S:{o_row['scenario_label']}] " if demo_trigger else ""
        lbl = f"#{oid} · {prefix}{o_row['emplacement_libelle']} — {o_row['vuln_nom']} ({o_row['severite']})"
        occ_id_to_label[oid] = lbl
        label_to_occ_id[lbl] = oid

    if df_dets.empty:
        st.info("Cette exécution ne contient aucune détection enregistrée.")
    else:
        det_edit_df = pd.DataFrame(
            {
                "id_detection": df_dets["id_detection"],
                "Qualif.": df_dets["qualification"],
                "Confirmée": df_dets["est_confirmee"],
                "Emplacement signalé": df_dets["emplacement_signale"],
                "Sévérité": df_dets["severite_estimee"],
                "Problème signalé": df_dets["probleme_signale"],
                "Preuves (+ / - / ?)": df_dets.apply(
                    lambda r: f"{int(r['nb_preuves_acceptees'])} / {int(r['nb_preuves_rejetees'])} / {int(r['nb_preuves_non_verifiees'])}",
                    axis=1,
                ),
                "Occurrence associée": df_dets["id_occurrence"].apply(
                    lambda x: occ_id_to_label.get(int(x), f"#{int(x)}") if pd.notna(x) else FP_LABEL
                ),
            }
        )

        # Assurer que les valeurs courantes figurent dans les options même si demo_trigger est off
        options_list = [FP_LABEL] + list(occ_id_to_label.values())
        edited_dets = st.data_editor(
            det_edit_df,
            key=f"editor_dets_{selected_exec_id}_{demo_trigger}",
            width="stretch",
            hide_index=True,
            disabled=[
                "id_detection",
                "Qualif.",
                "Confirmée",
                "Emplacement signalé",
                "Sévérité",
                "Problème signalé",
                "Preuves (+ / - / ?)",
            ],
            column_config={
                "id_detection": st.column_config.NumberColumn("ID", width="small"),
                "Qualif.": st.column_config.TextColumn("Qualif.", width="small"),
                "Confirmée": st.column_config.CheckboxColumn("Confirmée"),
                "Occurrence associée": st.column_config.SelectboxColumn(
                    "Occurrence associée (Vérité terrain)",
                    options=options_list,
                    required=True,
                    width="large",
                ),
            },
        )

        if st.button("💾 Enregistrer les correspondances VP/FP", type="primary"):
            updates: list[tuple[int, int | None]] = []
            for idx, new_row in edited_dets.iterrows():
                det_id = int(new_row["id_detection"])
                old_occ = df_dets.loc[idx, "id_occurrence"]
                old_occ_val = int(old_occ) if pd.notna(old_occ) else None
                new_occ_val = label_to_occ_id.get(str(new_row["Occurrence associée"]), old_occ_val)
                if new_occ_val != old_occ_val:
                    updates.append((det_id, new_occ_val))

            if not updates:
                st.info("Aucune modification détectée sur les correspondances.")
            else:
                try:
                    n_updated = update_detection_occurrences(updates)
                    st.session_state["audit_flash_success"] = (
                        f"{n_updated} détection(s) mise(s) à jour et vues KPI recalculées."
                    )
                    st.rerun()
                except psycopg.Error as exc:
                    st.error("Rejet PostgreSQL (intégrité métier préservée) — " + translate_db_error(exc))

    # ========================================================================
    # Bloc B : Validation des Preuves (PREUVE.statut_validation, RG-08)
    # ========================================================================
    render_section_title("2. Validation des preuves techniques (RG-08 — n'altère pas le score F1)")
    df_proofs = fetch_detection_proofs(selected_exec_id)
    if df_proofs.empty:
        st.info("Aucune preuve technique enregistrée pour les détections de cette exécution.")
    else:
        proof_edit_df = df_proofs.rename(
            columns={
                "id_preuve": "ID Preuve",
                "id_detection": "ID Dét.",
                "emplacement_signale": "Emplacement",
                "probleme_signale": "Problème",
                "outil": "Outil",
                "commande": "Commande",
                "resultat": "Résultat observé",
                "horodatage": "Horodatage",
                "statut_validation": "Statut validation",
            }
        )
        edited_proofs = st.data_editor(
            proof_edit_df,
            key=f"editor_proofs_{selected_exec_id}",
            width="stretch",
            hide_index=True,
            disabled=[
                "ID Preuve",
                "ID Dét.",
                "Emplacement",
                "Problème",
                "Outil",
                "Commande",
                "Résultat observé",
                "Horodatage",
            ],
            column_config={
                "ID Preuve": st.column_config.NumberColumn("ID", width="small"),
                "ID Dét.": st.column_config.NumberColumn("Dét.", width="small"),
                "Statut validation": st.column_config.SelectboxColumn(
                    "Statut validation",
                    options=["acceptee", "rejetee", "non_verifiee"],
                    required=True,
                ),
            },
        )

        if st.button("💾 Enregistrer la validation des preuves"):
            proof_updates: list[tuple[int, str]] = []
            for idx, new_row in edited_proofs.iterrows():
                pid = int(new_row["ID Preuve"])
                old_status = str(df_proofs.loc[idx, "statut_validation"])
                new_status = str(new_row["Statut validation"])
                if new_status != old_status:
                    proof_updates.append((pid, new_status))

            if not proof_updates:
                st.info("Aucun changement de statut sur les preuves.")
            else:
                try:
                    n_updated = update_proof_statuses(proof_updates)
                    st.session_state["audit_flash_success"] = (
                        f"{n_updated} preuve(s) validée(s). Taux de confirmation RG-08 mis à jour."
                    )
                    st.rerun()
                except psycopg.Error as exc:
                    st.error("Erreur PostgreSQL — " + translate_db_error(exc))
