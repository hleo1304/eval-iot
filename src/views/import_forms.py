"""Formulaires manuels d'ajout et de mise à jour unitaire pour les 9 tables du schéma Eval-IoT.

Optimisé pour une réactivité instantanée :
- Les champs de saisie texte/numériques sont regroupés dans un `st.form` pour éviter tout rerun pendant la frappe.
- Seuls les sélecteurs parents à dépendance dynamique sont placés au-dessus du `st.form` (ST-1, SQL-1, SQL-3, MET-3).
- Les requêtes de listes déroulantes et d'autocomplétion sont mises en cache en mémoire (@st.cache_data) et invalidées après chaque écriture.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import hashlib
import re
from typing import Any, Callable, Mapping

import pandas as pd
import psycopg
import streamlit as st

from src.crud import (
    add_benchmark_scenario_links,
    fetch_benchmark_scenario_ids,
    fetch_detections_for_execution,
    fetch_distinct_emplacements,
    fetch_distinct_values,
    fetch_dropdown_benchmarks,
    fetch_dropdown_executions,
    fetch_dropdown_modeles,
    fetch_dropdown_scenarios,
    fetch_dropdown_vulnerabilites,
    fetch_occurrences_for_scenario,
    insert_single_entity,
    inspect_single_entity,
    sync_benchmark_scenarios,
    update_single_entity_optimistic,
)
from src.importer import translate_db_error
from src.unit_import import (
    ConcurrencyConflictError,
    UnitImportError,
    UnitRowPlan,
    blank_to_none,
    norm_timestamp,
    resolve_canonical_option,
)

_TABLE_LABELS: dict[str, str] = {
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

_CANONICAL_PROVIDERS: tuple[str, ...] = (
    "Anthropic",
    "Google",
    "OpenAI",
    "Alibaba",
    "Meta",
    "Mistral",
    "DeepSeek",
    "xAI",
    "Cohere",
)

_CANONICAL_VULN_CATEGORIES: tuple[str, ...] = (
    "Injection",
    "Authentification",
    "Cryptographie",
    "Configuration",
    "Mémoire",
    "Réseau",
    "Firmware",
    "Contrôle d'accès",
)

_CANONICAL_CYBER_TOOLS: tuple[str, ...] = (
    "semgrep",
    "nmap",
    "ghidra",
    "binwalk",
    "tshark",
    "mosquitto_sub",
    "gdb",
    "radare2",
    "nuclei",
)

FP_OCCURRENCE_LABEL = "NULL : Faux Positif"

# Pas des champs tarifaires ($/1M tokens) adaptés aux grilles tarifaires LLM réelles
TARIFF_STEP_INPUT: float = 0.10
TARIFF_STEP_OUTPUT: float = 0.25
TARIFF_STEP_CACHE: float = 0.025

# Paliers standards de fenêtres de contexte LLM (en tokens)
STANDARD_CONTEXT_WINDOWS: tuple[int, ...] = (
    4_096,
    8_192,
    16_384,
    32_768,
    65_536,
    131_072,
    200_000,
    256_000,
    1_000_000,
)
DEFAULT_CONTEXT_WINDOW: int = 131_072


def format_context_window_option(tokens: int) -> str:
    """Formate une taille de fenêtre de contexte avec séparateur de milliers français (ex. '131 072')."""
    return f"{int(tokens):,}".replace(",", " ")


def build_context_window_options(current_tokens: int | None = None) -> tuple[list[str], int]:
    """Construit la liste ordonnée des paliers de contexte (paliers standards + valeur courante si hors palier)."""
    target = int(current_tokens) if current_tokens is not None and int(current_tokens) >= 1 else DEFAULT_CONTEXT_WINDOW
    values: list[int] = list(STANDARD_CONTEXT_WINDOWS)
    if target not in values:
        values.append(target)
        values.sort()
    options_str = [format_context_window_option(v) for v in values]
    return options_str, values.index(target)


def parse_context_window_tokens(
    raw_val: Any,
    *,
    field_name: str = "taille_contexte_tokens",
) -> int:
    """Parse et valide une taille de fenêtre de contexte (entier ou chaîne formatée comme '131 072')."""
    if isinstance(raw_val, bool):
        raise UnitImportError("Taille de contexte invalide : booléen non autorisé.")
    if raw_val is None:
        raise UnitImportError(f"Champ '{field_name}' obligatoire.")

    if isinstance(raw_val, int):
        parsed = raw_val
    else:
        cleaned = blank_to_none(raw_val)
        if cleaned is None:
            raise UnitImportError(f"Champ '{field_name}' obligatoire.")
        compact = re.sub(r"[\s\u00a0\u202f_]+", "", cleaned)
        compact = re.sub(r"tokens?$", "", compact, flags=re.IGNORECASE)
        if not re.fullmatch(r"[+-]?\d+", compact):
            raise UnitImportError(
                f"Taille de contexte invalide ({raw_val!r}) : saisissez un nombre entier positif de tokens (ex. 131 072)."
            )
        parsed = int(compact)

    if parsed < 1:
        raise UnitImportError(f"Champ '{field_name}' : la valeur {parsed} doit être >= 1.")
    if parsed > 100_000_000:
        raise UnitImportError(
            f"Champ '{field_name}' : la valeur {parsed} dépasse la limite autorisée (100 000 000)."
        )
    return parsed


def render_context_window_selectbox(
    label: str,
    *,
    default_tokens: int | None,
    key: str,
) -> Any:
    """Affiche un sélecteur de paliers standards de fenêtre de contexte avec saisie libre autorisée."""
    options_str, default_idx = build_context_window_options(default_tokens)
    return st.selectbox(
        label,
        options=options_str,
        index=default_idx,
        accept_new_options=True,
        placeholder="Choisir un palier ou saisir un nombre...",
        help=(
            "Sélectionnez un palier standard (4 096 à 1 000 000 tokens) "
            "ou saisissez directement une valeur personnalisée (nombre entier de tokens)."
        ),
        key=key,
    )


def _merge_distinct_options(
    db_values: list[str],
    defaults: tuple[str, ...] = (),
    prefill_val: str | None = None,
) -> list[str]:
    """Fusionne les valeurs distinctes en base avec des suggestions canoniques sans doublon de casse."""
    merged: list[str] = []
    seen_lower: set[str] = set()

    for candidate in (*db_values, *defaults, *([prefill_val] if prefill_val else [])):
        cleaned = blank_to_none(candidate)
        if cleaned is None:
            continue
        low = cleaned.lower()
        if low not in seen_lower:
            seen_lower.add(low)
            merged.append(cleaned)
    return merged


def _render_autocomplete_selectbox(
    label: str,
    *,
    options: list[str],
    prefill_val: str | None = None,
    key: str,
    placeholder: str = "Choisir ou saisir...",
) -> str | None:
    """Affiche un st.selectbox avec accept_new_options=True et normalise la casse (ST-3, MET-4)."""
    clean_prefill = resolve_canonical_option(prefill_val, options)
    full_options = _merge_distinct_options(options, prefill_val=clean_prefill)

    if clean_prefill and key not in st.session_state:
        st.session_state[key] = clean_prefill

    default_index: int | None = None
    if clean_prefill and clean_prefill in full_options:
        default_index = full_options.index(clean_prefill)

    raw_selected = st.selectbox(
        label,
        options=full_options,
        index=default_index,
        accept_new_options=True,
        placeholder=placeholder,
        key=key,
    )
    return resolve_canonical_option(blank_to_none(raw_selected), full_options)


def _format_diff_val(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, Decimal):
        return f"{val:.4f}"
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


def _parse_default_datetime(val: Any) -> datetime | None:
    """Convertit un pré-remplissage (datetime ou chaîne ISO) en datetime naïf sans microsecondes."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None, microsecond=0)
    try:
        return norm_timestamp(val, field_name="horodatage")
    except UnitImportError:
        return None


