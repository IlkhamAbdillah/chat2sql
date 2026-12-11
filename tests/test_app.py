"""Tes logika demo Fase 9 (tanpa browser dan tanpa Ollama)."""
import sqlite3
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))

import app as copilot  # noqa: E402
from anime_db import create_anime_db  # noqa: E402
from execution_evaluator import read_schema, value_hints  # noqa: E402


@pytest.fixture
def anime_db(tmp_path):
    return str(create_anime_db(tmp_path / "anime.db"))


def test_read_schema_matches_training_format(anime_db):
    schema = read_schema(anime_db)
    assert schema.startswith("CREATE TABLE studio (id_studio INTEGER, nama_studio VARCHAR")
    assert "PRIMARY KEY" not in schema and "\n" not in schema


def test_value_hints_only_low_cardinality_text(anime_db):
    hints = value_hints(sqlite3.connect(anime_db))
    assert "-- karakter.peran: 'Pendukung', 'Utama'" in hints
    assert "tontonan.status" in hints
    assert "anime.judul" not in hints        # 21 judul > 12 → dilewati
    assert "skor" not in hints               # kolom angka dilewati
    assert read_schema(anime_db, with_values=True).endswith(hints)


def test_read_schema_does_not_modify_db(anime_db):
    before = Path(anime_db).read_bytes()
    read_schema(anime_db, with_values=True)
    assert Path(anime_db).read_bytes() == before


def test_execute_select(anime_db):
    df, status = copilot.execute("SELECT judul FROM anime WHERE tahun_rilis = 2022", anime_db)
    assert sorted(df["judul"]) == ["Bocchi the Rock!", "Chainsaw Man"]
    assert status.startswith("✅ 2 baris")


def test_execute_blocks_writes(anime_db):
    df, status = copilot.execute("DELETE FROM anime", anime_db)
    assert df is None and "ditolak" in status
    df, status = copilot.execute("SELECT 1; DROP TABLE anime", anime_db)
    assert df is None and "ditolak" in status
    assert sqlite3.connect(anime_db).execute("SELECT COUNT(*) FROM anime").fetchone()[0] == 21


def test_execute_error_and_empty(anime_db):
    df, status = copilot.execute("SELECT nama_pelanggan FROM anime", anime_db)
    assert df is None and "Query error" in status
    df, status = copilot.execute("SELECT judul FROM anime WHERE skor > 100", anime_db)
    assert len(df) == 0 and "tidak ada baris" in status


def test_execute_limits_rows(tmp_path):
    p = tmp_path / "big.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE t (x INTEGER)")
    c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(500)])
    c.commit()
    df, status = copilot.execute("SELECT x FROM t", str(p))
    assert len(df) == copilot.MAX_SHOW and "lebih dari" in status


def test_duplicate_column_names():
    df = copilot.to_dataframe(["COUNT(*)", "COUNT(*)"], [(1, 2)])
    assert list(df.columns) == ["COUNT(*)", "COUNT(*) (2)"]


def test_ask_uses_model_output(anime_db, monkeypatch):
    seen = {}

    def fake_generate(schema, question, model):
        seen.update(schema=schema, model=model)
        return "SELECT COUNT(*) FROM anime WHERE genre = 'Action'", "raw"

    monkeypatch.setattr(copilot, "generate_sql", fake_generate)
    sql, df, status = copilot.ask("Ada berapa anime Action?", anime_db, "chat2sql-v3", with_values=True)
    assert df.iloc[0, 0] == 7 and status.startswith("✅")
    assert seen["model"] == "chat2sql-v3" and "-- anime.genre:" in seen["schema"]


def test_ask_ollama_down(anime_db, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError()

    monkeypatch.setattr(copilot, "generate_sql", boom)
    sql, df, status = copilot.ask("apa saja?", anime_db, "chat2sql-v3")
    assert df is None and "Ollama" in status


def test_on_database_change_rejects_non_sqlite(tmp_path):
    bad = tmp_path / "bukan.db"
    bad.write_text("ini bukan database")
    path, schema, *_ = copilot.on_database_change(copilot.UPLOAD, str(bad))
    assert path is None and "Gagal" in schema


@pytest.mark.parametrize("output", ["#include <iostream> using namespace std",
                                    "def factorial(n): return 1", "Maaf, saya tidak tahu."])
def test_ask_rejects_non_sql_output(anime_db, monkeypatch, output):
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: (output, output))
    sql, df, status = copilot.ask("Buatkan kode C++ untuk bubble sort", anime_db, "chat2sql-v3")
    assert sql == "" and df is None and status == copilot.OFF_TOPIC


