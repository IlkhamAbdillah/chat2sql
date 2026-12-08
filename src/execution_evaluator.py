"""Execution Evaluator — alat ukur untuk SQL buatan model.

Isi modul ini (sesuai Fase 3 di plan.md):

1. GUARDRAIL read-only   → is_safe(), make_readonly()
2. SANDBOX SQLite        → build_sandbox(): database in-memory + data dummy
3. METRIK                → exact_match(), evaluate_one(), evaluate()
                           (Syntax Validity, Exact Match, Execution Accuracy)
4. EKSEKUSI AMAN         → run_query(): dipakai juga oleh demo Gradio

Contoh pemakaian:
    from execution_evaluator import evaluate_one
    evaluate_one(context="CREATE TABLE head (age INTEGER)",
                 gold="SELECT COUNT(*) FROM head WHERE age > 56",
                 pred="SELECT COUNT(*) FROM head WHERE age > 56")
"""

from __future__ import annotations

import random
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from itertools import permutations

from data_utils import merge_schema

# ============================================================================
# 1. GUARDRAIL READ-ONLY
# ============================================================================
# Dua lapis pengaman:
#   Lapis 1 (is_safe)       : periksa TEKS query sebelum dijalankan.
#   Lapis 2 (make_readonly) : SQLite sendiri menolak operasi tulis apa pun,
#                             seandainya lapis 1 kebobolan.

_STRING_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")

_FORBIDDEN_RE = re.compile(
    r"\b(DROP|DELETE|UPDATE|INSERT|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|"
    r"REINDEX|TRUNCATE|GRANT|REVOKE)\b|\bREPLACE\s+INTO\b",
    re.I,
)


def is_safe(sql: str) -> tuple[bool, str]:
    """Periksa apakah query aman (hanya membaca data).

    Return (True, "ok") atau (False, alasan_penolakan).
    """
    s = sql.strip().rstrip(";").strip()
    if not s:
        return False, "query kosong"

    # Abaikan isi teks '...' supaya kata seperti 'drop' di dalam data tidak ikut terdeteksi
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


# Operasi yang boleh dilakukan saat menjalankan query pengguna/model
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


def _readonly_authorizer(action, *_):
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def make_readonly(conn: sqlite3.Connection) -> None:
    """Lapis 2: setelah ini, SQLite menolak semua operasi selain membaca."""
    conn.set_authorizer(_readonly_authorizer)


def open_readonly(db_path: str) -> sqlite3.Connection:
    """Buka file database dalam mode read-only (dipakai di demo & Fase 7)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
    make_readonly(conn)
    return conn


def schema_from_db(conn: sqlite3.Connection) -> str:
    """Tulis skema database dalam format ringkas yang SAMA dengan data latih:
        CREATE TABLE pelanggan (id_pelanggan INTEGER, nama VARCHAR, ...); CREATE TABLE ...
    (tanpa PRIMARY KEY/komentar, karena model hanya pernah melihat format ini).
    """
    parts = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
    ).fetchall()
    for (table,) in tables:
        cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        parts.append(f"CREATE TABLE {table} ({', '.join(f'{c[1]} {c[2] or "VARCHAR"}' for c in cols)})")
    return "; ".join(parts)


def value_hints(conn: sqlite3.Connection, max_distinct: int = 12, max_len: int = 40) -> str:
    """Contoh nilai untuk kolom TEKS yang pilihannya sedikit (mis. status, kota, kategori).

    Model tidak bisa melihat isi tabel, sehingga sering salah menebak ejaan nilai
    ('E-wallet' vs 'E-Wallet', 'Karakter Utama' vs 'Utama'). Baris-baris ini
    ditempel setelah skema supaya model tahu nilai yang benar-benar ada:
        -- transaksi.status: 'Selesai', 'Dikirim', 'Dibatalkan'
    Kolom dengan banyak nilai unik (nama, email, judul) dilewati.
    """
    lines = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
    ).fetchall()
    for (table,) in tables:
        for col in conn.execute(f'PRAGMA table_info("{table}")').fetchall():
            name, ctype = col[1], (col[2] or "").upper()
            if any(t in ctype for t in _NUMERIC_TYPES) or "DATE" in ctype or "TIME" in ctype:
                continue
            vals = conn.execute(
                f'SELECT DISTINCT "{name}" FROM "{table}" WHERE "{name}" IS NOT NULL LIMIT {max_distinct + 1}'
            ).fetchall()
            vals = [v[0] for v in vals if isinstance(v[0], str)]
            if not vals or len(vals) > max_distinct or any(len(v) > max_len for v in vals):
                continue
            shown = ", ".join("'" + v.replace("'", "''") + "'" for v in sorted(vals))
            lines.append(f"-- {table}.{name}: {shown}")
    return "\n".join(lines)


def read_schema(db_path: str, with_values: bool = False) -> str:
    """Baca skema (dan opsional contoh nilai) dari file database tanpa mengubahnya."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        schema = schema_from_db(conn)
        if with_values:
            hints = value_hints(conn)
            if hints:
                schema += "\n" + hints
        return schema
    finally:
        conn.close()


