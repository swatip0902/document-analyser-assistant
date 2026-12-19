"""MySQL database helper functions using PyMySQL and parameterized queries."""

import pymysql
from pymysql.cursors import DictCursor
from config import Config


def get_db_connection():
    """Open and return a new MySQL connection using DictCursor (with optional TLS/SSL)."""
    connect_kwargs = {
        "host": Config.DB_HOST,
        "port": Config.DB_PORT,
        "user": Config.DB_USER,
        "password": Config.DB_PASSWORD,
        "database": Config.DB_NAME,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "connect_timeout": 10,
        "autocommit": False,
    }
    if Config.DB_SSL:
        if Config.DB_SSL_CA:
            connect_kwargs["ssl"] = {"ca": Config.DB_SSL_CA}
        else:
            # Required by cloud MySQL hosts such as TiDB Cloud & Aiven
            # Empty dict lets PyMySQL enable TLS cleanly (even with self-signed certs)
            connect_kwargs["ssl"] = {}
    return pymysql.connect(**connect_kwargs)


def execute_query(query, params=None, fetch_one=False, fetch_all=False, commit=False):
    """
    Run a parameterized SQL query safely (prevents SQL injection).

    Args:
        query (str): SQL statement using %s placeholders.
        params (tuple | list | None): Values bound safely to %s placeholders.
        fetch_one (bool): Return a single row dict (or None).
        fetch_all (bool): Return a list of row dicts.
        commit (bool): Commit INSERT/UPDATE/DELETE and return cursor.lastrowid.

    Returns:
        dict | list[dict] | int | None
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(query, params or ())
            if commit:
                conn.commit()
                return cursor.lastrowid
            if fetch_one:
                return cursor.fetchone()
            if fetch_all:
                return cursor.fetchall()
            return None
    except Exception:
        if commit:
            conn.rollback()
        raise
    finally:
        conn.close()


def test_connection():
    """Check whether MySQL is reachable and the target database exists."""
    try:
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT DATABASE() AS db_name, VERSION() AS version")
            info = cursor.fetchone()
        conn.close()
        return True, f"Connected to '{info['db_name']}' (MySQL {info['version']})"
    except pymysql.MySQLError as exc:
        return False, f"Database connection failed: {exc}"
    except Exception as exc:
        return False, f"Unexpected database error: {exc}"
