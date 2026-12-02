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


LOWERCASE_CODE = '''
logging.info("select a thing from the user")
LOWER = "select id from `p.d.users` where id = 1"
PARAMS = "select id from users where id = @id"
ORM_LIKE = """
    select a.id from p.d.a as a
    join p.d.b as b on a.id = b.id
"""
SHORT = "select id from users"
PROSE = "with all due respect, take this from me"
'''


def test_lowercase_sql_needs_structure(tmp_path):
    f = tmp_path / "svc.py"
    f.write_text(LOWERCASE_CODE)
    names = [s.name for s in python_sources(f, "svc.py")]
    assert names == ["svc.py:3", "svc.py:4", "svc.py:5"]


def test_cli_reads_sql_from_stdin():
    result = CliRunner().invoke(
        cli.app, ["check", "-", "--skip-estimate", "--format", "json"], input="SELECT * FROM `p.d.t`"
    )
    assert result.exit_code == 0
    assert '"path": "<stdin>"' in result.stdout
    assert "BQ001" in result.stdout
