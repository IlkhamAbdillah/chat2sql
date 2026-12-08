"""Augmentasi "skema pengecoh" (schema distractors) untuk data latih v2.

MASALAH yang diperbaiki:
  Di sql-create-context, skema HANYA berisi tabel & kolom yang dipakai jawabannya
  (100% soal multi-tabel memakai semua tabelnya; 99,6% kolom di skema dipakai).
  Model belajar jalan pintas "pakai semua yang ada di skema", lalu gagal di
  database sungguhan yang punya banyak tabel/kolom tidak relevan.

SOLUSI:
  Tambahkan kolom & tabel acak yang TIDAK relevan ke skema setiap contoh,
  sehingga model terpaksa belajar MEMILIH tabel/kolom yang benar.
  Jawaban (SQL gold) tidak berubah.

v3 — TABEL PENGECOH YANG "TERHUBUNG":
  Model v2 masih menambahkan JOIN yang tidak perlu di database e-commerce
  ("Ada berapa pelanggan di Jakarta?" → JOIN transaksi). Penyebabnya: di v2,
  tabel pengecoh hampir tidak pernah berbagi kolom kunci dengan tabel yang dipakai
  (19 dari ±6.700 contoh), sedangkan setiap contoh JOIN asli selalu berbagi kunci.
  Model belajar "ada kunci yang sama → pasti JOIN".
  v3 menambahkan tabel pengecoh yang punya kolom kunci SAMA (mis. `customer_id`)
  dengan salah satu tabel yang dipakai, tetapi jawabannya tetap tidak memakai tabel itu.

Hasil:
  --version v2 : dataset/train_v2.jsonl, val_v2.jsonl, test_noisy.jsonl
  --version v3 : dataset/train_v3.jsonl, val_v3.jsonl  (v2 + tabel pengecoh terhubung)
  (dataset/test.jsonl TIDAK diubah, supaya tetap bisa dibandingkan dengan hasil lama)

    python scripts/augment_schema.py --version v3
"""
import argparse
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from data_utils import check_executable, load_jsonl, save_jsonl  # noqa: E402

_CREATE_RE = re.compile(r"CREATE TABLE\s+(\w+)\s*\((.*?)\)\s*(?:;|$)", re.S | re.I)

P_KEEP = 0.15            # 15% contoh dibiarkan apa adanya
P_EXTRA_COLS = 0.85      # peluang sebuah tabel diberi kolom pengecoh
EXTRA_COLS = (1, 5)      # jumlah kolom pengecoh per tabel
P_EXTRA_TABLES = 0.6     # peluang contoh diberi tabel pengecoh
EXTRA_TABLES = (1, 3)    # jumlah tabel pengecoh
P_LINKED = 0.5           # (v3) peluang contoh diberi tabel pengecoh yang berbagi kolom kunci

_IDENT_RE = re.compile(r"^[A-Za-z_]\w*$")


def parse(context: str) -> list[tuple[str, list[str]]]:
    return [(name, [c.strip() for c in cols.split(",") if c.strip()]) for name, cols in _CREATE_RE.findall(context)]


def render(tables: list[tuple[str, list[str]]]) -> str:
    return "; ".join(f"CREATE TABLE {n} ({', '.join(cols)})" for n, cols in tables)


def build_pools(rows):
    col_pool, table_pool = [], []
    for r in rows:
        for name, cols in parse(r["context"]):
            col_pool += cols
            table_pool.append((name, cols))
    return col_pool, table_pool


def _key_column(name: str, cols: list[str]) -> tuple[str, bool]:
    """Kolom kunci tabel: kolom `xxx_id` yang sudah ada, atau `<tabel>_id` baru."""
    for c in cols:
        cname = c.split()[0]
        if cname.lower().endswith("_id") and _IDENT_RE.match(cname):
            return cname, False
    return f"{name.lower()}_id", True


