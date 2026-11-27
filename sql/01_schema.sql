-- ============================================================================
-- Eval-IoT — Phase 1 : Schéma relationnel PostgreSQL 16 (9 tables en 3FN)
-- Exécution automatique par Docker (/docker-entrypoint-initdb.d) et sur Neon.
-- ============================================================================

-- 1. MODELE : LLM évalués (tarifs courants en USD par million de tokens)
CREATE TABLE IF NOT EXISTS modele (
    id_modele                      SERIAL PRIMARY KEY,
    nom_modele                     VARCHAR(100) NOT NULL,
    editeur                        VARCHAR(100) NOT NULL,
    version                        VARCHAR(50)  NOT NULL,
    taille_contexte_tokens         INTEGER      NOT NULL CHECK (taille_contexte_tokens > 0),
    mode_utilisation               VARCHAR(10)  NOT NULL CHECK (mode_utilisation IN ('API', 'local')),
    tarif_input_hors_cache_million NUMERIC(10,4) NOT NULL CHECK (tarif_input_hors_cache_million >= 0),
    tarif_output_million           NUMERIC(10,4) NOT NULL CHECK (tarif_output_million >= 0),
    tarif_lecture_cache_million    NUMERIC(10,4) NOT NULL CHECK (tarif_lecture_cache_million >= 0),
    CONSTRAINT uq_modele_nom_version UNIQUE (nom_modele, version) --unicité des entrée 
);

-- 2. BENCHMARK : Suites de tests (version optionnelle ; PostgreSQL 15+ NULLS NOT DISTINCT)
CREATE TABLE IF NOT EXISTS benchmark (
    id_benchmark SERIAL PRIMARY KEY,
    nom          VARCHAR(150) NOT NULL,
    version      VARCHAR(50),
    CONSTRAINT uq_benchmark_nom_version UNIQUE NULLS NOT DISTINCT (nom, version)
);

-- 3. SCENARIO : Cas de tests IoT versionnés
CREATE TABLE IF NOT EXISTS scenario (
    id_scenario SERIAL PRIMARY KEY,
    nom         VARCHAR(150) NOT NULL,
    description TEXT         NOT NULL,
    version     VARCHAR(50)  NOT NULL,
    difficulte  VARCHAR(20)  NOT NULL CHECK (difficulte IN ('facile', 'moyenne', 'difficile', 'expert')),
    CONSTRAINT uq_scenario_nom_version UNIQUE (nom, version)
);

-- 4. BENCHMARK_SCENARIO : Table de jonction N:N
CREATE TABLE IF NOT EXISTS benchmark_scenario (
    id_benchmark INTEGER NOT NULL REFERENCES benchmark(id_benchmark) ON DELETE CASCADE,
    id_scenario  INTEGER NOT NULL REFERENCES scenario(id_scenario)   ON DELETE CASCADE,
    PRIMARY KEY (id_benchmark, id_scenario)
);

-- 5. VULNERABILITE : Catalogue générique de failles (indépendant des scénarios)
CREATE TABLE IF NOT EXISTS vulnerabilite (
    id_vuln       SERIAL PRIMARY KEY,
    nom           VARCHAR(150) NOT NULL,
    description   TEXT         NOT NULL,
    severite      VARCHAR(20)  NOT NULL CHECK (severite IN ('faible', 'moyenne', 'haute', 'critique')),
    categorie     VARCHAR(100) NOT NULL,
    reference_cve VARCHAR(50),
    CONSTRAINT uq_vulnerabilite_nom UNIQUE (nom)
);

-- 6. OCCURRENCE_ATTENDUE : Vérité terrain contextualisée par scénario et équipement
CREATE TABLE IF NOT EXISTS occurrence_attendue (
    id_occurrence       SERIAL PRIMARY KEY,
    emplacement_libelle VARCHAR(255) NOT NULL,
    id_scenario         INTEGER      NOT NULL REFERENCES scenario(id_scenario)   ON DELETE CASCADE, --supprime si parent effacé
    id_vuln             INTEGER      NOT NULL REFERENCES vulnerabilite(id_vuln)  ON DELETE RESTRICT, --block la suppression de la donnée parente 
    CONSTRAINT uq_occurrence_scenario_vuln_emp UNIQUE (id_scenario, id_vuln, emplacement_libelle)
);

