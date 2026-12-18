import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import GoogleAuthError
from google.cloud import bigquery
from pydantic import ValidationError
from rich.console import Console

from . import audit as audit_mod
from . import baseline as baseline_mod
from . import reporters
from .audit import fetch_audit
from .bq_estimator import TIB, estimate
from .config import Config, load_config
from .dbt_parser import compiled_models, is_dbt_project
from .git_utils import changed_files
from .linter import lint
from .partitions import PartitionChecker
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
    if str(path) == "-":
        return [Source("<stdin>", sys.stdin.read())]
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


def _exceeds(r: reporters.FileResult, cost_limit: float, tib_limit: float | None) -> bool:
    if r.cost_usd is not None and r.cost_usd > cost_limit:
        return True
    return tib_limit is not None and r.bytes_processed is not None and r.bytes_processed / TIB > tib_limit


def classify(r: reporters.FileResult, cfg: Config) -> reporters.Status:
    if r.error:
        return "error"
    if _exceeds(r, cfg.fail_cost_usd, cfg.fail_bytes_tib) or any(i.rule in cfg.fail_on_rules for i in r.issues):
        return "fail"
    if r.issues or _exceeds(r, cfg.warn_cost_usd, cfg.warn_bytes_tib):
        return "warn"
    return "ok"


def _load_config(path: Path | None) -> Config:
    try:
        return load_config(path)
    except ValidationError as e:
        typer.echo(f"Invalid configuration: {e}", err=True)
        raise typer.Exit(2) from e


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
    cfg = _load_config(config)
    client, error = make_client(project)
    if client:
        try:
            report = fetch_audit(client, region, days, top, cfg)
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


def _analyze(
    source: Source,
    cfg: Config,
    client: bigquery.Client | None,
    checker: PartitionChecker | None,
    auth_error: str | None,
) -> reporters.FileResult:
    r = reporters.FileResult(
        path=source.name,
        issues=lint(source.sql, cfg.ignore_rules),
        error=None if source.dynamic else auth_error,
    )
    if client and checker and not source.dynamic:
        r.issues += checker.check(source.sql, cfg.ignore_rules)
        est = estimate(client, source.sql, cfg.price_per_tib)
        # Capacity pricing bills slot time, which a dry run cannot predict: keep bytes, no dollar figure.
        cost = None if cfg.pricing_model == "slots" else est.cost_usd
        r.bytes_processed, r.cost_usd, r.error = est.bytes_processed, cost, est.error
    return r


@app.command()
def check(
    path: Annotated[Path, typer.Argument(help=".sql file, folder, dbt project, or - for stdin")],
    fmt: Annotated[Format, typer.Option("--format", help="Output format")] = Format.table,
    git_diff: Annotated[str | None, typer.Option(help="Only analyze files changed vs this base branch")] = None,
    config: Annotated[Path | None, typer.Option(help="Path to .bqcostguard.yaml")] = None,
    project: Annotated[str | None, typer.Option(help="GCP project for the dry run")] = None,
    skip_estimate: Annotated[bool, typer.Option(help="Lint only, no BigQuery call")] = False,
    python: Annotated[bool, typer.Option(help="Also analyze SQL strings found in .py files")] = True,
    baseline_file: Annotated[
        Path | None,
        typer.Option("--baseline", exists=True, dir_okay=False, help="Hide the known issues recorded in this file"),
    ] = None,
    write_baseline: Annotated[
        Path | None, typer.Option(help="Record the current issues in this file and exit 0 (use the same options as CI)")
    ] = None,
) -> None:
    """Dry-run and lint SQL files before merge."""
    if str(path) != "-" and not path.exists():
        raise typer.BadParameter(f"path '{path}' does not exist", param_hint="path")
    cfg = _load_config(config)
    client, auth_error = (None, None) if skip_estimate else make_client(project)
    checker = PartitionChecker(client) if client else None
    results = [_analyze(s, cfg, client, checker, auth_error) for s in collect(path, git_diff, python)]

    if write_baseline:
        count = baseline_mod.write(results, write_baseline)
        typer.echo(f"Baseline written to {write_baseline}: {count} known issues.", err=True)
        raise typer.Exit(0)
    if baseline_file:
        try:
            hidden = baseline_mod.apply(results, baseline_mod.load(baseline_file))
        except ValueError as e:
            typer.echo(f"Invalid baseline: {e}", err=True)
            raise typer.Exit(2) from e
        if hidden:
            typer.echo(f"Baseline: {hidden} known issues hidden.", err=True)
    for r in results:
        r.status = classify(r, cfg)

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
