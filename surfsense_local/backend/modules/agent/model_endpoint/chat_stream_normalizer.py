"""Normalize non-conformant OpenAI chat.completion.chunk SSE streams (e.g. new-api
translating Gemini parallel tool calls) so finish_reason never precedes delta chunks."""

import json
from typing import Any

_DONE = "data: [DONE]"


class ChatStreamNormalizer:
    """Holds finish_reason until [DONE]/EOF and strips empty delta.content after/with tools."""

    def __init__(self) -> None:
        self._finish_reason: str | None = None
        self._saw_tool_calls = False
        self._usage: dict[str, Any] | None = None
        self._envelope: dict[str, Any] | None = None
        self._active = False
        self._flushed = False

    def needs_rewrite(self, raw_piece: str) -> bool:
        """Fast check: keep well-formed single-finish streams byte-for-byte untouched."""
        if self._active:
            return True
        if '"finish_reason":"' in raw_piece or '"finish_reason": "' in raw_piece:
            self._active = True
            return True
        if '"tool_calls"' in raw_piece or '"usage"' in raw_piece:
            self._active = True
            return True
        return False

    def feed_line(self, line: str) -> list[str]:
        stripped = line.strip()
        if not stripped:
            return []
        if stripped == _DONE:
            return [*self.flush(), f"{_DONE}\n\n"]
        if not stripped.startswith("data:"):
            return [f"{stripped}\n"]

        payload_text = stripped[len("data:") :].strip()
        try:
            event = json.loads(payload_text)
        except ValueError:
            return [f"{stripped}\n\n"]

        if not isinstance(event, dict) or "choices" not in event:
            return [f"data: {json.dumps(event, ensure_ascii=False)}\n\n"]

        if isinstance(event.get("usage"), dict):
            self._usage = event["usage"]

        self._envelope = {
            k: v for k, v in event.items() if k not in ("choices", "usage")
        }

        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            return []

        out_choices: list[dict[str, Any]] = []
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            reason = choice.get("finish_reason")
            if isinstance(reason, str) and reason:
                self._finish_reason = reason

            raw_delta = choice.get("delta")
            delta = dict(raw_delta) if isinstance(raw_delta, dict) else {}

            if delta.get("tool_calls"):
                self._saw_tool_calls = True
                if delta.get("content") == "":
                    delta.pop("content", None)
            elif (
                delta.get("content") == ""
                and not delta.get("reasoning_content")
                and not delta.get("reasoning")
                and not delta.get("role")
            ):
                delta.pop("content", None)

            if not delta:
                continue

            cleaned_choice = {
                **choice,
                "delta": delta,
                "finish_reason": None,
            }
            out_choices.append(cleaned_choice)

        if not out_choices:
            return []

        clean_event = {**(self._envelope or {}), "choices": out_choices}
        return [f"data: {json.dumps(clean_event, ensure_ascii=False)}\n\n"]

    def flush(self) -> list[str]:
        if self._flushed:
            return []
        self._flushed = True
        if self._finish_reason is None and self._usage is None:
            return []

        base = self._envelope or {"object": "chat.completion.chunk"}
        reason = (
            "tool_calls"
            if self._saw_tool_calls and self._finish_reason in (None, "stop", "tool_calls")
            else (self._finish_reason or "stop")
        )
        final_event: dict[str, Any] = {
            **base,
            "choices": [
                {
                    "index": 0,
                    "delta": {},
                    "logprobs": None,
                    "finish_reason": reason,
                }
            ],
        }
        if self._usage is not None:
            final_event["usage"] = self._usage
        return [f"data: {json.dumps(final_event, ensure_ascii=False)}\n\n"]