# ============================================================================
# 2. EKSEKUSI DENGAN BATAS WAKTU
# ============================================================================


class QueryError(Exception):
    """Query ditolak guardrail, error sintaks, atau melewati batas waktu."""


def run_query(
    conn: sqlite3.Connection,
    sql: str,
    timeout_s: float = 2.0,
    max_rows: int = 10_000,
) -> tuple[list[str], list[tuple]]:
    """Jalankan SQL dengan aman. Return (nama_kolom, baris).

    - Ditolak jika tidak lolos is_safe().
    - Dihentikan jika berjalan lebih dari `timeout_s` detik.
    - Maksimal `max_rows` baris yang diambil.
    """
    ok, reason = is_safe(sql)
    if not ok:
        raise QueryError(f"Ditolak guardrail: {reason}")

    deadline = time.monotonic() + timeout_s
    # SQLite memanggil fungsi ini berkala; return 1 = hentikan query
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = conn.execute(sql.strip().rstrip(";"))
        rows = cur.fetchmany(max_rows)
        cols = [d[0] for d in cur.description or []]
        return cols, rows
    except sqlite3.Error as e:
        msg = str(e)
        if "interrupted" in msg:
            msg = f"melewati batas waktu {timeout_s} detik"
        raise QueryError(msg) from e
    finally:
        conn.set_progress_handler(None, 0)


# ============================================================================
# 3. SANDBOX: DATABASE IN-MEMORY + DATA DUMMY
# ============================================================================
# Dataset hanya berisi CREATE TABLE tanpa data. Kalau tabel kosong, query
# benar dan query salah sama-sama menghasilkan "tidak ada baris", sehingga
# EX menjadi tidak bermakna. Maka kita isi tabel dengan data dummy yang
# PINTAR: nilai literal di query gold (mis. 'june 22', 56) ikut dimasukkan
# supaya kondisi WHERE punya baris yang cocok dan yang tidak cocok.

_LIT = r"'(?:[^']|'')*'|-?\d+(?:\.\d+)?"
_COND_RE = re.compile(
    rf"(?:\w+\.)?(\w+)\s*(=|==|!=|<>|<=|>=|<|>|\bNOT\s+LIKE\b|\bLIKE\b)\s*({_LIT})", re.I
)
_BETWEEN_RE = re.compile(rf"(?:\w+\.)?(\w+)\s+BETWEEN\s+({_LIT})\s+AND\s+({_LIT})", re.I)
_IN_LIST_RE = re.compile(r"(?:\w+\.)?(\w+)\s+(?:NOT\s+)?IN\s*\(\s*('[^()]*?)\)", re.I)
# a.x = b.y  (relasi JOIN)  dan  x IN (SELECT y ...)
_COL_EQ_RE = re.compile(r"(?:\w+\.)?(\w+)\s*=\s*(?:\w+\.)?([A-Za-z_]\w*)\b(?!\s*\()")
_IN_SUB_RE = re.compile(r"(?:\w+\.)?(\w+)\s+(?:NOT\s+)?IN\s*\(\s*SELECT\s+(?:DISTINCT\s+)?(?:\w+\.)?(\w+)", re.I)

