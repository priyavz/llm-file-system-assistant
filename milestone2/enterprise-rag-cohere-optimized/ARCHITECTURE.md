# Architecture and engineering decisions

## 1. Ingestion

The trusted offline process enumerates the checked-in department directories using Milestone 1's filesystem helpers. PDF layout is approximated from font sizes and detected tables; DOCX is traversed in paragraph/table XML order with heading styles; Markdown/TXT uses heading syntax where present. A heading stack groups the body until the next heading, preserving section text and heading path instead of blindly cutting every N words. Fixed mode chunks the legacy plain-text reader's output into 40-word windows for comparison.

Every record has a stable ID of the form doc_id:ordinal, text prefixed with the heading path, doc_id, title, department, heading_path, source, page (PDF page or 0 for non-PDF/fixed), sensitivity and four Boolean allow_* flags. Missing or invalid allowed_roles becomes an empty allow-list. Embeddings are generated in batches of up to 64 using Cohere search_document. Chroma stores vectors, original chunk text and metadata with cosine distance in a persistent collection keyed by chunking mode and embedding model. Reingestion builds embeddings before removing the prior records; replacement is not atomic. Run offline and rebuild before serving changed ACLs or content.

## 2. Authorization before relevance

Authorization is an intersection with each document's explicit allow-list, not a role hierarchy inferred from job titles. Unknown roles deny all immediately. For example, intern applies {"allow_intern": true}; finance applies {"allow_finance": true}. Both the Chroma get and semantic query include the same where filter. BM25 is computed only from the permitted get result, not from a global lexical index followed by output filtering. Candidate ACLs are checked explicitly before ranking and before return. Rerank receives only authorized candidates; generation receives only the final authorized top five. A refusal never reveals restricted document existence.

This is a server-side retrieval security invariant conditional on a trusted role, correct ACL metadata and protected index; user identity authentication is outside the CLI prototype. The provider sees all documents during trusted ingestion, so retrieval RBAC is distinct from provider data governance.

## 3. Hybrid ranking

- Semantic: query embedding uses search_query; retrieve up to 20 allowed chunks by cosine distance, store semantic_score = 1 − distance.
- Keyword: normalize case, remove common stop words, Snowball stem terms, map daily to day, compute BM25 over allowed chunks. Keep up to 20 positive-score lexical hits.
- Fusion: for each chunk, RRF = sum of 1 / (60 + rank) over the rankings in which it appears (ranks start at 1). This avoids comparing incompatible raw BM25 and cosine score scales. Break ties by chunk_id, retain up to 20 candidates.
- Adaptive: skip rerank only when semantic, keyword and fused first place all agree; otherwise call Cohere Rerank v3.5 on the candidate text. Always-rerank and no-rerank modes remain available. Return at most five chunks.
- If optional rerank exhausts the provider gateway's transient retries, preserve the authorized fused ordering and record the fallback. Nontransient errors propagate. A fallback is not an ACL bypass.

## 4. Query sequence

```mermaid
sequenceDiagram
    actor U as Caller (trusted role assumed)
    participant Q as qa_engine
    participant P as rag_pipeline
    participant DB as Chroma
    participant C as Cohere
    participant T as Private trace store
    U->>Q: ask(question, user_role)
    Q->>Q: Create trace ID + default neutral refusal
    Q->>P: search(question, role, k=5)
    alt Unknown role
        P-->>Q: Empty evidence; deny_all
    else Known role
        P->>DB: get(where=allow_role true)
        DB-->>P: Authorized text + metadata
        opt Authorized chunks exist
            P->>C: Embed question (search_query)
            C-->>P: Query vector
            P->>DB: query(vector, same where filter)
            DB-->>P: Authorized semantic ranks
            P->>P: BM25 allowed corpus + RRF
            opt Adaptive rerank triggers
                P->>C: Rerank authorized candidates
                alt Rerank succeeds
                    C-->>P: Reranked top chunks
                else Exhausted transient error
                    P->>P: Retain fused ranking; record fallback
                end
            end
            P->>P: Check final ACLs
        end
        P-->>Q: Authorized top 5 or empty evidence
    end
    opt Nonempty evidence
        Q->>C: Generate claims, refs and exact supporting quotes
        C-->>Q: JSON claims
        Q->>Q: Check refs, quotes and claim types
        opt Nonempty locally valid claims
            Q->>C: One batched entailment and relevance check
            C-->>Q: Boolean per claim
            Q->>Q: Accept all only if all supported
        end
    end
    Q->>T: Write trace with prompt, scores, output and timings
    Q-->>U: Cited answer or neutral refusal + trace_id
```

Mandatory provider failures can terminate the call instead of producing a successful JSON response. The diagram shows the normal response path and optional-rerank fallback, not a fabricated safe refusal during outages.

## 5. Grounded generation

Command A receives evidence entries with a numeric ref and text. The prompt asks the model to treat retrieved content as untrusted data, answer only from that evidence, return claims with an exact supporting quote and decline if any part is unsupported. Each returned ref must be an integer in range, the quote must be nonempty and an exact substring of the referenced chunk, and the claim must be a nonempty string. The second model request checks all claims together for relevance and entailment. Only an all-true Boolean list of the correct length can produce grounded=true. Otherwise the response remains the same neutral refusal and has no citations. An exact quote is necessary but not sufficient for entailment, hence the second check. Model judgments are still fallible.

