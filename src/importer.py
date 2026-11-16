"""Importation transactionnelle multi-CSV en mémoire vers PostgreSQL 16."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import io
from typing import Any, BinaryIO, Mapping

import psycopg

from src.db import clear_data_caches, get_connection

EXPECTED_CSV_SCHEMAS: dict[str, tuple[str, ...]] = {
    "modeles.csv": (
        "code_modele",
        "nom_modele",
        "editeur",
        "version",
        "taille_contexte_tokens",
        "mode_utilisation",
        "tarif_input_hors_cache_million",
        "tarif_output_million",
        "tarif_lecture_cache_million",
    ),
    "benchmarks.csv": ("code_benchmark", "nom", "version"),
    "scenarios.csv": ("code_scenario", "nom", "description", "version", "difficulte"),
    "benchmark_scenario.csv": ("code_benchmark", "code_scenario"),
    "vulnerabilites.csv": (
        "code_vuln",
        "nom",
        "description",
        "severite",
        "categorie",
        "reference_cve",
    ),
    "occurrences_attendues.csv": (
        "code_occurrence",
        "emplacement_libelle",
        "code_scenario",
        "code_vuln",
    ),
    "executions.csv": (
        "code_execution",
        "date_heure_debut",
        "date_heure_fin",
        "statut",
        "tokens_input_hors_cache",
        "tokens_output",
        "tokens_lecture_cache",
        "tarif_input_hors_cache_historique",
        "tarif_output_historique",
        "tarif_lecture_cache_historique",
        "code_modele",
        "code_scenario",
    ),
    "detections.csv": (
        "code_detection",
        "emplacement_signale",
        "severite_estimee",
        "probleme_signale",
        "code_execution",
        "code_occurrence",
    ),
    "preuves.csv": (
        "code_preuve",
        "outil",
        "commande",
        "resultat",
        "horodatage",
        "statut_validation",
        "code_detection",
    ),
}

IMPORT_ORDER: tuple[str, ...] = (
    "modeles.csv",
    "benchmarks.csv",
    "scenarios.csv",
    "benchmark_scenario.csv",
    "vulnerabilites.csv",
    "occurrences_attendues.csv",
    "executions.csv",
    "detections.csv",
    "preuves.csv",
)


class CsvImportError(Exception):
    """Erreur métier ou structurelle lors de l'ingestion des fichiers CSV."""


@dataclass
class TableImportStats:
    """Statistiques d'import pour une table donnée."""

    total_csv: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0


@dataclass
class ImportReport:
    """Bilan complet d'une transaction d'import multi-CSV."""

    stats: dict[str, TableImportStats] = field(
        default_factory=lambda: {name: TableImportStats() for name in IMPORT_ORDER}
    )

    def to_rows(self) -> list[dict[str, Any]]:
        """Retourne un format tabulaire prêt pour affichage Streamlit."""
        return [
            {
                "Fichier CSV": name,
                "Lignes lues": s.total_csv,
                "Insérées": s.inserted,
                "Mises à jour": s.updated,
                "Ignorées (déjà présentes)": s.skipped,
            }
            for name, s in self.stats.items()
        ]


def _blank_to_none(val: str | None) -> str | None:
    if val is None:
        return None
    stripped = val.strip()
    return None if stripped == "" else stripped


def _to_int_or_none(val: str | None, field_name: str, csv_name: str, row_idx: int) -> int | None:
    cleaned = _blank_to_none(val)
    if cleaned is None:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise CsvImportError(f"{csv_name} ligne {row_idx} : entier invalide pour '{field_name}' ({val!r}).") from exc


def _to_float_or_none(val: str | None, field_name: str, csv_name: str, row_idx: int) -> float | None:
    cleaned = _blank_to_none(val)
    if cleaned is None:
        return None
    try:
        return float(cleaned)
    except ValueError as exc:
        raise CsvImportError(f"{csv_name} ligne {row_idx} : nombre invalide pour '{field_name}' ({val!r}).") from exc


