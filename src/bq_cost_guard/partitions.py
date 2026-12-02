import sqlglot
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .linter import Issue

RULE = "BQ014"
INGESTION_TIME_COLUMNS = frozenset({"_partitiontime", "_partitiondate"})


class PartitionChecker:
    """Flags partitioned tables queried without any filter on their partition column (BQ014).

    Reads table metadata (bigquery.tables.get, free). Tables it cannot read (permissions, views, unknown dataset)
    are skipped silently, so the rule only fires when it is sure.
    """

    def __init__(self, client: bigquery.Client) -> None:
        self._client = client
        self._cache: dict[str, frozenset[str] | None] = {}

    def _partition_columns(self, ref: str) -> frozenset[str] | None:
        if ref not in self._cache:
            try:
                table = self._client.get_table(ref)
            except GoogleAPICallError:
                self._cache[ref] = None
            else:
                self._cache[ref] = _columns_of(table)
        return self._cache[ref]

    def check(self, sql: str, ignore: list[str] | None = None) -> list[Issue]:
        if RULE in (ignore or []):
            return []
        try:
            trees = [t for t in sqlglot.parse(sql, dialect="bigquery") if t]
        except SqlglotError:
            return []
        issues: dict[str, Issue] = {}
        for tree in trees:
            # ponytail: any filter on the column name counts, whatever the table alias; a join of two tables sharing
            # the partition column name and filtering only one of them is missed. Qualifier matching if it bites.
            filtered = _filtered_columns(tree)
            for table in tree.find_all(exp.Table):
                ref = self._ref(table)
                columns = self._partition_columns(ref) if ref else None
                if columns and not columns & filtered:
                    issues[ref] = Issue(rule=RULE, message=_message(ref, columns))
        return list(issues.values())

    def _ref(self, table: exp.Table) -> str | None:
        # Without a dataset the name is a CTE or relies on a default dataset: cannot be resolved.
        if not table.db or table.name.endswith("*") or "INFORMATION_SCHEMA" in f"{table.db}.{table.name}".upper():
            return None
        return f"{table.catalog or self._client.project}.{table.db}.{table.name}"


def _columns_of(table: bigquery.Table) -> frozenset[str] | None:
    if table.time_partitioning:
        field = table.time_partitioning.field
        return frozenset({field.lower()}) if field else INGESTION_TIME_COLUMNS
    if table.range_partitioning:
        return frozenset({table.range_partitioning.field.lower()})
    return None


def _filtered_columns(tree: exp.Expression) -> set[str]:
    clauses = [*tree.find_all(exp.Where), *tree.find_all(exp.Qualify)]
    clauses += [j.args["on"] for j in tree.find_all(exp.Join) if j.args.get("on")]
    return {c.name.lower() for clause in clauses for c in clause.find_all(exp.Column)}


def _message(ref: str, columns: frozenset[str]) -> str:
    column = "/".join(sorted(columns)) if columns != INGESTION_TIME_COLUMNS else "_PARTITIONTIME"
    return f"`{ref}` is partitioned on `{column}` but the query has no filter on it: every partition is scanned."
