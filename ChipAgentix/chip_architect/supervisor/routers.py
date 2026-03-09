"""
chip_architect/supervisor/routers.py
======================================
Pure routing functions for the LangGraph StateGraph.

RULE: No LLM calls here. All routing is deterministic from DesignState fields.
      This makes the DAG inspectable, testable, and debuggable.
"""

from __future__ import annotations

from chip_architect.core import DesignState

# Thresholds
WNS_PIPELINE_ECO_THRESHOLD = -200.0    # ps — triggers PIPELINE_INSERT ECO (back to RTL)
WNS_REPNR_THRESHOLD        = -50.0     # ps — triggers Re-PnR (back to Placement)
MAX_DRC_BEFORE_PLACEMENT   = 3         # iterations before escalating DRC to Placement


def route_after_rtl(state: DesignState) -> str:
    if state.error_message:
        return "error"
    if not state.rtl_files:
        return "retry"
    return "success"


def route_after_lint(state: DesignState) -> str:
    if state.error_message and "CRITICAL" in state.error_message:
        return "eco_rtl"
    return "hitl"


def route_after_synthesis(state: DesignState) -> str:
    if state.error_message:
        return "error"
    return "success"


def route_after_sta(state: DesignState) -> str:
    if state.error_message:
        return "error"

    wns = state.ppa.wns_ps

    # ECO Loop 1: Deep timing violation — need architectural change
    if wns < WNS_PIPELINE_ECO_THRESHOLD:
        return "eco_rtl"

    # ECO Loop 2: Mild timing violation — try Re-PnR
    if wns < WNS_REPNR_THRESHOLD:
        return "eco_placement"

    # Timing clean — proceed to HITL G2
    return "hitl_g2"


def route_after_physical_verif(state: DesignState) -> str:
    if state.error_message:
        return "error"

    drc_violations = state.ppa.drc_violations
    if drc_violations == 0:
        return "extraction"

    routing_eco_count = state.eco_iterations.get("agent08_routing", 0)
    if routing_eco_count < MAX_DRC_BEFORE_PLACEMENT:
        return "eco_routing"   # ECO Loop 3

    return "eco_placement"     # ECO Loop 4


def route_after_signoff(state: DesignState) -> str:
    if state.error_message:
        return "error"
    if state.ppa.drc_violations > 0:
        return "eco_route"
    if not state.ppa.timing_clean:
        return "eco_place"
    return "hitl_g3"
