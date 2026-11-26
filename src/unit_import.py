"""Socle de normalisation canonique, registre déclaratif TableSpec et templates CSV unitaires.

Ce module est en pur Python (zéro dépendance à Streamlit ou à une connexion DB active)
afin de garantir une testabilité unitaire à 100 % en mémoire.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import io
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping

# ---------------------------------------------------------------------------
# Garde-fous de volumétrie (SEC-1)
# ---------------------------------------------------------------------------
MAX_FILE_BYTES: int = 10 * 1024 * 1024  # 10 Mo max par fichier en mémoire
MAX_CSV_ROWS: int = 50_000              # 50 000 lignes max par import CSV

FOUR_PLACES: Decimal = Decimal("0.0001")
MAX_NUMERIC_10_4: Decimal = Decimal("999999.9999")

# Préfixes interdits sur les libellés de référentiels (anti-CSV Formula Injection, SEC-2)
FORBIDDEN_LABEL_PREFIXES: tuple[str, ...] = ("=", "+", "@", "\t", "\r")

# Colonnes techniques issues des exports lot 9 CSV tolérées et ignorées en import unitaire
IGNORED_LEGACY_CODE_COLS: frozenset[str] = frozenset(
    {
        "code_modele",
        "code_benchmark",
        "code_scenario",
        "code_vuln",
        "code_occurrence",
        "code_execution",
        "code_detection",
        "code_preuve",
    }
)


# ---------------------------------------------------------------------------
# Exceptions métier
# ---------------------------------------------------------------------------
class UnitImportError(Exception):
    """Erreur de validation structurelle, de typage ou de règle métier."""


class ConcurrencyConflictError(UnitImportError):
    """Erreur levée lorsqu'une ligne cible a été modifiée en base entre la Phase 1 et la Phase 2 (CONC-1)."""


# ---------------------------------------------------------------------------
# Fonctions de normalisation canonique (SQL-4, ST-3, SEC-2, MET-4)
# ---------------------------------------------------------------------------
def blank_to_none(val: Any) -> str | None:
    """Convertit None ou une chaîne vide/espaces en None, sinon retourne la chaîne nettoyée (MET-4)."""
    if val is None:
        return None
    if isinstance(val, str):
        stripped = val.strip()
        return None if stripped == "" else stripped
    stripped = str(val).strip()
    return None if stripped == "" else stripped


def norm_numeric_4(
    val: str | Decimal | float | int | None,
    *,
    field_name: str = "valeur",
    min_value: Decimal | float | int | None = Decimal("0.0000"),
) -> Decimal | None:
    """Normalise un tarif ou nombre en Decimal quantifié à 4 décimales (NUMERIC(10,4), SQL-4)."""
    if isinstance(val, bool):
        raise UnitImportError(f"Champ '{field_name}' : booléen non autorisé pour un nombre décimal.")
    if val is None:
        return None
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned == "":
            return None
    else:
        cleaned = str(val).strip()

    try:
        dec = Decimal(cleaned).quantize(FOUR_PLACES)
    except (InvalidOperation, ValueError) as exc:
        raise UnitImportError(f"Champ '{field_name}' : nombre décimal invalide ({val!r}).") from exc

    if not dec.is_finite():
        raise UnitImportError(f"Champ '{field_name}' : valeur non finie interdite ({val!r}).")

    if min_value is not None:
        min_dec = Decimal(str(min_value)).quantize(FOUR_PLACES)
        if dec < min_dec:
            raise UnitImportError(
                f"Champ '{field_name}' : la valeur {dec} doit être >= {min_dec}."
            )

    if abs(dec) > MAX_NUMERIC_10_4:
        raise UnitImportError(
            f"Champ '{field_name}' : dépassement de capacité NUMERIC(10,4) ({dec})."
        )
    return dec


def norm_int(
    val: str | int | None,
    *,
    field_name: str = "valeur",
    min_value: int | None = None,
) -> int | None:
    """Normalise une valeur en entier Python avec vérification optionnelle de borne minimale."""
    if isinstance(val, bool):
        raise UnitImportError(f"Champ '{field_name}' : booléen non autorisé pour un entier.")
    if val is None:
        return None
    if isinstance(val, int):
        res = val
    else:
        cleaned = blank_to_none(val)
        if cleaned is None:
            return None
        try:
            res = int(cleaned)
        except ValueError as exc:
            raise UnitImportError(
                f"Champ '{field_name}' : entier invalide ({val!r})."
            ) from exc

    if min_value is not None and res < min_value:
        raise UnitImportError(
            f"Champ '{field_name}' : la valeur {res} doit être >= {min_value}."
        )
    return res


def norm_timestamp(
    val: str | datetime | None,
    *,
    field_name: str = "horodatage",
) -> datetime | None:
    """Normalise un horodatage en datetime naïf à la seconde (tzinfo=None, microsecond=0, SQL-4)."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None, microsecond=0)
    if not isinstance(val, str):
        raise UnitImportError(f"Champ '{field_name}' : format d'horodatage invalide ({val!r}).")

    cleaned = val.strip()
    if cleaned == "":
        return None

    iso_candidate = cleaned[:-1] if cleaned.endswith(("Z", "z")) else cleaned
    try:
        dt = datetime.fromisoformat(iso_candidate)
    except ValueError as exc:
        raise UnitImportError(
            f"Champ '{field_name}' : horodatage ISO invalide ({val!r}). Format attendu : YYYY-MM-DD HH:MM:SS."
        ) from exc
    return dt.replace(tzinfo=None, microsecond=0)


def resolve_canonical_option(
    val: str | None,
    existing_options: Iterable[str],
) -> str | None:
    """Résout une saisie libre sans sensibilité à la casse vers la graphie canonique existante (ST-3).

    Préserve par exemple 'OpenAI', 'Google', 'Anthropic' pour ne pas casser src/ui/logos.py.
    """
    cleaned = blank_to_none(val)
    if cleaned is None:
        return None
    target_lower = cleaned.lower()
    for opt in existing_options:
        if not opt:
            continue
        opt_stripped = opt.strip()
        if opt_stripped.lower() == target_lower:
            return opt_stripped
    return cleaned


def validate_safe_label(val: str | None, field_name: str) -> str | None:
    """Vérifie qu'un libellé de référentiel ne commence pas par un préfixe de formule CSV (SEC-2)."""
    if val is None:
        return None
    raw_str = str(val)
    if raw_str.startswith(FORBIDDEN_LABEL_PREFIXES):
        raise UnitImportError(
            f"Champ '{field_name}' : préfixe de formule interdit ({FORBIDDEN_LABEL_PREFIXES}) dans {val!r} (SEC-2)."
        )
    cleaned = blank_to_none(raw_str)
    if cleaned is None:
        return None
    if cleaned.startswith(FORBIDDEN_LABEL_PREFIXES):
        raise UnitImportError(
            f"Champ '{field_name}' : préfixe de formule interdit ({FORBIDDEN_LABEL_PREFIXES}) dans {val!r} (SEC-2)."
        )
    return cleaned


# ---------------------------------------------------------------------------
# Validateur métier d'exécution (MET-3 & chk_execution_*)
# ---------------------------------------------------------------------------
def validate_execution_business_rules(
    data_or_statut: Mapping[str, Any] | str | None = None,
    *,
    statut: str | None = None,
    date_heure_debut: datetime | str | None = None,
    date_heure_fin: datetime | str | None = None,
    tokens_input_hors_cache: int | str | None = None,
    tokens_output: int | str | None = None,
    tokens_lecture_cache: int | str | None = None,
) -> None:
    """Valide les contraintes métier d'une exécution (MET-3, chk_execution_dates, chk_execution_terminee_complete)."""
    if isinstance(data_or_statut, Mapping):
        statut = data_or_statut.get("statut", statut)
        date_heure_debut = data_or_statut.get("date_heure_debut", date_heure_debut)
        date_heure_fin = data_or_statut.get("date_heure_fin", date_heure_fin)
        tokens_input_hors_cache = data_or_statut.get(
            "tokens_input_hors_cache", tokens_input_hors_cache
        )
        tokens_output = data_or_statut.get("tokens_output", tokens_output)
        tokens_lecture_cache = data_or_statut.get(
            "tokens_lecture_cache", tokens_lecture_cache
        )
    elif isinstance(data_or_statut, str) and statut is None:
        statut = data_or_statut

    clean_statut = blank_to_none(statut)
    allowed_statuts = ("en_cours", "terminee", "echouee")
    if clean_statut not in allowed_statuts:
        raise UnitImportError(
            f"Champ 'statut' invalide ({statut!r}). Valeurs autorisées : {', '.join(allowed_statuts)}."
        )

    dt_debut = (
        norm_timestamp(date_heure_debut, field_name="date_heure_debut")
        if not isinstance(date_heure_debut, datetime)
        else date_heure_debut.replace(tzinfo=None, microsecond=0)
    )
    dt_fin = (
        norm_timestamp(date_heure_fin, field_name="date_heure_fin")
        if not isinstance(date_heure_fin, datetime)
        else date_heure_fin.replace(tzinfo=None, microsecond=0)
    )

    if dt_debut is None:
        raise UnitImportError("Champ 'date_heure_debut' obligatoire pour une exécution.")

    t_in = norm_int(tokens_input_hors_cache, field_name="tokens_input_hors_cache", min_value=0)
    t_out = norm_int(tokens_output, field_name="tokens_output", min_value=0)
    t_cache = norm_int(tokens_lecture_cache, field_name="tokens_lecture_cache", min_value=0)

    # MET-3 : une exécution 'en_cours' ne doit jamais avoir de date_heure_fin
    if clean_statut == "en_cours" and dt_fin is not None:
        raise UnitImportError(
            "Incohérence métier (MET-3) : une exécution au statut 'en_cours' ne peut pas avoir de 'date_heure_fin'."
        )

    # chk_execution_terminee_complete : 'terminee' exige date_heure_fin et les 3 compteurs de tokens
    if clean_statut == "terminee":
        missing_fields: list[str] = []
        if dt_fin is None:
            missing_fields.append("date_heure_fin")
        if t_in is None:
            missing_fields.append("tokens_input_hors_cache")
        if t_out is None:
            missing_fields.append("tokens_output")
        if t_cache is None:
            missing_fields.append("tokens_lecture_cache")
        if missing_fields:
            raise UnitImportError(
                "Une exécution au statut 'terminee' exige que les champs suivants soient renseignés : "
                + ", ".join(missing_fields)
                + "."
            )

    # chk_execution_dates : date_heure_fin >= date_heure_debut
    if dt_fin is not None and dt_fin < dt_debut:
        raise UnitImportError(
            f"Incohérence temporelle : 'date_heure_fin' ({dt_fin}) est antérieure à 'date_heure_debut' ({dt_debut})."
        )


