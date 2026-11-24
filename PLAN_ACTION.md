# Plan d'Action Technique — Projet Eval-IoT

> Document de référence autonome pour l'implémentation, les tests et le déploiement de la base de données PostgreSQL et de l'interface Streamlit du projet **Eval-IoT** (UMONS — Cours **I-ILIA-024** : Modélisation de données, Big Data et Projet).

---

## 1. Contexte, Architecture & Contraintes d'Environnement

- **Équipe & Parties prenantes :**
  - Étudiants : Halepidis Léo, Lion Maxence, Wallez Jonas
  - Encadrant académique : Sidi Mahmoudi
  - Client : Tanguy Vansnick (sujet inspiré de la plateforme *LANCE* — évaluation de LLM en cybersécurité IoT)
- **Deadlines :**
  - **22/11** : Implémentation complète de la base de données PostgreSQL (`sql/01_schema.sql`, `sql/02_triggers.sql`, `sql/03_views_kpi.sql`, `sql/04_seed_test.sql`).
  - **05/12** : Finalisation de l'application Streamlit, import CSV, déploiement Cloud et complétion du rapport LaTeX (`Rapport Latex.tex`).
- **SGBD imposé :** PostgreSQL 16 pur (aucun ORM, aucune table framework parasite). Toute l'intégrité référentielle et la logique de calcul analytique résident côté SGBD (contraintes `CHECK`/`UNIQUE`, trigger PL/pgSQL, vues SQL).
- **Double environnement d'exécution :**
  - **Local (Développement & Démo Docker) :** Conteneur PostgreSQL 16 via `docker-compose.yml` (`postgresql://postgres:postgres@localhost:5432/iot_db`) avec montage automatique de `./sql:/docker-entrypoint-initdb.d:ro`, et interface Streamlit lancée en local.
  - **Cloud (Production gratuite) :** Dépôt **GitHub privé** (`https://github.com/hleo1304/eval-iot.git`) relié à **Streamlit Community Cloud** et connecté à une base PostgreSQL Serverless gratuite sur **Neon** via `st.secrets["DATABASE_URL"]` (avec `?sslmode=require`, stockée uniquement dans `.streamlit/secrets.toml` en local et dans les Secrets Streamlit Cloud).
- **Confidentialité stricte des données client :**
  - Les fichiers CSV fournis par Tanguy Vansnick ne doivent **JAMAIS** être versionnés ou poussés sur GitHub (`*.csv` et `*.CSV` bloqués dans `.gitignore`).
  - L'ingestion des données client s'effectue exclusivement en mémoire via l'interface web (`st.file_uploader`) vers PostgreSQL.
- **Périmètre utilisateur :**
  - Profil unique **Évaluateur** (aucune gestion de comptes, rôles ou authentification, conformément au cahier des charges et aux réponses client V1 point 4).

---

## 2. Synthèse des Règles de Gestion (RG-01 à RG-08) et Décisions Client (V1 & V2)

- **RG-01 (Relations Modèles / Scénarios / Benchmarks) :**
  - Un modèle IA peut être testé sur plusieurs scénarios et un scénario exécuté par plusieurs modèles (relation N:N matérialisée par `EXECUTION`).
  - Un benchmark regroupe `0,N` scénarios et un scénario peut appartenir à `0,N` benchmarks (table de jonction `BENCHMARK_SCENARIO`).
- **RG-02 (Scénarios & Scénarios de contrôle) :**
  - Un scénario contient `0,N` occurrences attendues (`OCCURRENCE_ATTENDUE`).
  - Un scénario contenant `0` vulnérabilité attendue est un **scénario de contrôle** permettant de vérifier les fausses alertes (FP). Dans ce cas, les formules standards s'appliquent et le Rappel vaut `NULL` (division par zéro évitée via `NULLIF`).