def _render_datetime_picker(
    label_date: str,
    label_time: str,
    *,
    default_dt: datetime | None,
    key_prefix: str,
    disabled: bool = False,
) -> datetime | None:
    """Affiche une paire (st.date_input, st.time_input) imposant un format date + heure valide."""
    c_d, c_t = st.columns([1.25, 1.0])
    with c_d:
        picked_date = st.date_input(
            label_date,
            value=None if disabled else (default_dt.date() if default_dt else None),
            format="YYYY-MM-DD",
            disabled=disabled,
            key=f"{key_prefix}_date",
        )
    with c_t:
        picked_time = st.time_input(
            label_time,
            value=None if disabled else (default_dt.time().replace(microsecond=0) if default_dt else None),
            step=60,
            disabled=disabled,
            key=f"{key_prefix}_time",
        )
    if disabled or picked_date is None or picked_time is None:
        return None
    return datetime.combine(picked_date, picked_time)


def _handle_inspect_and_submit(
    table_name: str,
    payload: dict[str, Any],
    *,
    key_prefix: str,
    extra_scenario_ids: list[int] | None = None,
    extra_benchmark_ids: list[int] | None = None,
    on_saved: Callable[[], None] | None = None,
) -> None:
    """Exécute inspect_single_entity et déclenche soit l'ajout immédiat, soit l'affichage des modifications."""
    pending_key = f"{key_prefix}_{table_name}_pending_plan"
    flash_key = f"{key_prefix}_{table_name}_flash_msg"
    table_label = _TABLE_LABELS.get(table_name, table_name)

    try:
        plan = inspect_single_entity(table_name, payload)
        if plan.action == "insert":
            new_pk = insert_single_entity(
                table_name,
                plan.resolved_values,
                extra_scenario_ids=extra_scenario_ids,
                extra_benchmark_ids=extra_benchmark_ids,
            )
            st.session_state.pop(pending_key, None)
            st.session_state[f"{key_prefix}_last_saved"] = {
                "table": table_name,
                "pk": new_pk,
                "values": dict(plan.resolved_values),
            }
            st.session_state[flash_key] = (
                "success",
                f"Enregistrement ajouté ({table_label} #{new_pk}).",
            )
            if on_saved is not None:
                on_saved()
            else:
                st.rerun()
        elif plan.action == "skip_identical":
            added_links = 0
            if table_name == "benchmark" and extra_scenario_ids and isinstance(plan.db_pk, int):
                added_links = add_benchmark_scenario_links(
                    [(plan.db_pk, int(sid)) for sid in extra_scenario_ids]
                )
            elif table_name == "scenario" and extra_benchmark_ids and isinstance(plan.db_pk, int):
                added_links = add_benchmark_scenario_links(
                    [(int(bid), plan.db_pk) for bid in extra_benchmark_ids]
                )

            st.session_state.pop(pending_key, None)
            st.session_state[f"{key_prefix}_last_saved"] = {
                "table": table_name,
                "pk": plan.db_pk,
                "values": dict(plan.resolved_values),
            }
            if added_links > 0:
                st.session_state[flash_key] = (
                    "success",
                    f"Enregistrement déjà présent ; {added_links} nouvelle(s) association(s) ajoutée(s).",
                )
                if on_saved is not None:
                    on_saved()
                else:
                    st.rerun()
            else:
                st.session_state[flash_key] = (
                    "info",
                    "Cet enregistrement existe déjà à l'identique en base.",
                )
        else:
            st.session_state[pending_key] = {
                "plan": plan,
                "extra_scenario_ids": list(extra_scenario_ids or []),
                "extra_benchmark_ids": list(extra_benchmark_ids or []),
            }
    except UnitImportError as exc:
        st.error(f"Validation refusée : {exc}")
    except psycopg.Error as exc:
        st.error("Erreur d'enregistrement : " + translate_db_error(exc))


def _render_pending_update_confirmation(
    table_name: str,
    *,
    key_prefix: str,
    on_saved: Callable[[], None] | None = None,
) -> None:
    """Affiche le panneau de confirmation de mise à jour si un enregistrement existant a été modifié."""
    pending_key = f"{key_prefix}_{table_name}_pending_plan"
    flash_key = f"{key_prefix}_{table_name}_flash_msg"
    table_label = _TABLE_LABELS.get(table_name, table_name)

    if flash_key in st.session_state:
        tone, msg = st.session_state.pop(flash_key)
        if tone == "success":
            st.success(msg)
        else:
            st.info(msg)

    pending_data = st.session_state.get(pending_key)
    if not pending_data:
        return

    plan: UnitRowPlan = pending_data["plan"]
    extra_scen_ids: list[int] = pending_data.get("extra_scenario_ids", [])
    extra_bench_ids: list[int] = pending_data.get("extra_benchmark_ids", [])

    with st.container(border=True):
        key_txt = " · ".join(_format_diff_val(v) for v in plan.natural_key)
        st.markdown(f"**Enregistrement existant détecté ({table_label})** : `{key_txt}`")
        for w in plan.warnings:
            st.warning(w)

        diff_rows = [
            {
                "Champ modifié": d.column,
                "Valeur en base": _format_diff_val(d.old_value),
                "Nouvelle valeur": _format_diff_val(d.new_value),
            }
            for d in plan.diffs
        ]
        st.dataframe(pd.DataFrame(diff_rows), width="stretch", hide_index=True)

        c_ok, c_cancel, _ = st.columns([1.4, 1, 2])
        with c_ok:
            confirm_clicked = st.button(
                ":material/published_with_changes: Confirmer la mise à jour",
                type="primary",
                key=f"{pending_key}_btn_confirm",
                width="stretch",
            )
        with c_cancel:
            cancel_clicked = st.button(
                ":material/cancel: Annuler",
                key=f"{pending_key}_btn_cancel",
                width="stretch",
            )

        if cancel_clicked:
            st.session_state.pop(pending_key, None)
            st.rerun()

        if confirm_clicked:
            try:
                assert isinstance(plan.db_pk, int)
                assert plan.db_snapshot_tuple is not None
                update_single_entity_optimistic(
                    table_name,
                    plan.db_pk,
                    plan.diffs,
                    plan.db_snapshot_tuple,
                )
                if table_name == "benchmark" and extra_scen_ids:
                    add_benchmark_scenario_links(
                        [(plan.db_pk, int(sid)) for sid in extra_scen_ids]
                    )
                elif table_name == "scenario" and extra_bench_ids:
                    add_benchmark_scenario_links(
                        [(int(bid), plan.db_pk) for bid in extra_bench_ids]
                    )

                st.session_state.pop(pending_key, None)
                st.session_state[f"{key_prefix}_last_saved"] = {
                    "table": table_name,
                    "pk": plan.db_pk,
                    "values": dict(plan.resolved_values),
                }
                st.session_state[flash_key] = (
                    "success",
                    f"Mise à jour confirmée ({table_label} #{plan.db_pk}).",
                )
                if on_saved is not None:
                    on_saved()
                else:
                    st.rerun()
            except ConcurrencyConflictError as exc:
                st.session_state.pop(pending_key, None)
                st.warning(
                    f"Conflit de modification détecté : {exc} Veuillez soumettre à nouveau."
                )
            except UnitImportError as exc:
                st.error(f"Validation refusée : {exc}")
            except psycopg.Error as exc:
                st.error("Erreur d'enregistrement : " + translate_db_error(exc))


