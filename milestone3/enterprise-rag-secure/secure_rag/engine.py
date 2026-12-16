"""Tenant-specific in-memory ChromaDB; persisted objects encrypted with Vault keys."""
import os
import sys
from threading import BoundedSemaphore
from .config import RAG, TENANTS, ROLES
from .crypto_store import EncryptedStore


def load_engine():
    if str(RAG) not in sys.path:
        sys.path.insert(0, str(RAG))
    from rag_pipeline import Pipeline
    from qa_engine import ask
    return Pipeline, ask


def validate_snapshot(snapshot, tenant):
    if tenant not in TENANTS or snapshot.get("tenant") != tenant:
        raise ValueError("Snapshot tenant mismatch")
    if snapshot.get("model") != os.getenv("COHERE_EMBEDDING_MODEL", "embed-v4.0"):
        raise ValueError("Embedding model mismatch")
    rows = snapshot["rows"]
    if not rows:
        raise ValueError("Empty index")
    for row in rows:
        m = row["metadata"]
        if m.get("tenant_id") != tenant or any(type(m.get("allow_" + r)) is not bool for r in ROLES):
            raise ValueError("Invalid tenant or ACL metadata")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate chunk IDs")
    return rows


class SecureEngine:
    def __init__(self, vault, store=None, screen=None):
        self.vault = vault
        self.store = store or EncryptedStore(vault)
        self.screen = screen
        self.capacity = BoundedSemaphore(1)
        self.indices = {}
        self.client = None

    def _pipeline(self, tenant):
        if tenant not in TENANTS:
            raise ValueError("Unknown tenant")
        if tenant not in self.indices:
            import chromadb
            Pipeline, _ = load_engine()
            rows = validate_snapshot(self.store.read(tenant, "index"), tenant)
            if self.client is None:
                self.client = chromadb.EphemeralClient()
            col = self.client.create_collection("secure-" + tenant, metadata={"hnsw:space": "cosine"},
                                                embedding_function=None)
            col.add(ids=[r["id"] for r in rows], documents=[r["text"] for r in rows],
                    metadatas=[r["metadata"] for r in rows], embeddings=[r["embedding"] for r in rows])
            self.indices[tenant] = Pipeline(collection=col)
        return self.indices[tenant]

    def ask(self, question, tenant, role, subject):
        if tenant not in TENANTS or role not in ROLES:
            raise ValueError("Invalid trusted context")
        if not self.capacity.acquire(blocking=False):
            raise RuntimeError("Answer service busy")
        try:
            # Only Vault supplies the provider credential. No user input or dotenv fallback.
            os.environ["COHERE_API_KEY"] = self.vault.get("provider")["cohere_api_key"]
            _, ask = load_engine()
            from qa_engine import model_json
            from cohere_client import client
            client.cache_clear()  # honor a provider credential update
            if self.screen is None:
                raise RuntimeError("PII screen required")
            question = self.screen.redact(question)

            def generate(system, payload):
                # Input questions and indexed evidence have been screened locally.
                result = model_json(system, payload)
                # Never forward a model-invented detected identifier to validation
                # or return it as an answer. Fall back to the normal refusal.
                for claim in result.get("claims", []):
                    if not isinstance(claim, dict):
                        return {"claims": []}
                    text = claim.get("text", "")
                    quote = claim.get("quote", "")
                    if not isinstance(text, str) or not isinstance(quote, str):
                        return {"claims": []}
                    if self.screen.redact(text) != text or self.screen.redact(quote) != quote:
                        return {"claims": []}
                return result
            pipeline = self._pipeline(tenant)

            def write_trace(trace):
                # All candidates must satisfy both tenant and document ACL.
                for field in ("pre_rerank_candidates", "candidates", "retrieved"):
                    for row in trace.get(field, []):
                        if row.get("tenant_id") != tenant or row.get("allow_" + role) is not True:
                            raise PermissionError("Unauthorized trace evidence")
                trace.update(tenant_id=tenant, subject=subject)
                self.store.write(tenant, trace["trace_id"], trace)

            return ask(question, role, pipeline=pipeline, rerank="adaptive", generate=generate, trace_writer=write_trace)
        finally:
            self.capacity.release()