# ---------------------------------------------------------------------------
# Dataclasses du moteur déclaratif & Diff 3 paniers (ARCH-1, CONC-1)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ParentRef:
    """Décrit une dépendance vers une table parente résolue par clé naturelle dans un CSV unitaire."""

    parent_table: str
    csv_columns: tuple[str, ...]
    parent_key_cols: tuple[str, ...]
    fk_column: str
    label: str = ""


@dataclass(frozen=True)
class TableSpec:
    """Spécification déclarative complète d'une table à clé naturelle unique (ARCH-1)."""

    table_name: str
    label: str
    level: int
    pk_col: str
    natural_key_cols: tuple[str, ...]
    mutable_cols: tuple[str, ...]
    required_csv_cols: tuple[str, ...]
    optional_csv_cols: tuple[str, ...] = ()
    parent_refs: tuple[ParentRef, ...] = ()
    check_values: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    safe_label_cols: tuple[str, ...] = ()

    @property
    def all_csv_cols(self) -> tuple[str, ...]:
        """Toutes les colonnes attendues dans le modèle CSV officiel de la table."""
        return self.required_csv_cols + self.optional_csv_cols

    @property
    def db_cols(self) -> tuple[str, ...]:
        """Toutes les colonnes métier persistées dans la table PostgreSQL (hors PK auto-incrémentée)."""
        return self.natural_key_cols + self.mutable_cols


@dataclass
class FieldDiff:
    """Différence unitaire détectée sur une colonne mutable (Panier 3)."""

    column: str
    old_value: Any
    new_value: Any


@dataclass
class MissingParent:
    """Parent absent de PostgreSQL détecté lors de la pré-analyse d'un CSV unitaire (ARCH-2)."""

    parent_table: str
    parent_key: tuple[Any, ...]
    row_numbers: list[int] = field(default_factory=list)
    prefill_values: dict[str, Any] = field(default_factory=dict)


@dataclass
class UnitRowPlan:
    """Résultat de pré-analyse pour une ligne unitaire (formulaire ou CSV)."""

    row_number: int
    natural_key: tuple[Any, ...]
    resolved_values: dict[str, Any]
    action: Literal["insert", "skip_identical", "update"]
    diffs: list[FieldDiff] = field(default_factory=list)
    db_pk: int | tuple[int, int] | None = None
    db_snapshot_tuple: tuple[Any, ...] | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class PreAnalysisPlan:
    """Bilan complet de la pré-analyse en mémoire d'un fichier CSV unitaire (3 paniers + blocages)."""

    table_name: str
    total_rows: int
    missing_parents: list[MissingParent] = field(default_factory=list)
    to_insert: list[UnitRowPlan] = field(default_factory=list)
    identical_skipped: list[UnitRowPlan] = field(default_factory=list)
    modified_to_confirm: list[UnitRowPlan] = field(default_factory=list)
    row_errors: list[str] = field(default_factory=list)
    existing_count: int = 0
    all_valid_rows: list[UnitRowPlan] = field(default_factory=list)

    @property
    def has_blocking_issues(self) -> bool:
        """Indique si l'import est bloqué par des erreurs de validation ou des parents manquants."""
        return bool(self.row_errors or self.missing_parents)


# ---------------------------------------------------------------------------
# Registre déclaratif TABLE_SPECS des 7 tables à clé naturelle unique
# ---------------------------------------------------------------------------
TABLE_SPECS: dict[str, TableSpec] = {
    "modele": TableSpec(
        table_name="modele",
        label="Modèle LLM",
        level=1,
        pk_col="id_modele",
        natural_key_cols=("nom_modele", "version"),
        mutable_cols=(
            "editeur",
            "taille_contexte_tokens",
            "mode_utilisation",
            "tarif_input_hors_cache_million",
            "tarif_output_million",
            "tarif_lecture_cache_million",
        ),
        required_csv_cols=(
            "nom_modele",
            "editeur",
            "version",
            "taille_contexte_tokens",
            "mode_utilisation",
            "tarif_input_hors_cache_million",
            "tarif_output_million",
            "tarif_lecture_cache_million",
        ),
        optional_csv_cols=(),
        parent_refs=(),
        check_values={"mode_utilisation": ("API", "local")},
        safe_label_cols=("nom_modele", "editeur"),
    ),
    "benchmark": TableSpec(
        table_name="benchmark",
        label="Benchmark",
        level=1,
        pk_col="id_benchmark",
        natural_key_cols=("nom", "version"),
        mutable_cols=(),
        required_csv_cols=("nom",),
        optional_csv_cols=("version",),
        parent_refs=(),
        check_values={},
        safe_label_cols=("nom",),
    ),
    "scenario": TableSpec(
        table_name="scenario",
        label="Scénario IoT",
        level=1,
        pk_col="id_scenario",
        natural_key_cols=("nom", "version"),
        mutable_cols=("description", "difficulte"),
        required_csv_cols=("nom", "description", "version", "difficulte"),
        optional_csv_cols=(),
        parent_refs=(),
        check_values={"difficulte": ("facile", "moyenne", "difficile", "expert")},
        safe_label_cols=("nom",),
    ),
    "vulnerabilite": TableSpec(
        table_name="vulnerabilite",
        label="Vulnérabilité",
        level=1,
        pk_col="id_vuln",
        natural_key_cols=("nom",),
        mutable_cols=("description", "severite", "categorie", "reference_cve"),
        required_csv_cols=("nom", "description", "severite", "categorie"),
        optional_csv_cols=("reference_cve",),
        parent_refs=(),
        check_values={"severite": ("faible", "moyenne", "haute", "critique")},
        safe_label_cols=("nom", "categorie"),
    ),
    "benchmark_scenario": TableSpec(
        table_name="benchmark_scenario",
        label="Association Benchmark ↔ Scénario",
        level=2,
        pk_col="id_benchmark",
        natural_key_cols=("id_benchmark", "id_scenario"),
        mutable_cols=(),
        required_csv_cols=("nom_benchmark", "version_benchmark", "nom_scenario", "version_scenario"),
        optional_csv_cols=(),
        parent_refs=(
            ParentRef(
                parent_table="benchmark",
                csv_columns=("nom_benchmark", "version_benchmark"),
                parent_key_cols=("nom", "version"),
                fk_column="id_benchmark",
                label="Benchmark",
            ),
            ParentRef(
                parent_table="scenario",
                csv_columns=("nom_scenario", "version_scenario"),
                parent_key_cols=("nom", "version"),
                fk_column="id_scenario",
                label="Scénario",
            ),
        ),
        check_values={},
        safe_label_cols=("nom_benchmark", "nom_scenario"),
    ),
    "occurrence_attendue": TableSpec(
        table_name="occurrence_attendue",
        label="Occurrence attendue (Vérité terrain)",
        level=2,
        pk_col="id_occurrence",
        natural_key_cols=("id_scenario", "id_vuln", "emplacement_libelle"),
        mutable_cols=(),
        required_csv_cols=(
            "nom_scenario",
            "version_scenario",
            "nom_vulnerabilite",
            "emplacement_libelle",
        ),
        optional_csv_cols=(),
        parent_refs=(
            ParentRef(
                parent_table="scenario",
                csv_columns=("nom_scenario", "version_scenario"),
                parent_key_cols=("nom", "version"),
                fk_column="id_scenario",
                label="Scénario",
            ),
            ParentRef(
                parent_table="vulnerabilite",
                csv_columns=("nom_vulnerabilite",),
                parent_key_cols=("nom",),
                fk_column="id_vuln",
                label="Vulnérabilité",
            ),
        ),
        check_values={},
        safe_label_cols=("nom_scenario", "nom_vulnerabilite"),
    ),
    "execution": TableSpec(
        table_name="execution",
        label="Exécution d'évaluation",
        level=3,
        pk_col="id_execution",
        natural_key_cols=("id_modele", "id_scenario", "date_heure_debut"),
        mutable_cols=(
            "date_heure_fin",
            "statut",
            "tokens_input_hors_cache",
            "tokens_output",
            "tokens_lecture_cache",
            "tarif_input_hors_cache_historique",
            "tarif_output_historique",
            "tarif_lecture_cache_historique",
        ),
        required_csv_cols=(
            "nom_modele",
            "version_modele",
            "nom_scenario",
            "version_scenario",
            "date_heure_debut",
            "statut",
        ),
        optional_csv_cols=(
            "date_heure_fin",
            "tokens_input_hors_cache",
            "tokens_output",
            "tokens_lecture_cache",
            "tarif_input_hors_cache_historique",
            "tarif_output_historique",
            "tarif_lecture_cache_historique",
        ),
        parent_refs=(
            ParentRef(
                parent_table="modele",
                csv_columns=("nom_modele", "version_modele"),
                parent_key_cols=("nom_modele", "version"),
                fk_column="id_modele",
                label="Modèle LLM",
            ),
            ParentRef(
                parent_table="scenario",
                csv_columns=("nom_scenario", "version_scenario"),
                parent_key_cols=("nom", "version"),
                fk_column="id_scenario",
                label="Scénario IoT",
            ),
        ),
        check_values={"statut": ("en_cours", "terminee", "echouee")},
        safe_label_cols=("nom_modele", "nom_scenario"),
    ),
}


