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
