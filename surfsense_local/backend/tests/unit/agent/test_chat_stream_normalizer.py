import json

import pytest

from modules.agent.model_endpoint.chat_stream_normalizer import ChatStreamNormalizer

pytestmark = pytest.mark.unit


def test_defers_premature_finish_reason_across_parallel_gemini_tool_chunks() -> None:
    """new-api emits finish_reason='tool_calls' on chunk 1 and sends tool index 2
    plus content='' on chunk 2, which @ai-sdk/openai rejects without normalization."""
    normalizer = ChatStreamNormalizer()
    chunk_1 = {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 1796181038,
        "model": "gemini-4-hydrogen",
        "choices": [
            {
                "index": 0,
                "delta": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "read", "arguments": '{"path":"a.md"}'},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
    }
    chunk_2 = {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 1796181039,
        "model": "gemini-4-hydrogen",
        "choices": [
            {
                "index": 0,
                "delta": {
                    "content": "",
                    "tool_calls": [
                        {
                            "index": 1,
                            "id": "call_2",
                            "type": "function",
                            "function": {
                                "name": "surfsense_search_sources",
                                "arguments": '{"query":"麦基"}',
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }

    frames = [
        *normalizer.feed_line(f"data: {json.dumps(chunk_1)}"),
        *normalizer.feed_line(f"data: {json.dumps(chunk_2)}"),
        *normalizer.feed_line("data: [DONE]"),
    ]

    assert frames[-1] == "data: [DONE]\n\n"
    events = [json.loads(f[len("data: ") :]) for f in frames[:-1]]
    assert len(events) == 3

    # Neither tool delta frame has finish_reason or empty content=""
    assert events[0]["choices"][0]["finish_reason"] is None
    assert "content" not in events[0]["choices"][0]["delta"]
    assert events[0]["choices"][0]["delta"]["tool_calls"][0]["id"] == "call_1"

    assert events[1]["choices"][0]["finish_reason"] is None
    assert "content" not in events[1]["choices"][0]["delta"]
    assert events[1]["choices"][0]["delta"]["tool_calls"][0]["id"] == "call_2"

    # Single terminal frame carries finish_reason="tool_calls", empty delta, and usage
    assert events[2]["choices"][0]["delta"] == {}
    assert events[2]["choices"][0]["finish_reason"] == "tool_calls"
    assert events[2]["usage"]["total_tokens"] == 120
