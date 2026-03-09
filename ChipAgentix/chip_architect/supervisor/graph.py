"""
chip_architect/supervisor/graph.py
====================================
LangGraph StateGraph — the central DAG orchestrating all 14 agents.

Node names map 1-to-1 with agent package names.
All routing decisions are pure functions over DesignState (no LLM calls).

ECO back-edges:
  Loop 1: STA/Power → RTL         (PIPELINE_INSERT: WNS < -200 ps)
  Loop 2: STA/Power → Placement   (Re-PnR: WNS < 0 ps)
  Loop 3: PhysVerif → Routing     (DRC: iterations < 3)
  Loop 4: PhysVerif → Placement   (DRC: iterations ≥ 3)
  Loop 5: SignOff   → appropriate upstream agent
"""

from __future__ import annotations

from typing import Literal

from langgraph.graph import StateGraph, END  # type: ignore
from langgraph.checkpoint.sqlite import SqliteSaver  # type: ignore

from chip_architect.core import DesignState, DesignStageEnum, HITLGateEnum, ToolTierEnum
from chip_architect.supervisor.routers import (
    route_after_rtl,
    route_after_lint,
    route_after_synthesis,
    route_after_sta,
    route_after_physical_verif,
    route_after_signoff,
)


# ── Agent import helpers (lazy to avoid circular imports) ─────────────────────

def _run_tool_broker(state: DesignState) -> DesignState:
    from chip_architect.agents.agent00_tool_broker.broker import ToolBrokerAgent
    return ToolBrokerAgent().run(state)

def _run_rtl(state: DesignState) -> DesignState:
    from chip_architect.agents.agent01_rtl.agent import RTLArchitectureAgent
    return RTLArchitectureAgent().run(state)

def _run_lint(state: DesignState) -> DesignState:
    from chip_architect.agents.agent02_lint.crew import LintCDCFormalCrew
    return LintCDCFormalCrew().run(state)

def _run_hitl_g1(state: DesignState) -> DesignState:
    from chip_architect.hitl.gate_g1 import HITLGate1
    return HITLGate1().run(state)

def _run_synthesis(state: DesignState) -> DesignState:
    from chip_architect.agents.agent03_synthesis.agent import SynthesisAgent
    return SynthesisAgent().run(state)

def _run_dft(state: DesignState) -> DesignState:
    from chip_architect.agents.agent04_dft.agent import DFTAgent
    return DFTAgent().run(state)

def _run_floorplan(state: DesignState) -> DesignState:
    from chip_architect.agents.agent05_floorplan.agent import FloorplanAgent
    return FloorplanAgent().run(state)

def _run_placement(state: DesignState) -> DesignState:
    from chip_architect.agents.agent06_placement.agent import PlacementAgent
    return PlacementAgent().run(state)

def _run_cts(state: DesignState) -> DesignState:
    from chip_architect.agents.agent07_cts.agent import CTSAgent
    return CTSAgent().run(state)

def _run_routing(state: DesignState) -> DesignState:
    from chip_architect.agents.agent08_routing.agent import RoutingAgent
    return RoutingAgent().run(state)

def _run_sta_power(state: DesignState) -> DesignState:
    from chip_architect.agents.agent09_sta_power.agent import STAPowerAgent
    return STAPowerAgent().run(state)

def _run_hitl_g2(state: DesignState) -> DesignState:
    from chip_architect.hitl.gate_g2 import HITLGate2
    return HITLGate2().run(state)

def _run_physical_verif(state: DesignState) -> DesignState:
    from chip_architect.agents.agent10_physical_verif.agent import PhysicalVerifAgent
    return PhysicalVerifAgent().run(state)

def _run_extraction(state: DesignState) -> DesignState:
    from chip_architect.agents.agent11_extraction.agent import ExtractionAgent
    return ExtractionAgent().run(state)

def _run_signoff(state: DesignState) -> DesignState:
    from chip_architect.agents.agent12_signoff.agent import FinalSignoffAgent
    return FinalSignoffAgent().run(state)

def _run_hitl_g3(state: DesignState) -> DesignState:
    from chip_architect.hitl.gate_g3 import HITLGate3
    return HITLGate3().run(state)

