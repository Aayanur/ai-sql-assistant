# db.py
import mysql.connector
from config import DB_CONFIG


def get_connection(database=None):
    """
    Return a live MySQL connection.
    - Pass a database name to connect directly to that DB.
    - Pass database='' to connect without selecting any DB (used for SHOW DATABASES).
    - Pass nothing to use whatever is in DB_CONFIG (fallback).
    """
    cfg = {**DB_CONFIG}
    if database is not None:
        cfg["database"] = database
    return mysql.connector.connect(**cfg)


def list_databases(cursor):
    """Return all user databases, excluding MySQL internals."""
    cursor.execute("SHOW DATABASES")
    skip = {"information_schema", "performance_schema", "mysql", "sys"}
    return [row[0] for row in cursor.fetchall() if row[0] not in skip]