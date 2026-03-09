"""
tests/test_core_state.py
=========================
Unit tests for DesignState and core enums.
Run with: pytest tests/test_core_state.py -v
"""

from __future__ import annotations

import pytest

from chip_architect.core.state import (
    DesignState,
    DesignStageEnum,
    ECORequest,
    ECOTypeEnum,
    HITLGateEnum,
    PDKTargetEnum,
    PPAState,
    ToolRecord,
    ToolTierEnum,
)


@pytest.fixture
def clean_state() -> DesignState:
    return DesignState(
        design_id="test001",
        design_name="alu_8bit",
        spec_path="examples/alu_8bit.yaml",
        open_pdk_target=PDKTargetEnum.SKY130,
    )


class TestDesignState:
    def test_default_stage_is_init(self, clean_state):
        assert clean_state.current_stage == DesignStageEnum.INIT

    def test_advance_stage_updates_stage(self, clean_state):
        clean_state.advance_stage(DesignStageEnum.RTL)
        assert clean_state.current_stage == DesignStageEnum.RTL

    def test_advance_stage_snapshots_ppa(self, clean_state):
        clean_state.ppa.wns_ps = -10.0
        clean_state.advance_stage(DesignStageEnum.RTL)
        assert len(clean_state.ppa_history) == 1
        assert clean_state.ppa_history[0].wns_ps == -10.0

    def test_push_eco_sorts_by_priority(self, clean_state):
        clean_state.push_eco(ECORequest(
            eco_type=ECOTypeEnum.PIPELINE_INSERT,
            source_agent="agent09",
            target_agent="agent01",
            priority=7,
            description="Add pipeline stage",
        ))
        clean_state.push_eco(ECORequest(
            eco_type=ECOTypeEnum.BUFFER_INSERT,
            source_agent="agent09",
            target_agent="agent06",
            priority=2,
            description="Buffer on critical path",
        ))
        assert clean_state.eco_stack[0].priority == 2
        assert clean_state.eco_stack[1].priority == 7

    def test_pop_eco_returns_highest_priority(self, clean_state):
        clean_state.push_eco(ECORequest(
            eco_type=ECOTypeEnum.CELL_UPSIZE, source_agent="a", target_agent="b",
            priority=3, description="upsize"
        ))
        clean_state.push_eco(ECORequest(
            eco_type=ECOTypeEnum.CELL_UPSIZE, source_agent="a", target_agent="b",
            priority=1, description="most urgent"
        ))
        eco = clean_state.pop_eco()
        assert eco is not None
        assert eco.priority == 1

    def test_pop_eco_returns_none_when_empty(self, clean_state):
        assert clean_state.pop_eco() is None

    def test_tool_record_appended(self, clean_state):
        record = ToolRecord(
            tool_name="yosys",
            tier=ToolTierEnum.T1_OSS_ONLY,
            stage=DesignStageEnum.SYNTHESIS,
            inputs={"rtl": "top.sv"},
            outputs={"netlist": "top.v"},
            success=True,
            runtime_seconds=42.0,
        )
        clean_state.append_tool_record(record)
        assert len(clean_state.tool_log) == 1
        assert clean_state.tool_log[0].tool_name == "yosys"

    def test_snapshot_and_restore(self, clean_state):
        clean_state.advance_stage(DesignStageEnum.SYNTHESIS)
        clean_state.ppa.wns_ps = -25.5
        snap = clean_state.snapshot()
        restored = DesignState.from_snapshot(snap)
        assert restored.current_stage == DesignStageEnum.SYNTHESIS
        assert restored.ppa.wns_ps == -25.5

    def test_hitl_trigger_and_resolve(self, clean_state):
        clean_state.trigger_hitl(HITLGateEnum.G1_ARCH_REVIEW)
        assert clean_state.hitl_pending is True
        assert clean_state.hitl_gate == HITLGateEnum.G1_ARCH_REVIEW

        clean_state.resolve_hitl(approved=True, reviewer="kiprop@motqco.com")
        assert clean_state.hitl_pending is False
        assert clean_state.hitl_gate is None
        assert clean_state.hitl_history[-1].approved is True

    def test_ppa_timing_clean(self):
        ppa = PPAState(wns_ps=0.0)
        assert ppa.timing_clean is True
        ppa2 = PPAState(wns_ps=-1.0)
        assert ppa2.timing_clean is False

    def test_ppa_signoff_ready(self):
        ppa = PPAState(wns_ps=0.0, drc_violations=0, lvs_clean=True, ir_drop_mv=10.0)
        assert ppa.is_signoff_ready is True
        ppa_bad = PPAState(wns_ps=-5.0, drc_violations=2, lvs_clean=False, ir_drop_mv=50.0)
        assert ppa_bad.is_signoff_ready is False

    def test_checksum_changes_on_state_change(self, clean_state):
        c1 = clean_state.checksum()
        clean_state.advance_stage(DesignStageEnum.RTL)
        c2 = clean_state.checksum()
        assert c1 != c2


