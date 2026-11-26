"""Module UI d'import CSV unitaire : Pré-analyse, Diff 3 paniers (st.data_editor) & Modale @st.dialog parents manquants (Étape 5).

Couvre les exigences d'audit :
- ST-5 : Invalidation d'état par empreinte SHA-256 du contenu binaire (compute_bytes_sha256) et persistance en RAM.
- ST-2 & ARCH-2 : Création des parents manquants via modale @st.dialog réutilisant render_entity_form, avec clés basées sur un hash MD5 de (parent_table, parent_key) (jamais enumerate()).
- SEC-2 : Affichage du Diff Panier 3 via st.data_editor natif (zéro unsafe_allow_html=True sur données CSV).
- MET-1 : Bandeau st.warning explicite en cas de changement d'éditeur sur la table modele.
- SQL-2 : Alerte et choix obligatoire Mode A (Remplacer) vs Mode B (Ajouter uniquement les nouvelles) sur detection et preuve lorsque le parent possède déjà N > 0 lignes en base.
- CONC-1 : Interception de ConcurrencyConflictError avec recalcul automatique du diff.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import hashlib
from typing import Any, Literal

import pandas as pd
import psycopg
import streamlit as st

from src.crud import (
    execute_detection_batch_import,
    execute_multi_detection_batch_import,
    execute_multi_preuve_batch_import,
    execute_preuve_batch_import,
    execute_unit_batch_plan,
    fetch_detections_for_execution,
    fetch_dropdown_executions,
    fetch_existing_detections_for_execution,
    fetch_existing_preuves_for_detection,
    fetch_global_detection_import_context,
    fetch_global_preuve_import_context,
    fetch_occurrences_for_scenario,
    fetch_snapshots_for_table,
)
from src.importer import translate_db_error
from src.ui.theme import render_kpi_card
from src.unit_import import (
    TABLE_SPECS,
    ConcurrencyConflictError,
    MissingParent,
    PreAnalysisPlan,
    UnitImportError,
    UnitRowPlan,
    build_csv_template,
    compute_bytes_sha256,
    parse_unit_csv_bytes,
    preanalyze_detection_csv,
    preanalyze_multi_detection_csv,
    preanalyze_multi_preuve_csv,
    preanalyze_preuve_csv,
    preanalyze_unit_rows,
)
from src.views.import_forms import render_entity_form

_TABLE_TITLES: dict[str, str] = {
    "modele": "Modèle LLM",
    "benchmark": "Benchmark",
    "scenario": "Scénario IoT",
    "vulnerabilite": "Vulnérabilité",
    "benchmark_scenario": "Benchmark ↔ Scénario",
    "occurrence_attendue": "Occurrence attendue",
    "execution": "Exécution",
    "detection": "Détection",
    "preuve": "Preuve technique",
}


def _format_val(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, Decimal):
        return f"{val:.4f}"
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


def _format_natural_key(key_tuple: tuple[Any, ...]) -> str:
    return " · ".join(_format_val(v) for v in key_tuple)


def _missing_parent_md5(parent_table: str, parent_key: tuple[Any, ...]) -> str:
    """Construit un hash MD5 déterministe de la clé naturelle du parent manquant (ST-2)."""
    raw = f"{parent_table}:{parent_key!r}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:10]


@st.dialog("Créer l'élément parent manquant", width="large")
def _open_missing_parent_dialog(
    parent_table: str,
    prefill_values: dict[str, Any],
    md5_key: str,
) -> None:
    """Modale isolée @st.dialog permettant de créer un parent manquant sans perdre le CSV en mémoire."""
    title = _TABLE_TITLES.get(parent_table, parent_table)
    st.caption(
        f"Enregistrez cet élément **{title}**. "
        "L'analyse de votre fichier CSV se mettra à jour automatiquement."
    )

    def _on_parent_saved() -> None:
        st.rerun()

    render_entity_form(
        parent_table,
        prefill=prefill_values,
        key_prefix=f"dlg_mp_{md5_key}",
        on_saved=_on_parent_saved,
    )


def _render_blocking_errors(plan: PreAnalysisPlan) -> None:
    """Bloc 1 : Affiche les erreurs bloquantes ligne par ligne dans un st.dataframe clair."""
    st.error(
        f"Validation bloquée : {len(plan.row_errors)} erreur(s) détectée(s) dans le fichier CSV. "
        "Corrigez le fichier avant d'importer."
    )
    err_rows = [{"Erreur détectée": err} for err in plan.row_errors]
    st.dataframe(pd.DataFrame(err_rows), width="stretch", hide_index=True)


def _render_missing_parents_block(plan: PreAnalysisPlan) -> None:
    """Bloc 2 : Liste les parents manquants dédupliqués avec bouton d'ouverture de la modale."""
    st.warning(
        f"{len(plan.missing_parents)} élément(s) parent(s) manquant(s) en base. "
        "Créez-les directement via les boutons ci-dessous : votre fichier CSV reste conservé en mémoire."
    )
    for mp in plan.missing_parents:
        md5_k = _missing_parent_md5(mp.parent_table, mp.parent_key)
        p_title = _TABLE_TITLES.get(mp.parent_table, mp.parent_table)
        key_label = _format_natural_key(mp.parent_key)
        lines_str = ", ".join(str(n) for n in mp.row_numbers[:12])
        if len(mp.row_numbers) > 12:
            lines_str += f" (+{len(mp.row_numbers) - 12})"

        with st.container(border=True):
            c_info, c_btn = st.columns([2.6, 1.2])
            with c_info:
                st.markdown(f"**{p_title}** : `{key_label}`")
                st.caption(f"Requis aux lignes CSV : {lines_str}")
            with c_btn:
                if st.button(
                    f":material/add_circle: Créer « {key_label} »",
                    type="primary",
                    key=f"btn_create_mp_{md5_k}",
                    width="stretch",
                ):
                    _open_missing_parent_dialog(
                        mp.parent_table,
                        dict(mp.prefill_values),
                        md5_k,
                    )


