"""Synthetic attachment evidence only; never run a real model or service."""

import hashlib
import io
import json
import subprocess
from types import SimpleNamespace

import pytest

from pao import filebot_planner as planner
from pao.filebot_contracts import WorkflowError

DATA = b"Synthetic Example Company invoice INV-17 total 45 dollars."
SHA = hashlib.sha256(DATA).hexdigest()
CATALOG = (
    planner.PlannerCard(
        id="card1",
        board_id="board1",
        list_id="list1",
        name="Example Supplier",
        list_name="Accounts",
    ),
)


def proposal(**changes):
    return json.dumps(
        {
            "decision": "attach",
            "source_sha256": SHA,
            "target_card_id": "card1",
            "filename": "Example Company Invoice INV-17.txt",
            "classification": "invoice",
            "reason": "Synthetic exact company and destination match.",
            "financial_revision": False,
            "approval_required": False,
            "ambiguous": False,
            "company_matches_scope": True,
            **changes,
        }
    )


def plan(runner=lambda prompt: proposal(), **changes):
    args = {
        "data": DATA,
        "filename": "invoice.txt",
        "source_sha256": SHA,
        "catalog": CATALOG,
        "trusted_rules": "File routine invoices on the matching supplier card.",
        "company_scope": "Example Company only",
        "runner": runner,
    }
    args.update(changes)
    return planner.plan_attachment(**args)


def test_complete_synthetic_attachment_has_exact_proposal():
    seen = []
    result = plan(lambda prompt: seen.append(prompt) or proposal())
    assert result.decision == "attach"
    assert result.source_sha256 == SHA
    assert result.target_card_id == "card1"
    assert len(seen) == 1
    packet = json.loads(seen[0].split("\n", 1)[1])
    assert packet["complete_text"] == DATA.decode()
    assert packet["catalog"][0]["board_id"] == "board1"
    assert "credentials" not in packet
    assert result.financial_comparison_required


@pytest.mark.parametrize("raw", [b"PO # 1357", b"INV_0123", b"P.O. 17", b"INV123"])
def test_abbreviated_reference_cannot_be_downgraded_by_planner(raw):
    digest = hashlib.sha256(raw).hexdigest()
    result = plan(
        lambda _: proposal(source_sha256=digest, classification="business_document"),
        filename="example.txt",
        data=raw,
        source_sha256=digest,
    )
    assert result.financial_comparison_required


def test_excluded_company_policy_stops_before_any_model_call():
    result = plan(
        runner=lambda prompt: pytest.fail("excluded source cannot enter model context"),
        excluded_company_terms=("Example Company",),
    )
    assert result.decision == "held_review" and result.classification == "unrelated"


def test_credential_marked_synthetic_attachment_never_enters_model():
    data = b"Synthetic fixture only: api_key=fixture-not-a-credential"
    result = plan(
        data=data,
        source_sha256=hashlib.sha256(data).hexdigest(),
        runner=lambda prompt: pytest.fail("credential-marked evidence cannot enter prompt"),
    )
    assert result.decision == "held_review"
    assert result.reason == "attachment_sensitive_material_review"


def test_credential_marked_catalog_label_is_not_forwarded_to_model():
    result = plan(
        catalog=(CATALOG[0].model_copy(update={"name": "api_key=fixture-only"}),),
        runner=lambda prompt: pytest.fail("catalog labels are not a secret-disclosure exception"),
    )
    assert (
        result.decision == "held_review" and result.reason == "attachment_sensitive_material_review"
    )


def test_complete_catalog_has_bounded_headroom_without_silent_trimming():
    catalog = tuple(CATALOG[0].model_copy(update={"id": f"card{i}"}) for i in range(128))
    seen = []
    result = plan(catalog=catalog, runner=lambda prompt: seen.append(prompt) or proposal())
    assert result.decision == "attach" and len(seen) == 1
    packet = json.loads(seen[0].split("\n", 1)[1])
    assert len(packet["catalog"]) == 128
    excessive = tuple(CATALOG[0].model_copy(update={"id": f"card{i}"}) for i in range(257))
    result = plan(
        catalog=excessive, runner=lambda prompt: pytest.fail("catalog exceeds finite bound")
    )
    assert result.decision == "held_review"


