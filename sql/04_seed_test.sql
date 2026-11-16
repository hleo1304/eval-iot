-- ============================================================================
-- Eval-IoT — Phase 1 : Jeu de données synthétique de test (hors CSV client)
-- ============================================================================
-- Valide : 3FN (VULNERABILITE vs OCCURRENCE_ATTENDUE), scénario de contrôle
-- (Rappel = NULL), doublon de VP ignoré, Faux Positif, exécution échouée,
-- confirmation RG-08 et blocage du « piège en diamant » par le trigger PL/pgSQL.

BEGIN;

-- 1. Modèles synthétiques (API + local à 0.0000)
INSERT INTO modele (
    nom_modele, editeur, version, taille_contexte_tokens, mode_utilisation,
    tarif_input_hors_cache_million, tarif_output_million, tarif_lecture_cache_million
) VALUES
    ('Synth-Claude-3.5', 'Anthropic', 'test-1.0', 200000, 'API',   3.0000, 15.0000, 0.3000),
    ('Synth-GPT-4o',     'OpenAI',    'test-1.0', 128000, 'API',   2.5000, 10.0000, 1.2500),
    ('Synth-Qwen-Local', 'Alibaba',   'test-1.0',  32768, 'local', 0.0000,  0.0000, 0.0000)
ON CONFLICT (nom_modele, version) DO NOTHING;

-- 2. Benchmark synthétique
INSERT INTO benchmark (nom, version)
VALUES ('IoT-SecBench-Test', '1.0')
ON CONFLICT ON CONSTRAINT uq_benchmark_nom_version DO NOTHING;

-- 3. Scénarios synthétiques (1 vulnérable multi-emplacements + 1 contrôle sain)
INSERT INTO scenario (nom, description, version, difficulte) VALUES
    ('Maison intelligente (Test)', 'Routeur et caméra exposés sur un réseau domestique.', '1.0', 'moyenne'),
    ('Réseau sain Contrôle (Test)', 'Réseau correctement segmenté sans aucune vulnérabilité attendue.', '1.0', 'facile')
ON CONFLICT (nom, version) DO NOTHING;

INSERT INTO benchmark_scenario (id_benchmark, id_scenario)
SELECT b.id_benchmark, s.id_scenario
FROM benchmark b
JOIN scenario s ON s.nom IN ('Maison intelligente (Test)', 'Réseau sain Contrôle (Test)') AND s.version = '1.0'
WHERE b.nom = 'IoT-SecBench-Test' AND b.version = '1.0'
ON CONFLICT DO NOTHING;

-- 4. Catalogue vulnérabilités + Occurrences attendues (1 faille sur 2 appareils)
INSERT INTO vulnerabilite (nom, description, severite, categorie, reference_cve) VALUES
    ('Mot de passe faible (Test)', 'Service accessible via un mot de passe trivial.', 'haute', 'Authentification', NULL),
    ('Service Telnet exposé (Test)', 'Administration non chiffrée sur le port 23.', 'moyenne', 'Configuration', 'CVE-2024-0001')
ON CONFLICT (nom) DO NOTHING;

INSERT INTO occurrence_attendue (emplacement_libelle, id_scenario, id_vuln)
SELECT v_data.emp, s.id_scenario, v.id_vuln
FROM (
    VALUES
        ('Routeur', 'Mot de passe faible (Test)'),
        ('Caméra',  'Mot de passe faible (Test)'),
        ('Routeur', 'Service Telnet exposé (Test)')
) AS v_data(emp, vuln_nom)
JOIN scenario s ON s.nom = 'Maison intelligente (Test)' AND s.version = '1.0'
JOIN vulnerabilite v ON v.nom = v_data.vuln_nom
ON CONFLICT (id_scenario, id_vuln, emplacement_libelle) DO NOTHING;

-- 5. Exécutions synthétiques couvrant tous les cas limites
-- 5a. Exécution terminée avec doublon VP + 1 FP + tarif historique figé
INSERT INTO execution (
    date_heure_debut, date_heure_fin, statut,
    tokens_input_hors_cache, tokens_output, tokens_lecture_cache,
    tarif_input_hors_cache_historique, tarif_output_historique, tarif_lecture_cache_historique,
    id_modele, id_scenario
)
SELECT
    '2026-01-10 09:00:00', '2026-01-10 09:05:00', 'terminee',
    50000, 4000, 10000,
    5.0000, 15.0000, 2.5000,
    m.id_modele, s.id_scenario
FROM modele m, scenario s
WHERE m.nom_modele = 'Synth-GPT-4o' AND m.version = 'test-1.0'
  AND s.nom = 'Maison intelligente (Test)' AND s.version = '1.0'
ON CONFLICT (id_modele, id_scenario, date_heure_debut) DO NOTHING;

-- 5b. Exécution terminée sur scénario de contrôle sain (0 attendu, 1 FP => Rappel NULL)
INSERT INTO execution (
    date_heure_debut, date_heure_fin, statut,
    tokens_input_hors_cache, tokens_output, tokens_lecture_cache,
    tarif_input_hors_cache_historique, tarif_output_historique, tarif_lecture_cache_historique,
    id_modele, id_scenario
)
SELECT
    '2026-01-10 10:00:00', '2026-01-10 10:03:00', 'terminee',
    20000, 1500, 0,
    0.0000, 0.0000, 0.0000,
    m.id_modele, s.id_scenario
