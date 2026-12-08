"""Membuat notebooks/04_evaluasi_finetune.ipynb (Fase 6, dijalankan di Google Colab).

Cell bertanda `# @colab-only` dilewati saat pengujian CPU (scripts/test_notebook_04_cpu.py).
"""
from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parent.parent
cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md("""
# 04 — Evaluasi Model Hasil Fine-Tuning

Notebook ini adalah **Fase 6** dari `plan.md` dan **dijalankan di Google Colab (GPU T4)**.

Kita membandingkan dua model **dengan cara yang sama persis** (sama-sama versi Hugging Face fp16, prompt sama,
1.000 soal test yang sama, dan evaluator yang sama):

| Model | Keterangan |
|---|---|
| **Baseline HF** | `Qwen/Qwen2.5-1.5B-Instruct` **tanpa** adapter |
| **QLoRA** | `Qwen/Qwen2.5-1.5B-Instruct` **+** adapter hasil training kita |

Trik hemat memori: model dasar hanya dimuat **sekali**. Untuk baseline, adapter dimatikan sementara dengan `model.disable_adapter()`.

### Sebelum mulai
- Folder `MyDrive/chat2sql/` (data + `src/`) sudah ada di Drive dari Fase 5.
- *Runtime → Change runtime type → T4 GPU*.
- Isi `ADAPTER_ID` di cell konfigurasi dengan nama repo Hugging Face adapter-mu.
""")

md("## 1. Cek GPU dan install library\nVersinya sama dengan notebook training. Peringatan `pyarrow`/`cudf` boleh diabaikan.")
code("""
# @colab-only
!nvidia-smi --query-gpu=name,memory.total --format=csv
!pip install -q "trl==1.19.0" "transformers==5.27.0" "peft==0.22.0" "bitsandbytes==0.50.2" "accelerate==1.16.0" "datasets==5.2.0"
""")

md("## 2. Hubungkan Google Drive")
code("""
# @colab-only
from pathlib import Path
from google.colab import drive

drive.mount("/content/drive")
PROJECT_DIR = Path("/content/drive/MyDrive/chat2sql")
assert (PROJECT_DIR / "dataset" / "test.jsonl").exists(), "test.jsonl tidak ditemukan di Drive"
""")

md("""
## 3. Konfigurasi

- `ADAPTER_ID`: nama repo Hugging Face (`username/nama-repo`) **atau** path folder di Drive
  (misalnya `str(PROJECT_DIR / "models" / "adapter")`).
- `N_TEST`: jumlah soal. Mulai dengan 50 untuk uji coba (±1 menit), lalu 1000 untuk hasil akhir (±10–15 menit).
""")
code("""
import sys, json, time, torch
from pathlib import Path

ADAPTER_ID = "USERNAME/qwen2.5-1.5b-chat2sql-lora"   # ← GANTI dengan repo adapter-mu
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
N_TEST     = 50          # ← 50 = uji coba, 1000 = evaluasi penuh
TEST_FILE  = "test.jsonl"   # ← "test.jsonl" (skema asli) atau "test_noisy.jsonl" (skema + pengecoh)
TAG        = ""             # ← awalan nama file hasil, misal "v2_" supaya hasil lama tidak tertimpa
BATCH_SIZE = 16          # beberapa soal dikerjakan sekaligus supaya cepat
MAX_NEW_TOKENS = 160

sys.path.insert(0, str(PROJECT_DIR / "src"))
from prompt import build_messages
from data_utils import load_jsonl
from inference import extract_sql
from execution_evaluator import evaluate
from error_analysis import classify_error

RESULTS_DIR = PROJECT_DIR / "eval" / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
test_rows = load_jsonl(PROJECT_DIR / "dataset" / TEST_FILE)[:N_TEST]
print(f"{len(test_rows)} soal test | adapter: {ADAPTER_ID}")
""")

md("""
## 4. (Hanya jika repo Hugging Face-mu *private*) Login

Masukkan token **read** atau **write** dari huggingface.co → Settings → Access Tokens. Lewati cell ini jika repo-nya publik.
""")
code("""
# @colab-only
from huggingface_hub import login
login()
""")

