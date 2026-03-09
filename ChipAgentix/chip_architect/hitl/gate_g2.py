"""chip_architect/hitl/gate_g2.py — G2: Timing Closure Review Gate"""
from chip_architect.core import DesignState, HITLGateEnum
from chip_architect.hitl.gate_handler import HITLGate


class HITLGate2(HITLGate):
    gate = HITLGateEnum.G2_TIMING_REVIEW

    def assemble_package(self, state: DesignState) -> str:
        oss_div = "\n".join(
            f"  {k:<30} {v:.4f}" for k, v in state.oss_divergence.items()
        ) or "  (no divergence data yet)"
        return (
            f"═══ G2 TIMING CLOSURE REVIEW GATE ═══\n"
            f"Design: {state.design_name}\n\n"
            f"TIMING:\n"
            f"  WNS = {state.ppa.wns_ps:.1f} ps  |  TNS = {state.ppa.tns_ps:.1f} ps\n"
            f"  Frequency = {state.ppa.frequency_mhz:.0f} MHz\n\n"
            f"POWER & AREA:\n"
            f"  Power = {state.ppa.power_mw:.1f} mW  |  Area = {state.ppa.area_um2:.0f} µm²\n"
            f"  Peak IR Drop = {state.ppa.ir_drop_mv:.1f} mV\n\n"
            f"OSS DIVERGENCE:\n{oss_div}\n\n"
            f"ECO iterations so far: {sum(state.eco_iterations.values())}\n\n"
            f"To approve: echo 'approve' > ./data/hitl_approval_G2.txt\n"
            f"To reject:  echo 'reject'  > ./data/hitl_approval_G2.txt\n"
        )
