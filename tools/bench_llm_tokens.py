"""Where the LLM time goes: prompt eval vs token generation.

Calls the Ollama HTTP API directly with the same prompt and payload the
project sends, so the response carries the token counts and the eval/generate
timings.

    uv run python tools/bench_llm_tokens.py
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests

import Functions.generation.expression_builder as eb
from Functions import constants as const
from Functions.catalog.data import CatalogBuilder
from Functions.generation.llm import readable

URL = "http://localhost:11434/api/chat"

SCOPE = {"region": "GLB", "delay": 1, "universe": "MINVOL1M"}
POOL = {
    "regions": ["GLB"],
    "pairs_by_region": {"GLB": [{"region": "GLB", "delay": 1}]},
    "universes": ["MINVOL1M"],
    "universes_by_pair": {("GLB", 1): ["MINVOL1M"]},
}


def build_sample():
    builder = CatalogBuilder(min_coverage=0.0, refetch_stale=False)
    b = eb.ExpressionBuilder(builder, POOL, [], 14, 2, 1)
    for _ in range(6):
        field_types, field_ids, scope, rows = b.draw_fields(3)
        if not field_ids:
            continue
        profile = b.build(field_ids, field_types, field_meta=rows, scope=scope)
        operators = [{"name": "ts_rank", "description": "rank over window"},
                     {"name": "ts_mean", "description": "mean over window"},
                     {"name": "ts_rank", "description": "rank over window"}]
        return profile, operators
    raise RuntimeError("no sample drawn")


def readable_request(profile, operators, num_predict=None, num_ctx=None):
    source = profile["expression"].strip()
    root = readable.FastExprParser(source).parse()
    available = readable.candidate_nodes(root, source, 60)
    operator_names = {readable.operator_name(n) for n in readable.walk(root) if n.kind == "call"}
    operator_names |= {str(row.get("name")) for row in readable.operator_rows(operators)}
    required = readable.deterministic_choices(
        root, available, source, 12, extra_forbidden=operator_names)
    field_meta = {f["fieldid"]: f for f in profile["data"]["fields"]}
    payload = readable.model_payload(source, profile, operators, root, available, field_meta)
    payload["requested_node_ids"] = [alias.node_id for alias in required]
    payload["forbidden_alias_names"] = sorted(
        readable.original_identifiers(source) | const.RESERVED | operator_names)
    payload["requirement"] = "Suggest only names for requested_node_ids. Do not write code."
    return {
        "model": "qwen3.5:0.8b",
        "stream": False,
        "format": {
            "type": "json_schema",
            "json_schema": {
                "name": "Plan",
                "schema": {
                    "type": "object",
                    "properties": {
                        "implementation": {"type": "string"},
                        "hypothesis": {"type": "string"},
                        "hint": {"type": "string"},
                        "aliases": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "node_id": {"type": "string"},
                                    "name": {"type": "string"},
                                },
                                "required": ["node_id", "name"],
                            },
                        },
                    },
                    "required": ["implementation", "hypothesis"],
                },
            },
        },
        "messages": [
            {"role": "system", "content": const.READABLE_PROMPT},
            {"role": "user", "content": "Return JSON. Input:\n"
             + json.dumps(payload, default=str, separators=(",", ":"))},
        ],
        "options": {"temperature": 0.3},
    }, payload


def description_request(profile, operators, num_predict=None, num_ctx=None):
    from Functions.generation.llm.description import build_payload
    payload = build_payload(profile["expression"], profile, operators)
    return {
        "model": "lfm3:latest",
        "stream": False,
        "messages": [
            {"role": "system", "content": const.DESCRIPTION_PROMPT},
            {"role": "user", "content": "Return the three labelled lines. Input:\n"
             + json.dumps(payload, default=str, separators=(",", ":"))},
        ],
        "options": {"temperature": 0.3},
    }, payload


def call(body):
    t0 = time.perf_counter()
    response = requests.post(URL, json=body, timeout=300)
    wall = time.perf_counter() - t0
    data = response.json()
    return wall, data


def report(label, wall, data, payload):
    message = data.get("message", {})
    content = message.get("content", "") or ""
    prompt_count = data.get("prompt_eval_count") or 0
    gen_count = data.get("eval_count") or 0
    evals = data.get("prompt_eval_duration", 0) / 1e9
    gens = data.get("eval_duration", 0) / 1e9
    think = message.get("thinking") or ""
    print(f"{label:34s} wall {wall:6.2f}s | prompt {prompt_count:5d} tok "
          f"({evals:5.2f}s) | gen {gen_count:5d} tok ({gens:5.2f}s) "
          f"| out {len(content):5d} ch | thinking {len(think):5d} ch")
    return gen_count


def main():
    profile, operators = build_sample()
    print(f"expression: {profile['expression'][:120]}\n")

    body, payload = readable_request(profile, operators)
    print(f"readable payload: {len(json.dumps(payload, default=str))} chars | "
          f"system prompt {len(const.READABLE_PROMPT)} chars")
    wall, data = call(body)
    report("readable (as shipped)", wall, data, payload)

    body, payload = description_request(profile, operators)
    print(f"\ndescription payload: {len(json.dumps(payload, default=str))} chars | "
          f"system prompt {len(const.DESCRIPTION_PROMPT)} chars")
    wall, data = call(body)
    report("description (as shipped)", wall, data, payload)


if __name__ == "__main__":
    main()
