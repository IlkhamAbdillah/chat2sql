"""Klien Chat2SQL MANDIRI: salin file ini ke proyek lain untuk memakai model lewat Ollama.

File ini sengaja tidak meng-import modul lain dari proyek chat2sql. Cukup salin
satu file ini dan pasang `requests`. Isinya adalah "kontrak" pemakaian model:

  1. Format prompt SAMA PERSIS dengan saat training (SYSTEM + "Schema:..." + "Question:...").
  2. Format skema ringkas: CREATE TABLE t (kolom TIPE, ...); CREATE TABLE ...
  3. SQL dari model SELALU dijalankan lewat guardrail hanya-baca.

Contoh:
    from client import Chat2SQL
    c = Chat2SQL("anime.db")                      # model default: chat2sql-v3
    sql, cols, rows = c.ask("Anime apa yang kuberi skor 10?")

Syarat: Ollama menyala (http://localhost:11434) dan model `chat2sql-v3` sudah dibuat
(lihat Fase 8 di proyek chat2sql). Kesamaan isi file ini dengan src/prompt.py,
src/inference.py, dan src/execution_evaluator.py dijaga oleh tests/test_client.py.
"""
from __future__ import annotations

import re
import sqlite3
import time

import requests

# ----------------------------------------------------------------- 1. prompt

SYSTEM = (
    "You are a SQL expert. Given the database schema, write one SQLite query "
    "that answers the question. Output only the SQL."
)


def build_messages(schema: str, question: str) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Schema:\n{schema}\n\nQuestion: {question}"},
    ]


# ----------------------------------------------------------------- 2. skema

def schema_from_db(conn: sqlite3.Connection) -> str:
    """Skema ringkas seperti data latih (tanpa PRIMARY KEY, tanpa baris baru)."""
    parts = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
    ).fetchall()
    for (table,) in tables:
        cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        parts.append(f"CREATE TABLE {table} ({', '.join(f'{c[1]} {c[2] or "VARCHAR"}' for c in cols)})")
    return "; ".join(parts)


# ----------------------------------------------------------------- 3. guardrail

_STRING_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")
_FORBIDDEN_RE = re.compile(
    r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|"
    r"REINDEX|TRUNCATE|GRANT|REVOKE)\b|\bREPLACE\s+INTO\b",
    re.I,
)
_ALLOWED_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


class QueryError(Exception):
    """Query ditolak guardrail, error SQL, atau melewati batas waktu."""


def is_safe(sql: str) -> tuple[bool, str]:
    """Lapis 1: periksa teks query (hanya satu SELECT/WITH, tanpa perintah tulis)."""
    s = sql.strip().rstrip(";").strip()
    if not s:
        return False, "query kosong"
    code = _STRING_LITERAL_RE.sub("''", s)
    if ";" in code:
        return False, "lebih dari satu perintah SQL (ada ';' di tengah)"
    if "--" in code or "/*" in code:
        return False, "komentar SQL tidak diizinkan"
    if not re.match(r"^\s*(SELECT|WITH)\b", code, re.I):
        return False, "hanya perintah SELECT yang diizinkan"
    m = _FORBIDDEN_RE.search(code)
    if m:
        return False, f"mengandung perintah terlarang: {m.group(0).upper()}"
    return True, "ok"


def open_readonly(db_path: str) -> sqlite3.Connection:
    """Lapis 2: file dibuka mode hanya-baca + authorizer yang menolak semua operasi tulis."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
    conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY)
    return conn


def run_query(conn: sqlite3.Connection, sql: str, timeout_s: float = 2.0,
              max_rows: int = 10_000) -> tuple[list[str], list[tuple]]:
    ok, reason = is_safe(sql)
    if not ok:
        raise QueryError(f"Ditolak guardrail: {reason}")
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = conn.execute(sql.strip().rstrip(";"))
        rows = cur.fetchmany(max_rows)
        return [d[0] for d in cur.description or []], rows
    except sqlite3.Error as e:
        msg = str(e)
        raise QueryError(f"melewati batas waktu {timeout_s} detik" if "interrupted" in msg else msg) from e
    finally:
        conn.set_progress_handler(None, 0)


# ----------------------------------------------------------------- 4. model

def extract_sql(text: str) -> str:
    """Ambil SQL murni dari output model (buang ```sql, penjelasan, ';')."""
    t = text.strip()
    m = re.search(r"```(?:sql|sqlite)?\s*\n?(.*?)```", t, re.S | re.I)
    if m:
        t = m.group(1).strip()
    m = (re.search(r"^\s*(SELECT|WITH)\b", t, re.I | re.M)
         or re.search(r"\b(SELECT|WITH)\b", t)
         or re.search(r"\b(SELECT|WITH)\b", t, re.I))
    if m:
        t = t[m.start():]
    out, in_str = [], False
    for i, ch in enumerate(t):
        if ch == "'":
            in_str = not in_str
        if not in_str and (ch == ";" or t.startswith("\n\n", i)):
            break
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


_SQL_START_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.I)


def looks_like_sql(sql: str) -> bool:
    """Apakah output model berupa query SELECT/WITH? (bukan kode C++/Python untuk permintaan di luar topik)"""
    return bool(_SQL_START_RE.match(sql or ""))


class NotSQLError(QueryError):
    """Model tidak menghasilkan SQL, biasanya karena pertanyaannya bukan tentang database."""


class Chat2SQL:
    """Tanya database SQLite dengan bahasa sehari-hari."""

    def __init__(self, db_path: str, model: str = "chat2sql-v3",
                 ollama_url: str = "http://localhost:11434", timeout: float = 120):
        self.db_path = str(db_path)
        self.model = model
        self.url = ollama_url.rstrip("/") + "/api/chat"
        self.timeout = timeout
        with sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True) as conn:
            self.schema = schema_from_db(conn)

    def generate(self, question: str) -> str:
        """Pertanyaan → SQL (belum dijalankan). Melempar NotSQLError kalau output bukan SQL."""
        resp = requests.post(self.url, timeout=self.timeout, json={
            "model": self.model,
            "messages": build_messages(self.schema, question),
            "stream": False,
            "options": {"temperature": 0, "num_predict": 256},
        })
        resp.raise_for_status()
        sql = extract_sql(resp.json()["message"]["content"])
        if not looks_like_sql(sql):
            raise NotSQLError("model tidak menghasilkan query SQL; pertanyaan mungkin bukan tentang isi database")
        return sql

    def run(self, sql: str, max_rows: int = 1000) -> tuple[list[str], list[tuple]]:
        """Jalankan SQL lewat guardrail. Melempar QueryError kalau ditolak/error."""
        conn = open_readonly(self.db_path)
        try:
            return run_query(conn, sql, max_rows=max_rows)
        finally:
            conn.close()

    def ask(self, question: str, max_rows: int = 1000) -> tuple[str, list[str], list[tuple]]:
        """Pertanyaan → (sql, nama_kolom, baris)."""
        sql = self.generate(question)
        cols, rows = self.run(sql, max_rows=max_rows)
        return sql, cols, rows


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print('Pakai: python client.py DATABASE.db "pertanyaan" [model]')
        sys.exit(1)
    c = Chat2SQL(sys.argv[1], *sys.argv[3:4])
    sql, cols, rows = c.ask(sys.argv[2])
    print(sql)
    print(cols)
    for r in rows[:20]:
        print(r)
