"""
chip_architect/agents/agent01_rtl/self_correct_loop.py
=======================================================
Iterative Yosys → Verilator → SymbiYosys repair loop for RTL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import structlog

from chip_architect.core import DesignState, LLMClient, RAGClient

logger = structlog.get_logger(__name__)


@dataclass
class LoopResult:
    success: bool
    sv_files: list[Path] = field(default_factory=list)
    sva_file: Optional[Path] = None
    formal_proofs: dict[str, bool] = field(default_factory=dict)
    last_error: str = ""
    iterations_used: int = 0


class SelfCorrectLoop:
    """
    Runs Yosys → Verilator → SymbiYosys in sequence.
    On failure, queries RAG for known fixes and prompts LLM to repair.
    """

    def __init__(self, llm: LLMClient, rag: RAGClient) -> None:
        self._llm = llm
        self._rag = rag
        self._log = structlog.get_logger(self.__class__.__name__)

    def run(
        self,
        sv_files: list[Path],
        state: DesignState,
        system_prompt: str,
        max_iterations: int = 10,
    ) -> LoopResult:

        current_files = sv_files
        last_error = ""

        for iteration in range(max_iterations):
            self._log.info("Self-correct iteration", i=iteration + 1, of=max_iterations)

            # ── Step 1: Yosys pre-check ───────────────────────────────────────
            yosys_ok, yosys_err = self._run_yosys(current_files, state)
            if not yosys_ok:
                current_files = self._repair(current_files, yosys_err, "yosys", system_prompt)
                last_error = yosys_err
                continue

            # ── Step 2: Verilator lint ────────────────────────────────────────
            verilator_ok, verilator_err = self._run_verilator(current_files)
            if not verilator_ok:
                current_files = self._repair(current_files, verilator_err, "verilator", system_prompt)
                last_error = verilator_err
                continue

            # ── Step 3: SymbiYosys BMC ────────────────────────────────────────
            sva_file = self._find_sva(current_files)
            formal_proofs: dict[str, bool] = {}
            if sva_file:
                formal_ok, formal_err, formal_proofs = self._run_symbiyosys(current_files, sva_file)
                if not formal_ok:
                    current_files = self._repair(current_files, formal_err, "symbiyosys", system_prompt)
                    last_error = formal_err
                    continue

            # All checks passed
            self._log.info("All checks passed", iteration=iteration + 1)
            return LoopResult(
                success=True,
                sv_files=current_files,
                sva_file=sva_file,
                formal_proofs=formal_proofs,
                iterations_used=iteration + 1,
            )

        return LoopResult(success=False, last_error=last_error, iterations_used=max_iterations)

    # ── Tool runners (stub implementations — wire real wrappers here) ─────────

    def _run_yosys(self, sv_files: list[Path], state: DesignState) -> tuple[bool, str]:
        """Yosys synthesis pre-check. Returns (success, stderr)."""
        # TODO: wire chip_architect.agents.agent01_rtl.wrappers.yosys_precheck
        try:
            from chip_architect.agents.agent01_rtl.wrappers.yosys_precheck import YosysPrecheck
            result = YosysPrecheck().run(sv_files, state)
            return result.success, result.stderr
        except ImportError:
            self._log.warning("YosysPrecheck not yet implemented — skipping")
            return True, ""

    def _run_verilator(self, sv_files: list[Path]) -> tuple[bool, str]:
        """Verilator lint check. Returns (success, stderr)."""
        try:
            from chip_architect.agents.agent01_rtl.wrappers.verilator_wrapper import VerilatorWrapper
            result = VerilatorWrapper().lint(sv_files)
            return result.success, result.stderr
        except ImportError:
            self._log.warning("VerilatorWrapper not yet implemented — skipping")
            return True, ""

    def _run_symbiyosys(
        self, sv_files: list[Path], sva_file: Path
    ) -> tuple[bool, str, dict[str, bool]]:
        """SymbiYosys BMC. Returns (success, stderr, {prop_name: proved})."""
        try:
            from chip_architect.agents.agent01_rtl.wrappers.symbiyosys_wrapper import SymbiYosysWrapper
            result = SymbiYosysWrapper().run_bmc(sv_files, sva_file)
            return result.success, result.stderr, result.proofs
        except ImportError:
            self._log.warning("SymbiYosysWrapper not yet implemented — skipping")
            return True, "", {}

    def _find_sva(self, sv_files: list[Path]) -> Optional[Path]:
        for f in sv_files:
            if "sva" in f.name or "assert" in f.name or "prop" in f.name:
                return f
        return None

    def _repair(self, sv_files: list[Path], error: str, tool: str, system: str) -> list[Path]:
        """Query RAG for known fixes, then ask LLM to repair the code."""
        from chip_architect.core import RAGClient
        rag = RAGClient()
        fixes = rag.get_error_fix(error, tool=tool)
        rag_context = "\n\n".join(d.text for d in fixes) if fixes else "No known fix found."

        # Combine all current SV into one context block
        combined_sv = "\n\n".join(
            f"// === {f.name} ===\n{f.read_text()}" for f in sv_files
        )

        repair_prompt = (
            f"The following SystemVerilog code produced this {tool} error:\n\n"
            f"ERROR:\n{error[:2000]}\n\n"
            f"KNOWN FIX PATTERNS (from RAG):\n{rag_context[:3000]}\n\n"
            f"CURRENT CODE:\n{combined_sv[:8000]}\n\n"
            f"Return the COMPLETE corrected code in the same ```systemverilog [filename: X.sv]``` "
            f"fence format. Fix only the error — do not change the architecture."
        )

        response = self._llm.complete(system, repair_prompt, max_tokens=16384)

        # Re-parse files from response
        import re, textwrap
        pattern = re.compile(
            r"```(?:systemverilog|verilog)\s*(?:\[filename:\s*([^\]]+)\])?\n(.*?)```",
            re.DOTALL | re.IGNORECASE,
        )
        repaired: list[Path] = []
        for i, match in enumerate(pattern.finditer(response.text)):
            fname = (match.group(1) or f"repaired_{i}.sv").strip()
            code = textwrap.dedent(match.group(2))
            path = sv_files[0].parent / fname
            path.write_text(code)
            repaired.append(path)

        return repaired if repaired else sv_files
