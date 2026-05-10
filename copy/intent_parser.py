# intent_parser.py
import json
import logging
from llm import call_llm

logger = logging.getLogger(__name__)


def _validate_intent(intent):
    if not isinstance(intent, dict):
        return None

    intent.setdefault("entity",     "")
    intent.setdefault("metrics",    [])
    intent.setdefault("dimensions", [])
    intent.setdefault("filters",    [])

    for key in ("metrics", "dimensions"):
        if not isinstance(intent[key], list):
            intent[key] = []
        intent[key] = [v for v in intent[key] if isinstance(v, str)]

    clean_filters = []
    for f in intent.get("filters", []):
        if isinstance(f, dict) and "field" in f and "operator" in f and "value" in f:
            clean_filters.append(f)
        else:
            logger.warning("Dropped malformed filter: %s", f)
    intent["filters"] = clean_filters
    return intent


def _build_column_hint(model):
    """
    Build a rich column hint for the LLM that includes:
      - table name and columns
      - each column's semantic concept (from MASTER_KEYMAP)
      - whether the column can be arithmetically aggregated

    This richer hint lets the LLM pick the right column even when the
    user uses synonymous natural-language terms (e.g. "staff" → person_name,
    "expense" → money_amount, "old" → date_field / duration).
    """
    lines = ["Available tables, columns, semantic concepts, and aggregatability:"]
    for entity, details in model["entities"].items():
        col_meta = details.get("col_meta", {})
        col_parts = []
        for col in details.get("dimensions", []) + details.get("measures", []):
            meta    = col_meta.get(col, {})
            concept = meta.get("concept", "")
            agg     = meta.get("aggregatable", True)
            tag     = f"[{concept}]" if concept else ""
            agg_tag = "" if agg else " ⚠no-agg"
            col_parts.append(f"{col}{tag}{agg_tag}")
        lines.append(f"  {entity}: {', '.join(col_parts)}")
    return "\n".join(lines)


def get_intent(query, model=None):
    column_hint = _build_column_hint(model) if model else ""

    prompt = f"""
Convert the user query into a JSON intent object.

Query: {query}

{column_hint}

Each column above is annotated with [concept] and ⚠no-agg when arithmetic
aggregation (SUM/AVG/MAX/MIN) must NOT be applied to it.

Output format (return ONLY this JSON, no explanation, no markdown):
{{
  "entity": "<the single most relevant table for this query>",
  "metrics": ["<columns to SELECT or aggregate — prefix with 'count:' when counting>"],
  "dimensions": ["<columns to GROUP BY>"],
  "filters": [
    {{
      "field":    "<exact column name from the list above>",
      "operator": "<one of: =, !=, <, >, <=, >=, LIKE, IN, NOT IN, IS, IS NOT>",
      "value":    "<plain string or number — NEVER a SQL subquery>"
    }}
  ]
}}

Rules:
1. "entity" must be the table most central to the query (e.g. "employees" for
   employee queries). Never use a junction/bridge table as the entity.

2. RELATIONAL LOOKUP — "X of Y" pattern (e.g. "department of Alice",
   "manager of Bob", "salary of Charlie"):
   - "metrics"  → the column being looked up  (e.g. dept_name)
   - "filters"  → filter on the SUBJECT's name column (e.g. emp_name = "Alice")
   - The entity is the table that OWNS the looked-up column (e.g. employees,
     because employees.dept_id links to departments).
   - NEVER filter dept_name when the user gives a person's name as the subject.

3. COUNT queries — when the user says "number of / how many / count of":
   - Put "count:<id_column>" in "metrics"  (e.g. "count:emp_id").
   - The "count:" prefix tells the system to wrap it in COUNT().
   - Do NOT return raw id values for count queries.

4. For "show/list" queries, put the human-readable name column in "metrics"
   (e.g. emp_name, dept_name). Do NOT use an id column for listing.

5. Filter "value" must be a plain scalar or list — NEVER a SQL SELECT statement.
   WRONG: "SELECT dept_id FROM departments WHERE dept_name='Engineering'"
   RIGHT: "Engineering"

6. When filtering by a human name (dept, city, job title), use the name column,
   NOT the id column — JOINs are built automatically.

7. When the user says "old / aging / ancient", map it to the [date_field] or
   [duration] concept column (e.g. hire_date, join_date, tenure, experience).

8. When the user says "expensive / costly / high cost / spend / expense", map
   it to a [money_amount] concept column.

9. NEVER aggregate (SUM/AVG) columns marked ⚠no-agg — they are identifiers,
   zip codes, phone numbers, or similar non-numeric-meaning columns.

10. "metrics": []  when nothing needs to be measured.
11. "filters": [] when there are no conditions.
12. Use ONLY column names from the list above.

Examples for this schema:
  Q: "Department of Alice"
  A: {{"entity":"employees","metrics":["dept_name"],"dimensions":[],"filters":[{{"field":"emp_name","operator":"=","value":"Alice"}}]}}

  Q: "Number of employees in Engineering"
  A: {{"entity":"employees","metrics":["count:emp_id"],"dimensions":[],"filters":[{{"field":"dept_name","operator":"=","value":"Engineering"}}]}}

  Q: "Names of employees in Engineering"
  A: {{"entity":"employees","metrics":["emp_name"],"dimensions":[],"filters":[{{"field":"dept_name","operator":"=","value":"Engineering"}}]}}
"""

    try:
        raw = call_llm(prompt)
        if not raw:
            return None

        logger.debug("Raw LLM output:\n%s", raw)
        print("\nRAW OUTPUT:\n", raw)

        if "```" in raw:
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()

        intent = json.loads(raw)
        intent = _validate_intent(intent)
        if intent:
            intent["_raw_query"] = query
        return intent

    except json.JSONDecodeError as e:
        logger.error("JSON parse error: %s\nRaw: %s", e, raw)
        return None
    except Exception as e:
        logger.error("Intent parsing error: %s", e)
        return None