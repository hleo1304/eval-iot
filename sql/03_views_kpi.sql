-- ============================================================================
-- Eval-IoT - Phase 1 : Vues SQL analytiques & KPI (RG-04, RG-05, RG-06, RG-08)
-- ============================================================================

-- 1. v_detection_details : Détections qualifiées (VP/FP) et statut de confirmation (RG-08)
CREATE OR REPLACE VIEW v_detection_details AS
SELECT
    d.id_detection,
    d.id_execution,
    e.id_modele,
    m.nom_modele,
    m.editeur,
    m.version                                                          AS modele_version,
    e.id_scenario,
    s.nom                                                              AS scenario_nom,
    s.version                                                          AS scenario_version,
    e.statut                                                           AS execution_statut,
    d.id_occurrence,
    oa.id_vuln,
    v.nom                                                              AS vulnerabilite_attendue,
    oa.emplacement_libelle                                             AS emplacement_attendu,
    d.emplacement_signale,
    d.severite_estimee,
    d.probleme_signale,
    CASE --vp ou fp
        WHEN d.id_occurrence IS NOT NULL THEN 'VP'
        ELSE 'FP'
    END                                                                AS qualification,
    COALESCE(BOOL_OR(p.statut_validation = 'acceptee'), FALSE)         AS est_confirmee,
    COUNT(p.id_preuve)::INTEGER                                        AS nb_preuves_totales,
    COUNT(p.id_preuve) FILTER (WHERE p.statut_validation = 'acceptee')::INTEGER     AS nb_preuves_acceptees,
    COUNT(p.id_preuve) FILTER (WHERE p.statut_validation = 'rejetee')::INTEGER      AS nb_preuves_rejetees,
    COUNT(p.id_preuve) FILTER (WHERE p.statut_validation = 'non_verifiee')::INTEGER AS nb_preuves_non_verifiees
FROM detection d
JOIN execution e             ON e.id_execution = d.id_execution
JOIN modele m                ON m.id_modele = e.id_modele
JOIN scenario s              ON s.id_scenario = e.id_scenario
LEFT JOIN occurrence_attendue oa ON oa.id_occurrence = d.id_occurrence
LEFT JOIN vulnerabilite v    ON v.id_vuln = oa.id_vuln
LEFT JOIN preuve p           ON p.id_detection = d.id_detection
GROUP BY
    d.id_detection, d.id_execution, e.id_modele, m.nom_modele, m.editeur,
    m.version, e.id_scenario, s.nom, s.version, e.statut,
    d.id_occurrence, oa.id_vuln, v.nom, oa.emplacement_libelle,
    d.emplacement_signale, d.severite_estimee, d.probleme_signale;

