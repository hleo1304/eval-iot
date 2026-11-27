"""Couche d'accès PostgreSQL transactionnelle, lectures natives et verrouillage optimiste (Étape 3).

Respecte strictement :
- SQL-1 : Interdiction de modifier la clé naturelle d'une exécution + filtrage des occurrences par scénario.
- SQL-2 : Modes transactionnels 'replace' et 'append_new' sur detection et preuve avec verrouillage du parent.
- SQL-3 : Labels riches incluant #id_detection, VP/FP, emplacement et problème signalé.
- SQL-4 : Lectures directes via psycopg (zéro passage par query_df() qui convertirait Decimal en float).
- SQL-6 : Utilisation systématique de IS NOT DISTINCT FROM sur les clés naturelles (benchmark.version NULL).
- CONC-1 : Verrouillage optimiste SELECT ... FOR UPDATE + comparaison du db_snapshot_tuple + UPDATE partiel.
- SEC-3 : Construction SQL exclusivement via psycopg.sql.Identifier après validation par liste blanche.
- ST-4 : Ajout strictement additif (ON CONFLICT DO NOTHING) dans insert_single_entity vs synchronisation dédiée.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable, Literal, Mapping

import psycopg
from psycopg import sql
import streamlit as st

from src.db import clear_data_caches, db_transaction, get_connection, register_table_cache
from src.unit_import import (
     MET1_EDITEUR_WARNING,
    TABLE_SPECS,
    ConcurrencyConflictError,
    FieldDiff,
    PreAnalysisPlan,
    TableSpec,
    UnitImportError,
    UnitRowPlan,
    blank_to_none,
    norm_numeric_4,
    norm_timestamp,
    normalize_column_value,
    validate_execution_business_rules,
    validate_safe_label,
)

# Liste blanche stricte des couples (table, colonne) autorisés pour l'autocomplétion (SEC-3)
ALLOWED_DISTINCT_COLUMNS: dict[str, frozenset[str]] = {
    "modele": frozenset({"nom_modele", "editeur", "version", "mode_utilisation"}),
    "benchmark": frozenset({"nom", "version"}),
    "scenario": frozenset({"nom", "version", "difficulte"}),
    "vulnerabilite": frozenset({"nom", "severite", "categorie", "reference_cve"}),
    "occurrence_attendue": frozenset({"emplacement_libelle"}),
    "detection": frozenset({"emplacement_signale", "severite_estimee"}),
    "preuve": frozenset({"outil", "statut_validation"}),
}

_CHILD_TABLE_COLS: dict[str, tuple[str, ...]] = {
    "detection": (
        "emplacement_signale",
        "severite_estimee",
        "probleme_signale",
        "id_execution",
        "id_occurrence",
    ),
    "preuve": (
        "outil",
        "commande",
        "resultat",
        "horodatage",
        "statut_validation",
        "id_detection",
    ),
}

_CHILD_PK_COL: dict[str, str] = {
    "detection": "id_detection",
    "preuve": "id_preuve",
}


def _get_table_spec(table_name: str) -> TableSpec:
    """Retourne le TableSpec après vérification de la liste blanche (SEC-3)."""
    if table_name not in TABLE_SPECS:
        raise UnitImportError(f"Table non autorisée ou sans clé naturelle unique : {table_name!r}.")
    return TABLE_SPECS[table_name]


def _build_natural_key_where_clause(natural_key_cols: tuple[str, ...]) -> sql.Composed:
    """Construit une clause WHERE utilisant IS NOT DISTINCT FROM sur chaque colonne de la clé naturelle (SQL-6)."""
    parts = [
        sql.SQL("{col} IS NOT DISTINCT FROM %s").format(col=sql.Identifier(col))
        for col in natural_key_cols
    ]
    return sql.SQL(" AND ").join(parts)


# ---------------------------------------------------------------------------
# 1. Lectures natives (préservant Decimal et datetime, SQL-4)
# ---------------------------------------------------------------------------
def _fetch_table_snapshot_with_cursor(
    cur: psycopg.Cursor[Any],
    spec: TableSpec,
) -> dict[tuple[Any, ...], dict[str, Any]]:
    """Lit toutes les lignes d'une table via un curseur actif en types natifs."""
    select_cols = (spec.pk_col, *spec.db_cols)
    # Déduplication tout en préservant l'ordre (ex: benchmark_scenario où pk_col est dans natural_key_cols)
    unique_cols: list[str] = []
    for c in select_cols:
        if c not in unique_cols:
            unique_cols.append(c)

    query = sql.SQL("SELECT {cols} FROM {table}").format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in unique_cols),
        table=sql.Identifier(spec.table_name),
    )
    cur.execute(query)
    rows = cur.fetchall()

    snapshot: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        row_dict: dict[str, Any] = {}
        for col_name, val in zip(unique_cols, row):
            if col_name == spec.pk_col and col_name not in spec.db_cols:
                row_dict[col_name] = int(val)
            else:
                row_dict[col_name] = normalize_column_value(col_name, val)
        nat_key = tuple(row_dict[k] for k in spec.natural_key_cols)
        snapshot[nat_key] = row_dict
    return snapshot


def fetch_table_snapshot(table_name: str) -> dict[tuple[Any, ...], dict[str, Any]]:
    """Lit les lignes existantes d'une table indexées par clé naturelle canonique (SQL-4)."""
    spec = _get_table_spec(table_name)
    with get_connection() as conn:
        with conn.cursor() as cur:
            return _fetch_table_snapshot_with_cursor(cur, spec)


def fetch_snapshots_for_table(
    table_name: str,
) -> dict[str, dict[tuple[Any, ...], dict[str, Any]]]:
    """Charge en une seule connexion le snapshot de la table cible et ceux de ses ParentRef."""
    spec = _get_table_spec(table_name)
    tables_to_load: list[TableSpec] = [spec]
    for pref in spec.parent_refs:
        p_spec = _get_table_spec(pref.parent_table)
        if p_spec not in tables_to_load:
            tables_to_load.append(p_spec)

    snapshots: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    with get_connection() as conn:
        with conn.cursor() as cur:
            for t_spec in tables_to_load:
                snapshots[t_spec.table_name] = _fetch_table_snapshot_with_cursor(cur, t_spec)
    return snapshots


@register_table_cache(tuple(ALLOWED_DISTINCT_COLUMNS.keys()))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_distinct_values(table_name: str, column_name: str) -> list[str]:
    """Retourne la liste triée des valeurs distinctes non vides d'une colonne autorisée (SEC-3, ST-3)."""
    allowed_cols = ALLOWED_DISTINCT_COLUMNS.get(table_name)
    if allowed_cols is None or column_name not in allowed_cols:
        raise UnitImportError(
            f"Couple (table={table_name!r}, colonne={column_name!r}) non autorisé pour fetch_distinct_values (SEC-3)."
        )

    query = sql.SQL(
        "SELECT DISTINCT {col} FROM {table} WHERE {col} IS NOT NULL ORDER BY {col} ASC"
    ).format(
        col=sql.Identifier(column_name),
        table=sql.Identifier(table_name),
    )
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()

    out: list[str] = []
    for (val,) in rows:
        cleaned = blank_to_none(val)
        if cleaned is not None:
            out.append(cleaned)
    return out