md("""
## 5. Muat model dasar + adapter

Untuk evaluasi, model dimuat dalam **fp16** (bukan 4-bit). Model 1,5B fp16 butuh ±3 GB, jadi muat di T4,
dan hasilnya lebih mendekati model final yang nanti digabung (*merge*) dan diekspor ke GGUF di Fase 8.
""")
code("""
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
tokenizer.padding_side = "left"      # wajib untuk generate per-batch pada model decoder
base = AutoModelForCausalLM.from_pretrained(BASE_MODEL, dtype=torch.float16, device_map={"": 0})
model = PeftModel.from_pretrained(base, ADAPTER_ID)
model.eval()
print(f"Memori GPU: {torch.cuda.memory_allocated() / 1e9:.2f} GB")
""")

md("""
## 6. Fungsi generate per-batch

`do_sample=False` berarti **greedy**: model selalu memilih token paling mungkin, jadi hasilnya konsisten,
sama seperti `temperature=0` di Ollama.
""")
code("""
from tqdm.auto import tqdm

def generate_batch(rows):
    texts = [tokenizer.apply_chat_template(build_messages(r["context"], r["question"]),
                                           tokenize=False, add_generation_prompt=True) for r in rows]
    enc = tokenizer(texts, return_tensors="pt", padding=True).to(model.device)
    with torch.no_grad():
        out = model.generate(**enc, max_new_tokens=MAX_NEW_TOKENS, do_sample=False,
                             pad_token_id=tokenizer.pad_token_id)
    return tokenizer.batch_decode(out[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)

def run_predictions(name, use_adapter):
    path = RESULTS_DIR / f"{TAG}{name}_preds.jsonl"
    preds, t0 = [], time.time()
    for i in tqdm(range(0, len(test_rows), BATCH_SIZE), desc=name):
        batch = test_rows[i:i + BATCH_SIZE]
        if use_adapter:
            raws = generate_batch(batch)
        else:
            with model.disable_adapter():
                raws = generate_batch(batch)
        preds += [{**r, "pred": extract_sql(raw), "raw_output": raw} for r, raw in zip(batch, raws)]
    with open(path, "w", encoding="utf-8") as f:
        for p in preds:
            f.write(json.dumps(p, ensure_ascii=False) + "\\n")
    print(f"{name}: {len(preds)} prediksi dalam {time.time() - t0:.0f} detik → {path}")
    return preds
""")

md("## 7. Generate prediksi kedua model")
code("""
preds_base = run_predictions("hf_base", use_adapter=False)
preds_lora = run_predictions("hf_lora", use_adapter=True)
""")

md("""
### Lihat output mentahnya
Perhatikan bedanya: model dasar membungkus jawaban dengan ```` ```sql ````, sedangkan model hasil fine-tuning
seharusnya langsung menulis SQL murni.
""")
code("""
for b, l in list(zip(preds_base, preds_lora))[:3]:
    print(f"Q        : {b['question']}\\nGOLD     : {b['answer']}")
    print(f"BASE raw : {b['raw_output']!r}\\nLORA raw : {l['raw_output']!r}\\n")
""")

md("## 8. Evaluasi dengan `execution_evaluator`")
code("""
rep_base = evaluate(preds_base)
rep_lora = evaluate(preds_lora)
print("=== BASELINE HF (tanpa adapter) ===\\n", rep_base, sep="")
print("\\n=== QLoRA (dengan adapter) ===\\n", rep_lora, sep="")
""")

md("## 9. Tabel perbandingan")
code("""
import pandas as pd

def row(name, rep):
    d = {"model": name, "n": rep.n, "syntax_validity": rep.syntax_validity,
         "exact_match": rep.exact_match, "execution_accuracy": rep.execution_accuracy}
    d.update({f"EX_{c}": ex for c, (n, ex) in rep.per_category.items()})
    return d

table = pd.DataFrame([row("Qwen2.5-1.5B-Instruct (HF fp16)", rep_base),
                      row("+ QLoRA adapter", rep_lora)]).set_index("model")
cat_cols = ["EX_simple", "EX_aggregate", "EX_join", "EX_group_by", "EX_set_op", "EX_nested"]
table = table[["n", "syntax_validity", "exact_match", "execution_accuracy"] + [c for c in cat_cols if c in table]]
(table.drop(columns="n") * 100).round(1).T
""")