def parse_uploaded_csvs(files_by_name: Mapping[str, bytes | BinaryIO]) -> dict[str, list[dict[str, str]]]:
    """Valide la présence et les en-têtes des 9 CSV puis les décode en mémoire (UTF-8)."""
    missing = [name for name in IMPORT_ORDER if name not in files_by_name]
    if missing:
        raise CsvImportError("Fichiers CSV manquants : " + ", ".join(missing))

    parsed: dict[str, list[dict[str, str]]] = {}
    for name in IMPORT_ORDER:
        raw = files_by_name[name]
        if isinstance(raw, (bytes, bytearray)):
            content = bytes(raw)
        else:
            raw.seek(0)
            content = raw.read()
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise CsvImportError(f"{name} : encodage UTF-8 invalide ({exc}).") from exc

        reader = csv.DictReader(io.StringIO(text, newline=""))
        if reader.fieldnames is None:
            raise CsvImportError(f"{name} : en-tête CSV manquant.")
        expected = EXPECTED_CSV_SCHEMAS[name]
        missing_cols = [col for col in expected if col not in reader.fieldnames]
        if missing_cols:
            raise CsvImportError(f"{name} : colonnes manquantes -> {', '.join(missing_cols)}.")
        parsed[name] = list(reader)
    return parsed


def _require_code(mapping: dict[str, int], code: str | None, csv_name: str, row_idx: int, col: str) -> int:
    if code is None or code not in mapping:
        raise CsvImportError(f"{csv_name} ligne {row_idx} : code '{col}' inconnu ou manquant ({code!r}).")
    return mapping[code]


