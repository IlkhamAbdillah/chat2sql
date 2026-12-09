"""src/client.py adalah salinan mandiri untuk proyek lain.
Tes ini memastikan isinya tetap SAMA dengan sumber aslinya (prompt, guardrail, skema)."""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import client  # noqa: E402
import execution_evaluator as ev  # noqa: E402
import inference  # noqa: E402
import prompt  # noqa: E402
from anime_db import create_anime_db  # noqa: E402

SQLS = [
    "SELECT * FROM t", "select 1;", "WITH a AS (SELECT 1) SELECT * FROM a",
    "DROP TABLE t", "SELECT 1; DELETE FROM t", "SELECT 'drop table' FROM t",
    "SELECT 1 -- x", "/* x */ SELECT 1", "", "UPDATE t SET a=1", "REPLACE INTO t VALUES (1)",
    "SELECT * FROM t WHERE x = 'a;b'", "PRAGMA table_info(t)", "ATTACH 'x.db' AS y",
]
OUTPUTS = [
    "```sql\nSELECT a FROM t;\n```", "Here is the query:\nSELECT a FROM t\n\nThis selects a.",
    "SELECT a FROM t WHERE b = 'x;y'", "select count(*) from t",
]


def test_prompt_identical():
    assert client.SYSTEM == prompt.SYSTEM
    assert client.build_messages("S", "Q") == prompt.build_messages("S", "Q")


@pytest.mark.parametrize("sql", SQLS)
def test_guardrail_identical(sql):
    assert client.is_safe(sql) == ev.is_safe(sql)


@pytest.mark.parametrize("text", OUTPUTS)
def test_extract_sql_identical(text):
    assert client.extract_sql(text) == inference.extract_sql(text)


def test_schema_identical(tmp_path):
    db = create_anime_db(tmp_path / "a.db")
    assert client.schema_from_db(sqlite3.connect(db)) == ev.schema_from_db(sqlite3.connect(db))


def test_chat2sql_run_and_guardrail(tmp_path, monkeypatch):
    db = create_anime_db(tmp_path / "a.db")
    c = client.Chat2SQL(db)
    assert c.schema.startswith("CREATE TABLE studio")
    cols, rows = c.run("SELECT COUNT(*) FROM anime")
    assert rows == [(21,)]
    with pytest.raises(client.QueryError):
        c.run("DELETE FROM anime")
    # authorizer tetap menolak walau lapis 1 dilewati
    conn = client.open_readonly(str(db))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM anime")

    class Resp:
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": "```sql\nSELECT judul FROM anime WHERE skor > 9\n```"}}

    monkeypatch.setattr(client.requests, "post", lambda *a, **k: Resp())
    sql, cols, rows = c.ask("anime skor di atas 9?")
    assert sql == "SELECT judul FROM anime WHERE skor > 9"
    assert sorted(r[0] for r in rows) == ["Frieren: Beyond Journey's End", "Fullmetal Alchemist: Brotherhood"]


@pytest.mark.parametrize("sql", ["SELECT 1", "  with a as (select 1) select * from a", "#include <x>",
                                 "def f(): pass", "", "DELETE FROM t", "selection"])
def test_looks_like_sql_identical(sql):
    assert client.looks_like_sql(sql) == inference.looks_like_sql(sql)


def test_chat2sql_rejects_non_sql(tmp_path, monkeypatch):
    c = client.Chat2SQL(create_anime_db(tmp_path / "a.db"))

    class Resp:
        def raise_for_status(self): pass
        def json(self): return {"message": {"content": "```cpp\n#include <iostream>\nint main() {}\n```"}}

    monkeypatch.setattr(client.requests, "post", lambda *a, **k: Resp())
    with pytest.raises(client.NotSQLError):
        c.ask("buatkan kode C++")
