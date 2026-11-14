"""A real `StructuredLLM` over a mocked Anthropic transport, for agent tests."""

import json
from typing import Any

import anthropic
import httpx2

from vendorgate.llm import StructuredLLM

MODEL = "claude-test-model"


class ScriptedLLM:
    """Replies to each call with the next scripted output and keeps the requests."""

    def __init__(self, *replies: dict[str, Any] | str, output_tokens: int = 200) -> None:
        self._replies = list(replies)
        self._output_tokens = output_tokens
        self.requests: list[dict[str, Any]] = []
        client = anthropic.AsyncAnthropic(
            api_key="test-key",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(
                transport=httpx2.MockTransport(self._handle)
            ),
        )
        self.llm = StructuredLLM(client, model=MODEL, effort="low", max_tokens=4_096)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        reply = self._replies.pop(0)
        if isinstance(reply, str):
            return httpx2.Response(
                500, json={"type": "error", "error": {"type": "api_error", "message": reply}}
            )
        return httpx2.Response(
            200,
            json={
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": MODEL,
                "content": [{"type": "text", "text": json.dumps(reply)}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": self._output_tokens},
            },
        )
