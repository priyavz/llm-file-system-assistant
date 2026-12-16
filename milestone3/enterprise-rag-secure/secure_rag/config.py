from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = ROOT / "material"
DATA = ROOT / "encrypted"
RAG = ROOT.parents[1] / "milestone2" / "enterprise-rag-cohere-optimized"
KC = "https://localhost:8443"
ISSUER = KC + "/realms/enterprise-rag-secure"
ADMIN = KC + "/admin/realms/enterprise-rag-secure"
VAULT = "https://localhost:8200"
API = "https://localhost:8444"
CA = MATERIAL / "ca.crt"
AUDIENCE = "rag-secure-api"
BROWSER = "rag-secure-browser"
POLICY_CLIENT = "rag-policy"
TENANTS = ("hanya-ai", "demo-company")
ROLES = ("intern", "employee", "finance", "executive")
