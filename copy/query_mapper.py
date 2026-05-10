# query_mapper.py

import re
import logging
from yaml_generator import NON_AGGREGATABLE_CONCEPTS, MASTER_KEYMAP
import learner as _learner

logger = logging.getLogger(__name__)

AGGREGATE_FUNCTIONS = {
    "count":   "COUNT",
    "total":   "SUM",
    "sum":     "SUM",
    "average": "AVG",
    "avg":     "AVG",
    "max":     "MAX",
    "maximum": "MAX",
    "min":     "MIN",
    "minimum": "MIN",
}

# Prefixes the LLM puts on metrics  e.g. "sum:salary"  "count:emp_id"  "AVG:salary"
_AGG_PREFIX_RE = re.compile(
    r"^(sum|count|avg|average|max|min|total):",
    re.IGNORECASE,
)

_SUBQUERY_RE = re.compile(
    r"^\s*SELECT\s+.+\s+FROM\s+\w+",
    re.IGNORECASE | re.DOTALL,
)

def _is_subquery(value):
    return isinstance(value, str) and bool(_SUBQUERY_RE.match(value.strip()))


# ---------------------------------------------------------------------------
# KEY FIX: strip agg prefix BEFORE normalize_column
# "sum:salary" → ("salary", "SUM")   so concept resolver sees "salary" not "sum"
# ---------------------------------------------------------------------------

def _strip_agg_prefix(raw: str):
    m = _AGG_PREFIX_RE.match(raw.strip())
    if m:
        kw  = m.group(1).lower()
        col = raw[m.end():].strip()
        fn  = AGGREGATE_FUNCTIONS.get(kw, "COUNT")
        return col, fn
    return raw.strip(), None


# ---------------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------------

def find_table_for_column(column, model):
    for entity, details in model["entities"].items():
        cols = details.get("dimensions", []) + details.get("measures", [])
        if column in cols:
            return entity
    return None


def qualify_column(column, model):
    table = find_table_for_column(column, model)
    return f"{table}.{column}" if table else column


def _get_col_meta(column, model):
    for entity, details in model["entities"].items():
        meta = details.get("col_meta", {})
        if column in meta:
            return meta[column]
    return {}


def _name_similarity(a: str, b: str) -> int:
    """Score how similar two column names are. Used to pick best concept match."""
    if a == b:
        return 100
    if a in b or b in a:
        return 50
    return sum(1 for c in a if c in b)


def normalize_column(column, model, learned=None):
    """
    Resolve a column name (with prefix already stripped) to an actual column
    in the model.

    Order:
      0. Learned user corrections
      1. Exact case-insensitive match
      2. Concept match — picks the column with the HIGHEST name similarity
         so 'salary' beats 'budget' even though both are money_amount
      3. Partial / substring match
    """
    col_lower = column.lower()

    # 0. Learned corrections
    if learned:
        correction = _learner.get_column_correction(col_lower, learned)
        if correction:
            for entity, details in model["entities"].items():
                if correction in details.get("dimensions", []) + details.get("measures", []):
                    logger.debug("Learned correction: '%s' → '%s'", column, correction)
                    return correction

    # 1. Exact match
    for entity, details in model["entities"].items():
        for col in details.get("dimensions", []) + details.get("measures", []):
            if col_lower == col.lower():
                return col

    # 2. Concept match — pick highest name-similarity winner
    requested_concept = None
    for concept, fragments in MASTER_KEYMAP.items():
        for frag in fragments:
            fl = frag.lower()
            if col_lower == fl or col_lower.endswith(fl) or fl in col_lower:
                requested_concept = concept
                break
        if requested_concept:
            break

    if requested_concept:
        matches = []
        for entity, details in model["entities"].items():
            for col, meta in details.get("col_meta", {}).items():
                if meta.get("concept") == requested_concept:
                    matches.append((entity, col))

        if matches:
            best_entity, best_col = max(
                matches,
                key=lambda ec: _name_similarity(col_lower, ec[1].lower()),
            )
            logger.debug(
                "Resolved '%s' → '%s.%s' via concept '%s'",
                column, best_entity, best_col, requested_concept,
            )
            return best_col

    # 3. Partial / substring
    candidates = []
    for entity, details in model["entities"].items():
        for col in details.get("dimensions", []) + details.get("measures", []):
            if col_lower in col.lower() or col.lower() in col_lower:
                candidates.append(col)

    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        logger.warning("Ambiguous '%s' → %s — using '%s'", column, candidates, candidates[0])
        return candidates[0]

    logger.warning("Column '%s' not found, using as-is", column)
    return column


def is_numeric_column(column, model):
    for entity, details in model["entities"].items():
        if column in details.get("measures", []):
            return True
    return False


# ---------------------------------------------------------------------------
# JOIN builder — shortest-path BFS
# ---------------------------------------------------------------------------

