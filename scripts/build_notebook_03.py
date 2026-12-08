"""Membuat notebooks/03_finetune_qlora.ipynb (dijalankan di Google Colab).

Notebook dibuat lewat script supaya kodenya bisa diuji otomatis di CPU
(lihat scripts/test_notebook_03_cpu.py) sebelum kamu menjalankannya di Colab.

Cell bertanda `# @colab-only` dilewati saat pengujian CPU.
"""
from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parent.parent
cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md("""
# 03 — Fine-Tuning QLoRA `Qwen2.5-1.5B-Instruct` untuk Text-to-SQL

Notebook ini adalah **Fase 5** dari `plan.md` dan **dijalankan di Google Colab** (butuh GPU).

### Sebelum mulai
1. **Upload data ke Google Drive.** Ekstrak `chat2sql_colab.zip` lalu upload foldernya, sehingga di Drive ada:
   ```
   MyDrive/chat2sql/
   ├── dataset/train.jsonl, val.jsonl, test.jsonl, train_v2.jsonl, val_v2.jsonl, train_v3.jsonl, val_v3.jsonl, test_noisy.jsonl
   └── src/prompt.py, data_utils.py, ...
   ```
2. **Pilih GPU:** menu *Runtime → Change runtime type → T4 GPU → Save*.
3. Jalankan cell **satu per satu dari atas** (Shift+Enter) dan baca penjelasannya.

### Dua tahap menjalankan
| Tahap | `SMOKE_TEST` | Waktu | Tujuan |
|---|---|---|---|
| 1. Uji coba | `True` | ±5 menit | memastikan tidak ada error, 200 data, 20 langkah |
| 2. Training penuh | `False` | ±1 jam | melatih dengan 15.000 data |

Setelah tahap 1 berhasil, ubah `SMOKE_TEST = False` lalu jalankan ulang dari cell konfigurasi (*Runtime → Run after*).
""")

md("## 1. Cek GPU\nHarus muncul **Tesla T4** (atau GPU lain). Kalau error, berarti runtime belum diganti ke GPU.")
code("""
# @colab-only
!nvidia-smi
""")

md("""
## 2. Install library

Versinya **dikunci** (`==`) supaya notebook tetap jalan walau library merilis versi baru.
- `transformers`: memuat model dan tokenizer
- `peft`: LoRA
- `trl`: `SFTTrainer` untuk fine-tuning
- `bitsandbytes`: memuat model dalam 4-bit (bagian "Q" dari QLoRA)

> ℹ️ Kalau muncul `ERROR: pip's dependency resolver ... cudf-cu13 ... requires pyarrow<24`, **abaikan saja**. Itu hanya peringatan bahwa library `cudf` bawaan Colab (tidak kita pakai) meminta versi `pyarrow` lama. Instalasi kita tetap berhasil. Kalau setelahnya muncul error saat `import`, klik *Runtime → Restart session*, lalu lanjutkan dari cell 3 (tidak perlu install ulang).
""")
code("""
# @colab-only
!pip install -q "trl==1.19.0" "transformers==5.27.0" "peft==0.22.0" "bitsandbytes==0.50.2" "accelerate==1.16.0" "datasets==5.2.0"
""")

md("""
## 3. Hubungkan Google Drive

Semua output (checkpoint dan adapter) disimpan ke Drive, karena **file di Colab hilang saat sesi putus**.
Akan muncul jendela izin Google; klik *Allow*.
""")
code("""
# @colab-only
from pathlib import Path
from google.colab import drive

drive.mount("/content/drive")
PROJECT_DIR = Path("/content/drive/MyDrive/chat2sql")
assert (PROJECT_DIR / "dataset" / "train.jsonl").exists(), "train.jsonl tidak ditemukan. Cek lagi lokasi upload di Drive."
print("OK:", PROJECT_DIR)
""")

