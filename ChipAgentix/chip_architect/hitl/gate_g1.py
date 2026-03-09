"""chip_architect/hitl/gate_g1.py — G1: Architecture Review Gate"""
from chip_architect.core import DesignState, HITLGateEnum
from chip_architect.hitl.gate_handler import HITLGate


class HITLGate1(HITLGate):
    gate = HITLGateEnum.G1_ARCH_REVIEW

    def assemble_package(self, state: DesignState) -> str:
        proofs_summary = "\n".join(
            f"  {'✓' if v else '✗'} {k}" for k, v in state.formal_proofs.items()
        ) or "  (none)"
        tier_summary = "\n".join(
            f"  {stage:<25} {tier}" for stage, tier in state.tool_tier.items()
        )
        return (
            f"═══ G1 ARCHITECTURE REVIEW GATE ═══\n"
            f"Design  : {state.design_name}\n"
            f"PDK     : {state.open_pdk_target.value}\n"
            f"RTL Files: {len(state.rtl_files)}\n\n"
            f"FORMAL PROOFS:\n{proofs_summary}\n\n"
            f"TOOL TIER ASSIGNMENTS:\n{tier_summary}\n\n"
            f"PPA PROJECTION: WNS={state.ppa.wns_ps:.1f}ps  "
            f"Area={state.ppa.area_um2:.0f}µm²  Power={state.ppa.power_mw:.1f}mW\n\n"
            f"To approve: echo 'approve' > ./data/hitl_approval_G1.txt\n"
            f"To reject:  echo 'reject'  > ./data/hitl_approval_G1.txt\n"
        )
