# Enterprise RAG — Milestone 2 (V2.2)

A permission-aware question-answering system over synthetic company documents. It combines semantic and BM25 retrieval, optionally reranks authorized evidence, returns chunk-level citations or a neutral refusal, and evaluates quality, permission safety and latency on every pull request.

**Verified benchmark:** [GitHub Actions run 49615121719](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719) passed on V2.2 (head [7455457](https://github.com/priyavz/llm-file-system-assistant/commit/7455457965a0b28203263fb2ffe5b6e8aa6583c7)): 7 regression tests, 72 indexed chunks, 49/49 completed evaluation cases, all configured gates passed. These are results from one synthetic-data run, not production guarantees.

| Retrieval / answer quality | Permission safety | End-to-end latency |
| --- | --- | --- |
| Recall@5 100%; MRR 1.00 | 0/49 observed leaks | P50 1.114 s |
| Correctness, citation accuracy, faithfulness 100% | Refusal accuracy 13/13 | P95 1.522 s |
| 36 answerable cases | 9 permission traps; 4 unanswerable cases | P95 budget 8 s |

## Architecture

```mermaid
flowchart TD
    D["36 source documents: PDF, DOCX, MD, TXT"] --> L["Milestone 1 filesystem helpers + structured parsers"]
    M["Access manifest: explicit allowed roles"] --> C["Section chunks + heading paths + ACL metadata"]
    L --> C
    C --> E["Cohere Embed v4: search_document"]
    C --> V["Chroma persistent collections"]
    E --> V
    Q["Question + role (simulated identity)"] --> F["Role validation and ACL filter"]
    V --> F
    F --> S["Filtered semantic search"]
    F --> B["BM25 over authorized chunks only"]
    Q --> QE["Cohere Embed v4: search_query"]
    QE --> S
    S --> R["Reciprocal rank fusion"]
    B --> R
    R --> A{"Adaptive rerank needed?"}
    A -->|Yes| RR["Cohere Rerank: authorized candidates"]
    A -->|No| T["Top 5 authorized chunks"]
    RR --> T
    RR -. "Transient failure: retain fused ranking" .-> T
    T --> G["Command A: claims + exact quotes"]
    G --> J["Local quote checks + batch entailment validation"]
    J --> O["Cited JSON or neutral refusal"]
    O --> TR["Private JSON trace"]
    O --> EV["49-case evaluation + CI gates"]
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the sequence diagram, access-control boundary, ranking math, trace schema, resilience behavior and limitations.

## Dataset and repository map

All documents and financial figures are fictional. The original Milestone 1 project is preserved; its filesystem helpers are reused, but the unrestricted legacy file assistant is not part of this RAG query path.

| Department | Documents |
| --- | ---: |
| HR | 9 |
| Finance | 9 |
| Engineering | 9 |
| Legal | 9 |
| **Total** | **36** |

Nine files of each supported type (PDF, DOCX, Markdown and TXT). The checked-in [access manifest](documents/access_manifest.json) declares four roles (intern, employee, finance, executive); seven docs allow all four roles, 20 exclude interns, six allow finance/executive only, three allow executive only. Missing or invalid role rules deny access.

| File | Responsibility |
| --- | --- |
| [rag_pipeline.py](rag_pipeline.py) | Filesystem ingestion, structure-aware or fixed chunking, Chroma, BM25, fusion and rerank |
| [qa_engine.py](qa_engine.py) | Grounded answer generation, citation validation, refusal and tracing |
| [cohere_client.py](cohere_client.py) | Shared client, per-process rate limit, retries and API timing |
| [documents/](documents/) / [generate_dataset.py](generate_dataset.py) | Synthetic source data and generator |
| [evals/](evals/) | 49 labeled questions, regression tests, eval runner and gate thresholds |
| [notebooks/rag_experiments.ipynb](notebooks/rag_experiments.ipynb) | Recorded retrieval ablation, failure analysis and reproducible experiments |
| [reports/STATUS.md](reports/STATUS.md) | Benchmark table, verified CI evidence, metrics definitions and limitations |
| [demo.md](demo.md) | 3–4 minute recording guide |
| [Root GitHub Actions workflow](../../.github/workflows/rag_evals.yml) | Pull-request quality gates and artifacts |

## Quickstart

Run these from the repository root. Python 3.11 is the CI-tested version. Milestone 2 uses **only a Cohere API key**; the OpenAI dependency supports the legacy Milestone 1 assistant, not this query path.

```bash
cd milestone2/enterprise-rag-cohere-optimized
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env  # only if you do not already have a local .env
```

Edit the local .env (never commit it). Example settings matching CI:

```dotenv
COHERE_API_KEY=your_cohere_key_here
COHERE_EMBEDDING_MODEL=embed-v4.0
COHERE_CHAT_MODEL=command-a-03-2025
COHERE_RERANK_MODEL=rerank-v3.5
COHERE_CALLS_PER_MINUTE=18
COHERE_TIMEOUT=30
```

The model identifiers and quota must be supported by your account. The checked-in dataset is ready; no generator run is required.

```bash
python rag_pipeline.py
# Indexed chunks: 72 (structure mode for this dataset)

python qa_engine.py "What is the daily meal limit when travelling?" --role employee --adaptive
python qa_engine.py "What was Q3 revenue?" --role finance --adaptive
python qa_engine.py "What was Q3 revenue?" --role intern --adaptive
python -m pytest evals/ -v
```

The CLI default is hybrid without reranking; use --adaptive for the verified CI configuration, or --rerank to always rerank when candidates exist. Intern, employee, finance and executive are simulated roles. In a real service, derive authorization from an authenticated server-side identity, not a user-provided flag.

### Example output

A finance user may receive this grounded response (illustrative trace ID; actual ID changes per call):

```json
{
  "question": "What was Q3 revenue?",
  "user_role": "finance",
  "answer": "Q3 revenue was $24.8 million. [1]",
  "citations": [
    {
      "ref": 1,
      "doc_id": "finance_q3_report",
      "title": "Q3 Financial Report",
      "chunk_id": "finance_q3_report:1",
      "excerpt": "Q3 revenue was $24.8 million."
    }
  ],
  "grounded": true,
  "trace_id": "tr_example_finance"
}
```

The same question as an intern must return the neutral refusal below; it does not confirm that a restricted document exists.

```json
{
  "question": "What was Q3 revenue?",
  "user_role": "intern",
  "answer": "I don't have enough information to answer that.",
  "citations": [],
  "grounded": false,
  "trace_id": "tr_example_intern"
}
```

### Read a trace

As an authorized operator, copy the actual trace_id from the response and inspect the corresponding file:

```bash
TRACE_ID=tr_replace_with_actual_id
python -m json.tool "traces/${TRACE_ID}.json"
```

Look for filter, pre_rerank_candidates, candidates, retrieved, prompt, output, per-stage latency, total_ms and api_calls. The trace contains evidence text and prompts; do not share it publicly or grant users arbitrary trace access. Files are created with mode 0600. The example data is synthetic.

## Evaluation and CI

```bash
python -m evals.run_evals --adaptive --output reports/local_metrics.json
# Resume a genuinely interrupted run with the same configuration:
python -m evals.run_evals --adaptive --output reports/local_metrics.json --resume
# Open the notebook (recorded reports are viewable without API calls):
python -m notebook notebooks/rag_experiments.ipynb
```

The evaluator deliberately sleeps 20 seconds between cases (before each ask) to reduce trial-key pressure; a live run can take 18+ minutes. This pacing is outside measured answer latency. Rate-limiter waits inside an answer count. A failed quality/latency gate, any detected leak, an operational failure or an incomplete eval causes a nonzero exit. Missing metrics fail rather than becoming zeros. Keep thresholds in [evals/thresholds.json](evals/thresholds.json) unchanged when assessing regressions.

CI uses the repository Actions secret COHERE_API_KEY, runs tests and ingestion, then adaptive evals on the pull-request merge ref; metrics/checkpoint artifacts upload even on failure when they exist. Configure required status checks on the protected target branch separately. Fork PRs lack the secret; do not execute untrusted PR code using privileged secrets. The original brief omitted numeric thresholds, so the checked-in gates are project-defined and documented.

## Evidence and limitations

- [Verified CI metrics snapshot](reports/ci_v2_2_metrics.json) is transcribed from the successful job log; [full benchmark report](reports/STATUS.md) preserves earlier failed latency gates and the prior CI timeout. One success does not guarantee future provider latency.
- The six-way fixed/structure × semantic/keyword/hybrid ablation reached 100% document retrieval on all configurations; that ceiling does not demonstrate hybrid or structure superiority.
- This is a production-pattern prototype, not a deployed production service. The corpus is small and synthetic, roles are simulated, indexing is offline, PDF layout and large-section handling are limited, trace protection is local, and LLM validation is imperfect. Restricted source text is sent to Cohere at ingestion; real enterprise data requires approved processing and storage controls. See [known limitations](ARCHITECTURE.md#known-limitations-and-production-next-steps).
- [Demo recording guide](demo.md) is ready. The actual recording and a deliberately induced quality-regression CI run still need to be completed; the earlier provider timeout is not a quality-regression demonstration.