def _clear_active_csv_after_commit(table_name: str) -> None:
    """Vide le fichier CSV en mémoire, invalide son plan pré-analysé et réinitialise le st.file_uploader."""
    st.session_state.pop(f"unit_csv_bytes_{table_name}", None)
    st.session_state.pop(f"unit_csv_hash_{table_name}", None)
    st.session_state.pop(f"unit_csv_name_{table_name}", None)
    st.session_state.pop(f"unit_csv_plan_cache_{table_name}", None)
    ver_key = f"unit_csv_uploader_ver_{table_name}"
    st.session_state[ver_key] = int(st.session_state.get(ver_key, 0)) + 1


def _render_unique_table_diff_and_commit(
    table_name: str,
    plan: PreAnalysisPlan,
    file_hash: str,
    flash_key: str,
    active_name: str,
) -> None:
    """Bloc 3 & 4 : Affiche la comparaison avant import et le bouton de confirmation."""
    title = _TABLE_TITLES.get(table_name, table_name)
    c1, c2, c3 = st.columns(3)
    with c1:
        render_kpi_card(
            "Nouvelles lignes",
            str(len(plan.to_insert)),
            subtitle="Prêtes à être ajoutées",
            badge="AJOUT",
            badge_tone="mint",
        )
    with c2:
        render_kpi_card(
            "Déjà existantes",
            str(len(plan.identical_skipped)),
            subtitle="Identiques en base (ignorées)",
            badge="IGNORÉ",
            badge_tone="neutral",
        )
    with c3:
        render_kpi_card(
            "Lignes modifiées",
            str(len(plan.modified_to_confirm)),
            subtitle="À cocher pour mise à jour",
            badge="MODIF",
            badge_tone="orange" if plan.modified_to_confirm else "neutral",
        )

    # Aperçu des nouvelles lignes
    if plan.to_insert:
        with st.expander(
            f":material/add_circle: Consulter les {len(plan.to_insert)} nouvelle(s) ligne(s) à ajouter",
            expanded=False,
        ):
            ins_rows = [
                {"Ligne CSV": rp.row_number, **{k: _format_val(v) for k, v in rp.resolved_values.items()}}
                for rp in plan.to_insert
            ]
            st.dataframe(pd.DataFrame(ins_rows), width="stretch", hide_index=True)

    # Aperçu des lignes ignorées car identiques
    if plan.identical_skipped:
        with st.expander(
            f":material/check_circle: Consulter les {len(plan.identical_skipped)} ligne(s) ignorée(s) car déjà présentes à l'identique",
            expanded=False,
        ):
            skip_rows = [
                {
                    "Ligne CSV": rp.row_number,
                    "Élément": _format_natural_key(rp.natural_key),
                    "Statut": "Identique en base (ignorée)",
                }
                for rp in plan.identical_skipped
            ]
            st.dataframe(pd.DataFrame(skip_rows), width="stretch", hide_index=True)

    # Sélection interactive des lignes modifiées
    selected_update_keys: set[tuple[Any, ...]] = set()
    if plan.modified_to_confirm:
        st.markdown("#### :material/published_with_changes: Lignes modifiées à confirmer")

        # Alerte si l'éditeur d'un modèle change
        all_warnings = {w for rp in plan.modified_to_confirm for w in rp.warnings}
        for w in sorted(all_warnings):
            st.warning(w)

        sel_state_key = f"csv_upd_sel_{table_name}_{file_hash}"
        ver_key = f"csv_upd_ver_{table_name}_{file_hash}"
        if sel_state_key not in st.session_state:
            st.session_state[sel_state_key] = True
        if ver_key not in st.session_state:
            st.session_state[ver_key] = 0

        def _on_check_all() -> None:
            st.session_state[sel_state_key] = True
            st.session_state[ver_key] = int(st.session_state.get(ver_key, 0)) + 1

        def _on_uncheck_all() -> None:
            st.session_state[sel_state_key] = False
            st.session_state[ver_key] = int(st.session_state.get(ver_key, 0)) + 1

        b_all, b_none, _ = st.columns([1.2, 1.2, 2.6])
        with b_all:
            st.button(
                ":material/select_all: Tout cocher pour mise à jour",
                key=f"btn_check_all_{table_name}_{file_hash}",
                width="stretch",
                on_click=_on_check_all,
            )
        with b_none:
            st.button(
                ":material/deselect: Tout ignorer",
                key=f"btn_uncheck_all_{table_name}_{file_hash}",
                width="stretch",
                on_click=_on_uncheck_all,
            )

        default_checked = bool(st.session_state[sel_state_key])
        editor_rows: list[dict[str, Any]] = []
        for rp in plan.modified_to_confirm:
            diff_summary = " | ".join(
                f"{d.column}: {_format_val(d.old_value)} -> {_format_val(d.new_value)}"
                for d in rp.diffs
            )
            editor_rows.append(
                {
                    "Mettre à jour": default_checked,
                    "Ligne CSV": rp.row_number,
                    "Élément": _format_natural_key(rp.natural_key),
                    "Champ(s) modifié(s) (Base -> CSV)": diff_summary,
                }
            )

        edited_df = st.data_editor(
            pd.DataFrame(editor_rows),
            width="stretch",
            hide_index=True,
            disabled=["Ligne CSV", "Élément", "Champ(s) modifié(s) (Base -> CSV)"],
            column_config={
                "Mettre à jour": st.column_config.CheckboxColumn(
                    "Mettre à jour",
                    default=True,
                )
            },
            key=f"data_editor_diff_{table_name}_{file_hash}_{st.session_state[ver_key]}",
        )

        for idx, is_checked in enumerate(edited_df["Mettre à jour"].tolist()):
            if bool(is_checked):
                selected_update_keys.add(plan.modified_to_confirm[idx].natural_key)

    total_actions = len(plan.to_insert) + len(selected_update_keys)
    if total_actions == 0:
        st.info("Aucun ajout ni aucune mise à jour sélectionnée.")
        return

    if st.button(
        f":material/cloud_upload: Confirmer l'import ({len(plan.to_insert)} ajout(s) · {len(selected_update_keys)} mise(s) à jour)",
        type="primary",
        key=f"btn_commit_unit_csv_{table_name}_{file_hash}",
    ):
        try:
            stats = execute_unit_batch_plan(plan, selected_update_keys)
            _clear_active_csv_after_commit(table_name)
            st.session_state[flash_key] = (
                f"Import de '{active_name}' réussi ({title}) : "
                f"{stats['inserted']} ajoutée(s), {stats['updated']} mise(s) à jour, {stats['skipped']} ignorée(s)."
            )
            st.rerun()
        except ConcurrencyConflictError:
            st.session_state.pop(f"unit_csv_plan_cache_{table_name}", None)
            st.warning(
                "Les données en base ont changé entre-temps. L'aperçu des modifications a été recalculé."
            )
            st.rerun()
        except UnitImportError as exc:
            st.error(f"Validation refusée : {exc}")
        except psycopg.Error as exc:
            st.error("Import annulé : " + translate_db_error(exc))


