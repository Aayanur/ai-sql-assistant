"""
learner.py
----------
Stores and retrieves user corrections so the NL→SQL pipeline can learn
from feedback over time.

The `learned` dict passed around the codebase has this shape:
{
    "column_corrections": {
        "raw_col_lower": "corrected_col_name",   # e.g. "staff" → "emp_name"
        ...
    },
    "agg_overrides": {
        "col_name": True   # force aggregation ON  (user said "yes, sum it")
                  | False  # force aggregation OFF (user said "never sum it")
        ...
    },
    "date_formats": {
        "year_string": "formatted_date",          # e.g. "2023" → "2023-01-01"
        ...
    },
}

All three top-level keys are optional — every lookup gracefully returns None
if the key or the entry is absent.
"""

import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public API used by query_mapper.py
# ---------------------------------------------------------------------------

def get_column_correction(col_lower: str, learned: dict) -> str | None:
    """
    Return the user-taught column name for `col_lower`, or None if no
    correction has been recorded.

    Args:
        col_lower: the unrecognised column name, already lower-cased.
        learned:   the learned-state dict (may be empty / None).

    Returns:
        corrected column name string, or None.
    """
    if not learned:
        return None
    correction = learned.get("column_corrections", {}).get(col_lower)
    if correction:
        logger.debug("Learned column correction: '%s' → '%s'", col_lower, correction)
    return correction


def get_agg_override(bare_col: str, learned: dict):
    """
    Return the user-taught aggregation override for `bare_col`.

    Returns:
        True  — user explicitly said this column SHOULD be aggregated.
        False — user explicitly said this column must NOT be aggregated.
        None  — no override recorded; fall back to default inference.
    """
    if not learned:
        return None
    override = learned.get("agg_overrides", {}).get(bare_col)
    if override is not None:
        logger.debug("Learned agg override: '%s' → %s", bare_col, override)
    return override


def get_date_format(year_str: str, learned: dict) -> str | None:
    """
    Return a previously stored full-date string for a bare year like "2023",
    or None if nothing has been recorded.

    Args:
        year_str: the raw year string (e.g. "2023").
        learned:  the learned-state dict.

    Returns:
        Formatted date string (e.g. "2023-01-01") or None.
    """
    if not learned:
        return None
    fmt = learned.get("date_formats", {}).get(year_str)
    if fmt:
        logger.debug("Learned date format: '%s' → '%s'", year_str, fmt)
    return fmt


# ---------------------------------------------------------------------------
# Helpers for building / updating the learned dict (optional utilities)
# ---------------------------------------------------------------------------

def make_empty() -> dict:
    """Return a fresh, empty learned-state dict."""
    return {
        "column_corrections": {},
        "agg_overrides":      {},
        "date_formats":       {},
    }


def record_column_correction(col_lower: str, corrected: str, learned: dict) -> None:
    """Persist a user-taught column correction into `learned` in-place."""
    learned.setdefault("column_corrections", {})[col_lower] = corrected
    logger.info("Recorded column correction: '%s' → '%s'", col_lower, corrected)


def record_agg_override(bare_col: str, allow: bool, learned: dict) -> None:
    """Persist a user-taught aggregation override into `learned` in-place."""
    learned.setdefault("agg_overrides", {})[bare_col] = allow
    logger.info("Recorded agg override: '%s' → %s", bare_col, allow)


def record_date_format(year_str: str, full_date: str, learned: dict) -> None:
    """Persist a user-taught date expansion into `learned` in-place."""
    learned.setdefault("date_formats", {})[year_str] = full_date
    logger.info("Recorded date format: '%s' → '%s'", year_str, full_date)