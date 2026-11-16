"""Requêtes SQL analytiques et d'audit lues exclusivement depuis PostgreSQL."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from src.db import clear_data_caches, db_transaction, query_df


def _build_exec_where(
    alias: str,
    id_benchmark: int | None,
    id_modeles: tuple[int, ...] | None,
    mode_utilisation: str | None,
    difficultes: tuple[str, ...] | None,
    id_scenarios: tuple[int, ...] | None,
) -> tuple[str, list[Any]]:
    """Construit dynamiquement la clause WHERE paramétrée sur v_kpi_execution."""
    clauses: list[str] = []
    params: list[Any] = []

    if id_benchmark is not None:
        clauses.append(
            f"EXISTS (SELECT 1 FROM benchmark_scenario bs WHERE bs.id_scenario = {alias}.id_scenario AND bs.id_benchmark = %s)"
        )
        params.append(id_benchmark)
    if id_modeles:
        clauses.append(f"{alias}.id_modele = ANY(%s)")
        params.append(list(id_modeles))
    if mode_utilisation and mode_utilisation != "Tous":
        clauses.append(f"{alias}.mode_utilisation = %s")
        params.append(mode_utilisation)
    if difficultes:
        clauses.append(f"{alias}.difficulte = ANY(%s)")
        params.append(list(difficultes))
    if id_scenarios:
        clauses.append(f"{alias}.id_scenario = ANY(%s)")
        params.append(list(id_scenarios))

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


@st.cache_data(ttl=120, show_spinner=False)
def fetch_db_counts() -> dict[str, int]:
    """Retourne les effectifs globaux pour la sidebar."""
    df = query_df(
        """
        SELECT
            (SELECT COUNT(*) FROM modele)::INTEGER                                        AS modeles,
            (SELECT COUNT(*) FROM benchmark)::INTEGER                                     AS benchmarks,
            (SELECT COUNT(*) FROM scenario)::INTEGER                                      AS scenarios,
            (SELECT COUNT(*) FROM execution WHERE statut = 'terminee')::INTEGER           AS exec_terminees,
            (SELECT COUNT(*) FROM execution WHERE statut = 'echouee')::INTEGER            AS exec_echouees,
            (SELECT COUNT(*) FROM execution WHERE statut = 'en_cours')::INTEGER           AS exec_en_cours,
            (SELECT COUNT(*) FROM detection)::INTEGER                                     AS detections,
            (SELECT COUNT(*) FROM preuve)::INTEGER                                        AS preuves;
        """
    )
    if df.empty:
        return {}
    return {k: int(v) for k, v in df.iloc[0].to_dict().items()}


@st.cache_data(ttl=120, show_spinner=False)
def fetch_filter_options() -> dict[str, pd.DataFrame]:
    """Charge les listes de référence pour les filtres de l'interface."""
    benchmarks = query_df(
        """
        SELECT id_benchmark, nom, version,
               CASE WHEN version IS NULL THEN nom ELSE nom || ' v' || version END AS label
        FROM benchmark
        ORDER BY id_benchmark;
        """
    )
    modeles = query_df(
        """
        SELECT id_modele, nom_modele, editeur, version, mode_utilisation,
               nom_modele || ' ' || version || ' (' || editeur || ')' AS label
        FROM modele
        ORDER BY editeur, nom_modele, version;
        """
    )
    scenarios = query_df(
        """
        SELECT id_scenario, nom, version, difficulte,
               nom || ' v' || version || ' [' || difficulte || ']' AS label
        FROM scenario
        ORDER BY id_scenario;
        """
    )
    benchmark_scenarios = query_df(
        """
        SELECT id_benchmark, id_scenario
        FROM benchmark_scenario
        ORDER BY id_benchmark, id_scenario;
        """
    )
    return {
        "benchmarks": benchmarks,
        "modeles": modeles,
        "scenarios": scenarios,
        "benchmark_scenarios": benchmark_scenarios,
    }


