"""AST-level SQL governance with sqlglot: read-only, allow-listed tables, row limits, PHI approval."""

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

# Tables that hold patient-level rows. Reading them without aggregation needs a human sign-off.
ROW_LEVEL_TABLES = frozenset({"cases"})
_FORBIDDEN = tuple(
    getattr(exp, name)
    for name in ("Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter", "Command", "Pragma", "Attach")
    if hasattr(exp, name)
)


class UnsafeSQLError(ValueError):
    """Raised when generated SQL breaks a governance rule. The message is fed back to the agents."""


@dataclass(frozen=True)
class GuardResult:
    sql: str
    tables: frozenset[str]
    needs_approval: bool
    reason: str | None = None


def clean_sql(raw: str) -> str:
    sql = re.sub(r"^```(?:sql)?|```$", "", raw.strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
    return sql.rstrip(";").strip()


def validate_sql(raw: str, allowed_tables: list[str] | set[str], max_rows: int = 200) -> GuardResult:
    sql = clean_sql(raw)
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except sqlglot.errors.ParseError as err:
        raise UnsafeSQLError(f"SQL does not parse: {err}") from err
    if len(statements) != 1:
        raise UnsafeSQLError("Exactly one SQL statement is allowed.")

    tree = statements[0]
    if not isinstance(tree, exp.Query) or tree.find(*_FORBIDDEN):
        raise UnsafeSQLError("Only read-only SELECT queries are allowed.")

    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables = {t.name.lower() for t in tree.find_all(exp.Table)} - ctes
    allowed = {t.lower() for t in allowed_tables}
    if not tables:
        raise UnsafeSQLError("The query must read from at least one table.")
    if unknown := tables - allowed:
        raise UnsafeSQLError(f"Unknown tables: {sorted(unknown)}. Allowed: {sorted(allowed)}.")

    if tree.args.get("limit") is None:
        tree = tree.limit(max_rows)

    aggregated = isinstance(tree, exp.Select) and (
        tree.args.get("group") is not None or any(e.find(exp.AggFunc) for e in tree.expressions)
    )
    needs_approval = bool(tables & ROW_LEVEL_TABLES) and not aggregated
    reason = "Returns patient-level rows (no aggregation); requires human approval." if needs_approval else None
    return GuardResult(tree.sql(dialect="sqlite"), frozenset(tables), needs_approval, reason)