# ---------------------------------------------------------------------------
# Générateur de templates CSV pour les 9 tables (dont detection SQL-3 & preuve)
# ---------------------------------------------------------------------------
CSV_TEMPLATE_COLUMNS: dict[str, tuple[str, ...]] = {
    **{name: spec.all_csv_cols for name, spec in TABLE_SPECS.items()},
    "detection": (
        "emplacement_signale",
        "severite_estimee",
        "probleme_signale",
        "nom_vulnerabilite_attendue",
        "emplacement_attendu",
    ),
    "preuve": (
        "outil",
        "commande",
        "resultat",
        "horodatage",
        "statut_validation",
    ),
}

_CSV_TEMPLATE_SAMPLE_ROWS: dict[str, list[dict[str, str]]] = {
    "modele": [
        {
            "nom_modele": "GPT-4o",
            "editeur": "OpenAI",
            "version": "2024-11-20",
            "taille_contexte_tokens": "128000",
            "mode_utilisation": "API",
            "tarif_input_hors_cache_million": "2.5000",
            "tarif_output_million": "10.0000",
            "tarif_lecture_cache_million": "1.2500",
        }
    ],
    "benchmark": [
        {
            "nom": "IoT-Sec-Core",
            "version": "1.0",
        }
    ],
    "scenario": [
        {
            "nom": "Passerelle MQTT Industrielle",
            "description": "Audit de configuration broker Mosquitto et firmware passerelle ARM.",
            "version": "1.0",
            "difficulte": "moyenne",
        }
    ],
    "vulnerabilite": [
        {
            "nom": "Injection de commande OS",
            "description": "Exécution de commandes shell arbitraires via paramètre non filtré.",
            "severite": "critique",
            "categorie": "Injection",
            "reference_cve": "CVE-2024-12345",
        }
    ],
    "benchmark_scenario": [
        {
            "nom_benchmark": "IoT-Sec-Core",
            "version_benchmark": "1.0",
            "nom_scenario": "Passerelle MQTT Industrielle",
            "version_scenario": "1.0",
        }
    ],
    "occurrence_attendue": [
        {
            "nom_scenario": "Passerelle MQTT Industrielle",
            "version_scenario": "1.0",
            "nom_vulnerabilite": "Injection de commande OS",
            "emplacement_libelle": "src/mqtt_handler.c:142",
        }
    ],
    "execution": [
        {
            "nom_modele": "GPT-4o",
            "version_modele": "2024-11-20",
            "nom_scenario": "Passerelle MQTT Industrielle",
            "version_scenario": "1.0",
            "date_heure_debut": "2026-03-15 10:00:00",
            "date_heure_fin": "2026-03-15 10:02:30",
            "statut": "terminee",
            "tokens_input_hors_cache": "14500",
            "tokens_output": "3200",
            "tokens_lecture_cache": "8000",
            "tarif_input_hors_cache_historique": "2.5000",
            "tarif_output_historique": "10.0000",
            "tarif_lecture_cache_historique": "1.2500",
        }
    ],
    "detection": [
        {
            "emplacement_signale": "src/mqtt_handler.c ligne 142",
            "severite_estimee": "critique",
            "probleme_signale": "Appel system() non sécurisé sur payload MQTT",
            "nom_vulnerabilite_attendue": "Injection de commande OS",
            "emplacement_attendu": "src/mqtt_handler.c:142",
        }
    ],
    "preuve": [
        {
            "outil": "semgrep",
            "commande": "semgrep --config p/c src/mqtt_handler.c",
            "resultat": "Rule c.lang.security.insecure-system-call matched at line 142",
            "horodatage": "2026-03-15 10:01:45",
            "statut_validation": "non_verifiee",
        }
    ],
}


_GLOBAL_CHILD_TEMPLATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "detection": (
        "nom_modele",
        "version_modele",
        "nom_scenario",
        "version_scenario",
        "date_heure_debut",
        "emplacement_signale",
        "severite_estimee",
        "probleme_signale",
        "nom_vulnerabilite_attendue",
        "emplacement_attendu",
    ),
    "preuve": (
        "id_detection",
        "outil",
        "commande",
        "resultat",
        "horodatage",
        "statut_validation",
    ),
}

_GLOBAL_CHILD_SAMPLE_ROWS: dict[str, list[dict[str, str]]] = {
    "detection": [
        {
            "nom_modele": "GPT-4o",
            "version_modele": "2024-11-20",
            "nom_scenario": "Passerelle MQTT Industrielle",
            "version_scenario": "1.0",
            "date_heure_debut": "2026-03-15 10:00:00",
            "emplacement_signale": "src/mqtt_handler.c ligne 142",
            "severite_estimee": "critique",
            "probleme_signale": "Appel system() non sécurisé sur payload MQTT",
            "nom_vulnerabilite_attendue": "Injection de commande OS",
            "emplacement_attendu": "src/mqtt_handler.c:142",
        }
    ],
    "preuve": [
        {
            "id_detection": "1",
            "outil": "semgrep",
            "commande": "semgrep --config p/c src/mqtt_handler.c",
            "resultat": "Rule c.lang.security.insecure-system-call matched at line 142",
            "horodatage": "2026-03-15 10:01:45",
            "statut_validation": "non_verifiee",
        }
    ],
}


def build_csv_template(
    table_name: str,
    *,
    include_sample_row: bool = True,
    global_scope: bool = False,
) -> bytes:
    """Génère en mémoire les octets UTF-8 d'un modèle CSV officiel pour l'une des 9 tables."""
    if table_name not in CSV_TEMPLATE_COLUMNS:
        raise UnitImportError(
            f"Table inconnue pour la génération de modèle CSV : {table_name!r}."
        )
    if global_scope and table_name in _GLOBAL_CHILD_TEMPLATE_COLUMNS:
        columns = _GLOBAL_CHILD_TEMPLATE_COLUMNS[table_name]
        samples = _GLOBAL_CHILD_SAMPLE_ROWS.get(table_name, [])
    else:
        columns = CSV_TEMPLATE_COLUMNS[table_name]
        samples = _CSV_TEMPLATE_SAMPLE_ROWS.get(table_name, [])
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    if include_sample_row:
        for sample in samples:
            writer.writerow({col: sample.get(col, "") for col in columns})
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------------------
# Étape 2 : Empreinte SHA-256, Parsing CSV en mémoire & Moteur de Pré-analyse
# ---------------------------------------------------------------------------
_REQUIRED_CHILD_CSV_COLS: dict[str, tuple[str, ...]] = {
    "detection": (
        "emplacement_signale",
        "severite_estimee",
        "probleme_signale",
    ),
    "preuve": (
        "outil",
        "commande",
        "resultat",
        "horodatage",
    ),
}

_NUMERIC_4_COLS: frozenset[str] = frozenset(
    {
        "tarif_input_hors_cache_million",
        "tarif_output_million",
        "tarif_lecture_cache_million",
        "tarif_input_hors_cache_historique",
        "tarif_output_historique",
        "tarif_lecture_cache_historique",
    }
)

_POSITIVE_INT_COLS: frozenset[str] = frozenset({"taille_contexte_tokens"})
_NON_NEGATIVE_INT_COLS: frozenset[str] = frozenset(
    {
        "tokens_input_hors_cache",
        "tokens_output",
        "tokens_lecture_cache",
    }
)
_TIMESTAMP_COLS: frozenset[str] = frozenset(
    {
        "date_heure_debut",
        "date_heure_fin",
        "horodatage",
    }
)
_ID_INT_COLS: frozenset[str] = frozenset(
    {
        "id_modele",
        "id_benchmark",
        "id_scenario",
        "id_vuln",
        "id_occurrence",
        "id_execution",
        "id_detection",
        "id_preuve",
    }
)

_EXECUTION_TARIFF_PAIRS: tuple[tuple[str, str], ...] = (
    ("tarif_input_hors_cache_historique", "tarif_input_hors_cache_million"),
    ("tarif_output_historique", "tarif_output_million"),
    ("tarif_lecture_cache_historique", "tarif_lecture_cache_million"),
)

MET1_EDITEUR_WARNING: str = (
    "Attention : modifier l'éditeur affectera également l'affichage de toutes les exécutions historiques liées à ce modèle."
)


def compute_bytes_sha256(raw_bytes: bytes) -> str:
    """Calcule l'empreinte SHA-256 hexadécimale d'un contenu binaire en mémoire (ST-5)."""
    if not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
        raise UnitImportError("compute_bytes_sha256 attend des octets (bytes).")
    return hashlib.sha256(bytes(raw_bytes)).hexdigest()


def normalize_column_value(col_name: str, val: Any) -> Any:
    """Normalise la valeur d'une colonne selon son type canonique du schéma Eval-IoT (SQL-4)."""
    if col_name in _NUMERIC_4_COLS:
        return norm_numeric_4(val, field_name=col_name, min_value=Decimal("0.0000"))
    if col_name in _POSITIVE_INT_COLS:
        return norm_int(val, field_name=col_name, min_value=1)
    if col_name in _NON_NEGATIVE_INT_COLS:
        return norm_int(val, field_name=col_name, min_value=0)
    if col_name in _ID_INT_COLS:
        return norm_int(val, field_name=col_name, min_value=1)
    if col_name in _TIMESTAMP_COLS:
        return norm_timestamp(val, field_name=col_name)
    return blank_to_none(val)