_NUMERIC_TYPES = ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")
_RANDOM_WORDS = ["alpha", "bravo", "charlie", "delta", "echo"]
_SQL_WORDS = {"select", "from", "where", "and", "or", "not", "null", "join", "on", "as"}


def _parse_literal(tok: str):
    if tok.startswith("'"):
        return tok[1:-1].replace("''", "'")
    return float(tok) if "." in tok else int(tok)


def _neighbors(v):
    """Nilai di sekitar angka v, supaya > dan < punya baris yang cocok/tidak."""
    if isinstance(v, int):
        return [v - 1, v, v + 1]
    return [v - 0.5, v, v + 0.5]


def _extract_hints(sql: str) -> tuple[dict[str, list], list[str], list[tuple[str, str]]]:
    """Ambil petunjuk dari query gold.

    Return:
      hints     : {nama_kolom: [nilai yang relevan]}
      strings   : semua teks literal di query
      join_pairs: pasangan kolom yang dihubungkan (a.x = b.y)
    """
    hints: dict[str, list] = {}
    add = lambda col, vals: hints.setdefault(col.lower(), []).extend(vals)

    for col, op, lit in _COND_RE.findall(sql):
        v = _parse_literal(lit)
        if isinstance(v, str) and "LIKE" in op.upper():
            core = v.replace("%", "").replace("_", "")
            add(col, [core, f"xx {core} yy", f"{core} yy", f"xx {core}"])
        elif isinstance(v, str):
            add(col, [v])
        else:
            add(col, _neighbors(v))
    for col, lo, hi in _BETWEEN_RE.findall(sql):
        for lit in (lo, hi):
            v = _parse_literal(lit)
            add(col, _neighbors(v) if not isinstance(v, str) else [v])
    for col, inside in _IN_LIST_RE.findall(sql):
        add(col, [_parse_literal(t) for t in re.findall(_LIT, inside)])

    strings = [_parse_literal(t) for t in _STRING_LITERAL_RE.findall(sql)]

    join_pairs = []
    code = _STRING_LITERAL_RE.sub("''", sql)
    for a, b in _COL_EQ_RE.findall(code) + _IN_SUB_RE.findall(code):
        if a.lower() not in _SQL_WORDS and b.lower() not in _SQL_WORDS:
            join_pairs.append((a.lower(), b.lower()))
    return hints, strings, join_pairs


def build_sandbox(context: str, gold_sql: str = "", seed: int = 0, n_rows: int = 20) -> sqlite3.Connection:
    """Buat database SQLite in-memory dari skema `context`, lalu isi data dummy.

    `seed` berbeda → data acak berbeda (dipakai untuk menguji di beberapa DB).
    Setelah diisi, koneksi dijadikan read-only.
    """
    conn = sqlite3.connect(":memory:")
    conn.executescript(merge_schema(context) if context.count("CREATE TABLE") > 1 else context)

    hints, strings, join_pairs = _extract_hints(gold_sql)
    rng = random.Random(f"{seed}|{context}|{gold_sql}")
    string_pool = list(dict.fromkeys(strings + _RANDOM_WORDS[:3]))

    # Kolom yang saling di-JOIN memakai domain angka kecil yang sama (1..6)
    # supaya JOIN benar-benar menghasilkan pasangan baris.
    join_cols = {c for pair in join_pairs for c in pair}

    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for table in tables:
        cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()  # (cid, name, type, ...)

        def gen_value(col_name: str, col_type: str, hint_prob: float):
            name = col_name.lower()
            col_hints = hints.get(name, [])
            if col_hints and rng.random() < hint_prob:
                return rng.choice(col_hints)
            if name in join_cols:
                return rng.randint(1, 6)
            if rng.random() < 0.05:
                return None  # sesekali NULL, seperti data nyata
            is_numeric = col_type.upper().startswith(_NUMERIC_TYPES)
            if is_numeric or (col_hints and not isinstance(col_hints[0], str)):
                return rng.randint(0, 20)
            return rng.choice(string_pool)

        placeholders = ", ".join("?" * len(cols))
        # Setengah baris "condong cocok" (hampir semua kolom memakai nilai dari
        # query gold) supaya query dengan banyak kondisi AND tetap punya
        # beberapa baris hasil; setengah lagi kebanyakan acak.
        rows = [
            tuple(gen_value(c[1], c[2], 0.9 if i % 2 == 0 else 0.3) for c in cols)
            for i in range(n_rows)
        ]
        conn.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', rows)

    conn.commit()
    make_readonly(conn)
    return conn