# ---------------------------------------------------------------------------
# Formulaires par table (9 tables)
# ---------------------------------------------------------------------------
def _render_form_modele(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    existing_editors = fetch_distinct_values("modele", "editeur")

    nom_key = f"{key_prefix}_mod_nom"
    ed_key = f"{key_prefix}_mod_editeur"
    ver_key = f"{key_prefix}_mod_version"
    ctx_key = f"{key_prefix}_mod_ctx"
    mode_key = f"{key_prefix}_mod_mode_util"
    t_in_key = f"{key_prefix}_mod_t_in"
    t_out_key = f"{key_prefix}_mod_t_out"
    t_cache_key = f"{key_prefix}_mod_t_cache"

    def _on_mode_change() -> None:
        if st.session_state.get(mode_key) == "local":
            st.session_state[t_in_key] = 0.0
            st.session_state[t_out_key] = 0.0
            st.session_state[t_cache_key] = 0.0

    c_mode, _ = st.columns([1.2, 2.8])
    with c_mode:
        mode_utilisation = st.selectbox(
            "Mode d'utilisation *",
            options=["API", "local"],
            index=1 if prefill.get("mode_utilisation") == "local" else 0,
            key=mode_key,
            on_change=_on_mode_change,
        )

    pref_ctx_raw = prefill.get("taille_contexte_tokens")
    try:
        default_ctx_tokens = (
            parse_context_window_tokens(pref_ctx_raw) if pref_ctx_raw is not None else DEFAULT_CONTEXT_WINDOW
        )
    except UnitImportError:
        default_ctx_tokens = DEFAULT_CONTEXT_WINDOW

    with st.form(key=f"{key_prefix}_form_modele", border=False, enter_to_submit=False):
        c1, c2, c3, c4 = st.columns([1.8, 1.4, 1.1, 1.2])
        with c1:
            nom_modele = st.text_input(
                "Nom du modèle *",
                value=str(prefill.get("nom_modele") or ""),
                placeholder="Ex. GPT-4o",
                key=nom_key,
            )
        with c2:
            editeur = _render_autocomplete_selectbox(
                "Éditeur *",
                options=_merge_distinct_options(existing_editors, _CANONICAL_PROVIDERS),
                prefill_val=prefill.get("editeur"),
                key=ed_key,
                placeholder="Ex. OpenAI",
            )
        with c3:
            version = st.text_input(
                "Version *",
                value=str(prefill.get("version") or ""),
                placeholder="Ex. 2024-11-20",
                key=ver_key,
            )
        with c4:
            raw_taille_contexte = render_context_window_selectbox(
                "Taille de contexte (tokens) *",
                default_tokens=default_ctx_tokens,
                key=ctx_key,
            )

        t1, t2, t3 = st.columns(3)
        with t1:
            tarif_in = st.number_input(
                "Tarif Input ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                value=float(prefill.get("tarif_input_hors_cache_million") or 0.0),
                step=TARIFF_STEP_INPUT,
                format="%.4f",
                key=t_in_key,
            )
        with t2:
            tarif_out = st.number_input(
                "Tarif Output ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                value=float(prefill.get("tarif_output_million") or 0.0),
                step=TARIFF_STEP_OUTPUT,
                format="%.4f",
                key=t_out_key,
            )
        with t3:
            tarif_cache = st.number_input(
                "Tarif Cache ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                value=float(prefill.get("tarif_lecture_cache_million") or 0.0),
                step=TARIFF_STEP_CACHE,
                format="%.4f",
                key=t_cache_key,
            )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer le modèle",
            type="primary",
        )

    if submitted:
        try:
            taille_contexte = parse_context_window_tokens(raw_taille_contexte)
        except UnitImportError as exc:
            st.error(f"Validation refusée : {exc}")
        else:
            payload = {
                "nom_modele": blank_to_none(nom_modele),
                "editeur": blank_to_none(editeur),
                "version": blank_to_none(version),
                "taille_contexte_tokens": taille_contexte,
                "mode_utilisation": mode_utilisation,
                "tarif_input_hors_cache_million": Decimal(f"{tarif_in:.4f}"),
                "tarif_output_million": Decimal(f"{tarif_out:.4f}"),
                "tarif_lecture_cache_million": Decimal(f"{tarif_cache:.4f}"),
            }
            _handle_inspect_and_submit("modele", payload, key_prefix=key_prefix, on_saved=on_saved)

    _render_pending_update_confirmation("modele", key_prefix=key_prefix, on_saved=on_saved)


def _render_form_benchmark(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    scenarios = fetch_dropdown_scenarios()
    scen_map = {s["id_scenario"]: s["label"] for s in scenarios}

    with st.form(key=f"{key_prefix}_form_benchmark", border=False, enter_to_submit=False):
        c1, c2 = st.columns([2, 1])
        with c1:
            nom = st.text_input(
                "Nom du benchmark *",
                value=str(prefill.get("nom") or ""),
                placeholder="Ex. IoT-Sec-Core",
                key=f"{key_prefix}_bench_nom",
            )
        with c2:
            version = st.text_input(
                "Version",
                value=str(prefill.get("version") or ""),
                placeholder="Ex. 1.0",
                key=f"{key_prefix}_bench_ver",
            )

        extra_scens = st.multiselect(
            "Scénarios à associer (optionnel)",
            options=list(scen_map.keys()),
            format_func=lambda sid: scen_map[sid],
            key=f"{key_prefix}_bench_extra_scens",
            placeholder="Sélectionner un ou plusieurs scénarios...",
        )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer le benchmark",
            type="primary",
        )

    if submitted:
        payload = {
            "nom": blank_to_none(nom),
            "version": blank_to_none(version),
        }
        _handle_inspect_and_submit(
            "benchmark",
            payload,
            key_prefix=key_prefix,
            extra_scenario_ids=list(extra_scens),
            on_saved=on_saved,
        )

    _render_pending_update_confirmation("benchmark", key_prefix=key_prefix, on_saved=on_saved)


def _render_form_scenario(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    benchmarks = fetch_dropdown_benchmarks()
    bench_map = {b["id_benchmark"]: b["label"] for b in benchmarks}
    diff_options = ["facile", "moyenne", "difficile", "expert"]
    pref_diff = str(prefill.get("difficulte") or "moyenne")
    diff_idx = diff_options.index(pref_diff) if pref_diff in diff_options else 1

    with st.form(key=f"{key_prefix}_form_scenario", border=False, enter_to_submit=False):
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            nom = st.text_input(
                "Nom du scénario *",
                value=str(prefill.get("nom") or ""),
                placeholder="Ex. Passerelle MQTT Industrielle",
                key=f"{key_prefix}_scen_nom",
            )
        with c2:
            version = st.text_input(
                "Version *",
                value=str(prefill.get("version") or "1.0"),
                placeholder="Ex. 1.0",
                key=f"{key_prefix}_scen_ver",
            )
        with c3:
            difficulte = st.selectbox(
                "Difficulté *",
                options=diff_options,
                index=diff_idx,
                key=f"{key_prefix}_scen_diff",
            )

        description = st.text_area(
            "Description *",
            value=str(prefill.get("description") or ""),
            placeholder="Topologie IoT, services exposés et périmètre d'analyse...",
            height=80,
            key=f"{key_prefix}_scen_desc",
        )

        extra_benchs = st.multiselect(
            "Benchmarks à associer (optionnel)",
            options=list(bench_map.keys()),
            format_func=lambda bid: bench_map[bid],
            key=f"{key_prefix}_scen_extra_benchs",
            placeholder="Sélectionner un ou plusieurs benchmarks...",
        )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer le scénario",
            type="primary",
        )

    if submitted:
        payload = {
            "nom": blank_to_none(nom),
            "version": blank_to_none(version),
            "difficulte": difficulte,
            "description": blank_to_none(description),
        }
        _handle_inspect_and_submit(
            "scenario",
            payload,
            key_prefix=key_prefix,
            extra_benchmark_ids=list(extra_benchs),
            on_saved=on_saved,
        )

    _render_pending_update_confirmation("scenario", key_prefix=key_prefix, on_saved=on_saved)