md("""
## 4. Konfigurasi

**Ubah `SMOKE_TEST` dan `DATA_VERSION` di sini.**

> **Kenapa ada data v2?** Di data asli (v1), skema hanya berisi tabel/kolom yang dipakai jawabannya, sehingga model belajar "pakai semua yang ada di skema" dan gagal di database sungguhan (Fase 7). Data v2 menambahkan kolom dan tabel *pengecoh* yang tidak relevan (dibuat oleh `scripts/augment_schema.py`), supaya model belajar **memilih** yang benar.
>
> **Kenapa ada data v3?** Model v2 masih suka menambahkan JOIN yang tidak perlu di database e-commerce, karena di v2 tabel pengecoh hampir tidak pernah berbagi kolom kunci (`xxx_id`) dengan tabel yang dipakai, sementara setiap contoh JOIN selalu berbagi kunci. Data v3 menambahkan tabel pengecoh yang *terhubung* lewat kolom kunci tetapi tidak dipakai jawabannya, supaya model belajar bahwa "kunci yang sama" bukan berarti "harus JOIN".
 Hyperparameter lain adalah titik awal yang aman; ubah hanya jika ada alasannya.

| Parameter | Nilai | Arti |
|---|---|---|
| `LORA_R` | 16 | "ukuran" adapter. Makin besar makin banyak yang dipelajari, tetapi makin berat |
| `LORA_ALPHA` | 32 | kekuatan pengaruh adapter (biasanya 2×r) |
| `EPOCHS` | 1 | berapa kali seluruh data dilihat |
| `LR` | 2e-4 | *learning rate*, besar langkah belajar. Standar untuk LoRA |
| `BATCH × ACCUM` | 8 × 2 = 16 | jumlah contoh per satu langkah update |
""")
code("""
import sys, json, math, torch
from pathlib import Path

SMOKE_TEST = True          # ← True = uji coba singkat, False = training penuh
DATA_VERSION = "v3"       # ← "v1" = data asli, "v2" = + skema pengecoh, "v3" = v2 + tabel pengecoh terhubung (disarankan)

MODEL_ID   = "Qwen/Qwen2.5-1.5B-Instruct"
LORA_R, LORA_ALPHA, LORA_DROPOUT = 16, 32, 0.05
EPOCHS, LR = 1, 2e-4
BATCH, ACCUM = 8, 2
MAX_LENGTH = 512
SEED = 42

SUFFIX      = "" if DATA_VERSION == "v1" else f"_{DATA_VERSION}"     # nama file data: train.jsonl / train_v2.jsonl
RUN_NAME    = f"qlora-{DATA_VERSION}-r{LORA_R}-ep{EPOCHS}" + ("-smoke" if SMOKE_TEST else "")
OUTPUT_DIR  = PROJECT_DIR / "checkpoints" / RUN_NAME          # checkpoint selama training
ADAPTER_DIR = PROJECT_DIR / "models" / (f"adapter-{DATA_VERSION}" + ("-smoke" if SMOKE_TEST else ""))

sys.path.insert(0, str(PROJECT_DIR / "src"))
from prompt import build_messages, SYSTEM
from data_utils import load_jsonl

print("Mode      :", "UJI COBA (smoke test)" if SMOKE_TEST else "TRAINING PENUH")
print("Checkpoint:", OUTPUT_DIR)
print("Adapter   :", ADAPTER_DIR)
""")

md("""
## 5. Siapkan data

Setiap contoh diubah ke format **prompt–completion**:
- `prompt`: pesan *system* + *user* (skema + pertanyaan), dibuat dengan `build_messages` dari `src/prompt.py`
- `completion`: jawaban *assistant* (SQL gold)

Dengan format ini, `SFTTrainer` otomatis **hanya menghitung loss pada jawaban** (`completion_only_loss`).
Model tidak perlu belajar menyalin skema; ia fokus belajar menulis SQL.
""")
code("""
from datasets import Dataset

def to_example(r):
    msgs = build_messages(r["context"], r["question"], r["answer"])
    return {"prompt": msgs[:-1], "completion": msgs[-1:]}

train_rows = load_jsonl(PROJECT_DIR / "dataset" / f"train{SUFFIX}.jsonl")
val_rows   = load_jsonl(PROJECT_DIR / "dataset" / f"val{SUFFIX}.jsonl")
test_rows  = load_jsonl(PROJECT_DIR / "dataset" / "test.jsonl")
if SMOKE_TEST:
    train_rows, val_rows = train_rows[:200], val_rows[:50]

train_ds = Dataset.from_list([to_example(r) for r in train_rows])
val_ds   = Dataset.from_list([to_example(r) for r in val_rows])
print(train_ds)
print(json.dumps(train_ds[0], indent=2, ensure_ascii=False))
""")

