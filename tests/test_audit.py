import json

import pytest
from google.api_core.exceptions import Forbidden
from typer.testing import CliRunner

from bq_cost_guard import cli
from bq_cost_guard.audit import fetch_audit, render_markdown
from bq_cost_guard.bq_estimator import TIB

TOP = [{"query_hash": "h", "sample_query": "SELECT * FROM `p.d.t`", "runs": 40, "bytes_billed": TIB}]
USERS = [
    {"user_email": "a@x.com", "runs": 30, "bytes_billed": TIB // 2},
    {"user_email": None, "runs": 10, "bytes_billed": TIB // 2},
]


def fake_client(mocker):
    client = mocker.Mock(project="proj")
    client.query.return_value.result.side_effect = [TOP, USERS]
    return client


def test_fetch_audit(mocker):
    audit = fetch_audit(fake_client(mocker), "eu", 30, 20, 6.25, [])
    assert audit.total_cost_usd == 6.25
    assert audit.top_queries[0].cost_usd == 6.25
    assert [i.rule for i in audit.top_queries[0].issues] == ["BQ001"]
    assert audit.by_user[1].user == "unknown"


def test_fetch_audit_rejects_bad_region(mocker):
    with pytest.raises(ValueError):
        fetch_audit(fake_client(mocker), "eu`; DROP", 30, 20, 6.25, [])


def test_markdown(mocker):
    md = render_markdown(fetch_audit(fake_client(mocker), "eu", 30, 20, 6.25, []))
    assert "**Total billed (on-demand estimate): $6.25**" in md and "BQ001" in md and "a@x.com" in md


def test_cli_audit_json(mocker):
    mocker.patch.object(cli.bigquery, "Client", return_value=fake_client(mocker))
    result = CliRunner().invoke(cli.app, ["audit", "--region", "eu", "--format", "json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["total_cost_usd"] == 6.25


def test_cli_audit_permission_error_exits_2(mocker):
    client = mocker.Mock(project="proj")
    client.query.side_effect = Forbidden("Access Denied: bigquery.jobs.listAll")
    mocker.patch.object(cli.bigquery, "Client", return_value=client)
    result = CliRunner().invoke(cli.app, ["audit"])
    assert result.exit_code == 2 and "listAll" in result.output
