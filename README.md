<div align="center">

![Eval-IoT Banner](docs/assets/banner_eval_iot.png)

<p>
  <img src="https://img.shields.io/badge/PostgreSQL-16-336791?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/Streamlit-App-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white" alt="Streamlit" />
  <img src="https://img.shields.io/badge/Plotly-Charts-3F4F75?style=for-the-badge&logo=plotly&logoColor=white" alt="Plotly" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
</p>

<p>
  <a href="https://eval-iot-umons.streamlit.app/">
    <img src="https://img.shields.io/badge/Demo_en_ligne-Streamlit_Cloud-16A34A?style=for-the-badge&logo=streamlit&logoColor=white" alt="Demo en ligne" />
  </a>
  <a href="Rapport%20Eval-IoT%20Halepidis_Lion_Wallez.pdf">
    <img src="https://img.shields.io/badge/Rapport_Technique-PDF-1E293B?style=for-the-badge&logo=adobeacrobatreader&logoColor=white" alt="Rapport PDF" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/Licence-Tous_droits_reserves-475569?style=for-the-badge" alt="Tous droits réservés" />
  </a>
</p>

</div>

**Eval-IoT** est une plateforme **PostgreSQL 16 + Streamlit** conçue pour centraliser, auditer et comparer des modèles de langage (LLM) évalués sur la détection de vulnérabilités dans des scénarios IoT (données issues du benchmark **LANCE**).

Aucun score ni coût agrégé n'est stocké en dur : toute la logique métier (normalisation 3FN, verrouillage inter-scénarios par trigger PL/pgSQL, calculs de Précision / Rappel / F1 et coûts par type de tokens) est portée par PostgreSQL 16, tandis que l'application Python (`psycopg` v3 sans ORM) assure l'ingestion transactionnelle, l'audit manuel et l'analyse visuelle interactive.

---

## 1. Aperçu de l'interface et des analyses

![Aperçu du Dashboard KPI Eval-IoT](docs/assets/dashboard_preview.png)

*Dashboard KPI connecté à PostgreSQL (barres comparatives F1 / latence / coût, filtrage multi-critères et navigation en 5 vues).*

![Frontière qualité / coût F1 vs USD](docs/assets/pareto_f1_cost.png)

*Frontière qualité / coût (`F1` vs coût total en `USD`, échelle logarithmique activable dans un `@st.fragment` isolé).*

![Matrice F1 par scénario et contrôle FP](docs/assets/heatmap_scenarios.png)

*Matrice de performance par scénario IoT (`F1 %` sur scénarios vulnérables et décompte des faux positifs sur scénario sain durci).*

---

## 2. Architecture 3 couches

```mermaid
flowchart TD
    subgraph UI["1. Couche Présentation (app.py, src/ui/, src/views/)"]
        U1["5 vues Streamlit (KPI, Ajout, Suppression, Modèles, Audit)"]
        U2["Plotly, 9 logos SVG éditeurs & 6 fragments isolés"]
        U3["Exports ZIP PNG (Kaleido/Chromium) & tableaux LaTeX"]
    end

    subgraph DAL["2. Accès aux données sans ORM (src/)"]
        D1["db.py : ConnectionPool psycopg v3 & pipeline multi-SELECT"]
        D2["queries.py : 25 fonctions en cache (TTL 120s, invalidation par table)"]
        D3["crud.py & unit_import.py : pré-analyse, diff, FOR UPDATE & modales"]
        D4["importer.py : lot 9 CSV (executemany RETURNING) & erreurs SQLSTATE"]
    end

    subgraph PG["3. Moteur PostgreSQL 16 (sql/)"]
        P1["01_schema.sql : 9 tables 3FN, 18 CHECK, 7 UNIQUE, 11 index"]
        P2["02_triggers.sql : trg_check_detection_scenario (SQLSTATE 23514)"]
        P3["03_views_kpi.sql : v_detection_details, v_kpi_execution, v_kpi_benchmark_modele"]
    end

    UI --> DAL
    DAL --> PG
```

---

## 3. Choix d'ingénierie (vérifiés dans le code)

