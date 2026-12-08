"""Fase 8.1 — Gabungkan (merge) adapter LoRA ke model dasar.

Adapter LoRA hanyalah "tambalan" kecil. Untuk dijalankan di Ollama/llama.cpp,
tambalan itu harus dilebur ke bobot model dasar sehingga menjadi SATU model utuh.

Penting: model dasar dimuat dalam fp16 (BUKAN 4-bit). Merge ke model 4-bit akan
menurunkan kualitas.

Butuh: torch, transformers, peft (CPU cukup, ±6 GB RAM, ±1–2 menit).
    python scripts/merge_adapter.py --adapter USERNAME/qwen2.5-1.5b-chat2sql-lora
Hasil: models/merged/ (safetensors fp16, ±3 GB)
"""
import argparse
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--adapter", required=True, help="repo Hugging Face atau folder adapter")
    ap.add_argument("--base", default="Qwen/Qwen2.5-1.5B-Instruct")
    ap.add_argument("--out", default=str(ROOT / "models" / "merged"))
    args = ap.parse_args()

    print("Memuat model dasar (fp16)...")
    base = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.float16)
    print("Menempelkan adapter:", args.adapter)
    model = PeftModel.from_pretrained(base, args.adapter)
    print("Melebur adapter ke bobot model (merge_and_unload)...")
    model = model.merge_and_unload()

    out = Path(args.out)
    model.save_pretrained(out)
    AutoTokenizer.from_pretrained(args.base).save_pretrained(out)
    print("Tersimpan:", out)
    for p in sorted(out.iterdir()):
        print(f"  {p.name:32s} {p.stat().st_size / 1e6:8.1f} MB")


if __name__ == "__main__":
    main()
