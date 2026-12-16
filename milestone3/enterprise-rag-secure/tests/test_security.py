import base64
import json
import os
import time
import uuid
from types import SimpleNamespace
import jwt
import unittest
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from secure_rag.pii import PIIScreen
from fastapi.testclient import TestClient
from secure_rag.app import create_app
from secure_rag.identity import TokenVerifier, Unavailable
from secure_rag.config import ISSUER, BROWSER, AUDIENCE
from secure_rag.crypto_store import EncryptedStore
from secure_rag.engine import validate_snapshot


def scenario():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    class JWKS:
        def get_signing_key_from_jwt(self, token):
            return SimpleNamespace(key=key.public_key())
    sub = str(uuid.uuid4())
    now = int(time.time())
    claims = dict(sub=sub, iss=ISSUER, aud=AUDIENCE, azp=BROWSER, typ="Bearer",
                  iat=now, exp=now+300, resource_access={AUDIENCE: {"roles": ["hanya-ai--executive"]}})
    class Policy:
        roles = {"hanya-ai": "intern"}
        fail = False
        def memberships(self, subject):
            assert subject == sub
            if self.fail:
                raise Unavailable()
            return self.roles.copy()
    policy = Policy()
    calls = []
    def engine(q, t, r, s):
        calls.append((t, r))
        return dict(question=q, user_role=r, answer="synthetic", citations=[], grounded=False,
                    trace_id="tr_"+"a"*32)
    def token(**override):
        return jwt.encode({**claims, **override}, key, algorithm="RS256", headers={"kid": "test"})
    api = TestClient(create_app(TokenVerifier(JWKS()), policy, engine))
    return api, policy, calls, token


def query(api, token, tenant="hanya-ai", **extra):
    return api.post("/api/v1/tenants/"+tenant+"/ask", headers={"Authorization": "Bearer "+token},
                    json={"question": "What was Q3 revenue?", **extra})


def check_live_role_not_stale_token(scenario):
    api, policy, calls, token = scenario
    assert query(api, token()).json()["user_role"] == "intern"
    assert calls == [("hanya-ai", "intern")]


def check_cross_tenant_and_role_injection(scenario):
    api, policy, calls, token = scenario
    assert query(api, token(), "demo-company").status_code == 403
    assert query(api, token(), user_role="executive").status_code == 422
    assert query(api, token(), tenant_id="demo-company").status_code == 422
    assert not calls


def check_revoke_same_token(scenario):
    api, policy, calls, token = scenario
    signed = token()
    assert query(api, signed).status_code == 200
    policy.roles = {}
    assert query(api, signed).status_code == 403
    assert len(calls) == 1


def check_different_tenant_roles(scenario):
    api, policy, calls, token = scenario
    policy.roles["demo-company"] = "finance"
    signed = token()
    assert query(api, signed).json()["user_role"] == "intern"
    assert query(api, signed, "demo-company").json()["user_role"] == "finance"
    assert calls == [("hanya-ai", "intern"), ("demo-company", "finance")]


def check_policy_outage_fails_closed(scenario):
    api, policy, calls, token = scenario
    policy.fail = True
    assert query(api, token()).status_code == 503
    assert not calls


def check_wrong_token(scenario):
    api, policy, calls, token = scenario
    for bad in [{"aud": "another"}, {"iss": "https://bad.invalid"}, {"typ": "ID"},
                {"azp": "other"}, {"exp": 1}, {"sub": "../admin"}]:
        assert query(api, token(**bad)).status_code == 401
    assert not calls


def check_revoke_during_request(scenario):
    _, policy, calls, token = scenario
    class Verifier:
        def verify(self, token):
            return "user"
    class Policy:
        roles = {"hanya-ai": "finance"}
        def memberships(self, subject):
            return self.roles
    p = Policy()
    def revoke(q, t, r, s):
        p.roles = {}
        return dict(question=q, user_role=r, answer="SECRET", trace_id="tr_"+"a"*32)
    api = TestClient(create_app(Verifier(), p, revoke))
    answer = query(api, token())
    assert answer.status_code == 403
    assert "SECRET" not in answer.text


class FakeKMS:
    """Unit-test double, not a production key manager."""
    def __init__(self):
        self.keys = {}
        self.current = 1
    def _wrap(self, tenant, kind, key):
        kek = self.keys.setdefault((tenant, kind, self.current), os.urandom(32))
        nonce = os.urandom(12)
        return str(self.current)+":"+base64.b64encode(nonce+AESGCM(kek).encrypt(nonce,key,b"wrap")).decode()
    def generate(self, tenant, kind):
        key = os.urandom(32)
        return key, self._wrap(tenant, kind, key)
    def unwrap(self, tenant, kind, wrapped):
        version, ciphertext = wrapped.split(":")
        raw = base64.b64decode(ciphertext)
        kek = self.keys.setdefault((tenant, kind, int(version)), os.urandom(32))
        return AESGCM(kek).decrypt(raw[:12],raw[12:],b"wrap")
    def rewrap(self, tenant, kind, wrapped):
        return self._wrap(tenant, kind, self.unwrap(tenant, kind, wrapped))

