import json

import pytest
from google.api_core.exceptions import Forbidden, NotFound
from pydantic import ValidationError
from typer.testing import CliRunner

from bq_cost_guard import cli
from bq_cost_guard.audit import SLOT_MS_PER_HOUR, fetch_audit, render_markdown
from bq_cost_guard.bq_estimator import TIB
from bq_cost_guard.config import Config

TOP = [
    {
        "query_hash": "h",
        "sample_query": "SELECT * FROM `p.d.t`",
        "runs": 40,
        "bytes_billed": TIB,
        "slot_ms": 10 * SLOT_MS_PER_HOUR,
    }
]
USERS = [
    {"user_email": "a@x.com", "runs": 30, "bytes_billed": TIB // 2, "slot_ms": 5 * SLOT_MS_PER_HOUR},
    {"user_email": None, "runs": 10, "bytes_billed": TIB // 2, "slot_ms": 5 * SLOT_MS_PER_HOUR},
]
SLOTS = Config(pricing_model="slots", price_per_slot_hour=0.06)


def fake_client(mocker):
    client = mocker.Mock(project="proj")
    client.query.return_value.result.side_effect = [TOP, USERS]
    client.get_table.side_effect = NotFound("no metadata in this test")
    return client


def test_fetch_audit(mocker):
    audit = fetch_audit(fake_client(mocker), "eu", 30, 20, Config())
    assert audit.total_cost_usd == 6.25
    assert audit.top_queries[0].cost_usd == 6.25
    assert [i.rule for i in audit.top_queries[0].issues] == ["BQ001"]
    assert audit.by_user[1].user == "unknown"


def test_fetch_audit_slots_pricing_uses_slot_time(mocker):
    client = fake_client(mocker)
    audit = fetch_audit(client, "eu", 30, 20, SLOTS)
    assert audit.top_queries[0].cost_usd == pytest.approx(0.6)
    assert audit.total_cost_usd == pytest.approx(0.6)
    assert audit.pricing_model == "slots"
    assert "total_slot_ms > 0" in client.query.call_args_list[0].args[0]


def test_fetch_audit_rejects_bad_region(mocker):
    with pytest.raises(ValueError):
        fetch_audit(fake_client(mocker), "eu`; DROP", 30, 20, Config())


def test_markdown(mocker):
    md = render_markdown(fetch_audit(fake_client(mocker), "eu", 30, 20, Config()))
    assert "**Total (on-demand estimate): $6.25**" in md
    assert "BQ001" in md
    assert "a@x.com" in md
    md = render_markdown(fetch_audit(fake_client(mocker), "eu", 30, 20, SLOTS))
    assert "Total (slots estimate): $0.60" in md
    assert "10.00" in md


def test_slots_pricing_requires_a_price():
    with pytest.raises(ValidationError):
        Config(pricing_model="slots")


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
    assert result.exit_code == 2
    assert "listAll" in result.output


def test_cli_invalid_config_exits_2(tmp_path):
    (tmp_path / "c.yaml").write_text("pricing_model: slots\n")
    result = CliRunner().invoke(cli.app, ["audit", "--config", str(tmp_path / "c.yaml")])
    assert result.exit_code == 2
    assert "price_per_slot_hour" in result.output
