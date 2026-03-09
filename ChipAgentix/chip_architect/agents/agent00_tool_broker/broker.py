"""
chip_architect/agents/agent00_tool_broker/broker.py
=====================================================
Tool Broker Agent — governs the four-tier tool policy for all pipeline stages.

Responsibilities:
  1. Assign a ToolTierEnum to every pipeline stage before execution.
  2. Update the OSS Capability Register after Agent 13 audit runs.
  3. Generate the Tier Report for G1 HITL gate review.

This agent runs before every pipeline dispatch. It is called by the Supervisor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import structlog

from chip_architect.core import (
    DesignStageEnum,
    DesignState,
    LLMClient,
    RAGClient,
    ToolTierEnum,
)

logger = structlog.get_logger(__name__)

# Default OSS divergence thresholds — overridden by Agent 13 updates
DEFAULT_THRESHOLDS: dict[str, float] = {
    DesignStageEnum.RTL: 0.0,           # OSS always primary
    DesignStageEnum.LINT: 0.0,
    DesignStageEnum.SYNTHESIS: 0.15,    # Yosys vs DC-Ultra
    DesignStageEnum.DFT: 0.40,          # DFT Compiler gap is large
    DesignStageEnum.FLOORPLAN: 0.20,
    DesignStageEnum.PLACEMENT: 0.20,
    DesignStageEnum.CTS: 0.15,
    DesignStageEnum.ROUTING: 0.25,
    DesignStageEnum.STA_POWER: 0.10,    # OpenSTA vs PrimeTime
    DesignStageEnum.PHYSICAL_VERIF: 0.05,
    DesignStageEnum.EXTRACTION: 0.08,
    DesignStageEnum.SIGNOFF: 0.0,       # Always T4 for production
    DesignStageEnum.EQUIV_VERIF: 0.0,
}

# Complexity thresholds for tier escalation
HYBRID_COMPLEXITY_THRESHOLD    = 0.55   # above this → T3
COMMERCIAL_COMPLEXITY_THRESHOLD = 0.80  # above this → T4


class ComplexityEstimator:
    """Estimates normalised design complexity [0.0 – 1.0] from DesignState."""

    WEIGHTS = {
        "loc":          0.20,   # Lines of RTL code
        "freq_mhz":     0.25,   # Target frequency
        "metal_layers": 0.20,   # PDK metal stack depth
        "bit_width":    0.15,   # Widest datapath
        "sram_count":   0.20,   # Number of SRAM macros
    }

    # Normalisation denominators (rough maxima)
    _NORM = {"loc": 200_000, "freq_mhz": 5000, "metal_layers": 18, "bit_width": 512, "sram_count": 64}

    def estimate(self, state: DesignState) -> float:
        # Gather raw features (defaults if not yet available)
        features = {
            "loc":          len(state.rtl_files) * 1000,   # placeholder: files × avg LoC
            "freq_mhz":     state.ppa.frequency_mhz or 500,
            "metal_layers": 10 if "tsmc" in state.open_pdk_target.value else 5,
            "bit_width":    64,    # TODO: parse from RTL when available
            "sram_count":   0,     # TODO: parse from netlist when available
        }
        score = sum(
            self.WEIGHTS[k] * min(features[k] / self._NORM[k], 1.0)
            for k in self.WEIGHTS
        )
        logger.debug("Complexity estimated", score=f"{score:.3f}", features=features)
        return round(score, 4)


class TierPolicy:
    """
    Decides the ToolTierEnum for a given stage based on:
      - Design complexity
      - Historical OSS divergence for this stage
      - Deadline pressure
      - PDK target (TSMC N2 → always T4 for sign-off)
    """

    def evaluate(
        self,
        stage: DesignStageEnum,
        complexity: float,
        hist_divergence: float,
        deadline_pressure: float,
        pdk: str,
        existing_tier: Optional[ToolTierEnum] = None,
    ) -> ToolTierEnum:

        # Hard overrides
        if stage == DesignStageEnum.SIGNOFF and "tsmc" in pdk:
            return ToolTierEnum.T4_COMMERCIAL

        if stage in (DesignStageEnum.RTL, DesignStageEnum.LINT, DesignStageEnum.EQUIV_VERIF):
            return ToolTierEnum.T1_OSS_ONLY

        # Divergence override
        threshold = DEFAULT_THRESHOLDS.get(stage, 0.20)
        if hist_divergence > threshold:
            logger.info("High divergence — escalating to T4", stage=stage, divergence=hist_divergence)
            return ToolTierEnum.T4_COMMERCIAL

        # Complexity + deadline
        effective_complexity = complexity * (1 + 0.3 * deadline_pressure)

        if effective_complexity >= COMMERCIAL_COMPLEXITY_THRESHOLD:
            return ToolTierEnum.T4_COMMERCIAL
        if effective_complexity >= HYBRID_COMPLEXITY_THRESHOLD:
            return ToolTierEnum.T3_HYBRID

        return ToolTierEnum.T2_OSS_VALIDATED


class ToolBrokerAgent:
    """
    Agent 00 — Tool Broker.
    Called by the Supervisor before dispatching every pipeline stage.
    """

    def __init__(
        self,
        llm: Optional[LLMClient] = None,
        rag: Optional[RAGClient] = None,
    ) -> None:
        self._llm = llm or LLMClient()
        self._rag = rag or RAGClient()
        self._policy = TierPolicy()
        self._complexity = ComplexityEstimator()
        self._log = structlog.get_logger(self.__class__.__name__)

    def run(self, state: DesignState) -> DesignState:
        """
        Entry point: assign tier to all pipeline stages.
        Called once at pipeline start and again after every Agent 13 audit.
        """
        complexity = self._complexity.estimate(state)
        deadline_pressure = self._estimate_deadline_pressure(state)

        for stage in DesignStageEnum:
            if stage in (DesignStageEnum.INIT, DesignStageEnum.COMPLETE):
                continue
            hist_div = state.oss_divergence.get(stage.value, 0.0)
            tier = self._policy.evaluate(
                stage=stage,
                complexity=complexity,
                hist_divergence=hist_div,
                deadline_pressure=deadline_pressure,
                pdk=state.open_pdk_target.value,
                existing_tier=state.tool_tier.get(stage.value),
            )
            state.tool_tier[stage.value] = tier
            self._log.debug("Tier assigned", stage=stage.value, tier=tier.value)

        self._log.info(
            "Tool Broker complete",
            complexity=complexity,
            deadline_pressure=f"{deadline_pressure:.2f}",
            tier_summary={k: v.value for k, v in state.tool_tier.items()},
        )
        return state

    def update_capability_register(self, divergence_report: dict[str, float]) -> None:
        """
        Called by Agent 13 after each audit run.
        Updates the thresholds used by TierPolicy and persists to disk.
        """
        register_path = Path("./data/capability_register.json")
        register_path.parent.mkdir(parents=True, exist_ok=True)

        existing = {}
        if register_path.exists():
            existing = json.loads(register_path.read_text())

        # Exponential moving average update
        alpha = 0.3
        for stage, div in divergence_report.items():
            prev = existing.get(stage, DEFAULT_THRESHOLDS.get(stage, 0.20))
            updated = alpha * div + (1 - alpha) * prev
            existing[stage] = round(updated, 6)
            DEFAULT_THRESHOLDS[stage] = updated  # live update

        register_path.write_text(json.dumps(existing, indent=2))
        self._log.info("Capability register updated", stages_updated=len(divergence_report))

    def generate_tier_report(self, state: DesignState) -> str:
        """Generates a human-readable tier assignment report for the G1 HITL gate."""
        lines = [
            "═══ CHIP-ARCHITECT TOOL TIER REPORT ═══",
            f"Design   : {state.design_name}",
            f"PDK      : {state.open_pdk_target.value}",
            f"Complexity: {self._complexity.estimate(state):.3f}",
            "",
            f"{'Stage':<25} {'Tier':<25} {'OSS Divergence':<20}",
            "─" * 70,
        ]
        for stage in DesignStageEnum:
            if stage in (DesignStageEnum.INIT, DesignStageEnum.COMPLETE):
                continue
            tier = state.tool_tier.get(stage.value, "unassigned")
            div  = state.oss_divergence.get(stage.value, 0.0)
            lines.append(f"{stage.value:<25} {str(tier):<25} {div:<20.4f}")

        return "\n".join(lines)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _estimate_deadline_pressure(self, state: DesignState) -> float:
        """
        Returns [0.0 – 1.0] where 1.0 = tape-out deadline is today.
        TODO: wire to project management system.
        """
        return 0.2  # default: low pressure
