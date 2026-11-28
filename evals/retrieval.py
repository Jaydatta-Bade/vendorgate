"""Retrieval eval: does AnchorAG return the policy sections a query is about?

Scored separately from the Policy agent's answers, so a miss can be put down
to retrieval or to the model. No LLM is called; AnchorAG runs locally.
"""

import json
import statistics
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from evals.cases import DATASETS
from vendorgate.agents.common.mcp import MCPToolClient
from vendorgate.agents.policy.anchorag import ALLOWED_TOOLS, AnchorAG, PolicyChunk
from vendorgate.common.config import Settings

K = 5
EVAL_USER = "evals@vendorgate.local"


class RetrievalCase(BaseModel):
    """A query and the `"<document> § <section>"` labels a correct answer contains."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str = Field(min_length=1)
    expected: tuple[str, ...] = Field(min_length=1)


def load_retrieval_cases() -> list[RetrievalCase]:
    """Load `evals/datasets/retrieval.jsonl`."""
    path = DATASETS / "retrieval.jsonl"
    return [
        RetrievalCase.model_validate(json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


async def run_retrieval(settings: Settings) -> dict[str, Any]:
    """Recall@k, hit@1 and MRR over the retrieval set."""
    index = AnchorAG(
        MCPToolClient(
            str(settings.anchorag_url),
            allowed_tools=ALLOWED_TOOLS,
            timeout_s=settings.policy_search_timeout_s,
            max_argument_chars=settings.mcp_max_argument_chars,
        ),
        collection=settings.policy_collection,
        max_concurrent=settings.policy_search_concurrency,
    )
    rows = []
    for case in load_retrieval_cases():
        hits = await index.search(case.query, k=K, user=EVAL_USER)
        rows.append(score_retrieval(case, hits))
    summary = {
        f"recall_at_{K}": round(statistics.fmean(r["recall"] for r in rows), 4),
        "hit_at_1": round(statistics.fmean(r["hit_at_1"] for r in rows), 4),
        "mrr": round(statistics.fmean(r["reciprocal_rank"] for r in rows), 4),
        "queries": len(rows),
    }
    return {"summary": summary, "rows": rows}


def score_retrieval(case: RetrievalCase, hits: list[PolicyChunk]) -> dict[str, Any]:
    """Score one query's ranked hits against its expected sections."""
    labels = [label(h) for h in hits]
    expected = set(case.expected)
    ranks = [i for i, item in enumerate(labels, start=1) if item in expected]
    return {
        "query": case.query,
        "expected": list(case.expected),
        "retrieved": labels,
        "recall": len(expected & set(labels)) / len(expected),
        "hit_at_1": float(bool(labels) and labels[0] in expected),
        "reciprocal_rank": 1 / ranks[0] if ranks else 0.0,
    }


def label(chunk: PolicyChunk) -> str:
    """The section a chunk belongs to, as `"<document> § <section>"`."""
    return f"{chunk.document} § {chunk.section}" if chunk.section else chunk.document
