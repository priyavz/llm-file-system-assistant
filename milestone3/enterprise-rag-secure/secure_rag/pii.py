"""Local, conservative PII screening; not a guarantee of complete detection.

Never use real data in this educational prototype. Explicitly classified fields
bypass the search corpus altogether, rather than relying on heuristic detection.
"""
import re

PATTERNS = (
    ("EMAIL", r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"),
    ("PAN", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
    ("AADHAAR", r"(?<!\d)(?:\d{4}[ -]?){2}\d{4}(?!\d)"),
    ("SSN", r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    ("PHONE", r"(?<!\w)(?:\+\d{1,3}[ -]?)?(?:\(?\d{3}\)?[ .-]?)\d{3}[ .-]?\d{4}(?!\w)"),
    ("CARD", r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"),
    ("SECRET", r"(?i)\b(?:password|api[_ -]?key|secret|access[_ -]?token)\s*[:=]\s*[^\s,;]+"),
)
class PIIScreen:
    def __init__(self, analyzer):
        self.analyzer = analyzer

    @classmethod
    def local(cls):
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        nlp = NlpEngineProvider(nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
        }).create_engine()
        return cls(AnalyzerEngine(nlp_engine=nlp, supported_languages=["en"]))

    def redact(self, text):
        if not isinstance(text, str): raise ValueError("Invalid text")
        if not text: return text
        spans = [(m.start(), m.end(), "PII") for _, pattern in PATTERNS for m in re.finditer(pattern, text)]
        for finding in self.analyzer.analyze(text=text, language="en",
                          entities=["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD",
                                    "US_SSN", "US_BANK_NUMBER", "IBAN_CODE", "IP_ADDRESS", "LOCATION"],
                          score_threshold=0.4):
            spans.append((finding.start, finding.end, "PII"))
        placeholders = [(m.start(), m.end()) for m in re.finditer(r"\[REDACTED\]", text)]
        spans = [(a,b,c) for a,b,c in spans if not any(a < y and b > x for x,y in placeholders)]
        if not spans: return text
        merged = []
        for start, end, _ in sorted(spans):
            if merged and start <= merged[-1][1]: merged[-1][1] = max(merged[-1][1], end)
            else: merged.append([start, end])
        for start, end in reversed(merged):
            text = text[:start] + "[REDACTED]" + text[end:]
        return text
