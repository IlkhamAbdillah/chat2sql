"""Unit test untuk extract_sql di src/inference.py."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from inference import extract_sql  # noqa: E402

GOOD = "SELECT COUNT(*) FROM head WHERE age > 56"


@pytest.mark.parametrize("raw", [
    GOOD,
    GOOD + ";",
    f"```sql\n{GOOD};\n```",
    f"```\n{GOOD}\n```\nThis query counts the heads older than 56.",
    f"Here is the SQL query to select the heads:\n\n{GOOD};",
    f"{GOOD};\n\nExplanation: we use COUNT.",
    f"SELECT COUNT(*)\nFROM head\nWHERE age > 56;",
])
def test_extract_sql(raw):
    assert extract_sql(raw) == GOOD


def test_semicolon_inside_string_is_kept():
    assert extract_sql("SELECT a FROM t WHERE b = 'x;y';") == "SELECT a FROM t WHERE b = 'x;y'"


def test_is_relevant_parses_answer_and_fails_open(monkeypatch):
    import requests
    import inference

    class Resp:
        def __init__(self, text): self.text = text
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": self.text}}

    monkeypatch.setattr(inference.requests, "post", lambda *a, **k: Resp("NO"))
    assert inference.is_relevant("CREATE TABLE t (a INTEGER)", "Siapa presiden?") is False
    monkeypatch.setattr(inference.requests, "post", lambda *a, **k: Resp("Yes."))
    assert inference.is_relevant("CREATE TABLE t (a INTEGER)", "Berapa a?") is True

    def down(*a, **k):
        raise requests.ConnectionError()
    monkeypatch.setattr(inference.requests, "post", down)
    assert inference.is_relevant("CREATE TABLE t (a INTEGER)", "Berapa a?") is True
