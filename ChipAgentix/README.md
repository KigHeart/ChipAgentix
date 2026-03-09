# ChipAgentix — CHIP-ARCHITECT v2.0

> **RTL-to-GDSII in a single command. 14 AI agents. Open-source-first.**

[![CI](https://github.com/KigHeart/ChipAgentix/actions/workflows/ci.yml/badge.svg)](https://github.com/KigHeart/ChipAgentix/actions)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://python.org)
[![License](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

---

## Architecture

```
Spec (NL / SystemVerilog)
        │
        ▼
┌──────────────────────────────────────────────────────────────────┐
│                    LangGraph StateGraph                          │
│                                                                  │
│  A00 Tool Broker ──► A01 RTL ──► A02 Lint/CDC/Formal            │
│                                        │                         │
│                              G1 HITL Gate                        │
│                                        │                         │
│  A03 Synthesis ◄────────────────────────                        │
│       │                                                          │
│  A04 DFT ──► A05 Floorplan ──► A06 Placement ──► A07 CTS       │
│                                                        │         │
│  A08 Routing ◄─────────────────────────────────────────         │
│       │                                                          │
│  A09 STA/Power ──► G2 HITL ──► A10 PhysVerif ──► A11 Extract  │
│                                                        │         │
│  A12 Sign-off ◄────────────────────────────────────────         │
│       │                                                          │
│  G3 HITL Gate ──► GDSII + TOK Package                           │
│                                                          │       │
│  A13 Equiv. Verif (cross-validates OSS vs commercial) ◄──       │
└──────────────────────────────────────────────────────────────────┘
```

## PDK Targets

| PDK | Tier | Use Case |
|-----|------|----------|
| `sky130` | T1/T2 OSS | Development, academic, prototyping |
| `ihp_sg13g2` | T1/T2 OSS | Analog/RF, BiCMOS research |
| `gf180` | T2 OSS | Low-power IoT |
| `tsmc_n2` | T4 Commercial | Production tape-out |
| `tsmc_n3` | T4 Commercial | Production tape-out |

## Quick Start

```bash
# 1. Clone & install
git clone https://github.com/KigHeart/ChipAgentix.git
cd ChipAgentix
pip install -e ".[dev]"

# 2. Set env vars
cp .env.example .env
# Edit .env: add ANTHROPIC_API_KEY

# 3. Run on a spec
chip-agentix run --spec examples/alu_8bit.yaml --pdk sky130

# 4. Run tests
pytest
```

## Repository Structure

```
ChipAgentix/
├── chip_architect/
│   ├── core/               # DesignState, EDAToolWrapper, LLMClient, RAGClient
│   ├── supervisor/         # LangGraph DAG, routers, checkpointer
│   ├── agents/
│   │   ├── agent00_tool_broker/
│   │   ├── agent01_rtl/
│   │   ├── agent02_lint/
│   │   ├── agent03_synthesis/
│   │   ├── agent04_dft/
│   │   ├── agent05_floorplan/
│   │   ├── agent06_placement/
│   │   ├── agent07_cts/
│   │   ├── agent08_routing/
│   │   ├── agent09_sta_power/
│   │   ├── agent10_physical_verif/
│   │   ├── agent11_extraction/
│   │   ├── agent12_signoff/
│   │   └── agent13_equiv_verif/
│   ├── rag/                # ChromaDB vector store + ingestion pipeline
│   └── hitl/               # Human-in-the-loop gate handlers
├── tests/
├── scripts/
├── docs/
└── .github/workflows/
```

## Contributing

See [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md).  
Architecture decisions: [docs/ADR/](docs/ADR/).

---
*MotqcoAfrica LAB · Nairobi, Kenya*