def _render_form_vulnerabilite(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    existing_cats = fetch_distinct_values("vulnerabilite", "categorie")
    sev_options = ["faible", "moyenne", "haute", "critique"]
    pref_sev = str(prefill.get("severite") or "haute")
    sev_idx = sev_options.index(pref_sev) if pref_sev in sev_options else 2

    with st.form(key=f"{key_prefix}_form_vulnerabilite", border=False, enter_to_submit=False):
        c1, c2 = st.columns([2, 1])
        with c1:
            nom = st.text_input(
                "Nom de la vulnérabilité *",
                value=str(prefill.get("nom") or ""),
                placeholder="Ex. Injection de commande OS",
                key=f"{key_prefix}_vuln_nom",
            )
        with c2:
            severite = st.selectbox(
                "Sévérité *",
                options=sev_options,
                index=sev_idx,
                key=f"{key_prefix}_vuln_sev",
            )

        c3, c4 = st.columns([1.5, 1.5])
        with c3:
            categorie = _render_autocomplete_selectbox(
                "Catégorie *",
                options=_merge_distinct_options(existing_cats, _CANONICAL_VULN_CATEGORIES),
                prefill_val=prefill.get("categorie"),
                key=f"{key_prefix}_vuln_cat",
                placeholder="Ex. Injection",
            )
        with c4:
            reference_cve = st.text_input(
                "Référence CVE",
                value=str(prefill.get("reference_cve") or ""),
                placeholder="Ex. CVE-2024-12345",
                key=f"{key_prefix}_vuln_cve",
            )

        description = st.text_area(
            "Description *",
            value=str(prefill.get("description") or ""),
            placeholder="Mécanisme d'exploitation et impact...",
            height=80,
            key=f"{key_prefix}_vuln_desc",
        )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer la vulnérabilité",
            type="primary",
        )

    if submitted:
        payload = {
            "nom": blank_to_none(nom),
            "severite": severite,
            "categorie": blank_to_none(categorie),
            "reference_cve": blank_to_none(reference_cve),
            "description": blank_to_none(description),
        }
        _handle_inspect_and_submit(
            "vulnerabilite",
            payload,
            key_prefix=key_prefix,
            on_saved=on_saved,
        )

    _render_pending_update_confirmation("vulnerabilite", key_prefix=key_prefix, on_saved=on_saved)


