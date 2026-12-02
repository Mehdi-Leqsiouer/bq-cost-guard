from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import GoogleAuthError
from google.cloud import bigquery
from rich.console import Console

from . import audit as audit_mod
from . import reporters
from .audit import fetch_audit
from .bq_estimator import estimate
from .config import Config, load_config
from .dbt_parser import compiled_models, is_dbt_project
from .git_utils import changed_files
from .linter import lint
from .python_sql import SKIP_DIRS, Source, python_sources

app = typer.Typer(add_completion=False, help="Estimate BigQuery cost and lint SQL anti-patterns.")


class Format(StrEnum):
    table = "table"
    markdown = "markdown"
    json = "json"


def _rel(p: Path, root: Path) -> str:
    return str(p.relative_to(root)) if p.is_relative_to(root) else str(p)


def _not_skipped(paths) -> list[Path]:
    return sorted(p for p in paths if not SKIP_DIRS & set(p.parts))


def collect(path: Path, git_diff: str | None, python: bool = True) -> list[Source]:
    """SQL to analyze: .sql files, dbt compiled models and (optionally) SQL strings in .py files."""
    if path.is_file():
        return python_sources(path, str(path)) if path.suffix == ".py" else [Source(str(path), path.read_text())]
    root = path.resolve()
    changed = changed_files(git_diff, path) if git_diff else None
    dbt = is_dbt_project(path)
    files = (
        compiled_models(path) if dbt else {p.resolve(): p for p in _not_skipped(path.rglob("*.sql"))}
    )  # {source: sql}
    sources = [
        Source(_rel(src, root), sql.read_text())
        for src, sql in sorted(files.items())
        if changed is None or src in changed
    ]
    if python and not dbt:
        for py in _not_skipped(path.rglob("*.py")):
            if changed is None or py.resolve() in changed:
                sources += python_sources(py, _rel(py.resolve(), root))
    return sources


def classify(r: reporters.FileResult, cfg: Config) -> reporters.Status:
    if r.error:
        return "error"
    if r.cost_usd is not None and r.cost_usd > cfg.fail_cost_usd:
        return "fail"
    if r.issues or (r.cost_usd is not None and r.cost_usd > cfg.warn_cost_usd):
        return "warn"
    return "ok"


def make_client(project: str | None) -> tuple[bigquery.Client | None, str | None]:
    try:
        return bigquery.Client(project=project), None
    except (GoogleAuthError, OSError) as e:
        return None, f"GCP client init failed: {e}"


@app.command()
def audit(
    project: Annotated[str | None, typer.Option(help="GCP project to audit")] = None,
    region: Annotated[str, typer.Option(help="BigQuery region of the jobs, e.g. us, eu, europe-west1")] = "us",
    days: Annotated[int, typer.Option(min=1, max=180, help="Look-back window in days")] = 30,
    top: Annotated[int, typer.Option(min=1, max=200, help="Number of top queries")] = 20,
    fmt: Annotated[Format, typer.Option("--format", help="Output format")] = Format.table,
    config: Annotated[Path | None, typer.Option(help="Path to .bqcostguard.yaml")] = None,
) -> None:
    """Audit past spend from INFORMATION_SCHEMA.JOBS (needs roles/bigquery.resourceViewer)."""
    cfg = load_config(config)
    client, error = make_client(project)
    if client:
        try:
            report = fetch_audit(client, region, days, top, cfg.price_per_tib, cfg.ignore_rules)
        except (GoogleAPICallError, ValueError) as e:
            error = getattr(e, "message", None) or str(e)
    if error:
        typer.echo(error, err=True)
        raise typer.Exit(2)
    match fmt:
        case Format.table:
            for table in audit_mod.render_table(report):
                Console().print(table)
        case Format.markdown:
            typer.echo(audit_mod.render_markdown(report))
        case Format.json:
            typer.echo(report.model_dump_json(indent=2))


@app.command()
def check(
    path: Annotated[Path, typer.Argument(exists=True, help=".sql file, folder or dbt project")],
    fmt: Annotated[Format, typer.Option("--format", help="Output format")] = Format.table,
    git_diff: Annotated[str | None, typer.Option(help="Only analyze files changed vs this base branch")] = None,
    config: Annotated[Path | None, typer.Option(help="Path to .bqcostguard.yaml")] = None,
    project: Annotated[str | None, typer.Option(help="GCP project for the dry run")] = None,
    skip_estimate: Annotated[bool, typer.Option(help="Lint only, no BigQuery call")] = False,
    python: Annotated[bool, typer.Option(help="Also analyze SQL strings found in .py files")] = True,
) -> None:
    """Dry-run and lint SQL files before merge."""
    cfg = load_config(config)
    client, auth_error = (None, None) if skip_estimate else make_client(project)

    results = []
    for source in collect(path, git_diff, python):
        r = reporters.FileResult(
            path=source.name,
            issues=lint(source.sql, cfg.ignore_rules),
            error=None if source.dynamic else auth_error,
        )
        if client and not source.dynamic:
            est = estimate(client, source.sql, cfg.price_per_tib)
            r.bytes_processed, r.cost_usd, r.error = est.bytes_processed, est.cost_usd, est.error
        r.status = classify(r, cfg)
        results.append(r)

    match fmt:
        case Format.table:
            Console().print(reporters.render_table(results))
        case Format.markdown:
            typer.echo(reporters.render_markdown(results))
        case Format.json:
            typer.echo(reporters.render_json(results))
    # 1 = cost threshold exceeded, 2 = estimation error (auth/syntax/project), 0 = ok
    statuses = {r.status for r in results}
    raise typer.Exit(1 if "fail" in statuses else 2 if "error" in statuses else 0)
