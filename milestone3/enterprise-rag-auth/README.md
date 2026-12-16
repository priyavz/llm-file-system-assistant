# Enterprise RAG V3.1 — authentication and user-to-role assignment

V3.1 is a **single-tenant development prototype** layered over the unchanged, verified V2.2 RAG engine in `milestone2/enterprise-rag-cohere-optimized`. Unlike the trusted local V2 CLI, the HTTP caller cannot choose its role. Keycloak is the identity provider AND trusted user-to-role directory, with its user/client-role mappings persisted in PostgreSQL. A separate application roles database would duplicate this source of truth.

Multi-tenant isolation, immediate role revocation, a public deployment and a production identity lifecycle are deliberately reserved for V3.2/hardening.

## Architecture

```mermaid
sequenceDiagram
    actor U as User
    participant K as Keycloak (identity + role assignments)
    participant DB as PostgreSQL (Keycloak storage)
    participant API as FastAPI
    participant RAG as V2.2 RAG engine
    U->>K: Login via authorization code + S256 PKCE
    K->>DB: Verify account and load assigned client role
    K-->>U: Signed short-lived access token
    U->>API: Bearer access token + question only
    API->>K: Fetch trusted public keys (JWKS, cached)
    API->>API: Verify signature, issuer, audience, time, token purpose, client
    API->>API: Resolve single RAG client role from verified claims
    alt Missing/invalid identity or role
        API-->>U: 401 / 403 (or 503 when identity service unavailable)
    else Valid identity
        API->>RAG: ask(question, trusted role, adaptive rerank)
        RAG->>RAG: Apply ACL inside keyword and vector retrieval
        RAG-->>API: Cited answer or neutral refusal + trace ID
        API->>API: Audit subject, role, trace ID (no question or token)
        API-->>U: JSON answer
    end
```

| Security boundary | Implemented in | Control |
|---|---|---|
| Authentication | Keycloak login | Credentials, session, signed short-lived token |
| User → role assignment | Keycloak admin console, stored in PostgreSQL | Administrator assigns explicit rag-api client role; no self-registration |
| Token verification | rag_service/auth.py | Trusted issuer/JWKS, RS256 only, audience, expiration, issuance time, optional not-before, subject, Keycloak Bearer token purpose and approved browser client |
| Role resolution | rag_service/auth.py | Exactly one of intern, employee, finance, executive in signed rag-api roles; deny unknown, missing or multiple roles |
| Request boundary | rag_service/app.py | Strict question-only body, authenticated dependency, reject body role overrides, no trace route |
| Resource ACL | Existing V2.2 rag_pipeline.py | Default deny; both vector and BM25 retrieval filter by approved role; final ACL checks |
| Audit link | FastAPI service log + existing private trace | Authenticated subject/role and trace ID, no raw tokens or evidence in service audit event |
| Security CI | Root .github/workflows/rag_auth_security.yml | Provider-free signed-token tests plus actual Keycloak PKCE login smoke |

The V2.2 CLI is still a trusted operator tool. Do not expose shell access, service files, the vector store or the V2 CLI to untrusted users. The new API is the only intended user-facing entry point.

## Quickstart on macOS (local only)

Prerequisites: Docker Desktop running, Python 3.11 recommended, your existing V2.2 synthetic corpus and Cohere API key. No OpenAI key required.

From the repository root:

```bash
cd milestone3/enterprise-rag-auth
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-auth.txt
python -m pip install -r ../../milestone2/enterprise-rag-cohere-optimized/requirements.txt

python scripts/init_secrets.py  # creates .env once, mode 0600; never overwrites
docker compose up -d
docker compose ps
```

The generated .env contains only local Keycloak admin and PostgreSQL credentials. It is ignored by Git. Keep the Cohere key in the **existing V2.2** project's local .env (see its README). Never paste any actual secret into a PR, screenshot, chat, or terminal output you share. The API loads the V2.2 .env explicitly, but legitimate process environment variables take precedence.

