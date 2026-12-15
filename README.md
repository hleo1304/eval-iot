<div align="center">

![Eval-IoT Banner](docs/assets/banner_eval_iot.png)

<p>
  <img src="https://img.shields.io/badge/PostgreSQL-16-336791?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" />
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
</p>

</div>

**Eval-IoT** est une plateforme **PostgreSQL 16 + Streamlit** dédiée à la centralisation, à l'audit et à l'optimisation coût / qualité de modèles de langage (LLM) évalués sur la détection de vulnérabilités dans des scénarios IoT (projet client adossé à la suite **LANCE**).

L'application remplace les fichiers de logs et feuilles éparses par un socle relationnel normalisé en 3FN : aucun score n'est stocké en dur, l'intégrité inter-scénarios est verrouillée directement côté moteur SGBD, et tous les indicateurs (Précision, Rappel, F1, latence, coûts API par type de token, preuves techniques) sont calculés dynamiquement en SQL.

---

## 1. Aperçu de la plateforme

![Aperçu du Dashboard KPI Eval-IoT](docs/assets/dashboard_preview.png)

*Interface Streamlit connectée à PostgreSQL (vues KPI dynamiques, filtrage multi-critères, Focus comparatif et graphiques Plotly).*

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/pareto_f1_cost.png" alt="Frontière qualité / coût F1 vs USD" />
      <br />
      <sub><strong>Frontière qualité / coût (F1 vs USD)</strong> : identification du meilleur compromis performance/budget.</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/heatmap_scenarios.png" alt="Matrice F1 par scénario et contrôle FP" />
      <br />
      <sub><strong>Matrice F1 par scénario et contrôle FP</strong> : calibration des modèles selon la difficulté réseau.</sub>
    </td>
  </tr>
</table>

---

## 2. Points clés d'ingénierie

- **Schéma relationnel normalisé (3FN)** : 9 tables (8 entités à clé simple + table associative `benchmark_scenario`), 18 contraintes `CHECK`, 7 contraintes `UNIQUE` (dont `UNIQUE NULLS NOT DISTINCT` pour les versions optionnelles sous PostgreSQL 16) et 11 index explicites (8 simples + 3 composites dont un index couvrant sur `preuve(id_detection, statut_validation)` évitant de lire les gros champs `TEXT` de logs).
- **Intégrité verrouillée côté SGBD** : trigger PL/pgSQL `trg_check_detection_scenario` (`SQLSTATE 23514`) bloquant le piège en diamant (incohérence de scénario entre `execution` et `occurrence_attendue`), transactions ACID et verrous pessimistes `SELECT ... FOR UPDATE`.
- **0 score stocké en dur** : 3 vues SQL analytiques dynamiques (`v_detection_details`, `v_kpi_execution`, `v_kpi_benchmark_modele`) avec micro-moyenne, `FILTER (WHERE ...)` pour les agrégats conditionnels en un seul scan et `NULLIF` contre les divisions par zéro.
- **Architecture 3 couches sans ORM** : accès direct via `psycopg` v3 (pipelining `executemany`, pool `psycopg_pool`, calculs tarifaires exacts en `NUMERIC(10,4)` / `Decimal`), cache sélectif `@st.cache_data(ttl=120)` invalidé table par table (`@register_table_cache`), et 6 `@st.fragment` pour isoler les interactions visuelles sans relancer de requêtes SQL.
- **5 vues applicatives complètes** :
  1. **Dashboard KPI** : classement dynamique, frontière de Pareto, matrice par scénario, suivi des tarifs historiques et *Focus voisins* 1D/2D calculé en mémoire.
  2. **Ajout de données** : import transactionnel idempotent d'un lot de 9 CSV (`ON CONFLICT`) ou ajout unitaire avec pré-analyse des parents manquants.
  3. **Modèles & Tarifs** : catalogue avec logos SVG intégrés et mise à jour tarifaire sans altérer les exécutions passées.
  4. **Suppression sécurisée** : aperçu chiffré d'impact avant confirmation et suppression transactionnelle protégée par `FOR UPDATE`.
  5. **Audit & Correction** : filtrage des anomalies (faux positifs avec preuve acceptée), validation de preuves et réattribution contrôlée par le trigger PostgreSQL.

---

## 3. Architecture 3 couches

