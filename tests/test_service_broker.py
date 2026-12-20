from uuid import uuid4

import pytest

from pao.service_broker import ServiceBroker
from tests.test_agent_contracts import action, grant


class Ledger:
    def __init__(self):
        self.records = {}

    def lookup(self, key):
        return self.records.get(key)

    def reserve(self, key, action):
        if key in self.records:
            return False
        self.records[key] = {"verified": False}
        return True

    def uncertain(self, key):
        self.records[key] = {"verified": False}

    def confirm(self, key, receipt):
        self.records[key] = {"verified": True}


class Adapter:
    calls = 0
    fail = False

    def execute(self, action, credential):
        assert credential == "synthetic-secret-not-returned"
        assert action.origin == action.origin.rstrip("/")
        self.calls += 1
        if self.fail:
            raise OSError("synthetic uncertain send")
        return {"receipt": "synthetic-receipt"}

    def verify(self, action, receipt):
        return receipt == {"receipt": "synthetic-receipt"}


def test_broker_denies_before_loading_secret_then_deduplicates_across_jobs():
    ledger = Ledger()
    adapter = Adapter()
    grants = []
    a = action()
    resolve_calls = []

    def resolve(handle):
        resolve_calls.append(handle)
        return "synthetic-secret-not-returned"

    broker = ServiceBroker(
        a.run_id, a.policy_sha256, lambda: grants, {"trello": adapter}, resolve, ledger
    )
    assert broker.execute(a)["code"] == "permissions_required"
    assert resolve_calls == [] and adapter.calls == 0
    grants.append(grant())
    assert broker.execute(a)["code"] == "completed_verified"
    b = a.model_copy(update={"run_id": uuid4()})
    next_broker = ServiceBroker(
        b.run_id, b.policy_sha256, lambda: grants, {"trello": adapter}, resolve, ledger
    )
    assert next_broker.execute(b)["code"] == "duplicate_verified"
    assert adapter.calls == 1


def test_uncertain_action_not_replayed_and_revocation_is_reloaded():
    ledger = Ledger()
    adapter = Adapter()
    adapter.fail = True
    a = action()
    grants = [grant()]
    broker = ServiceBroker(
        a.run_id,
        a.policy_sha256,
        lambda: grants,
        {"trello": adapter},
        lambda _: "synthetic-secret-not-returned",
        ledger,
    )
    assert broker.execute(a)["code"] == "reconciliation_required"
    assert broker.execute(a)["code"] == "reconciliation_required"
    assert adapter.calls == 1
    grants.clear()
    assert broker.execute(a)["code"] == "permissions_required"
    assert broker.execute(a.model_copy(update={"run_id": uuid4()}))["code"] == "job_scope_mismatch"


@pytest.mark.parametrize("fail", [False, True])
@pytest.mark.parametrize("initial_slash", [False, True])
def test_equivalent_origins_share_write_fence_across_jobs(fail, initial_slash):
    ledger, adapter = Ledger(), Adapter()
    adapter.fail = fail
    a = action()
    plain = a.origin
    a = a.model_copy(update={"origin": plain + ("/" if initial_slash else "")})
    grants = [grant()]

    def broker(request):
        return ServiceBroker(
            request.run_id,
            request.policy_sha256,
            lambda: grants,
            {"trello": adapter},
            lambda _: "synthetic-secret-not-returned",
            ledger,
        )

    assert broker(a).execute(a)["code"] == (
        "reconciliation_required" if fail else "completed_verified"
    )
    retry = a.model_copy(
        update={
            "run_id": uuid4(),
            "origin": plain + ("" if initial_slash else "/"),
        }
    )
    assert broker(retry).execute(retry)["code"] == (
        "reconciliation_required" if fail else "duplicate_verified"
    )
    assert adapter.calls == 1
    assert len(ledger.records) == 1