def _run_equiv_verif(state: DesignState) -> DesignState:
    from chip_architect.agents.agent13_equiv_verif.agent import EquivVerifAgent
    return EquivVerifAgent().run(state)


# ── Graph builder ─────────────────────────────────────────────────────────────

def build_graph(checkpointer_path: str = "./data/checkpoints.sqlite") -> StateGraph:
    """
    Builds and compiles the full CHIP-ARCHITECT LangGraph DAG.
    Returns a compiled graph ready for .invoke() or .stream().
    """
    graph = StateGraph(DesignState)

    # ── Add all nodes ─────────────────────────────────────────────────────────
    graph.add_node("tool_broker",     _run_tool_broker)
    graph.add_node("rtl",             _run_rtl)
    graph.add_node("lint",            _run_lint)
    graph.add_node("hitl_g1",         _run_hitl_g1)
    graph.add_node("synthesis",       _run_synthesis)
    graph.add_node("dft",             _run_dft)
    graph.add_node("floorplan",       _run_floorplan)
    graph.add_node("placement",       _run_placement)
    graph.add_node("cts",             _run_cts)
    graph.add_node("routing",         _run_routing)
    graph.add_node("sta_power",       _run_sta_power)
    graph.add_node("hitl_g2",         _run_hitl_g2)
    graph.add_node("physical_verif",  _run_physical_verif)
    graph.add_node("extraction",      _run_extraction)
    graph.add_node("signoff",         _run_signoff)
    graph.add_node("hitl_g3",         _run_hitl_g3)
    graph.add_node("equiv_verif",     _run_equiv_verif)

    # ── Entry point ───────────────────────────────────────────────────────────
    graph.set_entry_point("tool_broker")

    # ── Linear edges ─────────────────────────────────────────────────────────
    graph.add_edge("tool_broker", "rtl")
    graph.add_edge("synthesis",   "dft")
    graph.add_edge("dft",         "floorplan")
    graph.add_edge("floorplan",   "placement")
    graph.add_edge("placement",   "cts")
    graph.add_edge("cts",         "routing")
    graph.add_edge("hitl_g2",     "physical_verif")
    graph.add_edge("physical_verif", "extraction")
    graph.add_edge("extraction",  "signoff")
    graph.add_edge("hitl_g3",     END)

    # ── Conditional edges (ECO loops + HITL gates) ────────────────────────────
    graph.add_conditional_edges(
        "rtl",
        route_after_rtl,
        {
            "success":  "lint",
            "retry":    "rtl",      # tier elevated, retry
            "error":    END,
        },
    )

    graph.add_conditional_edges(
        "lint",
        route_after_lint,
        {
            "hitl":     "hitl_g1",
            "eco_rtl":  "rtl",      # critical lint failure → RTL fix
            "error":    END,
        },
    )

    graph.add_conditional_edges(
        "hitl_g1",
        lambda s: "synthesis" if not s.hitl_pending else "hitl_g1",
        {
            "synthesis": "synthesis",
            "hitl_g1":   "hitl_g1",
        },
    )

    graph.add_conditional_edges(
        "routing",
        route_after_sta,     # STA is after routing in the edge chain
        {
            "sta_power": "sta_power",
            "error":     END,
        },
    )

    graph.add_conditional_edges(
        "sta_power",
        route_after_sta,
        {
            "hitl_g2":      "hitl_g2",          # timing closed
            "eco_rtl":      "rtl",               # ECO Loop 1: PIPELINE_INSERT
            "eco_placement": "placement",        # ECO Loop 2: Re-PnR
            "error":        END,
        },
    )

    graph.add_conditional_edges(
        "signoff",
        route_after_signoff,
        {
            "hitl_g3":   "hitl_g3",
            "eco_route": "routing",
            "eco_place": "placement",
            "error":     END,
        },
    )

    graph.add_edge("equiv_verif", END)

    # ── Compile with checkpointing ────────────────────────────────────────────
    checkpointer = SqliteSaver.from_conn_string(checkpointer_path)
    return graph.compile(checkpointer=checkpointer)