```mermaid
flowchart LR
    UI["Présentation - app.py & src/views/ (Streamlit, Plotly, 6 @st.fragment)"]
    DAL["Accès aux données - src/ (psycopg v3, psycopg_pool, executemany, @st.cache_data ttl=120)"]
    DB["Moteur PostgreSQL 16 - sql/ (9 tables 3FN, Trigger 23514, 3 vues KPI, 11 index)"]

    UI -->|"Appels filtres & actions CRUD"| DAL
    DAL -->|"DataFrames en cache (0 SQL si hit)"| UI
    DAL -->|"SQL paramétré, transactions ACID & FOR UPDATE"| DB
    DB -->|"Résultats vues KPI & erreurs SQLSTATE"| DAL
```

---

## 4. Modèle de données & Règles métier

Quatre règles de gestion structurent le modèle :

- **RG-04 (Vrais et faux positifs)** : une alerte reliée à une `occurrence_attendue` compte comme VP, une alerte sans correspondance (`id_occurrence IS NULL`) comme FP ; les doublons sur une même faille dans une exécution sont dédoublonnés par `COUNT(DISTINCT id_occurrence)` sans pénalité FP.
- **RG-05 (Snapshot tarifaire)** : distinction de 3 compteurs de tokens (input hors cache, output, lecture cache), tarifs figés dans `execution` à l'instant T, et coût API nul en mode `local`.
- **RG-06 (Scores dynamiques)** : aucun score n'est persisté ; calcul dynamique en micro-moyenne sur les seules exécutions `terminee` (`NULL` si échec ou 0 faille attendue).
- **RG-08 (Preuves techniques)** : une détection est confirmée dès qu'au moins une preuve est `acceptee`, dans un suivi distinct du score F1.

<details>
<summary>Voir le Modèle Conceptuel des Données (MCD)</summary>

<br />

![Modèle Conceptuel des Données Eval-IoT](docs/assets/mcd_eval_iot.png)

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
2. `02_triggers.sql` : trigger PL/pgSQL `trg_check_detection_scenario` (cohérence inter-scénarios, `SQLSTATE 23514`).
3. `03_views_kpi.sql` : vues analytiques (`v_detection_details`, `v_kpi_execution`, `v_kpi_benchmark_modele`).
4. `04_seed_test.sql` : jeu de données synthétiques de validation (modèles `Synth-*`) pour tester immédiatement l'interface.

> Pour repartir sur une base totalement vierge (ré-exécuter `sql/`), supprimez le volume associé :
> ```bash
> docker compose down -v
> docker compose up -d --build
> ```

---

## 6. Lancement en local sans Docker pour l'application (Python + PostgreSQL)

Prérequis : Python 3.11+ et une instance PostgreSQL 16 (par exemple uniquement le service `db` via Docker).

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
2. Utilisez le mode **Import lot complet (9 CSV)** pour charger vos fichiers en une seule transaction idempotente (détails du format attendu dans [`donnees-csv/README.md`](donnees-csv/README.md)), ou l'import unitaire table par table.

---

## 8. Structure du dépôt

```text
├── app.py                                      # Point d'entrée Streamlit (navigation et sidebar)
├── Dockerfile                                  # Image Docker de l'application Streamlit
├── docker-compose.yml                          # Orchestration PostgreSQL 16 + Streamlit
├── requirements.txt                            # Dépendances Python
├── packages.txt                                # Dépendances système (Chromium pour export PNG Kaleido)
├── Rapport Eval-IoT Halepidis_Lion_Wallez.pdf  # Rapport technique complet du projet
├── docs/
│   └── assets/                                 # Bannière, capture dashboard, graphiques et MCD
├── donnees-csv/
│   └── README.md                               # Spécification du format d'import CSV
├── sql/                                        # Schéma 3FN, triggers PL/pgSQL, vues KPI et seed de test
└── src/
    ├── db.py                                   # Pool de connexions psycopg et invalidation sélective du cache
    ├── queries.py                              # Requêtes analytiques et filtres SQL
    ├── crud.py                                 # Opérations CRUD transactionnelles (SELECT ... FOR UPDATE)
    ├── importer.py                             # Ingestion transactionnelle par lots (9 CSV)
    ├── unit_import.py                          # Moteur de validation et de diff CSV unitaire
    ├── ui/                                     # Thème, graphiques Plotly et logos SVG
    └── views/                                  # Les 5 vues applicatives (KPI, Ajout, Suppression, Modèles, Audit)
```

---

## 9. Contexte & Équipe

Projet réalisé dans le cadre du cours **Modélisation des données, Big Data et projet (`I-ILIA-024`)** à la **Faculté Polytechnique de Mons (UMONS)**, Bac 3 Informatique et Gestion.

- **Équipe :** Léo Halepidis, Maxence Lion, Jonas Wallez
- **Encadrement :** Sidi Mahmoudi
- **Client :** Tanguy Vansnick (projet **LANCE**)
