"""Onglet Suppression de données : sélection libre, aperçu d'impact et confirmation sécurisée."""

from __future__ import annotations

from typing import Any

import pandas as pd
import psycopg
import streamlit as st

from src.crud import (
    DeleteImpactPlan,
    execute_delete_with_guard,
    fetch_detections_for_execution,
    fetch_dropdown_benchmark_scenarios,
    fetch_dropdown_benchmarks,
    fetch_dropdown_executions,
    fetch_dropdown_modeles,
    fetch_dropdown_occurrences,
    fetch_dropdown_scenarios,
    fetch_dropdown_vulnerabilites,
    fetch_preuves_for_detection,
    inspect_delete_impact,
)
from src.db import clear_data_caches
from src.importer import translate_db_error
from src.ui.theme import render_section_title
from src.unit_import import ConcurrencyConflictError, UnitImportError
from src.views.tab_import import UNIT_TABLE_GROUPS

_TABLE_DISPLAY_NAMES: dict[str, str] = {
    "modele": "Modèles",
    "benchmark": "Benchmarks",
    "scenario": "Scénarios",
    "benchmark_scenario": "Liaisons Benchmark-Scénario",
    "vulnerabilite": "Vulnérabilités",
    "occurrence_attendue": "Occurrences attendues",
    "execution": "Exécutions",
    "detection": "Détections",
    "preuve": "Preuves techniques",
}

_BLOCKING_GUIDANCE: dict[str, str] = {}

_CASCADE_DESCRIPTIONS: dict[str, str] = {
    "execution": "Exécutions rattachées supprimées (met à jour les KPI et coûts globaux).",
    "benchmark_scenario": "Liaisons supprimées (les scénarios et benchmarks eux-mêmes sont conservés).",
    "occurrence_attendue": "Occurrences de vérité terrain du scénario supprimées.",
    "detection": "Détections associées supprimées (met à jour les scores VP/FP/F1 et KPI).",
    "preuve": "Traces d'outils cyber rattachées supprimées.",
}


def _format_pk_key(target_pk: int | tuple[int, int]) -> str:
    if isinstance(target_pk, tuple):
        return f"{target_pk[0]}_{target_pk[1]}"
    return str(target_pk)