def add_linked_table(tables, answer: str, table_pool, rng: random.Random):
    """(v3) Tambah tabel pengecoh yang berbagi kolom kunci dengan tabel yang DIPAKAI."""
    answer_tokens = {t.lower() for t in re.findall(r"\w+", answer)}
    used = [i for i, (n, _) in enumerate(tables) if n.lower() in answer_tokens]
    if not used:
        return tables
    i = rng.choice(used)
    name, cols = tables[i]
    key, is_new = _key_column(name, cols)
    if is_new and key.lower() in answer_tokens:
        return tables
    tables = [(n, list(c)) for n, c in tables]
    if is_new:
        tables[i][1].insert(0, f"{key} INTEGER")      # kunci baru jadi kolom pertama
    existing = {n.lower() for n, _ in tables}
    for _ in range(5):
        tname, tcols = rng.choice(table_pool)
        if tname.lower() in existing or tname.lower() in answer_tokens:
            continue
        tcols = [c for c in tcols if c.split()[0].lower() != key.lower()]
        tcols.insert(rng.randint(0, len(tcols)), f"{key} INTEGER")
        tables.append((tname, tcols))
        break
    return tables


def augment(r: dict, col_pool, table_pool, rng: random.Random, linked: bool = False) -> dict:
    if rng.random() < P_KEEP:
        return r
    tables = parse(r["context"])
    answer_tokens = {t.lower() for t in re.findall(r"\w+", r["answer"])}
    used_tables = {n.lower() for n, _ in tables}

    # 1) kolom pengecoh di tabel yang sudah ada (disisipkan di posisi acak)
    new_tables = []
    for name, cols in tables:
        cols = list(cols)
        names = {c.split()[0].lower() for c in cols}
        if rng.random() < P_EXTRA_COLS:
            for _ in range(rng.randint(*EXTRA_COLS)):
                cand = rng.choice(col_pool)
                cname = cand.split()[0].lower()
                if cname in names or cname in answer_tokens:
                    continue
                cols.insert(rng.randint(0, len(cols)), cand)
                names.add(cname)
        new_tables.append((name, cols))

    # 2) tabel pengecoh utuh dari contoh lain
    if rng.random() < P_EXTRA_TABLES:
        for _ in range(rng.randint(*EXTRA_TABLES)):
            tname, tcols = rng.choice(table_pool)
            if tname.lower() in used_tables or tname.lower() in answer_tokens:
                continue
            new_tables.append((tname, list(tcols)))
            used_tables.add(tname.lower())

    # 3) (v3) tabel pengecoh yang berbagi kolom kunci dengan tabel yang dipakai
    if linked and rng.random() < P_LINKED:
        new_tables = add_linked_table(new_tables, r["answer"], table_pool, rng)

    rng.shuffle(new_tables)
    context = render(new_tables)
    # Pastikan jawaban gold tetap valid di skema baru; kalau tidak, pakai yang asli
    if check_executable(context, r["answer"]) is not None:
        return r
    return {**r, "context": context}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["v2", "v3"], default="v3")
    version = ap.parse_args().version
    linked = version == "v3"

    train = load_jsonl(ROOT / "dataset" / "train.jsonl")
    val = load_jsonl(ROOT / "dataset" / "val.jsonl")
    test = load_jsonl(ROOT / "dataset" / "test.jsonl")
    col_pool, table_pool = build_pools(train)   # pengecoh hanya diambil dari data latih

    jobs = [(f"train_{version}", train, 1), (f"val_{version}", val, 2)]
    if version == "v2":
        jobs.append(("test_noisy", test, 3))
    for name, rows, seed in jobs:
        rng = random.Random(seed)
        out = [augment(r, col_pool, table_pool, rng, linked) for r in rows]
        changed = sum(a["context"] != b["context"] for a, b in zip(out, rows))
        n_tab = sum(o["context"].count("CREATE TABLE") for o in out) / len(out)
        save_jsonl(out, ROOT / "dataset" / f"{name}.jsonl")
        print(f"{name:10s}: {len(out)} baris, {changed / len(out):.0%} diberi pengecoh, rata-rata {n_tab:.1f} tabel per skema")

    aug = load_jsonl(ROOT / "dataset" / f"train_{version}.jsonl")
    want_join = version == "v2"   # v3: tampilkan contoh satu tabel + tabel terhubung
    i = next(i for i, (a, b) in enumerate(zip(train, aug))
             if a["context"] != b["context"] and ("JOIN" in a["answer"]) == want_join
             and (want_join or "_id INTEGER" in b["context"]))
    ex_before, ex_after = train[i], aug[i]
    print("\nCONTOH")
    print("  sebelum :", ex_before["context"])
    print("  sesudah :", ex_after["context"])
    print("  jawaban :", ex_after["answer"])


if __name__ == "__main__":
    main()