md("""
## 6. Tokenizer: teks → token

Model tidak membaca huruf, melainkan **token** (potongan kata). *Chat template* Qwen membungkus setiap pesan
dengan penanda khusus `<|im_start|>` dan `<|im_end|>`. Format ini juga yang nanti dipakai di Ollama (Fase 8).
""")
code("""
from transformers import AutoTokenizer

tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
contoh_teks = tokenizer.apply_chat_template(train_ds[0]["prompt"] + train_ds[0]["completion"], tokenize=False)
print(contoh_teks)

lengths = [len(tokenizer(tokenizer.apply_chat_template(ex["prompt"] + ex["completion"], tokenize=False))["input_ids"])
           for ex in train_ds.select(range(min(2000, len(train_ds))))]
print(f"Panjang token: rata-rata {sum(lengths)/len(lengths):.0f}, maksimum {max(lengths)} (batas MAX_LENGTH={MAX_LENGTH})")
""")

md("""
## 7. Muat model dalam 4-bit (bagian "Q" dari QLoRA)

Model 1,5B dalam presisi penuh butuh ±6 GB. Dalam 4-bit (NF4) hanya ±1,2 GB, jadi muat di T4 dengan sisa
memori untuk training. Bobot asli model **dibekukan**; yang dilatih hanya adapter LoRA kecil.

> T4 tidak mendukung `bfloat16`, jadi kita memakai `float16`.
""")
code("""
from transformers import AutoModelForCausalLM, BitsAndBytesConfig

bnb_config = BitsAndBytesConfig(
    load_in_4bit=True,
    bnb_4bit_quant_type="nf4",
    bnb_4bit_compute_dtype=torch.float16,
    bnb_4bit_use_double_quant=True,
)
model = AutoModelForCausalLM.from_pretrained(
    MODEL_ID, quantization_config=bnb_config, dtype=torch.float16, device_map={"": 0},
)
print(f"Memori GPU terpakai: {torch.cuda.memory_allocated() / 1e9:.2f} GB")
""")

md("""
## 8. Coba model SEBELUM training

Fungsi `generate_sql` di bawah dipakai lagi setelah training, supaya kita bisa membandingkan jawabannya.
""")
code("""
import re

def generate_sql(model, schema, question, max_new_tokens=128):
    msgs = build_messages(schema, question)
    inputs = tokenizer.apply_chat_template(msgs, add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True).to(model.device)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False,
                             pad_token_id=tokenizer.eos_token_id)
    return tokenizer.decode(out[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()

# 3 soal test: 1 JOIN, 1 set_op, 1 simple
contoh_test = [next(r for r in test_rows if r["category"] == c) for c in ["join", "set_op", "simple"]]
sebelum = {}
for r in contoh_test:
    sebelum[r["question"]] = generate_sql(model, r["context"], r["question"])
    print(f"Q    : {r['question']}\\nGOLD : {r['answer']}\\nMODEL: {sebelum[r['question']]}\\n")
""")

md("""
## 9. Konfigurasi LoRA dan training

`target_modules` adalah lapisan-lapisan di dalam model yang diberi adapter. Di sini semua lapisan
*attention* (`q,k,v,o_proj`) dan *MLP* (`gate,up,down_proj`) diberi adapter, pilihan yang umum dan efektif.
""")
code("""
from peft import LoraConfig
from trl import SFTConfig

lora_config = LoraConfig(
    r=LORA_R, lora_alpha=LORA_ALPHA, lora_dropout=LORA_DROPOUT, bias="none", task_type="CAUSAL_LM",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
)

steps_per_epoch = math.ceil(len(train_ds) / (BATCH * ACCUM))
eval_every = 10 if SMOKE_TEST else 100

sft_config = SFTConfig(
    output_dir=str(OUTPUT_DIR),
    run_name=RUN_NAME,
    num_train_epochs=EPOCHS,
    max_steps=20 if SMOKE_TEST else -1,          # smoke test: cukup 20 langkah
    per_device_train_batch_size=BATCH,
    per_device_eval_batch_size=BATCH,
    gradient_accumulation_steps=ACCUM,
    learning_rate=LR,
    lr_scheduler_type="cosine",
    warmup_steps=0.03,                           # 3% langkah awal: learning rate naik perlahan
    max_length=MAX_LENGTH,
    completion_only_loss=True,                   # loss hanya dihitung pada jawaban SQL
    fp16=True, bf16=False,                       # T4 → float16
    gradient_checkpointing=True,                 # hemat memori GPU
    logging_steps=5 if SMOKE_TEST else 20,
    eval_strategy="steps", eval_steps=eval_every,
    save_strategy="steps", save_steps=eval_every, save_total_limit=2,
    report_to="none",
    seed=SEED,
)
print(f"Langkah per epoch: {steps_per_epoch}  |  evaluasi & simpan checkpoint setiap {eval_every} langkah")
""")