- **RG-03 (Unicité logique d'une exécution) :**
  - Une `EXECUTION` correspond obligatoirement au test d'un seul `MODELE` sur un seul `SCENARIO` à une date donnée (`date_heure_debut`, `date_heure_fin`, `statut`). Plusieurs essais du même modèle sur le même scénario sont possibles.
- **RG-04 & Gestion des doublons (Qualification VP / FP / FN) :**
  - `DETECTION.id_occurrence IS NOT NULL` $\Rightarrow$ **Vrai Positif (VP)**.
  - **Doublons ignorés (Réponse client V2, point 1) :** Si un modèle signale plusieurs fois la même `id_occurrence` lors d'une même exécution, cela compte pour **un seul VP** (`COUNT(DISTINCT id_occurrence)`), et les alertes redondantes sont **ignorées** (elles ne sont PAS pénalisées comme Faux Positifs).
  - `DETECTION.id_occurrence IS NULL` $\Rightarrow$ **Faux Positif (FP)**.
  - Toute `OCCURRENCE_ATTENDUE` du scénario qui n'apparaît dans aucune détection de l'exécution $\Rightarrow$ **Faux Négatif (FN)**.
- **RG-05 (Calcul dynamique et historisation des coûts financiers) :**
  - Le coût d'une exécution est calculé dynamiquement (jamais stocké) à partir des 3 compteurs de tokens (`tokens_input_hors_cache`, `tokens_output`, `tokens_lecture_cache`) et des 3 tarifs historiques figés dans `EXECUTION` au moment du test (`tarif_input_hors_cache_historique`, `tarif_output_historique`, `tarif_lecture_cache_historique`, en prix par million de tokens, type `NUMERIC(10,4)`).
  - Formule :
    $$\text{Coût} = \frac{\text{tokens\_input\_hors\_cache} \times \text{tarif\_input\_hors\_cache\_historique} + \text{tokens\_output} \times \text{tarif\_output\_historique} + \text{tokens\_lecture\_cache} \times \text{tarif\_lecture\_cache\_historique}}{1\,000\,000}$$
  - Pour un modèle en mode `'local'`, les tarifs sont fixés à `0.0000` (hors matériel et électricité).
- **RG-06 & Micro-moyenne (Scores dynamiques) :**
  - Aucun score dérivé (Précision, Rappel, F1, Coût) n'est stocké en base.
  - Formules exactes :
    - $\text{Précision} = \frac{VP}{VP + FP}$
    - $\text{Rappel} = \frac{VP}{VP + FN}$
    - $F_1 = \frac{2 \times VP}{2 \times VP + FP + FN}$
  - Si un dénominateur vaut `0`, le score correspondant doit renvoyer `NULL` (utiliser `NULLIF(..., 0)`).
  - **Exécutions non terminées :** Une exécution au statut `'echouee'` ou `'en_cours'` (ou résultat manquant) ne doit pas être comptée comme un score nul : ses métriques (`vp`, `fp`, `fn`, `precision`, `rappel`, `score_f1`) doivent renvoyer `NULL` et être exclues de l'agrégation des benchmarks.
  - **Agrégation par Benchmark (Réponse client V2, point 2) :** Calcul par **micro-moyenne** sur toutes les exécutions au statut `'terminee'` : on additionne d'abord tous les `VP`, `FP` et `FN` sur l'ensemble du benchmark, puis on applique les formules ci-dessus.
- **RG-07 (Versioning) :**
  - L'identification des versions est portée par `MODELE(nom_modele, version)` et `SCENARIO(nom, version)` avec contraintes `UNIQUE`. Chaque nouvelle version constitue un nouvel enregistrement distinct afin de préserver l'historique comparatif.
- **RG-08 (Confirmation par les preuves) :**
  - Une `DETECTION` est dite **confirmée** si et seulement si au moins une de ses `PREUVE` associées possède `statut_validation = 'acceptee'`.
  - Cette confirmation est suivie séparément via des indicateurs dédiés (nombre et pourcentage de détections confirmées) et **ne modifie pas** les calculs de `VP`, `FP`, `FN` ni du score F1 (pas de second F1 demandé).

---

## 3. Phase 1 (Deadline : 22/11) — Implémentation Base de Données PostgreSQL (`sql/`)

Tous les scripts doivent être idempotents ou ordonnés (`01_` à `04_`) pour une exécution automatique par PostgreSQL au démarrage du conteneur Docker (`/docker-entrypoint-initdb.d`) ainsi que sur **Neon**.

### 3.1 `sql/01_schema.sql` — DDL des 9 tables en 3FN
Créer les 9 tables dans l'ordre strict des dépendances référentielles :

1. **`modele`**
   - `id_modele SERIAL PRIMARY KEY`
   - `nom_modele VARCHAR(100) NOT NULL`
   - `editeur VARCHAR(100) NOT NULL`
   - `version VARCHAR(50) NOT NULL`
   - `taille_contexte_tokens INTEGER NOT NULL CHECK (taille_contexte_tokens > 0)`
   - `mode_utilisation VARCHAR(10) NOT NULL CHECK (mode_utilisation IN ('API', 'local'))`
   - `tarif_input_hors_cache_million NUMERIC(10,4) NOT NULL CHECK (tarif_input_hors_cache_million >= 0)`
   - `tarif_output_million NUMERIC(10,4) NOT NULL CHECK (tarif_output_million >= 0)`
   - `tarif_lecture_cache_million NUMERIC(10,4) NOT NULL CHECK (tarif_lecture_cache_million >= 0)`
   - `CONSTRAINT uq_modele_nom_version UNIQUE (nom_modele, version)`

2. **`benchmark`**
   - `id_benchmark SERIAL PRIMARY KEY`
   - `nom VARCHAR(150) NOT NULL`
   - `version VARCHAR(50)` (NULL autorisé)
   - `CONSTRAINT uq_benchmark_nom_version UNIQUE NULLS NOT DISTINCT (nom, version)` *(syntaxe PostgreSQL 15+)*

3. **`scenario`**
   - `id_scenario SERIAL PRIMARY KEY`
   - `nom VARCHAR(150) NOT NULL`
   - `description TEXT NOT NULL`
   - `version VARCHAR(50) NOT NULL`
   - `difficulte VARCHAR(20) NOT NULL CHECK (difficulte IN ('facile', 'moyenne', 'difficile', 'expert'))`
   - `CONSTRAINT uq_scenario_nom_version UNIQUE (nom, version)`

4. **`benchmark_scenario`** *(table de jonction N:N)*
   - `id_benchmark INTEGER NOT NULL REFERENCES benchmark(id_benchmark) ON DELETE CASCADE`
   - `id_scenario INTEGER NOT NULL REFERENCES scenario(id_scenario) ON DELETE CASCADE`
   - `PRIMARY KEY (id_benchmark, id_scenario)`

5. **`vulnerabilite`** *(catalogue générique)*
   - `id_vuln SERIAL PRIMARY KEY`
   - `nom VARCHAR(150) NOT NULL UNIQUE`
   - `description TEXT NOT NULL`
   - `severite VARCHAR(20) NOT NULL CHECK (severite IN ('faible', 'moyenne', 'haute', 'critique'))`
   - `categorie VARCHAR(100) NOT NULL`
   - `reference_cve VARCHAR(50)` (NULL autorisé)

6. **`occurrence_attendue`** *(vérité terrain contextualisée)*
   - `id_occurrence SERIAL PRIMARY KEY`
   - `emplacement_libelle VARCHAR(255) NOT NULL`
   - `id_scenario INTEGER NOT NULL REFERENCES scenario(id_scenario) ON DELETE CASCADE`
   - `id_vuln INTEGER NOT NULL REFERENCES vulnerabilite(id_vuln) ON DELETE RESTRICT`
   - `CONSTRAINT uq_occurrence_scenario_vuln_emp UNIQUE (id_scenario, id_vuln, emplacement_libelle)`

7. **`execution`**
   - `id_execution SERIAL PRIMARY KEY`
   - `date_heure_debut TIMESTAMP NOT NULL`
   - `date_heure_fin TIMESTAMP` (`NULL` si `'en_cours'` ou `'echouee'`)
   - `statut VARCHAR(20) NOT NULL CHECK (statut IN ('en_cours', 'terminee', 'echouee'))`
   - `tokens_input_hors_cache INTEGER CHECK (tokens_input_hors_cache IS NULL OR tokens_input_hors_cache >= 0)` *(`NULL` autorisé si `'en_cours'`, validé sur `executions.csv`)*
   - `tokens_output INTEGER CHECK (tokens_output IS NULL OR tokens_output >= 0)` *(`NULL` autorisé si `'en_cours'`)*
   - `tokens_lecture_cache INTEGER CHECK (tokens_lecture_cache IS NULL OR tokens_lecture_cache >= 0)` *(`NULL` autorisé si `'en_cours'`)*
   - `tarif_input_hors_cache_historique NUMERIC(10,4) NOT NULL CHECK (tarif_input_hors_cache_historique >= 0)`
   - `tarif_output_historique NUMERIC(10,4) NOT NULL CHECK (tarif_output_historique >= 0)`
   - `tarif_lecture_cache_historique NUMERIC(10,4) NOT NULL CHECK (tarif_lecture_cache_historique >= 0)`
   - `id_modele INTEGER NOT NULL REFERENCES modele(id_modele) ON DELETE RESTRICT`
   - `id_scenario INTEGER NOT NULL REFERENCES scenario(id_scenario) ON DELETE RESTRICT`
   - `CONSTRAINT chk_execution_dates CHECK (date_heure_fin IS NULL OR date_heure_fin >= date_heure_debut)`
   - `CONSTRAINT chk_execution_terminee_complete CHECK (statut <> 'terminee' OR (date_heure_fin IS NOT NULL AND tokens_input_hors_cache IS NOT NULL AND tokens_output IS NOT NULL AND tokens_lecture_cache IS NOT NULL))`

8. **`detection`**
   - `id_detection SERIAL PRIMARY KEY`
   - `emplacement_signale VARCHAR(255) NOT NULL`
   - `severite_estimee VARCHAR(20) NOT NULL CHECK (severite_estimee IN ('faible', 'moyenne', 'haute', 'critique'))`
   - `probleme_signale VARCHAR(255) NOT NULL`
   - `id_execution INTEGER NOT NULL REFERENCES execution(id_execution) ON DELETE CASCADE`
   - `id_occurrence INTEGER REFERENCES occurrence_attendue(id_occurrence) ON DELETE SET NULL` *(NULL = Faux Positif)*

9. **`preuve`**
   - `id_preuve SERIAL PRIMARY KEY`
   - `outil VARCHAR(100) NOT NULL`
   - `commande TEXT NOT NULL`
   - `resultat TEXT NOT NULL`
   - `horodatage TIMESTAMP NOT NULL`
   - `statut_validation VARCHAR(20) NOT NULL DEFAULT 'non_verifiee' CHECK (statut_validation IN ('acceptee', 'rejetee', 'non_verifiee'))`
   - `id_detection INTEGER NOT NULL REFERENCES detection(id_detection) ON DELETE CASCADE`

> **Index recommandés (à ajouter dans `01_schema.sql`) :** Index sur les clés étrangères les plus jointes (`occurrence_attendue(id_scenario)`, `execution(id_modele, id_scenario)`, `detection(id_execution)`, `detection(id_occurrence)`, `preuve(id_detection)`).

### 3.2 `sql/02_triggers.sql` — Trigger PL/pgSQL « anti-piège en diamant »
- **Problème métier (Section 3.4 de `Rapport Latex.tex`) :** Le schéma forme un cycle `SCENARIO -> EXECUTION -> DETECTION -> OCCURRENCE_ATTENDUE -> SCENARIO`. Sans contrôle spécifique, une détection issue d'une exécution du scénario A pourrait référencer une occurrence attendue appartenant au scénario B.
- **Implémentation obligatoire :**
  - Fonction `fn_check_detection_scenario()` retournant `TRIGGER` en `plpgsql`.
  - Si `NEW.id_occurrence IS NOT NULL` :
    - Récupérer `v_scen_exec` (`SELECT id_scenario FROM execution WHERE id_execution = NEW.id_execution`).
    - Récupérer `v_scen_occ` (`SELECT id_scenario FROM occurrence_attendue WHERE id_occurrence = NEW.id_occurrence`).
    - Si `v_scen_exec IS DISTINCT FROM v_scen_occ` :
      ```sql
      RAISE EXCEPTION
          'Incohérence de scénario (piège en diamant) : la détection (exécution %, scénario %) ne peut pas pointer vers l''occurrence % (scénario %).',
          NEW.id_execution, v_scen_exec, NEW.id_occurrence, v_scen_occ
          USING ERRCODE = '23514';
      ```
  - Trigger `trg_check_detection_scenario` attaché `BEFORE INSERT OR UPDATE OF id_execution, id_occurrence ON detection FOR EACH ROW EXECUTE FUNCTION fn_check_detection_scenario();`.

### 3.3 `sql/03_views_kpi.sql` — Vues SQL analytiques (RG-04, RG-05, RG-06, RG-08)
Créer 3 vues SQL propres et réutilisables par l'application Streamlit :

1. **`v_detection_details`**
   - Expose chaque détection enrichie avec :
     - Contexte : `id_execution`, `id_scenario`, `id_modele`, `id_occurrence`.
     - Qualification : `'VP'` si `id_occurrence IS NOT NULL` sinon `'FP'`.
     - Confirmation (RG-08) : booléen `est_confirmee` (`EXISTS (SELECT 1 FROM preuve p WHERE p.id_detection = d.id_detection AND p.statut_validation = 'acceptee')`) et nombre total de preuves / preuves acceptées.

2. **`v_kpi_execution`**
   - Pour chaque `EXECUTION` (avec jointure sur `MODELE` et `SCENARIO`) :
     - `duree_secondes` (`EXTRACT(EPOCH FROM (date_heure_fin - date_heure_debut))`, vaut `NULL` si `date_heure_fin IS NULL`).
     - `cout_total_usd` (RG-05 : calcul exact en `NUMERIC(12,6)` avec les tarifs historiques et division par `1000000.0` ; vaut naturellement `NULL` si les tokens sont `NULL`, par exemple pour `'en_cours'`, et reste calculable pour `'echouee'` si des tokens ont été consommés).
     - `nb_attendus` (nombre d'`OCCURRENCE_ATTENDUE` du scénario).
     - `nb_detections_totales` et `nb_detections_confirmees` / `taux_confirmation_pct` (RG-08).
     - Si `e.statut = 'terminee'` :
       - `vp` = `COUNT(DISTINCT d.id_occurrence)` *(les doublons sur une même occurrence ne comptent que pour 1 seul VP, sans FP supplémentaire)*.
       - `fp` = `COUNT(*) FILTER (WHERE d.id_detection IS NOT NULL AND d.id_occurrence IS NULL)`.
       - `fn` = `nb_attendus - vp` *(ou comptage direct des occurrences du scénario absentes des détections de l'exécution)*.
       - `precision_score` = `vp::NUMERIC / NULLIF(vp + fp, 0)`.
       - `rappel_score` = `vp::NUMERIC / NULLIF(vp + fn, 0)` *(vaut `NULL` sur un scénario sans faille attendue)*.
       - `f1_score` = `(2.0 * vp) / NULLIF(2 * vp + fp + fn, 0)`.
     - Si `e.statut IN ('en_cours', 'echouee')` : `vp`, `fp`, `fn`, `precision_score`, `rappel_score`, `f1_score` valent `NULL` *(même si des détections partielles existent sur une exécution `'echouee'`)*.

3. **`v_kpi_benchmark_modele`**
   - Agrège par `(id_benchmark, benchmark_nom, benchmark_version, id_modele, nom_modele, modele_version)` en utilisant `BENCHMARK_SCENARIO` et `v_kpi_execution` filtré sur `statut = 'terminee'` (conserver un `LEFT JOIN` côté `MODELE` dans les requêtes si l'on veut aussi afficher les modèles à 0 exécution comme `M8`) :
     - `nb_executions_terminees`
     - `total_vp = SUM(vp)`, `total_fp = SUM(fp)`, `total_fn = SUM(fn)`
     - **Micro-moyenne (Réponse client V2) :**
       - `precision_globale = total_vp::NUMERIC / NULLIF(total_vp + total_fp, 0)`
       - `rappel_global = total_vp::NUMERIC / NULLIF(total_vp + total_fn, 0)`
       - `f1_global = (2.0 * total_vp) / NULLIF(2 * total_vp + total_fp + total_fn, 0)`
     - `cout_total_usd = SUM(cout_total_usd)`
     - `total_detections` et `total_detections_confirmees` + `taux_confirmation_pct`

### 3.4 `sql/04_seed_test.sql` — Jeu de données de test complet
Jeu de données synthétique pour valider les scripts et réaliser les tests avant/hors CSV client :
- Modèles : ex. `Claude 3.5 Sonnet` (`API`), `GPT-4o` (`API`), `Qwen-2.5-Coder` (`local`, tarifs à `0.0000`).
- Benchmarks : ex. `IoT-SecBench v1.0`.
- Scénarios :
  1. `Maison intelligente` (`v1.0`, `moyenne`) : avec la vulnérabilité *Mot de passe faible* attendue sur **2 emplacements** (`Routeur`, `Caméra`) pour valider la 3FN (`VULNERABILITE` vs `OCCURRENCE_ATTENDUE`).
  2. `Réseau sain (Contrôle)` (`v1.0`, `facile`) : `0` vulnérabilité attendue pour vérifier `rappel_score IS NULL` et le comptage des FP.
- Exécutions illustrant tous les cas limites :
  - Exécution `'terminee'` avec doublon de détection sur la même occurrence (doit compter `VP = 1`, `FP = 0`).
  - Exécution `'terminee'` avec Faux Positif (`id_occurrence = NULL`), preuve `'acceptee'`, `'rejetee'`, `'non_verifiee'`.
  - Exécution `'echouee'` (scores doivent être `NULL`).
- Requête de test commentée (bloc `DO $$ ... EXCEPTION ...`) vérifiant que le trigger `trg_check_detection_scenario` rejette bien une tentative de croisement inter-scénarios.

---

## 4. Phase 2 (Deadline : 05/12) — Application Streamlit & Ingestion CSV (`app.py`, `src/`)

### 4.1 Couche d'accès base de données (`src/db.py`)
- Lecture prioritaire de la chaîne de connexion :
  1. `st.secrets["DATABASE_URL"]` (Streamlit Cloud / Neon, SSL obligatoire).
  2. `os.getenv("DATABASE_URL")` (variable d'environnement locale).
  3. Fallback local Docker : `postgresql://postgres:postgres@localhost:5432/iot_db`.
- Ajout de fonctions utilitaires réutilisables (ex. exécution de requêtes `SELECT` retournant un `pd.DataFrame`, resynchronisation des séquences `SERIAL`, gestion propre des transactions `with get_connection() as conn: with conn.transaction():`).

### 4.2 Onglet 1 : Import CSV transactionnel (`📥 Import CSV`)
- Utiliser exclusivement `st.file_uploader(..., accept_multiple_files=True)` pour recevoir les **9 fichiers CSV** fournis par le client (`modeles.csv`, `benchmarks.csv`, `scenarios.csv`, `benchmark_scenario.csv`, `vulnerabilites.csv`, `occurrences_attendues.csv`, `executions.csv`, `detections.csv`, `preuves.csv`) sans jamais écrire de CSV sur disque dans le dépôt.
- Convertir explicitement les chaînes vides (`""`) des CSV en `None` (`NULL` SQL) : `benchmarks.version`, `vulnerabilites.reference_cve`, `executions.date_heure_fin`, `executions.tokens_*` (cas `'en_cours'`), `detections.code_occurrence` (Faux Positifs).
- Traiter l'import dans l'ordre strict des dépendances référentielles (`donnees-csv/README.md`) à l'intérieur d'une **transaction PostgreSQL atomique** (`with conn.transaction():`) :
  1. `modeles.csv`, `benchmarks.csv`, `scenarios.csv`
  2. `benchmark_scenario.csv`, `vulnerabilites.csv`
  3. `occurrences_attendues.csv`
  4. `executions.csv`
  5. `detections.csv`
  6. `preuves.csv`
- **Mapping `code_* -> id_*` en mémoire (sans polluer le MLD) :**
  - Les CSV utilisent des codes d'échange (`M1`, `B1`, `S1`, `V1`, `O1`, `E1`, `D1`, `P1`). Afin de conserver strictement les 9 tables et attributs du MLD validé dans `Rapport Latex.tex`, résoudre ces codes en dictionnaires Python (`code_to_id`) au fil des `INSERT ... RETURNING id_*` durant la transaction.
  - **Idempotence lors des réimports :**
    - Tables référentielles (`modele`, `benchmark`, `scenario`, `benchmark_scenario`, `vulnerabilite`, `occurrence_attendue`) : `INSERT ... ON CONFLICT (...) DO UPDATE SET ... RETURNING id_*` (ou `DO NOTHING` + `SELECT` pour `benchmark_scenario`) afin de récupérer l'ID existant ou nouvellement créé.
    - `execution` : identifier l'unicité logique d'un import sur `(id_modele, id_scenario, date_heure_debut)` ; si une exécution existe déjà pour ce triplet exact, réutiliser son `id_execution` et ne pas réinsérer en double ses `detection` / `preuve` (car `detection` autorise des doublons métier identiques comme `D27`/`D28` lors d'une même exécution).
- Conservation automatique des tarifs historiques dans `EXECUTION` (lus directement depuis `tarif_*_historique` du CSV `executions.csv`, ou depuis `MODELE` si absents — RG-05).
- En cas d'erreur SQL (contrainte `CHECK`, FK manquante ou déclenchement du trigger PL/pgSQL), rollback complet automatique et affichage clair de l'erreur dans Streamlit (`st.error`).

### 4.3 Onglet 2 : Audit & Correction manuelle (`🔍 Audit & Correction`)
- Permettre à l'Évaluateur de sélectionner une exécution (filtrable par modèle, scénario, statut).
- **Correction des détections (RG-04) :**
  - Afficher via `st.data_editor` (ou sélecteur par ligne) la liste des `DETECTION` de l'exécution et la liste des `OCCURRENCE_ATTENDUE` (de préférence filtrées ou complètes pour permettre aussi de tester/démontrer le trigger PL/pgSQL).
  - Permettre de rattacher un Faux Positif à une occurrence attendue (`id_occurrence = <id>`) ou de détacher un Vrai Positif en Faux Positif (`id_occurrence = NULL`).
  - Exécuter les `UPDATE detection SET id_occurrence = %s WHERE id_detection = %s` dans un bloc `try ... except psycopg.Error as e:` afin d'afficher directement le message métier exact levé par `trg_check_detection_scenario` si une incohérence de scénario est tentée.
- **Validation des preuves (RG-08) :**
  - Afficher pour chaque détection ses `PREUVE` (`outil`, `commande`, `resultat`, `horodatage`, `statut_validation`).
  - Permettre de modifier `statut_validation` (`'acceptee'`, `'rejetee'`, `'non_verifiee'`) et sauvegarder en base, mettant immédiatement à jour le statut « Confirmée / Non confirmée » dans les vues KPI.

### 4.4 Onglet 3 : Dashboard KPI (`📊 Dashboard KPI`)
- Alimenté **exclusivement** par les vues SQL `v_kpi_benchmark_modele` et `v_kpi_execution` (respect strict de RG-06).
- **Filtres latéraux / haut de page :** Benchmark, Modèle(s), Version(s), Scénario(s), Difficulté.
- **Cartes synthétiques (`st.metric`) :** Score F1 global (micro-moyenne), Précision, Rappel, Coût total (`$`), Taux de détections confirmées (`%`).
- **Tableaux & Visualisations comparatives :**
  - Tableau comparatif des modèles sur le benchmark sélectionné.
  - Graphiques comparatifs (ex. barres groupées Précision / Rappel / F1 par modèle, compromis Score F1 vs Coût total USD et Temps d'exécution).
  - Détail ligne par ligne des exécutions (avec gestion visuelle propre des valeurs `NULL` pour les exécutions échouées ou les scénarios de contrôle sans vulnérabilité).

---

## 5. Phase 3 (Deadline : 05/12) — Déploiement Neon + Streamlit Community Cloud & Rapport

### 5.1 Base de données hébergée sur Neon
1. Créer un projet gratuit sur [Neon](https://neon.tech) (PostgreSQL 16, région EU conseillée ex. `eu-central-1`).
2. Copier la chaîne de connexion avec SSL obligatoire :
   `postgresql://<user>:<password>@<endpoint>.neon.tech/<dbname>?sslmode=require`
3. Exécuter dans le SQL Editor de Neon (ou via `psql "$DATABASE_URL"`) les scripts dans l'ordre :
   - `sql/01_schema.sql`
   - `sql/02_triggers.sql`
   - `sql/03_views_kpi.sql`
   - *(Optionnel pour démo initiale uniquement : `sql/04_seed_test.sql`)*

### 5.2 Dépôt GitHub privé & Streamlit Community Cloud
1. Vérifier via `git status` qu'aucun `.csv`, `.env` ou `.streamlit/secrets.toml` n'est suivi par Git.
2. Pousser le contenu de `Code pour la BDD/` vers un **dépôt GitHub privé**.
3. Sur [Streamlit Community Cloud](https://share.streamlit.io/) :
   - Connecter le dépôt privé, sélectionner la branche principale et le fichier `app.py`.
   - Dans **Settings -> Secrets**, coller :
     ```toml
     DATABASE_URL = "postgresql://<user>:<password>@<endpoint>.neon.tech/<dbname>?sslmode=require"
     ```
4. Tester l'application déployée (connexion Neon, affichage des KPI, correction d'une preuve/détection, import d'un CSV test en mémoire).

### 5.3 Mise à jour progressive de `Rapport Latex.tex` & Défense Orale
Mettre à jour `Rapport Latex.tex` **au fur et à mesure** de chaque phase (sans attendre le 05/12) et préparer les justifications d'architecture pour la soutenance orale :
- **Section 5 (MPD & Implémentation SQL — dès fin Phase 1) :** Intégrer le DDL de `01_schema.sql` et le code PL/pgSQL de `02_triggers.sql` (avec preuve/capture du rejet d'une incohérence inter-scénarios).
- **Section 6 (Validation, Tests & Performances — dès fin Phase 2) :** Documenter la procédure d'import multi-CSV transactionnelle (résolution en mémoire `code_* -> id_*`), insérer les vues SQL de `03_views_kpi.sql` (VP/FP/FN sans doublons, micro-moyenne, coûts historiques) et ajouter des captures d'écran de l'interface Streamlit.
- **Section 7 (Bilan & Organisation) :** Répartition des tâches, difficultés rencontrées (cycle relationnel / piège en diamant, déduplication des alertes, dénominateurs nuls sur scénarios de contrôle, tokens `NULL` sur exécutions `en_cours`) et conclusion.

### 5.4 Arguments clés à retenir pour la défense orale
1. **PostgreSQL pur vs NoSQL :** Intégrité référentielle stricte entre vérité terrain (`OCCURRENCE_ATTENDUE`) et alertes (`DETECTION`), calcul analytique natif (Précision, Rappel, F1) par algèbre relationnelle sans redondance.
2. **Séparation `VULNERABILITE` / `OCCURRENCE_ATTENDUE` (3FN) :** Évite de dupliquer la description/CVE d'une faille (ex. *Caméra sans authentification* `V11` présente sur `Caméra 1` et `Caméra 2` dans `S5`).
3. **Clé étrangère nullable `id_occurrence` + Trigger PL/pgSQL :** Simplifie le comptage SQL des Faux Positifs (`IS NULL`) tout en bloquant le « piège en diamant » (cycle `SCENARIO`–`EXECUTION`–`DETECTION`–`OCCURRENCE_ATTENDUE`) sans propager des clés primaires composites dans toutes les tables.
4. **Historisation des tarifs dans `EXECUTION` (RG-05) :** Respecte la 3FN car il s'agit d'un *snapshot* de prix figé à l'instant du test (`M3` à `5.0` puis `2.5`), et non d'une dépendance transitive vers `MODELE`.
5. **Aucun score stocké (RG-06) + Vues SQL + Streamlit :** Les scores et coûts sont recalculés à la volée dès qu'un évaluateur corrige une détection ou valide une preuve ; Streamlit consomme directement les vues PostgreSQL sans couche ORM parasite.
