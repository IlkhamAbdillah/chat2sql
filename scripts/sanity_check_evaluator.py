"""Fase 3.4 — Menguji alat ukurnya sendiri.

1) GOLD vs GOLD      → semua metrik harus ±100%. Kalau tidak, evaluator ada bug.
2) GOLD vs DIRUSAK   → EX harus RENDAH. Kalau tinggi, data dummy kurang bervariasi
                       sehingga query salah tidak ketahuan.

Jalankan:  python scripts/sanity_check_evaluator.py
"""
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from data_utils import load_jsonl  # noqa: E402
from execution_evaluator import evaluate  # noqa: E402

# Setiap "perusak" mengubah query menjadi SALAH secara logika.
CORRUPTIONS = {
    "MAX↔MIN":        lambda s: _swap(s, r"\bMAX\(", r"\bMIN\(", "MAX(", "MIN("),
    "> ↔ <":          lambda s: _swap(s, r"(?<![<>!])>(?!=)", r"(?<![<>])<(?![=>])", ">", "<"),
    "hapus 1 kondisi": lambda s: re.sub(r"\s+AND\s+[^']*?(?:'[^']*'|\S+)\s*$", "", s, count=1, flags=re.I)
                                 if re.search(r"\bAND\b", s, re.I) else None,
    "ubah nilai teks": lambda s: re.sub(r"'([^']*)'", r"'\1x'", s, count=1) if "'" in s else None,
    "SUM↔AVG":        lambda s: _swap(s, r"\bSUM\(", r"\bAVG\(", "SUM(", "AVG("),
    "COUNT→COUNT DISTINCT": lambda s: re.sub(r"\bCOUNT\((?!\*)", "COUNT(DISTINCT ", s, count=1, flags=re.I)
                                      if re.search(r"\bCOUNT\((?!\*)", s, re.I) else None,
    "ASC↔DESC":       lambda s: _swap(s, r"\bASC\b", r"\bDESC\b", "ASC", "DESC")
                                if re.search(r"\b(ASC|DESC)\b", s, re.I)
                                else (s + " DESC" if re.search(r"ORDER BY \S+$", s, re.I) else None),
}


def _swap(s, pat_a, pat_b, a, b):
    if not re.search(pat_a, s, re.I) and not re.search(pat_b, s, re.I):
        return None
    s = re.sub(pat_a, "\0", s, flags=re.I)
    s = re.sub(pat_b, a, s, flags=re.I)
    return s.replace("\0", b)


def main():
    test = load_jsonl(ROOT / "dataset" / "test.jsonl")
    summary = {}

    print("=" * 60, "\n1) GOLD vs GOLD (harus ±100%)\n" + "=" * 60)
    rep = evaluate([{**r, "pred": r["answer"]} for r in test])
    print(rep)
    summary["gold_vs_gold"] = {"n": rep.n, "syntax": rep.syntax_validity, "em": rep.exact_match,
                               "ex": rep.execution_accuracy, "gold_nonempty": rep.gold_nonempty}
    for f in rep.failures[:5]:
        print("  GAGAL:", f["answer"], "|", f["error"])

    print("\n" + "=" * 60, "\n2) GOLD vs QUERY DIRUSAK (EX harus rendah)\n" + "=" * 60)
    summary["corrupted"] = {}
    rng = random.Random(42)
    for name, corrupt in CORRUPTIONS.items():
        recs = []
        for r in test:
            bad = corrupt(r["answer"])
            if bad and bad != r["answer"]:
                recs.append({**r, "pred": bad})
        if not recs:
            continue
        rep = evaluate(recs, progress=False)
        detected = 1 - rep.execution_accuracy
        summary["corrupted"][name] = {"n": rep.n, "detected": detected}
        print(f"{name:22s} n={rep.n:4d}  terdeteksi salah = {detected:6.1%}")
        lolos = [r for r in recs if r not in [{k: v for k, v in f.items() if k in r} for f in rep.failures]]
        if lolos:
            ex = rng.choice(lolos)
            print(f"   contoh lolos: {ex['answer']}\n             → {ex['pred']}")

    out = ROOT / "eval" / "results" / "sanity_check.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print("\nTersimpan:", out)


if __name__ == "__main__":
    main()
