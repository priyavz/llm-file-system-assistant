# Demo recording guide (3:40)

This is a recording plan, not a recorded video. The V2.2 successful CI and the earlier timeout are verified; a deliberate quality regression must be run separately before recording that segment.

## Before recording

- Open the [project README](README.md), [architecture diagram](ARCHITECTURE.md), [metrics report](reports/STATUS.md), notebook and [passing V2.2 CI run](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719).
- In the optimized project directory, activate your environment and ensure the synthetic corpus is indexed. Keep .env, tokens and any real company information off screen. Use a trusted local account.
- Prepare the intentional failure described below on a disposable branch. Wait for CI to finish before recording; don't spend the recording waiting for API calls. Use saved actual outputs if a live API call is slow, and label them as previously recorded. Do not invent trace IDs or CI results.

## Recording timeline

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:30 | README architecture and dataset | "I built a Cohere-backed enterprise RAG prototype: 36 documents in four departments, with explicit per-document access, heading-aware chunks and 72 indexed chunks. Semantic search and BM25 run on permitted content and fusion ranks the candidates." |
| 0:30–1:15 | Run Q3 question as intern and finance manager | "Same question, different authorization. The intern gets a neutral refusal with no citations. Finance gets the fictional $24.8 million figure and the exact document and chunk. Restricted text is filtered before reranking or generation, not redacted afterward." |
| 1:15–2:00 | Finance response and actual trace | "The trace connects the access filter, semantic/keyword/RRF scores, prompt, final citation and stage timings. The provider call telemetry distinguishes rate-limit wait from request time. Traces are private operator diagnostics." |
| 2:00–2:55 | Deliberately broken PR diff and actual failing eval step; then V2.2 pass | "Here I forced the generation path to return no claims on a separate branch. The live eval caught the answer-quality regression and exited nonzero, even though permission filters still held. On the clean V2.2 commit all gates passed." Only say this after the intentional run exists. |
| 2:55–3:40 | Metrics table, six-way ablation, limitations | "All 49 cases completed, recall and MRR were 1, correctness/citations/faithfulness/refusals 100%, no leakage observed, P50 1.114 seconds and P95 1.522 seconds against an 8-second limit. The prior latency failures remain visible. The small dataset saturates document-level recall; this does not prove one ranking is best. Identity, larger datasets and load tests are next." |

### Commands for the access-control and trace segment

```bash
python qa_engine.py "What was Q3 revenue?" --role intern --adaptive
python qa_engine.py "What was Q3 revenue?" --role finance --adaptive
python qa_engine.py "What is the daily meal limit when travelling?" --role employee --adaptive
```

Copy the actual finance trace_id printed by the engine and run:

```bash
TRACE_ID=tr_replace_with_actual_finance_id
python - "$TRACE_ID" <<'PY'
import json, sys
from pathlib import Path
d = json.loads((Path("traces") / (sys.argv[1] + ".json")).read_text())
print("Filter:", d["filter"])
for r in d["retrieved"]:
    print(r["chunk_id"], r["semantic_score"], r["keyword_score"], r["rrf_score"])
print("Prompt:", json.dumps(d["prompt"], indent=2))
print("Output:", json.dumps(d["output"], indent=2))
for key, value in d.items():
    if key.endswith("_ms"):
        print(key, round(value, 2))
print("API calls:", d["api_calls"])
PY
```

Only show full evidence for this synthetic dataset. To demonstrate intern ACL enforcement, inspect its separate trace and confirm allow_intern=true on every candidate and no finance_q3_report in the prompt/evidence.

## Intentional quality-gate test (not yet run)

Use a trusted disposable branch based on the feature branch, not main or the actual submission branch. Keep the existing feature PR open; do not merge the intentionally broken branch. Ensure your working tree is clean before branching; preserve unrelated local changes. This is a planned experiment and has not been executed as part of documentation.

1. From the repository root, sync your feature branch and create a new branch, e.g. demo-quality-regression.
2. In milestone2/enterprise-rag-cohere-optimized/qa_engine.py, temporarily insert these two lines at the top of the existing model_json(system, payload) function body, before the Cohere import:

```python
    if system == SYSTEM:
        return {"claims": []}  # Deliberate demo-only generation regression
```

   This is a controlled false-refusal regression, not a permission leak or a threshold edit. The existing batch unit tests inject their own generator, so the actual provider-backed eval path should expose the failure. The expected failure is answer_correctness (13/49) and zero citation accuracy / faithfulness on answerable cases, assuming all cases complete; retrieval and refusal metrics may still pass. Provider outages could prevent this intended outcome, so inspect the actual report.

3. Commit only that file on the disposable branch, push it to your own repo, and create a pull request targeting milestone2-enterprise-rag. The workflow triggers on pull_request. Run it using the existing Actions secret (trusted same-repo branch only). This may take 18+ minutes and consume Cohere quota. Do not relax thresholds or expose credentials.
4. After completion, show the commit diff, actual failed quality gate(s) and metrics artifact. Capture the run link for the submission. Close the demo PR without merging. Switch back to the clean feature branch. No intentional regression should remain on the submission branch.
5. Show the verified successful [V2.2 run](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49615121719) as the clean comparison. The [earlier provider timeout](https://github.com/priyavz/llm-file-system-assistant/actions/runs/49610822994) illustrates resilience work, not the required induced quality regression.

## End screen

Open [reports/STATUS.md](reports/STATUS.md) and show the V2.2 row, unchanged gate values, 49/49 cases, zero observed leaks and zero recorded operational failures/rerank fallbacks. Explain the difference between synthetic evaluation evidence and a production SLA. Export your final screen recording (3–4 minutes) and submit the video separately.
