"""Offline indexing of the synthetic, manifest-approved corpus only."""
import base64
import json
import os
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import TENANTS, ROLES, MATERIAL, RAG
from secure_rag.engine import load_engine, validate_snapshot
from secure_rag.vault import Vault
from secure_rag.crypto_store import EncryptedStore
from secure_rag.pii import PIIScreen
from secure_rag.demo_data import PII_RECORDS

def approved_records(store, screen):
    from rag_pipeline import chunks
    base = RAG / "documents"
    manifest = json.loads((base / "access_manifest.json").read_text())
    for rel, rule in sorted(manifest.items()):
        path = (base / rel).resolve()
        if not path.is_relative_to(base.resolve()) or path.suffix.lower() not in {".pdf",".docx",".md",".txt"}:
            raise ValueError("Invalid manifest source")
        roles = rule["allowed_roles"]
        did = rule["doc_id"]
        if not isinstance(roles, list) or not roles or any(r not in ROLES for r in roles):
            raise ValueError("Missing or invalid ACL")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", did):
            raise ValueError("Invalid doc ID")
        # Preserve the original only in a separate encrypted archive.
        store.write("hanya-ai", "doc_" + did, {
            "source": rel, "raw_b64": base64.b64encode(path.read_bytes()).decode(),
            "allowed_roles": roles,
        })
        title = screen.redact(rule["title"])
        for i, (heading, body, page) in enumerate(chunks(path, rule["title"]), 1):
            heading, body = screen.redact(heading), screen.redact(body)
            yield {"id": f"{did}:{i}", "text": heading + "\n" + body,
                   "metadata": dict(doc_id=did, title=title, department=screen.redact(rule["department"]),
                                    source=screen.redact(rel), heading_path=heading, page=page,
                                    sensitivity=rule["sensitivity"], tenant_id="hanya-ai",
                                    **{"allow_"+r: r in roles for r in ROLES})}

def demo_records(store, screen):
    fixtures = [
        ("finance_q3_report", "Q3 Financial Report", "Q3 revenue was $7.3 million.", "finance", ("finance", "executive")),
        ("hr_travel_policy", "Travel and Expense Policy", "Employees can claim up to $45 per day for meals.", "hr", ("employee", "finance", "executive")),
        ("hr_holidays", "Holiday Policy", "The company provides 9 holidays.", "hr", ROLES),
    ]
    for did, title, body, dept, allowed in fixtures:
        store.write("demo-company", "doc_"+did, {"text": body, "allowed_roles": allowed})
        title, body = screen.redact(title), screen.redact(body)
        heading = title + " > Policy details"
        yield {"id": did+":1", "text": heading+"\n"+body,
               "metadata": dict(doc_id=did, title=title, department=dept, source="synthetic/"+did,
                                heading_path=heading, page=0, sensitivity="restricted", tenant_id="demo-company",
                                **{"allow_"+r: r in allowed for r in ROLES})}

def main():
    import chromadb
    vault = Vault(token=(MATERIAL / "ingest.token").read_text().strip())
    try:
        os.environ["COHERE_API_KEY"] = vault.get("provider")["cohere_api_key"]
        Pipeline, _ = load_engine()
        screen = PIIScreen.local()
        store = EncryptedStore(vault)
        client = chromadb.EphemeralClient()
        for tenant in TENANTS:
            col = client.create_collection("ingest-" + tenant, embedding_function=None,
                                           metadata={"hnsw:space": "cosine"})
            pipeline = Pipeline(collection=col)
            rows = list(approved_records(store, screen) if tenant == "hanya-ai" else demo_records(store, screen))
            for record, fields in PII_RECORDS[tenant].items():
                for field, value in fields.items():
                    store.write(tenant, "pii_"+record+"_"+field, {"value": value})
            for i in range(0,len(rows),64):
                batch = rows[i:i+64]
                for row, vector in zip(batch, pipeline.embed([r["text"] for r in batch]), strict=True):
                    row["embedding"] = [float(x) for x in vector]
            snapshot = {"tenant": tenant, "model": pipeline.model, "rows": rows}
            validate_snapshot(snapshot, tenant)
            store.write(tenant, "index", snapshot)
            print(f"{tenant}: {len(rows)} chunks encrypted; classified PII stored separately")
    finally:
        vault.close()

if __name__ == "__main__":
    main()