def check_encrypted_roundtrip_and_tamper(tmp_path):
    kms = FakeKMS()
    store = EncryptedStore(kms, tmp_path)
    secret = {"text": "PRIVATE Q3 24.8 million"}
    store.write("hanya-ai", "index", secret)
    blob = tmp_path / "hanya-ai" / "index.enc"
    raw = blob.read_bytes()
    assert b"PRIVATE" not in raw
    assert store.read("hanya-ai", "index") == secret
    store.write("hanya-ai", "index", secret)
    first, second = json.loads(raw), json.loads(blob.read_bytes())
    assert first["nonce"] != second["nonce"] and first["wrapped_dek"] != second["wrapped_dek"]
    dest = tmp_path / "demo-company"
    dest.mkdir()
    (dest / "index.enc").write_bytes(raw)
    with unittest.TestCase().assertRaises(InvalidTag):
        store.read("demo-company", "index")
    kms.current = 2
    store.rewrap("hanya-ai", "index")
    third = json.loads(blob.read_bytes())
    assert third["ciphertext"] == second["ciphertext"] and third["nonce"] == second["nonce"]
    assert third["wrapped_dek"].startswith("2:") and store.read("hanya-ai", "index") == secret
    raw_cipher = base64.b64decode(third["ciphertext"])
    third["ciphertext"] = base64.b64encode(raw_cipher[:-1] + bytes([raw_cipher[-1] ^ 1])).decode()
    blob.write_text(json.dumps(third))
    with unittest.TestCase().assertRaises(InvalidTag):
        store.read("hanya-ai", "index")

def check_snapshot_acl_and_tenant():
    s = {"tenant": "hanya-ai", "model": "embed-v4.0", "rows": [
        {"id": "report:1", "metadata": {"tenant_id": "hanya-ai", "allow_intern": False,
                                          "allow_employee": False, "allow_finance": True, "allow_executive": True}}
    ]}
    assert validate_snapshot(s, "hanya-ai")
    with unittest.TestCase().assertRaises(ValueError):
        validate_snapshot(s, "demo-company")
    s["rows"][0]["metadata"]["tenant_id"] = "demo-company"
    with unittest.TestCase().assertRaises(ValueError):
        validate_snapshot(s, "hanya-ai")


class SecurityTests(unittest.TestCase):
    def test_live_role_not_stale_token(self): check_live_role_not_stale_token(scenario())
    def test_cross_tenant_and_role_injection(self): check_cross_tenant_and_role_injection(scenario())
    def test_revoke_same_token(self): check_revoke_same_token(scenario())
    def test_different_tenant_roles(self): check_different_tenant_roles(scenario())
    def test_policy_outage_fails_closed(self): check_policy_outage_fails_closed(scenario())
    def test_wrong_token(self): check_wrong_token(scenario())
    def test_revoke_during_request(self): check_revoke_during_request(scenario())
    def test_encrypted_roundtrip_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            check_encrypted_roundtrip_and_tamper(Path(d))
    def test_snapshot_acl_and_tenant(self): check_snapshot_acl_and_tenant()

    def test_local_pii_boundary(self):
        screen = PIIScreen(SimpleNamespace(analyze=lambda **kwargs: []))
        self.assertEqual(screen.redact("Contact alex@example.invalid or ABCDE1234F"), "Contact [REDACTED] or [REDACTED]")
        self.assertEqual(screen.redact("Q3 revenue was $24.8 million."), "Q3 revenue was $24.8 million.")
        class Verifier:
            def verify(self, token): return "user"
        class Policy:
            def memberships(self, subject): return {"hanya-ai": "intern"}
        calls = []
        def engine(q,t,r,s):
            calls.append(q)
            return dict(question=q,user_role=r,answer="refusal",trace_id="tr_"+"a"*32)
        api = TestClient(create_app(Verifier(), Policy(), engine, screen))
        result = query(api, "token", question="Who owns alex@example.invalid?")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(calls, ["Who owns [REDACTED]?"])
        self.assertNotIn("alex@example.invalid", result.text)

    def test_pii_grant_required_and_live(self):
        class Verifier:
            def verify(self, token): return "user"
        class Policy:
            allow = False
            def can_read_pii(self, sub, tenant): return self.allow and tenant=="hanya-ai"
        policy = Policy()
        reads = []
        class Store:
            def read(self, t, item):
                reads.append((t,item))
                return {"value": "alex@example.invalid"}
        api = TestClient(create_app(Verifier(), policy, None, pii_store=Store()))
        url = "/api/v1/tenants/hanya-ai/pii/EMP-001/email"
        headers = {"Authorization": "Bearer token"}
        self.assertEqual(api.get(url, headers=headers).status_code, 403)
        self.assertEqual(reads, [])
        policy.allow = True
        self.assertEqual(api.get(url, headers=headers).json()["value"], "alex@example.invalid")
        self.assertEqual(api.get(url.replace("hanya-ai","demo-company"), headers=headers).status_code,403)
        policy.allow = False
        self.assertEqual(api.get(url, headers=headers).status_code, 403)
        self.assertEqual(len(reads),1)
