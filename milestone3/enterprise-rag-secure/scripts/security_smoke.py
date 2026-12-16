"""Real TLS, Keycloak PKCE, live role revocation, Vault Transit and vector ACL checks.
No provider requests. Disposable test users and data.
"""
import base64
import hashlib
import json
import secrets
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
import httpx
from fastapi.testclient import TestClient
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from secure_rag.config import KC, ISSUER, ADMIN, CA, MATERIAL, API, AUDIENCE, BROWSER
from secure_rag.app import create_app
from secure_rag.identity import TokenVerifier, LivePolicy
from secure_rag.crypto_store import EncryptedStore
from secure_rag.vault import Vault, VaultUnavailable
from secure_rag.engine import SecureEngine
from secure_rag.pii import PIIScreen
REDIRECT = API + "/docs/oauth2-redirect"

def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(response, allowed=(200,), phase="HTTP"):
    if response.status_code not in allowed:
        detail = ""
        try:
            data = response.json()
            error = data.get("error", "")
            if data.get("detail") in ("Identity service unavailable", "Authorization service unavailable",
                                      "Answer service unavailable", "Record service unavailable"):
                detail = " API diagnostic=" + data["detail"]
            if error in {"invalid_request", "invalid_client", "invalid_grant", "invalid_scope",
                         "unauthorized_client", "access_denied", "server_error", "temporarily_unavailable"}:
                detail = " OAuth error=" + error
        except (ValueError, AttributeError):
            # Match known diagnostics only. Never copy raw login HTML or URLs.
            for hint in ("Invalid parameter: redirect_uri", "Invalid parameter: code_challenge",
                         "Invalid scopes", "HTTPS required", "Invalid client",
                         "Client not allowed", "Invalid username or password",
                         "We are sorry...", "Cookie not found", "Missing parameter"):
                if hint.casefold() in response.text.casefold():
                    detail = " login hint=" + hint
                    break
        raise RuntimeError(f"{phase}: HTTP {response.status_code}{detail}")
    return response


class LoginForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.active = False
        self.hidden = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("id") == "kc-form-login":
            self.action = attrs.get("action")
            self.active = True
        if self.active and tag == "input" and attrs.get("type") == "hidden" and attrs.get("name"):
            self.hidden[attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form" and self.active:
            self.active = False


def login(username, password):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(32)
    with httpx.Client(timeout=15, follow_redirects=False, verify=str(CA), trust_env=False) as browser:
        response = browser.get(ISSUER + "/protocol/openid-connect/auth", params={
            "client_id": BROWSER, "redirect_uri": REDIRECT, "response_type": "code",
            "scope": "openid", "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256",
        })
        check(response, phase="authorization request")
        form = LoginForm()
        form.feed(response.text)
        require(form.action, "Login form missing")
        action = urljoin(str(response.url), form.action)
        require(urlparse(action).netloc == urlparse(KC).netloc and urlparse(action).scheme == "https",
                "Unexpected login action origin")
        response = browser.post(action, data={**form.hidden, "username": username, "password": password})
        check(response, (302, 303), phase="login form submission")
        location = urljoin(action, response.headers["location"])
        parsed = urlparse(location)
        require(parsed._replace(query="", fragment="").geturl() == REDIRECT, "Unexpected redirect")
        query = parse_qs(parsed.query)
        require(query.get("state") == [state] and len(query.get("code", [])) == 1, "State/code mismatch")
        result = check(browser.post(ISSUER + "/protocol/openid-connect/token", data={
            "grant_type": "authorization_code", "client_id": BROWSER,
            "redirect_uri": REDIRECT, "code": query["code"][0], "code_verifier": verifier,
        }), phase="authorization code exchange").json()
        return result["access_token"]


def main():
    import logging
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    from cryptography.exceptions import InvalidTag
    from secure_rag.config import TENANTS, ROLES
    from secure_rag.engine import load_engine
    stage = "Vault and TLS"
    users = []
    admin = None
    runtime = Vault()
    ingest = Vault(token=(MATERIAL/"ingest.token").read_text().strip())
    root = Vault(token=json.loads((MATERIAL/"vault-operator.json").read_text())["root"])
    try:
        with tempfile.TemporaryDirectory() as temp:
            writer = EncryptedStore(ingest, temp)
            reader = EncryptedStore(runtime, temp)
            operator = EncryptedStore(root, temp)
            screen = PIIScreen.local()
            require("alex@example.invalid" not in screen.redact("Email alex@example.invalid"), "Email redaction failed")
            require("ABCDE1234F" not in screen.redact("PAN ABCDE1234F"), "PAN redaction failed")
            require(screen.redact("Q3 revenue was $24.8 million.") == "Q3 revenue was $24.8 million.", "Financial fact unexpectedly redacted")
            # Use real Chroma and production search implementation, deterministic
            # embeddings so these tests require no Cohere credential.
            for tenant, amount in zip(TENANTS, ("$24.8 million", "$7.3 million")):
                rows = []
                for did, body, allowed, vector in (
                    ("finance_report", f"Q3 revenue was {amount}.", ("finance","executive"), [1.,0.]),
                    ("holiday_policy", "Holiday policy provides 10 days.", ROLES, [0.,1.]),
                ):
                    rows.append({"id":did+":1", "text":body, "embedding":vector,
                        "metadata":dict(doc_id=did, title=did, tenant_id=tenant,
                            **{"allow_"+r:r in allowed for r in ROLES})})
                writer.write(tenant, "index", {"tenant":tenant,"model":"embed-v4.0","rows":rows})
                writer.write(tenant, "pii_EMP-001_email", {"value": tenant+"@example.invalid"})
                writer.write(tenant, "doc_finance_report", {"secret": amount})
            require(reader.read("hanya-ai","index")["tenant"]=="hanya-ai", "Index decrypt failed")
            for blocked in (lambda: reader.read("hanya-ai","doc_finance_report"),
                            lambda: runtime.rotate("hanya-ai","index"),
                            lambda: reader.rewrap("hanya-ai","index")):
                try: blocked()
                except (VaultUnavailable, httpx.HTTPStatusError): pass
                else: raise RuntimeError("Runtime exceeded key permissions")
            path = Path(temp)/"hanya-ai"/"index.enc"
            before = json.loads(path.read_text())
            root.rotate("hanya-ai","index")
            operator.rewrap("hanya-ai","index")
            after = json.loads(path.read_text())
            require(before["ciphertext"]==after["ciphertext"] and before["nonce"]==after["nonce"] and
                    before["wrapped_dek"]!=after["wrapped_dek"], "Rewrap changed payload or not DEK")
            require(reader.read("hanya-ai","index")["tenant"]=="hanya-ai", "Rotated decrypt failed")
            saved = path.read_bytes()
            other = Path(temp)/"demo-company"/"index.enc"
            original_other = other.read_bytes()
            other.write_bytes(saved)
            try: reader.read("demo-company","index")
            except (VaultUnavailable, InvalidTag): pass
            else: raise RuntimeError("Cross-tenant ciphertext accepted")
            other.write_bytes(original_other)
            print("PASS: real Vault envelope encryption, purpose/tenant separation, key rotation and least privilege", flush=True)
            stage = "live Keycloak role and tenant authorization"
            env = dict(line.split("=",1) for line in (MATERIAL/"bootstrap.env").read_text().splitlines())
            with httpx.Client(verify=str(CA),timeout=15,trust_env=False) as http:
                token = check(http.post(KC+"/realms/master/protocol/openid-connect/token", data={
                    "grant_type":"password","client_id":"admin-cli","username":env["KC_ADMIN_USERNAME"],
                    "password":env["KC_ADMIN_PASSWORD"]})).json()["access_token"]
            admin = httpx.Client(verify=str(CA),timeout=15,trust_env=False,headers={"Authorization":"Bearer "+token})
            resource = check(admin.get(ADMIN+"/clients",params={"clientId":AUDIENCE})).json()[0]["id"]
            engine = SecureEngine(runtime,reader,screen)
            calls = []
            def spy(q,t,r,sub):
                calls.append((t,r))
                pipeline = engine._pipeline(t)
                pipeline._embed = lambda texts: [[1.,0.] for _ in texts]
                trace = {}
                hits = pipeline.search(q,r,method="hybrid",rerank=False,trace=trace)
                require(all(h["tenant_id"]==t and h["allow_"+r] for h in hits), "Unauthorized vector result")
                answer = next((h["text"] for h in hits if h["doc_id"]=="finance_report"), "I don't have enough information to answer that.")
                return dict(question=q,user_role=r,answer=answer,trace_id="tr_"+"a"*32,citations=[])
            with TestClient(create_app(TokenVerifier(), LivePolicy(runtime), spy, screen, reader)) as api:
                for role in ("intern","finance"):
                    username = "secure-smoke-"+secrets.token_hex(6)
                    password = secrets.token_urlsafe(32)
                    created = check(admin.post(ADMIN+"/users",json={"username":username,"enabled":True,
                        "emailVerified":True,"firstName":"RAG","lastName":"Smoke","email":username+"@example.invalid",
                        "requiredActions":[],"credentials":[{"type":"password","value":password,"temporary":False}]}),(201,))
                    sub = created.headers["location"].rstrip("/").split("/")[-1]
                    users.append(sub)
                    mapping_url = ADMIN+f"/users/{sub}/role-mappings/clients/{resource}"
                    mapping = check(admin.get(ADMIN+f"/clients/{resource}/roles/hanya-ai--{role}")).json()
                    check(admin.post(mapping_url,json=[mapping]),(204,))
                    headers={"Authorization":"Bearer "+login(username,password)}
                    me = check(api.get("/api/v1/me",headers=headers),phase="authenticated /me").json()
                    require(me=={"subject":sub,"memberships":{"hanya-ai":role}}, "Live role mismatch")
                    url="/api/v1/tenants/hanya-ai/ask"
                    question={"question":"What was Q3 revenue?"}
                    answer=check(api.post(url,headers=headers,json=question),phase="authorized /ask").json()["answer"]
                    require(("$24.8 million" in answer)==(role=="finance"),"Permission leak or missing allowed answer")
                    check(api.post(url.replace("hanya-ai","demo-company"),headers=headers,json=question),(403,))
                    check(api.post(url,headers=headers,json={**question,"user_role":"finance"}),(422,))
                    pii="/api/v1/tenants/hanya-ai/pii/EMP-001/email"
                    check(api.get(pii,headers=headers),(403,))
                    if role=="finance":
                        grant = check(admin.get(ADMIN+f"/clients/{resource}/roles/hanya-ai--pii-read")).json()
                        check(admin.post(mapping_url,json=[grant]),(204,))
                        require(check(api.get(pii,headers=headers)).json()["value"]=="hanya-ai@example.invalid","PII grant failed")
                        check(admin.request("DELETE",mapping_url,json=[grant]),(204,))
                        check(api.get(pii,headers=headers),(403,))
                    check(admin.request("DELETE",mapping_url,json=[mapping]),(204,))
                    check(api.post(url,headers=headers,json=question),(403,))
                    print("PASS: real PKCE login, Chroma ACL, live role/PII revocation and cross-tenant denial:",role,flush=True)
            require(calls==[("hanya-ai","intern"),("hanya-ai","finance")],"Unauthorized request reached retrieval")
            print("Security integration smoke passed (no Cohere calls).")
    except Exception as exc:
        raise SystemExit(f"{stage} failed: {str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__}") from None
    finally:
        if admin:
            for sub in users:
                admin.delete(ADMIN+"/users/"+sub)
            admin.close()
        for v in (runtime,ingest,root): v.close()

if __name__ == "__main__":
    main()
