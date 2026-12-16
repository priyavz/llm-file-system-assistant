"""Fictional training data, not actual customer/employee data."""
PII_RECORDS = {
    "hanya-ai": {"EMP-001": {"email": "alex@example.invalid", "name": "Alex Example",
                             "pan": "ABCDE1234F"}},
    "demo-company": {"EMP-001": {"email": "sam@example.invalid", "name": "Sam Example",
                                  "pan": "ZZZZZ0000Z"}},
}
PII_FIELDS = ("email", "name", "pan")
