"""One trace from the orchestrator's side through A2A into an agent and on to MCP."""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from tests.agents.conftest import POLICY_URL, REQUESTER, agent_settings, policy_client, token_for
from tests.agents.fake_anchorag import running_anchorag
from tests.agents.test_policy_workflow import BREACH_RULE, TASK, assessment, issue, plan
from tests.llm import ScriptedLLM
from vendorgate.agents.policy.app import create_app
from vendorgate.domain import ReviewKind

# Where the GenAI conventions put prompt and reply text.
CONTENT_ATTRIBUTES = {
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
}


def by_name(spans: tuple[ReadableSpan, ...], name: str) -> list[ReadableSpan]:
    return [s for s in spans if s.name == name]


def ancestors(span: ReadableSpan, spans: tuple[ReadableSpan, ...]) -> Iterator[ReadableSpan]:
    by_id = {s.context.span_id: s for s in spans if s.context is not None}
    while span.parent is not None and span.parent.span_id in by_id:
        span = by_id[span.parent.span_id]
        yield span


async def test_a_review_is_one_trace_across_a2a_and_mcp(
    key_dir: Path, spans: InMemorySpanExporter
) -> None:
    scripted = ScriptedLLM(
        plan("vendors must notify a personal data breach within 48 hours"),
        assessment(issue(24, "breach_notification", BREACH_RULE, "high")),
    )
    tracer = trace.get_tracer("test")
    async with running_anchorag() as (mcp, _):
        app = create_app(agent_settings(key_dir), llm=scripted.llm, mcp_transport=mcp)
        FastAPIInstrumentor.instrument_app(app)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=POLICY_URL
        ) as http:
            HTTPXClientInstrumentor.instrument_client(http)
            with tracer.start_as_current_span("orchestrator review") as root:
                await policy_client(http).review(
                    ReviewKind.POLICY, TASK, token=token_for(key_dir, ReviewKind.POLICY)
                )
        FastAPIInstrumentor.uninstrument_app(app)

    finished = spans.get_finished_spans()
    trace_id = root.get_span_context().trace_id
    (review,) = by_name(finished, "review")
    (search,) = by_name(finished, "mcp search")
    (served,) = [s for s in by_name(finished, "tools/call search") if s.kind is SpanKind.SERVER]
    llm_calls = by_name(finished, "anthropic.messages.create")

    assert len(llm_calls) == 2
    for span in [review, search, served, *llm_calls]:
        assert span.context is not None
        assert span.context.trace_id == trace_id
        assert any(a.name == "review" for a in ancestors(span, finished)) or span is review
        assert any(a.name == "orchestrator review" for a in ancestors(span, finished))
    assert (review.attributes or {})["user.id"] == REQUESTER.sub
    assert (review.attributes or {})["vendorgate.llm_calls"] == 2
    assert (search.attributes or {})["gen_ai.tool.name"] == "search"
    # Prompt and reply text never reach a span.
    for span in llm_calls:
        assert not CONTENT_ATTRIBUTES & set(span.attributes or {})
    # The MCP server's own span joined the trace, under the agent's call.
    assert search in ancestors(served, finished)


@pytest.mark.usefixtures("spans")
async def test_a_failed_tool_call_marks_its_span(
    key_dir: Path, spans: InMemorySpanExporter
) -> None:
    settings = agent_settings(key_dir, anchorag_url="http://127.0.0.1:9/mcp", mcp_timeout_s=2)
    app = create_app(settings, llm=ScriptedLLM(plan("spend approval")).llm)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=POLICY_URL
    ) as http:
        with pytest.raises(Exception, match="search call failed"):
            await policy_client(http).review(
                ReviewKind.POLICY, TASK, token=token_for(key_dir, ReviewKind.POLICY)
            )

    (search,) = by_name(spans.get_finished_spans(), "mcp search")
    (review,) = by_name(spans.get_finished_spans(), "review")
    assert search.status.status_code is trace.StatusCode.ERROR
    assert review.status.status_code is trace.StatusCode.ERROR
