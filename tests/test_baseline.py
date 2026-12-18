import json

import pytest
from typer.testing import CliRunner

from bq_cost_guard import baseline, cli
from bq_cost_guard.linter import Issue
from bq_cost_guard.reporters import FileResult


def result(path, *rules):
    return FileResult(path=path, issues=[Issue(rule=r, message="m") for r in rules])


def test_apply_hides_known_issues_up_to_the_recorded_count():
    accepted = {"a.sql": {"BQ001": 1}, "app.py": {"BQ007": 2}}
    results = [
        result("a.sql", "BQ001", "BQ001", "BQ002"),
        result("app.py:10", "BQ007"),
        result("app.py:99", "BQ007"),
        result("app.py:120", "BQ007"),
        result("new.sql", "BQ001"),
    ]
    hidden = baseline.apply(results, accepted)
    assert hidden == 3
    assert [i.rule for i in results[0].issues] == ["BQ001", "BQ002"]
    assert results[1].issues == []
    assert results[2].issues == []
    assert len(results[3].issues) == 1
    assert len(results[4].issues) == 1


def test_write_then_load_roundtrip(tmp_path):
    file = tmp_path / "b.json"
    assert baseline.write([result("a.sql", "BQ001", "BQ001"), result("app.py:3", "BQ007")], file) == 3
    assert baseline.load(file) == {"a.sql": {"BQ001": 2}, "app.py": {"BQ007": 1}}


def test_unsupported_version(tmp_path):
    file = tmp_path / "b.json"
    file.write_text(json.dumps({"version": 99, "issues": {}}))
    with pytest.raises(ValueError, match="version"):
        baseline.load(file)


def test_cli_baseline_workflow(tmp_path):
    sql = tmp_path / "q.sql"
    sql.write_text("SELECT * FROM t")
    base = tmp_path / "baseline.json"
    run = CliRunner()
    cfg = tmp_path / "c.yaml"
    cfg.write_text("fail_on_rules: [BQ001]\n")
    args = ["check", str(tmp_path), "--skip-estimate", "--config", str(cfg), "--format", "json"]

    assert run.invoke(cli.app, args).exit_code == 1  # BQ001 is configured to fail

    written = run.invoke(cli.app, [*args, "--write-baseline", str(base)])
    assert written.exit_code == 0
    assert baseline.load(base) == {"q.sql": {"BQ001": 1}}

    known = run.invoke(cli.app, [*args, "--baseline", str(base)])
    assert known.exit_code == 0

    (tmp_path / "new.sql").write_text("SELECT * FROM u")  # a new file with a violation is not covered
    worse = run.invoke(cli.app, [*args, "--baseline", str(base)])
    assert worse.exit_code == 1


def test_cli_invalid_baseline_exits_2(tmp_path):
    (tmp_path / "q.sql").write_text("SELECT 1")
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    result_ = CliRunner().invoke(cli.app, ["check", str(tmp_path), "--skip-estimate", "--baseline", str(bad)])
    assert result_.exit_code == 2
