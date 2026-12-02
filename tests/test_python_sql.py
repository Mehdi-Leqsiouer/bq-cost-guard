from typer.testing import CliRunner

from bq_cost_guard import cli
from bq_cost_guard.bq_estimator import Estimate
from bq_cost_guard.python_sql import python_sources

CODE = '''
import logging

STATIC = "SELECT id FROM `p.d.users` WHERE id = 1"
TABLE = "t"
DYNAMIC = f"""
    SELECT * FROM `{TABLE}`
    WHERE x = @x
"""
logging.info("select a thing from the user")
NOT_SQL = "hello world"
'''


def test_python_sources(tmp_path):
    f = tmp_path / "app.py"
    f.write_text(CODE)
    found = {s.name: s for s in python_sources(f, "app.py")}
    assert set(found) == {"app.py:4", "app.py:6"}
    assert found["app.py:4"].dynamic is False
    assert found["app.py:6"].dynamic is True and "FROM `placeholder`" in found["app.py:6"].sql


def test_syntax_error_is_skipped(tmp_path):
    f = tmp_path / "broken.py"
    f.write_text("def (:")
    assert python_sources(f, "broken.py") == []


def test_cli_lints_python_and_dry_runs_only_static_sql(mocker, tmp_path):
    (tmp_path / "app.py").write_text(CODE)
    mocker.patch.object(cli.bigquery, "Client")
    mocker.patch.object(cli, "PartitionChecker").return_value.check.return_value = []
    mock_est = mocker.patch.object(cli, "estimate", return_value=Estimate(bytes_processed=0, cost_usd=0.0))
    result = CliRunner().invoke(cli.app, ["check", str(tmp_path), "--format", "json"])
    assert result.exit_code == 0
    assert mock_est.call_count == 1
    assert "BQ001" in result.stdout and "BQ007" in result.stdout


def test_no_python_flag(tmp_path):
    (tmp_path / "app.py").write_text(CODE)
    result = CliRunner().invoke(cli.app, ["check", str(tmp_path), "--skip-estimate", "--no-python", "--format", "json"])
    assert '"files": []' in result.stdout