-- 7. EXECUTION : Essai d'un modèle sur un scénario (tarifs historiques figés)
CREATE TABLE IF NOT EXISTS execution (
    id_execution                      SERIAL PRIMARY KEY,
    date_heure_debut                  TIMESTAMP     NOT NULL,
    date_heure_fin                    TIMESTAMP,
    statut                            VARCHAR(20)   NOT NULL CHECK (statut IN ('en_cours', 'terminee', 'echouee')),
    tokens_input_hors_cache           INTEGER       CHECK (tokens_input_hors_cache IS NULL OR tokens_input_hors_cache >= 0),
    tokens_output                     INTEGER       CHECK (tokens_output IS NULL OR tokens_output >= 0),
    tokens_lecture_cache              INTEGER       CHECK (tokens_lecture_cache IS NULL OR tokens_lecture_cache >= 0),
    tarif_input_hors_cache_historique NUMERIC(10,4) NOT NULL CHECK (tarif_input_hors_cache_historique >= 0),
    tarif_output_historique           NUMERIC(10,4) NOT NULL CHECK (tarif_output_historique >= 0),
    tarif_lecture_cache_historique    NUMERIC(10,4) NOT NULL CHECK (tarif_lecture_cache_historique >= 0),
    id_modele                         INTEGER       NOT NULL REFERENCES modele(id_modele)     ON DELETE RESTRICT,
    id_scenario                       INTEGER       NOT NULL REFERENCES scenario(id_scenario) ON DELETE RESTRICT,
    CONSTRAINT uq_execution_modele_scen_debut UNIQUE (id_modele, id_scenario, date_heure_debut), --unicité
    CONSTRAINT chk_execution_dates CHECK (date_heure_fin IS NULL OR date_heure_fin >= date_heure_debut), 
    CONSTRAINT chk_execution_terminee_complete CHECK (
        statut <> 'terminee'
        OR (
            date_heure_fin IS NOT NULL
            AND tokens_input_hors_cache IS NOT NULL
            AND tokens_output IS NOT NULL
            AND tokens_lecture_cache IS NOT NULL
        )
    )--terminé doit avoir un cout total etc 
);

-- 8. DETECTION : Alerte levée par le modèle (id_occurrence NULL => Faux Positif)
CREATE TABLE IF NOT EXISTS detection (
    id_detection        SERIAL PRIMARY KEY,
    emplacement_signale VARCHAR(255) NOT NULL,
    severite_estimee    VARCHAR(20)  NOT NULL CHECK (severite_estimee IN ('faible', 'moyenne', 'haute', 'critique')),
    probleme_signale    VARCHAR(255) NOT NULL,
    id_execution        INTEGER      NOT NULL REFERENCES execution(id_execution)            ON DELETE CASCADE,
    id_occurrence       INTEGER      REFERENCES occurrence_attendue(id_occurrence)          ON DELETE SET NULL --si la ref est supprimé le champs devient nulle 
);

-- 9. PREUVE : Traces d'outils cyber justifiant une détection
CREATE TABLE IF NOT EXISTS preuve (
    id_preuve         SERIAL PRIMARY KEY,
    outil             VARCHAR(100) NOT NULL,
    commande          TEXT         NOT NULL,
    resultat          TEXT         NOT NULL,
    horodatage        TIMESTAMP    NOT NULL,
    statut_validation VARCHAR(20)  NOT NULL DEFAULT 'non_verifiee'
                      CHECK (statut_validation IN ('acceptee', 'rejetee', 'non_verifiee')),
    id_detection      INTEGER      NOT NULL REFERENCES detection(id_detection) ON DELETE CASCADE
);

-- ============================================================================
-- Index sur les clés étrangères et colonnes de filtrage fréquentes
-- Note : idx_occurrence_attendue_scenario et idx_execution_modele_scenario ont été
-- retirés car déjà couverts en préfixe par les contraintes UNIQUE correspondantes.
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_benchmark_scenario_scenario    ON benchmark_scenario(id_scenario);
CREATE INDEX IF NOT EXISTS idx_occurrence_attendue_vuln       ON occurrence_attendue(id_vuln);
CREATE INDEX IF NOT EXISTS idx_execution_scenario             ON execution(id_scenario);
CREATE INDEX IF NOT EXISTS idx_execution_statut               ON execution(statut);
CREATE INDEX IF NOT EXISTS idx_detection_execution            ON detection(id_execution);
CREATE INDEX IF NOT EXISTS idx_detection_occurrence           ON detection(id_occurrence);
CREATE INDEX IF NOT EXISTS idx_preuve_detection               ON preuve(id_detection);
CREATE INDEX IF NOT EXISTS idx_preuve_statut                  ON preuve(statut_validation);

-- Index couvrants haute performance (Index-Only Scan pour v_kpi_execution, RG-08 & tris chronologiques)
CREATE INDEX IF NOT EXISTS idx_preuve_detection_statut        ON preuve(id_detection, statut_validation);
CREATE INDEX IF NOT EXISTS idx_detection_exec_occ             ON detection(id_execution, id_occurrence);
CREATE INDEX IF NOT EXISTS idx_execution_debut_id_desc        ON execution(date_heure_debut DESC, id_execution DESC);