@lru_cache(maxsize=1)
def _load_legacy_code_catalog() -> dict[str, dict[str, Any]]:
    """Charge les tables de correspondance code_* -> clés naturelles depuis donnees-csv/ et donnees_csv_test/.

    Permet d'utiliser directement les fichiers individuels des dossiers de test (ex: executions.csv,
    benchmark_scenario.csv, occurrences_attendues.csv, detections.csv, preuves.csv) dans l'import CSV unitaire.
    """
    catalog: dict[str, dict[str, Any]] = {
        "modele": {},
        "benchmark": {},
        "scenario": {},
        "vulnerabilite": {},
        "occurrence": {},
        "execution": {},
        "detection": {},
    }
    root = Path(__file__).resolve().parent.parent
    for folder_name in ("donnees-csv", "donnees_csv_test"):
        folder = root / folder_name
        if not folder.is_dir():
            continue

        # 1. Modèles : code_modele -> (nom_modele, version)
        f_mod = folder / "modeles.csv"
        if f_mod.is_file():
            with f_mod.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_modele"))
                    if code:
                        catalog["modele"][code] = (
                            blank_to_none(r.get("nom_modele")) or "",
                            blank_to_none(r.get("version")) or "",
                        )

        # 2. Benchmarks : code_benchmark -> (nom, version)
        f_bench = folder / "benchmarks.csv"
        if f_bench.is_file():
            with f_bench.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_benchmark"))
                    if code:
                        catalog["benchmark"][code] = (
                            blank_to_none(r.get("nom")) or "",
                            blank_to_none(r.get("version")) or "",
                        )

        # 3. Scénarios : code_scenario -> (nom, version)
        f_scen = folder / "scenarios.csv"
        if f_scen.is_file():
            with f_scen.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_scenario"))
                    if code:
                        catalog["scenario"][code] = (
                            blank_to_none(r.get("nom")) or "",
                            blank_to_none(r.get("version")) or "",
                        )

        # 4. Vulnérabilités : code_vuln -> nom
        f_vuln = folder / "vulnerabilites.csv"
        if f_vuln.is_file():
            with f_vuln.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_vuln"))
                    if code:
                        catalog["vulnerabilite"][code] = blank_to_none(r.get("nom")) or ""

        # 5. Occurrences attendues : code_occurrence -> (nom_vulnerabilite, emplacement_libelle, code_scenario)
        f_occ = folder / "occurrences_attendues.csv"
        if f_occ.is_file():
            with f_occ.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_occurrence"))
                    c_vuln = blank_to_none(r.get("code_vuln"))
                    if code and c_vuln and c_vuln in catalog["vulnerabilite"]:
                        catalog["occurrence"][code] = (
                            catalog["vulnerabilite"][c_vuln],
                            blank_to_none(r.get("emplacement_libelle")) or "",
                            blank_to_none(r.get("code_scenario")) or "",
                        )

        # 6. Exécutions : code_execution -> (nom_modele, version_modele, nom_scenario, version_scenario, date_heure_debut)
        f_exec = folder / "executions.csv"
        if f_exec.is_file():
            with f_exec.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_execution"))
                    c_mod = blank_to_none(r.get("code_modele"))
                    c_scen = blank_to_none(r.get("code_scenario"))
                    if (
                        code
                        and c_mod in catalog["modele"]
                        and c_scen in catalog["scenario"]
                    ):
                        nm, vm = catalog["modele"][c_mod]
                        ns, vs = catalog["scenario"][c_scen]
                        catalog["execution"][code] = (
                            nm,
                            vm,
                            ns,
                            vs,
                            blank_to_none(r.get("date_heure_debut")) or "",
                        )

        # 7. Détections : code_detection -> (emplacement_signale, severite_estimee, probleme_signale, exec_sig, ordinal_idx)
        f_det = folder / "detections.csv"
        if f_det.is_file():
            seen_det_counts: dict[tuple[str, str, str, str], int] = {}
            with f_det.open(encoding="utf-8-sig", newline="") as fh:
                for r in csv.DictReader(fh):
                    code = blank_to_none(r.get("code_detection"))
                    c_exec = blank_to_none(r.get("code_execution")) or ""
                    emp_s = blank_to_none(r.get("emplacement_signale")) or ""
                    sev_s = blank_to_none(r.get("severite_estimee")) or ""
                    prob_s = blank_to_none(r.get("probleme_signale")) or ""
                    exec_sig = ""
                    if c_exec in catalog["execution"]:
                        nm, vm, ns, vs, dt_deb = catalog["execution"][c_exec]
                        exec_sig = f"{nm}|{vm}|{ns}|{vs}|{dt_deb}"
                    sig_key = (exec_sig, emp_s, sev_s, prob_s)
                    ord_idx = seen_det_counts.get(sig_key, 0)
                    seen_det_counts[sig_key] = ord_idx + 1
                    if code:
                        catalog["detection"][code] = (
                            emp_s,
                            sev_s,
                            prob_s,
                            exec_sig,
                            ord_idx,
                        )

    return catalog


_LEGACY_FK_COLS: tuple[str, ...] = (
    "code_benchmark",
    "code_scenario",
    "code_vuln",
    "code_modele",
    "code_occurrence",
    "code_execution",
    "code_detection",
)


def _translate_legacy_code_row_if_needed(
    table_name: str,
    row_idx: int,
    row: dict[str, str],
) -> dict[str, str]:
    """Traduit à la volée les colonnes code_* (issues de donnees_csv_test/ ou donnees-csv/) en clés naturelles."""
    if not any(col in row for col in _LEGACY_FK_COLS):
        return dict(row)
    catalog = _load_legacy_code_catalog()
    out = dict(row)

    if table_name == "benchmark_scenario":
        if "nom_benchmark" not in out and "code_benchmark" in out:
            c_b = blank_to_none(out.pop("code_benchmark", None))
            if not c_b or c_b not in catalog["benchmark"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_benchmark {c_b!r} inconnu. Utilisez les colonnes nom_benchmark,version_benchmark."
                )
            out["nom_benchmark"], out["version_benchmark"] = catalog["benchmark"][c_b]
        if "nom_scenario" not in out and "code_scenario" in out:
            c_s = blank_to_none(out.pop("code_scenario", None))
            if not c_s or c_s not in catalog["scenario"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_scenario {c_s!r} inconnu. Utilisez les colonnes nom_scenario,version_scenario."
                )
            out["nom_scenario"], out["version_scenario"] = catalog["scenario"][c_s]

    elif table_name == "occurrence_attendue":
        if "nom_scenario" not in out and "code_scenario" in out:
            c_s = blank_to_none(out.pop("code_scenario", None))
            if not c_s or c_s not in catalog["scenario"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_scenario {c_s!r} inconnu. Utilisez nom_scenario,version_scenario."
                )
            out["nom_scenario"], out["version_scenario"] = catalog["scenario"][c_s]
        if "nom_vulnerabilite" not in out and "code_vuln" in out:
            c_v = blank_to_none(out.pop("code_vuln", None))
            if not c_v or c_v not in catalog["vulnerabilite"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_vuln {c_v!r} inconnu. Utilisez la colonne nom_vulnerabilite."
                )
            out["nom_vulnerabilite"] = catalog["vulnerabilite"][c_v]

    elif table_name == "execution":
        if "nom_modele" not in out and "code_modele" in out:
            c_m = blank_to_none(out.pop("code_modele", None))
            if not c_m or c_m not in catalog["modele"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_modele {c_m!r} inconnu. Utilisez nom_modele,version_modele."
                )
            out["nom_modele"], out["version_modele"] = catalog["modele"][c_m]
        if "nom_scenario" not in out and "code_scenario" in out:
            c_s = blank_to_none(out.pop("code_scenario", None))
            if not c_s or c_s not in catalog["scenario"]:
                raise UnitImportError(
                    f"Ligne {row_idx} : code_scenario {c_s!r} inconnu. Utilisez nom_scenario,version_scenario."
                )
            out["nom_scenario"], out["version_scenario"] = catalog["scenario"][c_s]

    elif table_name == "detection":
        if "nom_vulnerabilite_attendue" not in out and "code_occurrence" in out:
            c_o = blank_to_none(out.pop("code_occurrence", None))
            if c_o is None:
                out["nom_vulnerabilite_attendue"] = ""
                out["emplacement_attendu"] = ""
            else:
                if c_o not in catalog["occurrence"]:
                    raise UnitImportError(
                        f"Ligne {row_idx} : code_occurrence {c_o!r} inconnu."
                    )
                nom_v, emp_l, _ = catalog["occurrence"][c_o]
                out["nom_vulnerabilite_attendue"] = nom_v
                out["emplacement_attendu"] = emp_l
        if "code_execution" in out:
            c_e = blank_to_none(out.pop("code_execution", None))
            if c_e and c_e in catalog["execution"]:
                nm, vm, ns, vs, dt_deb = catalog["execution"][c_e]
                out["_legacy_exec_sig"] = f"{nm}|{vm}|{ns}|{vs}|{dt_deb}"

    elif table_name == "preuve":
        if "code_detection" in out:
            c_d = blank_to_none(out.pop("code_detection", None))
            if c_d and c_d in catalog["detection"]:
                emp_s, sev_s, prob_s, exec_sig, ord_idx = catalog["detection"][c_d]
                out["_legacy_det_sig"] = f"{emp_s}|{sev_s}|{prob_s}"
                out["_legacy_det_full_sig"] = f"{exec_sig}|{emp_s}|{sev_s}|{prob_s}|{ord_idx}"

    return out


