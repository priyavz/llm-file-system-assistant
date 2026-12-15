# Enterprise RAG — Milestone 2

Synthetic company dataset; no real company information. Original Milestone 1 files retained unchanged. The trusted ingestion pipeline reuses `_safe_path`, `list_files`, and `read_file`; structured PDF/DOCX parsing is added separately. Do not expose the old unrestricted file assistant to RAG users.

## Setup (Python 3.11)

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env locally with your Cohere key
python rag_pipeline.py
python qa_engine.py 'What was Q3 revenue?' --role intern
python qa_engine.py 'What was Q3 revenue?' --role finance
python qa_engine.py 'What was Q3 revenue?' --role finance --rerank
python -m pytest evals/test_permissions.py
python -m evals.run_evals
jupyter notebook notebooks/rag_experiments.ipynb
```

Roles are simulated CLI inputs, not authentication. In deployment derive roles from trusted identity; isolate ingestion and storage from clients. Chroma metadata filters apply before semantic ranking; BM25 is built over only the filtered corpus. Missing or invalid ACL denies all roles. Reingest offline after any ACL change, before serving queries. No concurrent ingestion/query support. PDF headings use font-size heuristics; scanned PDFs require additional OCR. Large sections need a token-budget strategy before real deployment. Fixed-size baseline uses original plain-text extraction (including its DOCX table omission), a confound to account for in analysis. Model-based entailment checks are imperfect and do not prove correctness. Trace files contain sensitive prompts; keep them server-side, restrict access and retention. Ingestion sends all synthetic documents to Cohere for embeddings; real restricted data requires provider approval. API errors propagate rather than silently bypassing checks.

## Provider migration
Milestone 2 uses only Cohere: Embed v4, Command A and optional Rerank. Reingest after switching providers; the collection name includes the provider and embedding model. The original Milestone 1 assistant still uses its original OpenAI-compatible client and is not needed for Milestone 2. Model availability and quotas depend on your Cohere account.

## CI
Set COHERE_API_KEY in repository Actions secrets. Enable required status checks. Fork PRs cannot access secrets; live gates fail without them; use a trusted reviewed branch for live runs. Never use pull_request_target to execute untrusted code with secrets. Metrics thresholds are proposed because the brief's table was missing. Live evaluations cost API calls. No measured API metrics are bundled. See reports/STATUS.md and demo.md.

## Demo
Use the CLI examples above and inspect the trace JSON locally as an authorized operator. See demo.md. The demo video must be recorded after running the system.
