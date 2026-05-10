# yaml_generator.py

NUMERIC_TYPES = ("int", "bigint", "smallint", "tinyint", "decimal", "float", "double")

# ---------------------------------------------------------------------------
# MASTER SEMANTIC KEYMAP
# ---------------------------------------------------------------------------
# Maps canonical "concept slugs" → lists of column-name fragments that signal
# that concept (all lower-case, matched as substrings or full tokens).
#
# HOW IT WORKS:
#   1. When yaml_generator builds the model, it annotates every column with
#      its concept slug (if one matches).
#   2. intent_parser passes this richer model to query_mapper.
#   3. query_mapper uses the concepts to:
#        • Resolve synonymous column names across different DBs ("emp_name",
#          "name", "employee_name" all → concept "person_name").
#        • Block semantically nonsensical aggregations (adding age + zip_code).
#        • Translate natural-language keywords ("old", "expensive", "recent")
#          to the correct column without hard-coded synonyms.
# ---------------------------------------------------------------------------

MASTER_KEYMAP = {
    # ── Identity / keys ──────────────────────────────────────────────────────
    "primary_key":   ["_id", "id"],               # surrogate PKs  → COUNT only
    "foreign_key":   ["_id", "_fk", "_ref"],      # FK cols        → COUNT only

    # ── People ───────────────────────────────────────────────────────────────
    "person_name":   ["name", "emp_name", "employee_name", "staff_name",
                      "worker_name", "full_name", "first_name", "last_name",
                      "fname", "lname", "contact_name"],
    "person_age":    ["age", "years_old", "emp_age", "employee_age"],
    "person_gender": ["gender", "sex"],
    "person_dob":    ["dob", "birth_date", "date_of_birth", "birthdate"],

    # ── Organisation ─────────────────────────────────────────────────────────
    "dept_name":     ["dept_name", "department_name", "department",
                      "division_name", "division", "dept"],
    "job_title":     ["job_title", "job", "position", "role", "designation",
                      "post", "title"],
    "company_name":  ["company_name", "company", "firm", "organisation",
                      "organization", "client_name", "vendor_name"],

    # ── Money / financials ───────────────────────────────────────────────────
    "money_amount":  ["amount", "salary", "wage", "pay", "income", "revenue",
                      "cost", "price", "fee", "charge", "expenditure",
                      "expense", "budget", "spend", "earning", "profit",
                      "loss", "turnover", "sales", "invoice", "payment",
                      "bonus", "commission", "remuneration"],
    "money_min":     ["min_salary", "min_wage", "min_pay", "minimum_salary"],
    "money_max":     ["max_salary", "max_wage"],

    # ── Time ─────────────────────────────────────────────────────────────────
    "datetime":      ["created_at", "updated_at", "timestamp", "datetime",
                      "date_time"],
    "date_field":    ["date", "_date", "day", "start_date", "end_date",
                      "hire_date", "join_date", "joining_date", "doj",
                      "purchase_date", "order_date", "invoice_date",
                      "due_date", "birth_date"],
    "year_field":    ["year", "_year", "fiscal_year"],
    "month_field":   ["month", "_month"],
    "duration":      ["duration", "tenure", "experience", "years_exp",
                      "age_years", "age_months"],

    # ── Location ─────────────────────────────────────────────────────────────
    "city":          ["city", "town", "municipality"],
    "country":       ["country", "nation", "country_name"],
    "state":         ["state", "province", "region"],
    "address":       ["address", "street", "addr", "location"],
    "zip_code":      ["zip", "zipcode", "zip_code", "postal", "postal_code",
                      "pincode", "pin_code"],     # NEVER aggregate arithmetically

    # ── Contact ──────────────────────────────────────────────────────────────
    "phone":         ["phone", "mobile", "telephone", "cell", "contact_no",
                      "phone_no"],               # NEVER aggregate
    "email":         ["email", "email_id", "mail"],

    # ── Counts / quantities ──────────────────────────────────────────────────
    "quantity":      ["quantity", "qty", "count", "num_", "number_of",
                      "total_items", "units"],
    "rating":        ["rating", "score", "rank", "stars", "grade"],

    # ── Project / task ───────────────────────────────────────────────────────
    "project_name":  ["project_name", "proj_name", "project", "initiative"],
    "task_name":     ["task_name", "task", "activity", "work_item"],

    # ── Status / flags ───────────────────────────────────────────────────────
    "status":        ["status", "state", "stage", "phase", "flag",
                      "is_active", "active", "enabled"],
    "category":      ["category", "type", "kind", "class", "genre",
                      "segment", "tier", "industry", "sector"],

    # ── Asset / inventory ────────────────────────────────────────────────────
    "asset_name":    ["asset_name", "asset", "item_name", "product_name",
                      "product", "item", "equipment"],
}

