"""The LLM cost, split by what the model actually generates.

Three questions, one measurement each:
  1. is the generation dominated by a thinking trace the answer does not need?
  2. what does `think=False` do to it?
  3. what does a `num_predict` cap do to it?

The model is NOT changed: only the request parameters and the prompt.

    uv run python tools/bench_llm_think.py
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests

from Functions import constants as const

URL = "http://localhost:11434/api/chat"

SYSTEM = const.DESCRIPTION_PROMPT
USER = (
    "Return the three labelled lines. Input:\n"
    + json.dumps({
        "expression": "winsorize(ts_rank(ts_max_diff(imb5_score, 39),126), std=0.0110)",
        "fields": [{"fieldid": "imb5_score",
                    "description": "SHIELD-OIL composite score (0-1)",
                    "dataset": "imb5", "type": "MATRIX"}],
        "operators": [{"operator": "ts_rank", "level": "join",
                       "description": "rank over window", "config": {}}],
        "required_labels": list(const.LABELS),
    }, separators=(",", ":"))
)


def call(model, options=None, system=SYSTEM, user=USER, label=""):
    body = {"model": model, "stream": False,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}
    if options:
        body["options"] = options
    t0 = time.perf_counter()
    response = requests.post(URL, json=body, timeout=300)
    wall = time.perf_counter() - t0
    data = response.json()
    if "error" in data:
        print(f"{label:36s} ERROR: {data['error']}")
        return None
    message = data.get("message", {})
    content = message.get("content") or ""
    thinking = message.get("thinking") or ""
    print(f"{label:36s} wall {wall:6.2f}s | gen {data.get('eval_count', 0):5d} tok "
          f"({data.get('eval_duration', 0) / 1e9:6.2f}s) | out {len(content):5d} ch "
          f"| thinking {len(thinking):6d} ch")
    return data


def main():
    print("=== lfm3:latest (the description model) ===")
    call("lfm3:latest", {"temperature": 0.3}, label="as shipped (no think key)")
    call("lfm3:latest", {"temperature": 0.3, "think": False}, label="think=False")
    call("lfm3:latest", {"temperature": 0.3, "think": False, "num_predict": 400},
         label="think=False + num_predict=400")
    call("lfm3:latest", {"temperature": 0.3, "think": False, "num_predict": 300},
         label="think=False + num_predict=300")
    call("lfm3:latest", {"temperature": 0.3, "num_predict": 400},
         label="num_predict=400 only (think on)")

    print()
    print("=== qwen3.5:0.8b (the readable model) ===")
    call("qwen3.5:0.8b", {"temperature": 0.3, "think": False},
         system="You are a helpful assistant.", user="Say hello in one word.",
         label="plain chat, think=False")
    call("qwen3.5:0.8b", {"temperature": 0.3},
         system="You are a helpful assistant.", user="Say hello in one word.",
         label="plain chat, think on")


if __name__ == "__main__":
    main()