def _select_target_pk(active_table: str) -> int | tuple[int, int] | None:
    """Affiche le sélecteur sans pré-sélection et retourne la clé primaire choisie."""
    if active_table == "modele":
        rows = fetch_dropdown_modeles()
        if not rows:
            st.info("Aucun modèle présent en base.")
            return None
        opts = {int(r["id_modele"]): f"#{r['id_modele']} | {r['label']}" for r in rows}
        return st.selectbox(
            "Modèle à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir un modèle...",
            format_func=lambda k: opts[k],
            key="del_target_modele",
        )

    if active_table == "benchmark":
        rows = fetch_dropdown_benchmarks()
        if not rows:
            st.info("Aucun benchmark présent en base.")
            return None
        opts = {int(r["id_benchmark"]): f"#{r['id_benchmark']} | {r['label']}" for r in rows}
        return st.selectbox(
            "Benchmark à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir un benchmark...",
            format_func=lambda k: opts[k],
            key="del_target_benchmark",
        )

    if active_table == "scenario":
        rows = fetch_dropdown_scenarios()
        if not rows:
            st.info("Aucun scénario présent en base.")
            return None
        opts = {int(r["id_scenario"]): f"#{r['id_scenario']} | {r['label']}" for r in rows}
        return st.selectbox(
            "Scénario à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir un scénario...",
            format_func=lambda k: opts[k],
            key="del_target_scenario",
        )

    if active_table == "vulnerabilite":
        rows = fetch_dropdown_vulnerabilites()
        if not rows:
            st.info("Aucune vulnérabilité présente en base.")
            return None
        opts = {int(r["id_vuln"]): f"#{r['id_vuln']} | {r['label']}" for r in rows}
        return st.selectbox(
            "Vulnérabilité à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir une vulnérabilité...",
            format_func=lambda k: opts[k],
            key="del_target_vulnerabilite",
        )

    if active_table == "benchmark_scenario":
        rows = fetch_dropdown_benchmark_scenarios()
        if not rows:
            st.info("Aucune association Benchmark-Scénario présente en base.")
            return None
        opts = {tuple(r["pk"]): str(r["label"]) for r in rows}
        return st.selectbox(
            "Association Benchmark <-> Scénario à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir une association...",
            format_func=lambda k: opts[k],
            key="del_target_benchmark_scenario",
        )

    if active_table == "occurrence_attendue":
        all_occ = fetch_dropdown_occurrences()
        if not all_occ:
            st.info("Aucune occurrence attendue présente en base.")
            return None
        scenarios = fetch_dropdown_scenarios()
        scen_opts: list[int | None] = [None, *[int(s["id_scenario"]) for s in scenarios]]
        scen_labels = {int(s["id_scenario"]): f"#{s['id_scenario']} | {s['label']}" for s in scenarios}
        c_f, c_o = st.columns([1.0, 1.8])
        with c_f:
            selected_scen = st.selectbox(
                "Filtrer par scénario",
                options=scen_opts,
                format_func=lambda sid: "Tous les scénarios" if sid is None else scen_labels.get(sid, str(sid)),
                key="del_occ_filter_scenario",
            )
        filtered_occ = (
            all_occ
            if selected_scen is None
            else [o for o in all_occ if int(o["id_scenario"]) == int(selected_scen)]
        )
        if not filtered_occ:
            st.info("Aucune occurrence attendue pour le scénario sélectionné.")
            return None
        opts = {int(o["id_occurrence"]): str(o["label"]) for o in filtered_occ}
        with c_o:
            return st.selectbox(
                "Occurrence attendue à supprimer",
                options=list(opts.keys()),
                index=None,
                placeholder="Choisir une occurrence...",
                format_func=lambda k: opts[k],
                key=f"del_target_occurrence_{selected_scen}",
            )

    if active_table == "execution":
        rows = fetch_dropdown_executions()
        if not rows:
            st.info("Aucune exécution présente en base.")
            return None
        opts = {
            int(r["id_execution"]): f"{r['label']} ({r['nb_detections']} dét.)"
            for r in rows
        }
        return st.selectbox(
            "Exécution à supprimer",
            options=list(opts.keys()),
            index=None,
            placeholder="Choisir une exécution...",
            format_func=lambda k: opts[k],
            key="del_target_execution",
        )

    if active_table == "detection":
        execs = fetch_dropdown_executions()
        if not execs:
            st.info("Aucune exécution présente en base.")
            return None
        exec_opts = {
            int(e["id_execution"]): f"{e['label']} ({e['nb_detections']} dét.)"
            for e in execs
        }
        c1, c2 = st.columns(2)
        with c1:
            sel_exec = st.selectbox(
                "1. Exécution parente",
                options=list(exec_opts.keys()),
                index=None,
                placeholder="Choisir une exécution...",
                format_func=lambda k: exec_opts[k],
                key="del_det_exec_id",
            )
        if sel_exec is None:
            return None
        dets = fetch_detections_for_execution(int(sel_exec))
        if not dets:
            st.info("Aucune détection enregistrée pour cette exécution.")
            return None
        det_opts = {
            int(d["id_detection"]): f"{d['label']} ({d['nb_preuves']} preuve(s))"
            for d in dets
        }
        with c2:
            return st.selectbox(
                "2. Détection à supprimer",
                options=list(det_opts.keys()),
                index=None,
                placeholder="Choisir une détection...",
                format_func=lambda k: det_opts[k],
                key=f"del_target_detection_{sel_exec}",
            )

    if active_table == "preuve":
        execs = fetch_dropdown_executions()
        if not execs:
            st.info("Aucune exécution présente en base.")
            return None
        exec_opts = {
            int(e["id_execution"]): f"{e['label']} ({e['nb_detections']} dét.)"
            for e in execs
        }
        c1, c2 = st.columns(2)
        with c1:
            sel_exec = st.selectbox(
                "1. Exécution parente",
                options=list(exec_opts.keys()),
                index=None,
                placeholder="Choisir une exécution...",
                format_func=lambda k: exec_opts[k],
                key="del_prv_exec_id",
            )
        if sel_exec is None:
            return None
        dets = fetch_detections_for_execution(int(sel_exec))
        if not dets:
            st.info("Aucune détection enregistrée pour cette exécution.")
            return None
        det_opts = {
            int(d["id_detection"]): f"{d['label']} ({d['nb_preuves']} preuve(s))"
            for d in dets
        }
        with c2:
            sel_det = st.selectbox(
                "2. Détection parente",
                options=list(det_opts.keys()),
                index=None,
                placeholder="Choisir une détection...",
                format_func=lambda k: det_opts[k],
                key=f"del_prv_det_id_{sel_exec}",
            )
        if sel_det is None:
            return None
        preuves = fetch_preuves_for_detection(int(sel_det))
        if not preuves:
            st.info("Aucune preuve technique enregistrée pour cette détection.")
            return None
        prv_opts = {int(p["id_preuve"]): str(p["label"]) for p in preuves}
        return st.selectbox(
            "3. Preuve à supprimer",
            options=list(prv_opts.keys()),
            index=None,
            placeholder="Choisir une preuve...",
            format_func=lambda k: prv_opts[k],
            key=f"del_target_preuve_{sel_det}",
        )

    return None


