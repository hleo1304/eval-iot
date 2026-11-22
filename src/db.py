"""Gestion de la connexion PostgreSQL (Streamlit Cloud/Neon & Docker local)."""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import functools
import os
from pathlib import Path
import threading
import time
import tomllib
from typing import Any, Callable, Iterable, Iterator, Mapping
from urllib.parse import urlparse

import pandas as pd
import psycopg
import streamlit as st

try:
    from psycopg_pool import ConnectionPool
except ImportError:  # pragma: no cover - fallback gracieux si psycopg_pool absent
    ConnectionPool = None  # type: ignore[assignment,misc]

LOCAL_FALLBACK_URL = "postgresql://postgres:postgres@localhost:5432/iot_db"
_PROJECT_SECRETS_PATH = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"

# Registre d'invalidation sélective des caches par table PostgreSQL (Opt. 4)
_CACHE_REGISTRY_BY_TABLE: dict[str, list[Any]] = {}
_ALL_REGISTERED_CACHES: list[Any] = []


def register_table_cache(tables: Iterable[str]) -> Callable[[Any], Any]:
    """Associe une fonction @st.cache_data aux tables PostgreSQL dont elle dépend."""
    table_names = tuple(tables)

    def _decorator(fn: Any) -> Any:
        if fn not in _ALL_REGISTERED_CACHES:
            _ALL_REGISTERED_CACHES.append(fn)
        for tbl in table_names:
            bucket = _CACHE_REGISTRY_BY_TABLE.setdefault(tbl, [])
            if fn not in bucket:
                bucket.append(fn)
        return fn

    return _decorator


@functools.lru_cache(maxsize=1)
def get_database_url() -> str:
    """Retourne l'URL de connexion PostgreSQL selon l'environnement actif (mise en cache).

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


class _FallbackConnectionHolder:
    """Connexion PostgreSQL persistante protégée par RLock utilisée si psycopg_pool n'est pas installé."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._lock = threading.RLock()
        self._conn: psycopg.Connection[Any] | None = None
        self._last_used: float = 0.0

    def _connect(self) -> psycopg.Connection[Any]:
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                conn = psycopg.connect(
                    self._url,
                    connect_timeout=15,
                    keepalives=1,
                    keepalives_idle=30,
                )
                self._last_used = time.monotonic()
                return conn
            except psycopg.OperationalError as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.5)
        assert last_err is not None
        raise last_err

    def _is_healthy(self, conn: psycopg.Connection[Any]) -> bool:
        if conn.closed or conn.broken:
            return False
        try:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            # Vérifie l'état réseau après une période d'inactivité (ex. veille Neon)
            if (time.monotonic() - self._last_used) > 60.0:
                conn.execute("")
            return not conn.closed and not conn.broken
        except Exception:
            return False

    def _ensure_conn(self) -> psycopg.Connection[Any]:
        if self._conn is None or not self._is_healthy(self._conn):
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
            self._conn = self._connect()
        return self._conn

    def close(self) -> None:
        """Ferme proprement la connexion persistante détenue (ex. lors d'une reconnexion manuelle)."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
                self._last_used = 0.0

    @contextmanager
    def borrow(self) -> Iterator[psycopg.Connection[Any]]:
        with self._lock:
            conn = self._ensure_conn()
            try:
                yield conn
                self._last_used = time.monotonic()
            except BaseException:
                try:
                    if not conn.closed:
                        conn.rollback()
                except Exception:
                    self._conn = None
                if conn.closed or conn.broken:
                    self._conn = None
                raise
            else:
                try:
                    if not conn.closed and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                        conn.rollback()
                except Exception:
                    self._conn = None


@st.cache_resource(show_spinner=False)
def _get_connection_pool(url: str) -> Any:
    """Instancie un pool de connexions PostgreSQL persistant unique par processus Streamlit (Opt. 1)."""
    if ConnectionPool is not None:
        return ConnectionPool(
            conninfo=url,
            min_size=1,
            max_size=6,
            max_idle=300.0,
            reconnect_timeout=15.0,
            check=ConnectionPool.check_connection,
            kwargs={"connect_timeout": 15, "keepalives": 1, "keepalives_idle": 30},
        )
    return _FallbackConnectionHolder(url)


@contextmanager
def get_connection() -> Iterator[psycopg.Connection[Any]]:
    """Emprunte une connexion chaude au pool et la restitue (avec ROLLBACK auto hors transaction) à la sortie.

    Effectue un essai de reconnexion unique en cas de réveil à froid (Neon Serverless).
    """
    url = get_database_url()
    pool = _get_connection_pool(url)
    if ConnectionPool is not None and isinstance(pool, ConnectionPool):
        ctx = None
        conn = None
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                ctx = pool.connection()
                conn = ctx.__enter__()
                break
            except psycopg.OperationalError as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.5)
        if conn is None or ctx is None:
            assert last_err is not None
            raise last_err
        try:
            yield conn
        except BaseException as exc:
            if not ctx.__exit__(type(exc), exc, exc.__traceback__):
                raise
        else:
            ctx.__exit__(None, None, None)
        return

    with pool.borrow() as conn:
        yield conn


@contextmanager
def db_transaction() -> Iterator[psycopg.Connection[Any]]:
    """Ouvre une connexion du pool et exécute un bloc dans une transaction atomique."""
    with get_connection() as conn:
        with conn.transaction():
            yield conn


def _normalize_cell(val: Any) -> Any:
    """Convertit les Decimal SQL en float Python pour Pandas et Plotly."""
    if isinstance(val, Decimal):
        return float(val)
    return val


def _rows_to_df(columns: list[str], rows: list[tuple[Any, ...]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=columns)
    normalized = [[_normalize_cell(v) for v in row] for row in rows]
    return pd.DataFrame(normalized, columns=columns)


def query_df(sql: str, params: tuple[Any, ...] | dict[str, Any] | None = None) -> pd.DataFrame:
    """Exécute une requête SELECT paramétrée et retourne un DataFrame Pandas."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            columns = [desc.name for desc in cur.description] if cur.description else []
            rows = cur.fetchall() if cur.description else []
    return _rows_to_df(columns, rows)