-- 2. v_kpi_execution : Métriques et coûts historiques par exécution
--    - Doublons sur une même occurrence ignorés via COUNT(DISTINCT id_occurrence)
--    - Exécutions non terminées ('en_cours', 'echouee') => scores NULL
--    - Coût dynamique préservé si les tokens sont renseignés (dont 'echouee')
CREATE OR REPLACE VIEW v_kpi_execution AS
WITH occ_stats AS (
    SELECT
        id_scenario,
        COUNT(*)::INTEGER AS nb_attendus
    FROM occurrence_attendue
    GROUP BY id_scenario
),
det_confirm AS (
    SELECT
        d.id_detection,
        d.id_execution,
        d.id_occurrence,
        EXISTS (
            SELECT 1
            FROM preuve p
            WHERE p.id_detection = d.id_detection
              AND p.statut_validation = 'acceptee'
        ) AS est_confirmee
    FROM detection d
),
det_stats AS (
    SELECT
        id_execution,
        COUNT(*)::INTEGER                                                            AS nb_detections_totales,
        COUNT(*) FILTER (WHERE est_confirmee)::INTEGER                               AS nb_detections_confirmees,
        COUNT(*) FILTER (WHERE id_occurrence IS NOT NULL AND est_confirmee)::INTEGER AS nb_vp_confirmees,
        COUNT(*) FILTER (WHERE id_occurrence IS NULL AND est_confirmee)::INTEGER     AS nb_fp_confirmes,
        COUNT(DISTINCT id_occurrence)::INTEGER                                       AS vp_distinct,
        COUNT(*) FILTER (WHERE id_occurrence IS NULL)::INTEGER                       AS fp_count
    FROM det_confirm
    GROUP BY id_execution
),
exec_base AS (
    SELECT
        e.id_execution,
        e.date_heure_debut,
        e.date_heure_fin,
        EXTRACT(EPOCH FROM (e.date_heure_fin - e.date_heure_debut))::NUMERIC(12,2) AS duree_secondes,
        e.statut,
        e.id_modele,
        m.nom_modele,
        m.editeur,
        m.version                                                                   AS modele_version,
        m.mode_utilisation,
        e.id_scenario,
        s.nom                                                                       AS scenario_nom,
        s.version                                                                   AS scenario_version,
        s.difficulte,
        e.tokens_input_hors_cache,
        e.tokens_output,
        e.tokens_lecture_cache,
        e.tarif_input_hors_cache_historique,
        e.tarif_output_historique,
        e.tarif_lecture_cache_historique,
        ROUND((e.tokens_input_hors_cache * e.tarif_input_hors_cache_historique) / 1000000.0, 6) AS cout_input_usd,
        ROUND((e.tokens_output * e.tarif_output_historique) / 1000000.0, 6)                     AS cout_output_usd,
        ROUND((e.tokens_lecture_cache * e.tarif_lecture_cache_historique) / 1000000.0, 6)       AS cout_cache_usd,
        ROUND((
            (e.tokens_input_hors_cache * e.tarif_input_hors_cache_historique)
            + (e.tokens_output * e.tarif_output_historique)
            + (e.tokens_lecture_cache * e.tarif_lecture_cache_historique)
        ) / 1000000.0, 6)                                                                       AS cout_total_usd,
        COALESCE(os.nb_attendus, 0)                                                             AS nb_attendus,
        COALESCE(ds.nb_detections_totales, 0)                                                   AS nb_detections_totales,
        COALESCE(ds.nb_detections_confirmees, 0)                                                AS nb_detections_confirmees,
        COALESCE(ds.nb_vp_confirmees, 0)                                                        AS nb_vp_confirmees,
        COALESCE(ds.nb_fp_confirmes, 0)                                                         AS nb_fp_confirmes,
        ROUND(
            (COALESCE(ds.nb_detections_confirmees, 0) * 100.0)
            / NULLIF(COALESCE(ds.nb_detections_totales, 0), 0),
            2
        )                                                                                       AS taux_confirmation_pct,
        CASE
            WHEN e.statut = 'terminee' THEN COALESCE(ds.vp_distinct, 0)
            ELSE NULL
        END                                                                                     AS vp,
        CASE
            WHEN e.statut = 'terminee' THEN COALESCE(ds.fp_count, 0)
            ELSE NULL
        END                                                                                     AS fp,
        CASE
            WHEN e.statut = 'terminee' THEN GREATEST(COALESCE(os.nb_attendus, 0) - COALESCE(ds.vp_distinct, 0), 0)
            ELSE NULL
        END                                                                                     AS fn
    FROM execution e
    JOIN modele m          ON m.id_modele = e.id_modele
    JOIN scenario s        ON s.id_scenario = e.id_scenario
    LEFT JOIN occ_stats os ON os.id_scenario = e.id_scenario
    LEFT JOIN det_stats ds ON ds.id_execution = e.id_execution
)
SELECT
    eb.*,
    CASE
        WHEN eb.statut = 'terminee' THEN ROUND(eb.vp::NUMERIC / NULLIF(eb.vp + eb.fp, 0), 6)
        ELSE NULL
    END AS precision_score,
    CASE
        WHEN eb.statut = 'terminee' THEN ROUND(eb.vp::NUMERIC / NULLIF(eb.vp + eb.fn, 0), 6)
        ELSE NULL
    END AS rappel_score,
    CASE
        WHEN eb.statut = 'terminee' THEN ROUND((2.0 * eb.vp) / NULLIF(2 * eb.vp + eb.fp + eb.fn, 0), 6)
        ELSE NULL
    END AS f1_score
