"""Synthetic benchmark cleanup regressions. All model/service/memory calls are stubbed."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest


@pytest.fixture
def benchmark():
    source = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_bolt_context.py"
    spec = importlib.util.spec_from_file_location("synthetic_bolt_benchmark", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guarded_failure(monkeypatch, benchmark, tmp_path, *, restore_fails=False, sample_fails=None):
    """Run to a simulated larger-window memory guard with an initially resident4K model."""
    output = tmp_path / "synthetic-results.json"
    state = {"low": False, "resident": 4096}
    calls = []

    def api(path, payload=None, timeout=15):
        calls.append((path, payload, timeout))
        if path == "/api/version":
            return {"version": "synthetic"}
        if path == "/api/ps":
            models = (
                []
                if state["resident"] is None
                else [{"name": benchmark.MODEL, "context_length": state["resident"]}]
            )
            return {"models": models}
        assert path == "/api/generate"
        if payload.get("keep_alive") == 0:
            state["resident"] = None
            return {"done": True}
        assert state["low"], "Restoration must be possible while the admission guard still fails"
        assert payload["options"]["num_ctx"] == 4096
        if restore_fails:
            raise RuntimeError("synthetic_restore_failed")
        state["resident"] = 4096
        return {"done": True}

    def memory():
        if state["low"] and sample_fails == "memory":
            raise OSError("private details must not be reported")
        return {
            "MemTotal": 64 * 1024**3,
            "MemAvailable": (4 if state["low"] else 32) * 1024**3,
            "SwapTotal": 0,
            "SwapFree": 0,
        }

    def services():
        if state["low"] and sample_fails == "services":
            raise OSError("private details must not be reported")
        return {"chat": True, "database": True, "ollama": True}

    requests = []

    def request(prompt, context, output_tokens, dsn_file, min_headroom):
        requests.append(context)
        if context == 8192:
            state["low"] = True
            state["resident"] = 8192
            raise RuntimeError("memory_headroom_guard")
        # If cleanup calls the guarded request() again, it must reproduce the original bug.
        if state["low"]:
            raise RuntimeError("insufficient_headroom")
        return "{}", {"context": context, "prompt_tokens": 1488}

    monkeypatch.setattr(benchmark, "api", api)
    monkeypatch.setattr(benchmark, "memory", memory)
    monkeypatch.setattr(benchmark, "services", services)
    monkeypatch.setattr(benchmark, "idle", lambda _: None)
    monkeypatch.setattr(benchmark, "request", request)
    monkeypatch.setattr(benchmark, "SIZES", (4096, 8192))
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(output), "--include-65536"])
    with pytest.raises(RuntimeError, match="^memory_headroom_guard$"):
        benchmark.main()
    return json.loads(output.read_text()), calls, requests, state


def test_memory_guard_restores_original_residency_without_admission_check(
    monkeypatch,
    benchmark,
    tmp_path,
):
    report, calls, requests, state = guarded_failure(monkeypatch, benchmark, tmp_path)
    assert state["resident"] == 4096
    assert requests[-1] == 8192  # no guarded restore request was attempted
    generates = [entry for entry in calls if entry[0] == "/api/generate"]
    assert generates[0][1] == {"model": benchmark.MODEL, "keep_alive": 0}
    assert generates[1][1]["options"] == {"num_ctx": 4096, "num_predict": 8, "temperature": 0}
    assert [entry[2] for entry in generates] == [15, 60]
    assert report["status"] == "stopped_by_guard_or_error"
    assert report["restoration_status"] == "complete"
    assert report["restored_state"] == "resident_context_4096"
    assert report["final_memory"]["MemAvailable"] < 12 * 1024**3
    assert report["finished_at"]


@pytest.mark.parametrize("sample_fails", [None, "memory", "services"])
def test_restore_failure_still_persists_stopped_report(
    monkeypatch,
    benchmark,
    tmp_path,
    sample_fails,
):
    report, calls, _, state = guarded_failure(
        monkeypatch,
        benchmark,
        tmp_path,
        restore_fails=True,
        sample_fails=sample_fails,
    )
    assert state["resident"] is None  # failed baseline load followed by bounded release
    assert report["status"] == "stopped_by_guard_or_error"
    assert report["restoration_status"] == "failed"
    assert report["restored_state"] == "restoration_failed"
    assert report["finished_at"]
    assert "private details" not in json.dumps(report)
    if sample_fails:
        assert report["final_" + sample_fails + "_status"] == "unavailable"
    assert all(timeout <= 60 for _, _, timeout in calls)


def test_initially_unloaded_cleanup_never_runs_generation_or_memory_admission(
    benchmark, monkeypatch
):
    calls = []
    monkeypatch.setattr(benchmark, "idle", lambda _: None)

    def api(path, payload=None, timeout=15):
        calls.append((path, payload, timeout))
        return {"done": True}

    monkeypatch.setattr(benchmark, "api", api)
    monkeypatch.setattr(
        benchmark, "request", lambda *_: pytest.fail("No guarded request in cleanup")
    )
    monkeypatch.setattr(benchmark, "memory", lambda: pytest.fail("No memory admission in cleanup"))
    assert benchmark.restore_residency(None, None) == "unloaded_as_initially_observed"
    assert calls == [("/api/generate", {"model": benchmark.MODEL, "keep_alive": 0}, 15)]


def test_successful_measurement_cannot_hide_restoration_failure(monkeypatch, benchmark, tmp_path):
    output = tmp_path / "synthetic-finished.json"
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(output)])
    monkeypatch.setattr(benchmark, "SIZES", ())
    monkeypatch.setattr(
        benchmark,
        "api",
        lambda path, payload=None, timeout=15: {
            "/api/ps": {"models": []},
            "/api/version": {"version": "synthetic"},
        }[path],
    )
    monkeypatch.setattr(benchmark, "memory", lambda: {"MemAvailable": 32 * 1024**3})
    monkeypatch.setattr(benchmark, "services", lambda: {"chat": True})
    monkeypatch.setattr(benchmark, "request", lambda *_: ("{}", {"prompt_tokens": 1488}))
    attempts = []

    def fail_cleanup(*_):
        attempts.append(True)
        raise OSError("private failure detail")

    monkeypatch.setattr(benchmark, "restore_residency", fail_cleanup)
    with pytest.raises(RuntimeError, match="^benchmark_finalization_failed$"):
        benchmark.main()
    report = json.loads(output.read_text())
    assert attempts == [True]
    assert report["status"] == "stopped_by_guard_or_error"
    assert report["restoration_status"] == "failed"
    assert report["finished_at"]
    assert "private failure detail" not in output.read_text()


@pytest.mark.parametrize("context", [2048, 4096.0, None, True])
def test_unsupported_initial_context_is_rejected_before_benchmark_mutations(
    benchmark,
    monkeypatch,
    tmp_path,
    context,
):
    calls = []

    def api(path, payload=None, timeout=15):
        calls.append(path)
        assert path == "/api/ps"
        return {"models": [{"name": benchmark.MODEL, "context_length": context}]}

    monkeypatch.setattr(benchmark, "api", api)
    monkeypatch.setattr(
        benchmark, "request", lambda *_: pytest.fail("No benchmark request allowed")
    )
    monkeypatch.setattr(
        benchmark, "restore_residency", lambda *_: pytest.fail("No cleanup mutation allowed")
    )
    output = tmp_path / "unsupported.json"
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(output)])
    with pytest.raises(RuntimeError, match="^unsupported_initial_context$"):
        benchmark.main()
    assert calls == ["/api/ps"]
    assert not output.exists()


def test_unsupported_restoration_input_never_unloads_an_existing_model(benchmark, monkeypatch):
    monkeypatch.setattr(
        benchmark,
        "api",
        lambda *_args, **_kwargs: pytest.fail("Unsupported restoration must not mutate the model"),
    )
    monkeypatch.setattr(
        benchmark, "idle", lambda *_: pytest.fail("Validate before even consulting activity state")
    )
    with pytest.raises(RuntimeError, match="^unsupported_original_context$"):
        benchmark.restore_residency(2048, None)


def test_multiple_initial_instances_are_left_untouched(benchmark, monkeypatch, tmp_path):
    calls = []

    def api(path, payload=None, timeout=15):
        calls.append(path)
        assert path == "/api/ps"
        return {
            "models": [
                {"name": benchmark.MODEL, "context_length": context} for context in (4096, 8192)
            ]
        }

    monkeypatch.setattr(benchmark, "api", api)
    monkeypatch.setattr(benchmark, "request", lambda *_: pytest.fail("No benchmark mutations"))
    monkeypatch.setattr(
        benchmark, "restore_residency", lambda *_: pytest.fail("No cleanup mutations")
    )
    monkeypatch.setattr(sys, "argv", ["benchmark", "--output", str(tmp_path / "unsupported.json")])
    with pytest.raises(RuntimeError, match="^multiple_resident_models$"):
        benchmark.main()
    assert calls == ["/api/ps"]
