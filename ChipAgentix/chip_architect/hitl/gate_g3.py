"""chip_architect/hitl/gate_g3.py — G3: Final Sign-off Gate"""
from chip_architect.core import DesignState, HITLGateEnum
from chip_architect.hitl.gate_handler import HITLGate


class HITLGate3(HITLGate):
    gate = HITLGateEnum.G3_SIGNOFF

    def assemble_package(self, state: DesignState) -> str:
        checks = {
            "Timing clean (WNS ≥ 0)":      state.ppa.timing_clean,
            "DRC clean":                    state.ppa.drc_violations == 0,
            "LVS clean":                    state.ppa.lvs_clean,
            "IR drop < 30 mV":              state.ppa.ir_drop_mv < 30.0,
            "TOK package generated":        bool(state.tok_package_path),
        }
        matrix = "\n".join(
            f"  {'✓' if v else '✗'} {k}" for k, v in checks.items()
        )
        all_pass = all(checks.values())
        return (
            f"═══ G3 FINAL SIGN-OFF GATE ═══\n"
            f"Design: {state.design_name}  |  PDK: {state.open_pdk_target.value}\n\n"
            f"SIGN-OFF MATRIX:\n{matrix}\n\n"
            f"OVERALL STATUS: {'✓ READY FOR TAPE-OUT' if all_pass else '✗ NOT READY'}\n\n"
            f"GDSII: {state.gdsii_file or 'not generated'}\n"
            f"TOK  : {state.tok_package_path or 'not generated'}\n\n"
            f"To approve and submit: echo 'approve' > ./data/hitl_approval_G3.txt\n"
            f"To reject:             echo 'reject'  > ./data/hitl_approval_G3.txt\n"
        )
