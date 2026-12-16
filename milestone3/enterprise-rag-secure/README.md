# Enterprise RAG V3.2 — secure local reference implementation

V3.2 keeps the V2.2 Cohere/BM25/Chroma/citations/evaluation system and V3.1 Keycloak identity model, and adds transport security, tenant-aware live authorization, encrypted storage and PII separation. This is a **local educational prototype using fictional data**, not a production security certification.

## Architecture

```mermaid
flowchart TD
  U[Browser / Swagger] -->|HTTPS PKCE| K[Keycloak]
  K -->|Signed short-lived access token| U
  U -->|HTTPS bearer token + question| A[FastAPI]
  A -->|HTTPS current effective client roles| K
  K -->|TLS verify-full + SCRAM| P[(PostgreSQL)]
  A -->|HTTPS scoped token| V[Vault KV + Transit]
  A --> L[Local PII screen]
  L --> T[Authorized tenant-specific in-memory Chroma]
  T --> B[Role-filtered semantic + BM25 + RRF]
  B --> R[Adaptive rerank + answer + validation]
  R -->|TLS screened, authorized context| C[Cohere]
  R --> E[Encrypted trace]
  A -->|Separate live PII grant| F[Encrypted classified field]
  V -->|Per-tenant and purpose KEK / wrapped DEK| E
  V -->|Unwrap DEK| F
```

### Scope and controls

| Layer | Implementation |
|---|---|
| Authentication | Keycloak OpenID Connect, authorization code + S256 PKCE; verify RS256 signature, issuer, audience, authorized party, token type, expiry and UUID subject |
| Authorization | Read-only Keycloak service account obtains live enabled status and effective client roles. Server derives one role per requested tenant (ambiguous/no role denies). Recheck before response. No caller-supplied role. |
| Document ACL | Separate Chroma collection per tenant; boolean ACL metadata in vector query and BM25 corpus before reranking or model context. Missing/invalid corpus manifest is rejected/excluded. |
| PII | Explicitly classified sample fields never enter search, embedding, prompts or RAG traces. Local Presidio/spaCy + regex screening on text, questions and generated claims is defense-in-depth, not comprehensive DLP. |
| TLS | Local CA validates API, Keycloak and Vault HTTPS; Keycloak connects to PostgreSQL with hostname and CA verification; plaintext TCP connections rejected. Public Cohere HTTPS uses SDK system trust. |
| Encryption at rest | AES-256-GCM per-object random DEK and nonce; authenticated tenant, object ID, purpose, format; separate non-exportable Vault Transit KEKs per tenant/purpose. Snapshots, document archives, classified fields and traces are encrypted. |
| Secrets | Local generated bootstrap credentials; scoped short-lived Vault runtime and ingest tokens; provider and Keycloak service credentials in Vault KV v2; no key material committed. |
| Key rotation | Offline KEK rotation + DEK rewrap; same payload ciphertext and nonce, versioned wrapped key. Old key versions retained for recovery. |
| Trace access | Operator-only local CLI; no public trace route; no raw classified fields in traces. PII endpoint logs record/field/identity but not value. |

Two fictional tenants, `hanya-ai` and `demo-company`, use overlapping document IDs with different values to demonstrate isolation. All V2.2 documents are synthetic fixtures; do not point this ingest script at real customer documents.

## Local setup (Mac)