@pytest.mark.parametrize(
    "changes",
    [
        {"source_sha256": "a" * 64},
        {"inline": True},
        {"filename": "inline.png"},
        {"filename": "../invoice.txt"},
        {"trusted_rules": ""},
        {"company_scope": ""},
        {"catalog": ()},
        {"catalog": CATALOG * 2},
        {"data": b"x" * (planner.MAX_BYTES + 1)},
        {"data": b"x" * (planner.MAX_TEXT + 1)},
        {"data": b"\xff"},
        {"data": b"hello\x00"},
        {"data": b""},
        {"data": b"%PDF-corrupt", "filename": "invoice.pdf"},
    ],
)
def test_bad_or_incomplete_evidence_never_calls_model(changes):
    if "data" in changes and "source_sha256" not in changes:
        changes["source_sha256"] = hashlib.sha256(changes["data"]).hexdigest()

    def forbidden(prompt):
        pytest.fail("model must not see incomplete evidence")

    assert plan(forbidden, **changes).decision == "held_review"


@pytest.mark.parametrize(
    "changes",
    [
        {"financial_revision": True},
        {"approval_required": True},
        {"ambiguous": True},
        {"company_matches_scope": False},
        {"target_card_id": "not-allowlisted"},
        {"classification": "unrelated"},
        {"classification": "unknown"},
        {"source_sha256": "a" * 64},
        {"filename": "../escape.txt"},
        {"filename": "bad.exe"},
        {"filename": "CON.txt"},
        {"filename": "name..txt"},
        {"filename": "bad\n.txt"},
        {"unexpected": "forbidden"},
        {"approval_required": "false"},
    ],
)
def test_model_cannot_override_deterministic_gates(changes):
    result = plan(lambda prompt: proposal(**changes))
    assert result.decision == "held_review"
    assert result.target_card_id is None


@pytest.mark.parametrize(
    "text,flag",
    [
        (b"Revised invoice INV-17 new amount 59 dollars", "financial_revision"),
        (b"Please approve this invoice for payment", "approval_required"),
    ],
)
def test_obvious_financial_risk_cannot_be_denied_by_model(text, flag):
    sha = hashlib.sha256(text).hexdigest()
    result = plan(lambda prompt: proposal(source_sha256=sha), data=text, source_sha256=sha)
    assert result.decision == "held_review"
    assert getattr(result, flag) is True


def test_revision_in_filename_is_review_even_when_text_omits_it():
    result = plan(filename="revised invoice.txt")
    assert result.decision == "held_review"
    assert result.financial_revision is True


@pytest.mark.parametrize("reply", ["not json", "{}", "x" * 16001])
def test_invalid_result_is_held_without_retry(reply):
    calls = []
    assert plan(lambda prompt: calls.append(prompt) or reply).decision == "held_review"
    assert len(calls) == 1


def test_runner_exception_does_not_leak_or_retry():
    def fail(prompt):
        raise RuntimeError("synthetic private text must never appear")

    result = plan(fail)
    assert result.reason == "attachment_planner_unavailable"
    assert "private text" not in result.model_dump_json()


def settings(tmp_path, **changes):
    root = tmp_path / "jobs"
    root.mkdir(mode=0o700)
    exe = tmp_path / "codex"
    exe.write_bytes(b"synthetic executable")
    return planner.CodexPlannerSettings(
        codex_executable=str(exe),
        executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
        job_root=str(root),
        enabled=True,
        **changes,
    )


def preflight(monkeypatch):
    def run(args, **kwargs):
        stdout = planner.VERSION.encode() if "--version" in args else b"Logged in using ChatGPT"
        return SimpleNamespace(returncode=0, stdout=stdout, stderr=b"")

    monkeypatch.setattr(planner.subprocess, "run", run)
    monkeypatch.setattr(planner, "configured_mcp", lambda settings: ())
    monkeypatch.setattr(planner, "verify_features", lambda settings: None)


