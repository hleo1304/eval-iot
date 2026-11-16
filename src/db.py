"""Gestion de la connexion PostgreSQL (Streamlit Cloud/Neon & Docker local)."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import os
from pathlib import Path
import time
import tomllib
from typing import Any, Iterator
from urllib.parse import urlparse

import pandas as pd
import psycopg
import streamlit as st

LOCAL_FALLBACK_URL = "postgresql://postgres:postgres@localhost:5432/iot_db"
_PROJECT_SECRETS_PATH = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"


def get_database_url() -> str:
    """Retourne l'URL de connexion PostgreSQL selon l'environnement actif.

    Ordre de priorité :
    1. ``st.secrets["DATABASE_URL"]`` (Streamlit Community Cloud + Neon SSL)
    2. Variable d'environnement ``DATABASE_URL``
    3. ``.streamlit/secrets.toml`` local (utile hors ``streamlit run``)
    4. Fallback local Docker (``postgresql://postgres:postgres@localhost:5432/iot_db``)
    """
    try:
        secret_url = st.secrets["DATABASE_URL"]
        if secret_url:
            return str(secret_url)
    except Exception:
        pass

    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    if _PROJECT_SECRETS_PATH.is_file():
        try:
            data = tomllib.loads(_PROJECT_SECRETS_PATH.read_text(encoding="utf-8"))
            file_url = data.get("DATABASE_URL")
            if file_url:
                return str(file_url)
        except Exception:
            pass

    return LOCAL_FALLBACK_URL


def get_db_environment_info() -> dict[str, str]:
    """Retourne les métadonnées non sensibles de la cible PostgreSQL active."""
    parsed = urlparse(get_database_url())
    host = parsed.hostname or "localhost"
    is_neon = "neon.tech" in host or "sslmode=require" in (parsed.query or "")
    return {
        "mode": "Neon Cloud (SSL)" if is_neon else "PostgreSQL Local",
        "host": host,
        "dbname": (parsed.path or "/iot_db").lstrip("/") or "iot_db",
    }


def get_connection() -> psycopg.Connection:
    """Ouvre et retourne une connexion psycopg vers la base PostgreSQL cible.

    Effectue un essai de reconnexion unique en cas de réveil à froid (Neon Serverless).
    """
    url = get_database_url()
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            return psycopg.connect(url, connect_timeout=15)
        except psycopg.OperationalError as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(0.5)
    assert last_err is not None
    raise last_err


@contextmanager
def db_transaction() -> Iterator[psycopg.Connection]:
    """Ouvre une connexion et exécute un bloc dans une transaction atomique."""
    with get_connection() as conn:
        with conn.transaction():
            yield conn


def _normalize_cell(val: Any) -> Any:
    """Convertit les Decimal SQL en float Python pour Pandas et Plotly."""
    if isinstance(val, Decimal):
        return float(val)
    return val


def query_df(sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> pd.DataFrame:
    """Exécute une requête SELECT paramétrée et retourne un DataFrame Pandas."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            columns = [desc.name for desc in cur.description] if cur.description else []
            rows = cur.fetchall() if cur.description else []
    if not rows:
        return pd.DataFrame(columns=columns)
    normalized = [[_normalize_cell(v) for v in row] for row in rows]
    return pd.DataFrame(normalized, columns=columns)


def clear_data_caches() -> None:
    """Invalide les caches Streamlit de requêtes après écriture en base."""
    try:
        st.cache_data.clear()
    except Exception:
        pass


def check_db_health() -> tuple[bool, str, int]:
    """Vérifie l'accessibilité de PostgreSQL et le déploiement du schéma Eval-IoT."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name IN (
                          'modele', 'benchmark', 'scenario', 'benchmark_scenario',
                          'vulnerabilite', 'occurrence_attendue', 'execution',
                          'detection', 'preuve'
                      );
                    """
                )
                table_count = int(cur.fetchone()[0])
        if table_count < 9:
            return (
                False,
                f"Schéma incomplet ({table_count}/9 tables). Exécutez sql/01_schema.sql à 03_views_kpi.sql.",
                table_count,
            )
        return True, "Base opérationnelle (9 tables & 3 vues)", table_count
    except Exception as exc:
        return False, f"Connexion impossible : {exc}", 0
