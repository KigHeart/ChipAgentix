"""
chip_architect/cli.py
======================
Command-line interface for CHIP-ARCHITECT v2.0.

Usage:
    chip-agentix run --spec examples/alu_8bit.yaml --pdk sky130
    chip-agentix resume --run-id <id>
    chip-agentix status --run-id <id>
"""

from __future__ import annotations

import uuid
from pathlib import Path

import click
import structlog

from chip_architect.core import DesignState, PDKTargetEnum

logger = structlog.get_logger(__name__)


@click.group()
@click.option("--log-level", default="INFO", help="Log level")
def main(log_level: str) -> None:
    """CHIP-ARCHITECT v2.0 — RTL-to-GDSII agentic pipeline."""
    import logging
    logging.basicConfig(level=getattr(logging, log_level.upper()))


@main.command()
@click.option("--spec", required=True, help="Path to design spec (YAML or .sv)")
@click.option("--pdk", default="sky130", help="PDK target: sky130 | ihp_sg13g2 | gf180 | tsmc_n2")
@click.option("--name", default=None, help="Design name (defaults to spec filename)")
@click.option("--signoff-pdk", default=None, help="Commercial sign-off PDK (optional)")
@click.option("--freq", default=200.0, type=float, help="Target frequency in MHz")
def run(spec: str, pdk: str, name: str | None, signoff_pdk: str | None, freq: float) -> None:
    """Start a new RTL-to-GDSII run."""
    from chip_architect.supervisor.graph import build_graph

    design_id = str(uuid.uuid4())[:8]
    design_name = name or Path(spec).stem

    click.echo(f"🚀 Starting CHIP-ARCHITECT run {design_id}")
    click.echo(f"   Spec : {spec}")
    click.echo(f"   PDK  : {pdk}")
    click.echo(f"   Name : {design_name}")
    click.echo()

    state = DesignState(
        design_id=design_id,
        design_name=design_name,
        spec_path=spec,
        open_pdk_target=PDKTargetEnum(pdk),
        signoff_pdk_target=PDKTargetEnum(signoff_pdk) if signoff_pdk else None,
    )
    state.ppa.frequency_mhz = freq

    graph = build_graph()
    config = {"configurable": {"thread_id": design_id}}

    click.echo("Running pipeline (streaming)...\n")
    for event in graph.stream(state, config=config):
        for node, value in event.items():
            stage = value.current_stage if hasattr(value, "current_stage") else "?"
            wns = value.ppa.wns_ps if hasattr(value, "ppa") else 0
            click.echo(f"  ✓ {node:<25}  stage={stage}  WNS={wns:.1f}ps")

    click.echo("\n✅ Pipeline complete!")


@main.command()
@click.option("--run-id", required=True)
def resume(run_id: str) -> None:
    """Resume a paused run from checkpoint (e.g. after HITL approval)."""
    from chip_architect.supervisor.graph import build_graph

    graph = build_graph()
    config = {"configurable": {"thread_id": run_id}}
    state = graph.get_state(config)

    if state is None:
        click.echo(f"❌ No run found with ID {run_id}")
        return

    click.echo(f"▶ Resuming run {run_id}...")
    for event in graph.stream(None, config=config):
        for node, value in event.items():
            click.echo(f"  ✓ {node}")


@main.command()
@click.option("--run-id", required=True)
def status(run_id: str) -> None:
    """Show current status of a run."""
    from chip_architect.supervisor.graph import build_graph

    graph = build_graph()
    config = {"configurable": {"thread_id": run_id}}
    snap = graph.get_state(config)

    if snap is None:
        click.echo(f"❌ No run found with ID {run_id}")
        return

    s = snap.values
    click.echo(f"Run ID  : {run_id}")
    click.echo(f"Stage   : {s.get('current_stage', '?')}")
    click.echo(f"WNS     : {s.get('ppa', {}).get('wns_ps', '?')} ps")
    click.echo(f"DRC     : {s.get('ppa', {}).get('drc_violations', '?')}")
    click.echo(f"HITL    : {'Pending' if s.get('hitl_pending') else 'None'}")


if __name__ == "__main__":
    main()