md("""
## 10. Analisis kesalahan

Jenis kesalahan apa yang **berkurang** setelah fine-tuning, dan apa yang **masih tersisa**?
""")
code("""
def error_types(rep):
    return pd.Series([classify_error(f["answer"], f["pred"], f["valid"], f["error"]) for f in rep.failures]).value_counts()

pd.DataFrame({"baseline": error_types(rep_base), "qlora": error_types(rep_lora)}).fillna(0).astype(int)
""")

md("""
### Soal yang **diperbaiki** dan yang **dirusak** oleh fine-tuning
Penting dilihat: fine-tuning bisa saja memperbaiki banyak soal tetapi juga merusak beberapa soal yang tadinya benar.
""")
code("""
fail_base = {f["question"] for f in rep_base.failures}
fail_lora = {f["question"] for f in rep_lora.failures}
diperbaiki = [r for r in preds_lora if r["question"] in fail_base - fail_lora]
dirusak    = [r for r in preds_lora if r["question"] in fail_lora - fail_base]
print(f"Diperbaiki fine-tuning: {len(diperbaiki)} soal | Dirusak: {len(dirusak)} soal\\n")

base_by_q = {p["question"]: p for p in preds_base}
for judul, rows in [("DIPERBAIKI", diperbaiki[:4]), ("DIRUSAK", dirusak[:4])]:
    print("=" * 90, f"\\n{judul}")
    for r in rows:
        print(f"\\n  Q    : {r['question']}\\n  GOLD : {r['answer']}\\n  BASE : {base_by_q[r['question']]['pred']}\\n  LORA : {r['pred']}")
""")

md("""
### Kesalahan yang masih tersisa di model QLoRA (contoh per jenis)
""")
code("""
fails = pd.DataFrame(rep_lora.failures)
if len(fails):
    fails["jenis"] = [classify_error(r.answer, r.pred, r.valid, r.error) for r in fails.itertuples()]
    for jenis in fails["jenis"].value_counts().index[:5]:
        print("=" * 90, f"\\n{jenis.upper()}")
        for r in fails[fails.jenis == jenis].head(2).itertuples():
            print(f"\\n  Q    : {r.question}\\n  SKEMA: {r.context}\\n  GOLD : {r.answer}\\n  PRED : {r.pred}")
""")

md("## 11. Simpan ringkasan ke Drive")
code("""
def summary(name, rep):
    return {"model": name, "n": rep.n, "syntax_validity": round(rep.syntax_validity, 4),
            "exact_match": round(rep.exact_match, 4), "execution_accuracy": round(rep.execution_accuracy, 4),
            "ex_per_category": {c: round(ex, 4) for c, (n, ex) in rep.per_category.items()}}

hasil = {"adapter_id": ADAPTER_ID, "test_file": TEST_FILE, "n_test": len(test_rows),
         "hf_base": summary("Qwen2.5-1.5B-Instruct HF fp16", rep_base),
         "hf_lora": summary("Qwen2.5-1.5B-Instruct + QLoRA HF fp16", rep_lora),
         "fixed_by_finetune": len(diperbaiki), "broken_by_finetune": len(dirusak)}
out = RESULTS_DIR / f"{TAG}finetune_eval.json"
out.write_text(json.dumps(hasil, indent=2, ensure_ascii=False))
print(json.dumps(hasil, indent=2))
print("\\nTersimpan:", out)
""")

md("""
## ✅ Selesai

Kalau `N_TEST = 50`, ubah menjadi `1000` lalu jalankan ulang dari cell konfigurasi (*Runtime → Run after*).

Setelah evaluasi penuh, **download** 3 file dari `MyDrive/chat2sql/eval/results/`:
`finetune_eval.json`, `hf_base_preds.jsonl`, `hf_lora_preds.jsonl`. Taruh di folder `eval/results/` proyek lokal.

**Berikutnya → Fase 7:** studi kasus skema e-commerce Indonesia.
""")

nb = nbf.v4.new_notebook()
nb["cells"] = cells
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nb["metadata"]["accelerator"] = "GPU"
nb["metadata"]["colab"] = {"provenance": [], "gpuType": "T4"}
out = ROOT / "notebooks" / "04_evaluasi_finetune.ipynb"
nbf.write(nb, out)
print("tersimpan:", out)