def _render_child_table_diff_and_commit(
    table_name: Literal["detection", "preuve"],
    parent_id: int | None,
    parent_label: str,
    plan: PreAnalysisPlan,
    file_hash: str,
    flash_key: str,
    active_name: str,
) -> None:
    """Bloc 3 bis & 4 : Gestion du remplacement ou de l'ajout sur detection et preuve."""
    title = _TABLE_TITLES.get(table_name, table_name)
    mode: Literal["replace", "append_new"] = "append_new"
    scope_id = parent_id if parent_id is not None else "all"

    if plan.existing_count > 0:
        st.warning(
            f"Le périmètre ciblé ({parent_label}) contient déjà **{plan.existing_count}** enregistrement(s) ({title}). "
            "Un double import sans remplacement risquerait de fausser le nombre de Faux Positifs et le score F1."
        )
        mode_choice = st.radio(
            "Mode d'import souhaité *",
            options=["replace", "append_new"],
            format_func=lambda m: (
                f"Remplacer les {plan.existing_count} lignes existantes du périmètre ciblé (recommandé)"
                if m == "replace"
                else "Ajouter uniquement les nouvelles lignes (ignorer les doublons exacts)"
            ),
            index=0,
            key=f"radio_child_mode_{table_name}_{scope_id}_{file_hash}",
        )
        mode = "replace" if mode_choice == "replace" else "append_new"

    c1, c2 = st.columns(2)
    if mode == "replace":
        nb_to_write = len(plan.all_valid_rows)
        nb_skipped = 0
    else:
        nb_to_write = len(plan.to_insert)
        nb_skipped = len(plan.identical_skipped)

    with c1:
        render_kpi_card(
            "Lignes à importer",
            str(nb_to_write),
            subtitle=(
                f"Après remplacement des {plan.existing_count} lignes existantes"
                if mode == "replace" and plan.existing_count > 0
                else f"Périmètre : {parent_label}"
            ),
            badge="REMPLACER" if mode == "replace" and plan.existing_count > 0 else "AJOUT",
            badge_tone="orange" if mode == "replace" and plan.existing_count > 0 else "mint",
        )
    with c2:
        render_kpi_card(
            "Doublons exacts ignorés",
            str(nb_skipped),
            subtitle="Déjà présents à l'identique en base",
            badge="IGNORÉ",
            badge_tone="neutral",
        )

    if mode == "append_new" and plan.identical_skipped:
        with st.expander(
            f":material/check_circle: Consulter les {len(plan.identical_skipped)} ligne(s) ignorée(s)",
            expanded=False,
        ):
            skip_rows = [
                {
                    "Ligne CSV": rp.row_number,
                    "Élément": _format_natural_key(rp.natural_key),
                }
                for rp in plan.identical_skipped
            ]
            st.dataframe(pd.DataFrame(skip_rows), width="stretch", hide_index=True)

    if nb_to_write == 0 and mode == "append_new":
        st.info("Toutes les lignes du fichier CSV existent déjà à l'identique en base.")
        return

    if st.button(
        ":material/cloud_upload: Confirmer l'import",
        type="primary",
        key=f"btn_commit_child_csv_{table_name}_{scope_id}_{file_hash}",
    ):
        try:
            if table_name == "detection":
                if parent_id is None:
                    stats = execute_multi_detection_batch_import(plan, mode=mode)
                else:
                    stats = execute_detection_batch_import(parent_id, plan, mode=mode)
            else:
                if parent_id is None:
                    stats = execute_multi_preuve_batch_import(plan, mode=mode)
                else:
                    stats = execute_preuve_batch_import(parent_id, plan, mode=mode)

            _clear_active_csv_after_commit(table_name)
            st.session_state[flash_key] = (
                f"Import de '{active_name}' réussi ({title}, {parent_label}) : "
                f"{stats['inserted']} ajoutée(s), {stats['deleted']} remplacée(s), {stats['skipped']} ignorée(s)."
            )
            st.rerun()
        except ConcurrencyConflictError:
            st.session_state.pop(f"unit_csv_plan_cache_{table_name}", None)
            st.warning(
                "Les données en base ont changé entre-temps. L'aperçu des modifications a été recalculé."
            )
            st.rerun()
        except UnitImportError as exc:
            st.error(f"Validation refusée : {exc}")
        except psycopg.Error as exc:
            st.error("Import annulé : " + translate_db_error(exc))


