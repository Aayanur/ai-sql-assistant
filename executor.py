# executor.py
import logging

logger = logging.getLogger(__name__)


def execute(cursor, sql, params=None):
    """
    Execute a SQL query safely using parameterised inputs.

    Args:
        cursor: active DB cursor
        sql:    SQL string with %s placeholders
        params: list/tuple of values to bind

    Returns:
        list of result rows
    """
    logger.debug("Generated SQL : %s", sql)
    logger.debug("Params        : %s", params)

    print("\nGenerated SQL:", sql)
    if params:
        print("Params       :", params)

    cursor.execute(sql, params or [])
    return cursor.fetchall()