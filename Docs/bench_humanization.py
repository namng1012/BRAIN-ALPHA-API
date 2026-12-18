"""Phase 2 Round 2: latency and residency of the Humanization candidates.

Measures four workloads on the same three fixtures, one request per fixture and
one workload at a time, so the numbers are not mixed:

    A. qwen3 only                 one Humanization request
    B. lfm12b only                one Humanization request
    C. lfm230m -> qwen3           one Readable Core request, then one Humanization
    D. lfm230m -> lfm12b          one Readable Core request, then one Humanization

Every workload is preceded by an eviction of all models (`keep_alive: 0`) so
the first request of a workload is a real cold start, and the residency after
each request is read from `/api/ps` rather than assumed. GPU memory is read
from `nvidia-smi` where present.

Usage:
    uv run ./Docs/bench_humanization.py           # all four workloads
    uv run ./Docs/bench_humanization.py C D       # the sequential ones

Results: `Docs/research/results/humanization-phase2-bench.json`.
"""

import json
import subprocess
import sys
import time
import urllib.request

import httpx

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

import humanize_alpha as hz  # noqa: E402
from eval_humanization import FIXTURES, SCOPE, profile_for  # noqa: E402

from Functions import constants as const  # noqa: E402
from Functions.catalog.operator_table import OperatorTable  # noqa: E402
from Functions.catalog.snapshot_cache import CatalogCache  # noqa: E402
from Functions.generation.llm.builder import ReadableAlphaBuilder  # noqa: E402
from Functions.generation.llm.deadline import Deadline  # noqa: E402
from Functions.generation.llm.models import BASE_URL, REQUEST_TIMEOUT_SECONDS, local_llm  # noqa: E402

# The two rejected candidates, kept here only so the Round 2 benchmark stays
# reproducible. They are not part of the active Humanization architecture.
CANDIDATES = {
    "qwen3": "qwen3:0.6b",
    "lfm12b": "LiquidAI/lfm2.5-1.2b-instruct:q4_0",
}


def candidate_llm(name, timeout=None):
    """A benchmark candidate as a copy of the shared instance, thinking disabled."""
    return local_llm(timeout=timeout).model_copy(update={
        "model": CANDIDATES[name],
        "num_ctx": 8192,
        "reasoning": False,
    })

RESULTS = __import__("pathlib").Path(__file__).resolve().parent / "research/results"
OUTPUT = RESULTS / "humanization-phase2-bench.json"
FIXTURE_NUMBERS = (1, 5, 6)
WORKLOADS = {
    "A": "qwen3 only",
    "B": "lfm12b only",
    "C": "lfm230m -> qwen3",
    "D": "lfm230m -> lfm12b",
}


def ollama(path, body=None):
    """One call to the Ollama API, as JSON."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{BASE_URL}{path}", data=data,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.loads(answer.read())


def evict(wait_seconds=20):
    """Unload every model so the next request is a cold start.

    The unload is asynchronous: `/api/ps` can still list a model right after
    the `keep_alive: 0` request returns, so the wait polls until it is gone
    (or gives up and says so) instead of assuming it.
    """
    for entry in ollama("/api/ps")["models"]:
        ollama("/api/generate", {"model": entry["model"], "keep_alive": 0})
    started = time.monotonic()
    while ollama("/api/ps")["models"]:
        if time.monotonic() - started > wait_seconds:
            print("  warning: a model is still resident after the eviction wait", flush=True)
            return
        time.sleep(0.5)


def residency():
    """What Ollama actually holds right now, by model."""
    return {
        entry["model"]: {
            "size": entry.get("size"),
            "size_vram": entry.get("size_vram"),
            "context_length": entry.get("context_length"),
        }
        for entry in ollama("/api/ps")["models"]
    }


def gpu_memory():
    """Used GPU memory in MiB, or None when nvidia-smi is not available."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip().splitlines()[0]
        return int(out)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def ram_memory():
    """Available system RAM in MiB, from /proc/meminfo (Linux)."""
    try:
        with open("/proc/meminfo") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def one_request(llm, material):
    """One Humanization request under the deadline the evaluation uses.

    Returns the outcome and the server-reported timings of whichever raw
    message came back, including the failed ones: a rejected word count is
    still a real request.
    """
    capture = {}
    started = time.monotonic()
    error = None
    try:
        hz.humanize(llm, material, Deadline(const.LLM_ALPHA_DEADLINE_SECONDS), record=capture)
    except (ValueError, TimeoutError, httpx.HTTPError) as failure:
        error = f"{type(failure).__name__}: {failure}"
    elapsed = time.monotonic() - started
    metadata = capture.get("metadata") or {}
    return {
        "ok": error is None,
        "error": error,
        "seconds": round(elapsed, 3),
        "prompt_eval_count": metadata.get("prompt_eval_count"),
        "eval_count": metadata.get("eval_count"),
        "load_ms": round((metadata.get("load_duration") or 0) / 1e6, 1),
        "prompt_ms": round((metadata.get("prompt_eval_duration") or 0) / 1e6, 1),
        "eval_ms": round((metadata.get("eval_duration") or 0) / 1e6, 1),
        "prefill_tps": _rate(metadata.get("prompt_eval_count"), metadata.get("prompt_eval_duration")),
        "decode_tps": _rate(metadata.get("eval_count"), metadata.get("eval_duration")),
    }


