# main.py
import logging
import yaml
from db import get_connection, list_databases
from schema_extractor import get_schema, get_foreign_keys
from yaml_generator import generate_yaml
from intent_parser import get_intent
from query_mapper import generate_sql, SemanticQueryError
from executor import execute

# ---------------------------------------------------------------------------
# Logging — suppress noisy transport-level debug lines from groq/httpx
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.DEBUG,
    format="%(levelname)s [%(name)s] %(message)s",
)
for _noisy in ("httpcore", "httpx", "groq._base_client"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def pick_database():
    """
    Connect to MySQL without a database, list what's available,
    and let the user choose by number or name.
    """
    tmp_conn   = get_connection(database="")
    tmp_cursor = tmp_conn.cursor()
    databases  = list_databases(tmp_cursor)
    tmp_cursor.close()
    tmp_conn.close()

    if not databases:
        raise RuntimeError("No accessible databases found.")

    print("\n📂 Available databases:")
    for i, db in enumerate(databases, 1):
        print(f"  [{i}] {db}")

    while True:
        choice = input("\nSelect database (number or name): ").strip()
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(databases):
                return databases[idx]
        if choice in databases:
            return choice
        print("  ❌ Invalid choice — try again.")


def build_model(db_name):
    """
    Open a fresh connection to db_name, extract schema + FK metadata,
    generate the semantic model, save it to csm.yaml, and return (conn, cursor, model).
    """
    conn = get_connection(database=db_name)
    cursor = conn.cursor()

    schema = get_schema(cursor)
    fks = get_foreign_keys(cursor, db_name)
    model = generate_yaml(schema, fks)

    with open("csm.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(model, f, sort_keys=False, default_flow_style=False)

    print(f"\n✅ Model built for → {db_name}")
    print("✅ csm.yaml written successfully")
    print(f" Tables : {', '.join(model['entities'].keys())}")

    return conn, cursor, model


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main():
    db_name             = pick_database()
    conn, cursor, model = build_model(db_name)

    print("\nCommands: type your question | 'switch' to change DB | 'exit' to quit\n")

    while True:
        query = input("Ask: ").strip()

        if not query:
            continue

        # ── built-in commands ────────────────────────────────────────────────
        if query.lower() == "exit":
            print("Goodbye!")
            break

        if query.lower() == "switch":
            cursor.close()
            conn.close()
            db_name             = pick_database()
            conn, cursor, model = build_model(db_name)
            continue

        # ── NL → SQL pipeline ───────────────────────────────────────────────
        intent = get_intent(query, model=model)
        if not intent:
            print("❌ Could not parse intent — try rephrasing.\n")
            continue

        print("Intent:", intent)

        try:
            sql, params = generate_sql(intent, model)
            rows        = execute(cursor, sql, params)
            print("Result:")
            if rows:
                for row in rows:
                    print(" ", row)
            else:
                print("  (no rows returned)")

        except SemanticQueryError as e:
            # Human-friendly block — no stack trace, just the explanation
            print(f"\n{e}\n")

        except Exception as e:
            print(f"❌ Query failed: {e}\n")

    cursor.close()
    conn.close()


if __name__ == "__main__":
    main()