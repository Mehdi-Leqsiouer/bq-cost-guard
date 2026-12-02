from collections.abc import Callable

import sqlglot
from pydantic import BaseModel
from sqlglot import exp
from sqlglot.errors import SqlglotError

MESSAGES = {
    "BQ001": "SELECT * scans every column; list only the columns you need.",
    "BQ002": "ORDER BY without LIMIT in a subquery/CTE is wasted work.",
    "BQ003": "Cross join without a WHERE filter can explode row counts.",
    "BQ004": "Wildcard table without a _TABLE_SUFFIX filter scans every shard.",
    "BQ005": "A CTE referenced more than once may be computed (and its tables scanned) once per reference.",
    "BQ006": "LIMIT does not reduce bytes billed; add a WHERE on a partition column instead.",
    "BQ007": "Named parameters (@x) are not bound in a dry run, so the bytes estimate may be too low.",
    "BQ008": "NOT IN (subquery) returns no rows if the subquery yields a NULL; prefer NOT EXISTS.",
    "BQ009": "A date/time function on a column in WHERE can prevent partition pruning; compare the raw column.",
    "BQ010": "UNION DISTINCT deduplicates every row; use UNION ALL if duplicates cannot occur.",
    "BQ011": "A window with ORDER BY but no PARTITION BY runs on a single worker and can fail on large tables.",
    "BQ012": "A function on a join key can prevent join optimizations; normalize the data upstream.",
    "BQ013": "A correlated subquery in the SELECT list runs once per row; rewrite it as a join.",
}

_TIME_FUNCS = tuple(
    getattr(exp, n) for n in ("Date", "Extract", "DateTrunc", "TimestampTrunc", "DatetimeTrunc") if hasattr(exp, n)
)
_TIME_TYPES = {exp.DataType.Type.DATE, exp.DataType.Type.TIMESTAMP, exp.DataType.Type.DATETIME}
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between)


class Issue(BaseModel):
    rule: str
    message: str


def _from_clause(select: exp.Select) -> exp.From | None:
    return select.args.get("from_") or select.args.get("from")  # key renamed across sqlglot versions


def _is_star(e: exp.Expression) -> bool:
    return isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))


def _is_cross(j: exp.Join) -> bool:
    # `FROM a, b` parses as a join with no kind/condition; correlated UNNEST is legitimate.
    if isinstance(j.this, exp.Unnest):
        return False
    on = j.args.get("on")
    if isinstance(on, exp.Boolean) or (
        isinstance(on, exp.EQ) and isinstance(on.left, exp.Literal) and isinstance(on.right, exp.Literal)
    ):
        return True  # ON TRUE / ON 1=1
    if on or j.args.get("using"):
        return False
    return j.kind == "CROSS" or (not j.kind and not j.side and not j.method)


def _wraps_time_column(node: exp.Expression) -> bool:
    is_time = node.to.this in _TIME_TYPES if isinstance(node, exp.Cast) else isinstance(node, _TIME_FUNCS)
    return is_time and node.find(exp.Column) is not None


def _join_on_function(join: exp.Join) -> bool:
    on = join.args.get("on")
    return on is not None and any(
        isinstance(side, exp.Func) and not isinstance(side, exp.Cast) and side.find(exp.Column)
        for eq in on.find_all(exp.EQ)
        for side in (eq.left, eq.right)
    )


def _has_correlated_subquery(select: exp.Select) -> bool:
    from_ = _from_clause(select)
    sources = ([from_.this] if from_ else []) + [j.this for j in select.args.get("joins") or []]
    outer = {s.alias_or_name for s in sources if isinstance(s, exp.Table)}
    for projection in select.expressions:
        for sub in projection.find_all(exp.Subquery):
            inner = {t.alias_or_name for t in sub.find_all(exp.Table)}
            if any(c.table in outer - inner for c in sub.find_all(exp.Column) if c.table):
                return True
    return False


def _unfiltered_limit(tree: exp.Expression) -> bool:
    from_ = _from_clause(tree) if isinstance(tree, exp.Select) else None
    if not (tree.args.get("limit") and from_ and isinstance(from_.this, exp.Table)):
        return False
    return not any(tree.args.get(k) for k in ("where", "group", "having", "qualify", "order", "joins"))


def _wildcard_without_suffix(tree: exp.Expression) -> bool:
    wildcard = any(t.name.endswith("*") for t in tree.find_all(exp.Table))
    return wildcard and not any(c.name.upper() == "_TABLE_SUFFIX" for c in tree.find_all(exp.Column))


def _reused_cte(tree: exp.Expression) -> bool:
    tables = list(tree.find_all(exp.Table))
    return any(
        len([t for t in tables if t.name == cte.alias and not t.db]) > 1 and cte.this.find(exp.Table)
        for cte in tree.find_all(exp.CTE)
    )


def _breaks_pruning(tree: exp.Expression) -> bool:
    return any(
        _wraps_time_column(n) and isinstance(n.parent, _COMPARISONS)
        for where in tree.find_all(exp.Where)
        for n in where.find_all(exp.Func)
    )


# Checks on one SELECT, applied to every SELECT of the statement.
SELECT_CHECKS: dict[str, Callable[[exp.Select], bool]] = {
    "BQ001": lambda s: any(_is_star(e) for e in s.expressions),
    "BQ002": lambda s: bool(s.args.get("order") and not s.args.get("limit") and s.parent),
    "BQ003": lambda s: not s.args.get("where") and any(_is_cross(j) for j in s.args.get("joins") or []),
    "BQ013": _has_correlated_subquery,
}

# Checks on a whole statement.
TREE_CHECKS: dict[str, Callable[[exp.Expression], bool]] = {
    "BQ004": _wildcard_without_suffix,
    "BQ005": _reused_cte,
    "BQ006": _unfiltered_limit,
    "BQ007": lambda t: t.find(exp.Parameter) is not None,
    "BQ008": lambda t: any(isinstance(n.this, exp.In) and n.this.args.get("query") for n in t.find_all(exp.Not)),
    "BQ009": _breaks_pruning,
    "BQ010": lambda t: any(u.args.get("distinct") for u in t.find_all(exp.Union)),
    "BQ011": lambda t: any(w.args.get("order") and not w.args.get("partition_by") for w in t.find_all(exp.Window)),
    "BQ012": lambda t: any(_join_on_function(j) for j in t.find_all(exp.Join)),
}


def lint(sql: str, ignore: list[str] | None = None) -> list[Issue]:
    """Static FinOps checks. Unparseable SQL yields no issues (the dry run reports syntax errors)."""
    try:
        trees = [t for t in sqlglot.parse(sql, dialect="bigquery") if t]
    except SqlglotError:
        return []
    rules: set[str] = set()
    for tree in trees:
        rules |= {rule for rule, check in TREE_CHECKS.items() if check(tree)}
        for select in tree.find_all(exp.Select):
            rules |= {rule for rule, check in SELECT_CHECKS.items() if check(select)}
    return [Issue(rule=r, message=MESSAGES[r]) for r in sorted(rules - set(ignore or []))]