def render_unit_csv_panel(table_name: str) -> None:
    """Affiche le panneau complet d'import CSV unitaire pour l'une des 9 tables."""
    title = _TABLE_TITLES.get(table_name, table_name)
    flash_key = f"unit_csv_flash_{table_name}"

    with st.container(border=True):
        st.markdown(f"#### :material/upload_file: Import CSV : {title}")

        if flash_key in st.session_state:
            st.success(st.session_state.pop(flash_key))

        # Sélecteur de périmètre pour detection et preuve :
        # Par défaut = "Toutes les exécutions / détections du CSV", ou Focus sur une exécution / détection précise
        selected_exec_info: dict[str, Any] | None = None
        selected_det_info: dict[str, Any] | None = None

        if table_name in ("detection", "preuve"):
            executions = fetch_dropdown_executions()
            if not executions:
                st.warning("Aucune exécution en base. Importez d'abord la table '7. Exécution'.")
                return
            exec_by_id = {e["id_execution"]: e for e in executions}

            if table_name == "detection":
                exec_choices: list[int | None] = [None, *list(exec_by_id.keys())]
                sel_exec_id = st.selectbox(
                    "Périmètre d'import des détections",
                    options=exec_choices,
                    index=0,
                    format_func=lambda eid: (
                        "Toutes les exécutions présentes dans le CSV (import global)"
                        if eid is None
                        else f"Exécution ciblée : {exec_by_id[eid]['label']}"
                    ),
                    key="csv_unit_det_exec_scope",
                )
                if sel_exec_id is not None:
                    selected_exec_info = exec_by_id[int(sel_exec_id)]
            else:
                exec_choices_prv: list[int | None] = [None, *list(exec_by_id.keys())]
                sel_exec_id = st.selectbox(
                    "Périmètre d'exécution",
                    options=exec_choices_prv,
                    index=0,
                    format_func=lambda eid: (
                        "Toutes les détections présentes dans le CSV (import global)"
                        if eid is None
                        else f"Exécution ciblée : {exec_by_id[eid]['label']}"
                    ),
                    key="csv_unit_prv_exec_scope",
                )
                if sel_exec_id is not None:
                    selected_exec_info = exec_by_id[int(sel_exec_id)]
                    detections = fetch_detections_for_execution(int(sel_exec_id))
                    if not detections:
                        st.info("Cette exécution ne possède aucune détection.")
                        return
                    det_by_id = {d["id_detection"]: d for d in detections}
                    sel_det_id = st.selectbox(
                        "Détection ciblée *",
                        options=list(det_by_id.keys()),
                        format_func=lambda did: det_by_id[did]["label"],
                        key=f"csv_unit_prv_det_id_{sel_exec_id}",
                    )
                    selected_det_info = det_by_id[int(sel_det_id)]

        is_global_child_scope = (
            (table_name == "detection" and selected_exec_info is None)
            or (table_name == "preuve" and selected_det_info is None)
        )
        tpl_suffix = "_global" if is_global_child_scope else ""
        st.download_button(
            ":material/download: Télécharger le modèle CSV"
            + (" (import global)" if is_global_child_scope else ""),
            data=build_csv_template(table_name, global_scope=is_global_child_scope),
            file_name=f"modele_{table_name}{tpl_suffix}.csv",
            mime="text/csv",
            key=f"dl_tpl_unit_{table_name}{tpl_suffix}",
        )

        uploader_ver = int(st.session_state.get(f"unit_csv_uploader_ver_{table_name}", 0))
        uploaded = st.file_uploader(
            f"Déposez un fichier CSV ({title})",
            type=["csv"],
            accept_multiple_files=False,
            key=f"unit_csv_uploader_{table_name}_v{uploader_ver}",
        )

        bytes_state_key = f"unit_csv_bytes_{table_name}"
        hash_state_key = f"unit_csv_hash_{table_name}"
        name_state_key = f"unit_csv_name_{table_name}"

        if uploaded is not None:
            raw_bytes = uploaded.getvalue()
            new_hash = compute_bytes_sha256(raw_bytes)
            if st.session_state.get(hash_state_key) != new_hash:
                st.session_state[hash_state_key] = new_hash
                st.session_state[bytes_state_key] = raw_bytes
                st.session_state[name_state_key] = uploaded.name
        elif bytes_state_key not in st.session_state:
            return

        active_bytes: bytes | None = st.session_state.get(bytes_state_key)
        active_hash: str = st.session_state.get(hash_state_key, "")
        active_name: str = st.session_state.get(name_state_key, "fichier.csv")

        if not active_bytes:
            return

        if uploaded is None:
            c_mem, c_clr = st.columns([3, 1])
            with c_mem:
                st.caption(f":material/memory: Fichier actif conservé en mémoire : **{active_name}**")
            with c_clr:
                st.button(
                    ":material/delete: Retirer le fichier",
                    key=f"btn_clear_mem_csv_{table_name}",
                    width="stretch",
                    on_click=_clear_active_csv_after_commit,
                    args=(table_name,),
                )

        # Cache en session du PreAnalysisPlan indexé par (SHA-256 CSV, scope, _db_write_gen) (Opt. 5, ST-5, ST-2)
        db_write_gen = int(st.session_state.get("_db_write_gen", 0))
        scope_sig = (
            int(selected_exec_info["id_execution"]) if selected_exec_info else None,
            int(selected_det_info["id_detection"]) if selected_det_info else None,
        )
        plan_cache_key = f"unit_csv_plan_cache_{table_name}"
        cache_sig = (active_hash, scope_sig, db_write_gen)
        cached_entry = st.session_state.get(plan_cache_key)

        plan: PreAnalysisPlan | None = None
        if cached_entry and cached_entry.get("sig") == cache_sig:
            if cached_entry.get("parse_error"):
                st.error(f"Fichier CSV invalide : {cached_entry['parse_error']}")
                return
            plan = cached_entry.get("plan")

        if plan is None:
            # Parsing structurel du CSV en mémoire
            try:
                raw_rows = parse_unit_csv_bytes(table_name, active_bytes)
            except UnitImportError as exc:
                st.session_state[plan_cache_key] = {
                    "sig": cache_sig,
                    "parse_error": str(exc),
                }
                st.error(f"Fichier CSV invalide : {exc}")
                return

            # Pré-analyse contre PostgreSQL
            if table_name in TABLE_SPECS:
                snapshots = fetch_snapshots_for_table(table_name)
                plan = preanalyze_unit_rows(TABLE_SPECS[table_name], raw_rows, snapshots)
            elif table_name == "detection":
                if selected_exec_info is not None:
                    exec_id = int(selected_exec_info["id_execution"])
                    scen_id = int(selected_exec_info["id_scenario"])
                    scen_occs = fetch_occurrences_for_scenario(scen_id)
                    existing_dets = fetch_existing_detections_for_execution(exec_id)
                    plan = preanalyze_detection_csv(
                        raw_rows,
                        execution_info=selected_exec_info,
                        scenario_occurrences=scen_occs,
                        existing_detections=existing_dets,
                    )
                else:
                    execs_by_sig, occs_by_scen, ex_dets_by_exec = fetch_global_detection_import_context()
                    plan = preanalyze_multi_detection_csv(
                        raw_rows,
                        executions_by_sig=execs_by_sig,
                        occurrences_by_scenario=occs_by_scen,
                        existing_detections_by_exec=ex_dets_by_exec,
                    )
            elif table_name == "preuve":
                if selected_det_info is not None:
                    det_id = int(selected_det_info["id_detection"])
                    existing_prvs = fetch_existing_preuves_for_detection(det_id)
                    plan = preanalyze_preuve_csv(
                        raw_rows,
                        detection_id=det_id,
                        existing_preuves=existing_prvs,
                        detection_info=selected_det_info,
                    )
                else:
                    dets_by_sig, ex_prvs_by_det = fetch_global_preuve_import_context()
                    plan = preanalyze_multi_preuve_csv(
                        raw_rows,
                        detections_by_full_sig=dets_by_sig,
                        existing_preuves_by_det=ex_prvs_by_det,
                    )
            else:
                return

            st.session_state[plan_cache_key] = {
                "sig": cache_sig,
                "plan": plan,
            }

        # Rendu des résultats pré-analysés
        if table_name in TABLE_SPECS:
            if plan.row_errors:
                _render_blocking_errors(plan)
            if plan.missing_parents:
                _render_missing_parents_block(plan)
            if not plan.has_blocking_issues:
                _render_unique_table_diff_and_commit(
                    table_name, plan, active_hash, flash_key, active_name
                )

        elif table_name == "detection":
            if selected_exec_info is not None:
                exec_id = int(selected_exec_info["id_execution"])
                if plan.row_errors:
                    _render_blocking_errors(plan)
                else:
                    _render_child_table_diff_and_commit(
                        "detection",
                        exec_id,
                        f"Focus Exécution #{exec_id}",
                        plan,
                        active_hash,
                        flash_key,
                        active_name,
                    )
            else:
                if plan.row_errors:
                    _render_blocking_errors(plan)
                else:
                    _render_child_table_diff_and_commit(
                        "detection",
                        None,
                        "Toutes les exécutions du fichier CSV",
                        plan,
                        active_hash,
                        flash_key,
                        active_name,
                    )

        elif table_name == "preuve":
            if selected_det_info is not None:
                det_id = int(selected_det_info["id_detection"])
                if plan.row_errors:
                    _render_blocking_errors(plan)
                else:
                    _render_child_table_diff_and_commit(
                        "preuve",
                        det_id,
                        f"Focus Détection #{det_id}",
                        plan,
                        active_hash,
                        flash_key,
                        active_name,
                    )
            else:
                if plan.row_errors:
                    _render_blocking_errors(plan)
                else:
                    _render_child_table_diff_and_commit(
                        "preuve",
                        None,
                        "Toutes les détections du fichier CSV",
                        plan,
                        active_hash,
                        flash_key,
                        active_name,
                    )
