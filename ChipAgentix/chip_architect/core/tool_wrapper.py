"""
chip_architect/core/tool_wrapper.py
====================================
Abstract base class for every EDA tool adapter.

Pattern:
  1. All 14 agents import concrete wrappers that inherit this class.
  2. .run() dispatches to _run_oss() or _run_commercial() based on tier.
  3. Every invocation writes a ToolRecord to DesignState.tool_log.
  4. Retry logic (tenacity) wraps every external subprocess call.

RULE: No agent may shell out to an EDA tool directly.
      All tool calls MUST go through a subclass of EDAToolWrapper.
"""

from __future__ import annotations

import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import structlog
from tenacity import retry, stop_after_attempt, wait_exponential

from chip_architect.core.state import DesignStageEnum, DesignState, ToolRecord, ToolTierEnum

logger = structlog.get_logger(__name__)


@dataclass
class ToolResult:
    """Return value of every tool wrapper invocation."""

    success: bool
    stdout: str = ""
    stderr: str = ""
    outputs: dict[str, str] = field(default_factory=dict)   # label → path/value
    metrics: dict[str, float] = field(default_factory=dict) # label → value
    runtime_seconds: float = 0.0
    tier_used: ToolTierEnum = ToolTierEnum.T1_OSS_ONLY


class EDAToolWrapper(ABC):
    """
    Abstract base for all EDA tool adapters.

    Subclasses must implement:
      _run_oss(inputs)        → ToolResult
      _run_commercial(inputs) → ToolResult   (may raise NotImplementedError for pure-OSS tools)
      _validate_oss(result)   → bool         (T2: lightweight commercial sanity check)
    """

    #: Override in subclasses with the canonical tool name
    tool_name: str = "unknown_tool"
    #: Override to declare which design stage this tool belongs to
    stage: DesignStageEnum = DesignStageEnum.INIT

    def __init__(
        self,
        tier: ToolTierEnum = ToolTierEnum.T1_OSS_ONLY,
        max_retries: int = 3,
        timeout_seconds: int = 3600,
    ) -> None:
        self.tier = tier
        self.max_retries = max_retries
        self.timeout_seconds = timeout_seconds
        self._log = structlog.get_logger(self.__class__.__name__)

    # ── Public API ────────────────────────────────────────────────────────────

    def run(self, inputs: dict[str, Any], state: Optional[DesignState] = None) -> ToolResult:
        """
        Dispatch to OSS or commercial path based on self.tier.
        Always writes a ToolRecord to state.tool_log if state is provided.
        """
        start = time.monotonic()
        result: ToolResult

        try:
            if self.tier == ToolTierEnum.T1_OSS_ONLY:
                result = self._run_oss(inputs)

            elif self.tier == ToolTierEnum.T2_OSS_VALIDATED:
                result = self._run_oss(inputs)
                if result.success:
                    validated = self._validate_oss(result)
                    if not validated:
                        self._log.warning("T2 validation failed — OSS result may be inaccurate")
                        result.success = False

            elif self.tier == ToolTierEnum.T3_HYBRID:
                result = self._run_oss(inputs)
                if not result.success:
                    self._log.info("OSS failed — escalating to commercial (T3)")
                    result = self._run_commercial(inputs)
                    result.tier_used = ToolTierEnum.T3_HYBRID

            elif self.tier == ToolTierEnum.T4_COMMERCIAL:
                # OSS pre-screen (ignore failure) then commercial
                try:
                    self._run_oss(inputs)   # for divergence tracking only
                except Exception:
                    pass
                result = self._run_commercial(inputs)
                result.tier_used = ToolTierEnum.T4_COMMERCIAL

            else:
                raise ValueError(f"Unknown tier: {self.tier}")

        except Exception as exc:
            self._log.error("Tool invocation failed", tool=self.tool_name, exc=str(exc))
            result = ToolResult(success=False, stderr=str(exc))

        result.runtime_seconds = time.monotonic() - start

        # Write audit record
        if state is not None:
            state.append_tool_record(
                ToolRecord(
                    tool_name=self.tool_name,
                    tier=result.tier_used,
                    stage=self.stage,
                    inputs={k: str(v) for k, v in inputs.items()},
                    outputs=result.outputs,
                    success=result.success,
                    runtime_seconds=result.runtime_seconds,
                    metric_snapshot=result.metrics,
                )
            )

        self._log.info(
            "Tool done",
            tool=self.tool_name,
            tier=result.tier_used,
            success=result.success,
            runtime=f"{result.runtime_seconds:.1f}s",
        )
        return result

    # ── Abstract methods ──────────────────────────────────────────────────────

    @abstractmethod
    def _run_oss(self, inputs: dict[str, Any]) -> ToolResult:
        """Execute the open-source path. Must raise on unrecoverable error."""
        ...

    @abstractmethod
    def _run_commercial(self, inputs: dict[str, Any]) -> ToolResult:
        """
        Execute the commercial path.
        Raise NotImplementedError for tools with no commercial equivalent.
        """
        ...

    def _validate_oss(self, result: ToolResult) -> bool:
        """
        T2 sanity check: quick commercial validation of OSS result.
        Override in subclasses that support T2.
        Default: always passes (safe for T1-only tools).
        """
        return True

    # ── Utilities for subclasses ──────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    def _shell(
        self,
        cmd: list[str],
        cwd: Optional[Path] = None,
        timeout: Optional[int] = None,
    ) -> tuple[int, str, str]:
        """
        Run a subprocess with retry logic.
        Returns (returncode, stdout, stderr).
        """
        self._log.debug("Shell", cmd=" ".join(cmd))
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=cwd,
            timeout=timeout or self.timeout_seconds,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def _require_bin(self, bin_path: str) -> None:
        """Assert the tool binary exists at the configured path."""
        import shutil
        if not shutil.which(bin_path):
            raise FileNotFoundError(
                f"Tool binary not found: {bin_path!r}. "
                f"Check your .env or system PATH."
            )
