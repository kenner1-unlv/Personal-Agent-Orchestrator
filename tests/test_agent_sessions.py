from uuid import uuid4

import pytest

from pao.agent_sessions import abandon_unstarted, state, transition
from pao.filebot_contracts import WorkflowError
from tests.test_agent_contracts import profile
from tests.test_filebot_contracts import policy
from tests.test_filebot_postgres import sealed

pytest_plugins = ["tests.test_filebot_postgres"]
pytestmark = pytest.mark.integration


def test_session_creation_is_durable_scope_bound_and_never_replayed(store):
    p = policy(session_uri=None, agent_profile=profile())
    p, h = sealed(store, p)
    assert h.session_uri == p.agent_profile.session_uri(p.policy_id, h.run_id)
    assert h.agent_profile == p.agent_profile
    assert state(store, h) == "not_requested"
    assert transition(store, h)["code"] == "agent_create_permitted"
    assert state(store, h) == "create_requested"
    with pytest.raises(WorkflowError, match="reconciliation_required"):
        transition(store, h)
    with pytest.raises(WorkflowError, match="agent_not_ready"):
        store.begin_dispatch(h.run_id, h.digest, "synthetic", 1)
    transition(store, h, ready=True)
    assert state(store, h) == "ready"
    store.begin_dispatch(h.run_id, h.digest, "synthetic", 1)
    assert p.agent_profile.session_uri(p.policy_id, uuid4()) != h.session_uri
    with pytest.raises(WorkflowError, match="turn_may_have_started"):
        abandon_unstarted(store, h.run_id)


def test_abandoned_unstarted_agent_cannot_resurface_or_dispatch(store):
    p, h = sealed(store, policy(session_uri=None, agent_profile=profile()))
    transition(store, h)
    abandon_unstarted(store, h.run_id)
    assert store.next_handoff(p) is None
    with pytest.raises(WorkflowError, match="run_not_pending"):
        transition(store, h, ready=True)