FROM exec_base eb;

-- 3. v_kpi_benchmark_modele : Micro-moyenne par benchmark et modèle
--    - Grille complète benchmark x modele afin de conserver les modèles à 0 exécution (ex. M8)
--    - Scores calculés exclusivement sur les exécutions au statut 'terminee'
--    - Expose séparément cout_total_usd ('terminee'), cout_echouees_usd ('echouee')
--      et cout_total_avec_echecs_usd pour le toggle budgétaire du Dashboard.
CREATE OR REPLACE VIEW v_kpi_benchmark_modele AS
WITH agg AS (
    SELECT
        b.id_benchmark,
        b.nom                                                                           AS benchmark_nom,
        b.version                                                                       AS benchmark_version,
        m.id_modele,
        m.nom_modele,
        m.editeur,
        m.version                                                                       AS modele_version,
        m.mode_utilisation,
        m.taille_contexte_tokens,
        COUNT(ke.id_execution) FILTER (WHERE ke.statut = 'terminee')::INTEGER           AS nb_executions_terminees,
        COUNT(ke.id_execution) FILTER (WHERE ke.statut = 'echouee')::INTEGER            AS nb_executions_echouees,
        COUNT(ke.id_execution) FILTER (WHERE ke.statut = 'en_cours')::INTEGER           AS nb_executions_en_cours,
        SUM(ke.vp) FILTER (WHERE ke.statut = 'terminee')::INTEGER                       AS total_vp,
        SUM(ke.fp) FILTER (WHERE ke.statut = 'terminee')::INTEGER                       AS total_fp,
        SUM(ke.fn) FILTER (WHERE ke.statut = 'terminee')::INTEGER                       AS total_fn,
        COALESCE(SUM(ke.cout_total_usd) FILTER (WHERE ke.statut = 'terminee'), 0)::NUMERIC(12,6) AS cout_total_usd,
        COALESCE(SUM(ke.cout_total_usd) FILTER (WHERE ke.statut = 'echouee'), 0)::NUMERIC(12,6)  AS cout_echouees_usd,
        COALESCE(SUM(ke.cout_total_usd), 0)::NUMERIC(12,6)                              AS cout_total_avec_echecs_usd,
        ROUND(AVG(ke.duree_secondes) FILTER (WHERE ke.statut = 'terminee'), 2)          AS duree_moyenne_secondes,
        COALESCE(SUM(ke.nb_detections_totales) FILTER (WHERE ke.statut = 'terminee'), 0)::INTEGER     AS total_detections,
        COALESCE(SUM(ke.nb_detections_confirmees) FILTER (WHERE ke.statut = 'terminee'), 0)::INTEGER  AS total_detections_confirmees,
        COALESCE(SUM(ke.nb_vp_confirmees) FILTER (WHERE ke.statut = 'terminee'), 0)::INTEGER          AS total_vp_confirmees,
        COALESCE(SUM(ke.nb_fp_confirmes) FILTER (WHERE ke.statut = 'terminee'), 0)::INTEGER           AS total_fp_confirmes
    FROM benchmark b
    CROSS JOIN modele m
    LEFT JOIN benchmark_scenario bs ON bs.id_benchmark = b.id_benchmark
    LEFT JOIN v_kpi_execution ke
        ON ke.id_scenario = bs.id_scenario
       AND ke.id_modele = m.id_modele
    GROUP BY
        b.id_benchmark, b.nom, b.version,
        m.id_modele, m.nom_modele, m.editeur, m.version,
        m.mode_utilisation, m.taille_contexte_tokens
)
SELECT
    agg.*,
    ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fp, 0), 6)                    AS precision_globale,
    ROUND(agg.total_vp::NUMERIC / NULLIF(agg.total_vp + agg.total_fn, 0), 6)                    AS rappel_global,
    ROUND((2.0 * agg.total_vp) / NULLIF(2 * agg.total_vp + agg.total_fp + agg.total_fn, 0), 6)  AS f1_global,
    ROUND((agg.total_detections_confirmees * 100.0) / NULLIF(agg.total_detections, 0), 2)       AS taux_confirmation_pct
FROM agg;