def _render_impact_metrics(active_table: str, plan: DeleteImpactPlan) -> None:
    """Affiche uniquement les métriques d'impact pertinentes pour la table sélectionnée."""
    if active_table == "modele":
        c1, c2, c3 = st.columns(3)
        c1.metric("Exécutions supprimées", int(plan.cascade_counts.get("execution", 0)))
        c2.metric("Détections supprimées", int(plan.cascade_counts.get("detection", 0)))
        c3.metric("Preuves supprimées", int(plan.cascade_counts.get("preuve", 0)))
    elif active_table == "execution":
        c1, c2 = st.columns(2)
        c1.metric("Détections supprimées", int(plan.cascade_counts.get("detection", 0)))
        c2.metric("Preuves supprimées", int(plan.cascade_counts.get("preuve", 0)))
    elif active_table == "occurrence_attendue":
        c1, c2 = st.columns(2)
        c1.metric("Détections passées en FP", int(plan.set_null_counts.get("detection", 0)))
        c2.metric(
            "Exécutions terminées impactées",
            int(plan.extra_info.get("impacted_completed_executions", 0)),
        )
    elif active_table == "scenario":
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Liaisons", int(plan.cascade_counts.get("benchmark_scenario", 0)))
        c2.metric("Occurrences", int(plan.cascade_counts.get("occurrence_attendue", 0)))
        c3.metric("Exécutions", int(plan.cascade_counts.get("execution", 0)))
        c4.metric("Détections", int(plan.cascade_counts.get("detection", 0)))
        c5.metric("Preuves", int(plan.cascade_counts.get("preuve", 0)))
    elif active_table == "vulnerabilite":
        c1, c2, c3 = st.columns(3)
        c1.metric("Occurrences supprimées", int(plan.cascade_counts.get("occurrence_attendue", 0)))
        c2.metric("Détections passées en FP", int(plan.set_null_counts.get("detection", 0)))
        c3.metric(
            "Exécutions impactées",
            int(plan.extra_info.get("impacted_completed_executions", 0)),
        )
    elif active_table == "benchmark":
        st.metric("Liaisons benchmark supprimées", int(plan.cascade_counts.get("benchmark_scenario", 0)))
    elif active_table == "detection":
        st.metric("Preuves supprimées", int(plan.cascade_counts.get("preuve", 0)))


def _build_impact_rows(active_table: str, plan: DeleteImpactPlan) -> list[dict[str, Any]]:
    """Construit le tableau récapitulatif des lignes impactées par la suppression."""
    rows: list[dict[str, Any]] = [
        {
            "Table": _TABLE_DISPLAY_NAMES.get(active_table, active_table),
            "Action": "Suppression directe",
            "Lignes": 1,
            "Conséquence": "Élément sélectionné supprimé définitivement.",
        }
    ]
    for tbl, cnt in plan.cascade_counts.items():
        if int(cnt) > 0:
            rows.append(
                {
                    "Table": _TABLE_DISPLAY_NAMES.get(tbl, tbl),
                    "Action": "Suppression en cascade",
                    "Lignes": int(cnt),
                    "Conséquence": _CASCADE_DESCRIPTIONS.get(
                        tbl, "Lignes dépendantes supprimées automatiquement."
                    ),
                }
            )
    for tbl, cnt in plan.set_null_counts.items():
        if int(cnt) > 0:
            rows.append(
                {
                    "Table": _TABLE_DISPLAY_NAMES.get(tbl, tbl),
                    "Action": "Requalification en Faux Positif",
                    "Lignes": int(cnt),
                    "Conséquence": "Ces Vrais Positifs deviennent des Faux Positifs (référence occurrence retirée).",
                }
            )
    return rows


