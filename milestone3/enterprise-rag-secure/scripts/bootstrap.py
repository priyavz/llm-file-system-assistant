"""Local operator: initialize/unseal persistent Vault and provision read-only policy client.

Repeat with --unseal-only after container restarts; never reinitialize existing storage.
"""
import argparse
import getpass
import json
import os
import sys
import time
from pathlib import Path
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import MATERIAL, CA, KC, ADMIN, VAULT, TENANTS, AUDIENCE, POLICY_CLIENT
from secure_rag.crypto_store import PURPOSES, key_name
from init_local import write


def expect(r, codes=(200, 204)):
    if r.status_code not in codes:
        raise RuntimeError(f"Bootstrap HTTP {r.status_code}")
    return r.json() if r.content else {}


def ready(http, url, codes):
    for _ in range(90):
        try:
            if http.get(url).status_code in codes:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError("Service not ready")


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--unseal-only", action="store_true")
    mode.add_argument("--policy-only", action="store_true",
                      help="Update and verify the existing Keycloak policy client; keep Vault tokens and provider key")
    p.add_argument("--test-provider", action="store_true", help="CI only: store a fake provider key")
    args = p.parse_args()
    if args.policy_only and not (MATERIAL / "app.token").is_file():
        raise RuntimeError("--policy-only requires a completed bootstrap")
    with httpx.Client(verify=str(CA), trust_env=False, timeout=15) as h:
        ready(h, VAULT + "/v1/sys/health", {200, 501, 503})
        state = expect(h.get(VAULT + "/v1/sys/init"))
        key_file = MATERIAL / "vault-operator.json"
        if not state["initialized"]:
            if args.unseal_only:
                raise RuntimeError("Vault not initialized")
            init = expect(h.put(VAULT + "/v1/sys/init", json={"secret_shares": 1, "secret_threshold": 1}))
            write(key_file, json.dumps({"unseal": init["keys_base64"][0], "root": init["root_token"]}).encode())
        operator = json.loads(key_file.read_text())
        if expect(h.get(VAULT + "/v1/sys/seal-status"))["sealed"]:
            status = expect(h.put(VAULT + "/v1/sys/unseal", json={"key": operator["unseal"]}))
            if status["sealed"]:
                raise RuntimeError("Vault still sealed")
        if args.unseal_only:
            print("Vault unsealed.")
            return
        vh = {"X-Vault-Token": operator["root"]}
        if "rag/" not in expect(h.get(VAULT + "/v1/sys/mounts", headers=vh))["data"]:
            expect(h.post(VAULT + "/v1/sys/mounts/rag", headers=vh,
                          json={"type": "kv", "options": {"version": "2"}}))
        ready(h, KC + "/realms/enterprise-rag-secure/.well-known/openid-configuration", {200})
        env = dict(line.split("=", 1) for line in (MATERIAL / "bootstrap.env").read_text().splitlines())
        admin_token = expect(h.post(KC + "/realms/master/protocol/openid-connect/token", data={
            "grant_type": "password", "client_id": "admin-cli", "username": env["KC_ADMIN_USERNAME"],
            "password": env["KC_ADMIN_PASSWORD"]}))["access_token"]
        ah = {"Authorization": "Bearer " + admin_token}

        def client_id(name):
            rows = expect(h.get(ADMIN + "/clients", headers=ah, params={"clientId": name}))
            return rows[0]["id"] if len(rows) == 1 else None

        resource = client_id(AUDIENCE)
        if not resource:
            raise RuntimeError("Resource client missing")
        service = client_id(POLICY_CLIENT)
        if service is None:
            expect(h.post(ADMIN + "/clients", headers=ah, json={
                "clientId": POLICY_CLIENT, "enabled": True, "protocol": "openid-connect",
                "publicClient": False, "serviceAccountsEnabled": True, "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False, "implicitFlowEnabled": False, "fullScopeAllowed": True,
            }), (201,))
            service = client_id(POLICY_CLIENT)
        # Keycloak 26.8+ requires the built-in Admin API audience+scope
        # for custom clients accessing the Admin REST API. This is not an
        # admin role or permission grant. It is attached only to rag-policy.
        scopes = expect(h.get(ADMIN + "/client-scopes", headers=ah))
        admin_scope = [x["id"] for x in scopes if x.get("name") == "kc-admin-api"]
        if len(admin_scope) != 1:
            raise RuntimeError("Required kc-admin-api client scope not found")
        assigned = expect(h.get(ADMIN + f"/clients/{service}/default-client-scopes", headers=ah))
        if admin_scope[0] not in {x["id"] for x in assigned}:
            expect(h.put(ADMIN + f"/clients/{service}/default-client-scopes/{admin_scope[0]}", headers=ah))
        service_user = expect(h.get(ADMIN + f"/clients/{service}/service-account-user", headers=ah))["id"]
        management = client_id("realm-management")
        roles = [expect(h.get(ADMIN + f"/clients/{management}/roles/{r}", headers=ah))
                 for r in ("view-users", "view-clients")]
        expect(h.post(ADMIN + f"/users/{service_user}/role-mappings/clients/{management}",
                      headers=ah, json=roles))
        secret = expect(h.get(ADMIN + f"/clients/{service}/client-secret", headers=ah))["value"]

        # Fail fast if the exact runtime service credentials cannot perform
        # either read. No root/admin fallback in the application.
        policy_access = expect(h.post(KC + "/realms/enterprise-rag-secure/protocol/openid-connect/token",
            data={"grant_type": "client_credentials", "client_id": POLICY_CLIENT,
                  "client_secret": secret}))["access_token"]
        ph = {"Authorization": "Bearer " + policy_access}
        for label, path in (
            ("user status", f"/users/{service_user}"),
            ("effective roles", f"/users/{service_user}/role-mappings/clients/{resource}/composite"),
        ):
            response = h.get(ADMIN + path, headers=ph)
            if response.status_code != 200:
                raise RuntimeError(f"Policy client {label} preflight HTTP {response.status_code}")
        print("Policy client authorized for live user status and effective role reads.")

        def put(path, data):
            expect(h.post(VAULT + "/v1/rag/data/" + path, headers=vh, json={"data": data}))

        put("policy", {"client_secret": secret, "resource_id": resource})
        if args.policy_only:
            print("Policy client updated; existing Cohere key, Transit KEKs and Vault tokens unchanged.")
            return
        if "transit/" not in expect(h.get(VAULT + "/v1/sys/mounts", headers=vh))["data"]:
            expect(h.post(VAULT + "/v1/sys/mounts/transit", headers=vh, json={"type": "transit"}))
        for tenant in TENANTS:
            for kind in PURPOSES:
                name = key_name(tenant, kind)
                previous = h.get(VAULT + "/v1/transit/keys/" + name, headers=vh)
                if previous.status_code == 404:
                    expect(h.post(VAULT + "/v1/transit/keys/" + name, headers=vh,
                                  json={"type": "aes256-gcm96", "exportable": False,
                                        "allow_plaintext_backup": False}))
                else:
                    expect(previous)
        provider = "test-only-not-a-real-key" if args.test_provider else getpass.getpass("Cohere API key (hidden): ")
        if not provider:
            raise RuntimeError("Cohere API key required")
        put("provider", {"cohere_api_key": provider})
        read_provider = 'path "rag/data/provider" { capabilities = ["read"] }'
        runtime = read_provider + '\npath "rag/data/policy" { capabilities = ["read"] }'
        ingest = read_provider
        # App can open indexes/classified fields and write traces, not read raw
        # originals or rotate KEKs. Offline ingestion can create DEKs only.
        for tenant in TENANTS:
            for kind in PURPOSES:
                name = key_name(tenant, kind)
                def permission(action):
                    return '\npath "transit/' + action + '/' + name + '" { capabilities = ["update"] }'
                if kind in ("index", "pii"):
                    runtime += permission("decrypt")
                if kind == "trace":
                    runtime += permission("datakey/plaintext")
                else:
                    ingest += permission("datakey/plaintext")
        for name, acl, filename in (("rag-runtime", runtime, "app.token"),
                                    ("rag-ingest", ingest, "ingest.token")):
            expect(h.put(VAULT + "/v1/sys/policies/acl/" + name, headers=vh, json={"policy": acl}))
            token = expect(h.post(VAULT + "/v1/auth/token/create", headers=vh, json={
                "policies": [name], "ttl": "24h", "explicit_max_ttl": "24h", "no_default_policy": True
            }))["auth"]["client_token"]
            path = MATERIAL / filename
            if path.exists():
                r = h.post(VAULT + "/v1/auth/token/revoke", headers=vh, json={"token": path.read_text().strip()})
                if r.status_code not in (204, 400, 404):
                    raise RuntimeError("Previous token revocation failed")
                path.unlink()
            write(path, token.encode())
        print("Vault initialized/unsealed, non-exportable Transit KEKs provisioned and scoped runtime token issued (24h).")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Bootstrap failed: " + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)) from None