@st.cache_data(ttl=120, show_spinner=False)
def fetch_summary_kpis(
    id_benchmark: int | None = None,
    id_modeles: tuple[int, ...] | None = None,
    mode_utilisation: str | None = None,
    difficultes: tuple[str, ...] | None = None,
    id_scenarios: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Calcule les KPI synthétiques en PostgreSQL (dédupliqués multi-benchmarks)."""
    where_sql, params = _build_exec_where(
        "ke", id_benchmark, id_modeles, mode_utilisation, difficultes, id_scenarios
    )
    sql = f"""
    WITH filtered AS (
        SELECT * FROM v_kpi_execution ke
        {where_sql}
    ),
    agg AS (
        SELECT
            COUNT(*) FILTER (WHERE statut = 'terminee')::INTEGER                               AS nb_terminees,
            COUNT(*) FILTER (WHERE statut = 'echouee')::INTEGER                                AS nb_echouees,
            COUNT(*) FILTER (WHERE statut = 'en_cours')::INTEGER                               AS nb_en_cours,
            COALESCE(SUM(vp) FILTER (WHERE statut = 'terminee'), 0)::INTEGER                   AS total_vp,
            COALESCE(SUM(fp) FILTER (WHERE statut = 'terminee'), 0)::INTEGER                   AS total_fp,
            COALESCE(SUM(fn) FILTER (WHERE statut = 'terminee'), 0)::INTEGER                   AS total_fn,
            COALESCE(SUM(cout_total_usd) FILTER (WHERE statut = 'terminee'), 0)::NUMERIC(12,6) AS cout_terminees_usd,
            COALESCE(SUM(cout_total_usd) FILTER (WHERE statut = 'echouee'), 0)::NUMERIC(12,6)  AS cout_echouees_usd,
            COALESCE(SUM(cout_total_usd), 0)::NUMERIC(12,6)                                    AS cout_avec_echecs_usd,
            COALESCE(SUM(nb_detections_totales) FILTER (WHERE statut = 'terminee'), 0)::INTEGER    AS total_detections,
            COALESCE(SUM(nb_detections_confirmees) FILTER (WHERE statut = 'terminee'), 0)::INTEGER AS total_confirmees,
            ROUND(AVG(duree_secondes) FILTER (WHERE statut = 'terminee'), 1)                   AS duree_moyenne_sec
        FROM filtered
    )
    SELECT
        agg.*,
        ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fp, 0), 6)                   AS precision_globale,
        ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fn, 0), 6)                   AS rappel_global,
        ROUND((2.0 * agg.total_vp) / NULLIF(2 * agg.total_vp + agg.total_fp + agg.total_fn, 0), 6) AS f1_global,
        ROUND((agg.total_confirmees * 100.0) / NULLIF(agg.total_detections, 0), 2)                 AS taux_confirmation_pct
    FROM agg;
    """
    df = query_df(sql, tuple(params))
    return df.iloc[0].to_dict() if not df.empty else {}


@st.cache_data(ttl=120, show_spinner=False)
def fetch_benchmark_leaderboard(
    id_benchmark: int | None = None,
    id_modeles: tuple[int, ...] | None = None,
    mode_utilisation: str | None = None,
    difficultes: tuple[str, ...] | None = None,
    id_scenarios: tuple[int, ...] | None = None,
    include_zero_exec: bool = True,
) -> pd.DataFrame:
    """Retourne le classement comparatif des modèles calculé côté PostgreSQL."""
    # Chemin direct vers la vue v_kpi_benchmark_modele si aucun sous-filtre scénario/difficulté
    if id_benchmark is not None and not difficultes and not id_scenarios:
        clauses = ["v.id_benchmark = %s"]
        params: list[Any] = [id_benchmark]
        if id_modeles:
            clauses.append("v.id_modele = ANY(%s)")
            params.append(list(id_modeles))
        if mode_utilisation and mode_utilisation != "Tous":
            clauses.append("v.mode_utilisation = %s")
            params.append(mode_utilisation)
        if not include_zero_exec:
            clauses.append("v.nb_executions_terminees > 0")
        sql = f"""
        SELECT *
        FROM v_kpi_benchmark_modele v
        WHERE {' AND '.join(clauses)}
        ORDER BY v.f1_global DESC NULLS LAST, v.cout_total_usd ASC, v.nom_modele, v.modele_version;
        """
        return query_df(sql, tuple(params))

    # Chemin dédupliqué multi-benchmarks / filtres scénario-difficulté via v_kpi_execution
    m_clauses: list[str] = []
    m_params: list[Any] = []
    if id_modeles:
        m_clauses.append("m.id_modele = ANY(%s)")
        m_params.append(list(id_modeles))
    if mode_utilisation and mode_utilisation != "Tous":
        m_clauses.append("m.mode_utilisation = %s")
        m_params.append(mode_utilisation)
    m_where = ("WHERE " + " AND ".join(m_clauses)) if m_clauses else ""

    exec_where, exec_params = _build_exec_where(
        "ke", id_benchmark, None, None, difficultes, id_scenarios
    )
    having_clause = "" if include_zero_exec else "HAVING COUNT(fk.id_execution) FILTER (WHERE fk.statut = 'terminee') > 0"

    sql = f"""
    WITH filtered_exec AS (
        SELECT * FROM v_kpi_execution ke
        {exec_where}
    ),
    agg AS (
        SELECT
            m.id_modele,
            m.nom_modele,
            m.editeur,
            m.version                                                                        AS modele_version,
            m.mode_utilisation,
            m.taille_contexte_tokens,
            COUNT(fk.id_execution) FILTER (WHERE fk.statut = 'terminee')::INTEGER            AS nb_executions_terminees,
            COUNT(fk.id_execution) FILTER (WHERE fk.statut = 'echouee')::INTEGER             AS nb_executions_echouees,
            COUNT(fk.id_execution) FILTER (WHERE fk.statut = 'en_cours')::INTEGER            AS nb_executions_en_cours,
            SUM(fk.vp) FILTER (WHERE fk.statut = 'terminee')::INTEGER                        AS total_vp,
            SUM(fk.fp) FILTER (WHERE fk.statut = 'terminee')::INTEGER                        AS total_fp,
            SUM(fk.fn) FILTER (WHERE fk.statut = 'terminee')::INTEGER                        AS total_fn,
            COALESCE(SUM(fk.cout_total_usd) FILTER (WHERE fk.statut = 'terminee'), 0)::NUMERIC(12,6) AS cout_total_usd,
            COALESCE(SUM(fk.cout_total_usd) FILTER (WHERE fk.statut = 'echouee'), 0)::NUMERIC(12,6)  AS cout_echouees_usd,
            COALESCE(SUM(fk.cout_total_usd), 0)::NUMERIC(12,6)                               AS cout_total_avec_echecs_usd,
            ROUND(AVG(fk.duree_secondes) FILTER (WHERE fk.statut = 'terminee'), 2)           AS duree_moyenne_secondes,
            COALESCE(SUM(fk.nb_detections_totales) FILTER (WHERE fk.statut = 'terminee'), 0)::INTEGER    AS total_detections,
            COALESCE(SUM(fk.nb_detections_confirmees) FILTER (WHERE fk.statut = 'terminee'), 0)::INTEGER AS total_detections_confirmees,
            COALESCE(SUM(fk.nb_vp_confirmees) FILTER (WHERE fk.statut = 'terminee'), 0)::INTEGER         AS total_vp_confirmees,
            COALESCE(SUM(fk.nb_fp_confirmes) FILTER (WHERE fk.statut = 'terminee'), 0)::INTEGER          AS total_fp_confirmes
        FROM modele m
        LEFT JOIN filtered_exec fk ON fk.id_modele = m.id_modele
        {m_where}
        GROUP BY m.id_modele, m.nom_modele, m.editeur, m.version, m.mode_utilisation, m.taille_contexte_tokens
        {having_clause}
    )
    SELECT
        agg.*,
        ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fp, 0), 6)                   AS precision_globale,
        ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fn, 0), 6)                   AS rappel_global,
        ROUND((2.0 * agg.total_vp) / NULLIF(2 * agg.total_vp + agg.total_fp + agg.total_fn, 0), 6) AS f1_global,
        ROUND((agg.total_detections_confirmees * 100.0) / NULLIF(agg.total_detections, 0), 2)      AS taux_confirmation_pct
    FROM agg
    ORDER BY f1_global DESC NULLS LAST, cout_total_usd ASC, nom_modele, modele_version;
    """
    return query_df(sql, tuple(exec_params + m_params))


@st.cache_data(ttl=120, show_spinner=False)
def fetch_execution_kpis(
    id_benchmark: int | None = None,
    id_modeles: tuple[int, ...] | None = None,
    mode_utilisation: str | None = None,
    difficultes: tuple[str, ...] | None = None,
    id_scenarios: tuple[int, ...] | None = None,
) -> pd.DataFrame:
    """Retourne le détail des exécutions depuis v_kpi_execution."""
    where_sql, params = _build_exec_where(
        "ke", id_benchmark, id_modeles, mode_utilisation, difficultes, id_scenarios
    )
    sql = f"""
    SELECT *
    FROM v_kpi_execution ke
    {where_sql}
    ORDER BY ke.date_heure_debut DESC, ke.id_execution DESC;
    """
    return query_df(sql, tuple(params))


@st.cache_data(ttl=120, show_spinner=False)
def fetch_scenario_matrix_kpis(
    id_benchmark: int | None = None,
    id_modeles: tuple[int, ...] | None = None,
    mode_utilisation: str | None = None,
    difficultes: tuple[str, ...] | None = None,
    id_scenarios: tuple[int, ...] | None = None,
    include_zero_exec: bool = False,
) -> pd.DataFrame:
    """Agrège v_kpi_execution sur la grille complète (Modèle × Scénario) pour la matrice."""
    m_clauses: list[str] = []
    m_params: list[Any] = []
    if id_modeles:
        m_clauses.append("m.id_modele = ANY(%s)")
        m_params.append(list(id_modeles))
    if mode_utilisation and mode_utilisation != "Tous":
        m_clauses.append("m.mode_utilisation = %s")
        m_params.append(mode_utilisation)
    if not include_zero_exec and not id_modeles:
        m_clauses.append(
            "EXISTS (SELECT 1 FROM execution e WHERE e.id_modele = m.id_modele AND e.statut = 'terminee')"
        )
    m_where = ("WHERE " + " AND ".join(m_clauses)) if m_clauses else ""

    s_clauses: list[str] = []
    s_params: list[Any] = []
    if id_benchmark is not None:
        s_clauses.append(
            "EXISTS (SELECT 1 FROM benchmark_scenario bs WHERE bs.id_scenario = s.id_scenario AND bs.id_benchmark = %s)"
        )
        s_params.append(id_benchmark)
    if difficultes:
        s_clauses.append("s.difficulte = ANY(%s)")
        s_params.append(list(difficultes))
    if id_scenarios:
        s_clauses.append("s.id_scenario = ANY(%s)")
        s_params.append(list(id_scenarios))
    s_where = ("WHERE " + " AND ".join(s_clauses)) if s_clauses else ""

    sql = f"""
    WITH occ_counts AS (
        SELECT id_scenario, COUNT(*)::INTEGER AS nb_attendus
        FROM occurrence_attendue
        GROUP BY id_scenario
    ),
    active_models AS (
        SELECT m.id_modele, m.nom_modele || ' ' || m.version AS modele_label, m.editeur
        FROM modele m
        {m_where}
    ),
    active_scenarios AS (
        SELECT
            s.id_scenario,
            s.nom || ' v' || s.version AS scenario_label,
            s.difficulte,
            COALESCE(oc.nb_attendus, 0)::INTEGER AS nb_attendus
        FROM scenario s
        LEFT JOIN occ_counts oc ON oc.id_scenario = s.id_scenario
        {s_where}
    ),
    agg AS (
        SELECT
            am.id_modele,
            am.modele_label,
            am.editeur,
            sc.id_scenario,
            sc.scenario_label,
            sc.difficulte,
            sc.nb_attendus,
            COUNT(ke.id_execution)::INTEGER  AS nb_runs,
            COALESCE(SUM(ke.vp), 0)::INTEGER AS sum_vp,
            COALESCE(SUM(ke.fp), 0)::INTEGER AS sum_fp,
            COALESCE(SUM(ke.fn), 0)::INTEGER AS sum_fn
        FROM active_models am
        CROSS JOIN active_scenarios sc
        LEFT JOIN v_kpi_execution ke
            ON ke.id_modele = am.id_modele
           AND ke.id_scenario = sc.id_scenario
           AND ke.statut = 'terminee'
        GROUP BY
            am.id_modele, am.modele_label, am.editeur,
            sc.id_scenario, sc.scenario_label, sc.difficulte, sc.nb_attendus
    )
    SELECT
        agg.*,
        CASE
            WHEN agg.nb_runs > 0 THEN ROUND((2.0 * agg.sum_vp) / NULLIF(2 * agg.sum_vp + agg.sum_fp + agg.sum_fn, 0), 6)
            ELSE NULL
        END AS f1_score
    FROM agg
    ORDER BY agg.id_scenario, agg.modele_label;
    """
    return query_df(sql, tuple(m_params + s_params))


@st.cache_data(ttl=120, show_spinner=False)
def fetch_tariff_history_series(
    id_modeles: tuple[int, ...] | None = None,
) -> pd.DataFrame:
    """Retourne les exécutions avec décomposition des coûts et tarifs historiques (RG-05)."""
    clause = "WHERE ke.tokens_input_hors_cache IS NOT NULL"
    params: list[Any] = []
    if id_modeles:
        clause += " AND ke.id_modele = ANY(%s)"
        params.append(list(id_modeles))
    sql = f"""
    SELECT
        ke.id_execution,
        ke.date_heure_debut,
        ke.statut,
        ke.id_modele,
        ke.nom_modele || ' ' || ke.modele_version AS modele_label,
        ke.editeur,
        ke.mode_utilisation,
        ke.cout_input_usd,
        ke.cout_output_usd,
        ke.cout_cache_usd,
        ke.cout_total_usd,
        ke.tarif_input_hors_cache_historique,
        ke.tarif_output_historique,
        ke.tarif_lecture_cache_historique
    FROM v_kpi_execution ke
    {clause}
    ORDER BY ke.date_heure_debut ASC;
    """
    return query_df(sql, tuple(params))


@st.cache_data(ttl=120, show_spinner=False)
def fetch_detection_rg08_breakdown(
    id_benchmark: int | None = None,
    id_modeles: tuple[int, ...] | None = None,
    mode_utilisation: str | None = None,
    difficultes: tuple[str, ...] | None = None,
    id_scenarios: tuple[int, ...] | None = None,
) -> pd.DataFrame:
    """Agrège les détections brutes par qualification (VP/FP) et confirmation (RG-08)."""
    clauses = ["e.statut = 'terminee'"]
    params: list[Any] = []

    if id_benchmark is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM benchmark_scenario bs WHERE bs.id_scenario = vd.id_scenario AND bs.id_benchmark = %s)"
        )
        params.append(id_benchmark)
    if id_modeles:
        clauses.append("vd.id_modele = ANY(%s)")
        params.append(list(id_modeles))
    if mode_utilisation and mode_utilisation != "Tous":
        clauses.append("m.mode_utilisation = %s")
        params.append(mode_utilisation)
    if difficultes:
        clauses.append("s.difficulte = ANY(%s)")
        params.append(list(difficultes))
    if id_scenarios:
        clauses.append("vd.id_scenario = ANY(%s)")
        params.append(list(id_scenarios))

    sql = f"""
    SELECT
        vd.id_modele,
        vd.nom_modele || ' ' || vd.modele_version                                          AS modele_label,
        vd.editeur,
        COUNT(*) FILTER (WHERE vd.qualification = 'VP' AND vd.est_confirmee)::INTEGER      AS vp_confirmees,
        COUNT(*) FILTER (WHERE vd.qualification = 'VP' AND NOT vd.est_confirmee)::INTEGER  AS vp_non_confirmees,
        COUNT(*) FILTER (WHERE vd.qualification = 'FP' AND vd.est_confirmee)::INTEGER      AS fp_confirmes,
        COUNT(*) FILTER (WHERE vd.qualification = 'FP' AND NOT vd.est_confirmee)::INTEGER  AS fp_non_confirmes,
        COUNT(*)::INTEGER                                                                  AS total_brut
    FROM v_detection_details vd
    JOIN execution e ON e.id_execution = vd.id_execution
    JOIN modele m    ON m.id_modele = vd.id_modele
    JOIN scenario s  ON s.id_scenario = vd.id_scenario
    WHERE {' AND '.join(clauses)}
    GROUP BY vd.id_modele, vd.nom_modele, vd.modele_version, vd.editeur
    ORDER BY total_brut DESC, modele_label;
    """
    return query_df(sql, tuple(params))


# ============================================================================
# Requêtes & mutations dédiées à l'onglet Audit & Correction
# ============================================================================

@st.cache_data(ttl=120, show_spinner=False)
def fetch_audit_executions() -> pd.DataFrame:
    """Liste les exécutions enrichies pour sélection dans l'onglet Audit."""
    return query_df(
        """
        SELECT
            ke.id_execution,
            ke.date_heure_debut,
            ke.statut,
            ke.id_modele,
            ke.nom_modele || ' ' || ke.modele_version AS modele_label,
            ke.editeur,
            ke.id_scenario,
            ke.scenario_nom || ' v' || ke.scenario_version AS scenario_label,
            ke.difficulte,
            ke.nb_attendus,
            ke.nb_detections_totales,
            ke.nb_detections_confirmees,
            ke.nb_vp_confirmees,
            ke.nb_fp_confirmes,
            ke.vp,
            ke.fp,
            ke.fn,
            ke.f1_score
        FROM v_kpi_execution ke
        ORDER BY ke.date_heure_debut DESC, ke.id_execution DESC;
        """
    )


