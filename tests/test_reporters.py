import json

from typer.testing import CliRunner

from bq_cost_guard import cli
from bq_cost_guard.bq_estimator import TIB, Estimate
from bq_cost_guard.linter import Issue
from bq_cost_guard.reporters import FileResult, render_json, render_markdown, render_table

RESULTS = [
    FileResult(path="a.sql", bytes_processed=2**30, cost_usd=0.5),
    FileResult(path="b.sql", status="warn", cost_usd=1.5, issues=[Issue(rule="BQ001", message="star")]),
    FileResult(path="c.sql", status="error", error="boom"),
]


def test_markdown():
    md = render_markdown(RESULTS)
    assert "✅" in md and "⚠️" in md and "❌" in md
    assert "**Total estimated cost: $2.0000**" in md
    assert "**BQ001**" in md and "boom" in md


def test_json():
    data = json.loads(render_json(RESULTS))
    assert data["total_cost_usd"] == 2.0 and len(data["files"]) == 3


def test_table():
    assert render_table(RESULTS).row_count == 3


def test_cli_exit_code(mocker, tmp_path):
    (tmp_path / "q.sql").write_text("SELECT a FROM t")
    mocker.patch.object(cli.bigquery, "Client")
    mocker.patch.object(cli, "PartitionChecker").return_value.check.return_value = []
    mock_est = mocker.patch.object(cli, "estimate")
    runner = CliRunner()

    mock_est.return_value = Estimate(bytes_processed=TIB, cost_usd=6.25)
    assert runner.invoke(cli.app, ["check", str(tmp_path), "--format", "json"]).exit_code == 0

    mock_est.return_value = Estimate(bytes_processed=2 * TIB, cost_usd=12.5)
    assert runner.invoke(cli.app, ["check", str(tmp_path), "--format", "json"]).exit_code == 1


def test_cli_exit_2_on_estimation_error(mocker, tmp_path):
    (tmp_path / "q.sql").write_text("SELECT a FROM t")
    mocker.patch.object(cli.bigquery, "Client", side_effect=OSError("no project"))
    assert CliRunner().invoke(cli.app, ["check", str(tmp_path), "--format", "json"]).exit_code == 2


def test_check_slots_mode_has_no_dollar_cost_and_uses_byte_thresholds(mocker, tmp_path):
    (tmp_path / "q.sql").write_text("SELECT a FROM t")
    (tmp_path / "c.yaml").write_text("pricing_model: slots\nprice_per_slot_hour: 0.06\nfail_bytes_tib: 1\n")
    mocker.patch.object(cli.bigquery, "Client")
    mocker.patch.object(cli, "PartitionChecker").return_value.check.return_value = []
    mock_est = mocker.patch.object(cli, "estimate")
    args = ["check", str(tmp_path), "--config", str(tmp_path / "c.yaml"), "--format", "json"]

    mock_est.return_value = Estimate(bytes_processed=TIB // 2, cost_usd=3.0)
    ok = CliRunner().invoke(cli.app, args)
    assert ok.exit_code == 0
    assert json.loads(ok.stdout)["total_cost_usd"] is None

    mock_est.return_value = Estimate(bytes_processed=2 * TIB, cost_usd=12.5)
    assert CliRunner().invoke(cli.app, args).exit_code == 1


def test_total_line():
    assert render_markdown([FileResult(path="a.sql", bytes_processed=2**30)]).count("Total processed: 1.0 GiB") == 1
    assert "Total" not in render_markdown([FileResult(path="a.sql")])