# Concepts for which arithmetic aggregation (SUM / AVG) is ALWAYS wrong.
# COUNT is still fine for these.
NON_AGGREGATABLE_CONCEPTS = {
    "primary_key",
    "foreign_key",
    "zip_code",
    "phone",
    "email",
    "person_age",     # averaging age is ok, but SUM("age") makes no business sense
    "person_gender",
    "person_dob",
    "status",
    "category",
    "city",
    "country",
    "state",
    "address",
    "year_field",
    "month_field",
    "date_field",
    "datetime",
}

# Concepts that answer "how old / how far back" type questions
TEMPORAL_CONCEPTS = {"date_field", "datetime", "year_field", "month_field", "duration"}

# Concepts that answer "expensive / cheap / costly" type questions
FINANCIAL_CONCEPTS = {"money_amount", "money_min", "money_max", "quantity", "rating"}


def _infer_concept(col_name: str, col_type: str) -> str | None:
    """
    Walk every entry in MASTER_KEYMAP and return the FIRST concept slug
    whose fragment list has any match against the column name.

    Matching rules (applied in order, most specific first):
      1. Exact match          – col_name == fragment
      2. Suffix match         – col_name ends with fragment   (e.g. _id)
      3. Prefix match         – col_name starts with fragment
      4. Substring match      – fragment appears anywhere in col_name
    """
    col_lower = col_name.lower()

    for concept, fragments in MASTER_KEYMAP.items():
        for frag in fragments:
            fl = frag.lower()
            if (col_lower == fl
                    or col_lower.endswith(fl)
                    or col_lower.startswith(fl)
                    or fl in col_lower):
                return concept
    return None


def generate_yaml(schema, foreign_keys=None):
    """
    Build an in-memory semantic model dict from the live schema.

    Each column entry now carries:
        • its raw SQL type
        • its inferred semantic concept  (from MASTER_KEYMAP)
        • whether it is safe to aggregate arithmetically

    Relationship format per entity:
        relationships: {
            "other_table": {
                "column":            "fk_col_in_this_table",
                "referenced_column": "pk_col_in_other_table"
            }
        }
    """
    foreign_keys = foreign_keys or {}
    model = {"entities": {}}

    for table, columns in schema.items():
        dimensions = []   # non-numeric / text columns
        measures   = []   # numeric columns
        col_meta   = {}   # { col_name: { "concept": ..., "aggregatable": bool } }

        for col in columns:
            col_name = col["name"]
            col_type = col["type"].lower()

            concept      = _infer_concept(col_name, col_type)
            is_numeric   = any(t in col_type for t in NUMERIC_TYPES)
            aggregatable = (
                is_numeric
                and concept not in NON_AGGREGATABLE_CONCEPTS
            )

            col_meta[col_name] = {
                "concept":      concept,
                "aggregatable": aggregatable,
                "sql_type":     col_type,
            }

            if is_numeric:
                measures.append(col_name)
            else:
                dimensions.append(col_name)

        relationships = {}
        for related_table, rel in foreign_keys.get(table, {}).items():
            relationships[related_table] = {
                "column":            rel["column"],
                "referenced_column": rel["referenced_column"],
            }

        model["entities"][table] = {
            "table":         table,
            "dimensions":    dimensions,
            "measures":      measures,
            "relationships": relationships,
            "col_meta":      col_meta,   # <── NEW: rich per-column metadata
        }

    return model