def test_concrete_runner_fresh_bounded_process_and_no_secret_env(tmp_path, monkeypatch):
    config = settings(tmp_path)
    preflight(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-do-not-forward")
    captured = []

    def popen(args, **kwargs):
        captured.append((args, kwargs))
        directory = kwargs["cwd"]
        reply = proposal()
        events = [
            {"type": "thread.started", "thread_id": "synthetic"},
            {"type": "turn.started"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": reply}},
            {"type": "turn.completed"},
        ]
        kwargs["stdout"].write("\n".join(json.dumps(e) for e in events).encode())
        kwargs["stdout"].flush()
        (directory / "result.json").write_text(reply)
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    monkeypatch.setattr(planner.subprocess, "Popen", popen)
    runner = planner.CodexPlannerRunner(config, "a" * 64)
    assert json.loads(runner("synthetic prompt"))["decision"] == "attach"
    args, kwargs = captured[0]
    assert "--ephemeral" in args and "--ignore-user-config" in args
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert "OPENAI_API_KEY" not in kwargs["env"]
    with pytest.raises(WorkflowError, match="reconciliation"):
        runner("synthetic prompt")
    assert len(captured) == 1


def test_runner_timeout_kills_process_without_retry(tmp_path, monkeypatch):
    config = settings(tmp_path, timeout_seconds=10)
    preflight(monkeypatch)
    killed = []
    child = SimpleNamespace(
        poll=lambda: None, kill=lambda: killed.append(True), wait=lambda timeout: None
    )
    monkeypatch.setattr(planner.subprocess, "Popen", lambda *a, **k: child)
    ticks = iter([0, 11])
    monkeypatch.setattr(planner.time, "monotonic", lambda: next(ticks))
    with pytest.raises(WorkflowError, match="budget"):
        planner.CodexPlannerRunner(config, "a" * 64)("synthetic")
    assert killed == [True]


def test_subscription_refusal_never_launches_model(tmp_path, monkeypatch):
    config = settings(tmp_path)
    monkeypatch.setattr(
        planner.subprocess,
        "run",
        lambda args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=planner.VERSION.encode() if "--version" in args else b"API key",
            stderr=b"",
        ),
    )
    with pytest.raises(WorkflowError, match="subscription"):
        planner.CodexPlannerRunner(config, "a" * 64)("synthetic")
    assert not list((tmp_path / "jobs").iterdir())


def test_pdf_timeout_is_review(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("synthetic parser", 12)

    monkeypatch.setattr(planner.subprocess, "run", timeout)
    data = b"%PDF-synthetic"
    assert (
        plan(
            data=data, filename="invoice.pdf", source_sha256=hashlib.sha256(data).hexdigest()
        ).decision
        == "held_review"
    )


@pytest.mark.parametrize("case", ["complete", "encrypted", "blank", "many_pages", "too_much_text"])
def test_pdf_child_parses_or_refuses_complete_evidence(case):
    pypdf = pytest.importorskip("pypdf", reason="PDF runtime dependency must be configured")
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = pypdf.PdfWriter()
    pages = planner.MAX_PAGES + 1 if case == "many_pages" else 1
    for _ in range(pages):
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
        )
        if case != "blank":
            stream = DecodedStreamObject()
            body = "Synthetic Example Company invoice INV-17"
            if case == "too_much_text":
                body = "x" * (planner.MAX_TEXT + 1)
            stream.set_data(f"BT /F1 12 Tf 20 100 Td ({body}) Tj ET".encode())
            page[NameObject("/Contents")] = writer._add_object(stream)
    if case == "encrypted":
        writer.encrypt("synthetic-password")
    output = io.BytesIO()
    writer.write(output)
    if case == "complete":
        assert "INV-17" in planner.extract_attachment_text(output.getvalue(), "invoice.pdf")
    else:
        with pytest.raises(ValueError):
            planner.extract_attachment_text(output.getvalue(), "invoice.pdf")
