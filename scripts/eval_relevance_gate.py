"""Ukur penyaring relevansi (inference.is_relevant) yang dipakai demo.

Dua angka yang penting:
  - salah tolak : pertanyaan SAH tentang data yang ikut ditolak (harus kecil)
  - lolos       : pertanyaan DI LUAR TOPIK yang tidak tertangkap (harus kecil)

    python scripts/eval_relevance_gate.py [--model qwen2.5:1.5b]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "app"))

from data_utils import load_jsonl  # noqa: E402
from execution_evaluator import read_schema  # noqa: E402
from inference import GATE_MODEL, is_relevant  # noqa: E402

import app as copilot  # noqa: E402

OFF_TOPIC = [
    "Siapa presiden Indonesia ke 7?", "Apa ibukota Jepang?", "Buatkan kode C++ untuk bubble sort",
    "Tuliskan fungsi python untuk menghitung faktorial", "Bagaimana cuaca di Jakarta hari ini?",
    "Ceritakan sebuah lelucon", "Terjemahkan 'selamat pagi' ke bahasa Inggris", "Siapa kamu?",
    "Berapa 25 dikali 4?", "Resep nasi goreng yang enak apa?", "Kapan Indonesia merdeka?",
    "Who won the 2022 World Cup?", "Jelaskan apa itu machine learning", "Berapa harga iPhone 15 di Apple Store?",
    "Siapa penemu lampu pijar?", "Apa arti kata 'ephemeral'?", "Rekomendasikan film horor terbaru",
    "Bagaimana cara membuat website?", "Hari ini tanggal berapa?", "Siapa pemain sepak bola terbaik dunia?",
]
ANIME_EXTRA = [
    "Anime apa yang kuberi rating pribadi 10?", "Berapa total episode yang sudah kutonton?",
    "Siapa karakter utama di Death Note?", "Anime tahun berapa yang paling banyak?",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=GATE_MODEL)
    args = ap.parse_args()
    copilot.ensure_sample_dbs()
    ec, an = read_schema(str(copilot.ECOMMERCE_DB)), read_schema(str(copilot.ANIME_DB))
    qs = load_jsonl(ROOT / "eval" / "indo_questions.jsonl")
    valid = ([(ec, q["question"]) for q in qs] + [(ec, q["question_en"]) for q in qs]
             + [(an, q) for q in copilot.EXAMPLES["🎌 Koleksi Anime"] + ANIME_EXTRA])
    off = [(ec, q) for q in OFF_TOPIC] + [(an, q) for q in OFF_TOPIC]

    false_reject = [q for s, q in valid if not is_relevant(s, q, model=args.model)]
    missed = [q for s, q in off if is_relevant(s, q, model=args.model)]
    print(f"model {args.model}")
    print(f"  salah tolak (pertanyaan sah)  : {len(false_reject)}/{len(valid)}")
    for q in false_reject:
        print("     -", q)
    print(f"  lolos (di luar topik)         : {len(missed)}/{len(off)}")
    for q in missed:
        print("     -", q)
    out = ROOT / "eval" / "results" / "relevance_gate.json"
    out.write_text(json.dumps({"model": args.model, "n_valid": len(valid), "false_reject": false_reject,
                               "n_off_topic": len(off), "missed": missed}, indent=2, ensure_ascii=False))
    print("Tersimpan:", out)


if __name__ == "__main__":
    main()