md("""
## 10. Buat trainer

`print_trainable_parameters` menunjukkan keajaiban LoRA: kita hanya melatih **±1%** dari parameter model.
""")
code("""
from trl import SFTTrainer

trainer = SFTTrainer(
    model=model,
    args=sft_config,
    train_dataset=train_ds,
    eval_dataset=val_ds,
    processing_class=tokenizer,
    peft_config=lora_config,
)

# PERBAIKAN untuk GPU T4: TRL otomatis mengubah bobot adapter LoRA ke bfloat16 bila model
# dimuat 4-bit, padahal T4 tidak mendukung bfloat16 (error "_amp_foreach_non_finite_check_and_unscale_cuda
# not implemented for 'BFloat16'"). Kembalikan ke float32, yaitu presisi penuh dan paling stabil.
for name, param in trainer.model.named_parameters():
    if param.requires_grad:
        param.data = param.data.float()
trainer.optimizer, trainer.lr_scheduler = None, None   # optimizer dibuat ulang saat train()

print("Tipe data parameter yang dilatih:", {p.dtype for p in trainer.model.parameters() if p.requires_grad})
trainer.model.print_trainable_parameters()
""")

md("""
### Cek: token mana yang dipelajari?
`SFTTrainer` membuat kolom `labels`. Token yang diberi label `-100` **diabaikan** saat menghitung loss.
Seharusnya yang tersisa (yang dipelajari) **hanya jawaban SQL** beserta penanda akhir `<|im_end|>`.
Penanda akhir ini penting: dari situ model belajar **kapan berhenti** menulis.
""")
code("""
ex = trainer.train_dataset[0]
ids, labels = ex["input_ids"], ex["labels"]
print("DIPELAJARI      :", repr(tokenizer.decode([t for t, l in zip(ids, labels) if l != -100])))
print("TIDAK dipelajari:", repr("..." + tokenizer.decode([t for t, l in zip(ids, labels) if l == -100])[-100:]))
""")

md("""
## 11. Training! 🚀

- **Smoke test:** ±2–5 menit. **Training penuh:** ±1 jam (938 langkah).
- Perhatikan kolom **Training Loss** (harus turun) dan **Validation Loss** (harus ikut turun atau stabil).
  Kalau validation loss **naik** terus sementara training loss turun, model mulai *overfitting* (menghafal).
- **Kalau Colab terputus:** jalankan ulang semua cell dari atas. Training **dilanjutkan otomatis** dari checkpoint terakhir di Drive.
""")
code("""
from transformers.trainer_utils import get_last_checkpoint

last_ckpt = get_last_checkpoint(str(OUTPUT_DIR)) if OUTPUT_DIR.exists() else None
print("Melanjutkan dari:", last_ckpt or "(mulai dari awal)")
train_result = trainer.train(resume_from_checkpoint=last_ckpt)
print(train_result.metrics)
""")

