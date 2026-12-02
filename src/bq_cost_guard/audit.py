import re

from google.cloud import bigquery
from pydantic import BaseModel
from rich.table import Table

from .bq_estimator import TIB
from .linter import Issue, lint
from .reporters import human_bytes

REGION_RE = re.compile(r"^[a-z]+(-[a-z0-9]+)*$")

# Parent SCRIPT jobs already include the bytes of their child jobs, so they are excluded to avoid double counting.
_FROM_WHERE = """
FROM `region-{region}`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @days DAY)
  AND job_type = 'QUERY'
  AND state = 'DONE'
  AND error_result IS NULL
  AND IFNULL(statement_type, '') != 'SCRIPT'
  AND total_bytes_billed > 0
"""

_TOP_QUERIES = (
    """
SELECT
  query_info.query_hashes.normalized_literals AS query_hash,
  ANY_VALUE(query) AS sample_query,
  COUNT(*) AS runs,
  SUM(total_bytes_billed) AS bytes_billed
"""
    + _FROM_WHERE
    + """
GROUP BY query_hash
ORDER BY bytes_billed DESC
LIMIT @top
"""
)

_BY_USER = (
    """
SELECT
  user_email,
  COUNT(*) AS runs,
  SUM(total_bytes_billed) AS bytes_billed
"""
    + _FROM_WHERE
    + """
GROUP BY user_email
ORDER BY bytes_billed DESC
"""
)


class QueryGroup(BaseModel):
    sample_query: str
    runs: int
    bytes_billed: int
    cost_usd: float
    issues: list[Issue] = []


class UserCost(BaseModel):
    user: str
    runs: int
    bytes_billed: int
    cost_usd: float


class Audit(BaseModel):
    project: str
    region: str
    days: int
    total_cost_usd: float
    top_queries: list[QueryGroup]
    by_user: list[UserCost]


def _cost(n: int, price_per_tib: float) -> float:
    return n / TIB * price_per_tib


def _run(client: bigquery.Client, sql: str, days: int, top: int) -> list:
    params = [
        bigquery.ScalarQueryParameter("days", "INT64", days),
        bigquery.ScalarQueryParameter("top", "INT64", top),
    ]
    config = bigquery.QueryJobConfig(query_parameters=params)
    return list(client.query(sql, job_config=config).result())


def fetch_audit(
    client: bigquery.Client, region: str, days: int, top: int, price_per_tib: float, ignore: list[str]
) -> Audit:
    """Aggregate billed query bytes from INFORMATION_SCHEMA.JOBS. Raises GoogleAPICallError on access errors."""
    if not REGION_RE.match(region):
        raise ValueError(f"Invalid region: {region!r}")
    top_rows = _run(client, _TOP_QUERIES.format(region=region), days, top)
    user_rows = _run(client, _BY_USER.format(region=region), days, top)
    by_user = [
        UserCost(
            user=r["user_email"] or "unknown",
            runs=r["runs"],
            bytes_billed=r["bytes_billed"],
            cost_usd=_cost(r["bytes_billed"], price_per_tib),
        )
        for r in user_rows
    ]
    top_queries = [
        QueryGroup(
            sample_query=r["sample_query"],
            runs=r["runs"],
            bytes_billed=r["bytes_billed"],
            cost_usd=_cost(r["bytes_billed"], price_per_tib),
            issues=lint(r["sample_query"], ignore),
        )
        for r in top_rows
    ]
    return Audit(
        project=client.project,
        region=region,
        days=days,
        total_cost_usd=sum(u.cost_usd for u in by_user),
        top_queries=top_queries,
        by_user=by_user,
    )


def _snippet(sql: str, width: int = 100) -> str:
    return " ".join(sql.split())[:width].replace("|", "\\|").replace("`", "'")


def render_table(audit: Audit) -> list[Table]:
    queries = Table(title=f"Top queries ({audit.days}d) - total {audit.total_cost_usd:,.2f} USD")
    for col in ("Cost", "Billed", "Runs", "Query", "Rules"):
        queries.add_column(col)
    for q in audit.top_queries:
        rules = ", ".join(i.rule for i in q.issues)
        queries.add_row(
            f"${q.cost_usd:,.2f}", human_bytes(q.bytes_billed), str(q.runs), _snippet(q.sample_query), rules
        )
    users = Table(title="Cost by user")
    for col in ("User", "Cost", "Billed", "Runs"):
        users.add_column(col)
    for u in audit.by_user:
        users.add_row(u.user, f"${u.cost_usd:,.2f}", human_bytes(u.bytes_billed), str(u.runs))
    return [queries, users]


def render_markdown(audit: Audit) -> str:
    lines = [
        f"## BigQuery cost audit: `{audit.project}` ({audit.region}, last {audit.days} days)",
        "",
        f"**Total billed (on-demand estimate): ${audit.total_cost_usd:,.2f}**",
        "",
        "### Top queries",
        "",
        "| Cost | Billed | Runs | Query | Rules |",
        "|---|---|---|---|---|",
    ]
    for q in audit.top_queries:
        rules = ", ".join(i.rule for i in q.issues)
        lines.append(
            f"| ${q.cost_usd:,.2f} | {human_bytes(q.bytes_billed)} | {q.runs} "
            f"| `{_snippet(q.sample_query)}` | {rules} |"
        )
    lines += ["", "### Cost by user", "", "| User | Cost | Billed | Runs |", "|---|---|---|---|"]
    lines += [f"| {u.user} | ${u.cost_usd:,.2f} | {human_bytes(u.bytes_billed)} | {u.runs} |" for u in audit.by_user]
    return "\n".join(lines) + "\n"