def test_ask_gate_blocks_irrelevant(anime_db, monkeypatch):
    called = []
    monkeypatch.setattr(copilot, "is_relevant", lambda schema, q: False)
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: called.append(1) or ("SELECT 1", ""))
    sql, df, status = copilot.ask("Siapa presiden Indonesia ke 7?", anime_db, "chat2sql-v3", gate=True)
    assert sql == "" and df is None and status == copilot.NOT_RELEVANT and not called
    # penyaring dimatikan → SQL tetap dibuat
    sql, df, status = copilot.ask("Siapa presiden Indonesia ke 7?", anime_db, "chat2sql-v3", gate=False)
    assert sql == "SELECT 1" and called


def test_flow_steps(anime_db, monkeypatch):
    monkeypatch.setattr(copilot, "rewrite_question",
                        lambda schema, text, model: "Show the title of each anime and the name of its studio.")
    q, st = copilot.step_rewrite("coba join tabel studio dan anime", anime_db, "qwen3.5:9b")
    assert q.startswith("Show the title") and st.startswith("✅")

    monkeypatch.setattr(copilot, "generate_sql", lambda schema, q, model: (
        "SELECT T1.judul, T2.nama_studio FROM anime AS T1 JOIN studio AS T2 ON T1.id_studio = T2.id_studio", ""))
    sql, st = copilot.step_sql(q, anime_db, "chat2sql-v3")
    assert sql.startswith("SELECT") and st.startswith("✅")
    df, st = copilot.execute(sql, anime_db)
    assert len(df) == 21 and list(df.columns) == ["judul", "nama_studio"]


def test_flow_rewrite_not_answerable_and_empty(anime_db, monkeypatch):
    monkeypatch.setattr(copilot, "rewrite_question", lambda *a, **k: copilot.NOT_ANSWERABLE)
    q, st = copilot.step_rewrite("Siapa presiden Indonesia ke 7?", anime_db, "qwen3.5:9b")
    assert q == "" and "tidak bisa dijawab" in st
    assert copilot.step_rewrite("  ", anime_db, "qwen3.5:9b")[0] == ""
    assert copilot.step_sql("", anime_db, "chat2sql-v3")[0] == ""


def test_flow_sql_rejects_code(anime_db, monkeypatch):
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: ("#include <iostream>", ""))
    sql, st = copilot.step_sql("write bubble sort", anime_db, "chat2sql-v3")
    assert sql == "" and st == copilot.OFF_TOPIC


def test_chat_multiturn_condense(anime_db, monkeypatch):
    sqls = iter(["SELECT judul, skor FROM anime",
                 "SELECT judul, skor FROM anime WHERE genre = 'Action'"])
    monkeypatch.setattr(copilot, "generate_sql", lambda *a, **k: (next(sqls), ""))
    reply, state, df = copilot.chat_step("Tampilkan judul dan skor semua anime.", {}, anime_db, "m", "condense")
    assert len(df) == 21 and state["sql"] == "SELECT judul, skor FROM anime"
    assert "Dipahami" not in reply and "```sql" in reply

    seen = {}

    def fake_followup(schema, msg, **kw):
        seen.update(kw)
        return next(sqls), "Show the title and score of all anime in the genre 'Action'."

    monkeypatch.setattr(copilot, "followup_sql", fake_followup)
    reply, state2, df = copilot.chat_step("Hanya yang Action.", state, anime_db, "m", "condense")
    assert seen["previous_sql"] == "SELECT judul, skor FROM anime" and seen["approach"] == "condense"
    assert "Dipahami sebagai" in reply and len(df) == 7
    assert state2["question"].startswith("Show the title") and "Action" in state2["sql"]


def test_chat_keeps_state_on_error_and_off_topic(anime_db, monkeypatch):
    state = {"question": "q", "sql": "SELECT judul FROM anime"}
    monkeypatch.setattr(copilot, "followup_sql", lambda *a, **k: ("SELECT x FROM tidak_ada", "q2"))
    reply, new, df = copilot.chat_step("ubah", state, anime_db, "m", "edit")
    assert df is None and new == state and "Query error" in reply
    monkeypatch.setattr(copilot, "followup_sql", lambda *a, **k: ("", copilot.NOT_ANSWERABLE))
    reply, new, df = copilot.chat_step("Siapa presiden?", state, anime_db, "m", "condense")
    assert df is None and new == state and "bukan pertanyaan" in reply


def test_md_table():
    import pandas as pd
    df = pd.DataFrame({"a": [1, 2, 3], "b": ["x|y", "z", "w"]})
    t = copilot.md_table(df, max_rows=2)
    assert t.splitlines()[0] == "| a | b |" and "x\\|y" in t and "1 baris lagi" in t
    assert copilot.md_table(pd.DataFrame()) == ""
