# schema_extractor.py


def get_schema(cursor):
    """Read every table and its columns from the current database."""
    cursor.execute("SHOW TABLES")
    tables = [row[0] for row in cursor.fetchall()]

    schema = {}
    for table in tables:
        cursor.execute(f"DESCRIBE {table}")
        columns = cursor.fetchall()
        schema[table] = [
            {"name": col[0], "type": col[1]}
            for col in columns
        ]
    return schema


def get_foreign_keys(cursor, db_name):
    """
    Return a nested dict of foreign-key relationships:
        { table_name: { referenced_table: { "column": fk_col, "referenced_column": pk_col } } }
    """
    sql = """
        SELECT
            TABLE_NAME,
            COLUMN_NAME,
            REFERENCED_TABLE_NAME,
            REFERENCED_COLUMN_NAME
        FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
        WHERE TABLE_SCHEMA = %s
          AND REFERENCED_TABLE_NAME IS NOT NULL
        ORDER BY TABLE_NAME
    """
    cursor.execute(sql, [db_name])

    fks = {}
    for table_name, column_name, ref_table, ref_col in cursor.fetchall():
        fks.setdefault(table_name, {})
        fks[table_name][ref_table] = {
            "column":            column_name,
            "referenced_column": ref_col,
        }
    return fks