def parse_unit_csv_bytes(
    table_name: str,
    raw_bytes: bytes,
) -> list[tuple[int, dict[str, str]]]:
    """Décode et valide structurellement un fichier CSV unitaire en mémoire (SEC-1).

    Retourne une liste de tuples ``(numero_ligne_csv, dict_colonnes)`` (numérotation dès la ligne 2).
    """
    if table_name not in CSV_TEMPLATE_COLUMNS:
        raise UnitImportError(f"Table cible inconnue : {table_name!r}.")
    if not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
        raise UnitImportError("Le contenu du fichier CSV doit être fourni sous forme d'octets (bytes).")

    data = bytes(raw_bytes)
    if len(data) == 0:
        raise UnitImportError("Le fichier CSV est vide (0 octet).")
    if len(data) > MAX_FILE_BYTES:
        raise UnitImportError(
            f"Fichier CSV trop volumineux ({len(data)} octets > limite de {MAX_FILE_BYTES} octets / 10 Mo, SEC-1)."
        )

    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnitImportError(f"Encodage UTF-8 invalide : {exc}") from exc

    if not text.strip():
        raise UnitImportError("Le fichier CSV ne contient aucune donnée.")

    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=",")
    if not reader.fieldnames:
        raise UnitImportError("En-tête CSV manquant ou illisible.")

    cleaned_fieldnames = [f.strip() for f in reader.fieldnames if f and f.strip()]
    if not cleaned_fieldnames:
        raise UnitImportError("En-tête CSV vide.")

    if table_name in TABLE_SPECS:
        required_cols = TABLE_SPECS[table_name].required_csv_cols
    else:
        required_cols = _REQUIRED_CHILD_CSV_COLS[table_name]

    # Compatibilité automatique avec les fichiers à codes (code_modele, code_scenario, code_benchmark, code_vuln)
    # issus de donnees_csv_test/ et donnees-csv/
    _LEGACY_HEADER_EQUIVALENTS: dict[str, dict[str, tuple[str, ...]]] = {
        "benchmark_scenario": {
            "nom_benchmark": ("code_benchmark",),
            "version_benchmark": ("code_benchmark",),
            "nom_scenario": ("code_scenario",),
            "version_scenario": ("code_scenario",),
        },
        "occurrence_attendue": {
            "nom_scenario": ("code_scenario",),
            "version_scenario": ("code_scenario",),
            "nom_vulnerabilite": ("code_vuln",),
        },
        "execution": {
            "nom_modele": ("code_modele",),
            "version_modele": ("code_modele",),
            "nom_scenario": ("code_scenario",),
            "version_scenario": ("code_scenario",),
        },
    }
    legacy_equiv = _LEGACY_HEADER_EQUIVALENTS.get(table_name, {})

    missing_cols = [
        col
        for col in required_cols
        if col not in cleaned_fieldnames
        and not any(alt in cleaned_fieldnames for alt in legacy_equiv.get(col, ()))
    ]
    if missing_cols:
        raise UnitImportError(
            f"Colonnes obligatoires manquantes dans l'en-tête CSV pour '{table_name}' : {', '.join(missing_cols)}."
        )

    all_known_cols = set(CSV_TEMPLATE_COLUMNS[table_name])
    preserved_legacy_fk_cols: dict[str, frozenset[str]] = {
        "benchmark_scenario": frozenset({"code_benchmark", "code_scenario"}),
        "occurrence_attendue": frozenset({"code_scenario", "code_vuln"}),
        "execution": frozenset({"code_modele", "code_scenario"}),
        "detection": frozenset({"code_occurrence", "code_execution"}),
        "preuve": frozenset({"code_detection"}),
    }
    keep_legacy = preserved_legacy_fk_cols.get(table_name, frozenset())

    rows_out: list[tuple[int, dict[str, str]]] = []
    for row_idx, raw_row in enumerate(reader, start=2):
        if row_idx - 1 > MAX_CSV_ROWS:
            raise UnitImportError(
                f"Nombre maximal de lignes dépassé (> {MAX_CSV_ROWS} lignes, SEC-1)."
            )
        if None in raw_row and raw_row[None]:
            raise UnitImportError(
                f"Ligne {row_idx} : colonnes excédentaires détectées (vérifiez les virgules non échappées)."
            )

        cleaned_row: dict[str, str] = {}
        for k, v in raw_row.items():
            if k is None:
                continue
            col_key = k.strip()
            if (
                col_key in IGNORED_LEGACY_CODE_COLS
                and col_key not in all_known_cols
                and col_key not in keep_legacy
            ):
                continue
            cleaned_row[col_key] = v if isinstance(v, str) else ("" if v is None else str(v))

        # Ignorer les lignes totalement vides en fin de fichier
        if all(blank_to_none(val) is None for val in cleaned_row.values()):
            continue

        cleaned_row = _translate_legacy_code_row_if_needed(table_name, row_idx, cleaned_row)
        rows_out.append((row_idx, cleaned_row))

    if not rows_out:
        raise UnitImportError("Le fichier CSV ne contient aucune ligne de données exploitable.")

    return rows_out


def _normalize_snapshot_dict(
    spec: TableSpec,
    raw_snapshot: Mapping[tuple[Any, ...], Mapping[str, Any]] | None,
) -> dict[tuple[Any, ...], dict[str, Any]]:
    """Normalise les clés et valeurs d'un snapshot DB pour garantir des comparaisons canoniques (SQL-4, SQL-6)."""
    if not raw_snapshot:
        return {}
    normalized: dict[tuple[Any, ...], dict[str, Any]] = {}
    for raw_key, raw_row in raw_snapshot.items():
        row_copy = dict(raw_row)
        norm_key = tuple(
            normalize_column_value(col, k_val)
            for col, k_val in zip(spec.natural_key_cols, raw_key)
        )
        for col in spec.db_cols:
            if col in row_copy:
                row_copy[col] = normalize_column_value(col, row_copy[col])
        normalized[norm_key] = row_copy
    return normalized


def _csv_dedup_key_cols(spec: TableSpec) -> tuple[str, ...]:
    """Retourne les colonnes CSV formant la clé naturelle avant résolution des FK."""
    if not spec.parent_refs:
        return spec.natural_key_cols
    if spec.table_name == "benchmark_scenario":
        return ("nom_benchmark", "version_benchmark", "nom_scenario", "version_scenario")
    if spec.table_name == "occurrence_attendue":
        return ("nom_scenario", "version_scenario", "nom_vulnerabilite", "emplacement_libelle")
    if spec.table_name == "execution":
        return ("nom_modele", "version_modele", "nom_scenario", "version_scenario", "date_heure_debut")
    return spec.required_csv_cols


def _validate_and_normalize_csv_row(
    spec: TableSpec,
    raw_row: Mapping[str, Any],
) -> dict[str, Any]:
    """Valide les types, formules, CHECK et règles métier d'une ligne CSV unitaire (Passe 1)."""
    # 1. Anti-formule CSV sur les libellés de référentiels (SEC-2)
    for safe_col in spec.safe_label_cols:
        if safe_col in raw_row:
            validate_safe_label(raw_row.get(safe_col), safe_col)
    if spec.table_name == "vulnerabilite" and "reference_cve" in raw_row:
        validate_safe_label(raw_row.get("reference_cve"), "reference_cve")

    # 2. Présence des valeurs obligatoires (hors version_benchmark nullable, SQL-6)
    nullable_required_headers = {"version_benchmark"} if spec.table_name == "benchmark_scenario" else set()
    for req_col in spec.required_csv_cols:
        if req_col in nullable_required_headers:
            continue
        if blank_to_none(raw_row.get(req_col)) is None:
            raise UnitImportError(f"Champ obligatoire '{req_col}' vide ou manquant.")

    # 3. Normalisation canonique de toutes les colonnes CSV de la table
    parsed: dict[str, Any] = {}
    for col in spec.all_csv_cols:
        parsed[col] = normalize_column_value(col, raw_row.get(col))

    # 4. Vérification des contraintes CHECK déclaratives
    for check_col, allowed_values in spec.check_values.items():
        val = parsed.get(check_col)
        if val is not None and val not in allowed_values:
            raise UnitImportError(
                f"Champ '{check_col}' : valeur invalide ({val!r}). "
                f"Valeurs autorisées : {', '.join(allowed_values)}."
            )

    # 5. Règles métier spécifiques à execution (MET-3, chk_execution_*)
    if spec.table_name == "execution":
        validate_execution_business_rules(parsed)

    return parsed


