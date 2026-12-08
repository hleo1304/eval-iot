# Eval-IoT : Base de données et interface d'évaluation de modèles IA (Cybersécurité IoT)

Application **Streamlit** adossée à **PostgreSQL 16** permettant de centraliser, auditer et comparer les performances (précision, rappel, score F1), les temps d'inférence, les coûts API (tokens d'entrée hors cache, sortie et lecture de cache) et les preuves de validation de modèles IA sur des scénarios d'attaque IoT.

---

## 1. Lancement rapide avec Docker (recommandé)

Prérequis : [Docker](https://docs.docker.com/get-docker/) et Docker Compose installés.

```bash
git clone <URL_DU_DEPOT>
cd <NOM_DU_DOSSIER>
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

## 2. Lancement en local sans Docker pour l'application (Python + PostgreSQL)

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

## 3. Importation des données CSV

Par confidentialité, **aucun fichier CSV client n'est versionné** dans ce dépôt. Une fois l'application ouverte sur <http://localhost:8501> :

1. Ouvrez l'onglet **Ajout de données**.
2. Utilisez le mode **Import lot complet (9 CSV)** pour charger vos fichiers en une seule transaction idempotente (détails du format attendu dans `donnees-csv/README.md`), ou l'import unitaire table par table.

---

## 4. Structure du dépôt

```text
├── app.py                   # Point d'entrée Streamlit (navigation et sidebar)
├── Dockerfile               # Image Docker de l'application Streamlit
├── docker-compose.yml       # Orchestration PostgreSQL 16 + Streamlit
├── requirements.txt         # Dépendances Python
├── packages.txt             # Dépendances système (Chromium pour export PNG Kaleido)
├── sql/                     # Schéma 3FN, triggers PL/pgSQL, vues KPI et seed de test
└── src/
    ├── db.py                # Pool de connexions psycopg et invalidation sélective du cache
    ├── queries.py           # Requêtes analytiques et filtres SQL
    ├── crud.py              # Opérations CRUD transactionnelles (SELECT ... FOR UPDATE)
    ├── importer.py          # Ingestion transactionnelle par lots (9 CSV)
    ├── unit_import.py       # Moteur de validation et de diff CSV unitaire
    ├── ui/                  # Thème, graphiques Plotly et icônes SVG
    └── views/               # Les 5 vues applicatives (KPI, Ajout, Suppression, Modèles, Audit)
```