@st.cache_data(ttl=120, show_spinner=False)
def fetch_execution_detections(id_execution: int) -> pd.DataFrame:
    """Retourne les détections qualifiées d'une exécution depuis v_detection_details."""
    return query_df(
        """
        SELECT
            id_detection,
            id_execution,
            id_scenario,
            emplacement_signale,
            severite_estimee,
            probleme_signale,
            qualification,
            id_occurrence,
            vulnerabilite_attendue,
            emplacement_attendu,
            est_confirmee,
            nb_preuves_totales,
            nb_preuves_acceptees,
            nb_preuves_rejetees,
            nb_preuves_non_verifiees
        FROM v_detection_details
        WHERE id_execution = %s
        ORDER BY id_detection;
        """,
        (id_execution,),
    )


@st.cache_data(ttl=120, show_spinner=False)
def fetch_occurrence_choices(id_scenario: int | None = None) -> pd.DataFrame:
    """Liste les occurrences attendues disponibles (filtrées par scénario ou complètes)."""
    where_sql = "WHERE oa.id_scenario = %s" if id_scenario is not None else ""
    params = (id_scenario,) if id_scenario is not None else ()
    return query_df(
        f"""
        SELECT
            oa.id_occurrence,
            oa.id_scenario,
            s.nom || ' v' || s.version AS scenario_label,
            oa.emplacement_libelle,
            v.nom AS vuln_nom,
            v.severite
        FROM occurrence_attendue oa
        JOIN scenario s      ON s.id_scenario = oa.id_scenario
        JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln
        {where_sql}
        ORDER BY oa.id_scenario, oa.id_occurrence;
        """,
        params,
    )