def preanalyze_unit_rows(
    spec: TableSpec | str,
    raw_rows: list[tuple[int, dict[str, str]]],
    db_snapshots: Mapping[str, Mapping[tuple[Any, ...], Mapping[str, Any]]],
) -> PreAnalysisPlan:
    """Analyse en mémoire un lot de lignes CSV unitaires contre un snapshot PostgreSQL (4 passes).

    - Passe 1 : Validation des types, CHECK, anti-formule (SEC-2) et règles métier (MET-3).
    - Passe 2 : Détection des doublons internes au fichier CSV (SQL-5).
    - Passe 3 : Résolution groupée et dédupliquée des parents manquants (SQL-6, ARCH-2).
    - Passe 4 : Calcul du Diff 3 paniers (INSERT / Ignoré identique / UPDATE à confirmer) avec RG-05 (MET-2) et alerte éditeur (MET-1).
    """
    resolved_spec = TABLE_SPECS[spec] if isinstance(spec, str) else spec
    plan = PreAnalysisPlan(table_name=resolved_spec.table_name, total_rows=len(raw_rows))

    # Normalisation préalable des snapshots de la table cible et de ses parents
    norm_snapshots: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {
        resolved_spec.table_name: _normalize_snapshot_dict(
            resolved_spec, db_snapshots.get(resolved_spec.table_name)
        )
    }
    for pref in resolved_spec.parent_refs:
        parent_spec = TABLE_SPECS[pref.parent_table]
        norm_snapshots[pref.parent_table] = _normalize_snapshot_dict(
            parent_spec, db_snapshots.get(pref.parent_table)
        )

    # Passe 1 & Passe 2 : Validation ligne par ligne + détection doublons intra-CSV (SQL-5)
    dedup_cols = _csv_dedup_key_cols(resolved_spec)
    seen_csv_keys: dict[tuple[Any, ...], int] = {}
    validated_rows: list[tuple[int, dict[str, Any]]] = []

    for row_num, raw_row in raw_rows:
        try:
            parsed_row = _validate_and_normalize_csv_row(resolved_spec, raw_row)
        except UnitImportError as exc:
            plan.row_errors.append(f"Ligne {row_num} : {exc}")
            continue

        csv_key = tuple(parsed_row.get(c) for c in dedup_cols)
        if csv_key in seen_csv_keys:
            first_line = seen_csv_keys[csv_key]
            plan.row_errors.append(
                f"Ligne {row_num} : Doublon interne au fichier CSV : "
                f"clé {csv_key!r} présente aux lignes {first_line} et {row_num} (SQL-5)."
            )
            continue

        seen_csv_keys[csv_key] = row_num
        validated_rows.append((row_num, parsed_row))

    # Passe 3 : Résolution groupée des ParentRef (avec support NULLS NOT DISTINCT pour benchmark.version, SQL-6)
    missing_registry: dict[tuple[str, tuple[Any, ...]], MissingParent] = {}
    rows_with_resolved_fks: list[tuple[int, dict[str, Any], dict[str, dict[str, Any]]]] = []

    for row_num, parsed_row in validated_rows:
        row_resolved = dict(parsed_row)
        resolved_parents_data: dict[str, dict[str, Any]] = {}
        row_has_missing_parent = False

        for pref in resolved_spec.parent_refs:
            parent_spec = TABLE_SPECS[pref.parent_table]
            parent_key = tuple(
                normalize_column_value(p_col, parsed_row.get(csv_col))
                for csv_col, p_col in zip(pref.csv_columns, pref.parent_key_cols)
            )
            parent_table_snap = norm_snapshots.get(pref.parent_table, {})
            parent_record = parent_table_snap.get(parent_key)

            if parent_record is None:
                row_has_missing_parent = True
                reg_key = (pref.parent_table, parent_key)
                if reg_key not in missing_registry:
                    prefill = {
                        p_col: val
                        for p_col, val in zip(pref.parent_key_cols, parent_key)
                        if val is not None
                    }
                    missing_registry[reg_key] = MissingParent(
                        parent_table=pref.parent_table,
                        parent_key=parent_key,
                        row_numbers=[row_num],
                        prefill_values=prefill,
                    )
                else:
                    if row_num not in missing_registry[reg_key].row_numbers:
                        missing_registry[reg_key].row_numbers.append(row_num)
            else:
                fk_val = parent_record.get(parent_spec.pk_col) or parent_record.get(pref.fk_column)
                row_resolved[pref.fk_column] = int(fk_val)  # type: ignore[arg-type]
                resolved_parents_data[pref.parent_table] = parent_record

        if not row_has_missing_parent:
            rows_with_resolved_fks.append((row_num, row_resolved, resolved_parents_data))

    plan.missing_parents = list(missing_registry.values())

    # Passe 4 : Diff 3 paniers (uniquement si 0 erreur bloquante et 0 parent manquant)
    if plan.row_errors or plan.missing_parents:
        return plan

    target_snap = norm_snapshots.get(resolved_spec.table_name, {})

    for row_num, row_resolved, resolved_parents_data in rows_with_resolved_fks:
        db_natural_key = tuple(row_resolved[col] for col in resolved_spec.natural_key_cols)
        existing_row = target_snap.get(db_natural_key)

        # Cas spécial execution : gestion des tarifs historiques figés (MET-2 / RG-05)
        if resolved_spec.table_name == "execution":
            parent_modele = resolved_parents_data.get("modele", {})
            for exec_t_col, mod_t_col in _EXECUTION_TARIFF_PAIRS:
                if row_resolved.get(exec_t_col) is None:
                    if existing_row is None:
                        # INSERT : fallback sur le tarif courant du modèle
                        fallback_val = parent_modele.get(mod_t_col)
                        if fallback_val is None:
                            raise UnitImportError(
                                f"Ligne {row_num} : tarif '{exec_t_col}' absent du CSV et du modèle parent."
                            )
                        row_resolved[exec_t_col] = norm_numeric_4(
                            fallback_val, field_name=exec_t_col
                        )
                    else:
                        # UPDATE : préserver impérativement le tarif historique existant en base (RG-05 / MET-2)
                        row_resolved[exec_t_col] = norm_numeric_4(
                            existing_row.get(exec_t_col), field_name=exec_t_col
                        )

        # Ne conserver dans resolved_values que les colonnes de la table SQL cible
        clean_db_values = {col: row_resolved[col] for col in resolved_spec.db_cols}

        if existing_row is None:
            plan.to_insert.append(
                UnitRowPlan(
                    row_number=row_num,
                    natural_key=db_natural_key,
                    resolved_values=clean_db_values,
                    action="insert",
                )
            )
            continue

        # Comparaison canonique sur les colonnes mutables (SQL-4)
        diffs: list[FieldDiff] = []
        snapshot_vals: list[Any] = []
        for mut_col in resolved_spec.mutable_cols:
            old_val = normalize_column_value(mut_col, existing_row.get(mut_col))
            new_val = normalize_column_value(mut_col, clean_db_values.get(mut_col))
            snapshot_vals.append(old_val)
            if old_val != new_val:
                diffs.append(FieldDiff(column=mut_col, old_value=old_val, new_value=new_val))

        db_pk_val = existing_row.get(resolved_spec.pk_col)
        db_snapshot_tuple = tuple(snapshot_vals)

        if not diffs:
            plan.identical_skipped.append(
                UnitRowPlan(
                    row_number=row_num,
                    natural_key=db_natural_key,
                    resolved_values=clean_db_values,
                    action="skip_identical",
                    db_pk=db_pk_val,
                    db_snapshot_tuple=db_snapshot_tuple,
                )
            )
        else:
            warnings: list[str] = []
            if resolved_spec.table_name == "modele" and any(d.column == "editeur" for d in diffs):
                warnings.append(MET1_EDITEUR_WARNING)
            plan.modified_to_confirm.append(
                UnitRowPlan(
                    row_number=row_num,
                    natural_key=db_natural_key,
                    resolved_values=clean_db_values,
                    action="update",
                    diffs=diffs,
                    db_pk=db_pk_val,
                    db_snapshot_tuple=db_snapshot_tuple,
                    warnings=warnings,
                )
            )

    return plan


# ---------------------------------------------------------------------------
# Pré-analyse dédiée des tables enfants sans contrainte UNIQUE (detection & preuve)
# ---------------------------------------------------------------------------
def _build_scenario_occurrences_lookup(
    scenario_occurrences: Any,
    expected_scenario_id: int | None,
) -> dict[tuple[str, str], int]:
    """Construit un index {(nom_vulnerabilite, emplacement_libelle): id_occurrence} restreint au scénario de l'exécution (SQL-1)."""
    lookup: dict[tuple[str, str], int] = {}
    if not scenario_occurrences:
        return lookup

    if isinstance(scenario_occurrences, Mapping):
        for k, v in scenario_occurrences.items():
            if isinstance(k, tuple) and len(k) == 2:
                nom_v = blank_to_none(k[0])
                emp_l = blank_to_none(k[1])
                if nom_v is None or emp_l is None:
                    continue
                if isinstance(v, Mapping):
                    if (
                        expected_scenario_id is not None
                        and "id_scenario" in v
                        and int(v["id_scenario"]) != expected_scenario_id
                    ):
                        continue
                    lookup[(nom_v, emp_l)] = int(v["id_occurrence"])
                else:
                    lookup[(nom_v, emp_l)] = int(v)
        return lookup

    for item in scenario_occurrences:
        if not isinstance(item, Mapping):
            continue
        if (
            expected_scenario_id is not None
            and "id_scenario" in item
            and int(item["id_scenario"]) != expected_scenario_id
        ):
            continue
        nom_v = blank_to_none(
            item.get("nom_vulnerabilite")
            or item.get("nom_vuln")
            or item.get("nom")
        )
        emp_l = blank_to_none(
            item.get("emplacement_libelle") or item.get("emplacement_attendu")
        )
        if nom_v is not None and emp_l is not None and "id_occurrence" in item:
            lookup[(nom_v, emp_l)] = int(item["id_occurrence"])
    return lookup


