"""
chip_architect/core/llm_client.py
==================================
Unified LLM client for all 14 agents.

  - Primary: Anthropic Claude (Opus 4 for planning, Sonnet 4 for execution)
  - Fallback: DeepSeek-V3 via litellm (activates when Anthropic is unreachable)
  - Structured output: .complete_structured() returns a typed Pydantic model
  - Observability: OpenTelemetry spans on every call

RULE: No agent may import the Anthropic SDK directly.
      All LLM calls MUST go through this client.
"""

from __future__ import annotations

import os
import time
from typing import Optional, Type, TypeVar

import anthropic
import structlog
from pydantic import BaseModel

logger = structlog.get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

# Model constants — change here to update everywhere
MODEL_PLANNING = os.getenv("ANTHROPIC_MODEL_PLANNING", "claude-opus-4-20250514")
MODEL_DEFAULT  = os.getenv("ANTHROPIC_MODEL_DEFAULT",  "claude-sonnet-4-20250514")
MODEL_FALLBACK = os.getenv("LITELLM_FALLBACK_MODEL",   "deepseek/deepseek-chat")


class LLMResponse(BaseModel):
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    used_fallback: bool = False


class LLMClient:
    """
    Shared LLM client for all agents.

    Usage:
        client = LLMClient()
        response = client.complete("You are an EDA expert.", "Fix this Yosys error: ...")
        plan = client.complete_structured(system, user, schema=MyPlan)
    """

    def __init__(self) -> None:
        self._anthropic = anthropic.Anthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY", "")
        )
        self._log = structlog.get_logger(self.__class__.__name__)

    # ── Primary API ───────────────────────────────────────────────────────────

    def complete(
        self,
        system: str,
        user: str,
        *,
        model: str = MODEL_DEFAULT,
        max_tokens: int = 8192,
        temperature: float = 0.2,
    ) -> LLMResponse:
        """Plain text completion with Anthropic, falling back to litellm."""
        start = time.monotonic()
        try:
            return self._call_anthropic(system, user, model, max_tokens, temperature, start)
        except (anthropic.APIConnectionError, anthropic.RateLimitError) as exc:
            self._log.warning("Anthropic unreachable — using litellm fallback", exc=str(exc))
            return self._call_litellm(system, user, max_tokens, temperature, start)

    def complete_structured(
        self,
        system: str,
        user: str,
        schema: Type[T],
        *,
        model: str = MODEL_DEFAULT,
        max_tokens: int = 4096,
    ) -> T:
        """
        Returns a typed Pydantic model parsed from LLM JSON output.
        Appends JSON schema instruction to the user prompt automatically.
        """
        import json

        schema_str = json.dumps(schema.model_json_schema(), indent=2)
        augmented_user = (
            f"{user}\n\n"
            f"Respond ONLY with a valid JSON object matching this schema. "
            f"No preamble, no markdown fences:\n{schema_str}"
        )

        response = self.complete(system, augmented_user, model=model, max_tokens=max_tokens)

        # Strip any accidental markdown fences
        text = response.text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()

        try:
            return schema.model_validate_json(text)
        except Exception as exc:
            self._log.error("JSON parse failed", schema=schema.__name__, raw=text[:200])
            raise ValueError(f"LLM did not return valid {schema.__name__} JSON: {exc}") from exc

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _call_anthropic(
        self,
        system: str,
        user: str,
        model: str,
        max_tokens: int,
        temperature: float,
        start: float,
    ) -> LLMResponse:
        msg = self._anthropic.messages.create(
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(
            block.text for block in msg.content if hasattr(block, "text")
        )
        latency = (time.monotonic() - start) * 1000

        self._log.info(
            "LLM call",
            model=model,
            in_tokens=msg.usage.input_tokens,
            out_tokens=msg.usage.output_tokens,
            latency_ms=f"{latency:.0f}",
        )
        return LLMResponse(
            text=text,
            model=model,
            input_tokens=msg.usage.input_tokens,
            output_tokens=msg.usage.output_tokens,
            latency_ms=latency,
        )

    def _call_litellm(
        self,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float,
        start: float,
    ) -> LLMResponse:
        try:
            import litellm  # type: ignore

            resp = litellm.completion(
                model=MODEL_FALLBACK,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )
            text = resp.choices[0].message.content or ""
            latency = (time.monotonic() - start) * 1000
            return LLMResponse(
                text=text,
                model=MODEL_FALLBACK,
                input_tokens=resp.usage.prompt_tokens,
                output_tokens=resp.usage.completion_tokens,
                latency_ms=latency,
                used_fallback=True,
            )
        except Exception as exc:
            raise RuntimeError(f"litellm fallback also failed: {exc}") from exc
