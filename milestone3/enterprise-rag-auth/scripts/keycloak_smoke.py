"""Integration smoke test against local Docker Keycloak, with disposable users.

Admin password grant is ONLY for local bootstrap test provisioning through
Keycloak's built-in admin-cli. The actual users log in with authorization code
+ S256 PKCE, using rag-browser (password/implicit grants disabled).
The RAG backend is a spy, so this test never calls Cohere.
"""
import base64
import hashlib
from html.parser import HTMLParser
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.request import Request
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag_service.app import create_app
from rag_service.auth import Settings, TokenVerifier, InvalidIdentity, PermissionDenied, IdentityUnavailable

KC = "http://localhost:8080"
ISSUER = KC + "/realms/enterprise-rag"
REDIRECT = "http://localhost:8000/docs/oauth2-redirect"
ADMIN = KC + "/admin/realms/enterprise-rag"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(response, allowed=(200,), phase="HTTP"):
    if response.status_code not in allowed:
        detail = ""
        try:
            error = response.json().get("error", "")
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


def localhost_cookie_header(cookie_jar, action):
    """Emulate a browser's Secure-cookie localhost exception for THIS test origin.

    HTTPX's Python cookie policy otherwise drops Keycloak's Secure login cookies
    on loopback HTTP. Keep normal domain/path/expiry matching, never forward to
    any other destination, and do not change the service's cookie/security policy.
    """
    parsed = urlparse(action)
    require(parsed.scheme == "http" and parsed.netloc == urlparse(KC).netloc
            and not parsed.username and not parsed.password, "Unexpected login action origin")
    local_jar = CookieJar(policy=DefaultCookiePolicy(secure_protocols=("https", "wss", "http")))
    for cookie in cookie_jar:
        local_jar.set_cookie(cookie)
    request = Request(action)
    local_jar.add_cookie_header(request)
    return request.get_header("Cookie", "")


def login(username, password):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(32)
    with httpx.Client(timeout=15, follow_redirects=False) as browser:
        response = browser.get(ISSUER + "/protocol/openid-connect/auth", params={
            "client_id": "rag-browser", "redirect_uri": REDIRECT, "response_type": "code",
            "scope": "openid", "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256",
        })
        check(response, phase="authorization request")
        form = LoginForm()
        form.feed(response.text)
        require(form.action, "Login form missing")
        action = urljoin(str(response.url), form.action)
        require(urlparse(action).netloc == urlparse(KC).netloc and urlparse(action).scheme == "http",
                "Unexpected login action origin")
        response = browser.post(action, data={**form.hidden, "username": username, "password": password},
                                headers={"Cookie": localhost_cookie_header(browser.cookies.jar, action)})
        check(response, (302, 303), phase="login form submission")
        location = urljoin(action, response.headers["location"])
        parsed = urlparse(location)
        require(parsed._replace(query="", fragment="").geturl() == REDIRECT, "Unexpected redirect")
        query = parse_qs(parsed.query)
        require(query.get("state") == [state] and len(query.get("code", [])) == 1, "State/code mismatch")
        result = check(browser.post(ISSUER + "/protocol/openid-connect/token", data={
            "grant_type": "authorization_code", "client_id": "rag-browser",
            "redirect_uri": REDIRECT, "code": query["code"][0], "code_verifier": verifier,
        }), phase="authorization code exchange").json()
        return result["access_token"]


def main():
    stage = "waiting for Keycloak"
    settings = dotenv_values(ROOT / ".env")
    users = []
    admin = None
    try:
        with httpx.Client(timeout=10) as http:
            for _ in range(90):
                try:
                    if http.get(ISSUER + "/.well-known/openid-configuration").is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(2)
            else:
                raise RuntimeError("Keycloak did not become ready")
            stage = "local admin bootstrap"
            token = check(http.post(KC + "/realms/master/protocol/openid-connect/token", data={
                "grant_type": "password", "client_id": "admin-cli",
                "username": settings["KC_ADMIN_USERNAME"], "password": settings["KC_ADMIN_PASSWORD"],
            })).json()["access_token"]
            admin = httpx.Client(timeout=15, headers={"Authorization": "Bearer " + token})
            stage = "locating resource client"
            clients = check(admin.get(ADMIN + "/clients", params={"clientId": "rag-api"})).json()
            require(len(clients) == 1, "Resource client not found")
            client_id = clients[0]["id"]

            calls = []

            def fake_rag(question, role):
                calls.append(role)
                return dict(question=question, user_role=role, trace_id="tr_" + "a" * 32,
                            answer="Synthetic smoke result", citations=[], grounded=False)

            config = Settings()
            verifier = TokenVerifier(config)
            with TestClient(create_app(config, verifier, engine=fake_rag)) as api:
                for role in ("intern", "finance"):
                    stage = f"provisioning disposable {role}"
                    username = "rag-smoke-" + secrets.token_hex(6)
                    password = secrets.token_urlsafe(32)
                    created = check(admin.post(ADMIN + "/users", json={
                        "username": username, "enabled": True, "emailVerified": True,
                        "firstName": "RAG", "lastName": "Smoke", "email": username + "@example.invalid",
                        "requiredActions": [],
                        "credentials": [{"type": "password", "value": password, "temporary": False}],
                    }), (201,))
                    user_id = created.headers["location"].rstrip("/").split("/")[-1]
                    users.append(user_id)
                    mapping = check(admin.get(ADMIN + f"/clients/{client_id}/roles/{role}")).json()
                    check(admin.post(ADMIN + f"/users/{user_id}/role-mappings/clients/{client_id}",
                                     json=[mapping]), (204,))
                    stage = f"actual PKCE login as {role}"
                    access_token = login(username, password)
                    try:
                        verifier.verify(access_token)
                    except (InvalidIdentity, PermissionDenied, IdentityUnavailable) as exc:
                        # These exception classes contain only fixed verifier reason codes.
                        raise RuntimeError(f"Verifier rejected token: {type(exc).__name__} {exc}") from None
                    headers = {"Authorization": "Bearer " + access_token}
                    identity = check(api.get("/api/v1/me", headers=headers)).json()
                    require(identity == {"subject": user_id, "role": role}, "Incorrect trusted identity")
                    check(api.post("/api/v1/ask", headers=headers, json={"question": "Q3 revenue"}))
                    require(calls[-1] == role, "Role did not propagate")
                    count = len(calls)
                    check(api.post("/api/v1/ask", headers=headers,
                                   json={"question": "Q3 revenue", "user_role": "executive"}), (422,))
                    require(len(calls) == count, "Injected role reached RAG")
                    print("PASS: actual Keycloak login, role assignment and API enforcement:", role, flush=True)
            require(calls == ["intern", "finance"], "Unexpected engine invocations")
            print("Keycloak integration smoke passed (no Cohere calls).")
    except Exception as exc:
        # No auth tokens, passwords, cookies, response body or redirect URLs in the output.
        safe = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        raise SystemExit(f"Smoke failed at {stage}: {safe}") from None
    finally:
        if admin is not None:
            for user_id in users:
                try:
                    response = admin.delete(ADMIN + f"/users/{user_id}")
                    if response.status_code != 204:
                        print("Warning: disposable user cleanup failed; remove rag-smoke-* in the local console.")
                except httpx.HTTPError:
                    print("Warning: disposable user cleanup failed.")
            admin.close()


if __name__ == "__main__":
    main()
