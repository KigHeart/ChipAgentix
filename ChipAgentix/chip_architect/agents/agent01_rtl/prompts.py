"""
chip_architect/agents/agent01_rtl/prompts.py
=============================================
Prompt templates for the RTL Architecture Agent.
"""

from __future__ import annotations

from chip_architect.core import PPAState


PDK_CONSTRAINTS: dict[str, str] = {
    "sky130": (
        "Target PDK: SkyWater SKY130B (130 nm CMOS).\n"
        "Cell library: sky130_fd_sc_hd. Max frequency: ~200 MHz typical.\n"
        "Use only synthesisable SystemVerilog 2012 constructs.\n"
        "Avoid latches — use only edge-triggered flip-flops.\n"
    ),
    "ihp_sg13g2": (
        "Target PDK: IHP SG13G2 (130 nm BiCMOS).\n"
        "Cell library: sg13g2_stdcell. Max digital frequency: ~250 MHz.\n"
    ),
    "gf180": (
        "Target PDK: GlobalFoundries GF180MCU (180 nm).\n"
        "Cell library: gf180mcu_fd_sc_mcu9t5v0.\n"
    ),
    "tsmc_n2": (
        "Target PDK: TSMC N2 (2 nm GAA FinFET).\n"
        "Target frequency up to 5 GHz. Design for low leakage.\n"
        "GAA-specific: avoid near-threshold designs in critical path.\n"
    ),
    "tsmc_n3": (
        "Target PDK: TSMC N3E (3 nm FinFET).\n"
        "Target frequency up to 4 GHz.\n"
    ),
}


class RTLPrompts:
    """Prompt builder for Agent 01."""

    def system(self, pdk: str) -> str:
        pdk_info = PDK_CONSTRAINTS.get(pdk, f"Target PDK: {pdk}.")
        return (
            "You are an expert RTL architect specialising in synthesisable SystemVerilog.\n\n"
            f"{pdk_info}\n\n"
            "OUTPUT FORMAT:\n"
            "For each module, output a fenced code block:\n"
            "```systemverilog [filename: module_name.sv]\n"
            "// your code here\n"
            "```\n\n"
            "REQUIREMENTS:\n"
            "- Fully synthesisable SystemVerilog 2012\n"
            "- Include SVA assertions in a separate ```systemverilog [filename: props.sv]``` block\n"
            "- No simulation-only constructs in synthesisable modules\n"
            "- All registers must have synchronous reset\n"
            "- Mark clock-domain crossings with (* ASYNC_REG = \"TRUE\" *) attributes\n"
            "- Add comments for every non-trivial design decision\n"
        )

    def generate(
        self,
        spec: str,
        pdk: str,
        eco_context=None,
        ppa_history: list[PPAState] | None = None,
    ) -> str:
        ppa_section = ""
        if ppa_history:
            last = ppa_history[-1]
            ppa_section = (
                f"\nPREVIOUS RUN PPA (use as target):\n"
                f"  WNS: {last.wns_ps:.1f} ps | Area: {last.area_um2:.0f} µm² | "
                f"Power: {last.power_mw:.1f} mW\n"
            )

        eco_section = eco_context.as_prompt_section() if eco_context else ""

        return (
            f"DESIGN SPECIFICATION:\n{spec}\n"
            f"{ppa_section}"
            f"{eco_section}\n"
            "Generate the complete SystemVerilog implementation. "
            "Include all submodules. Include SVA assertions for key invariants."
        )