def _rate(count, duration_ns):
    """Tokens per second, or None when the server reported no count."""
    if not count or not duration_ns:
        return None
    return round(count / (duration_ns / 1e9), 1)


def fixtures():
    """The measured fixtures, with the material already built."""
    operators = OperatorTable.load()
    snapshot = CatalogCache().open(SCOPE, "MATRIX")
    built = []
    for index, (name, expression, _) in enumerate(FIXTURES, start=1):
        if index not in FIXTURE_NUMBERS:
            continue
        profile = profile_for(name, expression)
        built.append({
            "index": index,
            "name": name,
            "expression": expression,
            "profile": profile,
            "material": hz.materials(profile, operators, expression, snapshot=snapshot),
            "operators": operators,
        })
    return built


def run_workload(workload, samples):
    """Measure one workload: a cold start per fixture, then the request(s)."""
    planner = None
    if workload in ("C", "D"):
        planner = local_llm(timeout=REQUEST_TIMEOUT_SECONDS)
    humanizer = candidate_llm("qwen3" if workload in ("A", "C") else "lfm12b",
                                 timeout=REQUEST_TIMEOUT_SECONDS)
    records = []
    for sample in samples:
        evict()
        entry = {
            "workload": workload,
            "fixture": sample["index"],
            "before": {"residency": residency(), "gpu_memory": gpu_memory(),
                       "ram_available": ram_memory()},
        }
        readable = None
        if planner is not None:
            started = time.monotonic()
            readable = ReadableAlphaBuilder.explain(
                planner, sample["expression"], sample["profile"], sample["operators"],
                deadline=Deadline(const.LLM_ALPHA_DEADLINE_SECONDS))
            entry["readable_seconds"] = round(time.monotonic() - started, 3)
            entry["readable_ok"] = "IMPLEMENTATION:" in (readable or "")
            entry["readable_residency"] = residency()
        entry["humanization"] = one_request(humanizer, sample["material"])
        entry["after"] = {"residency": residency(), "gpu_memory": gpu_memory(),
                          "ram_available": ram_memory()}
        records.append(entry)
    return records


def main(argv):
    wanted = [arg.upper() for arg in argv] or list(WORKLOADS)
    samples = fixtures()
    results = []
    for workload in wanted:
        print(f"\n## Workload {workload}: {WORKLOADS[workload]}", flush=True)
        records = run_workload(workload, samples)
        results.extend(records)
        for record in records:
            human = record["humanization"]
            print(f"  fixture {record['fixture']}: cold {human['seconds']} s, "
                  f"load {human['load_ms']} ms, decode {human['decode_tps']} tok/s, "
                  f"ok {human['ok']}, residency after {sorted(record['after']['residency'])}",
                  flush=True)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nwritten: {OUTPUT.relative_to(OUTPUT.parents[3])}")


if __name__ == "__main__":
    main(sys.argv[1:])
