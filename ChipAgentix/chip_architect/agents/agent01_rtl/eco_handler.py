"""
chip_architect/agents/agent01_rtl/eco_handler.py
=================================================
Processes PIPELINE_INSERT ECOs from the eco_stack for RTL re-entry.
"""

from __future__ import annotations

from chip_architect.core import ECORequest, ECOTypeEnum


class ECOContext:
    def __init__(self, constraints: list[str]) -> None:
        self.constraints = constraints

    def as_prompt_section(self) -> str:
        if not self.constraints:
            return ""
        c = "\n".join(f"  - {c}" for c in self.constraints)
        return f"\n\nARCHITECTURAL ECO CONSTRAINTS (must be implemented):\n{c}\n"


class ECOHandler:
    """Converts PIPELINE_INSERT ECO requests into RTL generation constraints."""

    def extract_eco_constraints(self, eco_stack: list[ECORequest]) -> ECOContext:
        constraints = []
        for eco in eco_stack:
            if eco.eco_type == ECOTypeEnum.PIPELINE_INSERT:
                constraints.append(eco.description)
                for k, v in eco.constraints.items():
                    constraints.append(f"{k}: {v}")
        return ECOContext(constraints)
