"""
chip_architect/agents/agent01_rtl/agent.py
===========================================
RTL Architecture Agent — generates synthesis-clean, assertion-rich SystemVerilog.

Self-correction loop (up to MAX_ITERATIONS):
  1. LLM generates SystemVerilog from spec + PDK constraints + ECO context
  2. Yosys pre-check (syntax + elaboration)
  3. Verilator 5 (simulation lint + type checking)
  4. SymbiYosys BMC (bounded model checking of SVA assertions)
  5. If any tool fails → query RAG for fixes → retry with error context
  6. On success → output state.rtl_files + state.formal_proofs

ECO re-entry:
  When a PIPELINE_INSERT ECO is on the eco_stack, the agent runs with
  architectural constraints appended to the original spec context.
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from typing import Optional

import structlog

from chip_architect.core import (
    DesignState,
    DesignStageEnum,
    ECOTypeEnum,
    LLMClient,
    RAGClient,
)
from chip_architect.agents.agent01_rtl.self_correct_loop import SelfCorrectLoop
from chip_architect.agents.agent01_rtl.eco_handler import ECOHandler
from chip_architect.agents.agent01_rtl.prompts import RTLPrompts

logger = structlog.get_logger(__name__)

MAX_ITERATIONS = 10
RTL_OUTPUT_DIR = Path("./outputs/rtl")


class RTLArchitectureAgent:
    """
    Agent 01 — RTL Architecture.
    Entry: run(state) → state
    """

    def __init__(
        self,
        llm: Optional[LLMClient] = None,
        rag: Optional[RAGClient] = None,
    ) -> None:
        self._llm = llm or LLMClient()
        self._rag = rag or RAGClient()
        self._eco = ECOHandler()
        self._loop = SelfCorrectLoop(llm=self._llm, rag=self._rag)
        self._prompts = RTLPrompts()
        self._log = structlog.get_logger(self.__class__.__name__)

    def run(self, state: DesignState) -> DesignState:
        """
        Main entry point called by the LangGraph Supervisor.
        Handles both initial generation and ECO re-entry.
        """
        state.advance_stage(DesignStageEnum.RTL)
        self._log.info("RTL Agent started", design=state.design_name, iter=state.iteration)

        RTL_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        # Extract ECO constraints if this is a re-entry run
        eco_context = self._eco.extract_eco_constraints(state.eco_stack)

        # Load spec
        spec = self._load_spec(state.spec_path)

        # Build initial prompt context
        system_prompt = self._prompts.system(state.open_pdk_target.value)
        user_prompt = self._prompts.generate(
            spec=spec,
            pdk=state.open_pdk_target.value,
            eco_context=eco_context,
            ppa_history=state.ppa_history,
        )

        # Initial LLM generation
        self._log.info("Generating RTL from spec...")
        response = self._llm.complete(system_prompt, user_prompt, max_tokens=16384)
        sv_files = self._parse_sv_files(response.text, output_dir=RTL_OUTPUT_DIR)

        if not sv_files:
            state.set_error("RTL Agent: LLM did not produce any .sv files")
            return state

        # Self-correction loop
        loop_result = self._loop.run(
            sv_files=sv_files,
            state=state,
            system_prompt=system_prompt,
            max_iterations=MAX_ITERATIONS,
        )

        if loop_result.success:
            state.rtl_files = [str(f) for f in loop_result.sv_files]
            state.sva_file = str(loop_result.sva_file) if loop_result.sva_file else None
            state.formal_proofs.update(loop_result.formal_proofs)
            self._log.info(
                "RTL generation complete",
                files=len(state.rtl_files),
                formal_proofs=len(state.formal_proofs),
            )
        else:
            state.set_error(f"RTL Agent: failed after {MAX_ITERATIONS} iterations: {loop_result.last_error}")
            self._log.error("RTL generation failed", error=loop_result.last_error[:200])

        return state

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _load_spec(self, spec_path: str) -> str:
        p = Path(spec_path)
        if p.exists():
            return p.read_text()
        # Treat spec_path as inline spec text
        return spec_path

    def _parse_sv_files(self, llm_response: str, output_dir: Path) -> list[Path]:
        """
        Extract SystemVerilog code blocks from LLM response and save to disk.
        Expects fences like: ```systemverilog [filename: foo.sv] ... ```
        """
        pattern = re.compile(
            r"```(?:systemverilog|verilog)\s*(?:\[filename:\s*([^\]]+)\])?\n(.*?)```",
            re.DOTALL | re.IGNORECASE,
        )
        files: list[Path] = []
        for i, match in enumerate(pattern.finditer(llm_response)):
            fname = match.group(1) or f"module_{i}.sv"
            fname = fname.strip()
            code  = textwrap.dedent(match.group(2))
            path  = output_dir / fname
            path.write_text(code)
            files.append(path)
            self._log.debug("Saved RTL file", path=str(path))
        return files