### Base de données PostgreSQL 16 (`sql/`)
- **Schéma normalisé en 3FN (`sql/01_schema.sql`)** : 9 tables (`modele`, `benchmark`, `scenario`, `benchmark_scenario`, `vulnerabilite`, `occurrence_attendue`, `execution`, `detection`, `preuve`), 18 contraintes `CHECK`, 7 contraintes `UNIQUE` (dont `UNIQUE NULLS NOT DISTINCT (nom, version)` sur `benchmark` pour les versions optionnelles) et 9 clés étrangères avec politiques `RESTRICT` / `CASCADE` / `SET NULL`.
- **Indexation ciblée** : 11 index explicites (8 simples sur clés étrangères / statuts et 3 composites couvrants : `preuve(id_detection, statut_validation)`, `detection(id_execution, id_occurrence)` et `execution(date_heure_debut DESC, id_execution DESC)`). L'index sur `preuve` permet de vérifier le statut de confirmation sans lire les colonnes `TEXT` volumineuses (`commande`, `resultat`).
- **Intégrité inter-scénarios (`sql/02_triggers.sql`)** : trigger PL/pgSQL `trg_check_detection_scenario` (`BEFORE INSERT OR UPDATE OF id_execution, id_occurrence ON detection`) qui lève `SQLSTATE 23514` si l'exécution et l'occurrence attendue ne pointent pas vers le même scénario, tout en autorisant `id_occurrence IS NULL` (faux positif).
- **3 vues analytiques dynamiques (`sql/03_views_kpi.sql`)** : `v_detection_details`, `v_kpi_execution` et `v_kpi_benchmark_modele`. Elles combinent `COUNT(DISTINCT id_occurrence)` (dédoublonnage des VP), `FILTER (WHERE ...)`, `NULLIF(..., 0)`, `EXISTS` sur `preuve` et `benchmark CROSS JOIN modele` (conservation des modèles à 0 exécution). Les coûts sont calculés en `NUMERIC` sur 3 compteurs (`tokens_input_hors_cache`, `tokens_output`, `tokens_lecture_cache`) à partir des tarifs figés dans `execution`.
- **Jeu de test synthétique (`sql/04_seed_test.sql`)** : données `Synth-*` chargées automatiquement au premier démarrage Docker.

### Couche Python sans ORM, concurrence & sécurité (`src/`)
- **`psycopg` v3 (`>=3.2.0`) et pipelining (`src/db.py`, `src/importer.py`)** : `psycopg_pool.ConnectionPool` (`min_size=1`, `max_size=6`, `max_idle=300s`, keepalives TCP et retry sur réveil Neon, avec repli thread-safe `_FallbackConnectionHolder`), exécution multi-requêtes en 1 RTT via `conn.pipeline()` (`query_dfs`), et import du lot des 9 CSV en une transaction idempotente via `cur.executemany(..., returning=True)` (`ON CONFLICT ... DO UPDATE` / `DO NOTHING`).
- **Cache sélectif par table (`src/db.py`, `src/queries.py`, `src/crud.py`)** : 25 fonctions `@st.cache_data(ttl=120)` enregistrées via `@register_table_cache(...)` et purgées sélectivement par `clear_data_caches(affected_tables=...)` après écriture, plus un contrôle `check_db_health()` (cache session 5 min) qui vérifie la présence des 9 tables et du trigger `trg_check_detection_scenario`.
- **Pré-analyse, diff et verrouillage hybride (`src/unit_import.py`, `src/crud.py`)** : résolution par clé naturelle (`IS NOT DISTINCT FROM`), diff champ par champ (`FieldDiff`), création à la volée des parents manquants dans des modales `@st.dialog` sans perdre l'état du CSV, verrouillage `SELECT ... FOR UPDATE` couplé au contrôle du snapshot / de la signature d'impact (`update_single_entity_optimistic`, `execute_delete_with_guard`, `ConcurrencyConflictError`), et interdiction de modifier les clés naturelles en `UPDATE`.
- **Hygiène SQL et validation des entrées** : requêtes 100 % paramétrées (`%s`, `ANY(%s)`), identifiants SQL dynamiques échappés via `psycopg.sql.Identifier` et liste blanche (`ALLOWED_DISTINCT_COLUMNS`), rejet des préfixes de formules CSV (`=`, `+`, `@`, `\t`, `\r`), plafonds d'upload (`10 Mo` et `50 000 lignes`), quantification exacte `Decimal` (`0.0001` pour `NUMERIC(10,4)`), et traduction des codes PostgreSQL (`23514`, `23505`, `23503`) via `translate_db_error()`.

