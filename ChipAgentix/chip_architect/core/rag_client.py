"""
chip_architect/core/rag_client.py
===================================
Shared RAG (Retrieval-Augmented Generation) client backed by ChromaDB.

Collections (150k+ documents total):
  eda_errors        — error → fix pairs
  pdk_docs          — IHP / sky130 / TSMC PDK reference docs
  tool_manuals      — OpenROAD, Yosys, KLayout, etc.
  divergence_db     — OSS vs commercial paired results
  eco_solutions     — historical ECO request → solution pairs
  academic_papers   — AlphaChip, TritonRoute, ABC, SymbiYosys, etc.
  drc_patterns      — DRC auto-fix patterns per PDK
  community_issues  — GitHub issue resolutions
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

import structlog

logger = structlog.get_logger(__name__)

COLLECTION_EDA_ERRORS    = "eda_errors"
COLLECTION_PDK_DOCS      = "pdk_docs"
COLLECTION_TOOL_MANUALS  = "tool_manuals"
COLLECTION_DIVERGENCE    = "divergence_db"
COLLECTION_ECO_SOLUTIONS = "eco_solutions"
COLLECTION_PAPERS        = "academic_papers"
COLLECTION_DRC_PATTERNS  = "drc_patterns"
COLLECTION_COMMUNITY     = "community_issues"

ALL_COLLECTIONS = [
    COLLECTION_EDA_ERRORS,
    COLLECTION_PDK_DOCS,
    COLLECTION_TOOL_MANUALS,
    COLLECTION_DIVERGENCE,
    COLLECTION_ECO_SOLUTIONS,
    COLLECTION_PAPERS,
    COLLECTION_DRC_PATTERNS,
    COLLECTION_COMMUNITY,
]


@dataclass
class Document:
    id: str
    text: str
    metadata: dict[str, str]


class RAGClient:
    """
    Shared RAG client for all 14 agents.

    Usage:
        rag = RAGClient()
        docs = rag.query("Yosys error: unknown cell type", n=5)
        fix  = rag.get_error_fix("ERROR: unknown cell type '$_DFF_P_'")
    """

    def __init__(self) -> None:
        self._log = structlog.get_logger(self.__class__.__name__)
        self._client = self._connect()

    def _connect(self):
        try:
            import chromadb  # type: ignore

            host = os.getenv("CHROMA_HOST", "localhost")
            port = int(os.getenv("CHROMA_PORT", "8000"))
            persist_dir = os.getenv("CHROMA_PERSIST_DIR", "./data/chroma")

            if host == "localhost":
                # Local persistent client
                client = chromadb.PersistentClient(path=persist_dir)
            else:
                client = chromadb.HttpClient(host=host, port=port)

            self._log.info("ChromaDB connected", host=host)
            return client
        except Exception as exc:
            self._log.warning("ChromaDB unavailable — RAG disabled", exc=str(exc))
            return None

    # ── Query API ─────────────────────────────────────────────────────────────

    def query(
        self,
        text: str,
        *,
        n: int = 5,
        collection: str = COLLECTION_EDA_ERRORS,
        where: Optional[dict] = None,
    ) -> list[Document]:
        """Semantic search across a collection."""
        if not self._client:
            return []
        try:
            col = self._client.get_or_create_collection(collection)
            kwargs: dict = {"query_texts": [text], "n_results": min(n, col.count() or 1)}
            if where:
                kwargs["where"] = where
            results = col.query(**kwargs)

            docs = []
            for i, doc_text in enumerate(results["documents"][0]):
                docs.append(Document(
                    id=results["ids"][0][i],
                    text=doc_text,
                    metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                ))
            return docs
        except Exception as exc:
            self._log.error("RAG query failed", exc=str(exc))
            return []

    def get_error_fix(self, error_text: str, tool: Optional[str] = None) -> list[Document]:
        """Retrieve known fixes for a tool error message."""
        where = {"tool": tool} if tool else None
        return self.query(
            error_text,
            n=5,
            collection=COLLECTION_EDA_ERRORS,
            where=where,
        )

    def get_tool_patterns(self, tool: str, stage: str) -> list[Document]:
        """Retrieve known-good usage patterns for a specific tool + stage."""
        return self.query(
            f"{tool} {stage} usage patterns",
            n=5,
            collection=COLLECTION_TOOL_MANUALS,
            where={"tool": tool},
        )

    def get_eco_solution(self, eco_description: str) -> list[Document]:
        """Retrieve historical ECO solutions matching a description."""
        return self.query(eco_description, n=3, collection=COLLECTION_ECO_SOLUTIONS)

    def get_drc_fix(self, violation_rule: str, pdk: str) -> list[Document]:
        """Retrieve auto-fix patterns for a specific DRC rule + PDK."""
        return self.query(
            f"{pdk} {violation_rule}",
            n=5,
            collection=COLLECTION_DRC_PATTERNS,
            where={"pdk": pdk},
        )

    # ── Ingest API ────────────────────────────────────────────────────────────

    def ingest(self, docs: list[Document], collection: str) -> int:
        """Ingest documents into a collection. Returns count ingested."""
        if not self._client or not docs:
            return 0
        try:
            col = self._client.get_or_create_collection(collection)
            col.upsert(
                ids=[d.id for d in docs],
                documents=[d.text for d in docs],
                metadatas=[d.metadata for d in docs],
            )
            self._log.info("RAG ingest", collection=collection, count=len(docs))
            return len(docs)
        except Exception as exc:
            self._log.error("RAG ingest failed", exc=str(exc))
            return 0
