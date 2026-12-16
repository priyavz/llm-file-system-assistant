"""Keep V2.2 unchanged. Import its engine only after successful authorization."""
from pathlib import Path
from threading import BoundedSemaphore
import os
import sys

RAG_ROOT = Path(__file__).resolve().parents[3] / "milestone2" / "enterprise-rag-cohere-optimized"
_capacity = BoundedSemaphore(1)


def ask_existing_rag(question: str, role: str) -> dict:
    from dotenv import load_dotenv
    if not _capacity.acquire(blocking=False):
        raise RuntimeError("RAG busy")
    try:
        load_dotenv(RAG_ROOT / ".env", override=False)
        if not os.environ.get("COHERE_API_KEY"):
            raise RuntimeError("Cohere configuration unavailable")
        # A missing index would otherwise look like an unsupported answer.
        if not (RAG_ROOT / "vector_store").is_dir():
            raise RuntimeError("Index unavailable")
        if str(RAG_ROOT) not in sys.path:
            sys.path.insert(0, str(RAG_ROOT))
        from rag_pipeline import Pipeline
        from qa_engine import ask
        pipeline = Pipeline()
        if pipeline.col.count() == 0:
            raise RuntimeError("Index empty")
        return ask(question, role, pipeline=pipeline, rerank="adaptive")
    finally:
        _capacity.release()
