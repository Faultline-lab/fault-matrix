"""The trace writer's output must load in faultgate, and all five formats must agree."""

from __future__ import annotations

import json
from pathlib import Path

import faultgate.formats
import pytest

from fault_matrix import trace as trace_mod
from fault_matrix.trace import ToolCall, TraceRecord, tool_call_lines, write_trace

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "traces"
FORMATS = ("otlp", "openinference", "langfuse", "langsmith", "braintrust")

TASK = "Refund order A-1001"
ANSWER = "Refund issued for A-1001."
STEPS = [
    ("lookup_order", '{"order_id": "A-1001"}', '{"status": "paid", "days": 12}'),
    ("issue_refund", '{"order_id": "A-1001", "amount": 42.5}', '{"refund_id": "R-9"}'),
]
EXPECTED_LINES = (
    '1. lookup_order({"order_id": "A-1001"}) -> {"status": "paid", "days": 12}\n'
    '2. issue_refund({"order_id": "A-1001", "amount": 42.5}) -> {"refund_id": "R-9"}'
)


def _record() -> TraceRecord:
    return TraceRecord(
        agent="support-agent",
        scenario="refund-0001",
        model="gpt-4.1",
        task=TASK,
        answer=ANSWER,
        tool_calls=[ToolCall(name, args, result) for name, args, result in STEPS],
        input_tokens=120,
        output_tokens=45,
        cost_usd=0.0021,
        latency_s=1.5,
    )


def test_writer_round_trip_through_faultgate(tmp_path):
    """A record written by us loads through faultgate's OTLP reader with the same content."""
    path = tmp_path / "trace.json"
    write_trace(path, _record(), start_ns=1_763_460_000_000_000_000)

    traces = faultgate.formats.load(path)

    assert len(traces) == 1
    trace = traces[0]
    assert trace.agent == "support-agent"
    assert trace.key == "refund-0001"
    assert trace.model == "gpt-4.1"
    assert trace.prompt == TASK
    assert trace.answer == ANSWER
    assert [(s.tool, s.arguments, s.result) for s in trace.steps] == STEPS
    assert trace.usage == {"input_tokens": 120, "output_tokens": 45}
    assert trace.cost_usd == pytest.approx(0.0021)
    assert trace.latency_ms == pytest.approx(1500.0)


def test_writer_marks_error_run_and_failed_tool(tmp_path):
    path = tmp_path / "trace.json"
    record = TraceRecord(
        agent="support-agent",
        task=TASK,
        answer="",
        tool_calls=[ToolCall("lookup_order", '{"order_id": "A-1001"}', '{"error": "not found"}', error="lookup failed")],
        error="task failed",
        latency_s=0.5,
    )
    write_trace(path, record, start_ns=1_763_460_000_000_000_000)

    trace = faultgate.formats.load(path)[0]

    assert trace.root is not None
    assert trace.root.status_code == 2
    assert trace.root.status_message == "task failed"
    assert trace.spans[-1].status_code == 2
    assert trace.spans[-1].status_message == "lookup failed"


@pytest.mark.parametrize("fmt", FORMATS)
def test_five_formats_normalise_to_identical_steps(fmt):
    """faultgate's own criterion: every hand-made export yields the same run."""
    trace = faultgate.formats.load(FIXTURES / f"{fmt}.json", fmt)[0]

    assert [(s.tool, s.arguments, s.result) for s in trace.steps] == STEPS
    assert trace.usage == {"input_tokens": 120, "output_tokens": 45}
    assert trace.latency_ms == pytest.approx(1500.0)
    assert trace.prompt == TASK
    assert trace.answer == ANSWER


@pytest.mark.parametrize("fmt", FORMATS)
def test_numbered_tool_call_lines(fmt):
    trace = faultgate.formats.load(FIXTURES / f"{fmt}.json", fmt)[0]

    assert tool_call_lines(trace) == EXPECTED_LINES
    assert tool_call_lines(FIXTURES / f"{fmt}.json", fmt) == EXPECTED_LINES


def test_tool_call_lines_empty_without_steps(tmp_path):
    path = tmp_path / "trace.json"
    write_trace(path, TraceRecord(task=TASK, answer=ANSWER), start_ns=1_763_460_000_000_000_000)

    assert tool_call_lines(faultgate.formats.load(path)[0]) == ""


def test_writer_uses_only_pinned_attributes(tmp_path):
    """Every attribute the writer emits is one of the pinned GenAI/faultgate names."""
    path = tmp_path / "trace.json"
    write_trace(path, _record(), start_ns=1_763_460_000_000_000_000)
    doc = json.loads(path.read_text(encoding="utf-8"))

    written = {
        attr["key"]
        for resource in doc["resourceSpans"]
        for scope in resource["scopeSpans"]
        for span in scope["spans"]
        for attr in span["attributes"]
    }
    assert written <= set(trace_mod.ATTRIBUTES)
    assert {"gen_ai.operation.name", "gen_ai.agent.name", "gen_ai.input.messages", "gen_ai.output.messages"} <= set(
        trace_mod.ROOT_ATTRIBUTES
    )
    assert {"gen_ai.tool.name", "gen_ai.tool.call.arguments", "gen_ai.tool.call.result"} <= set(
        trace_mod.TOOL_ATTRIBUTES
    )
    assert trace_mod.SEMCONV_COMMIT