def import_csv_bundle(files_by_name: Mapping[str, bytes | BinaryIO]) -> ImportReport:
    """Importe les 9 CSV dans PostgreSQL au sein d'une transaction atomique unique."""
    parsed = parse_uploaded_csvs(files_by_name)
    report = ImportReport()

    modele_ids: dict[str, int] = {}
    modele_tarifs: dict[str, tuple[float, float, float]] = {}
    benchmark_ids: dict[str, int] = {}
    scenario_ids: dict[str, int] = {}
    vuln_ids: dict[str, int] = {}
    occ_ids: dict[str, int] = {}
    exec_ids: dict[str, int] = {}
    exec_insert_children: set[str] = set()
    det_ids: dict[str, int] = {}

    with get_connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                # 1a. Modèles
                st_m = report.stats["modeles.csv"]
                for idx, row in enumerate(parsed["modeles.csv"], start=2):
                    st_m.total_csv += 1
                    code = _blank_to_none(row["code_modele"])
                    if not code:
                        raise CsvImportError(f"modeles.csv ligne {idx} : code_modele vide.")
                    t_in = _to_float_or_none(row["tarif_input_hors_cache_million"], "tarif_input_hors_cache_million", "modeles.csv", idx)
                    t_out = _to_float_or_none(row["tarif_output_million"], "tarif_output_million", "modeles.csv", idx)
                    t_cache = _to_float_or_none(row["tarif_lecture_cache_million"], "tarif_lecture_cache_million", "modeles.csv", idx)
                    cur.execute(
                        """
                        INSERT INTO modele (
                            nom_modele, editeur, version, taille_contexte_tokens, mode_utilisation,
                            tarif_input_hors_cache_million, tarif_output_million, tarif_lecture_cache_million
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_modele_nom_version DO UPDATE SET
                            editeur = EXCLUDED.editeur,
                            taille_contexte_tokens = EXCLUDED.taille_contexte_tokens,
                            mode_utilisation = EXCLUDED.mode_utilisation,
                            tarif_input_hors_cache_million = EXCLUDED.tarif_input_hors_cache_million,
                            tarif_output_million = EXCLUDED.tarif_output_million,
                            tarif_lecture_cache_million = EXCLUDED.tarif_lecture_cache_million
                        RETURNING id_modele, (xmax = 0) AS inserted;
                        """,
                        (
                            _blank_to_none(row["nom_modele"]),
                            _blank_to_none(row["editeur"]),
                            _blank_to_none(row["version"]),
                            _to_int_or_none(row["taille_contexte_tokens"], "taille_contexte_tokens", "modeles.csv", idx),
                            _blank_to_none(row["mode_utilisation"]),
                            t_in,
                            t_out,
                            t_cache,
                        ),
                    )
                    id_m, inserted = cur.fetchone()
                    modele_ids[code] = id_m
                    modele_tarifs[code] = (t_in or 0.0, t_out or 0.0, t_cache or 0.0)
                    if inserted:
                        st_m.inserted += 1
                    else:
                        st_m.updated += 1

                # 1b. Benchmarks
                st_b = report.stats["benchmarks.csv"]
                for idx, row in enumerate(parsed["benchmarks.csv"], start=2):
                    st_b.total_csv += 1
                    code = _blank_to_none(row["code_benchmark"])
                    if not code:
                        raise CsvImportError(f"benchmarks.csv ligne {idx} : code_benchmark vide.")
                    cur.execute(
                        """
                        INSERT INTO benchmark (nom, version)
                        VALUES (%s, %s)
                        ON CONFLICT ON CONSTRAINT uq_benchmark_nom_version DO UPDATE SET
                            nom = EXCLUDED.nom
                        RETURNING id_benchmark, (xmax = 0) AS inserted;
                        """,
                        (_blank_to_none(row["nom"]), _blank_to_none(row["version"])),
                    )
                    id_b, inserted = cur.fetchone()
                    benchmark_ids[code] = id_b
                    if inserted:
                        st_b.inserted += 1
                    else:
                        st_b.skipped += 1

                # 1c. Scénarios
                st_s = report.stats["scenarios.csv"]
                for idx, row in enumerate(parsed["scenarios.csv"], start=2):
                    st_s.total_csv += 1
                    code = _blank_to_none(row["code_scenario"])
                    if not code:
                        raise CsvImportError(f"scenarios.csv ligne {idx} : code_scenario vide.")
                    cur.execute(
                        """
                        INSERT INTO scenario (nom, description, version, difficulte)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_scenario_nom_version DO UPDATE SET
                            description = EXCLUDED.description,
                            difficulte = EXCLUDED.difficulte
                        RETURNING id_scenario, (xmax = 0) AS inserted;
                        """,
                        (
                            _blank_to_none(row["nom"]),
                            _blank_to_none(row["description"]),
                            _blank_to_none(row["version"]),
                            _blank_to_none(row["difficulte"]),
                        ),
                    )
                    id_s, inserted = cur.fetchone()
                    scenario_ids[code] = id_s
                    if inserted:
                        st_s.inserted += 1
                    else:
                        st_s.updated += 1

                # 2a. Benchmark <-> Scénario (N:N)
                st_bs = report.stats["benchmark_scenario.csv"]
                for idx, row in enumerate(parsed["benchmark_scenario.csv"], start=2):
                    st_bs.total_csv += 1
                    id_b = _require_code(benchmark_ids, _blank_to_none(row["code_benchmark"]), "benchmark_scenario.csv", idx, "code_benchmark")
                    id_s = _require_code(scenario_ids, _blank_to_none(row["code_scenario"]), "benchmark_scenario.csv", idx, "code_scenario")
                    cur.execute(
                        """
                        INSERT INTO benchmark_scenario (id_benchmark, id_scenario)
                        VALUES (%s, %s)
                        ON CONFLICT (id_benchmark, id_scenario) DO NOTHING
                        RETURNING id_benchmark;
                        """,
                        (id_b, id_s),
                    )
                    if cur.fetchone() is not None:
                        st_bs.inserted += 1
                    else:
                        st_bs.skipped += 1

                # 2b. Vulnérabilités
                st_v = report.stats["vulnerabilites.csv"]
                for idx, row in enumerate(parsed["vulnerabilites.csv"], start=2):
                    st_v.total_csv += 1
                    code = _blank_to_none(row["code_vuln"])
                    if not code:
                        raise CsvImportError(f"vulnerabilites.csv ligne {idx} : code_vuln vide.")
                    cur.execute(
                        """
                        INSERT INTO vulnerabilite (nom, description, severite, categorie, reference_cve)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_vulnerabilite_nom DO UPDATE SET
                            description = EXCLUDED.description,
                            severite = EXCLUDED.severite,
                            categorie = EXCLUDED.categorie,
                            reference_cve = EXCLUDED.reference_cve
                        RETURNING id_vuln, (xmax = 0) AS inserted;
                        """,
                        (
                            _blank_to_none(row["nom"]),
                            _blank_to_none(row["description"]),
                            _blank_to_none(row["severite"]),
                            _blank_to_none(row["categorie"]),
                            _blank_to_none(row["reference_cve"]),
                        ),
                    )
                    id_v, inserted = cur.fetchone()
                    vuln_ids[code] = id_v
                    if inserted:
                        st_v.inserted += 1
                    else:
                        st_v.updated += 1

                # 3. Occurrences attendues
                st_o = report.stats["occurrences_attendues.csv"]
                for idx, row in enumerate(parsed["occurrences_attendues.csv"], start=2):
                    st_o.total_csv += 1
                    code = _blank_to_none(row["code_occurrence"])
                    if not code:
                        raise CsvImportError(f"occurrences_attendues.csv ligne {idx} : code_occurrence vide.")
                    id_s = _require_code(scenario_ids, _blank_to_none(row["code_scenario"]), "occurrences_attendues.csv", idx, "code_scenario")
                    id_v = _require_code(vuln_ids, _blank_to_none(row["code_vuln"]), "occurrences_attendues.csv", idx, "code_vuln")
                    cur.execute(
                        """
                        INSERT INTO occurrence_attendue (emplacement_libelle, id_scenario, id_vuln)
                        VALUES (%s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_occurrence_scenario_vuln_emp DO UPDATE SET
                            emplacement_libelle = EXCLUDED.emplacement_libelle
                        RETURNING id_occurrence, (xmax = 0) AS inserted;
                        """,
                        (_blank_to_none(row["emplacement_libelle"]), id_s, id_v),
                    )
                    id_o, inserted = cur.fetchone()
                    occ_ids[code] = id_o
                    if inserted:
                        st_o.inserted += 1
                    else:
                        st_o.skipped += 1

                # 4. Exécutions (UPSERT idempotent sur (id_modele, id_scenario, date_heure_debut))
                st_e = report.stats["executions.csv"]
                for idx, row in enumerate(parsed["executions.csv"], start=2):
                    st_e.total_csv += 1
                    code = _blank_to_none(row["code_execution"])
                    if not code:
                        raise CsvImportError(f"executions.csv ligne {idx} : code_execution vide.")
                    code_m = _blank_to_none(row["code_modele"])
                    id_m = _require_code(modele_ids, code_m, "executions.csv", idx, "code_modele")
                    id_s = _require_code(scenario_ids, _blank_to_none(row["code_scenario"]), "executions.csv", idx, "code_scenario")
                    debut = _blank_to_none(row["date_heure_debut"])
                    fin = _blank_to_none(row["date_heure_fin"])
                    statut = _blank_to_none(row["statut"])

                    cur.execute(
                        """
                        SELECT e.id_execution, e.statut,
                               (SELECT COUNT(*) FROM detection d WHERE d.id_execution = e.id_execution)
                        FROM execution e
                        WHERE e.id_modele = %s AND e.id_scenario = %s AND e.date_heure_debut = %s;
                        """,
                        (id_m, id_s, debut),
                    )
                    existing = cur.fetchone()

                    fallback_tarifs = modele_tarifs[code_m]  # type: ignore[index]
                    t_in_h = _to_float_or_none(row["tarif_input_hors_cache_historique"], "tarif_input_hors_cache_historique", "executions.csv", idx)
                    t_out_h = _to_float_or_none(row["tarif_output_historique"], "tarif_output_historique", "executions.csv", idx)
                    t_cache_h = _to_float_or_none(row["tarif_lecture_cache_historique"], "tarif_lecture_cache_historique", "executions.csv", idx)

                    cur.execute(
                        """
                        INSERT INTO execution (
                            date_heure_debut, date_heure_fin, statut,
                            tokens_input_hors_cache, tokens_output, tokens_lecture_cache,
                            tarif_input_hors_cache_historique, tarif_output_historique, tarif_lecture_cache_historique,
                            id_modele, id_scenario
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_execution_modele_scen_debut DO UPDATE SET
                            date_heure_fin = EXCLUDED.date_heure_fin,
                            statut = EXCLUDED.statut,
                            tokens_input_hors_cache = EXCLUDED.tokens_input_hors_cache,
                            tokens_output = EXCLUDED.tokens_output,
                            tokens_lecture_cache = EXCLUDED.tokens_lecture_cache,
                            tarif_input_hors_cache_historique = EXCLUDED.tarif_input_hors_cache_historique,
                            tarif_output_historique = EXCLUDED.tarif_output_historique,
                            tarif_lecture_cache_historique = EXCLUDED.tarif_lecture_cache_historique
                        RETURNING id_execution;
                        """,
                        (
                            debut,
                            fin,
                            statut,
                            _to_int_or_none(row["tokens_input_hors_cache"], "tokens_input_hors_cache", "executions.csv", idx),
                            _to_int_or_none(row["tokens_output"], "tokens_output", "executions.csv", idx),
                            _to_int_or_none(row["tokens_lecture_cache"], "tokens_lecture_cache", "executions.csv", idx),
                            fallback_tarifs[0] if t_in_h is None else t_in_h,
                            fallback_tarifs[1] if t_out_h is None else t_out_h,
                            fallback_tarifs[2] if t_cache_h is None else t_cache_h,
                            id_m,
                            id_s,
                        ),
                    )
                    id_e = int(cur.fetchone()[0])
                    exec_ids[code] = id_e

                    if existing is None:
                        st_e.inserted += 1
                        exec_insert_children.add(code)
                    else:
                        _, old_statut, existing_det_count = existing
                        if int(existing_det_count) == 0:
                            exec_insert_children.add(code)
                        if old_statut != statut:
                            st_e.updated += 1
                        else:
                            st_e.skipped += 1

                # 5. Détections (insérées uniquement pour les exécutions nouvelles ou sans détections)
                st_d = report.stats["detections.csv"]
                for idx, row in enumerate(parsed["detections.csv"], start=2):
                    st_d.total_csv += 1
                    code = _blank_to_none(row["code_detection"])
                    if not code:
                        raise CsvImportError(f"detections.csv ligne {idx} : code_detection vide.")
                    code_e = _blank_to_none(row["code_execution"])
                    id_e = _require_code(exec_ids, code_e, "detections.csv", idx, "code_execution")
                    if code_e not in exec_insert_children:
                        st_d.skipped += 1
                        continue

                    code_o = _blank_to_none(row["code_occurrence"])
                    id_o = _require_code(occ_ids, code_o, "detections.csv", idx, "code_occurrence") if code_o else None
                    cur.execute(
                        """
                        INSERT INTO detection (
                            emplacement_signale, severite_estimee, probleme_signale,
                            id_execution, id_occurrence
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING id_detection;
                        """,
                        (
                            _blank_to_none(row["emplacement_signale"]),
                            _blank_to_none(row["severite_estimee"]),
                            _blank_to_none(row["probleme_signale"]),
                            id_e,
                            id_o,
                        ),
                    )
                    det_ids[code] = int(cur.fetchone()[0])
                    st_d.inserted += 1

                # 6. Preuves
                st_p = report.stats["preuves.csv"]
                for idx, row in enumerate(parsed["preuves.csv"], start=2):
                    st_p.total_csv += 1
                    code_d = _blank_to_none(row["code_detection"])
                    if code_d is None:
                        raise CsvImportError(f"preuves.csv ligne {idx} : code_detection vide.")
                    if code_d not in det_ids:
                        # Si la détection appartenait à une exécution déjà importée, on ignore sans dupliquer
                        st_p.skipped += 1
                        continue
                    cur.execute(
                        """
                        INSERT INTO preuve (
                            outil, commande, resultat, horodatage, statut_validation, id_detection
                        )
                        VALUES (%s, %s, %s, %s, %s, %s);
                        """,
                        (
                            _blank_to_none(row["outil"]),
                            _blank_to_none(row["commande"]),
                            _blank_to_none(row["resultat"]),
                            _blank_to_none(row["horodatage"]),
                            _blank_to_none(row["statut_validation"]) or "non_verifiee",
                            det_ids[code_d],
                        ),
                    )
                    st_p.inserted += 1

    clear_data_caches()
    return report


def translate_db_error(exc: psycopg.Error) -> str:
    """Formate une erreur SQL PostgreSQL en message lisible pour l'évaluateur."""
    sqlstate = getattr(exc, "sqlstate", None)
    diag = getattr(exc, "diag", None)
    primary = diag.message_primary if diag and diag.message_primary else str(exc)
    if sqlstate == "23514":
        return f"Contrainte métier / CHECK violée (SQLSTATE 23514) : {primary}"
    if sqlstate == "23505":
        return f"Doublon détecté sur contrainte UNIQUE (SQLSTATE 23505) : {primary}"
    if sqlstate == "23503":
        return f"Référence étrangère invalide (SQLSTATE 23503) : {primary}"
    return f"Erreur PostgreSQL ({sqlstate or 'N/A'}) : {primary}"