def _render_impact_warnings(active_table: str, plan: DeleteImpactPlan) -> None:
    """Affiche les alertes concises sur les conséquences métier de la suppression."""
    if active_table == "modele":
        nb_exec = int(plan.cascade_counts.get("execution", 0))
        nb_det = int(plan.cascade_counts.get("detection", 0))
        nb_prv = int(plan.cascade_counts.get("preuve", 0))
        if nb_exec > 0 or nb_det > 0 or nb_prv > 0:
            st.warning(
                f"Supprimer ce modèle entraînera également la suppression définitive de "
                f"{nb_exec} exécution(s), {nb_det} détection(s) et {nb_prv} preuve(s) associée(s)."
            )
        return

    if active_table == "occurrence_attendue":
        nb_det_fp = int(plan.set_null_counts.get("detection", 0))
        nb_exec_term = int(plan.extra_info.get("impacted_completed_executions", 0))
        if nb_det_fp > 0:
            st.error(
                f"{nb_det_fp} détection(s) actuellement classée(s) en Vrai Positif (VP) seront "
                f"requalifiées en Faux Positifs (FP), dégradant le score F1 de "
                f"{nb_exec_term} exécution(s) terminée(s)."
            )
        else:
            st.warning(
                "Supprimer cette occurrence modifie la vérité terrain du scénario et recalcule "
                "le Rappel et le score F1 des exécutions correspondantes."
            )
        return

    if active_table == "execution":
        nb_det = int(plan.cascade_counts.get("detection", 0))
        nb_prv = int(plan.cascade_counts.get("preuve", 0))
        st.warning(
            f"{nb_det} détection(s) et {nb_prv} preuve(s) associée(s) seront supprimées. "
            "Les KPI globaux, classements et coûts cumulés seront mis à jour."
        )
        return

    if active_table == "detection":
        nb_prv = int(plan.cascade_counts.get("preuve", 0))
        st.warning(
            f"{nb_prv} preuve(s) associée(s) seront supprimées et les scores VP, FP et F1 "
            "de l'exécution parente seront recalculés."
        )
        return

    if active_table == "preuve":
        st.warning(
            "Retire la trace technique associée et peut modifier le taux de confirmation "
            "de la détection parente."
        )
        return

    if active_table == "benchmark":
        nb_links = int(plan.cascade_counts.get("benchmark_scenario", 0))
        if nb_links > 0:
            st.warning(
                f"{nb_links} liaison(s) avec des scénarios seront supprimées. "
                "Les scénarios et leurs exécutions restent conservés."
            )
        return

    if active_table == "scenario":
        nb_links = int(plan.cascade_counts.get("benchmark_scenario", 0))
        nb_occ = int(plan.cascade_counts.get("occurrence_attendue", 0))
        nb_exec = int(plan.cascade_counts.get("execution", 0))
        nb_det = int(plan.cascade_counts.get("detection", 0))
        nb_prv = int(plan.cascade_counts.get("preuve", 0))
        if nb_links > 0 or nb_occ > 0 or nb_exec > 0 or nb_det > 0 or nb_prv > 0:
            st.warning(
                f"Supprimer ce scénario entraînera également la suppression définitive de "
                f"{nb_links} liaison(s) benchmark, {nb_occ} occurrence(s) attendue(s), "
                f"{nb_exec} exécution(s), {nb_det} détection(s) et {nb_prv} preuve(s) associée(s)."
            )
        return

    if active_table == "vulnerabilite":
        nb_occ = int(plan.cascade_counts.get("occurrence_attendue", 0))
        nb_det_fp = int(plan.set_null_counts.get("detection", 0))
        nb_exec_term = int(plan.extra_info.get("impacted_completed_executions", 0))
        if nb_det_fp > 0:
            st.error(
                f"Supprimer cette vulnérabilité supprimera {nb_occ} occurrence(s) attendue(s) et "
                f"requalifiera {nb_det_fp} détection(s) de Vrai Positif en Faux Positif, "
                f"dégradant le score F1 de {nb_exec_term} exécution(s) terminée(s)."
            )
        elif nb_occ > 0:
            st.warning(
                f"Supprimer cette vulnérabilité supprimera également {nb_occ} occurrence(s) attendue(s) associée(s)."
            )
        return

    if active_table == "benchmark_scenario":
        st.info(
            "Seule l'association est supprimée : le benchmark et le scénario restent conservés."
        )


