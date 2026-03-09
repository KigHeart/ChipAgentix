"""
chip_architect/hitl/gate_handler.py
=====================================
Base HITL gate handler. Pause → Notify → Poll → Resume.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

import structlog

from chip_architect.core import DesignState, HITLGateEnum

logger = structlog.get_logger(__name__)


class HITLGate(ABC):
    """
    Abstract HITL gate.
    Sets state.hitl_pending=True, assembles review package,
    notifies reviewer, polls for response, resumes on approval.
    """

    gate: HITLGateEnum
    poll_interval_seconds: int = 60
    timeout_hours: int = 72

    def run(self, state: DesignState) -> DesignState:
        if not state.hitl_pending:
            # First time hitting this gate
            state.trigger_hitl(self.gate)
            package = self.assemble_package(state)
            self._notify(state, package)
            logger.info("HITL gate triggered", gate=self.gate.value)

        # Poll for approval (in real deployment, this is event-driven)
        approved = self._poll_for_approval(state)
        if approved is not None:
            state.resolve_hitl(approved=approved, reviewer="human", comments="")
            if not approved:
                state.set_error(f"HITL {self.gate.value}: rejected by reviewer")
                logger.warning("HITL gate rejected", gate=self.gate.value)
            else:
                logger.info("HITL gate approved", gate=self.gate.value)

        return state

    @abstractmethod
    def assemble_package(self, state: DesignState) -> str:
        """Assemble the human-readable review package."""
        ...

    def _notify(self, state: DesignState, package: str) -> None:
        """Send notification to reviewer (Slack / email)."""
        logger.info("HITL notification sent", gate=self.gate.value, package_len=len(package))
        # TODO: wire chip_architect.hitl.notifier

    def _poll_for_approval(self, state: DesignState) -> bool | None:
        """
        In production: event-driven via webhook.
        In development: reads ./data/hitl_approval_{gate}.txt if it exists.
        Returns True=approved, False=rejected, None=still waiting.
        """
        from pathlib import Path
        approval_file = Path(f"./data/hitl_approval_{self.gate.value}.txt")
        if approval_file.exists():
            content = approval_file.read_text().strip().lower()
            approval_file.unlink()   # consume
            return content == "approve"
        return None   # still waiting