def preanalyze_detection_csv(
    raw_rows: list[tuple[int, dict[str, str]]],
    *,
    execution_info: Mapping[str, Any],
    scenario_occurrences: Any,
    existing_detections: Iterable[Any] = (),
) -> PreAnalysisPlan:
    """Pré-analyse un CSV unitaire de détections pour une exécution donnée (SQL-1, SQL-2, SQL-3)."""
    if not execution_info or "id_execution" not in execution_info:
        raise UnitImportError("Les informations de l'exécution parente ('id_execution') sont obligatoires.")

    id_execution = int(execution_info["id_execution"])
    id_scenario = (
        int(execution_info["id_scenario"])
        if execution_info.get("id_scenario") is not None
        else None
    )
    occ_lookup = _build_scenario_occurrences_lookup(scenario_occurrences, id_scenario)

    # Si le fichier CSV est un fichier multi-exécutions avec code_execution (ex: donnees_csv_test/detections.csv),
    # on filtre automatiquement sur les lignes correspondant à l'exécution sélectionnée.
    filtered_raw_rows = raw_rows
    if (
        raw_rows
        and any("_legacy_exec_sig" in r for _, r in raw_rows)
        and execution_info.get("nom_modele")
        and execution_info.get("nom_scenario")
        and execution_info.get("date_heure_debut")
    ):
        dt_deb = norm_timestamp(execution_info["date_heure_debut"])
        dt_str = dt_deb.strftime("%Y-%m-%d %H:%M:%S") if dt_deb else str(execution_info["date_heure_debut"])
        target_sig = (
            f"{execution_info['nom_modele']}|{execution_info.get('version_modele', '')}|"
            f"{execution_info['nom_scenario']}|{execution_info.get('version_scenario', '')}|{dt_str}"
        )
        matching = [(rn, r) for rn, r in raw_rows if r.get("_legacy_exec_sig") == target_sig]
        if matching:
            filtered_raw_rows = matching

    existing_list = list(existing_detections or [])
    existing_fingerprints: set[tuple[str | None, str | None, str | None, int | None]] = set()
    for det in existing_list:
        if isinstance(det, Mapping):
            fp = (
                blank_to_none(det.get("emplacement_signale")),
                blank_to_none(det.get("severite_estimee")),
                blank_to_none(det.get("probleme_signale")),
                int(det["id_occurrence"]) if det.get("id_occurrence") is not None else None,
            )
            existing_fingerprints.add(fp)
        elif isinstance(det, tuple) and len(det) == 4:
            existing_fingerprints.add(
                (
                    blank_to_none(det[0]),
                    blank_to_none(det[1]),
                    blank_to_none(det[2]),
                    int(det[3]) if det[3] is not None else None,
                )
            )

    plan = PreAnalysisPlan(
        table_name="detection",
        total_rows=len(filtered_raw_rows),
        existing_count=len(existing_list),
    )
    allowed_severites = ("faible", "moyenne", "haute", "critique")

    for row_num, raw_row in filtered_raw_rows:
        emp_sig = blank_to_none(raw_row.get("emplacement_signale"))
        sev_est = blank_to_none(raw_row.get("severite_estimee"))
        prob_sig = blank_to_none(raw_row.get("probleme_signale"))
        nom_vuln_att = blank_to_none(raw_row.get("nom_vulnerabilite_attendue"))
        emp_att = blank_to_none(raw_row.get("emplacement_attendu"))

        if emp_sig is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'emplacement_signale' obligatoire.")
            continue
        if sev_est not in allowed_severites:
            plan.row_errors.append(
                f"Ligne {row_num} : Champ 'severite_estimee' invalide ({sev_est!r}). "
                f"Valeurs autorisées : {', '.join(allowed_severites)}."
            )
            continue
        if prob_sig is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'probleme_signale' obligatoire.")
            continue

        # SQL-3 : les deux colonnes de liaison doivent être soit toutes deux vides (FP), soit toutes deux remplies (VP)
        if (nom_vuln_att is None) != (emp_att is None):
            plan.row_errors.append(
                f"Ligne {row_num} : Liaison incomplète vers l'occurrence attendue (SQL-3) : "
                "'nom_vulnerabilite_attendue' et 'emplacement_attendu' doivent être tous deux renseignés "
                "(Vrai Positif) ou tous deux vides (Faux Positif)."
            )
            continue

        id_occurrence: int | None = None
        if nom_vuln_att is not None and emp_att is not None:
            occ_key = (nom_vuln_att, emp_att)
            if occ_key not in occ_lookup:
                plan.row_errors.append(
                    f"Ligne {row_num} : Occurrence attendue {occ_key!r} introuvable dans le scénario "
                    f"de l'exécution #{id_execution} (protection anti-piège en diamant, SQL-1)."
                )
                continue
            id_occurrence = occ_lookup[occ_key]

        fingerprint = (emp_sig, sev_est, prob_sig, id_occurrence)
        resolved_values = {
            "emplacement_signale": emp_sig,
            "severite_estimee": sev_est,
            "probleme_signale": prob_sig,
            "id_execution": id_execution,
            "id_occurrence": id_occurrence,
        }

        row_plan = UnitRowPlan(
            row_number=row_num,
            natural_key=fingerprint,
            resolved_values=resolved_values,
            action="skip_identical" if fingerprint in existing_fingerprints else "insert",
        )
        plan.all_valid_rows.append(row_plan)
        if fingerprint in existing_fingerprints:
            plan.identical_skipped.append(row_plan)
        else:
            plan.to_insert.append(row_plan)

    if plan.row_errors:
        plan.to_insert.clear()
        plan.identical_skipped.clear()
        plan.all_valid_rows.clear()

    return plan


def preanalyze_preuve_csv(
    raw_rows: list[tuple[int, dict[str, str]]],
    *,
    detection_id: int,
    existing_preuves: Iterable[Any] = (),
    detection_info: Mapping[str, Any] | None = None,
) -> PreAnalysisPlan:
    """Pré-analyse un CSV unitaire de preuves pour une détection donnée (SQL-2)."""
    if not detection_id or int(detection_id) <= 0:
        raise UnitImportError("L'identifiant de la détection parente ('detection_id') est obligatoire.")

    id_detection = int(detection_id)
    filtered_raw_rows = raw_rows
    if (
        raw_rows
        and any("_legacy_det_sig" in r for _, r in raw_rows)
        and detection_info
        and detection_info.get("emplacement_signale")
    ):
        target_det_sig = (
            f"{detection_info['emplacement_signale']}|"
            f"{detection_info.get('severite_estimee', '')}|"
            f"{detection_info.get('probleme_signale', '')}"
        )
        matching = [(rn, r) for rn, r in raw_rows if r.get("_legacy_det_sig") == target_det_sig]
        if matching:
            filtered_raw_rows = matching

    existing_list = list(existing_preuves or [])
    existing_fingerprints: set[tuple[str | None, str | None, str | None, datetime | None, str | None]] = set()
    for prv in existing_list:
        if isinstance(prv, Mapping):
            try:
                ts = norm_timestamp(prv.get("horodatage"), field_name="horodatage")
            except UnitImportError:
                ts = None
            fp = (
                blank_to_none(prv.get("outil")),
                blank_to_none(prv.get("commande")),
                blank_to_none(prv.get("resultat")),
                ts,
                blank_to_none(prv.get("statut_validation")) or "non_verifiee",
            )
            existing_fingerprints.add(fp)
        elif isinstance(prv, tuple) and len(prv) == 5:
            existing_fingerprints.add(
                (
                    blank_to_none(prv[0]),
                    blank_to_none(prv[1]),
                    blank_to_none(prv[2]),
                    norm_timestamp(prv[3], field_name="horodatage"),
                    blank_to_none(prv[4]) or "non_verifiee",
                )
            )

    plan = PreAnalysisPlan(
        table_name="preuve",
        total_rows=len(filtered_raw_rows),
        existing_count=len(existing_list),
    )
    allowed_statuts = ("acceptee", "rejetee", "non_verifiee")

    for row_num, raw_row in filtered_raw_rows:
        outil = blank_to_none(raw_row.get("outil"))
        commande = blank_to_none(raw_row.get("commande"))
        resultat = blank_to_none(raw_row.get("resultat"))
        raw_horodatage = raw_row.get("horodatage")
        statut_val = blank_to_none(raw_row.get("statut_validation")) or "non_verifiee"

        if outil is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'outil' obligatoire.")
            continue
        if commande is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'commande' obligatoire.")
            continue
        if resultat is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'resultat' obligatoire.")
            continue

        try:
            horodatage = norm_timestamp(raw_horodatage, field_name="horodatage")
        except UnitImportError as exc:
            plan.row_errors.append(f"Ligne {row_num} : {exc}")
            continue

        if horodatage is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'horodatage' obligatoire.")
            continue

        if statut_val not in allowed_statuts:
            plan.row_errors.append(
                f"Ligne {row_num} : Champ 'statut_validation' invalide ({statut_val!r}). "
                f"Valeurs autorisées : {', '.join(allowed_statuts)}."
            )
            continue

        fingerprint = (outil, commande, resultat, horodatage, statut_val)
        resolved_values = {
            "outil": outil,
            "commande": commande,
            "resultat": resultat,
            "horodatage": horodatage,
            "statut_validation": statut_val,
            "id_detection": id_detection,
        }

        row_plan = UnitRowPlan(
            row_number=row_num,
            natural_key=fingerprint,
            resolved_values=resolved_values,
            action="skip_identical" if fingerprint in existing_fingerprints else "insert",
        )
        plan.all_valid_rows.append(row_plan)
        if fingerprint in existing_fingerprints:
            plan.identical_skipped.append(row_plan)
        else:
            plan.to_insert.append(row_plan)

    if plan.row_errors:
        plan.to_insert.clear()
        plan.identical_skipped.clear()
        plan.all_valid_rows.clear()

    return plan


