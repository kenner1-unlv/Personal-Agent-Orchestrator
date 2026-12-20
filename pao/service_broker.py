"""Account-side permission boundary. Adapters and the EXISTING ledger are trusted injections."""

from datetime import UTC, datetime

from pao.agent_contracts import ServiceAction, authorize_service
from pao.filebot_contracts import fingerprint


class ServiceBroker:
    def __init__(self, run_id, policy_sha256, grant_loader, adapters, credential_resolver, ledger):
        self.run_id = run_id
        self.policy_sha256 = policy_sha256
        self.grant_loader = grant_loader
        self.adapters = dict(adapters)
        self.credential_resolver = credential_resolver
        self.ledger = ledger

    def execute(self, action):
        action = ServiceAction.model_validate_json(action.model_dump_json())
        # Authorization treats trailing slashes as the same origin. Use that SAME identity
        # for ledger keys and adapter calls, including after an uncertain remote effect.
        action = action.model_copy(update={"origin": action.origin.rstrip("/")})
        if action.run_id != self.run_id or action.policy_sha256 != self.policy_sha256:
            return {"code": "job_scope_mismatch"}
        grant = authorize_service(action, self.grant_loader(), datetime.now(UTC))
        if grant["code"] != "authorized":
            return grant
        adapter = self.adapters.get(action.service)
        if adapter is None:
            return {"code": "integration_unavailable", "service": action.service}
        write = action.operation in {
            "attach_document",
            "create_card",
            "move_card",
            "propose_import",
        }
        key = fingerprint(
            action.model_dump(mode="json", exclude={"run_id", "policy_sha256"} if write else set())
        )
        prior = self.ledger.lookup(key)
        if prior is not None:
            return {
                "code": "duplicate_verified"
                if prior.get("verified") is True
                else "reconciliation_required"
            }
        # Existing ledger/outbox must atomically reserve before any non-idempotent call.
        if self.ledger.reserve(key, action) is not True:
            return {"code": "reconciliation_required"}
        try:
            credential = self.credential_resolver(grant["credential_handle"])
            receipt = adapter.execute(action, credential)
            if adapter.verify(action, receipt) is not True:
                self.ledger.uncertain(key)
                return {"code": "reconciliation_required"}
            self.ledger.confirm(key, receipt)
            return {"code": "completed_verified"}
        except Exception:  # noqa: BLE001 -- uncertain effects never replay or expose provider/secret details
            self.ledger.uncertain(key)
            return {"code": "reconciliation_required"}