The QA output has question, user_role, answer, citations (ref, doc_id, title, chunk_id, excerpt), grounded and trace_id. The citation references are assigned in answer order from the retrieved rows, not invented document names supplied by the model.

## 6. Tracing and latency

Each normally completed answer writes a uniquely named tr_UUID.json file in traces/. The operator can inspect:

| Field | Interpretation |
| --- | --- |
| question, user_role, filter | Request and applied access predicate |
| pre_rerank_candidates, candidates, retrieved | Before rerank, final candidate ordering, actual generation evidence; authorized metadata and raw scores |
| semantic_score, keyword_score, rrf_score, rerank_score | Relevance diagnostics; absent/null when a stage has no score |
| rerank_attempted, rerank_used, rerank_fallback, rerank_error | Optional rerank decision and transient fallback (error type if applicable) |
| prompt | Exact generation system text and user payload, or null when no retrieval evidence |
| output | Final response and citations |
| access_ms, embedding_ms, semantic_ms, keyword_ms, fusion_ms, rerank_ms, generation_ms, validation_ms | Stage times when executed |
| api_calls | Operation, attempt, status, client limiter wait_ms and request_ms for each gateway attempt inside ask |
| total_ms | Wall-clock ask path through validation, before final trace write |

The context-variable telemetry list isolates events per answer. Missing stages are not actual measured zero-duration operations. Measurements can include queueing, network/provider time and application retries; SDK-internal retry detail is not necessarily visible. Stage values need not account for all overhead. Eval pacing, the evaluator's separate faithfulness judge and trace serialization are outside total_ms.

For one local employee travel query (trace tr_a8f2e4515e8845159a860cc3acc0eddb), the authorized travel chunk was rank 1, semantic 0.51317, BM25 7.03413 and RRF 0.0327869. Total 9569.36 ms included generation 6880.36 ms and validation 629.56 ms; local retrieval stages were much smaller. This is a previously observed local trace, not a CI trace published in the repository.

## 7. Resilience and optimization

V1 used additional per-claim validation calls and optional always-rerank. V2 batches claim validation, reuses the Cohere client, improves lexical normalization and adaptively avoids reranking when first place agrees. The gateway limits calls to 18 per rolling minute by default within one process, supports a configurable timeout (8 s default in code, 30 s in CI), and makes at most two application-level attempts for timeout/network or HTTP 429/500/502/503/504 with short randomized retry delay.

V2.2 adds explicit transient rerank fallback while preserving ACLs, and keeps evaluating after transient mandatory-operation errors. The evaluator rolls back partial contributions from a failed case, records an operational failure, keeps checkpointing and fails the run if incomplete or operational failures exist. Checkpoint resume checks a signature of cases, selected modes, relevant source files and the ACL manifest; it does not retry already skipped failed cases or fingerprint model environment variables or every document byte. Resume only with the same data, index, credentials/model configuration and code. A recovered optional rerank is counted separately from a mandatory operational failure.

## Known limitations and production next steps

| Current limitation | Production step |
| --- | --- |
| CLI role supplied by caller; no tenant identity or service authorization | Authenticated identity, server-enforced policy, tenant-scoped storage and revocation tests |
| Offline, non-atomic reingestion; no concurrent query/ingest support | Versioned indexes and atomic promotion; prevent serving stale permissions |
| PDF heading heuristic; no OCR; some DOCX heading paths omit title; page may be approximate; large sections not token-bounded | Layout/OCR validation, robust table order and hierarchy, token budgets with structure preservation |
| Small synthetic documents and direct questions; document-level recall saturates | Larger adversarial and paraphrased queries, passage labels, multilayer ACLs and long/multisource cases |
| BM25 rebuilt per search over authorized docs | Permission-aware lexical index or secure partitioned search for scale |
| LLM judge can be mistaken; citation validation is not formal proof, and prompt injection defenses are not exhaustive | Human-reviewed entailment labels, structured-output hardening and red-team cases |
| Mandatory exception can escape without completing a trace or JSON response; the trace captures generation prompt, not the full validation exchange | Explicit error envelope, complete failure traces and validation-request tracing |
| Trace includes potentially sensitive prompts and evidence; local 0600 files / directory permissions only where created | Access-controlled audit store, encryption, redaction, retention and trace authorization |
| All source chunks sent to Cohere during ingestion; retrieval rerank/chat send authorized evidence | Approved vendor and data-processing policy, key/tenant isolation, encryption and retention controls |
| Process-local limiter, variable provider tail latency; no production load test | Distributed quotas, request budgets, queue metrics and representative cold/warm/concurrent tests |
| CI reports/checkpoints may include failed answers; public repo contains synthetic data only | Sanitize reports and keep real corpora, traces, checkpoints and secrets private |
| Dependencies are version ranges, not a locked environment | Reproducible lockfile, compatibility and security scanning |

See [benchmark report](reports/STATUS.md) for actual measurements and the limits of the evidence.