@st.fragment
def render_tab_delete() -> None:
    """Affiche l'onglet Suppression de données avec sélection libre et confirmation sécurisée."""
    render_section_title("Suppression de données", icon="trash")

    if st.session_state.get("delete_flash_success"):
        st.success(st.session_state.pop("delete_flash_success"))
    if st.session_state.get("delete_flash_warning"):
        st.warning(st.session_state.pop("delete_flash_warning"))

    if "delete_active_table" not in st.session_state:
        st.session_state["delete_active_table"] = "modele"
    active_table: str = st.session_state["delete_active_table"]

    # Sélection de la table en 3 groupes alignés avec Ajout de données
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
                            key=f"btn_del_select_table_{t_name}",
                            width="stretch",
                        ):
                            st.session_state["delete_active_table"] = t_name
                            try:
                                st.rerun(scope="fragment")
                            except Exception:
                                st.rerun()

    target_pk = _select_target_pk(active_table)
    if target_pk is None:
        return

    try:
        plan = inspect_delete_impact(active_table, target_pk)
    except ConcurrencyConflictError as exc:
        clear_data_caches((active_table,))
        st.warning(str(exc))
        return
    except (UnitImportError, psycopg.Error) as exc:
        st.error(
            translate_db_error(exc) if isinstance(exc, psycopg.Error) else str(exc)
        )
        return

    render_section_title("Aperçu de l'impact", icon="shield")
    with st.container(border=True):
        st.markdown(f"**Élément sélectionné :** `{plan.target_label}`")

        if plan.is_blocked:
            for reason in plan.blocking_reasons:
                st.error(reason)
            guidance = _BLOCKING_GUIDANCE.get(active_table)
            if guidance:
                st.info(guidance)
            st.button(
                ":material/delete_forever: Supprimer définitivement",
                disabled=True,
                key=f"del_blocked_btn_{active_table}_{_format_pk_key(target_pk)}",
            )
            return

        _render_impact_metrics(active_table, plan)

        if plan.total_dependent_rows > 0:
            impact_rows = _build_impact_rows(active_table, plan)
            st.dataframe(pd.DataFrame(impact_rows), width="stretch", hide_index=True)

        _render_impact_warnings(active_table, plan)

        pk_key = _format_pk_key(target_pk)
        if plan.total_dependent_rows > 0:
            chk_label = (
                "Je confirme vouloir supprimer définitivement cet élément et ses "
                f"{plan.total_dependent_rows} dépendance(s) associée(s)."
            )
        else:
            chk_label = (
                "Je confirme vouloir supprimer définitivement cet élément."
            )

        confirmed_chk = st.checkbox(
            chk_label,
            key=f"del_chk_{active_table}_{pk_key}",
        )

        clicked_del = st.button(
            ":material/delete_forever: Supprimer définitivement",
            type="primary",
            disabled=not confirmed_chk,
            key="del_exec_btn",
        )

        if clicked_del:
            try:
                stats = execute_delete_with_guard(
                    active_table,
                    target_pk,
                    plan.impact_signature,
                )
            except ConcurrencyConflictError as exc:
                clear_data_caches(plan.affected_tables)
                st.session_state["delete_flash_warning"] = str(exc)
                try:
                    st.rerun(scope="fragment")
                except Exception:
                    st.rerun()
                return
            except psycopg.Error as exc:
                st.error(f"Suppression annulée : {translate_db_error(exc)}")
                return
            except UnitImportError as exc:
                st.error(f"Suppression annulée : {exc}")
                return

            st.session_state["delete_flash_success"] = (
                f"Suppression confirmée : {plan.target_label} "
                f"(cascades : {stats.get('cascaded_total', 0)}, "
                f"détections passées en FP : {stats.get('set_null_total', 0)})."
            )
            st.rerun()
