# Changelog

All notable changes to this project are documented here.
Format based on [Keep a Changelog](https://keepachangelog.com/), versioning follows [SemVer](https://semver.org/).

## [Unreleased]

## [1.0.2] - 2026-12-18

### Changed
- Renamed GitHub Action display name to `BigQuery FinOps Guard` in `action.yml` for GitHub Marketplace uniqueness.

## [1.0.1] - 2026-12-18

### Changed
- Renamed GitHub Action display name to `BigQuery Cost Guard` in `action.yml`.

## [1.0.0] - 2026-12-18

### Added
- `check` command: BigQuery dry-run cost estimation for `.sql` files, folders, dbt projects (`target/manifest.json`), embedded SQL in `.py` files, and stdin (`check -`), with `--git-diff <base>` and `--skip-estimate`.
- `audit` command: past spend analysis from `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (top query groups, cost by user, triggered FinOps rules).
- 14 FinOps lint rules (`BQ001` through `BQ014`), including `SELECT *`, `ORDER BY` without `LIMIT`, cross/constant joins, unfiltered wildcard tables, multi-referenced CTEs, `LIMIT` without `WHERE`, named parameters, `NOT IN` subqueries, date functions in `WHERE`, `UNION DISTINCT`, unpartitioned windows, functions on join keys, correlated subqueries, and missing partition filters via BigQuery table metadata (`BQ014`).
- Support for both on-demand (`price_per_tib`) and capacity/slots (`pricing_model: slots`) pricing models, plus byte-based thresholds (`warn_bytes_tib` / `fail_bytes_tib`).
- Progressive adoption with baseline support (`--write-baseline`, `--baseline`) and `fail_on_rules` gating.
- `table`, `markdown`, and `json` reporters, `.bqcostguard.yaml` configuration, and GitHub Action for automated pull request cost comments.

[Unreleased]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/Mehdi-Leqsiouer/bq-cost-guard/releases/tag/v1.0.0
