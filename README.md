# LLM-Powered File System Assistant

Python tools that read, list, search, and write files, wired into an LLM via **function calling**. The model chooses tools; Python executes them.

## Project layout

```
.
├── fs_tools.py              # Part A: file tools
├── llm_file_assistant.py    # Part B: OpenAI tool calling
├── generate_sample_data.py  # builds dummy resumes
├── requirements.txt
├── resumes/                 # 8 sample resumes (.txt / .pdf / .docx)
└── outputs/                 # created at runtime (summaries)
```

## Setup

```bash
cd pythonc22
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python generate_sample_data.py
```

Copy `.env.example` to `.env` and set `OPENROUTER_API_KEY`. The assistant talks to OpenRouter (`openai/gpt-4o-mini` by default).

## Part A — run tools without an LLM

```bash
python fs_tools.py
```

| Tool | Purpose |
|------|---------|
| `read_file(filepath)` | Extract text from PDF / TXT / DOCX + metadata |
| `list_files(directory, extension=None)` | List files with size and modified date |
| `write_file(filepath, content)` | Write text; create folders if needed |
| `search_in_file(filepath, keyword)` | Case-insensitive search with context snippets |

Paths cannot escape the project folder (path-traversal guard).

## Part B — LLM assistant

```bash
python llm_file_assistant.py
```

One-shot (good for a demo recording):

```bash
python llm_file_assistant.py -q "Read all resumes in the resumes folder"
python llm_file_assistant.py -q "Find resumes mentioning Python experience"
python llm_file_assistant.py -q "Create a summary file for resume_john_doe.pdf"
```

The terminal prints each **tool call** and a short **tool result** so you can show function calling on video.

### Example queries from the brief

- Read all resumes in the resumes folder
- Find resumes mentioning Python experience
- Create a summary file for resume_john_doe.pdf

## Demo video (2–3 min)

1. Show `fs_tools.py` running (`list_files` / `read_file` / `search_in_file`).
2. Run the three queries above with `llm_file_assistant.py`.
3. Open the summary file the model wrote under `outputs/`.

## Design notes (interview)

- **Tools vs model:** the LLM only emits structured tool calls; I/O stays in Python.
- **Structured interfaces:** every tool returns JSON-serializable dicts/lists with `success` or metadata.
- **Document parsing:** `pypdf` for PDF, `python-docx` for DOCX, UTF-8 for text.
- **Safety:** resolve paths under the project root; catch errors and return them instead of crashing.
- **Loop:** chat completions with `tools=` until the model returns a normal message (max 12 rounds).

## Dependencies

See `requirements.txt`. Default model: `openai/gpt-4o-mini` on OpenRouter (override with `OPENAI_MODEL`). Never commit `.env`.
