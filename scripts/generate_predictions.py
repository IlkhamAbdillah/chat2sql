"""Generate prediksi SQL untuk test set lewat Ollama.

Contoh:
  python scripts/generate_predictions.py --model qwen2.5:1.5b --out eval/results/baseline_preds.jsonl
  python scripts/generate_predictions.py --model chat2sql      --out eval/results/gguf_preds.jsonl   (Fase 8)

Bisa dilanjutkan (resume): kalau dihentikan di tengah jalan, jalankan perintah
yang sama lagi dan soal yang sudah dijawab akan dilewati.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from tqdm import tqdm

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from data_utils import load_jsonl  # noqa: E402
from inference import generate_sql  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen2.5:1.5b")
    ap.add_argument("--data", default=str(ROOT / "dataset" / "test.jsonl"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=None, help="hanya N soal pertama (untuk uji coba)")
    args = ap.parse_args()

    data = load_jsonl(args.data)[: args.limit]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = len(load_jsonl(out)) if out.exists() else 0
    print(f"Model {args.model}: {len(data)} soal, {done} sudah dikerjakan sebelumnya.")

    with open(out, "a", encoding="utf-8") as f:
        for r in tqdm(data[done:], initial=done, total=len(data)):
            t0 = time.time()
            pred, raw = generate_sql(r["context"], r["question"], model=args.model)
            rec = {**r, "pred": pred, "raw_output": raw, "seconds": round(time.time() - t0, 2)}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()


if __name__ == "__main__":
    main()
