"""Unit test untuk src/execution_evaluator.py.

Jalankan dari folder proyek:  pytest -q
"""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from execution_evaluator import (  # noqa: E402
    QueryError, build_sandbox, evaluate_one, exact_match, is_safe, results_match, run_query,
)

# ---------------------------------------------------------------- guardrail


@pytest.mark.parametrize("sql", [
    "SELECT * FROM t",
    "select name from t where x = 1;",            # titik koma di akhir boleh
    "WITH a AS (SELECT 1) SELECT * FROM a",
    "SELECT * FROM t WHERE note = 'drop table; delete'",  # kata terlarang di dalam teks
    "SELECT REPLACE(name, 'a', 'b') FROM t",      # fungsi REPLACE() boleh
    "SELECT last_update FROM t",                  # nama kolom mengandung 'update'
])
def test_is_safe_allows_reads(sql):
    assert is_safe(sql)[0], is_safe(sql)


@pytest.mark.parametrize("sql", [
    "DROP TABLE t",
    "DELETE FROM t",
    "UPDATE t SET x = 1",
    "INSERT INTO t VALUES (1)",
    "ALTER TABLE t ADD COLUMN y",
    "SELECT 1; DROP TABLE t",                     # perintah selundupan
    "SELECT * FROM t -- komentar",
    "PRAGMA table_info(t)",
    "ATTACH DATABASE 'x.db' AS x",
    "WITH a AS (SELECT 1) DELETE FROM t",
    "",
])
def test_is_safe_blocks_writes(sql):
    assert not is_safe(sql)[0]


def test_authorizer_blocks_writes_even_without_guardrail():
    conn = build_sandbox("CREATE TABLE t (x INTEGER)")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM t")


def test_timeout_stops_endless_query():
    conn = build_sandbox("CREATE TABLE t (x INTEGER)")
    endless = "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c) SELECT COUNT(*) FROM c"
    with pytest.raises(QueryError, match="batas waktu"):
        run_query(conn, endless, timeout_s=0.3)

# ---------------------------------------------------------------- sandbox


def test_sandbox_inserts_gold_literals():
    ctx = "CREATE TABLE t (city VARCHAR, age INTEGER)"
    gold = "SELECT COUNT(*) FROM t WHERE city = 'Jakarta' AND age > 30"
    conn = build_sandbox(ctx, gold)
    cities = {r[0] for r in conn.execute("SELECT city FROM t")}
    assert "Jakarta" in cities
    assert run_query(conn, gold)[1][0][0] > 0


def test_sandbox_join_produces_rows():
    ctx = "CREATE TABLE a (id VARCHAR, name VARCHAR); CREATE TABLE b (a_id VARCHAR, v INTEGER)"
    gold = "SELECT T1.name FROM a AS T1 JOIN b AS T2 ON T1.id = T2.a_id"
    assert run_query(build_sandbox(ctx, gold), gold)[1]


def test_sandbox_is_deterministic():
    ctx, gold = "CREATE TABLE t (x INTEGER)", "SELECT x FROM t"
    q = lambda seed: build_sandbox(ctx, gold, seed=seed).execute(gold).fetchall()
    assert q(0) == q(0)
    assert q(0) != q(1)

# ---------------------------------------------------------------- metrik


def test_exact_match_normalization():
    assert exact_match('SELECT a FROM t WHERE b = "x"', "select a  from t where b='x';")
    assert not exact_match("SELECT a FROM t", "SELECT b FROM t")


def test_results_match_order():
    assert results_match([(1,), (2,)], [(2,), (1,)], ordered=False)
    assert not results_match([(1,), (2,)], [(2,), (1,)], ordered=True)
    assert results_match([(3,)], [(3.0,)], ordered=False)         # 3 == 3.0
    assert not results_match([(1,), (1,)], [(1,)], ordered=False)  # jumlah baris beda


def test_results_match_column_order_ignored():
    gold = [(3, "F"), (5, "M")]          # SELECT COUNT(*), gender
    pred = [("M", 5), ("F", 3)]          # SELECT gender, COUNT(*)
    assert results_match(gold, pred, ordered=False)
    assert not results_match(gold, [("M", 3), ("F", 5)], ordered=False)
    assert not results_match([(1, 2)], [(1,)], ordered=False)     # jumlah kolom beda


CTX = "CREATE TABLE head (name VARCHAR, age INTEGER)"
GOLD = "SELECT COUNT(*) FROM head WHERE age > 56"


def test_evaluate_one_correct_but_written_differently():
    r = evaluate_one(CTX, GOLD, "select count(*) from head where 56 < age")
    assert r.valid and r.ex and not r.em


def test_evaluate_one_wrong_logic():
    r = evaluate_one(CTX, GOLD, "SELECT COUNT(*) FROM head WHERE age < 56")
    assert r.valid and not r.ex


def test_evaluate_one_syntax_error():
    r = evaluate_one(CTX, GOLD, "SELEC COUNT(*) FROM head")
    assert not r.valid and not r.ex and r.error


def test_evaluate_one_blocks_dangerous_prediction():
    r = evaluate_one(CTX, GOLD, "DROP TABLE head")
    assert not r.valid and "guardrail" in r.error


# ---------------------------------------------------------------- database asli


def test_schema_from_db_matches_training_format():
    from execution_evaluator import schema_from_db
    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE a (id INTEGER PRIMARY KEY, nama VARCHAR); CREATE TABLE b (x INTEGER)")
    assert schema_from_db(conn) == "CREATE TABLE a (id INTEGER, nama VARCHAR); CREATE TABLE b (x INTEGER)"


def test_evaluate_on_db(tmp_path):
    from execution_evaluator import evaluate_on_db
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.executescript("CREATE TABLE t (kota VARCHAR); INSERT INTO t VALUES ('Jakarta'), ('Medan'), ('Jakarta');")
    conn.commit()
    conn.close()
    gold = "SELECT COUNT(*) FROM t WHERE kota = 'Jakarta'"
    rep = evaluate_on_db(db, [
        {"answer": gold, "pred": gold},
        {"answer": gold, "pred": "SELECT COUNT(*) FROM t WHERE kota = 'jakarta'"},   # beda huruf → salah
        {"answer": gold, "pred": "DELETE FROM t"},                                   # ditolak
    ])
    assert rep.execution_accuracy == 1 / 3 and rep.syntax_validity == 2 / 3
