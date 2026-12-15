"""
File-system tools for the LLM File System Assistant.

Each function is a self-contained tool the LLM can call. Paths are resolved
relative to this project directory and cannot escape it (path-traversal safe).
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

# How many characters of surrounding text to include with each search hit.
SEARCH_CONTEXT_CHARS = 80


def _safe_path(filepath: str) -> Path:
    """Resolve a path inside PROJECT_ROOT. Raises ValueError if it would escape."""
    raw = Path(filepath).expanduser()
    candidate = (raw if raw.is_absolute() else PROJECT_ROOT / raw).resolve()
    try:
        candidate.relative_to(PROJECT_ROOT)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{filepath}' is outside the project directory."
        ) from exc
    return candidate


def _extract_text(path: Path) -> str:
    """Extract plain text from .txt, .pdf, or .docx files."""
    suffix = path.suffix.lower()

    if suffix in {".txt", ".md", ".csv", ".py", ".json"}:
        return path.read_text(encoding="utf-8", errors="replace")

    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
        return "\n".join(pages).strip()

    if suffix == ".docx":
        from docx import Document

        doc = Document(str(path))
        return "\n".join(paragraph.text for paragraph in doc.paragraphs).strip()

    raise ValueError(
        f"Unsupported file type '{suffix}'. Supported: .txt, .pdf, .docx"
    )


def read_file(filepath: str) -> dict:
    """
    Read a resume/document and return text plus metadata.

    Returns:
        dict with success, content, and file metadata, or an error payload.
    """
    try:
        path = _safe_path(filepath)
        if not path.exists():
            return {"success": False, "error": f"File not found: {filepath}"}
        if not path.is_file():
            return {"success": False, "error": f"Not a file: {filepath}"}

        content = _extract_text(path)
        stat = path.stat()
        return {
            "success": True,
            "filepath": str(path.relative_to(PROJECT_ROOT)),
            "filename": path.name,
            "extension": path.suffix.lower(),
            "size_bytes": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "char_count": len(content),
            "word_count": len(content.split()),
            "content": content,
        }
    except Exception as exc:
        return {"success": False, "filepath": filepath, "error": str(exc)}


def list_files(directory: str, extension: str | None = None) -> list:
    """
    List files in a directory, optionally filtered by extension (e.g. '.pdf').

    Returns:
        list of file metadata dicts, or a one-item list with an error.
    """
    try:
        path = _safe_path(directory)
        if not path.exists():
            return [{"success": False, "error": f"Directory not found: {directory}"}]
        if not path.is_dir():
            return [{"success": False, "error": f"Not a directory: {directory}"}]

        wanted = None
        if extension:
            wanted = extension if extension.startswith(".") else f".{extension}"
            wanted = wanted.lower()

        results = []
        for child in sorted(path.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_file():
                continue
            if wanted and child.suffix.lower() != wanted:
                continue
            stat = child.stat()
            results.append(
                {
                    "name": child.name,
                    "path": str(child.relative_to(PROJECT_ROOT)),
                    "extension": child.suffix.lower(),
                    "size_bytes": stat.st_size,
                    "modified": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).isoformat(),
                }
            )
        return results
    except Exception as exc:
        return [{"success": False, "directory": directory, "error": str(exc)}]


def write_file(filepath: str, content: str) -> dict:
    """
    Write text to a file. Parent directories are created if missing.

    Returns:
        dict with success/failure status and path metadata.
    """
    try:
        path = _safe_path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {
            "success": True,
            "filepath": str(path.relative_to(PROJECT_ROOT)),
            "bytes_written": path.stat().st_size,
            "message": f"Wrote {path.stat().st_size} bytes to {path.name}",
        }
    except Exception as exc:
        return {"success": False, "filepath": filepath, "error": str(exc)}


def search_in_file(filepath: str, keyword: str) -> dict:
    """
    Case-insensitive keyword search. Each match includes surrounding context.

    Returns:
        dict with match count and a list of snippet objects.
    """
    try:
        if not keyword or not keyword.strip():
            return {"success": False, "error": "keyword must be a non-empty string"}

        read_result = read_file(filepath)
        if not read_result.get("success"):
            return read_result

        content = read_result["content"]
        haystack = content.lower()
        needle = keyword.lower()
        matches = []
        start = 0
        while True:
            idx = haystack.find(needle, start)
            if idx == -1:
                break
            left = max(0, idx - SEARCH_CONTEXT_CHARS)
            right = min(len(content), idx + len(keyword) + SEARCH_CONTEXT_CHARS)
            snippet = content[left:right].replace("\n", " ").strip()
            if left > 0:
                snippet = "..." + snippet
            if right < len(content):
                snippet = snippet + "..."
            matches.append(
                {
                    "index": idx,
                    "keyword": keyword,
                    "context": snippet,
                }
            )
            start = idx + max(len(needle), 1)

        return {
            "success": True,
            "filepath": read_result["filepath"],
            "keyword": keyword,
            "match_count": len(matches),
            "matches": matches,
        }
    except Exception as exc:
        return {
            "success": False,
            "filepath": filepath,
            "keyword": keyword,
            "error": str(exc),
        }


# OpenAI/Anthropic-style tool schemas used by llm_file_assistant.py
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a resume or document (.txt, .pdf, .docx) and return "
                "extracted text plus metadata."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {
                        "type": "string",
                        "description": "Path to the file, relative to the project root.",
                    }
                },
                "required": ["filepath"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List files in a directory with name, size, and modified date. "
                "Optionally filter by extension such as .pdf or .txt."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {
                        "type": "string",
                        "description": "Directory path relative to the project root.",
                    },
                    "extension": {
                        "type": "string",
                        "description": "Optional file extension filter, e.g. '.pdf'.",
                    },
                },
                "required": ["directory"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Write text content to a file. Creates parent folders if needed. "
                "Use this to save summaries or reports."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {
                        "type": "string",
                        "description": "Destination path relative to the project root.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full text to write.",
                    },
                },
                "required": ["filepath", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_in_file",
            "description": (
                "Search a file for a keyword (case-insensitive) and return "
                "matches with surrounding context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filepath": {
                        "type": "string",
                        "description": "Path to the file to search.",
                    },
                    "keyword": {
                        "type": "string",
                        "description": "Keyword or phrase to find.",
                    },
                },
                "required": ["filepath", "keyword"],
            },
        },
    },
]


TOOLS = {
    "read_file": read_file,
    "list_files": list_files,
    "write_file": write_file,
    "search_in_file": search_in_file,
}


if __name__ == "__main__":
    print("=== list_files('resumes') ===")
    for item in list_files("resumes"):
        print(f"  {item.get('name')}  {item.get('size_bytes')} bytes")

    print("\n=== read_file('resumes/resume_john_doe.pdf') ===")
    result = read_file("resumes/resume_john_doe.pdf")
    print("success:", result.get("success"), "words:", result.get("word_count"))
    print((result.get("content") or result.get("error") or "")[:400], "...")

    print("\n=== search_in_file(..., 'Python') ===")
    print(search_in_file("resumes/resume_john_doe.pdf", "Python"))

    print("\n=== write_file('outputs/demo_note.txt', ...) ===")
    print(write_file("outputs/demo_note.txt", "Demo write from fs_tools.py\n"))
