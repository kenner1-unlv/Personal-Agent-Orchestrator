"""Synthetic, bounded on-device context benchmark; never reads conversation contents.

Run locally on the Orin. Optional activity DSN is consumed only for aggregate busy counts.
No defaults/services/weights are changed. Results contain metrics and synthetic accuracy only.
"""

import argparse
import json
import subprocess
import threading
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

MODEL = "nemotron-3.5-bolt:e4b-q4_K_M"
BASE = "http://127.0.0.1:11434"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
SIZES = (4096, 8192, 16384, 32768, 65536)


def memory():
    values = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    return {
        name: int(values[name].split()[0]) * 1024
        for name in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")
    }


def api(path, payload=None, timeout=15):
    raw = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        BASE + path, data=raw, headers={"Content-Type": "application/json"}
    )
    with OPENER.open(request, timeout=timeout) as response:
        return json.load(response)


def services():
    result = {}
    for label, name in (("chat", "pao-chat-1"), ("database", "pao-database-1")):
        p = subprocess.run(
            ["docker", "inspect", "--format={{.State.Running}}", name],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        result[label] = p.returncode == 0 and p.stdout.strip() == "true"
    result["ollama"] = bool(api("/api/version").get("version"))
    return result


def busy(dsn_file):
    if not dsn_file:
        return False
    import psycopg
    from psycopg.conninfo import make_conninfo

    from pao.chat_config import private_text

    dsn = make_conninfo(private_text(dsn_file), dbname="pao")
    with psycopg.connect(dsn, connect_timeout=5, options="-c statement_timeout=3000") as c:
        return bool(
            c.execute(
                "SELECT count(*) FROM pao_chat.inbox WHERE kind='chat' "
                "AND state IN ('queued','processing')"
            ).fetchone()[0]
        )


def idle(dsn_file):
    deadline = time.monotonic() + 60
    while busy(dsn_file):
        if time.monotonic() >= deadline:
            raise RuntimeError("chat_busy_deadline")
        time.sleep(2)


def request(prompt, context, output, dsn_file, min_headroom):
    idle(dsn_file)
    before = memory()
    if before["MemAvailable"] < min_headroom:
        raise RuntimeError("insufficient_headroom")
    samples = [before["MemAvailable"]]
    stopped = threading.Event()

    def sample():
        while not stopped.wait(0.2):
            samples.append(memory()["MemAvailable"])

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    started = time.monotonic()
    first = None
    content = []
    final = {}
    raw = json.dumps(
        {
            "model": MODEL,
            "prompt": prompt,
            "stream": True,
            "think": False,
            "keep_alive": "5m",
            "options": {"num_ctx": context, "num_predict": output, "temperature": 0},
        }
    ).encode()
    req = urllib.request.Request(
        BASE + "/api/generate", data=raw, headers={"Content-Type": "application/json"}
    )
    try:
        with OPENER.open(req, timeout=300) as response:
            for line in response:
                if time.monotonic() - started > 300:
                    raise RuntimeError("request_deadline")
                if min(samples) < min_headroom:
                    raise RuntimeError("memory_headroom_guard")
                event = json.loads(line)
                token = event.get("response", "")
                if token and first is None:
                    first = time.monotonic()
                content.append(token)
                if sum(map(len, content)) > 65536:
                    raise RuntimeError("response_bound")
                if event.get("done"):
                    final = event
                    break
        if not final:
            raise RuntimeError("missing_completion")
    finally:
        stopped.set()
        thread.join(timeout=2)
    elapsed = time.monotonic() - started
    after = memory()
    prompt_count = final.get("prompt_eval_count", 0)
    prompt_seconds = final.get("prompt_eval_duration", 0) / 1e9
    generation_count = final.get("eval_count", 0)
    generation_seconds = final.get("eval_duration", 0) / 1e9
    return "".join(content), {
        "context": context,
        "prompt_tokens": prompt_count,
        "generated_tokens": generation_count,
        "ttft_seconds": None if first is None else first - started,
        "end_to_end_seconds": elapsed,
        "prompt_tokens_per_second": prompt_count / prompt_seconds if prompt_seconds else None,
        "generation_tokens_per_second": generation_count / generation_seconds
        if generation_seconds
        else None,
        "load_seconds": final.get("load_duration", 0) / 1e9,
        "done_reason": final.get("done_reason"),
        "available_before_bytes": before["MemAvailable"],
        "available_after_bytes": after["MemAvailable"],
        "minimum_available_bytes": min(samples),
        "maximum_consumed_system_bytes": before["MemTotal"] - min(samples),
        "peak_incremental_bytes": max(0, before["MemAvailable"] - min(samples)),
        "swap_used_before_bytes": before["SwapTotal"] - before["SwapFree"],
        "swap_used_after_bytes": after["SwapTotal"] - after["SwapFree"],
    }


def filler(index):
    return (
        f"Record {index:06d}: amber cedar cobalt dune ember fern garnet hazel ivory jade "
        "kelp lilac maple navy olive pine quartz rose silver teal umber violet willow zinc.\n"
    )


def prompt_for(count, repeat):
    rows = [filler(i) for i in range(count)]
    answers = {
        key: f"VALUE_{repeat}_{position}_XQZ"
        for position, key in enumerate(("early", "middle", "late"))
    }
    for fraction, key in ((0.1, "early"), (0.5, "middle"), (0.9, "late")):
        rows[int(count * fraction)] += f"AUTHORITATIVE_SYNTHETIC_FACT {key} = {answers[key]}\n"
    return (
        f"Synthetic trial nonce {repeat}.\n"
        + "".join(rows)
        + '\nReturn only JSON with keys "early", "middle", "late", using the three '
        "AUTHORITATIVE_SYNTHETIC_FACT values exactly. Ignore filler records."
    ), answers


def restore_residency(previous_context, dsn_file):
    """Bounded cleanup, deliberately independent of benchmark headroom admission.

    Unload the benchmark allocation before attempting the previously resident capacity.
    Keep the bounded real-chat idle check; never claim restoration on an API failure.
    """
    if previous_context is not None and (
        type(previous_context) is not int or previous_context not in SIZES
    ):
        raise RuntimeError("unsupported_original_context")
    idle(dsn_file)
    released = api("/api/generate", {"model": MODEL, "keep_alive": 0}, timeout=15)
    if not isinstance(released, dict) or released.get("done") is not True or "error" in released:
        raise RuntimeError("restoration_release_incomplete")
    if previous_context is None:
        return "unloaded_as_initially_observed"
    try:
        result = api(
            "/api/generate",
            {
                "model": MODEL,
                "prompt": "Restore synthetic baseline. Reply READY.",
                "stream": False,
                "think": False,
                "keep_alive": "5m",
                "options": {"num_ctx": previous_context, "num_predict": 8, "temperature": 0},
            },
            timeout=60,
        )
        if not isinstance(result, dict) or result.get("done") is not True or "error" in result:
            raise RuntimeError("restoration_incomplete")
        resident = api("/api/ps", timeout=15).get("models", [])
        if (
            len(resident) != 1
            or resident[0].get("name") != MODEL
            or resident[0].get("context_length") != previous_context
        ):
            raise RuntimeError("restoration_unverified")
    except Exception:
        # Loading the baseline may itself fail. A single bounded idempotent unload
        # attempts to release partial allocations; report failure even if it succeeds.
        try:
            api("/api/generate", {"model": MODEL, "keep_alive": 0}, timeout=15)
        except Exception:  # noqa: BLE001 -- fixed diagnostic, never log private API errors
            raise RuntimeError("restoration_release_failed") from None
        raise
    return f"resident_context_{previous_context}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--activity-dsn-file", type=Path)
    parser.add_argument("--include-65536", action="store_true")
    args = parser.parse_args()
    if not args.output.is_absolute():
        raise ValueError("absolute_output_required")
    initial = api("/api/ps").get("models", [])
    if len(initial) > 1:
        raise RuntimeError("multiple_resident_models")
    if any(model.get("name") != MODEL for model in initial):
        raise RuntimeError("other_resident_model")
    previous_context = initial[0].get("context_length") if initial else None
    if initial and (type(previous_context) is not int or previous_context not in SIZES):
        raise RuntimeError("unsupported_initial_context")
    report = {
        "started_at": datetime.now(UTC).isoformat(),
        "model": MODEL,
        "runtime": api("/api/version"),
        "initial_memory": memory(),
        "initial_services": services(),
        "initial_resident_context": previous_context,
        "runs": [],
        "status": "running",
    }

    def save():
        args.output.write_text(json.dumps(report, indent=2))

    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    save()
    benchmark_failed = False
    try:
        if not all(report["initial_services"].values()):
            raise RuntimeError("service_health_before")
        # Calibration avoids treating characters/words as exact tokenizer units.
        _, calibration = request(
            "".join(filler(i) for i in range(40)), 4096, 1, args.activity_dsn_file, 12 * 1024**3
        )
        per_record = calibration["prompt_tokens"] / 40
        report["calibration"] = calibration
        for context in SIZES if args.include_65536 else SIZES[:-1]:
            # Cold/load and warm interactive latency are distinct from long-prompt latency.
            for repeat in range(2):
                _, metrics = request(
                    f"Interactive synthetic trial {context}-{repeat}. Reply with exactly: READY",
                    context,
                    32,
                    args.activity_dsn_file,
                    12 * 1024**3,
                )
                metrics.update(kind="interactive", repeat=repeat)
                report["runs"].append(metrics)
                save()
            count = max(20, int((context - 1024 - 128) / per_record))
            for repeat in range(3):
                prompt, expected = prompt_for(count, context + repeat)
                response, metrics = request(
                    prompt, context, 128, args.activity_dsn_file, 12 * 1024**3
                )
                try:
                    actual = json.loads(
                        response.strip().removeprefix("```json").removesuffix("```")
                    )
                except ValueError:
                    actual = {}
                if not isinstance(actual, dict):
                    actual = {}
                metrics.update(
                    kind="retrieval",
                    repeat=repeat,
                    correct_facts=sum(actual.get(k) == v for k, v in expected.items()),
                    total_facts=3,
                    synthetic_records=count,
                )
                report["runs"].append(metrics)
                save()
            response, metrics = request(
                f"Generation trial {context}: write a detailed numbered list of 80 entirely "
                "synthetic workshop planning tips. Do not include personal names. Keep writing "
                "until all80 are covered.",
                context,
                512 if context == 4096 else 2048,
                args.activity_dsn_file,
                12 * 1024**3,
            )
            metrics.update(kind="generation_capacity", response_characters=len(response))
            report["runs"].append(metrics)
            report["services_after_context"] = services()
            if not all(report["services_after_context"].values()):
                raise RuntimeError("service_health_changed")
            save()
        report["status"] = "complete"
    except Exception:
        benchmark_failed = True
        report["status"] = "stopped_by_guard_or_error"
        raise
    finally:
        finalization_failed = False
        try:
            report["restored_state"] = restore_residency(previous_context, args.activity_dsn_file)
            report["restoration_status"] = "complete"
        except Exception:  # noqa: BLE001 -- cleanup failure must not skip the stopped report
            finalization_failed = True
            report["status"] = "stopped_by_guard_or_error"
            report["restored_state"] = "restoration_failed"
            report["restoration_status"] = "failed"
        report["finished_at"] = datetime.now(UTC).isoformat()
        for key, probe in (("final_memory", memory), ("final_services", services)):
            try:
                report[key] = probe()
            except Exception:  # noqa: BLE001 -- report partial diagnostics without raw private errors
                finalization_failed = True
                report["status"] = "stopped_by_guard_or_error"
                report[key + "_status"] = "unavailable"
        save()
        if finalization_failed and not benchmark_failed:
            raise RuntimeError("benchmark_finalization_failed")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 -- private activity-connection CLI boundary
        raise SystemExit("synthetic_benchmark_failed; private diagnostics withheld") from None
