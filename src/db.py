"""Gestion de la connexion PostgreSQL (Streamlit Cloud/Neon & Docker local)."""

import os

import psycopg
import streamlit as st

LOCAL_FALLBACK_URL = "postgresql://postgres:postgres@localhost:5432/iot_db"


def get_database_url() -> str:
    """Retourne l'URL de connexion PostgreSQL selon l'environnement actif.

    Ordre de priorité :
    1. ``st.secrets["DATABASE_URL"]`` (Streamlit Community Cloud + Neon SSL)
    2. Variable d'environnement ``DATABASE_URL``
    3. Fallback local Docker (``postgresql://postgres:postgres@localhost:5432/iot_db``)
    """
    try:
        secret_url = st.secrets["DATABASE_URL"]
        if secret_url:
            return str(secret_url)
    except Exception:
        # En local, .streamlit/secrets.toml peut être absent : on passe au fallback.
        pass

    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    return LOCAL_FALLBACK_URL


def get_connection() -> psycopg.Connection:
    """Ouvre et retourne une connexion psycopg vers la base PostgreSQL cible."""
    return psycopg.connect(get_database_url())
