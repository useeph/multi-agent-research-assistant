"""Thin wrapper around the Anthropic Python SDK.

Every node calls `LLM.create(...)`, which makes swapping in a fake for tests
trivial. Defaults follow current API guidance:
  * model: claude-sonnet-5-5 (override with RA_MODEL or --model, e.g. claude-opus-5-5)
  * adaptive thinking (the default on these models; `thinking` is omitted)
  * effort via output_config
  * server-side refusal fallbacks (`fallbacks: "default"`, beta) on the Claude API
"""

from __future__ import annotations

import os
from typing import Any

DEFAULT_MODEL = os.environ.get("RA_MODEL", "claude-sonnet-5-5")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-1"}


class LLM:
    def __init__(self, model: str | None = None, effort: str = "medium", client: Any = None):
        self.model = model or DEFAULT_MODEL
        self.effort = effort
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client
        self.use_fallbacks = (
            os.environ.get("RA_FALLBACKS", "1") == "1" and self.model in FALLBACK_MODELS
        )

    def create(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 16000,
        json_schema: dict[str, Any] | None = None,
        tool_choice: dict[str, Any] | None = None,
    ) -> Any:
        output_config: dict[str, Any] = {"effort": self.effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_config=output_config,
        )
        if tools:
            kwargs["tools"] = tools
            if tool_choice is not None:  # only "auto"/"none": forced choice is a 400 on these models
                kwargs["tool_choice"] = tool_choice
        if self.use_fallbacks:
            return self.client.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks="default", **kwargs
            )
        return self.client.messages.create(**kwargs)


def text_of(message: Any) -> str:
    """Concatenate the text blocks of a response (ignores thinking/tool/fallback blocks)."""
    return "".join(b.text for b in message.content if getattr(b, "type", None) == "text")


def check_refusal(message: Any) -> None:
    if getattr(message, "stop_reason", None) == "refusal":
        details = getattr(message, "stop_details", None)
        raise RuntimeError(f"Claude declined the request (stop_details={details}).")