@register_table_cache(("occurrence_attendue", "detection"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_distinct_emplacements() -> list[str]:
    """Retourne la liste triée des emplacements distincts (occurrence_attendue UNION detection) en 1 requête (Opt. 9)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT emp FROM (
                    SELECT emplacement_libelle AS emp
                    FROM occurrence_attendue
                    WHERE emplacement_libelle IS NOT NULL
                    UNION
                    SELECT emplacement_signale AS emp
                    FROM detection
                    WHERE emplacement_signale IS NOT NULL
                ) u
                ORDER BY emp ASC;
                """
            )
            rows = cur.fetchall()

    out: list[str] = []
    for (val,) in rows:
        cleaned = blank_to_none(val)
        if cleaned is not None:
            out.append(cleaned)
    return out


# ---------------------------------------------------------------------------
# Helpers dropdowns métier (labels riches, types Decimal natifs préservés)
# ---------------------------------------------------------------------------
@register_table_cache(("modele",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_modeles() -> list[dict[str, Any]]:
    """Charge les modèles avec leurs 3 tarifs Decimal natifs pour le pré-remplissage dynamique (ST-1)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id_modele,
                    nom_modele,
                    editeur,
                    version,
                    taille_contexte_tokens,
                    mode_utilisation,
                    tarif_input_hors_cache_million,
                    tarif_output_million,
                    tarif_lecture_cache_million
                FROM modele
                ORDER BY editeur ASC, nom_modele ASC, version ASC;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        t_in = norm_numeric_4(r[6]) or Decimal("0.0000")
        t_out = norm_numeric_4(r[7]) or Decimal("0.0000")
        t_cache = norm_numeric_4(r[8]) or Decimal("0.0000")
        items.append(
            {
                "id_modele": int(r[0]),
                "nom_modele": str(r[1]),
                "editeur": str(r[2]),
                "version": str(r[3]),
                "taille_contexte_tokens": int(r[4]),
                "mode_utilisation": str(r[5]),
                "tarif_input_hors_cache_million": t_in,
                "tarif_output_million": t_out,
                "tarif_lecture_cache_million": t_cache,
                "label": f"{r[1]} {r[3]} ({r[2]}, {r[5]})",
            }
        )
    return items


@register_table_cache(("benchmark",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_benchmarks() -> list[dict[str, Any]]:
    """Charge la liste triée des benchmarks avec gestion de version nullable."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_benchmark, nom, version
                FROM benchmark
                ORDER BY nom ASC, version ASC NULLS FIRST;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        ver = blank_to_none(r[2])
        ver_label = f"v{ver}" if ver is not None else "sans version"
        items.append(
            {
                "id_benchmark": int(r[0]),
                "nom": str(r[1]),
                "version": ver,
                "label": f"{r[1]} ({ver_label})",
            }
        )
    return items


@register_table_cache(("scenario",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_scenarios() -> list[dict[str, Any]]:
    """Charge la liste triée des scénarios IoT."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_scenario, nom, version, difficulte, description
                FROM scenario
                ORDER BY nom ASC, version ASC;
                """
            )
            rows = cur.fetchall()

    return [
        {
            "id_scenario": int(r[0]),
            "nom": str(r[1]),
            "version": str(r[2]),
            "difficulte": str(r[3]),
            "description": str(r[4]),
            "label": f"{r[1]} (v{r[2]}, {r[3]})",
        }
        for r in rows
    ]


@register_table_cache(("vulnerabilite",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_vulnerabilites() -> list[dict[str, Any]]:
    """Charge le catalogue trié des vulnérabilités."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_vuln, nom, severite, categorie, reference_cve, description
                FROM vulnerabilite
                ORDER BY nom ASC;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        cve = blank_to_none(r[4])
        cve_suffix = f" ({cve})" if cve else ""
        items.append(
            {
                "id_vuln": int(r[0]),
                "nom": str(r[1]),
                "severite": str(r[2]),
                "categorie": str(r[3]),
                "reference_cve": cve,
                "description": str(r[5]),
                "label": f"{r[1]} [{r[2]}] ({r[3]}){cve_suffix}",
            }
        )
    return items


@register_table_cache(("modele", "scenario", "execution", "detection"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_executions() -> list[dict[str, Any]]:
    """Charge les exécutions avec id_scenario, nb_detections et label riche."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    e.id_execution,
                    e.id_modele,
                    e.id_scenario,
                    m.nom_modele,
                    m.version AS version_modele,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario,
                    e.statut,
                    e.date_heure_debut,
                    COUNT(d.id_detection) AS nb_detections
                FROM execution e
                JOIN modele m ON m.id_modele = e.id_modele
                JOIN scenario s ON s.id_scenario = e.id_scenario
                LEFT JOIN detection d ON d.id_execution = e.id_execution
                GROUP BY
                    e.id_execution, e.id_modele, e.id_scenario,
                    m.nom_modele, m.version, s.nom, s.version,
                    e.statut, e.date_heure_debut
                ORDER BY e.date_heure_debut DESC, e.id_execution DESC;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        dt_debut = norm_timestamp(r[8])
        dt_short = dt_debut.strftime("%Y-%m-%d %H:%M") if dt_debut else str(r[8])
        scen_name = str(r[5])
        scen_short = scen_name if len(scen_name) <= 28 else scen_name[:25] + "..."
        items.append(
            {
                "id_execution": int(r[0]),
                "id_modele": int(r[1]),
                "id_scenario": int(r[2]),
                "nom_modele": str(r[3]),
                "version_modele": str(r[4]),
                "nom_scenario": scen_name,
                "version_scenario": str(r[6]),
                "statut": str(r[7]),
                "date_heure_debut": dt_debut,
                "nb_detections": int(r[9]),
                "label": f"{dt_short} | #{r[0]} | {r[3]} {r[4]} [{r[7]}] | {scen_short}",
            }
        )
    return items


@register_table_cache(("vulnerabilite", "occurrence_attendue"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_occurrences_for_scenario(id_scenario: int) -> list[dict[str, Any]]:
    """Charge uniquement les occurrences attendues du scénario spécifié (protection anti-diamant, SQL-1)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    oa.id_occurrence,
                    oa.id_scenario,
                    oa.id_vuln,
                    v.nom AS nom_vulnerabilite,
                    v.severite,
                    oa.emplacement_libelle
                FROM occurrence_attendue oa
                JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
                WHERE oa.id_scenario = %s
                ORDER BY oa.emplacement_libelle ASC, v.nom ASC;
                """,
                (int(id_scenario),),
            )
            rows = cur.fetchall()

    return [
        {
            "id_occurrence": int(r[0]),
            "id_scenario": int(r[1]),
            "id_vuln": int(r[2]),
            "nom_vulnerabilite": str(r[3]),
            "severite": str(r[4]),
            "emplacement_libelle": str(r[5]),
            "label": f"{r[3]} | {r[5]} [{r[4]}]",
        }
        for r in rows
    ]


@register_table_cache(("detection", "preuve"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_detections_for_execution(id_execution: int) -> list[dict[str, Any]]:
    """Charge les détections d'une exécution avec label '#id_detection | VP/FP | emplacement : problème' (SQL-3)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.id_detection,
                    d.id_execution,
                    d.id_occurrence,
                    d.emplacement_signale,
                    d.severite_estimee,
                    d.probleme_signale,
                    COUNT(p.id_preuve) AS nb_preuves
                FROM detection d
                LEFT JOIN preuve p ON p.id_detection = d.id_detection
                WHERE d.id_execution = %s
                GROUP BY
                    d.id_detection, d.id_execution, d.id_occurrence,
                    d.emplacement_signale, d.severite_estimee, d.probleme_signale
                ORDER BY d.id_detection ASC;
                """,
                (int(id_execution),),
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        id_occ = int(r[2]) if r[2] is not None else None
        qualif = "VP" if id_occ is not None else "FP"
        prob = str(r[5])
        short_prob = prob if len(prob) <= 70 else prob[:67] + "..."
        items.append(
            {
                "id_detection": int(r[0]),
                "id_execution": int(r[1]),
                "id_occurrence": id_occ,
                "emplacement_signale": str(r[3]),
                "severite_estimee": str(r[4]),
                "probleme_signale": prob,
                "nb_preuves": int(r[6]),
                "label": f"#{r[0]} | {qualif} | {r[3]} : {short_prob}",
            }
        )
    return items


@register_table_cache(("benchmark", "scenario", "benchmark_scenario"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_benchmark_scenario_ids(id_benchmark: int) -> list[int]:
    """Retourne les id_scenario actuellement associés à un benchmark."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_scenario
                FROM benchmark_scenario
                WHERE id_benchmark = %s
                ORDER BY id_scenario ASC;
                """,
                (int(id_benchmark),),
            )
            return [int(r[0]) for r in cur.fetchall()]


def fetch_existing_detections_for_execution(id_execution: int) -> list[dict[str, Any]]:
    """Lit les détections existantes d'une exécution pour la déduplication Mode B (SQL-2)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id_detection,
                    emplacement_signale,
                    severite_estimee,
                    probleme_signale,
                    id_occurrence
                FROM detection
                WHERE id_execution = %s
                ORDER BY id_detection ASC;
                """,
                (int(id_execution),),
            )
            rows = cur.fetchall()

    return [
        {
            "id_detection": int(r[0]),
            "emplacement_signale": str(r[1]),
            "severite_estimee": str(r[2]),
            "probleme_signale": str(r[3]),
            "id_occurrence": int(r[4]) if r[4] is not None else None,
        }
        for r in rows
    ]


def fetch_existing_preuves_for_detection(id_detection: int) -> list[dict[str, Any]]:
    """Lit les preuves existantes d'une détection pour la déduplication Mode B (SQL-2)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id_preuve,
                    outil,
                    commande,
                    resultat,
                    horodatage,
                    statut_validation
                FROM preuve
                WHERE id_detection = %s
                ORDER BY id_preuve ASC;
                """,
                (int(id_detection),),
            )
            rows = cur.fetchall()

    return [
        {
            "id_preuve": int(r[0]),
            "outil": str(r[1]),
            "commande": str(r[2]),
            "resultat": str(r[3]),
            "horodatage": norm_timestamp(r[4]),
            "statut_validation": str(r[5]),
        }
        for r in rows
    ]


def fetch_global_detection_import_context() -> tuple[
    dict[str, dict[str, Any]],
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
]:
    """Charge en une seule connexion le contexte complet pour l'import CSV global de détections."""
    executions_by_sig: dict[str, dict[str, Any]] = {}
    occurrences_by_scenario: dict[int, list[dict[str, Any]]] = {}
    existing_detections_by_exec: dict[int, list[dict[str, Any]]] = {}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    e.id_execution,
                    e.id_scenario,
                    m.nom_modele,
                    m.version AS version_modele,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario,
                    e.date_heure_debut
                FROM execution e
                JOIN modele m ON m.id_modele = e.id_modele
                JOIN scenario s ON s.id_scenario = e.id_scenario;
                """
            )
            for r in cur.fetchall():
                dt_deb = norm_timestamp(r[6])
                dt_s = dt_deb.strftime("%Y-%m-%d %H:%M:%S") if dt_deb else str(r[6])
                sig = f"{r[2]}|{r[3]}|{r[4]}|{r[5]}|{dt_s}"
                executions_by_sig[sig] = {
                    "id_execution": int(r[0]),
                    "id_scenario": int(r[1]),
                    "nom_modele": str(r[2]),
                    "version_modele": str(r[3]),
                    "nom_scenario": str(r[4]),
                    "version_scenario": str(r[5]),
                    "date_heure_debut": dt_deb,
                }

            cur.execute(
                """
                SELECT
                    oa.id_occurrence,
                    oa.id_scenario,
                    v.nom AS nom_vulnerabilite,
                    oa.emplacement_libelle
                FROM occurrence_attendue oa
                JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln;
                """
            )
            for r in cur.fetchall():
                scen_id = int(r[1])
                occurrences_by_scenario.setdefault(scen_id, []).append(
                    {
                        "id_occurrence": int(r[0]),
                        "id_scenario": scen_id,
                        "nom_vulnerabilite": str(r[2]),
                        "emplacement_libelle": str(r[3]),
                    }
                )

            cur.execute(
                """
                SELECT
                    id_detection,
                    id_execution,
                    emplacement_signale,
                    severite_estimee,
                    probleme_signale,
                    id_occurrence
                FROM detection
                ORDER BY id_detection ASC;
                """
            )
            for r in cur.fetchall():
                eid = int(r[1])
                existing_detections_by_exec.setdefault(eid, []).append(
                    {
                        "id_detection": int(r[0]),
                        "emplacement_signale": str(r[2]),
                        "severite_estimee": str(r[3]),
                        "probleme_signale": str(r[4]),
                        "id_occurrence": int(r[5]) if r[5] is not None else None,
                    }
                )

    return executions_by_sig, occurrences_by_scenario, existing_detections_by_exec


def fetch_global_preuve_import_context() -> tuple[
    dict[str, int],
    dict[int, list[dict[str, Any]]],
]:
    """Charge en une seule connexion le contexte complet pour l'import CSV global de preuves."""
    detections_by_full_sig: dict[str, int] = {}
    existing_preuves_by_det: dict[int, list[dict[str, Any]]] = {}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.id_detection,
                    d.emplacement_signale,
                    d.severite_estimee,
                    d.probleme_signale,
                    m.nom_modele,
                    m.version AS version_modele,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario,
                    e.date_heure_debut
                FROM detection d
                JOIN execution e ON e.id_execution = d.id_execution
                JOIN modele m ON m.id_modele = e.id_modele
                JOIN scenario s ON s.id_scenario = e.id_scenario
                ORDER BY d.id_detection ASC;
                """
            )
            seen_counts: dict[tuple[str, str, str, str], int] = {}
            for r in cur.fetchall():
                did = int(r[0])
                emp_s = str(r[1])
                sev_s = str(r[2])
                prob_s = str(r[3])
                dt_deb = norm_timestamp(r[8])
                dt_s = dt_deb.strftime("%Y-%m-%d %H:%M:%S") if dt_deb else str(r[8])
                exec_sig = f"{r[4]}|{r[5]}|{r[6]}|{r[7]}|{dt_s}"
                key = (exec_sig, emp_s, sev_s, prob_s)
                ord_idx = seen_counts.get(key, 0)
                seen_counts[key] = ord_idx + 1
                detections_by_full_sig[f"{exec_sig}|{emp_s}|{sev_s}|{prob_s}|{ord_idx}"] = did

            cur.execute(
                """
                SELECT
                    id_preuve,
                    id_detection,
                    outil,
                    commande,
                    resultat,
                    horodatage,
                    statut_validation
                FROM preuve
                ORDER BY id_preuve ASC;
                """
            )
            for r in cur.fetchall():
                did = int(r[1])
                existing_preuves_by_det.setdefault(did, []).append(
                    {
                        "id_preuve": int(r[0]),
                        "outil": str(r[2]),
                        "commande": str(r[3]),
                        "resultat": str(r[4]),
                        "horodatage": norm_timestamp(r[5]),
                        "statut_validation": str(r[6]),
                    }
                )

    return detections_by_full_sig, existing_preuves_by_det


# ---------------------------------------------------------------------------
# 2. Validation et opérations unitaires (formulaires manuels)
# ---------------------------------------------------------------------------
def _validate_and_normalize_entity_values(
    spec: TableSpec,
    values: Mapping[str, Any],
) -> dict[str, Any]:
    """Valide et normalise un dictionnaire de colonnes DB pour une entité à clé unique."""
    for safe_col in spec.safe_label_cols:
        if safe_col in values:
            validate_safe_label(values.get(safe_col), safe_col)
    if spec.table_name == "vulnerabilite" and "reference_cve" in values:
        validate_safe_label(values.get("reference_cve"), "reference_cve")

    nullable_db_cols: set[str] = set()
    if spec.table_name == "benchmark":
        nullable_db_cols.add("version")
    elif spec.table_name == "vulnerabilite":
        nullable_db_cols.add("reference_cve")
    elif spec.table_name == "execution":
        nullable_db_cols.update(
            {
                "date_heure_fin",
                "tokens_input_hors_cache",
                "tokens_output",
                "tokens_lecture_cache",
            }
        )

    normalized: dict[str, Any] = {}
    for col in spec.db_cols:
        val = normalize_column_value(col, values.get(col))
        if val is None and col not in nullable_db_cols:
            raise UnitImportError(f"Champ obligatoire '{col}' vide ou manquant.")
        normalized[col] = val

    for check_col, allowed_vals in spec.check_values.items():
        val = normalized.get(check_col)
        if val is not None and val not in allowed_vals:
            raise UnitImportError(
                f"Champ '{check_col}' : valeur invalide ({val!r}). "
                f"Valeurs autorisées : {', '.join(allowed_vals)}."
            )

    if spec.table_name == "execution":
        validate_execution_business_rules(normalized)

    return normalized


def inspect_single_entity(
    table_name: str,
    values: Mapping[str, Any],
) -> UnitRowPlan:
    """Compare un enregistrement issu d'un formulaire manuel contre PostgreSQL (INSERT / identique / UPDATE).

    Utilise IS NOT DISTINCT FROM sur la clé naturelle (SQL-6) et normalise les types (SQL-4).
    """
    spec = _get_table_spec(table_name)
    clean_values = _validate_and_normalize_entity_values(spec, values)
    natural_key = tuple(clean_values[col] for col in spec.natural_key_cols)

    select_cols: list[str] = [spec.pk_col]
    for c in spec.db_cols:
        if c not in select_cols:
            select_cols.append(c)

    where_clause = _build_natural_key_where_clause(spec.natural_key_cols)
    query = sql.SQL("SELECT {cols} FROM {table} WHERE {where}").format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in select_cols),
        table=sql.Identifier(spec.table_name),
        where=where_clause,
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            if spec.table_name == "occurrence_attendue":
                cur.execute(
                    "SELECT 1 FROM scenario WHERE id_scenario = %s;",
                    (int(clean_values["id_scenario"]),),
                )
                if cur.fetchone() is None:
                    raise UnitImportError(
                        "Scénario introuvable en base. Ajoutez-le d'abord dans la table Scénario."
                    )
                cur.execute(
                    "SELECT 1 FROM vulnerabilite WHERE id_vuln = %s;",
                    (int(clean_values["id_vuln"]),),
                )
                if cur.fetchone() is None:
                    raise UnitImportError(
                        "Vulnérabilité introuvable en base. Elle doit d'abord être ajoutée dans la table Vulnérabilité."
                    )
            cur.execute(query, natural_key)
            existing_tuple = cur.fetchone()

    if existing_tuple is None:
        return UnitRowPlan(
            row_number=1,
            natural_key=natural_key,
            resolved_values=clean_values,
            action="insert",
        )

    existing_row = dict(zip(select_cols, existing_tuple))
    db_pk_val = existing_row[spec.pk_col]

    diffs: list[FieldDiff] = []
    snapshot_vals: list[Any] = []
    for mut_col in spec.mutable_cols:
        old_val = normalize_column_value(mut_col, existing_row.get(mut_col))
        new_val = normalize_column_value(mut_col, clean_values.get(mut_col))
        snapshot_vals.append(old_val)
        if old_val != new_val:
            diffs.append(FieldDiff(column=mut_col, old_value=old_val, new_value=new_val))

    db_snapshot_tuple = tuple(snapshot_vals)

    if not diffs:
        return UnitRowPlan(
            row_number=1,
            natural_key=natural_key,
            resolved_values=clean_values,
            action="skip_identical",
            db_pk=db_pk_val,
            db_snapshot_tuple=db_snapshot_tuple,
        )

    warnings: list[str] = []
    if spec.table_name == "modele" and any(d.column == "editeur" for d in diffs):
        warnings.append(MET1_EDITEUR_WARNING)

    return UnitRowPlan(
        row_number=1,
        natural_key=natural_key,
        resolved_values=clean_values,
        action="update",
        diffs=diffs,
        db_pk=db_pk_val,
        db_snapshot_tuple=db_snapshot_tuple,
        warnings=warnings,
    )


def _validate_child_entity_values(
    table_name: str,
    values: Mapping[str, Any],
) -> dict[str, Any]:
    """Valide et normalise un enregistrement unitaire pour detection ou preuve."""
    if table_name == "detection":
        emp = blank_to_none(values.get("emplacement_signale"))
        sev = blank_to_none(values.get("severite_estimee"))
        prob = blank_to_none(values.get("probleme_signale"))
        id_exec = normalize_column_value("id_execution", values.get("id_execution"))
        id_occ = normalize_column_value("id_occurrence", values.get("id_occurrence"))
        if emp is None:
            raise UnitImportError("Champ 'emplacement_signale' obligatoire.")
        if sev not in ("faible", "moyenne", "haute", "critique"):
            raise UnitImportError(f"Champ 'severite_estimee' invalide ({sev!r}).")
        if prob is None:
            raise UnitImportError("Champ 'probleme_signale' obligatoire.")
        if id_exec is None:
            raise UnitImportError("Champ 'id_execution' obligatoire.")
        return {
            "emplacement_signale": emp,
            "severite_estimee": sev,
            "probleme_signale": prob,
            "id_execution": id_exec,
            "id_occurrence": id_occ,
        }

    if table_name == "preuve":
        outil = blank_to_none(values.get("outil"))
        cmd = blank_to_none(values.get("commande"))
        res = blank_to_none(values.get("resultat"))
        horo = normalize_column_value("horodatage", values.get("horodatage"))
        statut = blank_to_none(values.get("statut_validation")) or "non_verifiee"
        id_det = normalize_column_value("id_detection", values.get("id_detection"))
        if outil is None:
            raise UnitImportError("Champ 'outil' obligatoire.")
        if cmd is None:
            raise UnitImportError("Champ 'commande' obligatoire.")
        if res is None:
            raise UnitImportError("Champ 'resultat' obligatoire.")
        if horo is None:
            raise UnitImportError("Champ 'horodatage' obligatoire.")
        if statut not in ("acceptee", "rejetee", "non_verifiee"):
            raise UnitImportError(f"Champ 'statut_validation' invalide ({statut!r}).")
        if id_det is None:
            raise UnitImportError("Champ 'id_detection' obligatoire.")
        return {
            "outil": outil,
            "commande": cmd,
            "resultat": res,
            "horodatage": horo,
            "statut_validation": statut,
            "id_detection": id_det,
        }

    raise UnitImportError(f"Table enfant inconnue : {table_name!r}.")


def insert_single_entity(
    table_name: str,
    values: Mapping[str, Any],
    *,
    extra_scenario_ids: Iterable[int] | None = None,
    extra_benchmark_ids: Iterable[int] | None = None,
) -> int | tuple[int, int]:
    """Insère un enregistrement unitaire de façon paramétrée (SEC-3) et gère les liaisons N:N additives (ST-4)."""
    if table_name in TABLE_SPECS:
        spec = TABLE_SPECS[table_name]
        clean_values = _validate_and_normalize_entity_values(spec, values)
        cols = spec.db_cols
        pk_col = spec.pk_col
    elif table_name in _CHILD_TABLE_COLS:
        clean_values = _validate_child_entity_values(table_name, values)
        cols = _CHILD_TABLE_COLS[table_name]
        pk_col = _CHILD_PK_COL[table_name]
    else:
        raise UnitImportError(f"Table non autorisée pour insert_single_entity : {table_name!r}.")

    insert_query = sql.SQL(
        "INSERT INTO {table} ({cols}) VALUES ({vals}) RETURNING {pk}"
    ).format(
        table=sql.Identifier(table_name),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
        pk=sql.Identifier(pk_col),
    )
    params = tuple(clean_values[c] for c in cols)

    with db_transaction() as conn:
        with conn.cursor() as cur:
            if table_name == "occurrence_attendue":
                cur.execute(
                    "SELECT 1 FROM scenario WHERE id_scenario = %s;",
                    (int(clean_values["id_scenario"]),),
                )
                if cur.fetchone() is None:
                    raise UnitImportError(
                        "Scénario introuvable en base. Ajoutez-le d'abord dans la table Scénario."
                    )
                cur.execute(
                    "SELECT 1 FROM vulnerabilite WHERE id_vuln = %s;",
                    (int(clean_values["id_vuln"]),),
                )
                if cur.fetchone() is None:
                    raise UnitImportError(
                        "Vulnérabilité introuvable en base. Elle doit d'abord être ajoutée dans la table Vulnérabilité."
                    )
            cur.execute(insert_query, params)
            returned = cur.fetchone()
            new_id = int(returned[0]) if returned else 0

            # ST-4 : rattachement N:N strictement additif en lot (INSERT ... ON CONFLICT DO NOTHING)
            link_pairs: list[tuple[int, int]] = []
            if table_name == "benchmark" and extra_scenario_ids:
                link_pairs = [(new_id, int(scen_id)) for scen_id in extra_scenario_ids]
            elif table_name == "scenario" and extra_benchmark_ids:
                link_pairs = [(int(bench_id), new_id) for bench_id in extra_benchmark_ids]

            if link_pairs:
                cur.executemany(
                    """
                    INSERT INTO benchmark_scenario (id_benchmark, id_scenario)
                    VALUES (%s, %s)
                    ON CONFLICT (id_benchmark, id_scenario) DO NOTHING;
                    """,
                    link_pairs,
                )

    affected: list[str] = [table_name]
    if link_pairs:
        affected.append("benchmark_scenario")
    clear_data_caches(affected)
    if table_name == "benchmark_scenario":
        return (int(clean_values["id_benchmark"]), int(clean_values["id_scenario"]))
    return new_id


def add_benchmark_scenario_links(pairs: Iterable[tuple[int, int]]) -> int:
    """Insère un lot de liaisons N:N benchmark_scenario en 1 transaction (ST-4, Opt. 3) et retourne le nombre ajouté."""
    unique_pairs: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for bid, sid in pairs:
        pair = (int(bid), int(sid))
        if pair not in seen:
            seen.add(pair)
            unique_pairs.append(pair)
    if not unique_pairs:
        return 0

    bench_ids = sorted({b for b, _ in unique_pairs})
    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id_benchmark, id_scenario
                FROM benchmark_scenario
                WHERE id_benchmark = ANY(%s);
                """,
                (bench_ids,),
            )
            existing_pairs = {(int(r[0]), int(r[1])) for r in cur.fetchall()}
            new_pairs = [p for p in unique_pairs if p not in existing_pairs]
            if new_pairs:
                cur.executemany(
                    """
                    INSERT INTO benchmark_scenario (id_benchmark, id_scenario)
                    VALUES (%s, %s)
                    ON CONFLICT (id_benchmark, id_scenario) DO NOTHING;
                    """,
                    new_pairs,
                )

    if new_pairs:
        clear_data_caches(("benchmark_scenario",))
    return len(new_pairs)


def update_single_entity_optimistic(
    table_name: str,
    db_pk: int,
    diffs: list[FieldDiff],
    expected_snapshot: tuple[Any, ...],
    mutable_cols: tuple[str, ...] | None = None,
) -> None:
    """Met à jour uniquement les colonnes modifiées après verrouillage optimiste SELECT ... FOR UPDATE (CONC-1, SQL-1)."""
    spec = _get_table_spec(table_name)
    if not diffs:
        return

    target_mutable_cols = mutable_cols if mutable_cols is not None else spec.mutable_cols
    if not target_mutable_cols:
        raise UnitImportError(f"La table '{table_name}' ne possède aucune colonne mutable.")

    # SQL-1 & SEC-3 : interdire formellement de modifier toute colonne hors mutable_cols (dont natural_key_cols)
    for d in diffs:
        if d.column in spec.natural_key_cols or d.column not in spec.mutable_cols:
            raise UnitImportError(
                f"Modification interdite de la colonne clé ou non mutable '{d.column}' sur '{table_name}' (SQL-1)."
            )

    lock_query = sql.SQL(
        "SELECT {cols} FROM {table} WHERE {pk} = %s FOR UPDATE"
    ).format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in target_mutable_cols),
        table=sql.Identifier(spec.table_name),
        pk=sql.Identifier(spec.pk_col),
    )

    norm_expected = tuple(
        normalize_column_value(col, val)
        for col, val in zip(target_mutable_cols, expected_snapshot)
    )

    set_clauses = [
        sql.SQL("{col} = %s").format(col=sql.Identifier(d.column))
        for d in diffs
    ]
    update_query = sql.SQL("UPDATE {table} SET {sets} WHERE {pk} = %s").format(
        table=sql.Identifier(spec.table_name),
        sets=sql.SQL(", ").join(set_clauses),
        pk=sql.Identifier(spec.pk_col),
    )
    update_params = (
        *[normalize_column_value(d.column, d.new_value) for d in diffs],
        int(db_pk),
    )

    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(lock_query, (int(db_pk),))
            current_row = cur.fetchone()
            if current_row is None:
                raise ConcurrencyConflictError(
                    f"L'enregistrement #{db_pk} de '{table_name}' a été supprimé depuis la pré-analyse (CONC-1)."
                )
            norm_current = tuple(
                normalize_column_value(col, val)
                for col, val in zip(target_mutable_cols, current_row)
            )
            if norm_current != norm_expected:
                raise ConcurrencyConflictError(
                    "Les données en base ont été modifiées depuis la pré-analyse (CONC-1)."
                )
            cur.execute(update_query, update_params)

    clear_data_caches((table_name,))


def sync_benchmark_scenarios(
    id_benchmark: int,
    target_scenario_ids: Iterable[int],
) -> tuple[int, int]:
    """Synchronise la liste complète des scénarios d'un benchmark en lot (ST-4, Opt. 3)."""
    bench_id = int(id_benchmark)
    target_set = {int(sid) for sid in target_scenario_ids}

    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_benchmark FROM benchmark WHERE id_benchmark = %s FOR UPDATE;",
                (bench_id,),
            )
            if cur.fetchone() is None:
                raise ConcurrencyConflictError(
                    f"Le benchmark #{bench_id} n'existe plus en base."
                )

            cur.execute(
                "SELECT id_scenario FROM benchmark_scenario WHERE id_benchmark = %s;",
                (bench_id,),
            )
            current_set = {int(r[0]) for r in cur.fetchall()}

            to_add = sorted(target_set - current_set)
            to_remove = sorted(current_set - target_set)

            if to_add:
                cur.executemany(
                    """
                    INSERT INTO benchmark_scenario (id_benchmark, id_scenario)
                    VALUES (%s, %s)
                    ON CONFLICT (id_benchmark, id_scenario) DO NOTHING;
                    """,
                    [(bench_id, sid) for sid in to_add],
                )

            if to_remove:
                cur.execute(
                    """
                    DELETE FROM benchmark_scenario
                    WHERE id_benchmark = %s AND id_scenario = ANY(%s);
                    """,
                    (bench_id, to_remove),
                )

    clear_data_caches(("benchmark_scenario",))
    return (len(to_add), len(to_remove))


# ---------------------------------------------------------------------------
# 3. Exécution atomique d'un plan CSV unitaire (CONC-1, SQL-2, SQL-6, SEC-3)
# ---------------------------------------------------------------------------
def execute_unit_batch_plan(
    plan: PreAnalysisPlan,
    selected_update_keys: set[tuple[Any, ...]] | None = None,
) -> dict[str, int]:
    """Exécute un PreAnalysisPlan dans une transaction atomique unique en lot (CONC-1, Opt. 3)."""
    if plan.has_blocking_issues:
        raise UnitImportError(
            "Exécution refusée : le plan de pré-analyse comporte des erreurs ou des parents manquants."
        )

    spec = _get_table_spec(plan.table_name)
    allowed_updates = selected_update_keys if selected_update_keys is not None else set()

    where_nat_key = _build_natural_key_where_clause(spec.natural_key_cols)
    check_exists_query = sql.SQL(
        "SELECT {pk} FROM {table} WHERE {where} FOR UPDATE"
    ).format(
        pk=sql.Identifier(spec.pk_col),
        table=sql.Identifier(spec.table_name),
        where=where_nat_key,
    )

    insert_query = sql.SQL(
        "INSERT INTO {table} ({cols}) VALUES ({vals})"
    ).format(
        table=sql.Identifier(spec.table_name),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in spec.db_cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(spec.db_cols)),
    )

    inserted = 0
    updated = 0
    skipped = len(plan.identical_skipped)

    # Validation préalable des lignes Panier 3 sélectionnées (SQL-1 / SEC-3)
    rows_to_update: list[UnitRowPlan] = []
    for row_plan in plan.modified_to_confirm:
        if row_plan.natural_key not in allowed_updates or not row_plan.diffs:
            skipped += 1
            continue
        if not spec.mutable_cols or row_plan.db_pk is None:
            raise UnitImportError(
                f"Impossible de mettre à jour '{spec.table_name}' (table non mutable ou PK absente)."
            )
        for d in row_plan.diffs:
            if d.column in spec.natural_key_cols or d.column not in spec.mutable_cols:
                raise UnitImportError(
                    f"Modification interdite de la colonne '{d.column}' sur '{spec.table_name}' (SQL-1)."
                )
        rows_to_update.append(row_plan)

    with db_transaction() as conn:
        with conn.cursor() as cur:
            # 1. Traitement du Panier 1 (INSERT) avec vérification anti-TOCTOU (CONC-1, SQL-6)
            if plan.to_insert:
                if len(plan.to_insert) == 1:
                    rp = plan.to_insert[0]
                    nat_key_params = tuple(
                        normalize_column_value(col, rp.resolved_values[col])
                        for col in spec.natural_key_cols
                    )
                    cur.execute(check_exists_query, nat_key_params)
                    if cur.fetchone() is not None:
                        raise ConcurrencyConflictError(
                            f"Conflit de concurrence (CONC-1) : la clé {rp.natural_key!r} "
                            "a été insérée en base par une autre session depuis la pré-analyse."
                        )
                elif hasattr(conn, "pipeline") and psycopg.Pipeline.is_supported():
                    check_cursors: list[tuple[UnitRowPlan, Any]] = []
                    try:
                        with conn.pipeline() as pipe:
                            for rp in plan.to_insert:
                                nat_key_params = tuple(
                                    normalize_column_value(col, rp.resolved_values[col])
                                    for col in spec.natural_key_cols
                                )
                                c_chk = conn.cursor()
                                c_chk.execute(check_exists_query, nat_key_params)
                                check_cursors.append((rp, c_chk))
                            pipe.sync()
                            for rp, c_chk in check_cursors:
                                if c_chk.fetchone() is not None:
                                    raise ConcurrencyConflictError(
                                        f"Conflit de concurrence (CONC-1) : la clé {rp.natural_key!r} "
                                        "a été insérée en base par une autre session depuis la pré-analyse."
                                    )
                    finally:
                        for _, c_chk in check_cursors:
                            try:
                                c_chk.close()
                            except Exception:
                                pass
                else:
                    for rp in plan.to_insert:
                        nat_key_params = tuple(
                            normalize_column_value(col, rp.resolved_values[col])
                            for col in spec.natural_key_cols
                        )
                        cur.execute(check_exists_query, nat_key_params)
                        if cur.fetchone() is not None:
                            raise ConcurrencyConflictError(
                                f"Conflit de concurrence (CONC-1) : la clé {rp.natural_key!r} "
                                "a été insérée en base par une autre session depuis la pré-analyse."
                            )

                ins_params_list = [
                    tuple(
                        normalize_column_value(col, rp.resolved_values[col])
                        for col in spec.db_cols
                    )
                    for rp in plan.to_insert
                ]
                cur.executemany(insert_query, ins_params_list)
                inserted = len(ins_params_list)

            # 2. Traitement du Panier 3 (UPDATE partiel en lot avec verrouillage optimiste, CONC-1)
            if rows_to_update:
                target_pks = sorted({int(rp.db_pk) for rp in rows_to_update})  # type: ignore[arg-type]
                lock_batch_query = sql.SQL(
                    "SELECT {pk}, {cols} FROM {table} WHERE {pk} = ANY(%s) ORDER BY {pk} FOR UPDATE"
                ).format(
                    pk=sql.Identifier(spec.pk_col),
                    cols=sql.SQL(", ").join(sql.Identifier(c) for c in spec.mutable_cols),
                    table=sql.Identifier(spec.table_name),
                )
                cur.execute(lock_batch_query, (target_pks,))
                current_by_pk: dict[int, tuple[Any, ...]] = {
                    int(r[0]): tuple(r[1:]) for r in cur.fetchall()
                }

                # Vérification stricte de chaque snapshot (CONC-1, SQL-4) avant toute écriture
                grouped_updates: dict[tuple[str, ...], list[tuple[Any, ...]]] = {}
                for row_plan in rows_to_update:
                    pk_int = int(row_plan.db_pk)  # type: ignore[arg-type]
                    current_row = current_by_pk.get(pk_int)
                    if current_row is None:
                        raise ConcurrencyConflictError(
                            f"Conflit de concurrence (CONC-1) : la ligne {row_plan.natural_key!r} "
                            "a été supprimée depuis la pré-analyse."
                        )

                    norm_current = tuple(
                        normalize_column_value(col, val)
                        for col, val in zip(spec.mutable_cols, current_row)
                    )
                    norm_expected = tuple(
                        normalize_column_value(col, val)
                        for col, val in zip(spec.mutable_cols, row_plan.db_snapshot_tuple or ())
                    )
                    if norm_current != norm_expected:
                        raise ConcurrencyConflictError(
                            f"Conflit de concurrence (CONC-1) : la ligne {row_plan.natural_key!r} "
                            "a été modifiée en base depuis la pré-analyse."
                        )

                    cols_sig = tuple(d.column for d in row_plan.diffs)
                    upd_params = (
                        *[normalize_column_value(d.column, d.new_value) for d in row_plan.diffs],
                        pk_int,
                    )
                    grouped_updates.setdefault(cols_sig, []).append(upd_params)

                for cols_sig, params_batch in grouped_updates.items():
                    set_clauses = [
                        sql.SQL("{col} = %s").format(col=sql.Identifier(col))
                        for col in cols_sig
                    ]
                    update_query = sql.SQL(
                        "UPDATE {table} SET {sets} WHERE {pk} = %s"
                    ).format(
                        table=sql.Identifier(spec.table_name),
                        sets=sql.SQL(", ").join(set_clauses),
                        pk=sql.Identifier(spec.pk_col),
                    )
                    cur.executemany(update_query, params_batch)
                    updated += len(params_batch)

    clear_data_caches((spec.table_name,))
    return {"inserted": inserted, "updated": updated, "skipped": skipped}


def _extract_child_batch_rows(
    table_name: str,
    parent_fk_col: str,
    parent_id: int,
    plan_rows: PreAnalysisPlan | Iterable[UnitRowPlan | Mapping[str, Any]],
    mode: Literal["replace", "append_new"],
) -> tuple[list[dict[str, Any]], int]:
    """Extrait les dictionnaires de lignes à insérer et le compteur de lignes ignorées selon le mode SQL-2."""
    if mode not in ("replace", "append_new"):
        raise UnitImportError(f"Mode d'import invalide : {mode!r} (attendu : 'replace' ou 'append_new').")

    rows_to_insert: list[dict[str, Any]] = []
    skipped_count = 0

    if isinstance(plan_rows, PreAnalysisPlan):
        if plan_rows.has_blocking_issues:
            raise UnitImportError("Impossible d'exécuter un plan contenant des erreurs.")
        if mode == "replace":
            source_plans = (
                plan_rows.all_valid_rows
                if plan_rows.all_valid_rows
                else (plan_rows.to_insert + plan_rows.identical_skipped)
            )
            for rp in source_plans:
                vals = dict(rp.resolved_values)
                vals[parent_fk_col] = parent_id
                rows_to_insert.append(_validate_child_entity_values(table_name, vals))
        else:
            skipped_count = len(plan_rows.identical_skipped)
            for rp in plan_rows.to_insert:
                vals = dict(rp.resolved_values)
                vals[parent_fk_col] = parent_id
                rows_to_insert.append(_validate_child_entity_values(table_name, vals))
        return rows_to_insert, skipped_count

    for item in plan_rows:
        if isinstance(item, UnitRowPlan):
            if mode == "append_new" and item.action == "skip_identical":
                skipped_count += 1
                continue
            vals = dict(item.resolved_values)
            vals[parent_fk_col] = parent_id
            rows_to_insert.append(_validate_child_entity_values(table_name, vals))
        elif isinstance(item, Mapping):
            if mode == "append_new" and (
                item.get("action") == "skip_identical" or item.get("is_duplicate") is True
            ):
                skipped_count += 1
                continue
            vals = dict(item.get("resolved_values", item))
            vals[parent_fk_col] = parent_id
            rows_to_insert.append(_validate_child_entity_values(table_name, vals))
        else:
            raise UnitImportError(f"Format de ligne invalide pour {table_name} : {item!r}.")

    return rows_to_insert, skipped_count


def execute_detection_batch_import(
    id_execution: int,
    plan_rows: PreAnalysisPlan | Iterable[UnitRowPlan | Mapping[str, Any]],
    mode: Literal["replace", "append_new"],
) -> dict[str, int]:
    """Importe un lot de détections pour une exécution en mode 'replace' (Mode A) ou 'append_new' (Mode B, SQL-2)."""
    exec_id = int(id_execution)
    rows_to_insert, skipped = _extract_child_batch_rows(
        "detection", "id_execution", exec_id, plan_rows, mode
    )
    cols = _CHILD_TABLE_COLS["detection"]
    insert_query = sql.SQL("INSERT INTO {table} ({cols}) VALUES ({vals})").format(
        table=sql.Identifier("detection"),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
    )

    deleted = 0
    inserted = 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_execution FROM execution WHERE id_execution = %s FOR UPDATE;",
                (exec_id,),
            )
            if cur.fetchone() is None:
                raise ConcurrencyConflictError(
                    f"L'exécution #{exec_id} n'existe plus en base (CONC-1)."
                )

            if mode == "replace":
                cur.execute(
                    "DELETE FROM detection WHERE id_execution = %s;",
                    (exec_id,),
                )
                rc = getattr(cur, "rowcount", 0)
                deleted = int(rc) if isinstance(rc, int) and rc > 0 else 0

            if rows_to_insert:
                cur.executemany(
                    insert_query,
                    [tuple(r[c] for c in cols) for r in rows_to_insert],
                )
                inserted = len(rows_to_insert)

    clear_data_caches(("detection", "preuve") if mode == "replace" else ("detection",))
    return {"inserted": inserted, "deleted": deleted, "skipped": skipped}


def execute_preuve_batch_import(
    id_detection: int,
    plan_rows: PreAnalysisPlan | Iterable[UnitRowPlan | Mapping[str, Any]],
    mode: Literal["replace", "append_new"],
) -> dict[str, int]:
    """Importe un lot de preuves pour une détection en mode 'replace' (Mode A) ou 'append_new' (Mode B, SQL-2)."""
    det_id = int(id_detection)
    rows_to_insert, skipped = _extract_child_batch_rows(
        "preuve", "id_detection", det_id, plan_rows, mode
    )
    cols = _CHILD_TABLE_COLS["preuve"]
    insert_query = sql.SQL("INSERT INTO {table} ({cols}) VALUES ({vals})").format(
        table=sql.Identifier("preuve"),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
    )

    deleted = 0
    inserted = 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id_detection FROM detection WHERE id_detection = %s FOR UPDATE;",
                (det_id,),
            )
            if cur.fetchone() is None:
                raise ConcurrencyConflictError(
                    f"La détection #{det_id} n'existe plus en base (CONC-1)."
                )

            if mode == "replace":
                cur.execute(
                    "DELETE FROM preuve WHERE id_detection = %s;",
                    (det_id,),
                )
                rc = getattr(cur, "rowcount", 0)
                deleted = int(rc) if isinstance(rc, int) and rc > 0 else 0

            if rows_to_insert:
                cur.executemany(
                    insert_query,
                    [tuple(r[c] for c in cols) for r in rows_to_insert],
                )
                inserted = len(rows_to_insert)

    clear_data_caches(("preuve",))
    return {"inserted": inserted, "deleted": deleted, "skipped": skipped}


# ---------------------------------------------------------------------------
# 4. Dropdowns complémentaires et suppression sécurisée avec analyse d'impact
# ---------------------------------------------------------------------------
@register_table_cache(("benchmark", "scenario", "benchmark_scenario"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_benchmark_scenarios() -> list[dict[str, Any]]:
    """Charge les associations N:N benchmark <-> scenario avec labels riches."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    bs.id_benchmark,
                    bs.id_scenario,
                    b.nom AS nom_benchmark,
                    b.version AS version_benchmark,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario
                FROM benchmark_scenario bs
                JOIN benchmark b ON b.id_benchmark = bs.id_benchmark
                JOIN scenario s ON s.id_scenario = bs.id_scenario
                ORDER BY b.nom ASC, b.version ASC NULLS FIRST, s.nom ASC, s.version ASC;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        b_id = int(r[0])
        s_id = int(r[1])
        b_nom = str(r[2])
        b_ver = blank_to_none(r[3])
        b_ver_lbl = f"v{b_ver}" if b_ver is not None else "sans version"
        s_nom = str(r[4])
        s_ver = str(r[5])
        items.append(
            {
                "id_benchmark": b_id,
                "id_scenario": s_id,
                "pk": (b_id, s_id),
                "nom_benchmark": b_nom,
                "version_benchmark": b_ver,
                "nom_scenario": s_nom,
                "version_scenario": s_ver,
                "label": f"B#{b_id} <-> S#{s_id} | {b_nom} ({b_ver_lbl}) <-> {s_nom} (v{s_ver})",
            }
        )
    return items


@register_table_cache(("scenario", "vulnerabilite", "occurrence_attendue", "detection"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_occurrences() -> list[dict[str, Any]]:
    """Charge les occurrences attendues avec scénario, vulnérabilité et nombre de détections liées."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    oa.id_occurrence,
                    oa.id_scenario,
                    oa.id_vuln,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario,
                    v.nom AS nom_vulnerabilite,
                    v.severite,
                    oa.emplacement_libelle,
                    COUNT(d.id_detection) AS nb_detections_liees
                FROM occurrence_attendue oa
                JOIN scenario s ON s.id_scenario = oa.id_scenario
                JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
                LEFT JOIN detection d ON d.id_occurrence = oa.id_occurrence
                GROUP BY
                    oa.id_occurrence, oa.id_scenario, oa.id_vuln,
                    s.nom, s.version, v.nom, v.severite, oa.emplacement_libelle
                ORDER BY s.nom ASC, s.version ASC, oa.emplacement_libelle ASC, v.nom ASC;
                """
            )
            rows = cur.fetchall()

    return [
        {
            "id_occurrence": int(r[0]),
            "id_scenario": int(r[1]),
            "id_vuln": int(r[2]),
            "nom_scenario": str(r[3]),
            "version_scenario": str(r[4]),
            "nom_vulnerabilite": str(r[5]),
            "severite": str(r[6]),
            "emplacement_libelle": str(r[7]),
            "nb_detections_liees": int(r[8]),
            "label": f"#{r[0]} | {r[3]} (v{r[4]}) | {r[5]} [{r[6]}] | {r[7]} ({int(r[8])} dét. liées)",
        }
        for r in rows
    ]


@register_table_cache(("preuve",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_preuves_for_detection(id_detection: int) -> list[dict[str, Any]]:
    """Charge les preuves d'une détection avec label riche incluant #id_preuve, outil, statut et horodatage."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id_preuve,
                    id_detection,
                    outil,
                    commande,
                    resultat,
                    horodatage,
                    statut_validation
                FROM preuve
                WHERE id_detection = %s
                ORDER BY id_preuve ASC;
                """,
                (int(id_detection),),
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        horo = norm_timestamp(r[5])
        horo_short = horo.strftime("%Y-%m-%d %H:%M") if horo else str(r[5])
        cmd = str(r[3])
        cmd_short = cmd if len(cmd) <= 55 else cmd[:52] + "..."
        items.append(
            {
                "id_preuve": int(r[0]),
                "id_detection": int(r[1]),
                "outil": str(r[2]),
                "commande": cmd,
                "resultat": str(r[4]),
                "horodatage": horo,
                "statut_validation": str(r[6]),
                "label": f"#{r[0]} | {r[2]} [{r[6]}] | {horo_short} | {cmd_short}",
            }
        )
    return items


# Liste blanche stricte des 9 tables autorisées pour la suppression (SEC-3)
_DELETE_TABLE_PK_COLS: dict[str, tuple[str, ...]] = {
    "modele": ("id_modele",),
    "benchmark": ("id_benchmark",),
    "scenario": ("id_scenario",),
    "benchmark_scenario": ("id_benchmark", "id_scenario"),
    "vulnerabilite": ("id_vuln",),
    "occurrence_attendue": ("id_occurrence",),
    "execution": ("id_execution",),
    "detection": ("id_detection",),
    "preuve": ("id_preuve",),
}

# Tables à invalider dans clear_data_caches après suppression sur une table cible
_DELETE_AFFECTED_TABLES: dict[str, tuple[str, ...]] = {
    "modele": ("modele", "execution", "detection", "preuve"),
    "benchmark": ("benchmark", "benchmark_scenario"),
    "scenario": ("scenario", "benchmark_scenario", "occurrence_attendue", "execution", "detection", "preuve"),
    "benchmark_scenario": ("benchmark_scenario",),
    "vulnerabilite": ("vulnerabilite", "occurrence_attendue", "detection"),
    "occurrence_attendue": ("occurrence_attendue", "detection"),
    "execution": ("execution", "detection", "preuve"),
    "detection": ("detection", "preuve"),
    "preuve": ("preuve",),
}


@dataclass
class DeleteImpactPlan:
    """Plan d'analyse d'impact préalable à la suppression d'une ligne (RESTRICT / CASCADE / SET NULL)."""

    exists: bool
    target_label: str
    is_blocked: bool
    blocking_reasons: list[str]
    cascade_counts: dict[str, int]
    set_null_counts: dict[str, int]
    affected_tables: tuple[str, ...]
    impact_signature: tuple[Any, ...]
    table_name: str = ""
    target_pk: int | tuple[int, int] = 0
    extra_info: dict[str, Any] = field(default_factory=dict)

    @property
    def total_cascade_rows(self) -> int:
        """Nombre total de lignes enfants supprimées en cascade."""
        return sum(int(v) for v in self.cascade_counts.values())

    @property
    def total_set_null_rows(self) -> int:
        """Nombre total de lignes détachées via ON DELETE SET NULL."""
        return sum(int(v) for v in self.set_null_counts.values())

    @property
    def total_dependent_rows(self) -> int:
        """Nombre total de lignes dépendantes touchées (CASCADE + SET NULL)."""
        return self.total_cascade_rows + self.total_set_null_rows


def _normalize_delete_target(
    table_name: str,
    target_pk: int | tuple[int, int],
) -> tuple[tuple[str, ...], int | tuple[int, int], tuple[int, ...]]:
    """Valide la table sur liste blanche (SEC-3) et normalise la clé primaire cible."""
    pk_cols = _DELETE_TABLE_PK_COLS.get(table_name)
    if pk_cols is None:
        raise UnitImportError(
            f"Table non autorisée pour la suppression : {table_name!r} (SEC-3)."
        )

    if len(pk_cols) == 2:
        if not isinstance(target_pk, (tuple, list)) or len(target_pk) != 2:
            raise UnitImportError(
                f"Clé primaire composite (id_benchmark, id_scenario) attendue pour '{table_name}', reçu {target_pk!r}."
            )
        raw_a, raw_b = target_pk
        if isinstance(raw_a, bool) or isinstance(raw_b, bool):
            raise UnitImportError("Booléen non autorisé pour une clé primaire.")
        try:
            norm_pair = (int(raw_a), int(raw_b))
        except (TypeError, ValueError) as exc:
            raise UnitImportError(
                f"Clé primaire composite invalide pour '{table_name}' : {target_pk!r}."
            ) from exc
        return pk_cols, norm_pair, norm_pair

    if isinstance(target_pk, (bool, tuple, list, dict)):
        raise UnitImportError(
            f"Clé primaire entière attendue pour '{table_name}', reçu {target_pk!r}."
        )
    try:
        pk_int = int(target_pk)
    except (TypeError, ValueError) as exc:
        raise UnitImportError(
            f"Clé primaire invalide pour '{table_name}' : {target_pk!r}."
        ) from exc
    return pk_cols, pk_int, (pk_int,)


def _build_pk_where_clause(pk_cols: tuple[str, ...]) -> sql.Composed:
    """Construit une clause WHERE paramétrée sur la clé primaire avec psycopg.sql.Identifier."""
    parts = [
        sql.SQL("{col} = %s").format(col=sql.Identifier(col))
        for col in pk_cols
    ]
    return sql.SQL(" AND ").join(parts)


def _fetch_delete_target_label(
    cur: psycopg.Cursor[Any],
    table_name: str,
    norm_pk: int | tuple[int, int],
) -> str | None:
    """Lit la ligne cible en base et construit un libellé riche, ou None si absente."""
    if table_name == "modele":
        cur.execute(
            "SELECT id_modele, nom_modele, version, editeur, mode_utilisation FROM modele WHERE id_modele = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} {row[2]} ({row[3]}, {row[4]})" if row else None

    if table_name == "benchmark":
        cur.execute(
            "SELECT id_benchmark, nom, version FROM benchmark WHERE id_benchmark = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        ver = blank_to_none(row[2])
        ver_lbl = f"v{ver}" if ver is not None else "sans version"
        return f"#{row[0]} | {row[1]} ({ver_lbl})"

    if table_name == "scenario":
        cur.execute(
            "SELECT id_scenario, nom, version, difficulte FROM scenario WHERE id_scenario = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} (v{row[2]}, {row[3]})" if row else None

    if table_name == "benchmark_scenario":
        id_b, id_s = norm_pk  # type: ignore[misc]
        cur.execute(
            """
            SELECT bs.id_benchmark, bs.id_scenario, b.nom, b.version, s.nom, s.version
            FROM benchmark_scenario bs
            JOIN benchmark b ON b.id_benchmark = bs.id_benchmark
            JOIN scenario s ON s.id_scenario = bs.id_scenario
            WHERE bs.id_benchmark = %s AND bs.id_scenario = %s;
            """,
            (id_b, id_s),
        )
        row = cur.fetchone()
        if not row:
            return None
        b_ver = blank_to_none(row[3])
        b_ver_lbl = f"v{b_ver}" if b_ver is not None else "sans version"
        return f"B#{row[0]} <-> S#{row[1]} | {row[2]} ({b_ver_lbl}) <-> {row[4]} (v{row[5]})"

    if table_name == "vulnerabilite":
        cur.execute(
            "SELECT id_vuln, nom, severite, categorie, reference_cve FROM vulnerabilite WHERE id_vuln = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cve = blank_to_none(row[4])
        cve_suffix = f" ({cve})" if cve else ""
        return f"#{row[0]} | {row[1]} [{row[2]}] ({row[3]}){cve_suffix}"

    if table_name == "occurrence_attendue":
        cur.execute(
            """
            SELECT oa.id_occurrence, s.nom, s.version, v.nom, v.severite, oa.emplacement_libelle
            FROM occurrence_attendue oa
            JOIN scenario s ON s.id_scenario = oa.id_scenario
            JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
            WHERE oa.id_occurrence = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} (v{row[2]}) | {row[3]} [{row[4]}] | {row[5]}" if row else None

    if table_name == "execution":
        cur.execute(
            """
            SELECT e.id_execution, m.nom_modele, m.version, s.nom, s.version, e.statut, e.date_heure_debut
            FROM execution e
            JOIN modele m ON m.id_modele = e.id_modele
            JOIN scenario s ON s.id_scenario = e.id_scenario
            WHERE e.id_execution = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        dt_deb = norm_timestamp(row[6])
        dt_short = dt_deb.strftime("%Y-%m-%d %H:%M") if dt_deb else str(row[6])
        return f"{dt_short} | #{row[0]} | {row[1]} {row[2]} [{row[5]}] | {row[3]} (v{row[4]})"

    if table_name == "detection":
        cur.execute(
            """
            SELECT d.id_detection, d.id_execution, d.id_occurrence, d.emplacement_signale, d.severite_estimee, d.probleme_signale
            FROM detection d
            WHERE d.id_detection = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        qualif = "VP" if row[2] is not None else "FP"
        return f"#{row[0]} | Exéc. #{row[1]} | {qualif} [{row[4]}] | {row[3]} : {row[5]}"

    if table_name == "preuve":
        cur.execute(
            """
            SELECT id_preuve, id_detection, outil, statut_validation, horodatage, commande
            FROM preuve
            WHERE id_preuve = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        horo = norm_timestamp(row[4])
        horo_short = horo.strftime("%Y-%m-%d %H:%M") if horo else str(row[4])
        cmd = str(row[5])
        cmd_short = cmd if len(cmd) <= 60 else cmd[:57] + "..."
        return f"#{row[0]} | Dét. #{row[1]} | {row[2]} [{row[3]}] | {horo_short} | {cmd_short}"

    return None


def _compute_delete_impact_with_cursor(
    cur: psycopg.Cursor[Any],
    table_name: str,
    norm_pk: int | tuple[int, int],
    target_label: str,
) -> DeleteImpactPlan:
    """Calcule les blocages RESTRICT, cascades CASCADE et impacts SET NULL via un curseur actif."""
    blocking_reasons: list[str] = []
    restrict_counts: dict[str, int] = {}
    cascade_counts: dict[str, int] = {}
    set_null_counts: dict[str, int] = {}
    extra_info: dict[str, Any] = {}

    if table_name == "modele":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM execution WHERE id_modele = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_modele = %s
                )::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_modele = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["execution"] = int(row[0]) if row else 0
        cascade_counts["detection"] = int(row[1]) if row else 0
        cascade_counts["preuve"] = int(row[2]) if row else 0

    elif table_name == "benchmark":
        cur.execute(
            "SELECT COUNT(*)::INTEGER FROM benchmark_scenario WHERE id_benchmark = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        cascade_counts["benchmark_scenario"] = int(row[0]) if row else 0

    elif table_name == "scenario":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM benchmark_scenario WHERE id_scenario = %s)::INTEGER,
                (SELECT COUNT(*) FROM occurrence_attendue WHERE id_scenario = %s)::INTEGER,
                (SELECT COUNT(*) FROM execution WHERE id_scenario = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_scenario = %s
                )::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_scenario = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["benchmark_scenario"] = int(row[0]) if row else 0
        cascade_counts["occurrence_attendue"] = int(row[1]) if row else 0
        cascade_counts["execution"] = int(row[2]) if row else 0
        cascade_counts["detection"] = int(row[3]) if row else 0
        cascade_counts["preuve"] = int(row[4]) if row else 0

    elif table_name == "vulnerabilite":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM occurrence_attendue WHERE id_vuln = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN occurrence_attendue oa ON oa.id_occurrence = d.id_occurrence
                    WHERE oa.id_vuln = %s
                )::INTEGER,
                (
                    SELECT COUNT(DISTINCT d.id_execution)
                    FROM detection d
                    JOIN occurrence_attendue oa ON oa.id_occurrence = d.id_occurrence
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE oa.id_vuln = %s AND e.statut = 'terminee'
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["occurrence_attendue"] = int(row[0]) if row else 0
        set_null_counts["detection"] = int(row[1]) if row else 0
        extra_info["impacted_completed_executions"] = int(row[2]) if row else 0

    elif table_name == "benchmark_scenario":
        pass

    elif table_name == "occurrence_attendue":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM detection WHERE id_occurrence = %s)::INTEGER,
                (
                    SELECT COUNT(DISTINCT d.id_execution)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE d.id_occurrence = %s AND e.statut = 'terminee'
                )::INTEGER;
            """,
            (norm_pk, norm_pk),
        )
        row = cur.fetchone()
        nb_det = int(row[0]) if row else 0
        nb_exec_term = int(row[1]) if row else 0
        set_null_counts["detection"] = nb_det
        extra_info["impacted_completed_executions"] = nb_exec_term

    elif table_name == "execution":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM detection WHERE id_execution = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    WHERE d.id_execution = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["detection"] = int(row[0]) if row else 0
        cascade_counts["preuve"] = int(row[1]) if row else 0

    elif table_name == "detection":
        cur.execute(
            "SELECT COUNT(*)::INTEGER FROM preuve WHERE id_detection = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        cascade_counts["preuve"] = int(row[0]) if row else 0

    elif table_name == "preuve":
        pass

    is_blocked = len(blocking_reasons) > 0
    affected_tables = _DELETE_AFFECTED_TABLES[table_name]
    impact_signature: tuple[Any, ...] = (
        table_name,
        norm_pk,
        is_blocked,
        tuple(sorted(restrict_counts.items())),
        tuple(sorted(cascade_counts.items())),
        tuple(sorted(set_null_counts.items())),
    )

    return DeleteImpactPlan(
        exists=True,
        target_label=target_label,
        is_blocked=is_blocked,
        blocking_reasons=blocking_reasons,
        cascade_counts=cascade_counts,
        set_null_counts=set_null_counts,
        affected_tables=affected_tables,
        impact_signature=impact_signature,
        table_name=table_name,
        target_pk=norm_pk,
        extra_info=extra_info,
    )


def inspect_delete_impact(
    table_name: str,
    target_pk: int | tuple[int, int],
) -> DeleteImpactPlan:
    """Analyse l'impact SQL exact (RESTRICT / CASCADE / SET NULL) avant suppression d'une ligne cible."""
    _, norm_pk, _ = _normalize_delete_target(table_name, target_pk)
    with get_connection() as conn:
        with conn.cursor() as cur:
            target_label = _fetch_delete_target_label(cur, table_name, norm_pk)
            if target_label is None:
                raise ConcurrencyConflictError(
                    f"L'enregistrement {norm_pk} de la table '{table_name}' est introuvable ou a déjà été supprimé."
                )
            return _compute_delete_impact_with_cursor(cur, table_name, norm_pk, target_label)


def execute_delete_with_guard(
    table_name: str,
    target_pk: int | tuple[int, int],
    expected_impact_signature: tuple[Any, ...],
) -> dict[str, int]:
    """Supprime une ligne dans une transaction atomique après verrouillage FOR UPDATE et contrôle anti-TOCTOU (CONC-1)."""
    pk_cols, norm_pk, pk_params = _normalize_delete_target(table_name, target_pk)
    where_clause = _build_pk_where_clause(pk_cols)

    lock_query = sql.SQL(
        "SELECT {pks} FROM {table} WHERE {where} FOR UPDATE"
    ).format(
        pks=sql.SQL(", ").join(sql.Identifier(c) for c in pk_cols),
        table=sql.Identifier(table_name),
        where=where_clause,
    )
    delete_query = sql.SQL(
        "DELETE FROM {table} WHERE {where}"
    ).format(
        table=sql.Identifier(table_name),
        where=where_clause,
    )

    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(lock_query, pk_params)
            if cur.fetchone() is None:
                raise ConcurrencyConflictError(
                    f"Conflit de concurrence (CONC-1) : l'enregistrement {norm_pk} de '{table_name}' "
                    "a déjà été supprimé par une autre session."
                )

            current_plan = _compute_delete_impact_with_cursor(
                cur,
                table_name,
                norm_pk,
                target_label=str(norm_pk),
            )
            if current_plan.is_blocked:
                raise ConcurrencyConflictError(
                    "Conflit de concurrence (CONC-1) : " + " ".join(current_plan.blocking_reasons)
                )
            if current_plan.impact_signature != expected_impact_signature:
                raise ConcurrencyConflictError(
                    "Conflit de concurrence (CONC-1) : les dépendances associées à cet élément ont changé "
                    "depuis l'aperçu d'impact. L'aperçu a été actualisé pour éviter toute suppression imprévue."
                )

            if table_name == "modele" and current_plan.cascade_counts.get("execution", 0) > 0:
                cascade_exec_delete = sql.SQL(
                    "DELETE FROM {exec_table} WHERE {fk_col} = %s"
                ).format(
                    exec_table=sql.Identifier("execution"),
                    fk_col=sql.Identifier("id_modele"),
                )
                cur.execute(cascade_exec_delete, pk_params)
            elif table_name == "scenario" and current_plan.cascade_counts.get("execution", 0) > 0:
                cascade_exec_delete = sql.SQL(
                    "DELETE FROM {exec_table} WHERE {fk_col} = %s"
                ).format(
                    exec_table=sql.Identifier("execution"),
                    fk_col=sql.Identifier("id_scenario"),
                )
                cur.execute(cascade_exec_delete, pk_params)
            elif table_name == "vulnerabilite" and current_plan.cascade_counts.get("occurrence_attendue", 0) > 0:
                cascade_occ_delete = sql.SQL(
                    "DELETE FROM {occ_table} WHERE {fk_col} = %s"
                ).format(
                    occ_table=sql.Identifier("occurrence_attendue"),
                    fk_col=sql.Identifier("id_vuln"),
                )
                cur.execute(cascade_occ_delete, pk_params)

            cur.execute(delete_query, pk_params)

    clear_data_caches(current_plan.affected_tables)
    stats: dict[str, int] = {
        "deleted": 1,
        "cascaded_total": current_plan.total_cascade_rows,
        "set_null_total": current_plan.total_set_null_rows,
    }
    for tbl, cnt in current_plan.cascade_counts.items():
        stats[f"cascade_{tbl}"] = int(cnt)
    for tbl, cnt in current_plan.set_null_counts.items():
        stats[f"set_null_{tbl}"] = int(cnt)
    return stats


def execute_multi_detection_batch_import(
    plan: PreAnalysisPlan,
    mode: Literal["replace", "append_new"],
) -> dict[str, int]:
    """Importe un lot multi-exécutions de détections en mode 'replace' (Mode A) ou 'append_new' (Mode B, SQL-2)."""
    if plan.has_blocking_issues:
        raise UnitImportError("Impossible d'exécuter un plan contenant des erreurs.")

    source_plans = (
        plan.all_valid_rows
        if mode == "replace"
        else plan.to_insert
    )
    skipped = 0 if mode == "replace" else len(plan.identical_skipped)
    rows_to_insert = [
        _validate_child_entity_values("detection", rp.resolved_values)
        for rp in source_plans
    ]
    target_exec_ids = sorted(
        {int(rp.resolved_values["id_execution"]) for rp in plan.all_valid_rows}
    )

    cols = _CHILD_TABLE_COLS["detection"]
    insert_query = sql.SQL("INSERT INTO {table} ({cols}) VALUES ({vals})").format(
        table=sql.Identifier("detection"),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
    )

    deleted = 0
    inserted = 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            if target_exec_ids:
                cur.execute(
                    "SELECT id_execution FROM execution WHERE id_execution = ANY(%s) ORDER BY id_execution FOR UPDATE;",
                    (target_exec_ids,),
                )
                found_ids = {int(r[0]) for r in cur.fetchall()}
                if len(found_ids) != len(target_exec_ids):
                    missing_id = next(eid for eid in target_exec_ids if eid not in found_ids)
                    raise ConcurrencyConflictError(f"L'exécution #{missing_id} n'existe plus en base.")
                if mode == "replace":
                    cur.execute(
                        "DELETE FROM detection WHERE id_execution = ANY(%s);",
                        (target_exec_ids,),
                    )
                    rc = getattr(cur, "rowcount", 0)
                    deleted = int(rc) if isinstance(rc, int) and rc > 0 else 0

            if rows_to_insert:
                cur.executemany(
                    insert_query,
                    [tuple(r[c] for c in cols) for r in rows_to_insert],
                )
                inserted = len(rows_to_insert)

    clear_data_caches(("detection", "preuve") if mode == "replace" else ("detection",))
    return {"inserted": inserted, "deleted": deleted, "skipped": skipped}


def execute_multi_preuve_batch_import(
    plan: PreAnalysisPlan,
    mode: Literal["replace", "append_new"],
) -> dict[str, int]:
    """Importe un lot multi-détections de preuves en mode 'replace' (Mode A) ou 'append_new' (Mode B, SQL-2)."""
    if plan.has_blocking_issues:
        raise UnitImportError("Impossible d'exécuter un plan contenant des erreurs.")

    source_plans = (
        plan.all_valid_rows
        if mode == "replace"
        else plan.to_insert
    )
    skipped = 0 if mode == "replace" else len(plan.identical_skipped)
    rows_to_insert = [
        _validate_child_entity_values("preuve", rp.resolved_values)
        for rp in source_plans
    ]
    target_det_ids = sorted(
        {int(rp.resolved_values["id_detection"]) for rp in plan.all_valid_rows}
    )

    cols = _CHILD_TABLE_COLS["preuve"]
    insert_query = sql.SQL("INSERT INTO {table} ({cols}) VALUES ({vals})").format(
        table=sql.Identifier("preuve"),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in cols),
        vals=sql.SQL(", ").join(sql.Placeholder() * len(cols)),
    )

    deleted = 0
    inserted = 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            if target_det_ids:
                cur.execute(
                    "SELECT id_detection FROM detection WHERE id_detection = ANY(%s) ORDER BY id_detection FOR UPDATE;",
                    (target_det_ids,),
                )
                found_ids = {int(r[0]) for r in cur.fetchall()}
                if len(found_ids) != len(target_det_ids):
                    missing_id = next(did for did in target_det_ids if did not in found_ids)
                    raise ConcurrencyConflictError(f"La détection #{missing_id} n'existe plus en base.")
                if mode == "replace":
                    cur.execute(
                        "DELETE FROM preuve WHERE id_detection = ANY(%s);",
                        (target_det_ids,),
                    )
                    rc = getattr(cur, "rowcount", 0)
                    deleted = int(rc) if isinstance(rc, int) and rc > 0 else 0

            if rows_to_insert:
                cur.executemany(
                    insert_query,
                    [tuple(r[c] for c in cols) for r in rows_to_insert],
                )
                inserted = len(rows_to_insert)

    clear_data_caches(("preuve",))
    return {"inserted": inserted, "deleted": deleted, "skipped": skipped}


# ---------------------------------------------------------------------------
# 4. Dropdowns complémentaires et suppression sécurisée avec analyse d'impact
# ---------------------------------------------------------------------------
@register_table_cache(("benchmark", "scenario", "benchmark_scenario"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_benchmark_scenarios() -> list[dict[str, Any]]:
    """Charge les associations N:N benchmark <-> scenario avec labels riches."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    bs.id_benchmark,
                    bs.id_scenario,
                    b.nom AS nom_benchmark,
                    b.version AS version_benchmark,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario
                FROM benchmark_scenario bs
                JOIN benchmark b ON b.id_benchmark = bs.id_benchmark
                JOIN scenario s ON s.id_scenario = bs.id_scenario
                ORDER BY b.nom ASC, b.version ASC NULLS FIRST, s.nom ASC, s.version ASC;
                """
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        b_id = int(r[0])
        s_id = int(r[1])
        b_nom = str(r[2])
        b_ver = blank_to_none(r[3])
        b_ver_lbl = f"v{b_ver}" if b_ver is not None else "sans version"
        s_nom = str(r[4])
        s_ver = str(r[5])
        items.append(
            {
                "id_benchmark": b_id,
                "id_scenario": s_id,
                "pk": (b_id, s_id),
                "nom_benchmark": b_nom,
                "version_benchmark": b_ver,
                "nom_scenario": s_nom,
                "version_scenario": s_ver,
                "label": f"B#{b_id} <-> S#{s_id} | {b_nom} ({b_ver_lbl}) <-> {s_nom} (v{s_ver})",
            }
        )
    return items


@register_table_cache(("scenario", "vulnerabilite", "occurrence_attendue", "detection"))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_dropdown_occurrences() -> list[dict[str, Any]]:
    """Charge les occurrences attendues avec scénario, vulnérabilité et nombre de détections liées."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    oa.id_occurrence,
                    oa.id_scenario,
                    oa.id_vuln,
                    s.nom AS nom_scenario,
                    s.version AS version_scenario,
                    v.nom AS nom_vulnerabilite,
                    v.severite,
                    oa.emplacement_libelle,
                    COUNT(d.id_detection) AS nb_detections_liees
                FROM occurrence_attendue oa
                JOIN scenario s ON s.id_scenario = oa.id_scenario
                JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
                LEFT JOIN detection d ON d.id_occurrence = oa.id_occurrence
                GROUP BY
                    oa.id_occurrence, oa.id_scenario, oa.id_vuln,
                    s.nom, s.version, v.nom, v.severite, oa.emplacement_libelle
                ORDER BY s.nom ASC, s.version ASC, oa.emplacement_libelle ASC, v.nom ASC;
                """
            )
            rows = cur.fetchall()

    return [
        {
            "id_occurrence": int(r[0]),
            "id_scenario": int(r[1]),
            "id_vuln": int(r[2]),
            "nom_scenario": str(r[3]),
            "version_scenario": str(r[4]),
            "nom_vulnerabilite": str(r[5]),
            "severite": str(r[6]),
            "emplacement_libelle": str(r[7]),
            "nb_detections_liees": int(r[8]),
            "label": f"#{r[0]} | {r[3]} (v{r[4]}) | {r[5]} [{r[6]}] | {r[7]} ({int(r[8])} dét. liées)",
        }
        for r in rows
    ]


@register_table_cache(("preuve",))
@st.cache_data(ttl=120, show_spinner=False)
def fetch_preuves_for_detection(id_detection: int) -> list[dict[str, Any]]:
    """Charge les preuves d'une détection avec label riche incluant #id_preuve, outil, statut et horodatage."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id_preuve,
                    id_detection,
                    outil,
                    commande,
                    resultat,
                    horodatage,
                    statut_validation
                FROM preuve
                WHERE id_detection = %s
                ORDER BY id_preuve ASC;
                """,
                (int(id_detection),),
            )
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        horo = norm_timestamp(r[5])
        horo_short = horo.strftime("%Y-%m-%d %H:%M") if horo else str(r[5])
        cmd = str(r[3])
        cmd_short = cmd if len(cmd) <= 55 else cmd[:52] + "..."
        items.append(
            {
                "id_preuve": int(r[0]),
                "id_detection": int(r[1]),
                "outil": str(r[2]),
                "commande": cmd,
                "resultat": str(r[4]),
                "horodatage": horo,
                "statut_validation": str(r[6]),
                "label": f"#{r[0]} | {r[2]} [{r[6]}] | {horo_short} | {cmd_short}",
            }
        )
    return items


# Liste blanche stricte des 9 tables autorisées pour la suppression (SEC-3)
_DELETE_TABLE_PK_COLS: dict[str, tuple[str, ...]] = {
    "modele": ("id_modele",),
    "benchmark": ("id_benchmark",),
    "scenario": ("id_scenario",),
    "benchmark_scenario": ("id_benchmark", "id_scenario"),
    "vulnerabilite": ("id_vuln",),
    "occurrence_attendue": ("id_occurrence",),
    "execution": ("id_execution",),
    "detection": ("id_detection",),
    "preuve": ("id_preuve",),
}

# Tables à invalider dans clear_data_caches après suppression sur une table cible
_DELETE_AFFECTED_TABLES: dict[str, tuple[str, ...]] = {
    "modele": ("modele", "execution", "detection", "preuve"),
    "benchmark": ("benchmark", "benchmark_scenario"),
    "scenario": ("scenario", "benchmark_scenario", "occurrence_attendue", "execution", "detection", "preuve"),
    "benchmark_scenario": ("benchmark_scenario",),
    "vulnerabilite": ("vulnerabilite", "occurrence_attendue", "detection"),
    "occurrence_attendue": ("occurrence_attendue", "detection"),
    "execution": ("execution", "detection", "preuve"),
    "detection": ("detection", "preuve"),
    "preuve": ("preuve",),
}


@dataclass
class DeleteImpactPlan:
    """Plan d'analyse d'impact préalable à la suppression d'une ligne (RESTRICT / CASCADE / SET NULL)."""

    exists: bool
    target_label: str
    is_blocked: bool
    blocking_reasons: list[str]
    cascade_counts: dict[str, int]
    set_null_counts: dict[str, int]
    affected_tables: tuple[str, ...]
    impact_signature: tuple[Any, ...]
    table_name: str = ""
    target_pk: int | tuple[int, int] = 0
    extra_info: dict[str, Any] = field(default_factory=dict)

    @property
    def total_cascade_rows(self) -> int:
        """Nombre total de lignes enfants supprimées en cascade."""
        return sum(int(v) for v in self.cascade_counts.values())

    @property
    def total_set_null_rows(self) -> int:
        """Nombre total de lignes détachées via ON DELETE SET NULL."""
        return sum(int(v) for v in self.set_null_counts.values())

    @property
    def total_dependent_rows(self) -> int:
        """Nombre total de lignes dépendantes touchées (CASCADE + SET NULL)."""
        return self.total_cascade_rows + self.total_set_null_rows


def _normalize_delete_target(
    table_name: str,
    target_pk: int | tuple[int, int],
) -> tuple[tuple[str, ...], int | tuple[int, int], tuple[int, ...]]:
    """Valide la table sur liste blanche (SEC-3) et normalise la clé primaire cible."""
    pk_cols = _DELETE_TABLE_PK_COLS.get(table_name)
    if pk_cols is None:
        raise UnitImportError(
            f"Table non autorisée pour la suppression : {table_name!r} (SEC-3)."
        )

    if len(pk_cols) == 2:
        if not isinstance(target_pk, (tuple, list)) or len(target_pk) != 2:
            raise UnitImportError(
                f"Clé primaire composite (id_benchmark, id_scenario) attendue pour '{table_name}', reçu {target_pk!r}."
            )
        raw_a, raw_b = target_pk
        if isinstance(raw_a, bool) or isinstance(raw_b, bool):
            raise UnitImportError("Booléen non autorisé pour une clé primaire.")
        try:
            norm_pair = (int(raw_a), int(raw_b))
        except (TypeError, ValueError) as exc:
            raise UnitImportError(
                f"Clé primaire composite invalide pour '{table_name}' : {target_pk!r}."
            ) from exc
        return pk_cols, norm_pair, norm_pair

    if isinstance(target_pk, (bool, tuple, list, dict)):
        raise UnitImportError(
            f"Clé primaire entière attendue pour '{table_name}', reçu {target_pk!r}."
        )
    try:
        pk_int = int(target_pk)
    except (TypeError, ValueError) as exc:
        raise UnitImportError(
            f"Clé primaire invalide pour '{table_name}' : {target_pk!r}."
        ) from exc
    return pk_cols, pk_int, (pk_int,)


def _build_pk_where_clause(pk_cols: tuple[str, ...]) -> sql.Composed:
    """Construit une clause WHERE paramétrée sur la clé primaire avec psycopg.sql.Identifier."""
    parts = [
        sql.SQL("{col} = %s").format(col=sql.Identifier(col))
        for col in pk_cols
    ]
    return sql.SQL(" AND ").join(parts)


def _fetch_delete_target_label(
    cur: psycopg.Cursor[Any],
    table_name: str,
    norm_pk: int | tuple[int, int],
) -> str | None:
    """Lit la ligne cible en base et construit un libellé riche, ou None si absente."""
    if table_name == "modele":
        cur.execute(
            "SELECT id_modele, nom_modele, version, editeur, mode_utilisation FROM modele WHERE id_modele = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} {row[2]} ({row[3]}, {row[4]})" if row else None

    if table_name == "benchmark":
        cur.execute(
            "SELECT id_benchmark, nom, version FROM benchmark WHERE id_benchmark = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        ver = blank_to_none(row[2])
        ver_lbl = f"v{ver}" if ver is not None else "sans version"
        return f"#{row[0]} | {row[1]} ({ver_lbl})"

    if table_name == "scenario":
        cur.execute(
            "SELECT id_scenario, nom, version, difficulte FROM scenario WHERE id_scenario = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} (v{row[2]}, {row[3]})" if row else None

    if table_name == "benchmark_scenario":
        id_b, id_s = norm_pk  # type: ignore[misc]
        cur.execute(
            """
            SELECT bs.id_benchmark, bs.id_scenario, b.nom, b.version, s.nom, s.version
            FROM benchmark_scenario bs
            JOIN benchmark b ON b.id_benchmark = bs.id_benchmark
            JOIN scenario s ON s.id_scenario = bs.id_scenario
            WHERE bs.id_benchmark = %s AND bs.id_scenario = %s;
            """,
            (id_b, id_s),
        )
        row = cur.fetchone()
        if not row:
            return None
        b_ver = blank_to_none(row[3])
        b_ver_lbl = f"v{b_ver}" if b_ver is not None else "sans version"
        return f"B#{row[0]} <-> S#{row[1]} | {row[2]} ({b_ver_lbl}) <-> {row[4]} (v{row[5]})"

    if table_name == "vulnerabilite":
        cur.execute(
            "SELECT id_vuln, nom, severite, categorie, reference_cve FROM vulnerabilite WHERE id_vuln = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cve = blank_to_none(row[4])
        cve_suffix = f" ({cve})" if cve else ""
        return f"#{row[0]} | {row[1]} [{row[2]}] ({row[3]}){cve_suffix}"

    if table_name == "occurrence_attendue":
        cur.execute(
            """
            SELECT oa.id_occurrence, s.nom, s.version, v.nom, v.severite, oa.emplacement_libelle
            FROM occurrence_attendue oa
            JOIN scenario s ON s.id_scenario = oa.id_scenario
            JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
            WHERE oa.id_occurrence = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        return f"#{row[0]} | {row[1]} (v{row[2]}) | {row[3]} [{row[4]}] | {row[5]}" if row else None

    if table_name == "execution":
        cur.execute(
            """
            SELECT e.id_execution, m.nom_modele, m.version, s.nom, s.version, e.statut, e.date_heure_debut
            FROM execution e
            JOIN modele m ON m.id_modele = e.id_modele
            JOIN scenario s ON s.id_scenario = e.id_scenario
            WHERE e.id_execution = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        dt_deb = norm_timestamp(row[6])
        dt_short = dt_deb.strftime("%Y-%m-%d %H:%M") if dt_deb else str(row[6])
        return f"{dt_short} | #{row[0]} | {row[1]} {row[2]} [{row[5]}] | {row[3]} (v{row[4]})"

    if table_name == "detection":
        cur.execute(
            """
            SELECT d.id_detection, d.id_execution, d.id_occurrence, d.emplacement_signale, d.severite_estimee, d.probleme_signale
            FROM detection d
            WHERE d.id_detection = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        qualif = "VP" if row[2] is not None else "FP"
        return f"#{row[0]} | Exéc. #{row[1]} | {qualif} [{row[4]}] | {row[3]} : {row[5]}"

    if table_name == "preuve":
        cur.execute(
            """
            SELECT id_preuve, id_detection, outil, statut_validation, horodatage, commande
            FROM preuve
            WHERE id_preuve = %s;
            """,
            (norm_pk,),
        )
        row = cur.fetchone()
        if not row:
            return None
        horo = norm_timestamp(row[4])
        horo_short = horo.strftime("%Y-%m-%d %H:%M") if horo else str(row[4])
        cmd = str(row[5])
        cmd_short = cmd if len(cmd) <= 60 else cmd[:57] + "..."
        return f"#{row[0]} | Dét. #{row[1]} | {row[2]} [{row[3]}] | {horo_short} | {cmd_short}"

    return None


def _compute_delete_impact_with_cursor(
    cur: psycopg.Cursor[Any],
    table_name: str,
    norm_pk: int | tuple[int, int],
    target_label: str,
) -> DeleteImpactPlan:
    """Calcule les blocages RESTRICT, cascades CASCADE et impacts SET NULL via un curseur actif."""
    blocking_reasons: list[str] = []
    restrict_counts: dict[str, int] = {}
    cascade_counts: dict[str, int] = {}
    set_null_counts: dict[str, int] = {}
    extra_info: dict[str, Any] = {}

    if table_name == "modele":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM execution WHERE id_modele = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_modele = %s
                )::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_modele = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["execution"] = int(row[0]) if row else 0
        cascade_counts["detection"] = int(row[1]) if row else 0
        cascade_counts["preuve"] = int(row[2]) if row else 0

    elif table_name == "benchmark":
        cur.execute(
            "SELECT COUNT(*)::INTEGER FROM benchmark_scenario WHERE id_benchmark = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        cascade_counts["benchmark_scenario"] = int(row[0]) if row else 0

    elif table_name == "scenario":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM benchmark_scenario WHERE id_scenario = %s)::INTEGER,
                (SELECT COUNT(*) FROM occurrence_attendue WHERE id_scenario = %s)::INTEGER,
                (SELECT COUNT(*) FROM execution WHERE id_scenario = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_scenario = %s
                )::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE e.id_scenario = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["benchmark_scenario"] = int(row[0]) if row else 0
        cascade_counts["occurrence_attendue"] = int(row[1]) if row else 0
        cascade_counts["execution"] = int(row[2]) if row else 0
        cascade_counts["detection"] = int(row[3]) if row else 0
        cascade_counts["preuve"] = int(row[4]) if row else 0

    elif table_name == "vulnerabilite":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM occurrence_attendue WHERE id_vuln = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM detection d
                    JOIN occurrence_attendue oa ON oa.id_occurrence = d.id_occurrence
                    WHERE oa.id_vuln = %s
                )::INTEGER,
                (
                    SELECT COUNT(DISTINCT d.id_execution)
                    FROM detection d
                    JOIN occurrence_attendue oa ON oa.id_occurrence = d.id_occurrence
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE oa.id_vuln = %s AND e.statut = 'terminee'
                )::INTEGER;
            """,
            (norm_pk, norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["occurrence_attendue"] = int(row[0]) if row else 0
        set_null_counts["detection"] = int(row[1]) if row else 0
        extra_info["impacted_completed_executions"] = int(row[2]) if row else 0

    elif table_name == "benchmark_scenario":
        pass

    elif table_name == "occurrence_attendue":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM detection WHERE id_occurrence = %s)::INTEGER,
                (
                    SELECT COUNT(DISTINCT d.id_execution)
                    FROM detection d
                    JOIN execution e ON e.id_execution = d.id_execution
                    WHERE d.id_occurrence = %s AND e.statut = 'terminee'
                )::INTEGER;
            """,
            (norm_pk, norm_pk),
        )
        row = cur.fetchone()
        nb_det = int(row[0]) if row else 0
        nb_exec_term = int(row[1]) if row else 0
        set_null_counts["detection"] = nb_det
        extra_info["impacted_completed_executions"] = nb_exec_term

    elif table_name == "execution":
        cur.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM detection WHERE id_execution = %s)::INTEGER,
                (
                    SELECT COUNT(*)
                    FROM preuve p
                    JOIN detection d ON d.id_detection = p.id_detection
                    WHERE d.id_execution = %s
                )::INTEGER;
            """,
            (norm_pk, norm_pk),
        )
        row = cur.fetchone()
        cascade_counts["detection"] = int(row[0]) if row else 0
        cascade_counts["preuve"] = int(row[1]) if row else 0

    elif table_name == "detection":
        cur.execute(
            "SELECT COUNT(*)::INTEGER FROM preuve WHERE id_detection = %s;",
            (norm_pk,),
        )
        row = cur.fetchone()
        cascade_counts["preuve"] = int(row[0]) if row else 0

    elif table_name == "preuve":
        pass

    is_blocked = len(blocking_reasons) > 0
    affected_tables = _DELETE_AFFECTED_TABLES[table_name]
    impact_signature: tuple[Any, ...] = (
        table_name,
        norm_pk,
        is_blocked,
        tuple(sorted(restrict_counts.items())),
        tuple(sorted(cascade_counts.items())),
        tuple(sorted(set_null_counts.items())),
    )

    return DeleteImpactPlan(
        exists=True,
        target_label=target_label,
        is_blocked=is_blocked,
        blocking_reasons=blocking_reasons,
        cascade_counts=cascade_counts,
        set_null_counts=set_null_counts,
        affected_tables=affected_tables,
        impact_signature=impact_signature,
        table_name=table_name,
        target_pk=norm_pk,
        extra_info=extra_info,
    )


def inspect_delete_impact(
    table_name: str,
    target_pk: int | tuple[int, int],
) -> DeleteImpactPlan:
    """Analyse l'impact SQL exact (RESTRICT / CASCADE / SET NULL) avant suppression d'une ligne cible."""
    _, norm_pk, _ = _normalize_delete_target(table_name, target_pk)
    with get_connection() as conn:
        with conn.cursor() as cur:
            target_label = _fetch_delete_target_label(cur, table_name, norm_pk)
            if target_label is None:
                raise ConcurrencyConflictError(
                    f"L'enregistrement {norm_pk} de la table '{table_name}' est introuvable ou a déjà été supprimé."
                )
            return _compute_delete_impact_with_cursor(cur, table_name, norm_pk, target_label)


def execute_delete_with_guard(
    table_name: str,
    target_pk: int | tuple[int, int],
    expected_impact_signature: tuple[Any, ...],
) -> dict[str, int]:
    """Supprime une ligne dans une transaction atomique après verrouillage FOR UPDATE et contrôle anti-TOCTOU (CONC-1)."""
    pk_cols, norm_pk, pk_params = _normalize_delete_target(table_name, target_pk)
    where_clause = _build_pk_where_clause(pk_cols)

    lock_query = sql.SQL(
        "SELECT {pks} FROM {table} WHERE {where} FOR UPDATE"
    ).format(
        pks=sql.SQL(", ").join(sql.Identifier(c) for c in pk_cols),
        table=sql.Identifier(table_name),
        where=where_clause,
    )
    delete_query = sql.SQL(
        "DELETE FROM {table} WHERE {where}"
    ).format(
        table=sql.Identifier(table_name),
        where=where_clause,
    )

    with db_transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(lock_query, pk_params)
            if cur.fetchone() is None:
                raise ConcurrencyConflictError(
                    f"Conflit de concurrence (CONC-1) : l'enregistrement {norm_pk} de '{table_name}' "
                    "a déjà été supprimé par une autre session."
                )

            current_plan = _compute_delete_impact_with_cursor(
                cur,
                table_name,
                norm_pk,
                target_label=str(norm_pk),
            )
            if current_plan.is_blocked:
                raise ConcurrencyConflictError(
                    "Conflit de concurrence (CONC-1) : " + " ".join(current_plan.blocking_reasons)
                )
            if current_plan.impact_signature != expected_impact_signature:
                raise ConcurrencyConflictError(
                    "Conflit de concurrence (CONC-1) : les dépendances associées à cet élément ont changé "
                    "depuis l'aperçu d'impact. L'aperçu a été actualisé pour éviter toute suppression imprévue."
                )

            if table_name == "modele" and current_plan.cascade_counts.get("execution", 0) > 0:
                cascade_exec_delete = sql.SQL(
                    "DELETE FROM {exec_table} WHERE {fk_col} = %s"
                ).format(
                    exec_table=sql.Identifier("execution"),
                    fk_col=sql.Identifier("id_modele"),
                )
                cur.execute(cascade_exec_delete, pk_params)
            elif table_name == "scenario" and current_plan.cascade_counts.get("execution", 0) > 0:
                cascade_exec_delete = sql.SQL(
                    "DELETE FROM {exec_table} WHERE {fk_col} = %s"
                ).format(
                    exec_table=sql.Identifier("execution"),
                    fk_col=sql.Identifier("id_scenario"),
                )
                cur.execute(cascade_exec_delete, pk_params)
            elif table_name == "vulnerabilite" and current_plan.cascade_counts.get("occurrence_attendue", 0) > 0:
                cascade_occ_delete = sql.SQL(
                    "DELETE FROM {occ_table} WHERE {fk_col} = %s"
                ).format(
                    occ_table=sql.Identifier("occurrence_attendue"),
                    fk_col=sql.Identifier("id_vuln"),
                )
                cur.execute(cascade_occ_delete, pk_params)

            cur.execute(delete_query, pk_params)

    clear_data_caches(current_plan.affected_tables)
    stats: dict[str, int] = {
        "deleted": 1,
        "cascaded_total": current_plan.total_cascade_rows,
        "set_null_total": current_plan.total_set_null_rows,
    }
    for tbl, cnt in current_plan.cascade_counts.items():
        stats[f"cascade_{tbl}"] = int(cnt)
    for tbl, cnt in current_plan.set_null_counts.items():
        stats[f"set_null_{tbl}"] = int(cnt)
    return stats