@st.cache_data(ttl=120, show_spinner=False)
def fetch_detection_proofs(id_execution: int) -> pd.DataFrame:
    """Liste toutes les preuves associées aux détections d'une exécution."""
    return query_df(
        """
        SELECT
            p.id_preuve,
            p.id_detection,
            d.emplacement_signale,
            d.probleme_signale,
            p.outil,
            p.commande,
            p.resultat,
            p.horodatage,
            p.statut_validation
        FROM preuve p
        JOIN detection d ON d.id_detection = p.id_detection
        WHERE d.id_execution = %s
        ORDER BY p.id_detection, p.horodatage, p.id_preuve;
        """,
        (id_execution,),
    )


def update_detection_occurrences(updates: list[tuple[int, int | None]]) -> int:
    """Met à jour id_occurrence sur une liste de détections (protégé par trigger PL/pgSQL)."""
    if not updates:
        return 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            for id_detection, id_occurrence in updates:
                cur.execute(
                    "UPDATE detection SET id_occurrence = %s WHERE id_detection = %s;",
                    (id_occurrence, id_detection),
                )
    clear_data_caches()
    return len(updates)


def update_proof_statuses(updates: list[tuple[int, str]]) -> int:
    """Met à jour statut_validation sur une liste de preuves (RG-08)."""
    if not updates:
        return 0
    with db_transaction() as conn:
        with conn.cursor() as cur:
            for id_preuve, statut in updates:
                cur.execute(
                    "UPDATE preuve SET statut_validation = %s WHERE id_preuve = %s;",
                    (statut, id_preuve),
                )
    clear_data_caches()
    return len(updates)