md("""
### 🆘 Kalau ada error
| Pesan error | Penyebab dan solusi |
|---|---|
| `CUDA out of memory` | Memori GPU kurang. Ubah `BATCH, ACCUM = 4, 4` (total tetap 16), lalu *Runtime → Restart session* dan jalankan ulang |
| `Attempting to unscale FP16 gradients` | Ada parameter LoRA berformat float16. Pastikan cell 7 memakai `dtype=torch.float16` dan versi library sesuai cell 2 |
| `..._unscale_cuda" not implemented for 'BFloat16'` | Parameter LoRA masih bfloat16. Pastikan cell trainer (bagian 10) berisi blok "PERBAIKAN untuk GPU T4" dan output-nya `{torch.float32}` |
| Loss jadi `nan` | Learning rate terlalu besar. Ubah `LR = 1e-4` |
| Loss tidak turun sama sekali | Cek output cell "token mana yang dipelajari": harus berisi SQL |
| Sesi terputus / *runtime disconnected* | Jalankan ulang semua cell; training otomatis lanjut dari checkpoint |
| `No module named 'prompt'` | Folder `src/` belum ada di `MyDrive/chat2sql/` |
""")

md("## 12. Grafik loss")
code("""
import matplotlib.pyplot as plt

hist = trainer.state.log_history
tr = [(h["step"], h["loss"]) for h in hist if "loss" in h]
ev = [(h["step"], h["eval_loss"]) for h in hist if "eval_loss" in h]
plt.figure(figsize=(8, 4))
plt.plot(*zip(*tr), label="training loss")
if ev:
    plt.plot(*zip(*ev), "o-", label="validation loss")
plt.xlabel("langkah"); plt.ylabel("loss"); plt.legend(); plt.grid(alpha=.3)
plt.title(RUN_NAME); plt.show()
""")

md("""
## 13. Simpan adapter ke Drive

Yang disimpan **hanya adapter LoRA** (±70 MB), bukan seluruh model. Nanti adapter ini ditempelkan ke model dasar.
""")
code("""
trainer.save_model(str(ADAPTER_DIR))
tokenizer.save_pretrained(str(ADAPTER_DIR))
json.dump({"run_name": RUN_NAME, "model_id": MODEL_ID, "lora_r": LORA_R, "lora_alpha": LORA_ALPHA,
           "epochs": EPOCHS, "lr": LR, "batch": BATCH, "accum": ACCUM, "n_train": len(train_ds),
           "metrics": train_result.metrics, "log_history": trainer.state.log_history},
          open(ADAPTER_DIR / "training_info.json", "w"), indent=2)
print("Tersimpan di", ADAPTER_DIR)
for p in sorted(ADAPTER_DIR.iterdir()):
    print(f"  {p.name:35s} {p.stat().st_size/1e6:7.1f} MB")
""")

md("## 14. Bandingkan jawaban SEBELUM dan SESUDAH training")
code("""
trainer.model.eval()
for r in contoh_test:
    sesudah = generate_sql(trainer.model, r["context"], r["question"])
    print(f"Q       : {r['question']}\\nGOLD    : {r['answer']}\\nSEBELUM : {sebelum[r['question']]}\\nSESUDAH : {sesudah}\\n")
""")

md("""
## ✅ Selesai

- **Kalau ini smoke test:** cek bahwa tidak ada error dan loss turun. Lalu ubah `SMOKE_TEST = False` di cell
  konfigurasi dan jalankan ulang dari cell itu ke bawah (*Runtime → Run after*).
- **Kalau ini training penuh:** adapter ada di `MyDrive/chat2sql/models/adapter/`. Sesudah smoke test lolos, folder
  `checkpoints/*-smoke` dan `models/adapter-smoke` boleh dihapus.

**Berikutnya → Fase 6:** evaluasi model hasil fine-tuning di 1.000 soal test.

---
### (Opsional) Cadangkan adapter ke Hugging Face Hub
Buka komentar kode di bawah, ganti `USERNAME`, lalu masukkan token *write* saat diminta.
""")
code("""
# from huggingface_hub import login
# login()
# REPO = f"USERNAME/qwen2.5-1.5b-chat2sql-lora" + SUFFIX.replace("_", "-")   # v3 → ...-lora-v3
# trainer.model.push_to_hub(REPO, private=True)
# tokenizer.push_to_hub(REPO, private=True)
""")

nb = nbf.v4.new_notebook()
nb["cells"] = cells
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nb["metadata"]["accelerator"] = "GPU"
nb["metadata"]["colab"] = {"provenance": [], "gpuType": "T4"}
out = ROOT / "notebooks" / "03_finetune_qlora.ipynb"
nbf.write(nb, out)
print("tersimpan:", out)