def query_dfs(
    sql_map: Mapping[str, str | tuple[str, tuple[Any, ...] | dict[str, Any] | None]],
) -> dict[str, pd.DataFrame]:
    """Exécute plusieurs requêtes SELECT en partageant une seule connexion (et pipeline Psycopg 3 si disponible)."""
    if not sql_map:
        return {}
    results: dict[str, pd.DataFrame] = {}
    with get_connection() as conn:
        use_pipeline = bool(
            hasattr(conn, "pipeline")
            and psycopg.Pipeline.is_supported()
            and len(sql_map) > 1
        )
        if use_pipeline:
            cursors: list[tuple[str, Any]] = []
            try:
                with conn.pipeline() as pipe:
                    for key, item in sql_map.items():
                        sql_text, params = item if isinstance(item, tuple) else (item, None)
                        c = conn.cursor()
                        c.execute(sql_text, params)
                        cursors.append((key, c))
                    # Flush & réception de tous les résultats avant lecture de c.description / fetchall()
                    pipe.sync()
                    for key, c in cursors:
                        columns = [desc.name for desc in c.description] if c.description else []
                        rows = c.fetchall() if c.description else []
                        results[key] = _rows_to_df(columns, rows)
            finally:
                for _, c in cursors:
                    try:
                        c.close()
                    except Exception:
                        pass
            return results

        with conn.cursor() as cur:
            for key, item in sql_map.items():
                sql_text, params = item if isinstance(item, tuple) else (item, None)
                cur.execute(sql_text, params)
                columns = [desc.name for desc in cur.description] if cur.description else []
                rows = cur.fetchall() if cur.description else []
                results[key] = _rows_to_df(columns, rows)
    return results


def clear_data_caches(affected_tables: Iterable[str] | None = None) -> None:
    """Invalide les caches Streamlit après écriture en base (sélectif par table si fourni, global sinon)."""
    try:
        st.session_state["_db_write_gen"] = int(st.session_state.get("_db_write_gen", 0)) + 1
    except Exception:
        pass

    if affected_tables is None:
        try:
            st.cache_data.clear()
        except Exception:
            pass
        return

    tables = tuple(affected_tables)
    if not tables:
        return

    seen_ids: set[int] = set()
    cleared_any = False
    for tbl in tables:
        for cached_fn in _CACHE_REGISTRY_BY_TABLE.get(tbl, ()):
            fn_id = id(cached_fn)
            if fn_id in seen_ids:
                continue
            seen_ids.add(fn_id)
            try:
                cached_fn.clear()
                cleared_any = True
            except Exception:
                pass

    if not cleared_any and not _CACHE_REGISTRY_BY_TABLE:
        try:
            st.cache_data.clear()
        except Exception:
            pass


