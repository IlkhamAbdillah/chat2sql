"""Fungsi bantu untuk membersihkan dataset sql-create-context.

Dipakai oleh notebooks/01_eksplorasi_data.ipynb, dan nanti juga oleh
execution_evaluator.py (fungsi merge_schema).
"""

import json
import re
import sqlite3
from pathlib import Path

# Menangkap: CREATE TABLE nama (kolom1 TIPE, kolom2 TIPE, ...)
_CREATE_RE = re.compile(r"CREATE TABLE\s+(\w+)\s*\((.*?)\)\s*(?:;|$)", re.S | re.I)

# String literal dengan tanda kutip ganda: "..."
_DQ_STRING_RE = re.compile(r'"([^"]*)"')


def load_raw(path: str | Path) -> list[dict]:
    """Muat file JSON mentah → list of {question, context, answer}."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge_schema(context: str) -> str:
    """Gabungkan CREATE TABLE ganda untuk tabel yang sama.

    Dataset ini punya keanehan: pada soal multi-tabel, tabel yang sama
    kadang ditulis dua kali dengan kolom berbeda, misalnya
        CREATE TABLE station (name, id); CREATE TABLE station (city, ...)
    SQLite menolaknya ("table already exists"). Di sini kolom-kolomnya
    disatukan menjadi satu CREATE TABLE per tabel.
    """
    tables: dict[str, tuple[str, dict[str, str]]] = {}
    for name, cols in _CREATE_RE.findall(context):
        _, col_map = tables.setdefault(name.lower(), (name, {}))
        for col in cols.split(","):
            col = col.strip()
            if col:
                col_map.setdefault(col.split()[0].lower(), col)
    return "; ".join(
        f"CREATE TABLE {name} ({', '.join(cols.values())})" for name, cols in tables.values()
    )


def to_single_quotes(sql: str) -> str:
    """Ubah string "teks" menjadi 'teks' (standar SQL).

    Di SQL, "..." sebenarnya berarti NAMA kolom/tabel; SQLite hanya
    "menebak" itu string kalau tidak ada kolom bernama sama. Contoh jebakan
    di dataset: WHERE nation = "total" padahal ada kolom `total`, sehingga
    SQLite membandingkan dengan kolom, bukan teks. Tanda kutip tunggal di
    dalam teks di-escape menjadi '' (misal o'neil → 'o''neil').
    """
    return _DQ_STRING_RE.sub(lambda m: "'" + m.group(1).replace("'", "''") + "'", sql)


def check_executable(schema: str, sql: str) -> str | None:
    """Coba jalankan SQL di database kosong.

    Return None jika berhasil, atau pesan error jika gagal.
    """
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(schema)
    except sqlite3.Error as e:
        return f"schema: {e}"
    try:
        conn.execute(sql).fetchall()
    except sqlite3.Error as e:
        return f"query: {e}"
    finally:
        conn.close()
    return None


def categorize(sql: str) -> str:
    """Kelompokkan query berdasarkan fitur tersulit yang dipakai."""
    s = sql.upper()
    if re.search(r"\b(INTERSECT|EXCEPT|UNION)\b", s):
        return "set_op"
    if re.search(r"\bJOIN\b", s):
        return "join"
    if re.search(r"\b(GROUP BY|HAVING)\b", s):
        return "group_by"
    if re.search(r"\(\s*SELECT\b", s):
        return "nested"
    if re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", s):
        return "aggregate"
    return "simple"


# Kategori yang dianggap "sulit" dan jumlahnya sedikit di dataset
HARD_CATEGORIES = {"set_op", "join", "group_by", "nested"}


def save_jsonl(records: list[dict], path: str | Path) -> None:
    """Simpan list of dict ke file JSONL (satu JSON per baris)."""
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_jsonl(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
