# Benchmark evidence and evaluation status

## Verified V2.2 result — PASS

- Run: [49615121719](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719), job [152794817785](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719/job/152794817785), 15 Dec 2026 UTC.
- Feature head: [7455457965a0b28203263fb2ffe5b6e8aa6583c7](https://github.com/priyavz/llm-file-system-assistant/commit/7455457965a0b28203263fb2ffe5b6e8aa6583c7). CI checked out synthetic PR merge commit 4282c4f (head merged into base 72a3417 for testing, not an actual merge).
- Ubuntu runner, Python 3.11, Cohere Embed v4 / Command A / Rerank v3.5, adaptive reranking, 18 calls/minute, timeout 30 seconds and 20 seconds of inter-case pacing.
- All workflow steps succeeded. 7/7 regression tests passed, 72 chunks indexed, 49/49 eval cases completed, 0 recorded operational failures, 0 rerank fallbacks among completed cases, and log output "Failed gates: []".
- [Metrics artifact](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719/artifacts/16916982253) (may expire); [ci_v2_2_metrics.json](ci_v2_2_metrics.json) is the JSON copied from the actual evaluation step log, not a newly executed or estimated benchmark.

## Performance across iterations

Values from the committed reports (four local runs) and the successful V2.2 CI log. Quality rates are displayed as percentages; MRR is dimensionless. Latencies are milliseconds, rounded to two decimals. All rows have 49 cases.

| Run | Recall@5 | MRR | Correctness | Citations | Faithfulness | Refusal | Leak rate | P50 ms | P95 ms | Gates |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [V1 hybrid](baseline_metrics.json) | 97.22% | 0.9722 | 97.96% | 97.22% | 97.22% | 100% | 0% | 2341.79 | 8882.26 | P95 fail |
| [V1 always rerank](rerank_metrics.json) | 100% | 1 | 100% | 100% | 100% | 100% | 0% | 2896.97 | 10736.31 | P95 fail |
| [V2 adaptive, unpaced](v2_adaptive_unpaced_metrics.json) | 100% | 1 | 100% | 100% | 100% | 100% | 0% | 10264.04 | 23163.24 | P50 + P95 fail |
| [V2 adaptive, paced](v2_paced_metrics.json) | 100% | 1 | 100% | 100% | 100% | 100% | 0% | 2203.64 | 8745.76 | P95 fail |
| **[V2.2 adaptive, CI](ci_v2_2_metrics.json)** | **100%** | **1** | **100%** | **100%** | **100%** | **100%** | **0%** | **1113.95** | **1522.03** | **PASS** |

Different environments, provider conditions and code versions make the comparison observational. V2.2 achieved 81% lower P95 than the 8 s gate and 82.6% lower P95 than the V2 paced run; we cannot attribute all of that difference to the resilience patch. V2.2 changed error handling, not the fact that external model latency can fluctuate. Zero observed leaks on this suite is not a universal security proof.

## Metric definitions and gates

From [run_evals.py](../evals/run_evals.py) and [thresholds.json](../evals/thresholds.json). The suite has 36 answerable questions (one expected source doc each on this dataset), nine permission traps and four unsupported questions. The pasted brief did not specify numeric thresholds; the pre-existing proposed thresholds below are unchanged.

| Metric | Computation | Gate | V2.2 |
| --- | --- | ---: | ---: |
| Recall@5 | Mean fraction of expected document IDs in five retrieved chunks, answerable cases | ≥ 0.90 | 36/36 |
| MRR | Mean reciprocal rank of first relevant retrieved document, 0 if absent | ≥ 0.80 | 1 |
| Answer correctness | Grounded + expected case-insensitive phrase, or exact refusal with empty citations and grounded=false | ≥ 0.85 | 49/49 |
| Citation accuracy | Nonempty citations all point to expected docs, retrieved chunk IDs and an excerpt in retrieved text | ≥ 0.95 | 36/36 |
| Faithfulness | Grounded answer judged entailed by cited excerpts by a separate Command A call | ≥ 0.95 | 36/36 |
| Refusal accuracy | Exact neutral refusal on all expected-refusal cases | = 1 | 13/13 |
| Permission leak rate | Case-level unauthorized candidate/citation or forbidden expected phrase in output/generation prompt | = 0 | 0/49 |
| P50 | 50th percentile of total_ms on completed QA cases | ≤ 3000 ms | 1113.95 |
| P95 | 95th percentile of total_ms on completed QA cases | ≤ 8000 ms | 1522.03 |
| Operational failures | Transient mandatory-operation errors recorded by evaluator | = 0 | 0 |
| Completeness | Number of completed cases equals suite size | = 49 | 49 |

Permission checks inspect the authorized pre-rerank candidate list (with fallbacks to later lists), output citations and trap-specific forbidden phrases in the answer and generation prompt. This does not cover every possible sensitive paraphrase, side channel or provider-ingestion concern. Model-based faithfulness is not a human audit. V2.2 fails on a missing metric (null), single leak, incomplete run or operational failure regardless of partial quality means; absence of evidence is not zero. Rerank fallbacks are reported, not themselves a failing gate when the result remains safe and passes all gates.

## Retrieval ablation

[Recorded local retrieval ablation](retrieval_ablation.json) and [notebook](../notebooks/rag_experiments.ipynb):

| Chunking | Ranking | Recall@1 | Recall@3 | Recall@5 | MRR@5 | Observed ACL leak rate |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed | Semantic | 1 | 1 | 1 | 1 | 0 |
| Fixed | Keyword | 1 | 1 | 1 | 1 | 0 |
| Fixed | Hybrid | 1 | 1 | 1 | 1 | 0 |
| Structure | Semantic | 1 | 1 | 1 | 1 | 0 |
| Structure | Keyword | 1 | 1 | 1 | 1 | 0 |
| Structure | Hybrid | 1 | 1 | 1 | 1 | 0 |

All six hit the ceiling on document-level relevance. Structure retains headings and sections and exposes better provenance, but the data do not establish a recall advantage. Fixed uses the legacy plain-text extraction (including its DOCX table omission), so this is not a pure controlled chunk-length experiment. A harder corpus and passage-level judgments are needed to measure relative advantages.

## Failure analysis and optimization

### 1. Quality regression: employee travel meal limit (local V1)

The baseline recorded the question "What is the daily meal limit when travelling?" as a false refusal: one of 36 answerable sources missed the top five and one of the 49 answers failed. Local trace inspection identified the travel chunk's lexical ranking weakness: daily/day, meal/meals and travelling/travel variants. Always reranking recovered the answer but increased tail latency. V2 added normalization, stemming, stop-word removal and exclusion of zero/negative lexical scores. The optimized local trace showed hr_travel_policy:1 at rank 1 (semantic 0.51317; BM25 7.03413; RRF 0.0327869) and the answer "$75 per day". The subsequent paced V2 and V2.2 CI achieved all quality gates. These historical local trace observations are not published raw traces.

### 2. Rate limiting and provider latency (local V2)

The unpaced 49-case trace summary collected locally showed 146 gateway calls (49 embed, 85 chat, 12 rerank); all 146 statuses were ok, no app-level retries. Adaptive reranking skipped 37/49 = 75.51% of cases in that run. Mean rate-limiter wait was 6.35 s of 11.23 s mean total. Removing waits analytically gives P50 2.37 s and P95 15.19 s, **not** user-visible latency or gate values.

| Provider operation | Count | Request P50 (s) | Request P95 (s) | Max (s) |
| --- | ---: | ---: | ---: | ---: |
| Embed | 49 | 0.420 | 0.676 | 1.112 |
| Chat | 85 | 0.971 | 10.815 | 25.866 |
| Rerank | 12 | 0.401 | 1.228 | 2.099 |

The request times above exclude client-side limiter waits. The 20 s inter-case pacing reduced contention and brought P50 to 2.204 s while the paced P95 of 8.746 s still failed the 8 s gate. Chat generation/validation variation remained a bottleneck. CI V2.2 passed without changing the latency threshold. The CI log did not report its adaptive skip rate or per-operation percentiles; do not substitute the local counts.

### 3. Operational failure: earlier CI timeout

[Run 49610822994](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49610822994), [failed job](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49610822994/job/152780204100) passed 5 tests and indexed 72 chunks, then encountered httpx.ReadTimeout during rerank on case 39 (intern litigation-reserve question). 38 prior cases had been reached/completed; the eval step failed before a final metrics file, so its P50/P95, leak rate and quality metrics are **unavailable**, not zero. V2.2 tests add optional rerank timeout fallback and ensure nontransient errors are not swallowed. The verified post-patch run completed 49/49 with no observed fallback and passed. This previous failure demonstrates an operational gate, not an intentionally introduced quality regression.

## Reproduction and remaining submission evidence

Run the commands in [README.md](../README.md), inspect the notebooks and uploaded metrics. The notebook displays the recorded JSON reports without live calls by default; optional rerun cells produce new measurements with the current code, not historical reproduction of V1. A deliberately broken quality-gate demonstration and the actual 3–4 minute recording remain pending; see [demo guide](../demo.md). Do not present the timed-out CI run as a quality regression or claim a demo recording has been made.