### Interface analytique & exports (`app.py`, `src/ui/`, `src/views/`)
- **Design system dédié (`src/ui/theme.py`, `src/ui/logos.py`)** : thème clair inspiré d'Artificial Analysis, logo SVG officiel (`get_app_logo_svg`) et 9 logos vectoriels d'éditeurs intégrés (`Google`, `Anthropic`, `OpenAI`, `Meta`, `Alibaba`, `Mistral`, `DeepSeek`, `xAI`, `Cohere`) avec génération automatique de badges colorés déterministes pour tout nouvel éditeur.
- **Navigation en 5 vues (`app.py`)** : `Dashboard KPI`, `Ajout de données`, `Suppression de données`, `Modèles & Tarifs` et `Audit & Correction` orchestrées par `st.segmented_control` avec 6 `@st.fragment` isolant les interactions locales.
- **Focus comparatif & Focus voisins (`src/views/tab_kpi.py`)** : sélection interactive sur les graphiques Plotly et isolation en mémoire du modèle ciblé et de ses 6 plus proches voisins (fenêtre glissante de 7 modèles en 1D, distance euclidienne normalisée min-max en 2D sur Pareto et Latence).
- **Exports haute définition (`src/ui/charts.py`, `src/views/tab_kpi.py`)** : génération d'archive **ZIP de figures PNG** via **Kaleido + Chromium** (installé dans le `Dockerfile` `python:3.12-slim`) et export des **tableaux LaTeX (`.tex`)**.
- **Audit métier ciblé (`src/views/tab_audit.py`)** : filtres rapides (*FP avec preuve acceptée*, *VP sans preuve acceptée*, statuts d'exécution), réattribution manuelle des détections (avec mode test inter-scénarios confronté en direct au trigger `23514`) et validation des preuves.

---

## 4. Modèle de données & Règles métier

- **RG-04 (Vrais et faux positifs)** : une détection rattachée à une `occurrence_attendue` compte comme VP, une détection sans rattachement (`id_occurrence IS NULL`) comme FP ; les détections multiples sur une même occurrence attendue dans une exécution sont dédoublonnées par `COUNT(DISTINCT id_occurrence)` sans pénalité FP.
- **RG-05 (Tarifs figés par exécution)** : suivi séparé des tokens input hors cache, output et lecture cache ; les tarifs sont copiés dans `execution` à la date de l'essai afin qu'une mise à jour catalogue dans `modele` n'altère jamais l'historique.
- **RG-06 (Calcul dynamique)** : micro-moyenne calculée uniquement sur les exécutions au statut `terminee` (`NULL` si échec, en cours ou 0 occurrence attendue).
- **RG-08 (Validation par preuves)** : une détection est dite confirmée dès qu'au moins une preuve associée a le statut `acceptee`, dans un indicateur distinct du score F1.

<details>
<summary>Voir le Modèle Conceptuel des Données (MCD)</summary>

<p align="center">
  <br />
  <img src="docs/assets/mcd_eval_iot.png" width="520" alt="Modèle Conceptuel des Données Eval-IoT" />
</p>

</details>

---

## 5. Lancement rapide avec Docker (recommandé)

Prérequis : [Docker](https://docs.docker.com/get-docker/) et Docker Compose installés.

```bash
git clone https://github.com/hleo1304/eval-iot.git
cd eval-iot
docker compose up -d --build
```

- **Interface Streamlit :** <http://localhost:8501> *(optimisée pour écran PC)*
- **PostgreSQL 16 :** `localhost:5432` (base `iot_db`, utilisateur `postgres`, mot de passe `postgres`)

Au premier démarrage, PostgreSQL exécute automatiquement dans l'ordre les scripts du dossier `sql/` :
1. `01_schema.sql` : création des 9 tables (3FN), contraintes et index.
2. `02_triggers.sql` : trigger PL/pgSQL `trg_check_detection_scenario` (`SQLSTATE 23514`).
3. `03_views_kpi.sql` : vues analytiques (`v_detection_details`, `v_kpi_execution`, `v_kpi_benchmark_modele`).
4. `04_seed_test.sql` : jeu de données synthétiques de validation (`Synth-*`).

> Pour repartir sur une base vierge (ré-exécuter `sql/`), supprimez le volume associé :
> ```bash
> docker compose down -v
> docker compose up -d --build
> ```

---

## 6. Lancement en local sans Docker pour l'application (Python + PostgreSQL)

Prérequis : Python 3.11+ (image Docker sur Python 3.12) et une instance PostgreSQL 16 (par exemple uniquement le service `db` via Docker).

```bash
# 1. Démarrer uniquement PostgreSQL 16
docker compose up -d db

# 2. Créer et activer l'environnement virtuel
python -m venv .venv
# Windows (PowerShell) :
.venv\Scripts\Activate.ps1
# Linux / macOS :
source .venv/bin/activate

# 3. Installer les dépendances et lancer Streamlit
pip install -r requirements.txt
streamlit run app.py
```

Par défaut, l'application lit la clé `DATABASE_URL` dans `.streamlit/secrets.toml` (ou la variable d'environnement `DATABASE_URL`), et bascule sinon sur `postgresql://postgres:postgres@localhost:5432/iot_db` (le service `db` ci-dessus).

> **Base externe (Neon ou serveur PostgreSQL UMONS) :** l'instance Neon utilisée pendant le développement n'est pas incluse dans le dépôt. Pour connecter l'application à votre propre base PostgreSQL :
> 1. Copiez `.streamlit/secrets.toml.example` vers `.streamlit/secrets.toml` et renseignez votre `DATABASE_URL`.
> 2. Exécutez manuellement les scripts `sql/01_schema.sql`, `sql/02_triggers.sql` et `sql/03_views_kpi.sql` sur votre base.

---

## 7. Importation des données CSV

Par confidentialité, **aucun fichier CSV client n'est versionné** dans ce dépôt. Une fois l'application ouverte sur <http://localhost:8501> :

1. Ouvrez l'onglet **Ajout de données**.
2. Utilisez le mode **Import lot complet (9 CSV)** pour charger vos fichiers en une seule transaction idempotente (spécification détaillée dans [`donnees-csv/README.md`](donnees-csv/README.md)), ou l'import unitaire table par table.

---

## 8. Structure du dépôt

```text
├── app.py                                      # Point d'entrée Streamlit (navigation et sidebar)
├── LICENSE                                     # Licence propriétaire (Tous droits réservés)
├── Dockerfile                                  # Image Python 3.12 + Chromium (exports PNG Kaleido)
├── docker-compose.yml                          # Orchestration PostgreSQL 16 + Streamlit
├── requirements.txt                            # Dépendances Python (Streamlit, Pandas, psycopg v3, Plotly, Kaleido)
├── packages.txt                                # Dépendances système pour déploiement Streamlit Cloud
├── Rapport Eval-IoT Halepidis_Lion_Wallez.pdf  # Rapport technique complet du projet
├── docs/
│   └── assets/                                 # Bannière, capture dashboard, graphiques et MCD
├── donnees-csv/
│   └── README.md                               # Spécification du format d'import CSV
├── sql/                                        # Schéma 3FN, trigger PL/pgSQL, vues KPI et seed de test
└── src/
    ├── db.py                                   # ConnectionPool psycopg v3, pipeline & cache sélectif par table
    ├── queries.py                              # Vues analytiques, filtres SQL et mises à jour d'audit
    ├── crud.py                                 # Pré-analyse, lectures natives, CRUD FOR UPDATE & impact de suppression
    ├── importer.py                             # Ingestion transactionnelle des 9 CSV (executemany) & erreurs SQLSTATE
    ├── unit_import.py                          # Normalisation Decimal, règles métier, sécurité CSV & moteur de diff
    ├── ui/
    │   ├── charts.py                           # Graphiques Plotly, frontière de Pareto & exports PNG/ZIP
    │   ├── logos.py                            # Logo Eval-IoT SVG & 9 logos vectoriels d'éditeurs
    │   └── theme.py                            # Thème clair Artificial Analysis & composants UI
    └── views/
        ├── tab_kpi.py                          # Dashboard KPI, Focus voisins 1D/2D & exports PNG/LaTeX
        ├── tab_import.py                       # Orchestration import lot 9 CSV / mode unitaire
        ├── import_csv_unit.py                  # Import CSV unitaire avec modales parents manquants
        ├── import_forms.py                     # Formulaires manuels, autocomplétion & diff
        ├── tab_models.py                       # Catalogue modèles & mise à jour tarifaire optimiste
        ├── tab_delete.py                       # Suppression sécurisée avec aperçu d'impact & FOR UPDATE
        └── tab_audit.py                        # Audit des détections/preuves & test trigger 23514
```

---

## 9. Contexte & Équipe

Projet réalisé dans le cadre du cours **Modélisation des données, Big Data et projet (`I-ILIA-024`)** à la **Faculté Polytechnique de Mons (UMONS)**, Bac 3 Informatique et Gestion.

- **Équipe :** Léo Halepidis, Maxence Lion, Jonas Wallez
- **Encadrement :** Sidi Mahmoudi
- **Client :** Tanguy Vansnick

---

## 10. Licence & Propriété intellectuelle

Copyright (c) 2026 Léo Halepidis, Maxence Lion, Jonas Wallez - Tous droits réservés.

- **Consultation autorisée :** ce dépôt est public uniquement à des fins d'évaluation académique, de démonstration et de portfolio technique.
- **Exception académique et recherche (UMONS / LANCE) :** Tanguy Vansnick et l'UMONS (Faculté Polytechnique) disposent d'un droit gratuit et non exclusif d'utilisation, de déploiement, d'adaptation et de présentation de la plateforme et des figures générées dans un cadre académique et de recherche (travaux de doctorat, campagnes LANCE, publications scientifiques), avec mention des auteurs et hors usage commercial.
- **Reproduction interdite sans accord :** pour tout autre tiers, ce projet n'est **pas** open source. Toute copie, redistribution, modification ou réutilisation (académique ou commerciale) sans autorisation écrite préalable des auteurs est interdite (voir [`LICENSE`](LICENSE)).
- **Marques et données tierces :** les logos et noms d'éditeurs LLM affichés appartiennent à leurs propriétaires respectifs ; aucune donnée confidentielle client n'est publiée dans ce dépôt.
