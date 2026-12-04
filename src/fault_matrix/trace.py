"""One run trace, written in the pinned OpenTelemetry GenAI shape faultgate reads.

The GenAI conventions have no released version and no schema URL; the spec lives in
``open-telemetry/semantic-conventions-genai``. We pin the attribute set below and write
only those names, so a trace means the same thing across runs of this project. The
commit is deliberately not invented: it could not be fetched and verified offline, so
``SEMCONV_COMMIT`` is a named placeholder to replace once the spec is reviewed.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:  # keeps the toy agent's import path free of pydantic
    from faultgate.trace import Trace

SEMCONV_REPO = "open-telemetry/semantic-conventions-genai"
SEMCONV_COMMIT = "unpinned"

ROOT_ATTRIBUTES = (
    "gen_ai.operation.name",
    "gen_ai.agent.name",
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "faultgate.termination",
)
TOOL_ATTRIBUTES = (
    "gen_ai.tool.name",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
)
MODEL_ATTRIBUTES = (
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.response.finish_reasons",
)
USAGE_ATTRIBUTES = (
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
)
SCORE_ATTRIBUTES = (
    "faultgate.scenario",
    "faultgate.cost_usd",
)
ATTRIBUTES = ROOT_ATTRIBUTES + TOOL_ATTRIBUTES + MODEL_ATTRIBUTES + USAGE_ATTRIBUTES + SCORE_ATTRIBUTES

EPOCH_BASE_NS = 1_700_000_000_000_000_000


@dataclass(frozen=True)
class ToolCall:
    """One tool execution, in the order it happened."""

    name: str
    arguments: Any = ""
    result: Any = ""
    error: str | None = None


@dataclass(frozen=True)
class TraceRecord:
    """The simple in-memory record one run trace is written from."""

    task: str
    answer: str
    agent: str = "agent"
    scenario: str | None = None
    model: str | None = None
    tool_calls: Sequence[ToolCall] = field(default_factory=tuple)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    latency_s: float | None = None
    error: str | None = None


def _payload(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _string(key: str, value: str) -> dict[str, Any]:
    return {"key": key, "value": {"stringValue": value}}


def _int(key: str, value: int) -> dict[str, Any]:
    return {"key": key, "value": {"intValue": str(value)}}


def _double(key: str, value: float) -> dict[str, Any]:
    return {"key": key, "value": {"doubleValue": float(value)}}


def _messages(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}], ensure_ascii=False)


def build_doc(
    record: TraceRecord,
    *,
    trace_id: str | None = None,
    span_ids: Sequence[str] | None = None,
    start_ns: int | None = None,
    service: str = "fault-matrix",
) -> dict[str, Any]:
    """Build the OTLP/JSON document: root ``invoke_agent``, one ``chat``, a tool span per call."""
    calls = list(record.tool_calls)
    if span_ids is None:
        root_id, chat_id = secrets.token_hex(8), secrets.token_hex(8)
        tool_ids = [secrets.token_hex(8) for _ in calls]
    else:
        root_id, chat_id, *tool_ids = span_ids
    trace_id = trace_id or secrets.token_hex(16)
    start_ns = time.time_ns() if start_ns is None else start_ns

    duration_ns = int(round((record.latency_s or 0.0) * 1_000_000_000))
    slot_ns = duration_ns // (len(calls) + 2)
    span_dur_ns = max(1000, slot_ns - 1000)
    root_end_ns = start_ns + duration_ns

    root_attrs = [
        _string("gen_ai.operation.name", "invoke_agent"),
        _string("gen_ai.agent.name", record.agent),
    ]
    if record.scenario:
        root_attrs.append(_string("faultgate.scenario", record.scenario))
    if record.model:
        root_attrs.append(_string("gen_ai.request.model", record.model))
    if record.cost_usd is not None:
        root_attrs.append(_double("faultgate.cost_usd", record.cost_usd))
    root_attrs.append(_string("gen_ai.input.messages", _messages("user", record.task)))
    root_attrs.append(_string("gen_ai.output.messages", _messages("assistant", record.answer)))

    root_span = {
        "traceId": trace_id,
        "spanId": root_id,
        "name": f"invoke_agent {record.agent}",
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(root_end_ns),
        "attributes": root_attrs,
        "status": {"code": 2, "message": record.error} if record.error else {"code": 1},
    }

    chat_start_ns = start_ns + slot_ns // 2
    chat_attrs = [_string("gen_ai.operation.name", "chat")]
    if record.input_tokens:
        chat_attrs.append(_int("gen_ai.usage.input_tokens", record.input_tokens))
    if record.output_tokens:
        chat_attrs.append(_int("gen_ai.usage.output_tokens", record.output_tokens))
    chat_span = {
        "traceId": trace_id,
        "spanId": chat_id,
        "parentSpanId": root_id,
        "name": f"chat {record.model}" if record.model else "chat",
        "kind": 1,
        "startTimeUnixNano": str(chat_start_ns),
        "endTimeUnixNano": str(chat_start_ns + span_dur_ns),
        "attributes": chat_attrs,
        "status": {"code": 1},
    }

    spans = [root_span, chat_span]
    for i, call in enumerate(calls):
        tool_start_ns = start_ns + (i + 1) * slot_ns
        spans.append(
            {
                "traceId": trace_id,
                "spanId": tool_ids[i],
                "parentSpanId": root_id,
                "name": f"execute_tool {call.name}",
                "kind": 1,
                "startTimeUnixNano": str(tool_start_ns),
                "endTimeUnixNano": str(tool_start_ns + span_dur_ns),
                "attributes": [
                    _string("gen_ai.operation.name", "execute_tool"),
                    _string("gen_ai.tool.name", call.name),
                    _string("gen_ai.tool.call.arguments", _payload(call.arguments)),
                    _string("gen_ai.tool.call.result", _payload(call.result)),
                ],
                "status": {"code": 2, "message": call.error} if call.error else {"code": 1},
            }
        )

    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [_string("service.name", service)]},
                "scopeSpans": [{"scope": {"name": service}, "spans": spans}],
            }
        ]
    }


def write_trace(
    path: str | Path,
    record: TraceRecord,
    *,
    trace_id: str | None = None,
    span_ids: Sequence[str] | None = None,
    start_ns: int | None = None,
    service: str = "fault-matrix",
) -> None:
    """Atomically write one OTLP/JSON trace file."""
    doc = build_doc(
        record, trace_id=trace_id, span_ids=span_ids, start_ns=start_ns, service=service
    )
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = Path(str(out_path) + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    os.replace(tmp_path, out_path)


def tool_call_lines(source: "Trace | str | Path", fmt: str = "auto") -> str:
    """The tool calls as the judge payload's numbered lines: ``n. name(args) -> result``."""
    if isinstance(source, (str, Path)):
        from faultgate.formats import load

        traces = load(source, fmt)
        trace = traces[0] if traces else None
    else:
        trace = source
    if trace is None:
        return ""
    return "\n".join(f"{i}. {s.tool}({s.arguments}) -> {s.result}" for i, s in enumerate(trace.steps, 1))