# ============================================================================
# 4. METRIK
# ============================================================================


def normalize_sql(sql: str) -> str:
    """Normalisasi untuk Exact Match: huruf kecil, spasi rapi, kutip seragam."""
    s = sql.strip().rstrip(";").strip()
    s = re.sub(r'"([^"]*)"', r"'\1'", s)          # "teks" → 'teks'
    s = re.sub(r"\s*([(),=<>!])\s*", r"\1", s)     # spasi di sekitar tanda baca
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def exact_match(gold: str, pred: str) -> bool:
    return normalize_sql(gold) == normalize_sql(pred)


def _normalize_value(v):
    if isinstance(v, float):
        v = round(v, 4)
        return int(v) if v.is_integer() else v
    return v


def results_match(gold_rows: list[tuple], pred_rows: list[tuple], ordered: bool) -> bool:
    """Bandingkan hasil eksekusi.

    - ordered=False: urutan baris diabaikan (dibandingkan sebagai multiset).
    - ordered=True : urutan harus sama (query gold memakai ORDER BY).
    Urutan KOLOM boleh berbeda: `SELECT gender, COUNT(*)` dianggap sama
    dengan `SELECT COUNT(*), gender` (cara yang sama dipakai evaluator
    resmi Spider). Jumlah kolom tetap harus sama.
    """
    g = [tuple(_normalize_value(v) for v in r) for r in gold_rows]
    p = [tuple(_normalize_value(v) for v in r) for r in pred_rows]
    if len(g) != len(p):
        return False
    same = (lambda a, b: a == b) if ordered else (lambda a, b: Counter(a) == Counter(b))
    if same(g, p):
        return True
    n_cols = len(g[0]) if g else 0
    if not p or len(p[0]) != n_cols or n_cols > 6:
        return False
    for perm in permutations(range(n_cols)):
        if same(g, [tuple(r[i] for i in perm) for r in p]):
            return True
    return False


def _has_top_level_order_by(sql: str) -> bool:
    """True jika ORDER BY ada di query utama (bukan hanya di dalam subquery)."""
    code = _STRING_LITERAL_RE.sub("''", sql)
    depth = 0
    for i, ch in enumerate(code):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and code[i : i + 8].upper() == "ORDER BY":
            return True
    return False


@dataclass
class EvalResult:
    valid: bool          # Syntax Validity: query prediksi bisa dijalankan
    em: bool             # Exact Match
    ex: bool             # Execution Accuracy
    gold_nonempty: bool  # apakah gold menghasilkan baris (diagnostik kualitas data dummy)
    error: str | None = None


def evaluate_one(context: str, gold: str, pred: str, n_dbs: int = 3) -> EvalResult:
    """Nilai SATU prediksi terhadap gold.

    EX dianggap benar hanya jika hasil pred == hasil gold di SEMUA `n_dbs`
    database dummy (masing-masing dengan data acak berbeda). Ini mengurangi
    kemungkinan query salah "kebetulan" menghasilkan jawaban sama.
    """
    em = exact_match(gold, pred)
    ordered = _has_top_level_order_by(gold)
    valid, ex, nonempty, error = True, True, False, None

    for seed in range(n_dbs):
        conn = build_sandbox(context, gold, seed=seed)
        try:
            _, gold_rows = run_query(conn, gold)
            nonempty |= bool(gold_rows) and gold_rows != [(None,)] and gold_rows != [(0,)]
            try:
                _, pred_rows = run_query(conn, pred)
            except QueryError as e:
                valid, ex, error = False, False, str(e)
                break
            if not results_match(gold_rows, pred_rows, ordered):
                ex = False
        finally:
            conn.close()

    return EvalResult(valid=valid, em=em, ex=ex, gold_nonempty=nonempty, error=error)