def _render_form_benchmark_scenario(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    """Écran dédié de synchronisation complète Benchmark ↔ Scénario (ST-4)."""
    benchmarks = fetch_dropdown_benchmarks()
    scenarios = fetch_dropdown_scenarios()

    if not benchmarks:
        st.warning("Aucun benchmark en base. Créez d'abord un benchmark.")
        return
    if not scenarios:
        st.warning("Aucun scénario en base. Créez d'abord un scénario.")
        return

    bench_map = {b["id_benchmark"]: b["label"] for b in benchmarks}
    scen_map = {s["id_scenario"]: s["label"] for s in scenarios}

    flash_key = f"{key_prefix}_bs_sync_flash"
    if flash_key in st.session_state:
        st.success(st.session_state.pop(flash_key))

    selected_bench_id = st.selectbox(
        "Sélectionner le benchmark *",
        options=list(bench_map.keys()),
        format_func=lambda bid: bench_map[bid],
        key=f"{key_prefix}_bs_select_bench",
    )

    current_linked_ids = [
        sid for sid in fetch_benchmark_scenario_ids(int(selected_bench_id)) if sid in scen_map
    ]

    with st.form(key=f"{key_prefix}_form_bs_{selected_bench_id}", border=False, enter_to_submit=False):
        target_scen_ids = st.multiselect(
            "Scénarios associés au benchmark *",
            options=list(scen_map.keys()),
            default=current_linked_ids,
            format_func=lambda sid: scen_map[sid],
            key=f"{key_prefix}_bs_multiselect_{selected_bench_id}",
            placeholder="Sélectionner les scénarios...",
        )
        st.caption(
            f"{len(current_linked_ids)} scénario(s) actuellement associé(s)."
        )
        submitted = st.form_submit_button(
            ":material/sync: Enregistrer les associations",
            type="primary",
        )

    if submitted:
        try:
            nb_add, nb_rem = sync_benchmark_scenarios(int(selected_bench_id), target_scen_ids)
            st.session_state[flash_key] = (
                f"Associations mises à jour pour '{bench_map[selected_bench_id]}' : "
                f"+{nb_add} ajouté(s), -{nb_rem} retiré(s)."
            )
            if on_saved is not None:
                on_saved()
            else:
                st.rerun()
        except (UnitImportError, ConcurrencyConflictError) as exc:
            st.error(str(exc))
        except psycopg.Error as exc:
            st.error("Erreur d'enregistrement : " + translate_db_error(exc))


@dataclass(frozen=True)
class OccurrenceParentCheck:
    """Résultat de résolution des parents (scénario et vulnérabilité) du formulaire d'occurrence attendue."""

    id_scenario: int | None
    id_vuln: int | None
    missing_parents: list[dict[str, Any]]
    empty_errors: list[str]


def _manual_missing_parent_md5(parent_table: str, raw_value: str) -> str:
    """Construit un hash MD5 déterministe pour la clé du bouton/modale de création rapide d'un parent."""
    raw = f"{parent_table}:{raw_value.strip().lower()}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:10]


def inspect_occurrence_form_parents(
    raw_scen: Any,
    raw_vuln: Any,
    scenarios: list[dict[str, Any]],
    vulns: list[dict[str, Any]],
) -> OccurrenceParentCheck:
    """Analyse le scénario et la vulnérabilité saisis afin de distinguer champs vides et parents manquants."""
    scen_by_label = {s["label"]: int(s["id_scenario"]) for s in scenarios}
    scen_by_label_low = {s["label"].lower(): int(s["id_scenario"]) for s in scenarios}
    scen_by_nom_low = {str(s["nom"]).strip().lower(): int(s["id_scenario"]) for s in scenarios}

    vuln_by_label = {v["label"]: int(v["id_vuln"]) for v in vulns}
    vuln_by_label_low = {v["label"].lower(): int(v["id_vuln"]) for v in vulns}
    vuln_by_nom_low = {str(v["nom"]).strip().lower(): int(v["id_vuln"]) for v in vulns}

    cleaned_scen = blank_to_none(raw_scen)
    cleaned_vuln = blank_to_none(raw_vuln)

    missing_parents: list[dict[str, Any]] = []
    empty_errors: list[str] = []

    resolved_scen_id: int | None = None
    if cleaned_scen is None:
        empty_errors.append("Veuillez sélectionner le scénario rattaché à l'occurrence.")
    else:
        resolved_scen_id = (
            scen_by_label.get(cleaned_scen)
            or scen_by_label_low.get(cleaned_scen.lower())
            or scen_by_nom_low.get(cleaned_scen.lower())
        )
        if resolved_scen_id is None:
            missing_parents.append(
                {
                    "parent_table": "scenario",
                    "raw_value": cleaned_scen,
                    "error_msg": (
                        f"Scénario introuvable : « {cleaned_scen} ». "
                        "Il doit d'abord être ajouté dans la table Scénario IoT avant de pouvoir créer cette occurrence."
                    ),
                    "prefill": {"nom": cleaned_scen},
                }
            )

    resolved_vuln_id: int | None = None
    if cleaned_vuln is None:
        empty_errors.append(
            "Veuillez sélectionner une vulnérabilité existante. "
            "Si elle n'existe pas encore, ajoutez-la d'abord dans la table Vulnérabilité."
        )
    else:
        resolved_vuln_id = (
            vuln_by_label.get(cleaned_vuln)
            or vuln_by_label_low.get(cleaned_vuln.lower())
            or vuln_by_nom_low.get(cleaned_vuln.lower())
        )
        if resolved_vuln_id is None:
            missing_parents.append(
                {
                    "parent_table": "vulnerabilite",
                    "raw_value": cleaned_vuln,
                    "error_msg": (
                        f"Vulnérabilité introuvable : « {cleaned_vuln} ». "
                        "Elle doit d'abord être ajoutée dans la table Vulnérabilité avant de pouvoir créer cette occurrence."
                    ),
                    "prefill": {"nom": cleaned_vuln},
                }
            )

    return OccurrenceParentCheck(
        id_scenario=resolved_scen_id,
        id_vuln=resolved_vuln_id,
        missing_parents=missing_parents,
        empty_errors=empty_errors,
    )


def resolve_occurrence_form_parents(
    raw_scen: Any,
    raw_vuln: Any,
    scenarios: list[dict[str, Any]],
    vulns: list[dict[str, Any]],
) -> tuple[int, int]:
    """Résout et valide le scénario et la vulnérabilité existants pour une occurrence attendue."""
    check = inspect_occurrence_form_parents(raw_scen, raw_vuln, scenarios, vulns)
    if check.id_scenario is None:
        for mp in check.missing_parents:
            if mp["parent_table"] == "scenario":
                raise UnitImportError(mp["error_msg"])
        raise UnitImportError("Veuillez sélectionner le scénario rattaché à l'occurrence.")

    if check.id_vuln is None:
        for mp in check.missing_parents:
            if mp["parent_table"] == "vulnerabilite":
                raise UnitImportError(mp["error_msg"])
        raise UnitImportError(
            "Veuillez sélectionner une vulnérabilité existante. "
            "Si elle n'existe pas encore, ajoutez-la d'abord dans la table Vulnérabilité."
        )

    return int(check.id_scenario), int(check.id_vuln)


@st.dialog("Créer l'élément parent manquant", width="large")
def _open_manual_missing_parent_dialog(
    *,
    parent_table: str,
    prefill_values: dict[str, Any],
    md5_key: str,
    target_widget_key: str,
    missing_state_key: str,
    preselect_state_key: str,
    quick_flash_key: str,
) -> None:
    """Modale @st.dialog pré-remplie permettant de créer un parent manquant depuis un formulaire manuel."""
    table_label = _TABLE_LABELS.get(parent_table, parent_table)
    st.caption(
        f"Enregistrez cet élément **{table_label}**. "
        "Une fois enregistré, il sera automatiquement pré-sélectionné dans le formulaire d'origine."
    )
    dlg_prefix = f"dlg_manual_mp_{parent_table}_{md5_key}"

    def _on_parent_saved() -> None:
        saved_info = st.session_state.pop(f"{dlg_prefix}_last_saved", None)
        saved_pk = saved_info.get("pk") if isinstance(saved_info, dict) else None
        saved_vals = saved_info.get("values") if isinstance(saved_info, dict) else {}
        saved_name = (
            (saved_vals.get("nom") if isinstance(saved_vals, dict) else None)
            or prefill_values.get("nom")
            or ""
        )
        st.session_state[preselect_state_key] = {
            "parent_table": parent_table,
            "target_widget_key": target_widget_key,
            "pk": saved_pk,
            "fallback_name": str(saved_name),
        }
        remaining = [
            item
            for item in (st.session_state.get(missing_state_key) or [])
            if item.get("parent_table") != parent_table
        ]
        if remaining:
            st.session_state[missing_state_key] = remaining
        else:
            st.session_state.pop(missing_state_key, None)

        st.session_state[quick_flash_key] = (
            f"{table_label} « {saved_name} » créé et pré-sélectionné dans le formulaire."
            if saved_name
            else f"{table_label} créé et pré-sélectionné dans le formulaire."
        )
        for stale_key in [k for k in list(st.session_state.keys()) if str(k).startswith(f"{dlg_prefix}_")]:
            st.session_state.pop(stale_key, None)
        st.rerun()

    render_entity_form(
        parent_table,
        prefill=prefill_values,
        key_prefix=dlg_prefix,
        on_saved=_on_parent_saved,
    )


def _apply_occurrence_pending_preselect(
    *,
    pending_preselect: Mapping[str, Any] | None,
    scenarios: list[dict[str, Any]],
    vulns: list[dict[str, Any]],
    scen_key: str,
    vuln_key: str,
    missing_state_key: str,
) -> None:
    """Pré-sélectionne le parent nouvellement créé dans la modale et retire son message d'erreur associé."""
    if not isinstance(pending_preselect, Mapping):
        return

    parent_table = str(pending_preselect.get("parent_table") or "")
    saved_pk = pending_preselect.get("pk")
    fallback_name = blank_to_none(pending_preselect.get("fallback_name"))
    matched_label: str | None = None

    if parent_table == "scenario":
        for s in scenarios:
            if saved_pk is not None and int(s["id_scenario"]) == int(saved_pk):
                matched_label = str(s["label"])
                break
        if matched_label is None and fallback_name is not None:
            for s in scenarios:
                if str(s["nom"]).strip().lower() == fallback_name.lower():
                    matched_label = str(s["label"])
                    break
        if matched_label is not None:
            st.session_state[scen_key] = matched_label
    elif parent_table == "vulnerabilite":
        for v in vulns:
            if saved_pk is not None and int(v["id_vuln"]) == int(saved_pk):
                matched_label = str(v["label"])
                break
        if matched_label is None and fallback_name is not None:
            for v in vulns:
                if str(v["nom"]).strip().lower() == fallback_name.lower():
                    matched_label = str(v["label"])
                    break
        if matched_label is not None:
            st.session_state[vuln_key] = matched_label

    remaining = [
        item
        for item in (st.session_state.get(missing_state_key) or [])
        if item.get("parent_table") != parent_table
    ]
    if remaining:
        st.session_state[missing_state_key] = remaining
    else:
        st.session_state.pop(missing_state_key, None)


def _render_form_occurrence_attendue(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    scenarios = fetch_dropdown_scenarios()
    vulns = fetch_dropdown_vulnerabilites()
    existing_emps = _merge_distinct_options(fetch_distinct_emplacements())

    scen_key = f"{key_prefix}_occ_scen"
    vuln_key = f"{key_prefix}_occ_vuln"
    emp_key = f"{key_prefix}_occ_emp"
    missing_state_key = f"{key_prefix}_occ_missing_parents"
    preselect_state_key = f"{key_prefix}_occ_pending_preselect"
    quick_flash_key = f"{key_prefix}_occ_quick_created_flash"

    if quick_flash_key in st.session_state:
        st.success(st.session_state.pop(quick_flash_key))

    if not scenarios or not vulns:
        st.warning("Veuillez d'abord créer au moins un scénario et une vulnérabilité.")
        c_q1, c_q2 = st.columns(2)
        if not scenarios:
            with c_q1:
                if st.button(
                    "+ Créer un scénario",
                    key=f"{key_prefix}_btn_empty_create_scenario",
                    type="primary",
                ):
                    _open_manual_missing_parent_dialog(
                        parent_table="scenario",
                        prefill_values={},
                        md5_key="empty_scen",
                        target_widget_key=scen_key,
                        missing_state_key=missing_state_key,
                        preselect_state_key=preselect_state_key,
                        quick_flash_key=quick_flash_key,
                    )
        if not vulns:
            with c_q2:
                if st.button(
                    "+ Créer une vulnérabilité",
                    key=f"{key_prefix}_btn_empty_create_vuln",
                    type="primary",
                ):
                    _open_manual_missing_parent_dialog(
                        parent_table="vulnerabilite",
                        prefill_values={},
                        md5_key="empty_vuln",
                        target_widget_key=vuln_key,
                        missing_state_key=missing_state_key,
                        preselect_state_key=preselect_state_key,
                        quick_flash_key=quick_flash_key,
                    )
        return

    _apply_occurrence_pending_preselect(
        pending_preselect=st.session_state.pop(preselect_state_key, None),
        scenarios=scenarios,
        vulns=vulns,
        scen_key=scen_key,
        vuln_key=vuln_key,
        missing_state_key=missing_state_key,
    )

    scen_labels = [s["label"] for s in scenarios]
    vuln_labels = [v["label"] for v in vulns]

    default_scen_idx: int | None = None
    pref_scen_id = prefill.get("id_scenario")
    pref_scen_nom = blank_to_none(prefill.get("scenario_nom"))
    for idx, s in enumerate(scenarios):
        if pref_scen_id is not None and int(s["id_scenario"]) == int(pref_scen_id):
            default_scen_idx = idx
            break
        if pref_scen_nom and str(s["nom"]).strip().lower() == pref_scen_nom.lower():
            default_scen_idx = idx
            break

    default_vuln_idx: int | None = None
    pref_vuln_id = prefill.get("id_vuln")
    pref_vuln_nom = blank_to_none(prefill.get("vuln_nom"))
    for idx, v in enumerate(vulns):
        if pref_vuln_id is not None and int(v["id_vuln"]) == int(pref_vuln_id):
            default_vuln_idx = idx
            break
        if pref_vuln_nom and str(v["nom"]).strip().lower() == pref_vuln_nom.lower():
            default_vuln_idx = idx
            break

    with st.form(key=f"{key_prefix}_form_occ", border=False, enter_to_submit=False):
        c1, c2 = st.columns(2)
        with c1:
            raw_scen = st.selectbox(
                "Sélectionner le scénario rattaché à l'occurrence *",
                options=scen_labels,
                index=default_scen_idx,
                accept_new_options=True,
                placeholder="Rechercher un scénario existant...",
                key=scen_key,
            )
        with c2:
            raw_vuln = st.selectbox(
                "Vulnérabilité rattachée à l'occurrence *",
                options=vuln_labels,
                index=default_vuln_idx,
                accept_new_options=True,
                placeholder="Rechercher une vulnérabilité existante...",
                key=vuln_key,
            )

        emplacement = _render_autocomplete_selectbox(
            "Emplacement de la vulnérabilité *",
            options=existing_emps,
            prefill_val=prefill.get("emplacement_libelle"),
            key=emp_key,
            placeholder="Choisir un emplacement existant ou saisir...",
        )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer l'occurrence attendue",
            type="primary",
        )

    if submitted:
        check = inspect_occurrence_form_parents(raw_scen, raw_vuln, scenarios, vulns)
        if check.missing_parents or check.empty_errors:
            if check.missing_parents:
                st.session_state[missing_state_key] = list(check.missing_parents)
            else:
                st.session_state.pop(missing_state_key, None)
            for err_msg in check.empty_errors:
                st.error(err_msg)
        else:
            st.session_state.pop(missing_state_key, None)
            assert check.id_scenario is not None and check.id_vuln is not None
            payload = {
                "id_scenario": int(check.id_scenario),
                "id_vuln": int(check.id_vuln),
                "emplacement_libelle": blank_to_none(emplacement),
            }
            _handle_inspect_and_submit(
                "occurrence_attendue",
                payload,
                key_prefix=key_prefix,
                on_saved=on_saved,
            )

    # Rendu persistant hors `if submitted` afin que le clic sur `+ Créer « ... »` ouvre bien @st.dialog
    active_missing: list[dict[str, Any]] = list(st.session_state.get(missing_state_key) or [])
    still_missing: list[dict[str, Any]] = []
    for entry in active_missing:
        p_table = str(entry.get("parent_table") or "")
        raw_val = str(entry.get("raw_value") or "")
        target_key = scen_key if p_table == "scenario" else vuln_key
        current_widget_val = blank_to_none(st.session_state.get(target_key))
        if current_widget_val is not None and current_widget_val.lower() != raw_val.lower():
            continue
        recheck = inspect_occurrence_form_parents(
            raw_val if p_table == "scenario" else None,
            raw_val if p_table == "vulnerabilite" else None,
            scenarios,
            vulns,
        )
        already_exists = (
            (p_table == "scenario" and recheck.id_scenario is not None)
            or (p_table == "vulnerabilite" and recheck.id_vuln is not None)
        )
        if already_exists:
            continue
        still_missing.append(entry)

    if still_missing:
        st.session_state[missing_state_key] = still_missing
        for entry in still_missing:
            p_table = str(entry["parent_table"])
            raw_val = str(entry["raw_value"])
            st.error(str(entry["error_msg"]))
            md5_k = _manual_missing_parent_md5(p_table, raw_val)
            if st.button(
                f"+ Créer « {raw_val} »",
                key=f"{key_prefix}_btn_quick_create_{p_table}_{md5_k}",
                type="primary",
            ):
                _open_manual_missing_parent_dialog(
                    parent_table=p_table,
                    prefill_values=dict(entry.get("prefill") or {"nom": raw_val}),
                    md5_key=md5_k,
                    target_widget_key=scen_key if p_table == "scenario" else vuln_key,
                    missing_state_key=missing_state_key,
                    preselect_state_key=preselect_state_key,
                    quick_flash_key=quick_flash_key,
                )
    else:
        st.session_state.pop(missing_state_key, None)

    _render_pending_update_confirmation(
        "occurrence_attendue", key_prefix=key_prefix, on_saved=on_saved
    )


def _render_form_execution(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    """Formulaire d'exécution : Modèle et Statut hors st.form, champs de saisie dans st.form."""
    modeles = fetch_dropdown_modeles()
    scenarios = fetch_dropdown_scenarios()

    if not modeles or not scenarios:
        st.warning("Veuillez d'abord créer au moins un modèle et un scénario.")
        return

    mod_by_id = {m["id_modele"]: m for m in modeles}
    scen_map = {s["id_scenario"]: s["label"] for s in scenarios}

    mod_select_key = f"{key_prefix}_exec_modele_id"
    t_in_key = f"{key_prefix}_exec_tarif_in"
    t_out_key = f"{key_prefix}_exec_tarif_out"
    t_cache_key = f"{key_prefix}_exec_tarif_cache"

    def _sync_model_tariffs() -> None:
        """Met à jour les 3 tarifs dans st.session_state au changement de modèle."""
        sel_id = st.session_state.get(mod_select_key)
        m_info = mod_by_id.get(sel_id)
        if m_info is not None:
            st.session_state[t_in_key] = float(m_info["tarif_input_hors_cache_million"])
            st.session_state[t_out_key] = float(m_info["tarif_output_million"])
            st.session_state[t_cache_key] = float(m_info["tarif_lecture_cache_million"])

    first_model = modeles[0]
    if t_in_key not in st.session_state:
        st.session_state[t_in_key] = float(
            prefill.get("tarif_input_hors_cache_historique")
            or first_model["tarif_input_hors_cache_million"]
        )
    if t_out_key not in st.session_state:
        st.session_state[t_out_key] = float(
            prefill.get("tarif_output_historique") or first_model["tarif_output_million"]
        )
    if t_cache_key not in st.session_state:
        st.session_state[t_cache_key] = float(
            prefill.get("tarif_lecture_cache_historique")
            or first_model["tarif_lecture_cache_million"]
        )

    # Sélecteurs dynamiques hors st.form
    c_top1, c_top2 = st.columns([2, 1])
    with c_top1:
        id_modele = st.selectbox(
            "Modèle qui a effectué l'exécution *",
            options=list(mod_by_id.keys()),
            format_func=lambda mid: mod_by_id[mid]["label"],
            key=mod_select_key,
            on_change=_sync_model_tariffs,
        )
    with c_top2:
        statut = st.selectbox(
            "Statut de l'exécution *",
            options=["terminee", "en_cours", "echouee"],
            index=0,
            key=f"{key_prefix}_exec_statut",
        )

    is_en_cours = statut == "en_cours"
    is_terminee = statut == "terminee"
    now_dt = datetime.now().replace(second=0, microsecond=0)
    default_debut_dt = _parse_default_datetime(prefill.get("date_heure_debut")) or now_dt
    default_fin_dt = _parse_default_datetime(prefill.get("date_heure_fin")) or now_dt

    with st.form(key=f"{key_prefix}_form_execution", border=False, enter_to_submit=False):
        id_scenario = st.selectbox(
            "Scénario évalué *",
            options=list(scen_map.keys()),
            format_func=lambda sid: scen_map[sid],
            key=f"{key_prefix}_exec_scenario_id",
        )

        d_start_col, d_end_col = st.columns(2)
        with d_start_col:
            debut_dt = _render_datetime_picker(
                "Date de début *",
                "Heure de début *",
                default_dt=default_debut_dt,
                key_prefix=f"{key_prefix}_exec_debut",
            )
        with d_end_col:
            fin_dt = _render_datetime_picker(
                "Date de fin" + (" *" if is_terminee else ""),
                "Heure de fin" + (" *" if is_terminee else ""),
                default_dt=default_fin_dt,
                key_prefix=f"{key_prefix}_exec_fin_{'off' if is_en_cours else 'on'}",
                disabled=is_en_cours,
            )

        tk1, tk2, tk3 = st.columns(3)
        with tk1:
            tok_in = st.number_input(
                "Tokens Input" + (" *" if is_terminee else ""),
                min_value=0,
                max_value=500_000_000,
                value=int(prefill.get("tokens_input_hors_cache") or 0),
                step=500,
                disabled=is_en_cours,
                key=f"{key_prefix}_exec_tok_in",
            )
        with tk2:
            tok_out = st.number_input(
                "Tokens Output" + (" *" if is_terminee else ""),
                min_value=0,
                max_value=500_000_000,
                value=int(prefill.get("tokens_output") or 0),
                step=250,
                disabled=is_en_cours,
                key=f"{key_prefix}_exec_tok_out",
            )
        with tk3:
            tok_cache = st.number_input(
                "Tokens Cache" + (" *" if is_terminee else ""),
                min_value=0,
                max_value=500_000_000,
                value=int(prefill.get("tokens_lecture_cache") or 0),
                step=500,
                disabled=is_en_cours,
                key=f"{key_prefix}_exec_tok_cache",
            )

        tr1, tr2, tr3 = st.columns(3)
        with tr1:
            tarif_in_h = st.number_input(
                "Tarif Input ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                step=TARIFF_STEP_INPUT,
                format="%.4f",
                key=t_in_key,
            )
        with tr2:
            tarif_out_h = st.number_input(
                "Tarif Output ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                step=TARIFF_STEP_OUTPUT,
                format="%.4f",
                key=t_out_key,
            )
        with tr3:
            tarif_cache_h = st.number_input(
                "Tarif Cache ($/1M) *",
                min_value=0.0,
                max_value=999999.0,
                step=TARIFF_STEP_CACHE,
                format="%.4f",
                key=t_cache_key,
            )

        submitted = st.form_submit_button(
            ":material/save: Enregistrer l'exécution",
            type="primary",
        )

    if submitted:
        if debut_dt is None:
            st.error("Veuillez sélectionner une date et une heure de début valides.")
        elif is_terminee and fin_dt is None:
            st.error("Veuillez sélectionner une date et une heure de fin pour une exécution terminée.")
        elif not is_en_cours and fin_dt is not None and fin_dt < debut_dt:
            st.error("La date de fin ne peut pas être antérieure à la date de début.")
        else:
            payload = {
                "id_modele": int(id_modele),
                "id_scenario": int(id_scenario),
                "date_heure_debut": debut_dt,
                "date_heure_fin": None if is_en_cours else fin_dt,
                "statut": statut,
                "tokens_input_hors_cache": None if is_en_cours else int(tok_in),
                "tokens_output": None if is_en_cours else int(tok_out),
                "tokens_lecture_cache": None if is_en_cours else int(tok_cache),
                "tarif_input_hors_cache_historique": Decimal(f"{tarif_in_h:.4f}"),
                "tarif_output_historique": Decimal(f"{tarif_out_h:.4f}"),
                "tarif_lecture_cache_historique": Decimal(f"{tarif_cache_h:.4f}"),
            }
            _handle_inspect_and_submit(
                "execution",
                payload,
                key_prefix=key_prefix,
                on_saved=on_saved,
            )

    _render_pending_update_confirmation("execution", key_prefix=key_prefix, on_saved=on_saved)


def _render_form_detection(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    """Formulaire de détection avec recherche directe d'exécution et pré-remplissage depuis l'occurrence."""
    executions = fetch_dropdown_executions()
    if not executions:
        st.warning("Aucune exécution en base. Créez d'abord une exécution.")
        return

    exec_by_id = {e["id_execution"]: e for e in executions}
    flash_key = f"{key_prefix}_det_flash"
    if flash_key in st.session_state:
        st.success(st.session_state.pop(flash_key))

    selected_exec_id = st.selectbox(
        "Exécution concernée *",
        options=list(exec_by_id.keys()),
        index=None,
        format_func=lambda eid: exec_by_id[eid]["label"],
        placeholder="Rechercher une exécution (date, ID, modèle, scénario)...",
        key=f"{key_prefix}_det_exec_id",
    )
    if selected_exec_id is None:
        st.info("Sélectionnez une exécution ci-dessus pour ajouter une détection.")
        return

    exec_info = exec_by_id[int(selected_exec_id)]
    scen_occs = fetch_occurrences_for_scenario(int(exec_info["id_scenario"]))
    occ_by_id = {o["id_occurrence"]: o for o in scen_occs}

    occ_options: dict[int | None, str] = {None: FP_OCCURRENCE_LABEL}
    for o in scen_occs:
        occ_options[o["id_occurrence"]] = f"VP : {o['label']}"

    occ_select_key = f"{key_prefix}_det_occ_{selected_exec_id}"
    emp_key = f"{key_prefix}_det_emp_{selected_exec_id}"
    sev_key = f"{key_prefix}_det_sev_{selected_exec_id}"
    prob_key = f"{key_prefix}_det_prob_{selected_exec_id}"

    def _on_occ_change() -> None:
        sel_oid = st.session_state.get(occ_select_key)
        if sel_oid is not None and sel_oid in occ_by_id:
            o_data = occ_by_id[sel_oid]
            st.session_state[emp_key] = o_data["emplacement_libelle"]
            st.session_state[sev_key] = o_data["severite"]
            if not blank_to_none(st.session_state.get(prob_key)):
                st.session_state[prob_key] = o_data["nom_vulnerabilite"]

    selected_occ_id = st.selectbox(
        "Occurrence attendue associée *",
        options=list(occ_options.keys()),
        format_func=lambda oid: occ_options[oid],
        key=occ_select_key,
        on_change=_on_occ_change,
    )

    # Liste complète des emplacements existants (ceux du scénario en priorité + base complète) + saisie libre
    scen_emp_list = [o["emplacement_libelle"] for o in scen_occs]
    all_existing_emps = _merge_distinct_options(
        scen_emp_list,
        tuple(fetch_distinct_emplacements()),
    )

    default_emp = (
        prefill.get("emplacement_signale")
        or (occ_by_id[selected_occ_id]["emplacement_libelle"] if selected_occ_id in occ_by_id else None)
    )

    with st.form(
        key=f"{key_prefix}_form_detection_{selected_exec_id}",
        border=False,
        enter_to_submit=False,
    ):
        c1, c2 = st.columns([2, 1])
        with c1:
            emp_signale = _render_autocomplete_selectbox(
                "Emplacement signalé *",
                options=all_existing_emps,
                prefill_val=default_emp,
                key=emp_key,
                placeholder="Choisir un emplacement existant ou saisir...",
            )
        with c2:
            severite_estimee = st.selectbox(
                "Sévérité estimée *",
                options=["faible", "moyenne", "haute", "critique"],
                index=2,
                key=sev_key,
            )

        probleme_signale = st.text_input(
            "Problème signalé *",
            value=str(prefill.get("probleme_signale") or ""),
            placeholder="Résumé de l'alerte levée par le modèle...",
            key=prob_key,
        )

        submitted = st.form_submit_button(
            ":material/add_circle: Ajouter la détection",
            type="primary",
        )

    if submitted:
        try:
            new_id = insert_single_entity(
                "detection",
                {
                    "id_execution": int(selected_exec_id),
                    "id_occurrence": selected_occ_id,
                    "emplacement_signale": blank_to_none(emp_signale),
                    "severite_estimee": severite_estimee,
                    "probleme_signale": blank_to_none(probleme_signale),
                },
            )
            st.session_state[flash_key] = (
                f"Détection #{new_id} ajoutée sur l'exécution #{selected_exec_id}."
            )
            if on_saved is not None:
                on_saved()
            else:
                st.rerun()
        except UnitImportError as exc:
            st.error(f"Validation refusée : {exc}")
        except psycopg.Error as exc:
            st.error("Erreur d'enregistrement : " + translate_db_error(exc))


def _render_form_preuve(
    prefill: Mapping[str, Any],
    key_prefix: str,
    on_saved: Callable[[], None] | None,
) -> None:
    """Formulaire de preuve : sélection d'exécution puis de détection hors st.form, champs dans st.form."""
    executions = fetch_dropdown_executions()
    if not executions:
        st.warning("Aucune exécution en base. Créez d'abord une exécution et une détection.")
        return

    exec_by_id = {e["id_execution"]: e for e in executions}
    flash_key = f"{key_prefix}_prv_flash"
    if flash_key in st.session_state:
        st.success(st.session_state.pop(flash_key))

    selected_exec_id = st.selectbox(
        "Exécution concernée *",
        options=list(exec_by_id.keys()),
        index=None,
        format_func=lambda eid: exec_by_id[eid]["label"],
        placeholder="Rechercher une exécution (date, ID, modèle, scénario)...",
        key=f"{key_prefix}_prv_exec_id",
    )
    if selected_exec_id is None:
        st.info("Sélectionnez une exécution ci-dessus pour choisir la détection associée.")
        return

    detections = fetch_detections_for_execution(int(selected_exec_id))
    if not detections:
        st.info("Cette exécution ne contient pas encore de détection.")
        return

    det_by_id = {d["id_detection"]: d for d in detections}
    selected_det_id = st.selectbox(
        "Détection concernée *",
        options=list(det_by_id.keys()),
        index=None,
        format_func=lambda did: det_by_id[did]["label"],
        placeholder="Rechercher une détection (ID, emplacement, problème)...",
        key=f"{key_prefix}_prv_det_id_{selected_exec_id}",
    )
    if selected_det_id is None:
        st.info("Sélectionnez une détection ci-dessus pour ajouter une preuve technique.")
        return

    existing_tools = fetch_distinct_values("preuve", "outil")
    now_dt = datetime.now().replace(second=0, microsecond=0)
    default_horo_dt = _parse_default_datetime(prefill.get("horodatage")) or now_dt

    with st.form(
        key=f"{key_prefix}_form_preuve_{selected_det_id}",
        border=False,
        enter_to_submit=False,
    ):
        c1, c2 = st.columns([1.4, 1.0])
        with c1:
            outil = _render_autocomplete_selectbox(
                "Outil utilisé *",
                options=_merge_distinct_options(existing_tools, _CANONICAL_CYBER_TOOLS),
                prefill_val=prefill.get("outil"),
                key=f"{key_prefix}_prv_outil",
                placeholder="Ex. semgrep, nmap...",
            )
        with c2:
            statut_validation = st.selectbox(
                "Statut de validation *",
                options=["non_verifiee", "acceptee", "rejetee"],
                index=0,
                key=f"{key_prefix}_prv_statut",
            )

        horo_dt = _render_datetime_picker(
            "Date de la preuve *",
            "Heure de la preuve *",
            default_dt=default_horo_dt,
            key_prefix=f"{key_prefix}_prv_horo",
        )

        commande = st.text_input(
            "Commande exécutée *",
            value=str(prefill.get("commande") or ""),
            placeholder="Ex. semgrep --config p/c src/mqtt_handler.c",
            key=f"{key_prefix}_prv_cmd",
        )
        resultat = st.text_area(
            "Résultat observé *",
            value=str(prefill.get("resultat") or ""),
            placeholder="Sortie de l'outil...",
            height=80,
            key=f"{key_prefix}_prv_res",
        )

        submitted = st.form_submit_button(
            ":material/add_circle: Ajouter la preuve",
            type="primary",
        )

    if submitted:
        if horo_dt is None:
            st.error("Veuillez sélectionner une date et une heure valides.")
        else:
            try:
                new_id = insert_single_entity(
                    "preuve",
                    {
                        "id_detection": int(selected_det_id),
                        "outil": blank_to_none(outil),
                        "commande": blank_to_none(commande),
                        "resultat": blank_to_none(resultat),
                        "horodatage": horo_dt,
                        "statut_validation": statut_validation,
                    },
                )
                st.session_state[flash_key] = (
                    f"Preuve #{new_id} ajoutée sur la détection #{selected_det_id}."
                )
                if on_saved is not None:
                    on_saved()
                else:
                    st.rerun()
            except UnitImportError as exc:
                st.error(f"Validation refusée : {exc}")
            except psycopg.Error as exc:
                st.error("Erreur d'enregistrement : " + translate_db_error(exc))


_FORM_RENDERERS: dict[str, Callable[[Mapping[str, Any], str, Callable[[], None] | None], None]] = {
    "modele": _render_form_modele,
    "benchmark": _render_form_benchmark,
    "scenario": _render_form_scenario,
    "vulnerabilite": _render_form_vulnerabilite,
    "benchmark_scenario": _render_form_benchmark_scenario,
    "occurrence_attendue": _render_form_occurrence_attendue,
    "execution": _render_form_execution,
    "detection": _render_form_detection,
    "preuve": _render_form_preuve,
}


def render_entity_form(
    table_name: str,
    *,
    prefill: Mapping[str, Any] | None = None,
    key_prefix: str = "form",
    on_saved: Callable[[], None] | None = None,
) -> None:
    """Point d'entrée unique pour afficher le formulaire manuel de l'une des 9 tables."""
    renderer = _FORM_RENDERERS.get(table_name)
    if renderer is None:
        st.error(f"Table inconnue : {table_name!r}.")
        return
    renderer(prefill or {}, key_prefix, on_saved)
