"""Integration tests against the Databricks test target (sfm_test), run by the delivery
workflow after the fixture data was landed and the pipeline ran. Skipped without credentials.
Queries go through the SQL Statement Execution API of the workspace's SQL warehouse."""

import os

import pytest

pytestmark = [pytest.mark.databricks,
              pytest.mark.skipif(not os.environ.get("DATABRICKS_TOKEN"), reason="no Databricks credentials")]

SCHEMA = os.environ.get("SFM_TEST_SCHEMA", "workspace.sfm_test")


@pytest.fixture(scope="module")
def sql():
    import httpx

    host = os.environ["DATABRICKS_HOST"].rstrip("/")
    client = httpx.Client(timeout=60, headers={"Authorization": f"Bearer {os.environ['DATABRICKS_TOKEN']}"})

    def q(text):
        r = client.post(f"{host}/api/2.0/sql/statements", json={
            "statement": text, "warehouse_id": os.environ["SFM_WAREHOUSE_ID"], "wait_timeout": "50s"})
        r.raise_for_status()
        body = r.json()
        assert body["status"]["state"] == "SUCCEEDED", body["status"]
        return [[int(v) if str(v).lstrip("-").isdigit() else v for v in row] for row in body["result"]["data_array"]]

    yield q
    client.close()


def test_fixture_minutes_reach_silver(sql):
    assert sql(f"SELECT COUNT(*) FROM {SCHEMA}.silver_telemetry")[0][0] == 360


def test_silver_has_one_row_per_minute(sql):
    assert sql(f"SELECT COUNT(*) - COUNT(DISTINCT minute_utc) FROM {SCHEMA}.silver_telemetry")[0][0] == 0


def test_features_built_for_every_minute(sql):
    assert sql(f"SELECT COUNT(*) FROM {SCHEMA}.gold_features")[0][0] == 360