Keycloak can take a minute or two to initialize. Verify it is ready:

```bash
curl -fsS http://localhost:8080/realms/enterprise-rag/.well-known/openid-configuration >/dev/null && echo "Keycloak ready"
```

If not ready, wait and inspect `docker compose ps` and local Keycloak logs privately. Keycloak and PostgreSQL run in Docker; only Keycloak port 8080 is published, bound to localhost. The API runs on the host so it can reuse the existing index. This uses Keycloak **development mode**, not a public deployment.

### Assign roles (the exact missing V2.2 security step)

1. Open [Keycloak](http://localhost:8080/admin/), then sign in as the bootstrap administrator. Obtain the credentials from your generated local .env privately in your editor. Do not share the password.
2. Switch from the master realm to **enterprise-rag**. Under Clients, verify rag-api has the four client roles and rag-browser is the PKCE browser client.
3. In **Users**, create two synthetic users, for example `priya-finance` and `rahul-intern`. Set first name, last name, a fictional email (example.invalid), and email verified for this local synthetic demo; username must be unique. Set individually chosen passwords in **Credentials** and disable temporary passwords if you do not want a first-login password reset.
4. For each user, open **Role mapping → Assign role**, select client roles, find the rag-api client's roles and assign **exactly one**: finance for Priya; intern for Rahul. Do not assign realm-management/admin roles or other RAG roles. No RAG role means 403; multiple RAG roles also mean 403 intentionally.
5. Keycloak persists these mappings in PostgreSQL. The browser client retains the basic client scope so a real access token includes the required subject (sub) claim. The token issued after login contains Keycloak's signed resource_access.rag-api.roles, not a self-declared role from the HTTP request.

This is user-to-role assignment. The existing V2.2 access_manifest.json remains the separate role-to-document authorization policy.

### Index the documents (if not already indexed using the same model)

In the same activated environment:

```bash
(cd ../../milestone2/enterprise-rag-cohere-optimized && python rag_pipeline.py)
```

Reingest offline only; stop any serving API first. This calls Cohere and may require trial-key pacing. If your V2.2 structure index already exists and matches the embedding model/data, reuse it. The adapter returns an operational 503 for a missing/empty index rather than portraying an outage as an unsupported question.

### Start the authenticated API

```bash
python -m uvicorn rag_service.app:app --host 127.0.0.1 --port 8000
```

Open [http://localhost:8000/docs](http://localhost:8000/docs) (use localhost, not 127.0.0.1 in the browser because the registered redirect origin is exact).

1. Click **Authorize** in Swagger, select openid if prompted, and sign in as `priya-finance`. The preconfigured client rag-browser uses authorization code + S256 PKCE, not a password grant.
2. Execute GET /api/v1/me; expect a verified Keycloak subject and role finance.
3. Execute POST /api/v1/ask, with this body only:

```json
{"question": "What was Q3 revenue?"}
```

Expect the existing six-field RAG response with a cited fictional $24.8 million answer (live provider results can vary).
4. In a separate browser profile/private session without the finance SSO session, sign in as `rahul-intern` and repeat; /me should say intern and the question should produce a neutral refusal, no citations. Swagger's Logout clears the local Swagger authorization; it does not necessarily terminate the Keycloak SSO session, so use separate sessions.
5. Try passing `"user_role": "finance"` (or `"role": "finance"`) in the question body. The API rejects unexpected fields with 422. A custom X-Role header is ignored; only the verified role determines retrieval. A missing/expired token produces 401; a valid token without exactly one allowed client role produces 403.

Swagger is provided for local demonstration and requires its browser assets; do not deploy development Swagger/Keycloak settings as production defaults.

## Tests

Run these without any Cohere key:

```bash
python -m unittest discover -s tests -v
```

The 31 offline security tests use real RSA-signed tokens and an in-process HTTP JWKS server. They verify missing, malformed and expired credentials, wrong issuer/audience/client, forged signatures, algorithm confusion, unknown keys, wrong token purpose, stale/future claims, no/multiple/unrecognized roles, role injection, protected trace route, backend/identity outages and verified role propagation. The RAG backend is an injected spy; this is not a live LLM or retrieval benchmark.

With the local Docker Keycloak instance ready and the generated .env available:

```bash
python scripts/keycloak_smoke.py
```

This integration test creates two randomly named disposable synthetic accounts, assigns each a client role with Keycloak's local admin API, obtains actual access tokens using authorization code + PKCE login, checks /me and /ask through FastAPI, and checks injected roles are rejected. It deletes its disposable users. Only the local admin provisioning step uses Keycloak's built-in admin-cli password grant; rag-browser does not support password grants. No Cohere calls, passwords, raw tokens or evidence are printed. The HTTP smoke client emulates the browser Secure-cookie exception only for the exact HTTP localhost Keycloak origin; the application and identity-provider security settings are unchanged.

A dedicated GitHub Actions workflow runs the offline security suite and local Docker smoke test without access to Cohere or repository API secrets. Existing V2.2 evals remain unchanged and assess retrieval/answer quality separately. To demonstrate end-to-end ACL enforcement on live data, also run the interactive finance/intern question above.

## Role revocation and limits

- Roles are signed by Keycloak at token issuance, so callers cannot forge them. They are not looked up in PostgreSQL for every API request. Already-issued tokens may retain a previous role until their short expiry (at most 5 minutes plus 5 seconds of clock skew). Removing a role and immediately using an existing token is **not** guaranteed to revoke access immediately. Use token introspection plus current effective roles/session policy or a server-side live entitlement lookup for immediate revocation in a production design.
- API requires exactly one role because V2.2 accepts a single explicit role. It does not guess hierarchy or choose the most privileged role on ambiguous assignments. Multiple-role policy and tenant-scoped role mappings are V3.2 work.
- Dedicated local realm uses the standard client role mapper with full scope on rag-browser; the API only accepts rag-api client roles. For shared production realms, narrow role scope mappings to this resource, use least-privilege admin/delegation, enforce MFA and secure account lifecycle, and test revocation.
- V3.1 is one tenant only. The request cannot specify a tenant; the underlying shared index has no tenant isolation. Do not load separate customers into this index.
- PostgreSQL is not exposed to the host. Keycloak and FastAPI are bound to local interfaces; HTTPS and production Keycloak mode, trusted reverse proxy, secret manager, encrypted backups, distributed rate limits and audit retention are required before public deployment.
- Service log relates verified subject and role to the existing private trace ID; trace payloads still contain sensitive evidence and are never exposed via HTTP. Authorization failures have HTTP statuses but no durable security audit sink. Do not grant users filesystem or operator-log access.
- Backend failure returns a generic 503 (never a false knowledge refusal) and does not copy errors, secrets or provider response bodies into HTTP output.
- Keycloak startup import is applied to a new realm, not a replacement of existing persistent realm configuration. Existing users/role changes remain in the volume; use the admin console for updates.
- The current scoped test and the V2.2 synthetic evaluation cannot establish a universal security guarantee.

## Stop services

Stop Uvicorn with Ctrl-C. Then:

```bash
docker compose down
```

This preserves the PostgreSQL volume and role assignments. Do not use `down -v` unless you intentionally want to delete the local demo's identity database.

## Reference documentation

- [Keycloak container setup](https://www.keycloak.org/server/containers)
- [Keycloak Server Administration Guide](https://www.keycloak.org/docs/latest/server_admin/)
- [PyJWT verification and JWKS usage](https://pyjwt.readthedocs.io/en/latest/usage.html)
- [Existing V2.2 implementation](../../milestone2/enterprise-rag-cohere-optimized/README.md)