class TestToolBroker:
    def test_complexity_estimator_returns_float_between_0_and_1(self, clean_state):
        from chip_architect.agents.agent00_tool_broker.broker import ComplexityEstimator
        score = ComplexityEstimator().estimate(clean_state)
        assert 0.0 <= score <= 1.0

    def test_tier_policy_rtl_always_t1(self, clean_state):
        from chip_architect.agents.agent00_tool_broker.broker import TierPolicy
        tier = TierPolicy().evaluate(
            stage=DesignStageEnum.RTL,
            complexity=0.9,
            hist_divergence=0.9,
            deadline_pressure=1.0,
            pdk="sky130",
        )
        assert tier == ToolTierEnum.T1_OSS_ONLY

    def test_tier_policy_signoff_tsmc_always_t4(self, clean_state):
        from chip_architect.agents.agent00_tool_broker.broker import TierPolicy
        tier = TierPolicy().evaluate(
            stage=DesignStageEnum.SIGNOFF,
            complexity=0.1,
            hist_divergence=0.0,
            deadline_pressure=0.0,
            pdk="tsmc_n2",
        )
        assert tier == ToolTierEnum.T4_COMMERCIAL

    def test_tool_broker_assigns_all_stages(self, clean_state):
        from chip_architect.agents.agent00_tool_broker.broker import ToolBrokerAgent
        result = ToolBrokerAgent().run(clean_state)
        # All non-trivial stages should have a tier assigned
        assert DesignStageEnum.SYNTHESIS.value in result.tool_tier
        assert DesignStageEnum.ROUTING.value in result.tool_tier
        assert DesignStageEnum.SIGNOFF.value in result.tool_tier


class TestRouters:
    def test_route_after_rtl_success(self, clean_state):
        from chip_architect.supervisor.routers import route_after_rtl
        clean_state.rtl_files = ["top.sv"]
        assert route_after_rtl(clean_state) == "success"

    def test_route_after_rtl_retry_on_no_files(self, clean_state):
        from chip_architect.supervisor.routers import route_after_rtl
        clean_state.rtl_files = []
        assert route_after_rtl(clean_state) == "retry"

    def test_route_after_sta_eco_rtl_on_deep_violation(self, clean_state):
        from chip_architect.supervisor.routers import route_after_sta
        clean_state.ppa.wns_ps = -300.0
        assert route_after_sta(clean_state) == "eco_rtl"

    def test_route_after_sta_eco_placement_on_mild_violation(self, clean_state):
        from chip_architect.supervisor.routers import route_after_sta
        clean_state.ppa.wns_ps = -100.0
        assert route_after_sta(clean_state) == "eco_placement"

    def test_route_after_sta_hitl_when_clean(self, clean_state):
        from chip_architect.supervisor.routers import route_after_sta
        clean_state.ppa.wns_ps = 0.0
        assert route_after_sta(clean_state) == "hitl_g2"