_DB_HEALTH_CACHE_KEY = "_db_health_cache"
_DB_HEALTH_TTL_SECONDS = 300.0


def _has_script_run_ctx() -> bool:
    """Retourne True uniquement dans une session Streamlit active (évite les effets de bord en tests bare)."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx() is not None
    except Exception:
        return False


def invalidate_db_health_cache() -> None:
    """Invalide le cache de santé DDL en session afin de forcer une revérification au prochain appel."""
    if _has_script_run_ctx():
        st.session_state.pop(_DB_HEALTH_CACHE_KEY, None)


def reset_db_connection_and_caches() -> None:
    """Ferme et recrée le pool PostgreSQL, invalide check_db_health() et purge tous les caches de données."""
    try:
        url = get_database_url()
        pool = _get_connection_pool(url)
        if ConnectionPool is not None and isinstance(pool, ConnectionPool):
            pool.close()
        elif hasattr(pool, "close"):
            pool.close()
    except Exception:
        pass

    try:
        _get_connection_pool.clear()
    except Exception:
        pass
    try:
        get_database_url.cache_clear()
    except Exception:
        pass

    invalidate_db_health_cache()
    clear_data_caches()


def check_db_health(force_refresh: bool = False) -> tuple[bool, str, int]:
    """Vérifie l'accessibilité de PostgreSQL et le déploiement du schéma Eval-IoT en 1 requête SQL (Opt. 2).

    - Met en cache le résultat positif (db_ok=True) pendant 5 minutes en session Streamlit (0 ms par clic).
    - Un rechargement F5 ou un clic sur le badge de connexion dans la sidebar force une revérification immédiate.
    - Un résultat négatif (db_ok=False) n'est jamais mis en cache.
    """
    in_session = _has_script_run_ctx()
    if in_session and not force_refresh:
        cached = st.session_state.get(_DB_HEALTH_CACHE_KEY)
        if isinstance(cached, dict):
            ts = float(cached.get("ts", 0.0))
            if (time.monotonic() - ts) < _DB_HEALTH_TTL_SECONDS:
                return (
                    bool(cached["ok"]),
                    str(cached["msg"]),
                    int(cached["count"]),
                )

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        (
                            SELECT COUNT(*)
                            FROM information_schema.tables
                            WHERE table_schema = 'public'
                              AND table_name IN (
                                  'modele', 'benchmark', 'scenario', 'benchmark_scenario',
                                  'vulnerabilite', 'occurrence_attendue', 'execution',
                                  'detection', 'preuve'
                              )
                        )::INTEGER AS table_count,
                        (
                            SELECT COUNT(*)
                            FROM information_schema.triggers
                            WHERE event_object_schema = 'public'
                              AND event_object_table = 'detection'
                              AND trigger_name = 'trg_check_detection_scenario'
                        )::INTEGER AS trigger_count;
                    """
                )
                row = cur.fetchone()
                table_count = int(row[0]) if row else 0
                trigger_count = int(row[1]) if (row and len(row) > 1) else 0
        if table_count < 9:
            if in_session:
                st.session_state.pop(_DB_HEALTH_CACHE_KEY, None)
            return (
                False,
                f"Schéma incomplet ({table_count}/9 tables). Exécutez sql/01_schema.sql à 03_views_kpi.sql.",
                table_count,
            )
        if trigger_count == 0:
            if in_session:
                st.session_state.pop(_DB_HEALTH_CACHE_KEY, None)
            return (
                False,
                "Trigger anti-diamant 'trg_check_detection_scenario' manquant sur la table 'detection'. Exécutez sql/02_triggers.sql.",
                table_count,
            )
        result = (True, "Base opérationnelle (9 tables, trigger & 3 vues)", table_count)
        if in_session:
            st.session_state[_DB_HEALTH_CACHE_KEY] = {
                "ok": True,
                "msg": result[1],
                "count": result[2],
                "ts": time.monotonic(),
            }
        return result
    except Exception as exc:
        if in_session:
            st.session_state.pop(_DB_HEALTH_CACHE_KEY, None)
        return False, f"Connexion impossible : {exc}", 0