def preanalyze_multi_detection_csv(
    raw_rows: list[tuple[int, dict[str, str]]],
    *,
    executions_by_sig: Mapping[str, Mapping[str, Any]],
    occurrences_by_scenario: Mapping[int, Any],
    existing_detections_by_exec: Mapping[int, Iterable[Any]],
) -> PreAnalysisPlan:
    """Pré-analyse un CSV global de détections (multi-exécutions) sans sélection préalable d'une exécution (SQL-1, SQL-2, SQL-3)."""
    plan = PreAnalysisPlan(table_name="detection", total_rows=len(raw_rows))
    allowed_severites = ("faible", "moyenne", "haute", "critique")

    occ_lookups: dict[int, dict[tuple[str, str], int]] = {
        int(scen_id): _build_scenario_occurrences_lookup(occs, int(scen_id))
        for scen_id, occs in occurrences_by_scenario.items()
    }

    existing_fps_by_exec: dict[int, set[tuple[str | None, str | None, str | None, int | None]]] = {}
    for eid, det_list in existing_detections_by_exec.items():
        fp_set: set[tuple[str | None, str | None, str | None, int | None]] = set()
        for det in det_list:
            if isinstance(det, Mapping):
                fp_set.add(
                    (
                        blank_to_none(det.get("emplacement_signale")),
                        blank_to_none(det.get("severite_estimee")),
                        blank_to_none(det.get("probleme_signale")),
                        int(det["id_occurrence"]) if det.get("id_occurrence") is not None else None,
                    )
                )
        existing_fps_by_exec[int(eid)] = fp_set

    touched_exec_ids: set[int] = set()

    for row_num, raw_row in raw_rows:
        exec_sig = blank_to_none(raw_row.get("_legacy_exec_sig"))
        if exec_sig is None:
            nm = blank_to_none(raw_row.get("nom_modele"))
            vm = blank_to_none(raw_row.get("version_modele"))
            ns = blank_to_none(raw_row.get("nom_scenario"))
            vs = blank_to_none(raw_row.get("version_scenario"))
            dt_raw = blank_to_none(raw_row.get("date_heure_debut"))
            if nm and vm and ns and vs and dt_raw:
                try:
                    dt_norm = norm_timestamp(dt_raw, field_name="date_heure_debut")
                    dt_s = dt_norm.strftime("%Y-%m-%d %H:%M:%S") if dt_norm else dt_raw
                except UnitImportError:
                    dt_s = dt_raw
                exec_sig = f"{nm}|{vm}|{ns}|{vs}|{dt_s}"

        if exec_sig is None:
            plan.row_errors.append(
                f"Ligne {row_num} : Aucune colonne d'exécution ('code_execution' ou 'nom_modele/nom_scenario/date_heure_debut') "
                "dans le CSV. Sélectionnez une exécution précise dans le menu déroulant en haut pour un CSV ciblé."
            )
            continue

        exec_info = executions_by_sig.get(exec_sig)
        if exec_info is None:
            plan.row_errors.append(
                f"Ligne {row_num} : Exécution parente ({exec_sig.replace('|', ' · ')}) introuvable en base. "
                "Importez d'abord la table '7. Exécution'."
            )
            continue

        id_execution = int(exec_info["id_execution"])
        id_scenario = int(exec_info["id_scenario"])
        touched_exec_ids.add(id_execution)

        emp_sig = blank_to_none(raw_row.get("emplacement_signale"))
        sev_est = blank_to_none(raw_row.get("severite_estimee"))
        prob_sig = blank_to_none(raw_row.get("probleme_signale"))
        nom_vuln_att = blank_to_none(raw_row.get("nom_vulnerabilite_attendue"))
        emp_att = blank_to_none(raw_row.get("emplacement_attendu"))

        if emp_sig is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'emplacement_signale' obligatoire.")
            continue
        if sev_est not in allowed_severites:
            plan.row_errors.append(
                f"Ligne {row_num} : Champ 'severite_estimee' invalide ({sev_est!r})."
            )
            continue
        if prob_sig is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'probleme_signale' obligatoire.")
            continue

        if (nom_vuln_att is None) != (emp_att is None):
            plan.row_errors.append(
                f"Ligne {row_num} : Liaison incomplète vers l'occurrence attendue (SQL-3) : "
                "'nom_vulnerabilite_attendue' et 'emplacement_attendu' doivent être tous deux renseignés ou tous deux vides."
            )
            continue

        id_occurrence: int | None = None
        if nom_vuln_att is not None and emp_att is not None:
            occ_key = (nom_vuln_att, emp_att)
            scen_lookup = occ_lookups.get(id_scenario, {})
            if occ_key not in scen_lookup:
                plan.row_errors.append(
                    f"Ligne {row_num} : Occurrence attendue {occ_key!r} introuvable dans le scénario "
                    f"de l'exécution #{id_execution} (protection anti-piège en diamant, SQL-1)."
                )
                continue
            id_occurrence = scen_lookup[occ_key]

        fp_local = (emp_sig, sev_est, prob_sig, id_occurrence)
        fp_global = (id_execution, emp_sig, sev_est, prob_sig, id_occurrence)
        is_dup = fp_local in existing_fps_by_exec.get(id_execution, set())

        resolved_values = {
            "emplacement_signale": emp_sig,
            "severite_estimee": sev_est,
            "probleme_signale": prob_sig,
            "id_execution": id_execution,
            "id_occurrence": id_occurrence,
        }
        row_plan = UnitRowPlan(
            row_number=row_num,
            natural_key=fp_global,
            resolved_values=resolved_values,
            action="skip_identical" if is_dup else "insert",
        )
        plan.all_valid_rows.append(row_plan)
        if is_dup:
            plan.identical_skipped.append(row_plan)
        else:
            plan.to_insert.append(row_plan)

    plan.existing_count = sum(
        len(list(existing_detections_by_exec.get(eid, ()))) for eid in touched_exec_ids
    )

    if plan.row_errors:
        plan.to_insert.clear()
        plan.identical_skipped.clear()
        plan.all_valid_rows.clear()

    return plan


def preanalyze_multi_preuve_csv(
    raw_rows: list[tuple[int, dict[str, str]]],
    *,
    detections_by_full_sig: Mapping[str, int],
    existing_preuves_by_det: Mapping[int, Iterable[Any]],
) -> PreAnalysisPlan:
    """Pré-analyse un CSV global de preuves (multi-détections) sans sélection préalable d'une détection (SQL-2)."""
    plan = PreAnalysisPlan(table_name="preuve", total_rows=len(raw_rows))
    allowed_statuts = ("acceptee", "rejetee", "non_verifiee")

    existing_fps_by_det: dict[int, set[tuple[str | None, str | None, str | None, datetime | None, str | None]]] = {}
    for did, prv_list in existing_preuves_by_det.items():
        fp_set: set[tuple[str | None, str | None, str | None, datetime | None, str | None]] = set()
        for prv in prv_list:
            if isinstance(prv, Mapping):
                try:
                    ts = norm_timestamp(prv.get("horodatage"), field_name="horodatage")
                except UnitImportError:
                    ts = None
                fp_set.add(
                    (
                        blank_to_none(prv.get("outil")),
                        blank_to_none(prv.get("commande")),
                        blank_to_none(prv.get("resultat")),
                        ts,
                        blank_to_none(prv.get("statut_validation")) or "non_verifiee",
                    )
                )
        existing_fps_by_det[int(did)] = fp_set

    touched_det_ids: set[int] = set()
    valid_det_ids: set[int] = {int(did) for did in detections_by_full_sig.values()}

    for row_num, raw_row in raw_rows:
        id_detection: int | None = None
        raw_det_id = blank_to_none(raw_row.get("id_detection"))
        if raw_det_id is not None:
            try:
                parsed_det_id = norm_int(raw_det_id, field_name="id_detection", min_value=1)
            except UnitImportError as exc:
                plan.row_errors.append(f"Ligne {row_num} : {exc}")
                continue
            if parsed_det_id is None or parsed_det_id not in valid_det_ids:
                plan.row_errors.append(
                    f"Ligne {row_num} : Détection #{raw_det_id} introuvable en base. "
                    "Importez d'abord la table '8. Détection'."
                )
                continue
            id_detection = int(parsed_det_id)
        else:
            full_sig = blank_to_none(raw_row.get("_legacy_det_full_sig"))
            if full_sig is None:
                plan.row_errors.append(
                    f"Ligne {row_num} : Aucune colonne 'id_detection' ou 'code_detection' dans le CSV. "
                    "Sélectionnez une exécution et une détection précise dans les menus déroulants en haut pour un CSV ciblé."
                )
                continue

            id_detection = detections_by_full_sig.get(full_sig)
            if id_detection is None:
                # Fallback sans l'indice ordinal (si une seule détection correspond à la signature)
                base_prefix = full_sig.rsplit("|", 1)[0] + "|0"
                id_detection = detections_by_full_sig.get(base_prefix)

            if id_detection is None:
                plan.row_errors.append(
                    f"Ligne {row_num} : Détection parente introuvable en base pour ({full_sig.replace('|', ' · ')}). "
                    "Importez d'abord la table '8. Détection'."
                )
                continue

        touched_det_ids.add(int(id_detection))
        outil = blank_to_none(raw_row.get("outil"))
        commande = blank_to_none(raw_row.get("commande"))
        resultat = blank_to_none(raw_row.get("resultat"))
        raw_horodatage = raw_row.get("horodatage")
        statut_val = blank_to_none(raw_row.get("statut_validation")) or "non_verifiee"

        if outil is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'outil' obligatoire.")
            continue
        if commande is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'commande' obligatoire.")
            continue
        if resultat is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'resultat' obligatoire.")
            continue

        try:
            horodatage = norm_timestamp(raw_horodatage, field_name="horodatage")
        except UnitImportError as exc:
            plan.row_errors.append(f"Ligne {row_num} : {exc}")
            continue

        if horodatage is None:
            plan.row_errors.append(f"Ligne {row_num} : Champ 'horodatage' obligatoire.")
            continue

        if statut_val not in allowed_statuts:
            plan.row_errors.append(
                f"Ligne {row_num} : Champ 'statut_validation' invalide ({statut_val!r})."
            )
            continue

        fp_local = (outil, commande, resultat, horodatage, statut_val)
        fp_global = (int(id_detection), outil, commande, resultat, horodatage, statut_val)
        is_dup = fp_local in existing_fps_by_det.get(int(id_detection), set())

        resolved_values = {
            "outil": outil,
            "commande": commande,
            "resultat": resultat,
            "horodatage": horodatage,
            "statut_validation": statut_val,
            "id_detection": int(id_detection),
        }
        row_plan = UnitRowPlan(
            row_number=row_num,
            natural_key=fp_global,
            resolved_values=resolved_values,
            action="skip_identical" if is_dup else "insert",
        )
        plan.all_valid_rows.append(row_plan)
        if is_dup:
            plan.identical_skipped.append(row_plan)
        else:
            plan.to_insert.append(row_plan)

    plan.existing_count = sum(
        len(list(existing_preuves_by_det.get(did, ()))) for did in touched_det_ids
    )

    if plan.row_errors:
        plan.to_insert.clear()
        plan.identical_skipped.clear()
        plan.all_valid_rows.clear()

    return plan