def _build_adjacency(model):
    adjacency = {}
    for entity, details in model["entities"].items():
        adjacency.setdefault(entity, {})
        for related, rel in details.get("relationships", {}).items():
            adjacency[entity][related] = rel
            adjacency.setdefault(related, {})
            if entity not in adjacency[related]:
                if isinstance(rel, dict):
                    adjacency[related][entity] = {
                        "column":            rel["referenced_column"],
                        "referenced_column": rel["column"],
                    }
                else:
                    adjacency[related][entity] = rel
    return adjacency


def _shortest_path(src, dst, adjacency):
    if src == dst:
        return []
    visited = {src}
    queue   = [src]
    parent  = {src: None}

    while queue:
        current = queue.pop(0)
        for neighbor, rel in adjacency.get(current, {}).items():
            if neighbor in visited:
                continue
            visited.add(neighbor)
            parent[neighbor] = (current, rel)
            if neighbor == dst:
                path = []
                node = dst
                while parent[node] is not None:
                    prev, r = parent[node]
                    path.append((prev, node, r))
                    node = prev
                path.reverse()
                return path
            queue.append(neighbor)
    return []


def build_joins(base_entity, required_entities, model):
    adjacency = _build_adjacency(model)
    joins     = []
    joined    = {base_entity}
    remaining = set(required_entities) - joined

    while remaining:
        best_path   = None
        best_target = None

        for target in list(remaining):
            for src in list(joined):
                path = _shortest_path(src, target, adjacency)
                if path is not None and (best_path is None or len(path) < len(best_path)):
                    best_path   = path
                    best_target = target

        if best_path is None or best_target is None:
            logger.warning("No join path for: %s", remaining)
            break

        for (from_node, to_node, rel) in best_path:
            if to_node not in joined:
                on = _make_on_clause(from_node, to_node, rel)
                joins.append(f"JOIN {to_node} ON {on}")
                joined.add(to_node)

        remaining.discard(best_target)

    return joins


def _make_on_clause(owner_table, ref_table, rel):
    if isinstance(rel, dict):
        return f"{owner_table}.{rel['column']} = {ref_table}.{rel['referenced_column']}"
    return f"{owner_table}.{rel} = {ref_table}.{rel}"


# ---------------------------------------------------------------------------
# Aggregation — with guard + learned overrides
# ---------------------------------------------------------------------------

def _infer_default_agg(bare_col, model, learned=None):
    if learned:
        override = _learner.get_agg_override(bare_col, learned)
        if override is True:
            return "SUM"
        if override is False:
            return None

    meta    = _get_col_meta(bare_col, model)
    concept = meta.get("concept")

    if concept in NON_AGGREGATABLE_CONCEPTS:
        return None
    if not is_numeric_column(bare_col, model):
        return None
    if concept and any(concept.startswith(p) for p in ("money", "quantity", "rating", "duration")):
        return "SUM"
    return "COUNT"


def apply_aggregation(stripped_metrics, explicit_fns, qualified_metrics, model, learned=None):
    """
    stripped_metrics  — column names with prefix already removed
    explicit_fns      — fn strings decoded from prefix (or None)
    qualified_metrics — table.column strings
    """
    aggregated = []

    for raw_col, explicit_fn, sql_col in zip(stripped_metrics, explicit_fns, qualified_metrics):
        bare_col = sql_col.split(".")[-1] if "." in sql_col else sql_col
        meta     = _get_col_meta(bare_col, model)
        concept  = meta.get("concept")

        chosen_agg = explicit_fn

        # Also check for keyword in the bare column name itself (fallback)
        if not chosen_agg:
            for keyword, fn in AGGREGATE_FUNCTIONS.items():
                if re.search(rf"\b{re.escape(keyword)}\b", raw_col.lower()):
                    chosen_agg = fn
                    break

        if chosen_agg:
            # Guard: block SUM/AVG/MAX/MIN on non-aggregatable concepts
            if chosen_agg in {"SUM", "AVG", "MAX", "MIN"} and concept in NON_AGGREGATABLE_CONCEPTS:
                if learned and _learner.get_agg_override(bare_col, learned) is True:
                    pass   # user explicitly allowed it
                else:
                    logger.warning(
                        "Blocked %s(%s) — concept '%s' is non-aggregatable → COUNT",
                        chosen_agg, sql_col, concept,
                    )
                    chosen_agg = "COUNT"
        else:
            chosen_agg = _infer_default_agg(bare_col, model, learned)

        aggregated.append(f"{chosen_agg}({sql_col})" if chosen_agg else sql_col)

    return aggregated


# ---------------------------------------------------------------------------
# Base-entity selection
# ---------------------------------------------------------------------------
_JUNCTION_TABLE_PATTERNS = re.compile(
    r"(_projects|_roles|_tags|_skills|_members|_assignments|^map_|^rel_|^xref_)",
    re.IGNORECASE,
)

