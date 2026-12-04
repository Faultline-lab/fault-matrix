"""CLI the demo's faultmatrix.yaml runs: one SIMULATED refund-agent trace per ticket."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fault_matrix import trace as trace_format
from fault_matrix.demo.simulator import simulate

AGENT_NAME = "SIMULATED refund agent"
EPOCH_BASE_NS = 1_700_000_000_000_000_000


def _ids(options: dict[str, str], scenario: str, seed: int) -> tuple[str, list[str], int]:
    import hashlib
    import random

    payload = json.dumps(
        {"options": options, "scenario": scenario, "seed": seed},
        sort_keys=True,
        separators=(",", ":"),
    )
    rng = random.Random(int(hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16], 16))
    trace_id = f"{rng.getrandbits(128):032x}"
    ids = [f"{rng.getrandbits(64):016x}" for _ in range(2)]
    start_ns = EPOCH_BASE_NS + rng.randint(0, 1_000_000_000)
    return trace_id, ids, start_ns


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SIMULATED refund agent (offline demo)")
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--rules", required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--task", required=True, help="Task file written by the runner")
    parser.add_argument("--out", required=True, help="Trace JSON path")
    args = parser.parse_args(argv)

    # The question and the facts come from the runner's task file, like any other agent.
    row = json.loads(Path(args.task).read_text(encoding="utf-8"))
    task = row["task"]
    options = {"model": args.model, "prompt": args.prompt, "rules": args.rules}

    result = simulate(options, args.scenario, args.seed, task)

    calls = [
        trace_format.ToolCall(
            name=call["name"],
            arguments=json.dumps(call["arguments"], ensure_ascii=False, sort_keys=True),
            result=json.dumps(call["result"], ensure_ascii=False, sort_keys=True),
        )
        for call in result["tool_calls"]
    ]
    record = trace_format.TraceRecord(
        agent=AGENT_NAME,
        scenario=args.scenario,
        model=args.model,
        task=str(task.get("message", "")),
        answer=result["answer"],
        tool_calls=calls,
        input_tokens=result["input_tokens"],
        output_tokens=result["output_tokens"],
        cost_usd=result["cost_usd"],
        latency_s=result["latency_s"],
    )

    # Two ids for the root and chat spans, one for every tool span.
    trace_id, span_ids, start_ns = _ids(options, args.scenario, args.seed)
    span_ids += [f"{i:016x}" for i in range(1, len(calls) + 1)]
    trace_format.write_trace(
        args.out,
        record,
        trace_id=trace_id,
        span_ids=span_ids,
        start_ns=start_ns,
        service="fault-matrix-demo",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
