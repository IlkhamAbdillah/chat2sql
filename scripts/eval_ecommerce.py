"""Fase 7 — Evaluasi model di database e-commerce Indonesia (eval/ecommerce.db).

Setiap soal dijalankan dalam dua bahasa:
  id = pertanyaan bahasa Indonesia (yang ingin kita uji)
  en = terjemahan bahasa Inggris (pembanding: apakah model lemah karena BAHASA atau karena SKEMA baru?)

Dua cara menjalankan model:

  1) Lewat Ollama (cepat; model harus sudah ada di Ollama):
       python scripts/eval_ecommerce.py ollama --model qwen2.5:1.5b --name ollama_base
       python scripts/eval_ecommerce.py ollama --model chat2sql     --name ollama_chat2sql   (Fase 8)
       python scripts/eval_ecommerce.py ollama --model chat2sql-v3  --name ollama_chat2sql_v3_values --values
         (--values: skema + contoh nilai kolom teks, seperti di demo Fase 9)
       python scripts/eval_ecommerce.py ollama --model chat2sql-v3  --name ollama_rw9b_chat2sql_v3 --rewrite qwen3.5:9b
         (--rewrite: pertanyaan ditulis ulang dulu oleh model lain, seperti tab "alur bertahap" di demo)

  2) Lewat Hugging Face + adapter di CPU (butuh torch, transformers, peft; ±15–30 menit):
       python scripts/eval_ecommerce.py hf --adapter USERNAME/qwen2.5-1.5b-chat2sql-lora
     Menghasilkan dua model sekaligus: hf_base (adapter dimatikan) dan hf_lora.

Hasil: eval/results/ecommerce_<nama>_preds.jsonl dan ringkasan di eval/results/ecommerce_eval.json
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from data_utils import load_jsonl, save_jsonl  # noqa: E402
from execution_evaluator import evaluate_on_db, read_schema  # noqa: E402
from inference import extract_sql  # noqa: E402
from prompt import build_messages  # noqa: E402

DB = ROOT / "eval" / "ecommerce.db"
QUESTIONS = ROOT / "eval" / "indo_questions.jsonl"
RESULTS = ROOT / "eval" / "results"
LANGS = {"id": "question", "en": "question_en"}


def make_jobs(questions, schema):
    """Satu 'job' = satu soal dalam satu bahasa."""
    return [{**q, "lang": lang, "prompt_question": q[key], "context": schema}
            for lang, key in LANGS.items() for q in questions]


# ---------------------------------------------------------------- backend: Ollama

def run_ollama(jobs, model, rewrite_model=None):
    from inference import NOT_ANSWERABLE, generate_sql, rewrite_question
    from execution_evaluator import read_schema
    plain_schema = read_schema(str(DB))      # rewriter selalu melihat skema biasa
    out = []
    for i, j in enumerate(jobs, 1):
        q, extra = j["prompt_question"], {}
        if rewrite_model:
            q = rewrite_question(plain_schema, q, model=rewrite_model)
            extra = {"rewritten": q}
        if q == NOT_ANSWERABLE:
            sql, raw = "", NOT_ANSWERABLE
        else:
            sql, raw = generate_sql(j["context"], q, model=model)
        out.append({**j, **extra, "pred": sql, "raw_output": raw})
        print(f"\r  {model}: {i}/{len(jobs)}", end="", flush=True)
    print()
    return out


# ---------------------------------------------------------------- backend: HF + adapter (CPU)

def run_hf(jobs, adapter, base_model="Qwen/Qwen2.5-1.5B-Instruct", batch_size=8):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(base_model)
    tok.padding_side = "left"
    model = PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(base_model, dtype=torch.float32), adapter)
    model.eval()

    def gen(batch):
        texts = [tok.apply_chat_template(build_messages(j["context"], j["prompt_question"]),
                                         tokenize=False, add_generation_prompt=True) for j in batch]
        enc = tok(texts, return_tensors="pt", padding=True)
        with torch.no_grad():
            o = model.generate(**enc, max_new_tokens=200, do_sample=False, pad_token_id=tok.pad_token_id)
        return tok.batch_decode(o[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)

    results = {}
    for name, use_adapter in [("hf_base", False), ("hf_lora", True)]:
        preds, t0 = [], time.time()
        for i in range(0, len(jobs), batch_size):
            batch = jobs[i:i + batch_size]
            if use_adapter:
                raws = gen(batch)
            else:
                with model.disable_adapter():
                    raws = gen(batch)
            preds += [{**j, "pred": extract_sql(r), "raw_output": r} for j, r in zip(batch, raws)]
            print(f"\r  {name}: {len(preds)}/{len(jobs)} ({time.time() - t0:.0f} detik)", end="", flush=True)
        print()
        results[name] = preds
    return results


# ---------------------------------------------------------------- penilaian

def score(name, preds, summary):
    summary[name] = {}
    for lang in LANGS:
        recs = [p for p in preds if p["lang"] == lang]
        rep = evaluate_on_db(DB, recs, category_key="level")
        summary[name][lang] = {
            "n": rep.n, "syntax_validity": round(rep.syntax_validity, 4), "exact_match": round(rep.exact_match, 4),
            "execution_accuracy": round(rep.execution_accuracy, 4),
            "ex_per_level": {c: round(ex, 4) for c, (n, ex) in rep.per_category.items()},
        }
        lv = "  ".join(f"{c} {ex:5.1%}" for c, (n, ex) in sorted(rep.per_category.items()))
        print(f"  {name:16s} [{lang}]  Syntax {rep.syntax_validity:6.1%}  EX {rep.execution_accuracy:6.1%}   ({lv})")
    save_jsonl(preds, RESULTS / f"ecommerce_{name}_preds.jsonl")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="backend", required=True)
    o = sub.add_parser("ollama")
    o.add_argument("--model", required=True)
    o.add_argument("--name", required=True)
    o.add_argument("--rewrite", metavar="MODEL", default=None,
                   help="tulis ulang pertanyaan dulu dengan model ini (mis. qwen3.5:9b), seperti tab alur bertahap di demo")
    o.add_argument("--values", action="store_true",
                   help="tempel contoh nilai kolom teks setelah skema (fitur demo Fase 9)")
    h = sub.add_parser("hf")
    h.add_argument("--adapter", required=True)
    args = ap.parse_args()

    schema = read_schema(str(DB), with_values=getattr(args, "values", False))
    jobs = make_jobs(load_jsonl(QUESTIONS), schema)
    print(f"{len(jobs)} prompt ({len(jobs) // len(LANGS)} soal × {len(LANGS)} bahasa)")

    summary_path = RESULTS / "ecommerce_eval.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    if args.backend == "ollama":
        score(args.name, run_ollama(jobs, args.model, args.rewrite), summary)
    else:
        for name, preds in run_hf(jobs, args.adapter).items():
            score(name, preds, summary)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print("Ringkasan:", summary_path)


if __name__ == "__main__":
    main()
