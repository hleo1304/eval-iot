"""Onglet 3 : Audit & Correction manuelle (RG-04 Trigger PL/pgSQL & RG-08 Preuves : Zéro emoji)."""

from __future__ import annotations

import html
import time
from typing import Any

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
from src.ui.logos import get_provider_logo_html
from src.ui.theme import (
    render_empty_state_import_notice,
    render_kpi_card,
    render_scroll_anchor,
    render_section_title,
    render_toggle_with_help,
    trigger_scroll_to_anchor,
)

FP_LABEL = "NULL : Faux Positif (aucune occurrence)"


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    return int(round(float(val)))


@st.fragment
def render_tab_audit() -> None:
    """Affiche les tableaux d'audit en lecture seule (st.dataframe) et les contrôles de correction (Opt. 8)."""
    render_scroll_anchor("aa-audit-top")
    render_section_title("Audit & Correction manuelle des détections et preuves", icon="shield")

    df_execs = fetch_audit_executions()
    if df_execs.empty:
        render_empty_state_import_notice(
            "Aucune exécution disponible en base. Ajoutez ou importez des données dans ",
            link_label="l'onglet Ajout de données",
            suffix_text=".",
        )
        return

    if st.session_state.get("audit_flash_success"):
        st.success(st.session_state.pop("audit_flash_success"))
    scroll_nonce = st.session_state.pop("audit_scroll_top", None)
    if scroll_nonce is not None:
        trigger_scroll_to_anchor("aa-audit-top", nonce=scroll_nonce)

    # Filtres rapides pour cibler les exécutions et anomalies métier
    f_c1, f_c2 = st.columns([1, 2])
    with f_c1:
        filter_mode = st.selectbox(
            "Filtrer les exécutions",
            [
                "Toutes les exécutions",
                "Statut : terminée uniquement",
                "Anomalies : FP avec preuve acceptée",
                "Anomalies : VP sans preuve acceptée",
                "Statut : échouée / en cours",
            ],
        )

    filtered = df_execs.copy()
    if filter_mode == "Anomalies : FP avec preuve acceptée":
        filtered = filtered[filtered["nb_fp_confirmes"].fillna(0) > 0]
    elif filter_mode == "Anomalies : VP sans preuve acceptée":
        filtered = filtered[filtered["vp"].fillna(0) > filtered["nb_vp_confirmees"].fillna(0)]
    elif filter_mode == "Statut : terminée uniquement":
        filtered = filtered[filtered["statut"] == "terminee"]
    elif filter_mode == "Statut : échouée / en cours":
        filtered = filtered[filtered["statut"] != "terminee"]

    if filtered.empty:
        st.warning("Aucune exécution ne correspond à ce filtre.")
        return

    # Sélectionner par défaut la première exécution contenant des détections afin d'éviter un tableau vide à l'ouverture
    default_idx = 0
    for pos, (_, r_cand) in enumerate(filtered.iterrows()):
        if _safe_int(r_cand.get("nb_detections_totales"), 0) > 0:
            default_idx = pos
            break

    def _exec_label(row: pd.Series) -> str:
        dt_val = row.get("date_heure_debut")
        dt_short = pd.Timestamp(dt_val).strftime("%Y-%m-%d %H:%M") if pd.notna(dt_val) else "-"
        scen_raw = str(row["scenario_label"])
        scen_short = scen_raw if len(scen_raw) <= 28 else scen_raw[:25] + "..."
        f1_txt = (
            f"F1={float(row['f1_score']) * 100:.1f}%"
            if pd.notna(row["f1_score"])
            else f"{row['statut']}"
        )
        return (
            f"{dt_short} | #{_safe_int(row['id_execution'])} | {row['modele_label']} "
            f"[{row['statut']}] | {scen_short} ({f1_txt} · {_safe_int(row['nb_detections_totales'])} dét.)"
        )

    exec_options = {_safe_int(r["id_execution"]): _exec_label(r) for _, r in filtered.iterrows()}
    exec_keys = list(exec_options.keys())
    with f_c2:
        selected_exec_id = st.selectbox(
            "Exécution sélectionnée",
            options=exec_keys,
            index=default_idx,
            format_func=lambda eid: exec_options[eid],
        )

    exec_row = filtered[filtered["id_execution"] == selected_exec_id].iloc[0]
    id_scenario = _safe_int(exec_row["id_scenario"])

    # Fiche modèle avec logo vectoriel SVG de l'exécution auditée
    logo_html = get_provider_logo_html(str(exec_row["editeur"]), size=22)
    st.markdown(
        f"""
        <div class="aa-focus-strip" style="margin-top:0.2rem;">
            {logo_html}
            <span style="font-weight:700;font-size:0.9rem;color:#18181B;">
                Exécution #{_safe_int(exec_row['id_execution'])} · {html.escape(str(exec_row['modele_label']))}
            </span>
            <span style="color:#52525B;font-size:0.84rem;">
                ({html.escape(str(exec_row['editeur']))}) - Scénario : <b>{html.escape(str(exec_row['scenario_label']))}</b> [{html.escape(str(exec_row['difficulte']))}]
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Rappel synthétique de l'exécution auditée
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        render_kpi_card("Statut exécution", str(exec_row["statut"]), subtitle=str(exec_row["scenario_label"]))
    with m2:
        vp_txt = (
            f"{_safe_int(exec_row['vp'])}/{_safe_int(exec_row['nb_attendus'])}"
            if pd.notna(exec_row["vp"])
            else "-"
        )
        fp_sub = f"FP={_safe_int(exec_row['fp'])}" if pd.notna(exec_row["fp"]) else "FP=-"
        render_kpi_card("VP / Attendus", vp_txt, subtitle=fp_sub)
    with m3:
        f1_txt = f"{float(exec_row['f1_score']) * 100:.1f}%" if pd.notna(exec_row["f1_score"]) else "-"
        render_kpi_card("Score F1 actuel", f1_txt, subtitle="Recalculé automatiquement")
    with m4:
        nb_fp_conf = _safe_int(exec_row["nb_fp_confirmes"])
        render_kpi_card(
            "Détections confirmées",
            f"{_safe_int(exec_row['nb_detections_confirmees'])}/{_safe_int(exec_row['nb_detections_totales'])}",
            subtitle=f"Dont {nb_fp_conf} FP confirmé(s)",
            badge_tone="orange" if nb_fp_conf > 0 else "mint",
            badge="À vérifier" if nb_fp_conf > 0 else "Cohérent",
        )

    # ========================================================================
    # Bloc A : Qualification des détections (VP / FP) : st.dataframe lecture seule
    # ========================================================================
    render_section_title("1. Qualification des détections (VP / FP)", icon="sliders")

    df_dets = fetch_execution_detections(selected_exec_id)
    df_occs_scen = fetch_occurrence_choices(id_scenario)

    occ_id_to_label_scen: dict[int, str] = {}
    for _, o_row in df_occs_scen.iterrows():
        oid = _safe_int(o_row["id_occurrence"])
        occ_id_to_label_scen[oid] = (
            f"#{oid} · {o_row['emplacement_libelle']} - {o_row['vuln_nom']} ({o_row['severite']})"
        )

    if df_dets.empty:
        st.info(
            "Cette exécution ne contient aucune détection enregistrée "
            f"(statut actuel : `{exec_row['statut']}`)."
        )
    else:
        det_rows: list[dict[str, Any]] = []
        for _, r in df_dets.iterrows():
            occ_val = r["id_occurrence"]
            if pd.notna(occ_val):
                oid = _safe_int(occ_val)
                occ_str = occ_id_to_label_scen.get(
                    oid,
                    f"#{oid} · {r.get('emplacement_attendu') or ''} - {r.get('vulnerabilite_attendue') or ''}",
                )
            else:
                occ_str = FP_LABEL
            det_rows.append(
                {
                    "ID": _safe_int(r["id_detection"]),
                    "Qualif.": str(r["qualification"]),
                    "Confirmée": "Oui" if bool(r["est_confirmee"]) else "Non",
                    "Emplacement signalé": str(r["emplacement_signale"]),
                    "Sévérité": str(r["severite_estimee"]),
                    "Problème signalé": str(r["probleme_signale"]),
                    "Preuves (+ / - / ?)": (
                        f"{_safe_int(r['nb_preuves_acceptees'])} / "
                        f"{_safe_int(r['nb_preuves_rejetees'])} / "
                        f"{_safe_int(r['nb_preuves_non_verifiees'])}"
                    ),
                    "Occurrence associée (Vérité terrain)": occ_str,
                }
            )
        st.dataframe(pd.DataFrame(det_rows), width="stretch", hide_index=True)

        with st.expander(":material/edit_note: Modifier l'occurrence associée d'une détection"):
            demo_trigger = render_toggle_with_help(
                "Afficher aussi les occurrences des autres scénarios (mode test)",
                value=False,
                key=f"audit_demo_trigger_{selected_exec_id}",
                help_text="Permet de tester le blocage lors du rattachement à un autre scénario.",
                placement="right",
                icon_prefix=":material/science: ",
            )
            df_occs_all = fetch_occurrence_choices(None if demo_trigger else id_scenario)
            occ_choices_map: dict[int | None, str] = {None: FP_LABEL}
            for _, o_row in df_occs_all.iterrows():
                oid = _safe_int(o_row["id_occurrence"])
                prefix = f"[S:{o_row['scenario_label']}] " if demo_trigger else ""
                occ_choices_map[oid] = (
                    f"#{oid} · {prefix}{o_row['emplacement_libelle']} - {o_row['vuln_nom']} ({o_row['severite']})"
                )

            det_choices_map = {
                _safe_int(r["id_detection"]): (
                    f"Détection #{_safe_int(r['id_detection'])} [{r['qualification']}] - "
                    f"{r['emplacement_signale']} ({r['probleme_signale']})"
                )
                for _, r in df_dets.iterrows()
            }
            sel_det_id = st.selectbox(
                "Détection à corriger",
                options=list(det_choices_map.keys()),
                format_func=lambda did: det_choices_map[did],
                key=f"sel_det_{selected_exec_id}",
            )
            cur_det_row = df_dets[df_dets["id_detection"] == sel_det_id].iloc[0]
            cur_occ_id = (
                _safe_int(cur_det_row["id_occurrence"])
                if pd.notna(cur_det_row["id_occurrence"])
                else None
            )
            occ_keys = list(occ_choices_map.keys())
            cur_occ_idx = occ_keys.index(cur_occ_id) if cur_occ_id in occ_keys else 0

            with st.form(
                key=f"form_audit_det_{selected_exec_id}_{sel_det_id}_{demo_trigger}",
                border=False,
                enter_to_submit=False,
            ):
                c_occ, c_btn = st.columns([3, 1])
                with c_occ:
                    sel_occ_id = st.selectbox(
                        "Nouvelle occurrence associée",
                        options=occ_keys,
                        index=cur_occ_idx,
                        format_func=lambda oid: occ_choices_map[oid],
                        key=f"sel_occ_{selected_exec_id}_{sel_det_id}_{demo_trigger}",
                    )
                with c_btn:
                    st.markdown("<div style='height: 1.7rem;'></div>", unsafe_allow_html=True)
                    save_det = st.form_submit_button(
                        ":material/save: Enregistrer",
                        type="primary",
                    )
            if save_det:
                if sel_occ_id == cur_occ_id:
                    st.info("Aucune modification détectée sur cette correspondance.")
                else:
                    try:
                        n_updated = update_detection_occurrences([(sel_det_id, sel_occ_id)])
                        st.session_state["audit_flash_success"] = (
                            f"{n_updated} détection mise à jour et vues KPI recalculées."
                        )
                        st.session_state["audit_scroll_top"] = time.time_ns()
                        st.rerun()
                    except psycopg.Error as exc:
                        st.error("Modification refusée : " + translate_db_error(exc))

    # ========================================================================
    # Bloc B : Validation des preuves techniques : st.dataframe lecture seule
    # ========================================================================
    render_section_title(
        "2. Validation des preuves techniques",
        icon="check_circle",
        help_text="Valider les preuves met à jour le taux de confirmation sans modifier le F1.",
        help_placement="right",
    )
    df_proofs = fetch_detection_proofs(selected_exec_id)
    if df_proofs.empty:
        st.info("Aucune preuve technique enregistrée pour les détections de cette exécution.")
    else:
        proof_rows: list[dict[str, Any]] = []
        for _, p_row in df_proofs.iterrows():
            ts_val = p_row["horodatage"]
            ts_str = pd.Timestamp(ts_val).strftime("%Y-%m-%d %H:%M:%S") if pd.notna(ts_val) else "-"
            proof_rows.append(
                {
                    "ID Preuve": _safe_int(p_row["id_preuve"]),
                    "ID Dét.": _safe_int(p_row["id_detection"]),
                    "Statut": str(p_row["statut_validation"]),
                    "Emplacement": str(p_row["emplacement_signale"]),
                    "Problème": str(p_row["probleme_signale"]),
                    "Outil": str(p_row["outil"]),
                    "Commande": str(p_row["commande"]),
                    "Résultat observé": str(p_row["resultat"]),
                    "Horodatage": ts_str,
                }
            )
        st.dataframe(pd.DataFrame(proof_rows), width="stretch", hide_index=True)

        with st.expander(":material/verified: Modifier le statut de validation d'une preuve"):
            proof_choices_map = {
                _safe_int(r["id_preuve"]): (
                    f"Preuve #{_safe_int(r['id_preuve'])} (Dét. #{_safe_int(r['id_detection'])}) - "
                    f"{r['outil']} [{r['statut_validation']}]"
                )
                for _, r in df_proofs.iterrows()
            }
            sel_proof_id = st.selectbox(
                "Preuve sélectionnée",
                options=list(proof_choices_map.keys()),
                format_func=lambda pid: proof_choices_map[pid],
                key=f"sel_proof_{selected_exec_id}",
            )
            cur_proof_row = df_proofs[df_proofs["id_preuve"] == sel_proof_id].iloc[0]
            cur_status = str(cur_proof_row["statut_validation"])
            status_opts = ["acceptee", "rejetee", "non_verifiee"]
            cur_status_idx = status_opts.index(cur_status) if cur_status in status_opts else 0

            with st.form(
                key=f"form_audit_proof_{selected_exec_id}_{sel_proof_id}",
                border=False,
                enter_to_submit=False,
            ):
                p_c2, p_c3 = st.columns([2, 1])
                with p_c2:
                    new_status = st.selectbox(
                        "Nouveau statut de validation",
                        options=status_opts,
                        index=cur_status_idx,
                        key=f"sel_proof_status_{selected_exec_id}_{sel_proof_id}",
                    )
                with p_c3:
                    st.markdown("<div style='height: 1.7rem;'></div>", unsafe_allow_html=True)
                    save_proof = st.form_submit_button(
                        ":material/check_circle: Valider",
                        type="primary",
                    )
            if save_proof:
                if new_status == cur_status:
                    st.info("Aucun changement de statut sur cette preuve.")
                else:
                    try:
                        n_updated = update_proof_statuses([(sel_proof_id, new_status)])
                        st.session_state["audit_flash_success"] = (
                            f"{n_updated} preuve mise à jour. Taux de confirmation actualisé."
                        )
                        st.session_state["audit_scroll_top"] = time.time_ns()
                        st.rerun()
                    except psycopg.Error as exc:
                        st.error("Erreur d'enregistrement : " + translate_db_error(exc))