Use Python 3.11 (separate venv recommended); Docker Desktop running. Run commands from this directory.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r ../../milestone2/enterprise-rag-cohere-optimized/requirements.txt
python -m pip install -r requirements-secure.txt
python -m spacy download en_core_web_sm
python scripts/init_local.py
docker compose --env-file material/bootstrap.env up -d
python scripts/bootstrap.py
```

Bootstrap prompts for your existing Cohere key without echoing it. Keycloak 26.8 requires the built-in `kc-admin-api` audience scope on custom clients accessing the Admin REST API; bootstrap assigns it to the read-only policy client and verifies both live lookup operations. On an already provisioned installation, `python scripts/bootstrap.py --policy-only` repairs the policy-client configuration without replacing the Cohere key or runtime/ingestion tokens. It initializes/unseals local Vault, imports/provisions policy, creates non-exportable keys, and issues token files valid for up to 24 hours. No OpenAI key is used. After a restart use `python scripts/bootstrap.py --unseal-only`; after tokens expire rerun full bootstrap and restart the API. Never delete existing material or volumes to fix startup.

`material/ca.crt` is the local development CA. Verify the fingerprint from your own generated file (`openssl x509 -in material/ca.crt -noout -fingerprint -sha256`), then import *only that certificate* to a local browser/OS trust store if you choose to use browser Swagger. Do not install or share the private key. Remove this local CA from trust when done. Do not disable certificate checks.

```sh
curl --cacert material/ca.crt https://localhost:8443/realms/enterprise-rag-secure/.well-known/openid-configuration
python scripts/ingest.py
python scripts/serve.py
```

The secure realm is a fresh realm, distinct from V3.1. Admin console: https://localhost:8443/admin/ ; use the generated admin credentials from your private `material/bootstrap.env`. In realm **enterprise-rag-secure**, create local users with passwords; in **Role mapping → Assign role → Filter by clients** select client `rag-secure-api`:

| User | Client roles |
|---|---|
| priyavtk | hanya-ai--finance |
| rahul-intern | hanya-ai--intern |
| Optional finance test for tenant B | demo-company--finance |

No role can be chosen in the question body. For PII testing, grant `hanya-ai--pii-read` separately to finance (or executive); it is not implied by finance.

Open https://localhost:8444/docs ; Authorize with client ID `rag-secure-browser`, blank client secret, openid scope. Sign in as a normal user, not admin. GET /api/v1/me should show correct membership. Ask via POST /api/v1/tenants/hanya-ai/ask:

```json
{"question":"What was Q3 revenue?"}
```

Expected: finance gets cited $24.8 million; intern gets generic refusal; another tenant without membership yields 403. A body with `user_role` yields 422. Switch user via private browser session. Authorized demo-company finance should see $7.3 million. Removing a role or disabling a user should block subsequent requests even using an unexpired token. No claim of immediate logout-session revocation: live checks currently inspect account enabled status and effective roles, not session state.

For classified fictional PII use GET /api/v1/tenants/hanya-ai/pii/EMP-001/email. Finance alone gets 403; with the extra grant the endpoint decrypts and returns the field directly over TLS, not through Cohere. Remove the grant to retest. POST /ask redacts detected PII in the echoed question; it never intentionally returns classified raw PII.

## Encryption walkthrough

1. Vault generates a fresh 256-bit DEK and wrapped DEK using the selected tenant/purpose KEK.
2. Application encrypts the JSON payload using AES-GCM and a random 96-bit nonce; AAD binds the item to its intended tenant, purpose and ID.
3. The envelope holds only version, nonce, wrapped DEK and ciphertext (including GCM tag). No plaintext key is written to disk.
4. A permitted read requests DEK unwrap over verified TLS; AES-GCM verifies integrity and decrypts in memory. An incorrect tenant/object/context or modified data fails authentication.
5. KEK rotation changes the version used for new wraps. Vault rewrap transforms only the wrapped DEK; no plaintext payload or DEK is exposed to the rotation script.

Stop API and ingestion before rotating or reindexing. Back up encrypted objects and Vault state together; do not remove old versions until all backups/objects requiring them have expired and recovery has been tested.

```sh
python scripts/rotate_keys.py hanya-ai index --offline-confirmed
python scripts/show_trace.py hanya-ai tr_REPLACE_WITH_ACTUAL_TRACE_ID
```

Rotation is intentionally an offline operator procedure, not a simulated 200M-record live migration. The full DEK/ciphertext re-encryption workflow is a separate future experiment. The local root token is for operator bootstrap, trace inspection and rotation, not runtime service requests.

### Recover interrupted first PostgreSQL initialization (Mac)

If the database init log stops at `01-keycloak.sh: /bin/bash: bad interpreter: Permission denied`, the host bind mount could not be executed. The startup wrapper now copies it into the container with non-executable mode so PostgreSQL sources it. An interrupted init can leave PGDATA initialized before the Keycloak role/database are created. Keep the existing volumes and local certificates. Start only PostgreSQL, then explicitly run the idempotent init script:

```sh
docker compose --env-file material/bootstrap.env up -d --no-deps --force-recreate postgres
docker compose --env-file material/bootstrap.env exec -T --user postgres postgres bash -ec 'for i in {1..30}; do pg_isready -q -U postgres -d postgres && break; sleep 1; done; pg_isready -q -U postgres -d postgres; bash /run/security/init-keycloak.sh'
docker compose --env-file material/bootstrap.env up -d
docker compose --env-file material/bootstrap.env ps
```

The recovery script only creates missing Keycloak database objects. It neither drops data nor changes existing credentials. A verified TLS login now drives PostgreSQL health status.

## Tests and evaluation

```sh
python -m unittest discover -s tests -v
python scripts/security_smoke.py
```

CI `.github/workflows/rag_secure.yml` runs unit tests and real disposable TLS service integration without calling Cohere: PKCE login, live role changes, cross-tenant denial, real Chroma ACL query with deterministic embeddings, PII grant/revoke, real Vault encryption/rewrap and scoped key permissions, and PostgreSQL/API TLS checks. It fails on unexpected behavior.

The existing 49-case V2.2 quality/latency eval and reports remain historical baselines, not V3.2 measurements. Run `python scripts/run_secure_evals.py` after ingestion (stop API first). It uses the 49 existing questions, measures secure engine latency including encrypted trace write but excluding API identity/HTTP and intentional eval pacing, evaluates citations/faithfulness/permission leakage, and applies the original thresholds. Aggregate output is written to `reports/secure_metrics.json`; it makes live Cohere calls. The V3.2 secure path needs this live regression run before reporting new quality/latency numbers. The model/PII screen can change retrieval and answers. No metric is claimed for an unrun test.

## Production limitations / next decisions

- **Disk/volume encryption is separate.** The encrypted application envelopes do not encrypt Keycloak's PostgreSQL volume, Docker VM storage, swap, core dumps or backups. Use FileVault/encrypted host storage locally (check `fdesetup status`), and managed encrypted database/storage volumes and encrypted backups in deployment. This configuration does not turn on or verify FileVault.
- Keycloak stores login passwords as password hashes; never add recoverable passwords to RAG. Don't use real credentials or PII in the toy corpus. Actual reusable third-party tokens/PII require explicitly classified storage and a policy governing provider data transfer.
- The screen can miss identifiers, non-English names, scanned images and unusual formats; it can also over-redact. The exercise does not implement OCR, enterprise DLP, safe upload quarantine, consent/retention, or production PII coverage validation.
- Root/unseal material and short-lived tokens are local files protected by directory/file permissions; several container-mounted development secrets need container read access. Production needs managed unseal/HSM or cloud KMS, workload identity, secret delivery/rotation, separated administration and audited access.
- One process holds multiple tenant collections/credentials in memory; no process isolation, mTLS, HSM guarantee, tamper-evident audit trail or distributed revocation guarantee. Keycloak role changes have normal in-flight race limits. Cached index is reloaded only after restart. Local admin and Swagger are not a public deployment.
- Configure issuer/hostnames, trusted certs with renewal, secured database backups/recovery, DLP, network egress controls, quotas, rate limiting, concurrency, audit retention, and load/security testing before real deployment.
- Do not publish local CA private keys, tokens, bootstrap files, raw traces, encrypted snapshots or database volumes. No real organization architecture is represented here.
