from types import SimpleNamespace

from google.api_core.exceptions import NotFound

from bq_cost_guard.partitions import PartitionChecker

REF = "bigquery-public-data.google_trends.top_terms"


def table(time_field=None, ingestion=False, range_field=None):
    time = SimpleNamespace(field=time_field) if (time_field or ingestion) else None
    rng = SimpleNamespace(field=range_field) if range_field else None
    return SimpleNamespace(time_partitioning=time, range_partitioning=rng)


def checker(mocker, meta):
    client = mocker.Mock(project="myproj")
    client.get_table.side_effect = lambda ref: meta[ref] if ref in meta else (_ for _ in ()).throw(NotFound(ref))
    return PartitionChecker(client), client


def rules(issues):
    return [i.rule for i in issues]


def test_flags_missing_filter(mocker):
    c, _ = checker(mocker, {REF: table("refresh_date")})
    issues = c.check(f"SELECT term FROM `{REF}` WHERE rank = 1")
    assert rules(issues) == ["BQ014"]
    assert "refresh_date" in issues[0].message


def test_filter_on_partition_column_is_fine(mocker):
    c, _ = checker(mocker, {REF: table("refresh_date")})
    assert c.check(f"SELECT term FROM `{REF}` WHERE refresh_date >= '2024-01-01'") == []
    assert c.check(f"SELECT term FROM `{REF}` WHERE DATE(refresh_date) = '2024-01-01'") == []
    assert c.check(f"SELECT term FROM `{REF}` WHERE refresh_date = @day") == []


def test_filter_through_a_cte_or_join_counts(mocker):
    c, _ = checker(mocker, {REF: table("refresh_date")})
    cte = f"WITH t AS (SELECT term, refresh_date FROM `{REF}`) SELECT term FROM t WHERE refresh_date = '2024-01-01'"
    assert c.check(cte) == []
    join = f"SELECT a.term FROM `{REF}` a JOIN `{REF}` b ON a.term = b.term AND b.refresh_date = '2024-01-01'"
    assert c.check(join) == []


def test_ingestion_time_and_range_partitioning(mocker):
    c, _ = checker(mocker, {REF: table(ingestion=True), "myproj.ds.r": table(range_field="bucket")})
    assert rules(c.check(f"SELECT a FROM `{REF}`")) == ["BQ014"]
    assert c.check(f"SELECT a FROM `{REF}` WHERE _PARTITIONTIME = TIMESTAMP '2024-01-01'") == []
    assert rules(c.check("SELECT a FROM ds.r")) == ["BQ014"]
    assert c.check("SELECT a FROM ds.r WHERE bucket = 3") == []


def test_unpartitioned_unreadable_and_unresolvable_tables_are_skipped(mocker):
    c, client = checker(mocker, {"myproj.ds.plain": table()})
    assert c.check("SELECT a FROM ds.plain") == []
    assert c.check("SELECT a FROM ds.forbidden") == []
    assert c.check("WITH x AS (SELECT 1 AS a) SELECT a FROM x") == []
    assert c.check("SELECT a FROM plain_without_dataset") == []
    assert c.check("SELECT a FROM `p.d.events_*`") == []
    assert c.check("SELECT 1 FROM `p.region-eu.INFORMATION_SCHEMA.JOBS`") == []
    assert client.get_table.call_count == 2


def test_metadata_is_fetched_once_and_ignore_is_honored(mocker):
    c, client = checker(mocker, {REF: table("refresh_date")})
    sql = f"SELECT term FROM `{REF}`"
    c.check(sql)
    c.check(sql)
    assert client.get_table.call_count == 1
    assert c.check(sql, ["BQ014"]) == []
