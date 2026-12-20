import json
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from pao.filebot_contracts import WeeklyPolicy
from pao.filebot_store import FilebotStore
from scripts.prepare_filebot_native_trial import create
from tests.test_filebot_exec import fixture, private


@pytest.mark.integration
def test_native_fixture_preparer_creates_verified_pending_job_in_fresh_database(tmp_path):
    admin = os.environ.get("PAO_TEST_DATABASE_URL")
    if not admin:
        pytest.skip("Explicit disposable PostgreSQL not configured")
    name = "pao_test_filebot_" + uuid4().hex[:12]
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        dsn = make_conninfo(admin, dbname=name)
        settings, h, _ = fixture(tmp_path)
        profile = h.agent_profile.model_copy(update={"profile_id": "filebot-readonly-synthetic"})
        enrollment = private(
            tmp_path / "enrollment.json",
            json.dumps(
                {
                    "agent_profile": profile.model_dump(mode="json"),
                    "worker_binding": settings.worker_binding,
                }
            ),
        )
        dsn_file = private(tmp_path / "dsn", dsn)
        root = tmp_path / "native-trial"
        assert create(root, dsn_file, enrollment)["code"] == "synthetic_filebot_prepared"
        policy = WeeklyPolicy.model_validate_json((root / "policy.json").read_bytes())
        handoff, state = FilebotStore(dsn).next_handoff(policy)
        assert state == "pending" and len(handoff.documents) == 1
        assert "SYNTHETIC TEST ONLY" in handoff.documents[0].text
        assert (root / "server.json").exists()
    finally:
        with psycopg.connect(admin, autocommit=True) as c:
            c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