@dataclass
class EvalReport:
    n: int
    syntax_validity: float
    exact_match: float
    execution_accuracy: float
    gold_nonempty: float
    per_category: dict = field(default_factory=dict)
    failures: list = field(default_factory=list)

    def __str__(self) -> str:
        lines = [
            f"Jumlah soal          : {self.n}",
            f"Syntax Validity      : {self.syntax_validity:6.1%}",
            f"Exact Match (EM)     : {self.exact_match:6.1%}",
            f"Execution Acc. (EX)  : {self.execution_accuracy:6.1%}",
            f"(gold tidak kosong   : {self.gold_nonempty:6.1%})",
        ]
        if self.per_category:
            lines.append("\nEX per kategori:")
            for cat, (n, ex) in sorted(self.per_category.items(), key=lambda x: -x[1][0]):
                lines.append(f"  {cat:10s} n={n:4d}  EX={ex:6.1%}")
        return "\n".join(lines)


def evaluate(records: list[dict], n_dbs: int = 3, progress: bool = True) -> EvalReport:
    """Nilai banyak prediksi sekaligus.

    Setiap record minimal punya: context, answer (gold), pred.
    Opsional: category, question.
    """
    iterator = records
    if progress:
        try:
            from tqdm.auto import tqdm
            iterator = tqdm(records, desc="evaluasi")
        except ImportError:
            pass

    results, by_cat, failures = [], {}, []
    for r in iterator:
        res = evaluate_one(r["context"], r["answer"], r["pred"], n_dbs=n_dbs)
        results.append(res)
        cat = r.get("category", "all")
        by_cat.setdefault(cat, []).append(res.ex)
        if not res.ex:
            failures.append({**r, "valid": res.valid, "em": res.em, "error": res.error})

    n = len(results) or 1
    return EvalReport(
        n=len(results),
        syntax_validity=sum(r.valid for r in results) / n,
        exact_match=sum(r.em for r in results) / n,
        execution_accuracy=sum(r.ex for r in results) / n,
        gold_nonempty=sum(r.gold_nonempty for r in results) / n,
        per_category={c: (len(v), sum(v) / len(v)) for c, v in by_cat.items()} if len(by_cat) > 1 else {},
        failures=failures,
    )


def evaluate_on_db(db_path: str, records: list[dict], category_key: str = "category") -> EvalReport:
    """Nilai prediksi pada database ASLI (bukan data dummy), misalnya ecommerce.db di Fase 7.

    Setiap record minimal punya: answer (gold), pred.
    """
    conn = open_readonly(str(db_path))
    results, by_cat, failures = [], {}, []
    for r in records:
        em = exact_match(r["answer"], r["pred"])
        _, gold_rows = run_query(conn, r["answer"])
        try:
            _, pred_rows = run_query(conn, r["pred"])
            valid, error = True, None
            ex = results_match(gold_rows, pred_rows, _has_top_level_order_by(r["answer"]))
        except QueryError as e:
            valid, ex, error = False, False, str(e)
        res = EvalResult(valid=valid, em=em, ex=ex, gold_nonempty=bool(gold_rows), error=error)
        results.append(res)
        by_cat.setdefault(r.get(category_key, "all"), []).append(ex)
        if not ex:
            failures.append({**r, "valid": valid, "em": em, "error": error})
    conn.close()
    n = len(results) or 1
    return EvalReport(
        n=len(results),
        syntax_validity=sum(r.valid for r in results) / n,
        exact_match=sum(r.em for r in results) / n,
        execution_accuracy=sum(r.ex for r in results) / n,
        gold_nonempty=sum(r.gold_nonempty for r in results) / n,
        per_category={c: (len(v), sum(v) / len(v)) for c, v in by_cat.items()} if len(by_cat) > 1 else {},
        failures=failures,
    )
