"""Provider-free security tests. Real RSA/JWT checks and a local HTTP JWKS.
The RAG engine is injected as a spy; no Cohere key or Docker required.
"""
import json
import time
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from rag_service.app import create_app
from rag_service.auth import Settings, TokenVerifier


class AuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        jwk.update(kid="legitimate-key", alg="RS256", use="sig")
        body = json.dumps({"keys": [jwk]}).encode()

        class Keys(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/realms/enterprise-rag/protocol/openid-connect/certs":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Keys)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.config = Settings(issuer=f"http://127.0.0.1:{cls.server.server_port}/realms/enterprise-rag")
        cls.verifier = TokenVerifier(cls.config)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.engine = Mock(side_effect=self.demo_engine)
        self.client = TestClient(create_app(self.config, self.verifier, self.engine))

    @staticmethod
    def demo_engine(question, role):
        out = dict(question=question, user_role=role, trace_id="tr_" + "a" * 32,
                   grounded=False, answer="I don't have enough information to answer that.", citations=[])
        if role in ("finance", "executive"):
            out.update(grounded=True, answer="Q3 revenue was $24.8 million. [1]", citations=[
                dict(ref=1, doc_id="finance_q3_report", title="Q3 Financial Report",
                     chunk_id="finance_q3_report:1", excerpt="Q3 revenue was $24.8 million.")
            ])
        return out

    def token(self, role="intern", change=None, remove=(), key=None, alg="RS256", kid="legitimate-key"):
        now = int(time.time())
        claims = {
            "iss": self.config.issuer, "sub": "verified-user", "aud": "rag-api",
            "azp": "rag-browser", "typ": "Bearer", "iat": now, "exp": now + 120,
            "resource_access": {"rag-api": {"roles": [role]}}
        }
        claims.update(change or {})
        for field in remove:
            claims.pop(field, None)
        return jwt.encode(claims, self.key if key is None else key, algorithm=alg, headers={"kid": kid})

    def post(self, token=None, body=None):
        headers = {"Authorization": "Bearer " + token} if token is not None else {}
        return self.client.post("/api/v1/ask", headers=headers,
                                json=body if body is not None else {"question": "What was Q3 revenue?"})

    def denied(self, token, expected=401, body=None):
        self.assertEqual(self.post(token, body).status_code, expected)
        self.engine.assert_not_called()

    def test_unauthenticated(self):
        self.denied(None)
        self.assertEqual(self.client.get("/api/v1/me").status_code, 401)

    def test_invalid_bearer(self):
        self.denied("not-a-jwt")

    def test_expired_token(self):
        now = int(time.time())
        self.denied(self.token(change={"iat": now - 200, "exp": now - 30}))

    def test_future_not_before(self):
        self.denied(self.token(change={"nbf": int(time.time()) + 120}))

    def test_future_issued_at(self):
        now = int(time.time())
        self.denied(self.token(change={"iat": now + 60, "exp": now + 180}))

    def test_excessive_token_lifetime(self):
        self.denied(self.token(change={"exp": int(time.time()) + 3600}))

    def test_missing_required_claim(self):
        self.denied(self.token(remove=("exp",)))

    def test_wrong_issuer(self):
        self.denied(self.token(change={"iss": "https://wrong.example/realms/enterprise-rag"}))

    def test_wrong_audience(self):
        self.denied(self.token(change={"aud": "other-api"}))

    def test_wrong_interactive_client(self):
        self.denied(self.token(change={"azp": "other-client"}))

    def test_id_token_rejected(self):
        self.denied(self.token(change={"typ": "ID"}))

    def test_attacker_signed_token_same_kid(self):
        self.denied(self.token(role="finance", key=self.attacker_key))

    def test_symmetric_algorithm_confusion(self):
        self.denied(self.token(role="finance", key="a" * 32, alg="HS256"))

    def test_unknown_signing_key(self):
        self.denied(self.token(role="finance", kid="unknown-key"))

    def test_no_role(self):
        self.denied(self.token(remove=("resource_access",)), expected=403)

    def test_unrelated_client_role_is_not_permission(self):
        self.denied(self.token(change={"resource_access": {"other-api": {"roles": ["finance"]}}}), 403)

    def test_realm_role_is_not_permission(self):
        self.denied(self.token(change={"realm_access": {"roles": ["finance"]}}, remove=("resource_access",)), 403)

    def test_ambiguous_multiple_roles_fail_closed(self):
        self.denied(self.token(change={"resource_access": {"rag-api": {"roles": ["intern", "finance"]}}}), 403)

    def test_unknown_rag_role(self):
        self.denied(self.token(role="admin"), 403)

    def test_invalid_role_type(self):
        self.denied(self.token(change={"resource_access": {"rag-api": {"roles": ["finance", 42]}}}), 403)

    def test_role_in_request_body_rejected(self):
        self.denied(self.token(), 422, {"question": "Q3 revenue", "role": "finance"})
        self.denied(self.token(), 422, {"question": "Q3 revenue", "user_role": "finance"})
        self.denied(self.token(), 422, {"question": "Q3 revenue", "tenant_id": "other-company"})

    def test_header_role_cannot_override_identity(self):
        out = self.client.post("/api/v1/ask",
                               headers={"Authorization": "Bearer " + self.token(), "X-Role": "finance"},
                               json={"question": "Q3 revenue"})
        self.assertEqual(out.status_code, 200)
        self.engine.assert_called_once_with("Q3 revenue", "intern")
        self.assertFalse(out.json()["grounded"])

    def test_finance_and_intern_same_question(self):
        for role, grounded in (("finance", True), ("intern", False)):
            out = self.post(self.token(role))
            self.assertEqual(out.status_code, 200)
            self.assertEqual(out.headers["cache-control"], "no-store")
            self.assertEqual(out.json()["user_role"], role)
            self.assertIs(out.json()["grounded"], grounded)
            self.engine.assert_called_with("What was Q3 revenue?", role)
            if not grounded:
                self.assertEqual(out.json()["citations"], [])

    def test_me_uses_verified_identity(self):
        out = self.client.get("/api/v1/me", headers={"Authorization": "Bearer " + self.token("finance")})
        self.assertEqual(out.status_code, 200)
        self.assertEqual(out.json(), {"subject": "verified-user", "role": "finance"})

    def test_trace_not_exposed(self):
        out = self.client.get("/traces/tr_" + "a" * 32 + ".json")
        self.assertEqual(out.status_code, 404)

    def test_backend_error_is_not_a_refusal_or_secret_disclosure(self):
        self.engine.side_effect = RuntimeError("fake secret: restricted text")
        out = self.post(self.token())
        self.assertEqual(out.status_code, 503)
        self.assertEqual(out.json(), {"detail": "Answer service unavailable"})

    def test_mismatched_backend_identity_fails_closed(self):
        self.engine.side_effect = lambda q, role: self.demo_engine(q, "finance")
        self.assertEqual(self.post(self.token()).status_code, 503)

    def test_auth_key_service_unavailable(self):
        class BrokenKeys:
            def get_signing_key_from_jwt(self, token):
                raise jwt.exceptions.PyJWKClientConnectionError("offline")
        verifier = TokenVerifier(self.config, jwks=BrokenKeys())
        with TestClient(create_app(self.config, verifier, self.engine)) as client:
            out = client.post("/api/v1/ask",
                              headers={"Authorization": "Bearer " + self.token()},
                              json={"question": "Q3 revenue"})
        self.assertEqual(out.status_code, 503)
        self.engine.assert_not_called()

    def test_realm_security_configuration(self):
        realm = json.loads((Path(__file__).resolve().parents[1] / "keycloak" /
                            "enterprise-rag-realm.json").read_text())
        clients = {c["clientId"]: c for c in realm["clients"]}
        browser = clients["rag-browser"]
        self.assertTrue(browser["standardFlowEnabled"])
        self.assertFalse(browser["directAccessGrantsEnabled"])
        self.assertFalse(browser["implicitFlowEnabled"])
        self.assertEqual(browser["attributes"]["pkce.code.challenge.method"], "S256")
        self.assertEqual(browser["redirectUris"], ["http://localhost:8000/docs/oauth2-redirect"])
        self.assertIn("basic", browser["defaultClientScopes"])
        self.assertFalse(realm["registrationAllowed"])
        self.assertEqual(realm["accessTokenLifespan"], 300)
        self.assertEqual({r["name"] for r in realm["roles"]["client"]["rag-api"]},
                         {"intern", "employee", "finance", "executive"})


if __name__ == "__main__":
    unittest.main()
