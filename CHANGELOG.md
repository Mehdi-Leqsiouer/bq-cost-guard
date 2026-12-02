# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/), versioning follows [SemVer](https://semver.org/)
(breaking changes may happen in 0.x minor releases).

## [Unreleased]

## [0.7.0] - 2026-12-02

### Added
- `check -` reads SQL from stdin (reported as `<stdin>`), for SQL generated at runtime by an ORM or query builder.
  README recipes for SQLAlchemy and Ibis.

### Changed
- SQL strings in Python are now also detected in lowercase, when they parse as SQL and show some structure
  (qualified table, `WHERE`, `JOIN`, `GROUP BY`, `ORDER BY`, `LIMIT` or `@param`). Previously only uppercase
  `SELECT`/`WITH` was detected, which silently skipped lowercase SQL.

## [0.6.0] - 2026-12-02

### Added
- `BQ014`: a partitioned table queried without any filter on its partition column. Reads table metadata
  (`bigquery.tables.get`) in `check` and `audit`; tables it cannot read, views and wildcard tables are skipped.
- Baseline for adopting the tool on an existing project: `check --write-baseline <file>` records the current issues,
  `check --baseline <file>` (and the `baseline` action input) hides them so only new ones are reported.
- `fail_on_rules` config key: rules that fail the check (exit code 1) instead of only warning.

## [0.5.0] - 2026-12-02

### Added
- Capacity pricing: `pricing_model: slots` with `price_per_slot_hour`. `audit` prices queries from their real slot time
  (new "Slot h" column); `check` shows bytes only, since a dry run cannot predict slot time.
- Byte-based thresholds `warn_bytes_tib` / `fail_bytes_tib`, usable with both pricing models.
- An invalid `.bqcostguard.yaml` now exits with code 2 and a readable message instead of a traceback.

### Changed
- Report totals show `Total processed: ...` when no dollar figure exists, and nothing for lint-only runs
  (previously `$0.0000`). `total_cost_usd` is `null` in JSON in that case.

## [0.4.0] - 2026-12-02

### Added
- Rules `BQ008` (`NOT IN` subquery), `BQ009` (date/time function on a column in `WHERE`), `BQ010` (`UNION DISTINCT`),
  `BQ011` (window without `PARTITION BY`), `BQ012` (function on a join key) and `BQ013` (correlated subquery in the
  `SELECT` list).
- Demo GIF in the README (`docs/demo.tape`, regenerate with `vhs`).

### Changed
- `BQ003` also flags joins on a constant condition (`ON 1 = 1`, `ON TRUE`).

## [0.3.0] - 2026-12-02

### Added
- `check` now also analyzes SQL strings embedded in Python files (`--no-python` to disable). Uppercase
  `SELECT`/`WITH ... FROM` literals are detected; f-strings with interpolated values are linted but not dry-run.
- `BQ007`: warns when a query uses named parameters (`@x`), because a dry run cannot bind them and may
  underestimate the bytes processed.
- GitHub Action input `skip_estimate` for a lint-only run without GCP credentials.
- End-to-end workflow testing the GitHub Action on pull requests.

## [0.2.0] - 2026-12-02

### Added
- `audit` command: reports past spend from `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (top query groups, cost by user,
  lint rules triggered by the costliest queries).
- Rules `BQ004` (wildcard table without `_TABLE_SUFFIX` filter), `BQ005` (CTE referenced more than once) and
  `BQ006` (`LIMIT` without `WHERE`).
- Exit code `2` when an estimation fails (auth, syntax, missing project).
- Security policy and contributing guide.

### Changed
- **Breaking:** the CLI now has subcommands. `bq-cost-guard <path>` becomes `bq-cost-guard check <path>`.
- API error messages are shortened to their first line.

### Fixed
- A missing GCP project no longer crashes the CLI.

## [0.1.0] - 2026-11-20

### Added
- `check` command: BigQuery dry-run cost estimate, with rules `BQ001` (`SELECT *`), `BQ002` (`ORDER BY` without
  `LIMIT` in a subquery/CTE) and `BQ003` (cross join without filter).
- Input as a `.sql` file, a folder or a dbt project (`target/manifest.json`), and `--git-diff <base>`.
- `table`, `markdown` and `json` output, `.bqcostguard.yaml` thresholds and exit code `1` above `fail_cost_usd`.
- GitHub Action posting the report as a pull request comment, PyPI publishing and GitHub Releases.

[Unreleased]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/releases/tag/v0.1.0
