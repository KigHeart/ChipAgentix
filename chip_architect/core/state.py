"""
chip_architect/core/state.py
============================
The single source of truth shared across all 14 agents via LangGraph.

RULES:
  - Every field has an explicit type — no raw dicts, no Any.
  - eco_stack is append-only by agents; Supervisor pops from it.
  - tool_log is immutable after written — append only.
  - Call .snapshot() before every LangGraph checkpoint.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone, timezone
from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator


# ── Enumerations ──────────────────────────────────────────────────────────────


class DesignStageEnum(str, Enum):
    INIT = "init"
    RTL = "rtl"
    LINT = "lint"
    SYNTHESIS = "synthesis"
    DFT = "dft"
    FLOORPLAN = "floorplan"
    PLACEMENT = "placement"
    CTS = "cts"
    ROUTING = "routing"
    STA_POWER = "sta_power"
    PHYSICAL_VERIF = "physical_verif"
    EXTRACTION = "extraction"
    SIGNOFF = "signoff"
    EQUIV_VERIF = "equiv_verif"
    COMPLETE = "complete"


class ToolTierEnum(str, Enum):
    T1_OSS_ONLY = "T1"           # OSS only — full confidence
    T2_OSS_VALIDATED = "T2"      # OSS primary + lightweight commercial sanity check
    T3_HYBRID = "T3"             # OSS primary, commercial for closure
    T4_COMMERCIAL = "T4"         # Commercial primary (OSS for pre-screening only)


class PDKTargetEnum(str, Enum):
    SKY130 = "sky130"
    IHP_SG13G2 = "ihp_sg13g2"
    GF180 = "gf180"
    TSMC_N2 = "tsmc_n2"
    TSMC_N3 = "tsmc_n3"


class ECOTypeEnum(str, Enum):
    PIPELINE_INSERT = "pipeline_insert"    # Add pipeline stage (RTL change)
    CELL_UPSIZE = "cell_upsize"            # Upsize cells for timing
    BUFFER_INSERT = "buffer_insert"        # Insert buffers on critical path
    REROUTE = "reroute"                    # Re-route specific nets
    REPLACEMET = "replace_placement"       # Move cells to reduce congestion
    PDN_STRENGTHEN = "pdn_strengthen"      # Strengthen power grid
    SCAN_REORDER = "scan_reorder"          # Reorder scan chains for DFT


class HITLGateEnum(str, Enum):
    G1_ARCH_REVIEW = "G1"        # After Lint/CDC/Formal — micro-arch sign-off
    G2_TIMING_REVIEW = "G2"      # After STA/Power — timing closure sign-off
    G3_SIGNOFF = "G3"            # After Final Sign-off — foundry submission gate


# ── Sub-models ────────────────────────────────────────────────────────────────


class PPAState(BaseModel):
    """Power, Performance, Area metrics at a point in time."""

    wns_ps: float = 0.0             # Worst Negative Slack (ps) — 0 = timing clean
    tns_ps: float = 0.0             # Total Negative Slack (ps)
    frequency_mhz: float = 0.0      # Target operating frequency
    area_um2: float = 0.0           # Total cell area (µm²)
    power_mw: float = 0.0           # Total dynamic + static power (mW)
    ir_drop_mv: float = 0.0         # Peak IR drop (mV)
    drc_violations: int = 0         # DRC violation count
    lvs_clean: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def timing_clean(self) -> bool:
        return self.wns_ps >= 0.0

    @property
    def is_signoff_ready(self) -> bool:
        return (
            self.timing_clean
            and self.drc_violations == 0
            and self.lvs_clean
            and self.ir_drop_mv < 30.0
        )


class ECORequest(BaseModel):
    """A single Engineering Change Order pushed onto the eco_stack."""

    eco_type: ECOTypeEnum
    source_agent: str                    # e.g. "agent09_sta_power"
    target_agent: str                    # e.g. "agent01_rtl"
    priority: int = 5                    # 1 = highest, 10 = lowest
    description: str
    constraints: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ToolRecord(BaseModel):
    """Immutable audit record of a single tool invocation."""

    tool_name: str
    tier: ToolTierEnum
    stage: DesignStageEnum
    inputs: dict[str, str]              # key → path or value (strings only)
    outputs: dict[str, str]
    success: bool
    runtime_seconds: float
    metric_snapshot: dict[str, float] = Field(default_factory=dict)
    invoked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HITLRecord(BaseModel):
    """Record of a human-in-the-loop gate interaction."""

    gate: HITLGateEnum
    triggered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: Optional[datetime] = None
    reviewer: Optional[str] = None
    approved: Optional[bool] = None
    comments: str = ""


# ── Main DesignState ──────────────────────────────────────────────────────────


class DesignState(BaseModel):
    """
    Central shared state passed between all 14 agents via LangGraph.

    Treat this like a database schema — changes are breaking changes.
    Always call .snapshot() before checkpointing.
    """

    # ── Identity ──────────────────────────────────────────────────────────────
    design_id: str = ""
    design_name: str = ""
    spec_path: str = ""                  # Path to original spec (YAML / .sv)

    # ── PDK targets ───────────────────────────────────────────────────────────
    open_pdk_target: PDKTargetEnum = PDKTargetEnum.SKY130
    signoff_pdk_target: Optional[PDKTargetEnum] = None  # None = OSS-only flow

    # ── Pipeline position ─────────────────────────────────────────────────────
    current_stage: DesignStageEnum = DesignStageEnum.INIT
    iteration: int = 0                   # Global iteration count (increments on ECO loops)

    # ── File artifacts ────────────────────────────────────────────────────────
    rtl_files: list[str] = Field(default_factory=list)      # .sv file paths
    sva_file: Optional[str] = None                           # SVA assertions
    netlist_file: Optional[str] = None                       # Post-synth .v
    dft_netlist_file: Optional[str] = None                   # Post-scan-insert .v
    floorplan_def: Optional[str] = None
    placed_def: Optional[str] = None
    cts_def: Optional[str] = None
    routed_def: Optional[str] = None
    gdsii_file: Optional[str] = None
    spef_file: Optional[str] = None
    tok_package_path: Optional[str] = None

    # ── PPA tracking ──────────────────────────────────────────────────────────
    ppa: PPAState = Field(default_factory=PPAState)
    ppa_history: list[PPAState] = Field(default_factory=list)

    # ── ECO management ────────────────────────────────────────────────────────
    eco_stack: list[ECORequest] = Field(default_factory=list)
    eco_iterations: dict[str, int] = Field(default_factory=dict)  # stage → count

    # ── Formal verification ───────────────────────────────────────────────────
    formal_proofs: dict[str, bool] = Field(default_factory=dict)   # prop_name → proved

    # ── Tool management ───────────────────────────────────────────────────────
    tool_tier: dict[str, ToolTierEnum] = Field(default_factory=dict)  # stage → tier
    tool_log: list[ToolRecord] = Field(default_factory=list)

    # ── OSS divergence (written by Agent 13, read by Agent 00) ───────────────
    oss_divergence: dict[str, float] = Field(default_factory=dict)

    # ── HITL gates ────────────────────────────────────────────────────────────
    hitl_pending: bool = False
    hitl_gate: Optional[HITLGateEnum] = None
    hitl_history: list[HITLRecord] = Field(default_factory=list)

    # ── Metadata ──────────────────────────────────────────────────────────────
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("eco_stack")
    @classmethod
    def eco_sorted_by_priority(cls, v: list[ECORequest]) -> list[ECORequest]:
        return sorted(v, key=lambda e: e.priority)

    # ── Mutation helpers ──────────────────────────────────────────────────────

    def push_eco(self, eco: ECORequest) -> None:
        """Push an ECO onto the stack and re-sort by priority."""
        self.eco_stack.append(eco)
        self.eco_stack.sort(key=lambda e: e.priority)
        stage = eco.target_agent
        self.eco_iterations[stage] = self.eco_iterations.get(stage, 0) + 1

    def pop_eco(self) -> Optional[ECORequest]:
        """Pop the highest-priority ECO from the stack."""
        if self.eco_stack:
            return self.eco_stack.pop(0)
        return None

    def append_tool_record(self, record: ToolRecord) -> None:
        """Append an immutable tool record to the audit log."""
        self.tool_log.append(record)
        self.updated_at = datetime.now(timezone.utc)

    def snapshot_ppa(self) -> None:
        """Save current PPA to history."""
        self.ppa_history.append(self.ppa.model_copy())

    def advance_stage(self, stage: DesignStageEnum) -> None:
        self.snapshot_ppa()
        self.current_stage = stage
        self.updated_at = datetime.now(timezone.utc)

    def set_error(self, msg: str) -> None:
        self.error_message = msg
        self.updated_at = datetime.now(timezone.utc)

    def trigger_hitl(self, gate: HITLGateEnum) -> None:
        self.hitl_pending = True
        self.hitl_gate = gate
        self.hitl_history.append(HITLRecord(gate=gate))
        self.updated_at = datetime.now(timezone.utc)

    def resolve_hitl(self, approved: bool, reviewer: str, comments: str = "") -> None:
        if self.hitl_history:
            r = self.hitl_history[-1]
            r.resolved_at = datetime.now(timezone.utc)
            r.approved = approved
            r.reviewer = reviewer
            r.comments = comments
        self.hitl_pending = False
        self.hitl_gate = None
        self.updated_at = datetime.now(timezone.utc)

    # ── Serialisation ─────────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        """Serialise state for LangGraph checkpointing."""
        return json.loads(self.model_dump_json())

    @classmethod
    def from_snapshot(cls, data: dict) -> "DesignState":
        """Restore state from a LangGraph checkpoint."""
        return cls.model_validate(data)

    def checksum(self) -> str:
        """SHA-256 of the current state — used for HITL audit trail."""
        raw = self.model_dump_json(exclude={"updated_at"})
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def __repr__(self) -> str:
        return (
            f"DesignState(id={self.design_id!r}, stage={self.current_stage}, "
            f"iter={self.iteration}, wns={self.ppa.wns_ps:.1f}ps, "
            f"drc={self.ppa.drc_violations}, eco_depth={len(self.eco_stack)})"
        )