def choose_base_entity(intent_entity, dims, metrics, filters, model):
    entities = model["entities"]
    if intent_entity and intent_entity in entities:
        return intent_entity

    all_fields = dims + metrics + [f["field"] for f in filters]
    scores = {}
    for entity, details in entities.items():
        cols  = set(details.get("dimensions", []) + details.get("measures", []))
        score = sum(2 for col in all_fields if col in cols)
        score += len(details.get("relationships", {}))
        if _JUNCTION_TABLE_PATTERNS.search(entity):
            score -= 10
        scores[entity] = score

    return max(scores, key=scores.get)


# ---------------------------------------------------------------------------
# WHERE clause — with date auto-fix, subquery rejection
# ---------------------------------------------------------------------------

_DATE_YEAR_RE = re.compile(r"^\d{4}$")

def _fix_date_value(value, learned=None):
    s = str(value).strip()
    if _DATE_YEAR_RE.match(s):
        if learned:
            saved = _learner.get_date_format(s, learned)
            if saved:
                return saved
        fixed = f"{s}-01-01"
        logger.debug("Auto-fixed year '%s' → '%s'", s, fixed)
        return fixed
    return value


def _build_where(filters, model, learned=None):
    if not filters:
        return "", []

    conditions = []
    params     = []
    allowed_ops = {"=","!=","<>","<",">","<=",">=","LIKE","IN","NOT IN","IS","IS NOT"}

    for f in filters:
        field    = qualify_column(f["field"], model)
        operator = f["operator"].upper()
        value    = f["value"]

        if operator not in allowed_ops:
            continue
        if _is_subquery(str(value)):
            logger.warning("Dropped subquery filter for '%s'", field)
            continue

        # Auto-fix year-only date strings
        meta = _get_col_meta(f["field"], model)
        if meta.get("concept") in {"date_field", "datetime", "year_field"}:
            value = _fix_date_value(value, learned)

        if operator in {"IN", "NOT IN"} and isinstance(value, list):
            conditions.append(f"{field} {operator} ({', '.join(['%s']*len(value))})")
            params.extend(value)
        elif operator in {"IS", "IS NOT"} and value is None:
            conditions.append(f"{field} {operator} NULL")
        else:
            conditions.append(f"{field} {operator} %s")
            params.append(value)

    where_sql = "WHERE " + " AND ".join(conditions) if conditions else ""
    return where_sql, params


# ---------------------------------------------------------------------------
# Main entry-point
# ---------------------------------------------------------------------------

_COUNT_PHRASE_RE = re.compile(
    r"\b(number of|how many|count of|total number of|no\. of)\b",
    re.IGNORECASE,
)

def generate_sql(intent, model, learned=None):
    raw_metrics_raw = intent.get("metrics",    [])
    raw_dims        = intent.get("dimensions", [])
    intent_entity   = intent.get("entity",     "")
    raw_query       = intent.get("_raw_query", "")

    # ── Strip agg prefix FIRST, before any column resolution ─────────────
    stripped_metrics = []
    explicit_fns     = []
    for m in raw_metrics_raw:
        col, fn = _strip_agg_prefix(m)
        stripped_metrics.append(col)
        explicit_fns.append(fn)

    # Inject COUNT for count-phrased queries where LLM forgot the prefix
    query_demands_count = bool(_COUNT_PHRASE_RE.search(raw_query))
    explicit_fns = [
        fn if fn is not None else ("COUNT" if query_demands_count else None)
        for fn in explicit_fns
    ]

    dims    = [normalize_column(c, model, learned) for c in raw_dims]
    metrics = [normalize_column(c, model, learned) for c in stripped_metrics]

    # Drop any filter whose value is a subquery — learner handles upstream
    filters = []
    for f in intent.get("filters", []):
        value = f.get("value", "")
        if _is_subquery(str(value)):
            logger.warning("Dropped subquery filter: %s", value)
            continue
        filters.append({
            "field":    normalize_column(f["field"], model, learned),
            "operator": f["operator"],
            "value":    value,
        })

    base = choose_base_entity(intent_entity, dims, metrics, filters, model)

    required_entities = {base}
    for field in dims + metrics + [f["field"] for f in filters]:
        table = find_table_for_column(field, model)
        if table and table != base:
            required_entities.add(table)

    qualified_dims    = [qualify_column(d, model) for d in dims]
    qualified_metrics = [qualify_column(m, model) for m in metrics]

    agg_metrics = apply_aggregation(
        stripped_metrics, explicit_fns, qualified_metrics, model, learned
    )

    select_parts  = qualified_dims + agg_metrics
    select_clause = ", ".join(select_parts) if select_parts else "*"

    sql = f"SELECT {select_clause} FROM {base}"
    for join in build_joins(base, required_entities, model):
        sql += f" {join}"

    where_sql, params = _build_where(filters, model, learned)
    if where_sql:
        sql += f" {where_sql}"

    real_aggs = [a for a in agg_metrics
                 if any(a.startswith(fn + "(") for fn in AGGREGATE_FUNCTIONS.values())]
    if real_aggs and qualified_dims:
        sql += " GROUP BY " + ", ".join(qualified_dims)

    return sql, params