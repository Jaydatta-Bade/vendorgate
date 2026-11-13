"""The compiled graph and the diagram in docs/ARCHITECTURE.md must not drift."""

import re
from pathlib import Path

from vendorgate.orchestrator.graph import build_graph

ARCHITECTURE = Path(__file__).parents[2] / "docs" / "ARCHITECTURE.md"
_EDGE = re.compile(
    r"^\s*(?P<source>\w+)(?:\(\[\w+\]\))?\s*"
    r"(?P<arrow>-->|--\s*\"[^\"]*\"\s*-->|-\.->|-\.\s*\"[^\"]*\"\s*\.->)\s*"
    r"(?P<target>\w+)(?:\(\[\w+\]\))?\s*$"
)
_LANGGRAPH_NAMES = {"__start__": "START", "__end__": "END"}

type Edge = tuple[str, str, bool]


def documented_edges() -> set[Edge]:
    text = ARCHITECTURE.read_text(encoding="utf-8")
    block = text.split("```mermaid\nflowchart TD\n", 1)[1].split("```", 1)[0]
    edges = set()
    for line in block.splitlines():
        match = _EDGE.match(line)
        assert match, f"unparsed diagram line: {line!r}"
        dotted = match["arrow"].startswith("-.")
        edges.add((match["source"], match["target"], dotted))
    return edges


def compiled_edges() -> set[Edge]:
    graph = build_graph().get_graph()
    return {
        (
            _LANGGRAPH_NAMES.get(edge.source, edge.source),
            _LANGGRAPH_NAMES.get(edge.target, edge.target),
            edge.conditional,
        )
        for edge in graph.edges
    }


def test_architecture_diagram_matches_compiled_graph() -> None:
    assert documented_edges() == compiled_edges()


def test_graph_has_no_cycles() -> None:
    edges = {(source, target) for source, target, _ in compiled_edges()}
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> None:
        assert node not in visiting, f"cycle through {node}"
        if node in done:
            return
        visiting.add(node)
        for source, target in edges:
            if source == node:
                visit(target)
        visiting.remove(node)
        done.add(node)

    visit("START")
    assert "END" in done