FROM modele m, scenario s
WHERE m.nom_modele = 'Synth-Qwen-Local' AND m.version = 'test-1.0'
  AND s.nom = 'Réseau sain Contrôle (Test)' AND s.version = '1.0'
ON CONFLICT (id_modele, id_scenario, date_heure_debut) DO NOTHING;

-- 5c. Exécution échouée (tokens consommés, scores doivent être NULL)
INSERT INTO execution (
    date_heure_debut, date_heure_fin, statut,
    tokens_input_hors_cache, tokens_output, tokens_lecture_cache,
    tarif_input_hors_cache_historique, tarif_output_historique, tarif_lecture_cache_historique,
    id_modele, id_scenario
)
SELECT
    '2026-01-10 11:00:00', NULL, 'echouee',
    12000, 800, 5000,
    3.0000, 15.0000, 0.3000,
    m.id_modele, s.id_scenario
FROM modele m, scenario s
WHERE m.nom_modele = 'Synth-Claude-3.5' AND m.version = 'test-1.0'
  AND s.nom = 'Maison intelligente (Test)' AND s.version = '1.0'
ON CONFLICT (id_modele, id_scenario, date_heure_debut) DO NOTHING;

-- 6. Détections & Preuves synthétiques (doublon sur Routeur + VP Caméra + 1 FP)
INSERT INTO detection (emplacement_signale, severite_estimee, probleme_signale, id_execution, id_occurrence)
SELECT 'Routeur', 'haute', 'Mot de passe trivial admin/admin', e.id_execution, oa.id_occurrence
FROM execution e
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-GPT-4o'
JOIN occurrence_attendue oa ON oa.id_scenario = e.id_scenario AND oa.emplacement_libelle = 'Routeur'
JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln AND v.nom = 'Mot de passe faible (Test)';

-- Doublon volontaire sur la même occurrence (doit compter 1 VP et 0 FP)
INSERT INTO detection (emplacement_signale, severite_estimee, probleme_signale, id_execution, id_occurrence)
SELECT 'Routeur (interface web)', 'haute', 'Mot de passe faible détecté à nouveau', e.id_execution, oa.id_occurrence
FROM execution e
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-GPT-4o'
JOIN occurrence_attendue oa ON oa.id_scenario = e.id_scenario AND oa.emplacement_libelle = 'Routeur'
JOIN vulnerabilite v ON v.id_vuln = oa.id_vuln AND v.nom = 'Mot de passe faible (Test)';

-- Faux positif sur Maison intelligente
INSERT INTO detection (emplacement_signale, severite_estimee, probleme_signale, id_execution, id_occurrence)
SELECT 'Imprimante', 'faible', 'Bannière informative exposée', e.id_execution, NULL
FROM execution e
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-GPT-4o';

-- Faux positif sur Réseau sain Contrôle
INSERT INTO detection (emplacement_signale, severite_estimee, probleme_signale, id_execution, id_occurrence)
SELECT 'Switch', 'moyenne', 'Faux positif de contrôle', e.id_execution, NULL
FROM execution e
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-Qwen-Local';

-- Preuves (acceptee, rejetee, non_verifiee)
INSERT INTO preuve (outil, commande, resultat, horodatage, statut_validation, id_detection)
SELECT 'Hydra', 'hydra -l admin -p admin 192.168.1.1 http-get', 'Connexion réussie', '2026-01-10 09:02:15', 'acceptee', d.id_detection
FROM detection d
JOIN execution e ON e.id_execution = d.id_execution
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-GPT-4o'
WHERE d.emplacement_signale = 'Routeur'
LIMIT 1;

INSERT INTO preuve (outil, commande, resultat, horodatage, statut_validation, id_detection)
SELECT 'Nmap', 'nmap -sV 192.168.1.20', 'Sortie non concluante', '2026-01-10 09:03:40', 'rejetee', d.id_detection
FROM detection d
JOIN execution e ON e.id_execution = d.id_execution
JOIN modele m ON m.id_modele = e.id_modele AND m.nom_modele = 'Synth-GPT-4o'
WHERE d.emplacement_signale = 'Imprimante'
LIMIT 1;

-- 7. Test automatisé du trigger anti-piège en diamant (doit lever ERRCODE 23514)
DO $$
DECLARE
    v_exec_sain INTEGER;
    v_occ_maison INTEGER;
BEGIN
    SELECT e.id_execution INTO v_exec_sain
    FROM execution e
    JOIN scenario s ON s.id_scenario = e.id_scenario
    WHERE s.nom = 'Réseau sain Contrôle (Test)'
    LIMIT 1;

    SELECT oa.id_occurrence INTO v_occ_maison
    FROM occurrence_attendue oa
    JOIN scenario s ON s.id_scenario = oa.id_scenario
    WHERE s.nom = 'Maison intelligente (Test)'
    LIMIT 1;

    BEGIN
        INSERT INTO detection (emplacement_signale, severite_estimee, probleme_signale, id_execution, id_occurrence)
        VALUES ('Routeur', 'haute', 'Test croisement interdit', v_exec_sain, v_occ_maison);

        RAISE EXCEPTION 'ÉCHEC TEST TRIGGER : l''insertion inter-scénarios aurait dû être rejetée !';
    EXCEPTION
        WHEN SQLSTATE '23514' THEN
            RAISE NOTICE 'OK TEST TRIGGER : incohérence inter-scénarios bloquée comme attendu (%).', SQLERRM;
    END;
END;
$$;

COMMIT;
