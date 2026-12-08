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

Hasil:
  dataset/train_v2.jsonl, dataset/val_v2.jsonl  → untuk training ulang
  dataset/test_noisy.jsonl                       → test yang sama + pengecoh (uji ketahanan)
  (dataset/test.jsonl TIDAK diubah, supaya tetap bisa dibandingkan dengan hasil lama)

    python scripts/augment_schema.py
"""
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


def augment(r: dict, col_pool, table_pool, rng: random.Random) -> dict:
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

    rng.shuffle(new_tables)
    context = render(new_tables)
    # Pastikan jawaban gold tetap valid di skema baru; kalau tidak, pakai yang asli
    if check_executable(context, r["answer"]) is not None:
        return r
    return {**r, "context": context}


def main():
    train = load_jsonl(ROOT / "dataset" / "train.jsonl")
    val = load_jsonl(ROOT / "dataset" / "val.jsonl")
    test = load_jsonl(ROOT / "dataset" / "test.jsonl")
    col_pool, table_pool = build_pools(train)   # pengecoh hanya diambil dari data latih

    for name, rows, seed in [("train_v2", train, 1), ("val_v2", val, 2), ("test_noisy", test, 3)]:
        rng = random.Random(seed)
        out = [augment(r, col_pool, table_pool, rng) for r in rows]
        changed = sum(a["context"] != b["context"] for a, b in zip(out, rows))
        n_tab = sum(o["context"].count("CREATE TABLE") for o in out) / len(out)
        save_jsonl(out, ROOT / "dataset" / f"{name}.jsonl")
        print(f"{name:10s}: {len(out)} baris, {changed / len(out):.0%} diberi pengecoh, rata-rata {n_tab:.1f} tabel per skema")

    v2 = load_jsonl(ROOT / "dataset" / "train_v2.jsonl")
    i = next(i for i, (a, b) in enumerate(zip(train, v2)) if a["context"] != b["context"] and "JOIN" in a["answer"])
    ex_before, ex_after = train[i], v2[i]
    print("\nCONTOH")
    print("  sebelum :", ex_before["context"])
    print("  sesudah :", ex_after["context"])
    print("  jawaban :", ex_after["answer"])


if __name__ == "__main__":
    main()
