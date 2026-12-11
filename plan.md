# Plan Proyek: Chat2SQL — Spesialis Text-to-SQL dengan Verifikasi Eksekusi

> Dokumen ini adalah peta jalan dari nol sampai proyek selesai, ditulis untuk orang yang **baru pertama kali** membuat proyek AI.
> Kerjakan fase demi fase secara berurutan. Centang `[x]` setiap langkah yang selesai.
> Setiap fase punya bagian **"Selesai jika"**: jangan pindah ke fase berikutnya sebelum syarat itu terpenuhi.

---

## 0. Gambaran Besar (baca dulu)

Tujuan proyek: pengguna mengetik pertanyaan seperti *"Berapa total transaksi bulan ini?"*, lalu model menghasilkan SQL yang **benar dan bisa dijalankan**, dan sistem menampilkan tabel hasilnya.

Alurnya:

```
Pertanyaan + Skema tabel (CREATE TABLE ...)
        │
        ▼
  Model Qwen2.5-1.5B (sudah di-fine-tune)
        │
        ▼
  Query SQL ──► Guardrail (tolak DROP/DELETE/...) ──► SQLite ──► Tabel hasil
```

Pekerjaannya dibagi menjadi tiga bagian:

1. **Data dan evaluasi**: menyiapkan data dan membuat "alat ukur" untuk menilai apakah SQL buatan model benar.
2. **Melatih model** (fine-tuning): mengajari model kecil supaya pandai menulis SQL.
3. **Produk**: mengemas model ke Ollama dan membuat aplikasi demo.

### Kamus istilah singkat

| Istilah | Arti sederhana |
|---|---|
| **LLM** | Model bahasa besar, yaitu AI yang menerima teks dan menghasilkan teks |
| **Qwen2.5-1.5B-Instruct** | LLM kecil (1,5 miliar parameter) buatan Alibaba yang sudah bisa mengikuti instruksi. Inilah model dasar kita |
| **Fine-tuning** | Melatih ulang model yang sudah ada dengan data khusus supaya ahli di satu tugas |
| **LoRA** | Teknik fine-tuning hemat: bobot asli model tidak diubah, kita hanya melatih "tambalan" kecil yang disebut *adapter* |
| **QLoRA** | LoRA yang model dasarnya dimuat dalam presisi 4-bit, sehingga muat di GPU kecil seperti T4 gratis di Colab |
| **Adapter** | File hasil training LoRA (puluhan MB) yang ditempelkan ke model dasar |
| **SFTTrainer** | Fungsi dari library TRL untuk *Supervised Fine-Tuning*, yaitu melatih model dengan pasangan input dan jawaban yang benar |
| **Epoch** | Satu kali putaran model melihat seluruh data latih |
| **Loss** | Angka "seberapa salah" model saat training. Harus turun seiring waktu |
| **Train/test split** | Membagi data: sebagian untuk belajar, sebagian (yang tidak pernah dilihat model) untuk ujian |
| **GGUF** | Format file model yang ringan untuk dijalankan di CPU (dipakai Ollama dan llama.cpp) |
| **Quantization (Q4_K_M)** | Mengecilkan ukuran model dengan menurunkan presisi angka, sehingga lebih cepat dan hemat RAM |
| **Ollama** | Aplikasi untuk menjalankan LLM secara lokal. Sudah terpasang di komputermu |
| **Inference** | Memakai model untuk menghasilkan jawaban (bukan melatih) |

---

## 1. Kondisi Komputermu dan Strategi

Hasil pengecekan mesin ini (WSL2):

- Python 3.12, RAM 15 GB, disk lega, Ollama sudah terpasang ✅
- **Tidak ada GPU NVIDIA yang terdeteksi** (`nvidia-smi` tidak ada) ❌

Karena itu, strateginya:

| Pekerjaan | Di mana |
|---|---|
| Eksplorasi data, split data, `execution_evaluator.py` | **Lokal** (CPU cukup) |
| **Fine-tuning QLoRA** | **Google Colab** (GPU T4 gratis) |
| Evaluasi model hasil training (generate ratusan query) | **Colab** (lebih cepat) |
| Konversi ke GGUF | Colab atau lokal |
| Menjalankan model via Ollama dan demo Gradio | **Lokal** (model 1,5B versi Q4 berjalan lancar di CPU) |

> Kalau ternyata laptopmu punya GPU NVIDIA tetapi driver-nya belum terbaca di WSL, training bisa dilakukan lokal. Untuk pemula, Colab tetap lebih mudah.

---

## 2. Struktur Folder Target

```
chat2sql/
├── plan.md                         ← dokumen ini
├── README.md                       ← dibuat di akhir (fase 10)
├── requirements.txt
├── dataset/
│   ├── sql_create_context_v4.json  ← data mentah (sudah ada)
│   ├── train.jsonl                 ← 15.000 data latih (fase 2)
│   ├── val.jsonl                   ← 500 data validasi, dipantau saat training (fase 2)
│   └── test.jsonl                  ← 1.000 data uji (fase 2)
├── notebooks/
│   ├── 01_eksplorasi_data.ipynb
│   ├── 02_baseline.ipynb
│   └── 03_finetune_qlora.ipynb     ← dijalankan di Colab
├── src/
│   ├── prompt.py                   ← SATU template prompt, dipakai di mana-mana
│   ├── data_utils.py               ← fungsi pembersih data (merge_schema, dll.)
│   ├── execution_evaluator.py      ← sandbox, guardrail, dan metrik
│   ├── inference.py                ← panggil Ollama + extract_sql()
│   ├── error_analysis.py           ← mengelompokkan jenis kesalahan
│   └── ecommerce_db.py             ← membuat database e-commerce Indonesia
├── tests/
│   └── test_execution_evaluator.py ← unit test (jalankan: pytest -q)
├── scripts/
│   ├── sanity_check_evaluator.py   ← uji alat ukur (fase 3.4)
│   └── generate_predictions.py     ← prediksi via Ollama, bisa di-resume (fase 4 & 8)
├── eval/
│   ├── indo_questions.jsonl        ← soal uji bahasa Indonesia (fase 7)
│   └── results/                    ← hasil evaluasi (csv/json)
├── models/
│   ├── adapter/                    ← adapter LoRA hasil training
│   ├── chat2sql-q4_k_m.gguf
│   └── Modelfile                   ← konfigurasi Ollama
├── app/
│   └── app.py                      ← demo Gradio "Database Copilot"
└── resources/                      ← deskripsi proyek (sudah ada)
```

---

## Fase 1: Persiapan Lingkungan (±1 jam)

**Tujuan:** semua alat siap dipakai.

- [x] Buat virtual environment supaya library proyek tidak bercampur dengan sistem:
  ```bash
  cd ~/learn/chat2sql
  python3 -m venv .venv
  source .venv/bin/activate
  ```
- [x] Install library untuk pekerjaan lokal:
  ```bash
  pip install pandas jupyter sqlglot gradio requests tqdm faker
  ```
  (`sqlglot` membantu mem-parsing SQL; `gradio` untuk demo.)
- [x] `git init` lalu buat `.gitignore` berisi `.venv/`, `models/`, `*.gguf`. Commit pertama. Git ibarat *save game*: kalau rusak, bisa kembali ke versi sebelumnya.
- [x] Buat akun **Google Colab** (pakai akun Google) dan **Hugging Face** (huggingface.co). Di HF, buat *Access Token* dengan izin write: Settings → Access Tokens.
- [x] Tes Ollama: `ollama run qwen2.5:1.5b`, lalu ketik pertanyaan apa saja. Ini model **dasar**, nanti dipakai sebagai pembanding.

**Selesai jika:** `.venv` aktif, `jupyter notebook` bisa dibuka, dan Ollama bisa menjawab.

---

## Fase 2: Memahami dan Menyiapkan Data (±3–4 jam)

**Tujuan:** punya `train.jsonl` dan `test.jsonl` yang bersih dan tidak tumpang tindih.

### 2.1 Eksplorasi (`notebooks/01_eksplorasi_data.ipynb`)
- [x] Muat JSON dengan pandas, lalu lihat 20 contoh acak. Pahami bentuk `question`, `context`, `answer`.
- [x] Hitung distribusinya: jumlah tabel per contoh, seberapa sering muncul JOIN, GROUP BY, COUNT, dan sebagainya. (Gambaran awal: hampir 98% hanya 1 tabel, JOIN hanya ±2,5%.)
- [x] Cari data "kotor": `answer` kosong, duplikat, atau SQL yang **gagal dijalankan** di SQLite. Buat tabel kosong dari `context`, jalankan `answer`, lalu catat yang error. Contoh yang error dibuang.

### 2.2 Split data
- [x] **Sisihkan data uji DULU**: ambil ±1.000 contoh acak (`random_state=42` supaya bisa diulang) sebagai `test.jsonl`. Usahakan test set ikut memuat contoh JOIN/GROUP BY, misalnya dengan *stratified sampling*.
- [x] Dari sisanya, ambil **15.000** contoh untuk `train.jsonl`. Karena contoh sulit sangat sedikit, **ambil SEMUA contoh yang mengandung JOIN, GROUP BY, HAVING, INTERSECT, EXCEPT, atau UNION**, lalu isi sisanya dengan contoh acak.
- [x] Pastikan tidak ada pertanyaan yang muncul di train sekaligus test (cek irisan kolom `question`).

> ⚠️ **Aturan emas machine learning:** data uji tidak boleh pernah dipakai untuk melatih. Kalau bocor, nilai evaluasi akan terlihat bagus padahal palsu.

> 📝 **Hasil Fase 2 (sudah dikerjakan):**
> - Ditemukan 2 masalah tambahan: (1) pada soal multi-tabel, tabel yang sama ditulis dua kali → digabung dengan `merge_schema`; (2) teks ditulis `"..."` (artinya nama kolom di SQL) → diubah menjadi `'...'` dengan `to_single_quotes`.
> - 1.508 data rusak/duplikat dibuang → tersisa 77.069 data bersih.
> - `test.jsonl` = 1.000 (800 mudah + 200 sulit), `val.jsonl` = 500, `train.jsonl` = 15.000 (16% soal sulit). Tidak ada kebocoran.

### 2.3 Template prompt (`src/prompt.py`)
- [x] Tulis **satu** fungsi pembuat prompt dan pakai yang SAMA di training, evaluasi, Modelfile Ollama, dan demo. Ketidakcocokan prompt adalah penyebab paling umum model "tiba-tiba bodoh" setelah di-deploy. Contoh:
  ```python
  SYSTEM = "You are a SQL expert. Given the database schema, write one SQLite query that answers the question. Output only the SQL."

  def build_messages(schema: str, question: str, answer: str | None = None):
      msgs = [
          {"role": "system", "content": SYSTEM},
          {"role": "user", "content": f"Schema:\n{schema}\n\nQuestion: {question}"},
      ]
      if answer is not None:
          msgs.append({"role": "assistant", "content": answer})
      return msgs
  ```

**Selesai jika:** `train.jsonl` (15.000 baris) dan `test.jsonl` (±1.000 baris) sudah ada, tanpa irisan, dan semua `answer`-nya valid di SQLite.

---

## Fase 3: Membuat `execution_evaluator.py` (±1–2 hari, bagian terpenting)

**Tujuan:** alat ukur otomatis untuk menilai SQL. Dibuat **sebelum** training supaya kita bisa mengukur model dasar dan model hasil training dengan cara yang sama.

Isi modul (`src/execution_evaluator.py`):

### 3.1 Guardrail read-only
- [x] Fungsi `is_safe(sql) -> bool` yang menolak `DROP`, `DELETE`, `UPDATE`, `ALTER`, `INSERT`, `CREATE`, `REPLACE`, `ATTACH`, `PRAGMA`, dan lain-lain.
- [x] Hanya izinkan **satu** statement yang diawali `SELECT` atau `WITH`. Tolak query yang mengandung `;` di tengah, karena bisa menyelundupkan perintah kedua.
- [x] Lapisan pengaman kedua: buka SQLite dalam mode **read-only** (`file:...?mode=ro` dengan `uri=True`), atau gunakan `conn.set_authorizer(...)`. Jadi seandainya filter teks kebobolan, database tetap aman.
- [x] Buat unit test kecil, misalnya `assert not is_safe("SELECT 1; DROP TABLE x")`.

### 3.2 Sandbox SQLite in-memory dengan data dummy
- [x] `build_sandbox(context: str) -> sqlite3.Connection`: buat `sqlite3.connect(":memory:")` lalu jalankan semua `CREATE TABLE` dari `context`.
- [x] Isi tiap tabel dengan ±20–30 baris data dummy. **Triknya:** ambil nilai literal dari query gold (misalnya `"june 22"`, `5`, `"Alberta"`) dan masukkan ke kolom yang sesuai. Tanpa trik ini, query gold dan prediksi sama-sama menghasilkan tabel kosong, sehingga query yang salah pun dianggap "benar".
- [x] Campur nilai literal itu dengan nilai acak (angka dan teks) supaya ada baris yang cocok dan ada yang tidak.
- [x] *(Opsional, sangat dianjurkan)* Jalankan perbandingan di **3 database acak berbeda**, dan nilai benar hanya jika hasilnya cocok di semuanya. Cara ini mengurangi kebetulan "benar".

### 3.3 Tiga metrik
- [x] **Syntax Validity:** query prediksi bisa dieksekusi tanpa error, yaitu tidak ada `sqlite3.Error`.
- [x] **Exact Match (EM):** bandingkan string setelah dinormalisasi: huruf kecil semua, spasi ganda dirapikan, `"` diseragamkan dengan `'`, dan `;` di akhir dihapus.
- [x] **Execution Accuracy (EX):** jalankan query gold dan prediksi, lalu bandingkan hasilnya sebagai *multiset* (pakai `collections.Counter` dari tuple baris). Urutan baris boleh beda, **kecuali** query gold memakai `ORDER BY`. Bulatkan angka float, misalnya `round(x, 4)`.
- [x] Beri **timeout** eksekusi (misalnya lewat `conn.set_progress_handler`) supaya query yang berjalan tanpa henti tidak membuat program macet.
- [x] Fungsi utama: `evaluate(records) -> dict` yang mengembalikan persentase ketiga metrik, plus daftar contoh yang gagal untuk dianalisis.

### 3.4 Uji alat ukurnya sendiri (*sanity check*)
- [x] Evaluasi **gold vs gold** di test set. Hasilnya harus mendekati **100%** untuk ketiga metrik. Kalau tidak, ada bug di evaluator.
- [x] Evaluasi **gold vs query yang sengaja dirusak** (misalnya ganti `MAX` jadi `MIN`, atau hapus `WHERE`). EX harus turun. Kalau tetap tinggi, data dummy-mu kurang bervariasi.

> 📝 **Hasil Fase 3 (sudah dikerjakan):**
> - `src/execution_evaluator.py`: guardrail 2 lapis (`is_safe` + authorizer SQLite), sandbox 3 DB dummy, timeout 2 detik, metrik Syntax/EM/EX.
> - `tests/test_execution_evaluator.py`: 28 unit test lolos (`pytest -q`).
> - `scripts/sanity_check_evaluator.py`: gold vs gold = 100% di ketiga metrik; query yang sengaja dirusak terdeteksi salah 92–98%. Sisanya memang kebetulan setara (misal MAX = MIN kalau hanya 1 baris yang cocok). Gold menghasilkan baris tidak kosong di 95% soal.

**Selesai jika:** gold vs gold memberi ±100%, query rusak terdeteksi, dan guardrail lolos unit test.

---

## Fase 4: Baseline, Mengukur Model Sebelum Dilatih (±2–3 jam)

**Tujuan:** punya angka pembanding. Tanpa baseline, kamu tidak bisa membuktikan fine-tuning berhasil.

- [x] Di `notebooks/02_baseline.ipynb`, generate SQL untuk ±200–300 soal dari `test.jsonl` memakai model **dasar** `qwen2.5:1.5b` lewat Ollama API (`http://localhost:11434/api/chat`), dengan prompt dari `src/prompt.py`. Gunakan `temperature: 0` supaya hasilnya konsisten.
- [x] Bersihkan output: model dasar sering membungkus jawaban dengan ```` ```sql ... ``` ```` atau menambahkan penjelasan. Buat fungsi `extract_sql()`.
- [x] Jalankan evaluator dan simpan hasilnya ke `eval/results/baseline.json`.
- [x] Catat 10 contoh salah dan pola kesalahannya.

> 📝 **Hasil Fase 4 (sudah dikerjakan):** baseline `qwen2.5:1.5b` (Ollama Q4_K_M) pada **1.000** soal test: Syntax 94,1% · EM 50,0% · **EX 60,4%** (simple 72,4%, aggregate 48,2%, group_by 65,9%, nested 60,0%, **join 24,5%**, **set_op 24,2%**), rata-rata 1,2 detik per soal. 99% jawaban dibungkus ```sql. Kesalahan terbanyak: fungsi agregasi, nilai teks di WHERE, kolom SELECT, dan konvensi huruf besar/kecil. Prediksi dibuat dengan `scripts/generate_predictions.py`, kesalahan dikelompokkan oleh `src/error_analysis.py`. Evaluator juga diubah supaya urutan kolom tidak dipermasalahkan (seperti evaluator resmi Spider).


**Selesai jika:** ada tabel angka baseline (Syntax, EM, EX).

---

## Fase 5: Fine-Tuning QLoRA di Colab (±1 hari, termasuk belajar)

**Tujuan:** menghasilkan adapter LoRA yang membuat model jauh lebih akurat.

### 5.1 Persiapan Colab
- [x] Buka Colab → Runtime → Change runtime type → **T4 GPU**.
- [x] Ekstrak `chat2sql_colab.zip` (berisi data, `src/`, dan notebook) lalu upload folder `chat2sql/` ke **MyDrive** di Google Drive, lalu *mount* Drive di notebook. Simpan semua output ke Drive, karena **Colab menghapus file saat sesi putus**.
- [x] Install: `pip install -U transformers trl peft bitsandbytes accelerate datasets`

### 5.2 Langkah di `notebooks/03_finetune_qlora.ipynb`
- [x] Muat tokenizer dan model `Qwen/Qwen2.5-1.5B-Instruct` dengan `BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16)`. Ini bagian "Q" dari QLoRA.
- [x] Ubah data menjadi format `messages` memakai `build_messages(...)`.
- [x] Konfigurasi LoRA (`peft.LoraConfig`), titik awal yang aman:
  - `r=16`, `lora_alpha=32`, `lora_dropout=0.05`
  - `target_modules=["q_proj","k_proj","v_proj","o_proj","gate_proj","up_proj","down_proj"]`
- [x] Konfigurasi training (`trl.SFTConfig`), titik awal:
  - `num_train_epochs=1` (cukup untuk 15k data; coba 2 jika masih kurang)
  - `per_device_train_batch_size=8`, `gradient_accumulation_steps=2`
  - `learning_rate=2e-4`, `lr_scheduler_type="cosine"`, `warmup_steps=0.03` (di transformers 5, `warmup_ratio` sudah dihapus; angka < 1 dibaca sebagai rasio)
  - `max_length=512` (data kita pendek)
  - `fp16=True` (T4 **tidak** mendukung bf16)
  - `logging_steps=20`, `save_steps=200`, `output_dir` di Google Drive
  - Hitung loss **hanya pada jawaban**, bukan pada prompt (data berformat *prompt–completion* + `completion_only_loss=True`). Model jadi fokus belajar menulis SQL.
- [x] **Uji kecil dulu**: latih dengan 200 data dan `max_steps=20`. Pastikan tidak error dan loss turun. Baru setelah itu jalankan training penuh (perkiraan ±1–2 jam di T4).
- [x] Simpan adapter (`trainer.save_model(...)`) ke Drive. *(Opsional)* Upload juga ke Hugging Face Hub sebagai cadangan.

> 📝 **Persiapan Fase 5 (sudah dikerjakan):** `notebooks/03_finetune_qlora.ipynb` sudah ditulis untuk versi terkunci `trl==1.19.0`, `transformers==5.27.0`, `peft==0.22.0`, `bitsandbytes==0.50.2`. Semua cell sudah diuji di CPU memakai model Qwen2 mini (`python scripts/test_notebook_03_cpu.py`, butuh venv berisi torch), kecuali bagian 4-bit/GPU yang hanya bisa jalan di Colab. Notebook dibuat ulang dengan `python scripts/build_notebook_03.py`, dan paket upload `chat2sql_colab.zip` ada di folder proyek. Data: rata-rata 107 token, maksimum 192, jadi `MAX_LENGTH=512` aman. Langkah yang tersisa (dikerjakan sendiri di Colab) belum dicentang.

### 5.3 Cara membaca hasil training
- Loss biasanya turun cepat di awal, lalu melandai. Itu normal.
- Loss tidak turun sama sekali? Kemungkinan learning rate terlalu kecil atau format data salah.
- Loss menjadi `nan`? Learning rate terlalu besar; coba `1e-4`.
- Error `CUDA out of memory`? Kecilkan batch size menjadi 4 dan naikkan `gradient_accumulation_steps` menjadi 4.

**Selesai jika:** folder adapter tersimpan di Drive dan grafik loss menurun. ✅ Training penuh selesai; adapter sudah diunggah ke Hugging Face Hub.

---

## Fase 6: Evaluasi Model Hasil Fine-Tuning (±3–4 jam)

> 📝 Notebook Fase 6 sudah disiapkan: `notebooks/04_evaluasi_finetune.ipynb` (dibuat dengan `scripts/build_notebook_04.py`, diuji di CPU dengan `scripts/test_notebook_04_cpu.py`).

- [x] Di Colab, muat model dasar dan adapter, lalu generate SQL untuk **soal test yang sama persis** dengan baseline (`do_sample=False`, `max_new_tokens=128`).
- [x] Di Colab juga, generate SQL dengan model dasar `Qwen/Qwen2.5-1.5B-Instruct` **tanpa adapter** (versi Hugging Face, fp16). Baseline Ollama di Fase 4 memakai versi yang sudah di-quantize ke Q4_K_M, jadi untuk perbandingan yang adil keduanya harus dijalankan dengan cara yang sama. Perbandingan Ollama vs Ollama (`qwen2.5:1.5b` vs `chat2sql`, sama-sama Q4_K_M) dilakukan di Fase 8.
- [x] Jalankan `execution_evaluator.py` (upload ke Colab, atau simpan prediksi lalu evaluasi di lokal).
- [x] Buat tabel perbandingan:

  | Model | Syntax Validity | Exact Match | Execution Accuracy |
  |---|---|---|---|
  | Qwen2.5-1.5B-Instruct, Ollama Q4_K_M (Fase 4) | 94,1% | 50,0% | 60,4% |
  | Qwen2.5-1.5B-Instruct, HF fp16 (baseline Colab) | 94,4% | 50,3% | 58,0% |
  | **Qwen2.5-1.5B-Instruct + QLoRA, HF (Colab)** | **99,2%** | **71,0%** | **80,8%** |

- [x] **Analisis kesalahan**: kelompokkan kegagalan per kategori (JOIN salah, agregasi salah, kolom salah, nilai WHERE salah). Hitung juga EX terpisah untuk soal yang ada JOIN dan yang tidak.
- [ ] *(Opsional)* Kalau hasil belum memuaskan, ubah **satu** hal saja lalu latih ulang (misalnya epoch 1 → 2, atau tambah porsi data JOIN). Catat setiap eksperimen.

> 📝 **Hasil Fase 6:** adapter `IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora`. EX naik **58,0% → 80,8% (+22,8 poin)**. Per kategori: simple 66,7→86,4 · aggregate 51,3→75,4 · group_by 65,9→87,8 · nested 60,0→75,0 · **join 27,4→60,4** · **set_op 27,3→72,7**. Fine-tuning memperbaiki 266 soal dan merusak 38 soal (24 di antaranya kategori simple), jadi bersihnya +228. Output model sekarang SQL murni (0 dari 1.000 dibungkus ```, tanpa `;`, tanpa kutip ganda). Kesalahan yang paling berkurang: huruf besar/kecil (109→22), kolom SELECT (61→15), kolom tidak ada (45→5), JOIN (13→1). Yang **masih tersisa**: fungsi agregasi (81→77), umumnya `COUNT(...)` ditambahkan pada pertanyaan "How many..." yang gold-nya tanpa agregasi. Sebagian sisa kesalahan berasal dari label gold WikiSQL yang keliru (misalnya `MIN(games) AS ↑`, "rank of 8" → `rank > 8`). Hasil dicek ulang secara lokal dengan evaluator yang sama, dan angkanya identik.

**Selesai jika:** EX model fine-tuned jelas lebih tinggi dari baseline dan tabel perbandingan tersimpan di `eval/results/`. ✅

---

## Fase 7: Studi Kasus Skema Bisnis Indonesia (±1 hari)

**Tujuan:** menguji model di skema "dunia nyata" yang tidak pernah dilihatnya.

- [x] Di `src/ecommerce_db.py`, buat database `eval/ecommerce.db` dengan tabel, misalnya:
  - `pelanggan(id_pelanggan, nama, kota, tanggal_daftar)`
  - `barang(id_barang, nama_barang, kategori, harga)`
  - `transaksi(id_transaksi, id_pelanggan, id_barang, jumlah, total_harga, tanggal)`
- [x] Isi dengan data realistis: nama dan kota Indonesia, harga dalam rupiah, ±50 pelanggan, ±30 barang, ±300 transaksi. Library `Faker` dengan locale `id_ID` sangat membantu.
- [x] Tulis **30–50 soal manual** di `eval/indo_questions.jsonl`, lengkap dengan SQL gold-nya. Campur tingkat kesulitannya:
  - mudah: *"Ada berapa pelanggan dari Surabaya?"*
  - sedang: *"Barang apa yang paling mahal di kategori Elektronik?"*
  - sulit (JOIN + GROUP BY): *"Siapa 5 pelanggan dengan total belanja terbesar?"*
- [x] Evaluasi baseline vs fine-tuned (v1) pada soal ini memakai **database asli ini** (bukan data dummy).
- [ ] Catatan: dataset latih berbahasa Inggris. Kalau model lemah pada pertanyaan berbahasa Indonesia, opsi perbaikannya adalah menambahkan beberapa ratus data latih yang pertanyaannya diterjemahkan ke Bahasa Indonesia, lalu latih ulang. Ini peningkatan yang bagus untuk diceritakan di laporan.

> 📝 **Hasil Fase 7 (sementara):** `eval/ecommerce.db` (60 pelanggan, 30 barang, 400 transaksi; `python src/ecommerce_db.py`) dan 40 soal (14 mudah / 13 sedang / 13 sulit) **dalam bahasa Indonesia dan Inggris** (`scripts/build_indo_questions.py`). Evaluasi: `python scripts/eval_ecommerce.py ollama --model <model> --name <nama>`.
>
> | Model (Ollama Q4_K_M) | EX Indonesia | EX Inggris |
> |---|---|---|
> | `qwen2.5:1.5b` (dasar) | 65,0% | 75,0% |
> | `chat2sql` (QLoRA v1) | **22,5%** | **25,0%** |
>
> ⚠️ **Temuan penting:** model v1 hampir selalu meng-JOIN **semua** tabel dan memakai **semua** kolom di skema. Penyebabnya: di sql-create-context, skema hanya berisi tabel/kolom yang dipakai jawabannya (100% soal multi-tabel memakai semua tabelnya; 99,6% kolom skema dipakai). Model belajar jalan pintas "pakai semua yang ada di skema". **Perbaikan:** latih ulang dengan data v2 yang diberi tabel/kolom pengecoh (`scripts/augment_schema.py` → `train_v2.jsonl`, `val_v2.jsonl`, `test_noisy.jsonl`).
>
> **Hasil v2** (adapter `IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora-v2`, Ollama `chat2sql-v2`):
>
> | Model | test.jsonl EX (HF) | test_noisy EX (HF) | E-commerce EX ID | E-commerce EX EN |
> |---|---|---|---|---|
> | dasar | 58,0% | 33,4% | 65,0% | 75,0% |
> | QLoRA v1 | 80,8% | – | 22,5% | 25,0% |
> | QLoRA v2 | 77,9% | **73,2%** | 45,0% | 57,5% |
>
> v2 jauh lebih tahan terhadap skema yang "ramai" (test_noisy: dasar 33,4% → v2 73,2%), dengan biaya kecil di test biasa (80,8% → 77,9%). Di e-commerce, hasilnya naik dari 22,5% ke 45%, tetapi **masih kalah dari model dasar**.
>
> ⚠️ **Temuan kedua:** v2 menambahkan JOIN yang tidak perlu di **28 dari 56** soal satu tabel (model dasar: 12), misalnya "Ada berapa pelanggan di Jakarta?" → `JOIN transaksi`, sehingga yang terhitung adalah jumlah transaksi. Penyebabnya: di v2, tabel pengecoh hampir tidak pernah berbagi kolom kunci `xxx_id` dengan tabel yang dipakai (135 contoh), sedangkan contoh JOIN asli selalu berbagi kunci. Model belajar "ada kunci yang sama → JOIN". Di database nyata, semua tabel saling terhubung lewat kunci. **Perbaikan:** data v3 (`python scripts/augment_schema.py --version v3` → `train_v3.jsonl`, `val_v3.jsonl`) yang menambahkan tabel pengecoh *terhubung*: tabel itu berbagi kolom kunci, tetapi tidak dipakai jawabannya (5.796 contoh). Panjang maksimum 422 token, jadi masih aman.
>
> **Hasil v3** (adapter `IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora-v3`, Ollama `chat2sql-v3`; semua angka di bawah dari Ollama Q4_K_M):
>
> | Model | test.jsonl EX | test_noisy EX | E-commerce EX ID | E-commerce EX EN | JOIN tidak perlu (dari 56) |
> |---|---|---|---|---|---|
> | dasar `qwen2.5:1.5b` | 60,4% | – | **65,0%** | **75,0%** | 12 |
> | `chat2sql` (v1) | **81,9%** | – | 22,5% | 25,0% | – |
> | `chat2sql-v2` | (HF 77,9%) | (HF 73,2%) | 45,0% | 57,5% | 28 |
> | `chat2sql-v3` | 78,3% | **73,6%** | 52,5% | 70,0% | 18 |
>
> Setiap versi memperbaiki skema nyata (22,5 → 45 → 52,5%) dengan biaya kecil di benchmark (81,9 → 78,3%), tetapi model yang di-fine-tune **masih kalah dari model dasar di database e-commerce**. Sisa masalahnya:
> - JOIN yang tidak perlu masih sedikit lebih banyak daripada model dasar (18 vs 12).
> - Nilai teks ditulis dengan huruf kecil (`'E-wallet'`, `'Rumah tangga'`), warisan label WikiSQL yang banyak memakai huruf kecil.
> - Angka bahasa Indonesia salah dibaca ("300 ribu" → `300`).
> - Soal bahasa Indonesia ±17 poin lebih rendah daripada versi Inggrisnya, karena data latih seluruhnya berbahasa Inggris.
>
> **Pelajaran untuk laporan:** akurasi tinggi di benchmark (81,9%) tidak menjamin model bagus di database sungguhan. Dataset sql-create-context punya pola yang tidak realistis (skema minimal, satu tabel, nilai huruf kecil), dan fine-tuning membuat model mengikuti pola itu, sehingga sebagian kemampuan umum model dasar hilang.

**Selesai jika:** ada angka EX untuk soal bahasa Indonesia dan beberapa contoh sukses dan gagal yang terdokumentasi.

---

## Fase 8: Ekspor ke GGUF dan Ollama (±3–4 jam)

**Tujuan:** model bisa dijalankan dengan `ollama run chat2sql`.

- [x] **Gabungkan (merge) adapter ke model dasar.** Muat model dasar dalam **fp16** (bukan 4-bit), muat adapter, panggil `model.merge_and_unload()`, lalu `save_pretrained("merged/")` beserta tokenizer-nya.
- [x] **Konversi ke GGUF** dengan llama.cpp:
  ```bash
  git clone https://github.com/ggml-org/llama.cpp
  pip install -r llama.cpp/requirements.txt
  python llama.cpp/convert_hf_to_gguf.py merged/ --outfile chat2sql-f16.gguf --outtype f16
  ```
- [x] **Quantize** ke Q4_K_M supaya kecil dan cepat (±1 GB). *Yang dipakai:* Ollama melakukan quantize sendiri lewat `ollama create chat2sql -q q4_K_M`, jadi llama.cpp tidak perlu di-compile. Alternatif dengan llama.cpp:
  ```bash
  ./llama.cpp/build/bin/llama-quantize chat2sql-f16.gguf models/chat2sql-q4_k_m.gguf Q4_K_M
  ```
- [x] Buat `models/Modelfile`:
  - `FROM ./chat2sql-q4_k_m.gguf`
  - `TEMPLATE` dengan format chat Qwen (`<|im_start|>...<|im_end|>`). Bisa disalin dari `ollama show qwen2.5:1.5b --modelfile`.
  - `SYSTEM` yang **sama persis** dengan `SYSTEM` di `src/prompt.py`
  - `PARAMETER temperature 0` dan `PARAMETER stop "<|im_end|>"`
- [x] `ollama create chat2sql -f models/Modelfile`, lalu tes dengan `ollama run chat2sql`.
- [x] **Evaluasi ulang versi GGUF** pada 200 soal test lewat Ollama. Quantization sedikit menurunkan akurasi; pastikan penurunannya kecil (< 2–3 poin).

> 📝 **Hasil Fase 8:**
> ```bash
> python scripts/merge_adapter.py --adapter IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora   # → models/merged (±15 detik)
> python llama.cpp/convert_hf_to_gguf.py models/merged --outfile models/chat2sql-f16.gguf --outtype f16
> python scripts/make_modelfile.py                         # SYSTEM diambil dari src/prompt.py
> ollama create chat2sql -q q4_K_M -f models/Modelfile     # Ollama yang meng-quantize ke Q4_K_M
> ```
> File GGUF final disalin dari penyimpanan Ollama ke `models/chat2sql-q4_k_m.gguf` (986 MB). Model berjalan **100% di GPU** (Intel Arc, lewat Ollama di Windows). Evaluasi 1.000 soal test: Syntax 98,5% · EM 72,8% · **EX 81,9%** (versi HF Colab: 80,8%), jadi quantization **tidak** menurunkan akurasi. Rata-rata 1,2 detik per soal.
>
> Versi lain dibuat dengan langkah yang sama, misalnya v2: `merge_adapter.py --adapter ...-lora-v2 --out models/merged-v2`, konversi ke `models/chat2sql-v2-f16.gguf`, `make_modelfile.py --gguf chat2sql-v2-f16.gguf --out models/Modelfile.v2`, lalu `ollama create chat2sql-v2 -q q4_K_M -f models/Modelfile.v2`.

**Selesai jika:** `ollama run chat2sql` menjawab dengan SQL yang benar dan EX versi GGUF mendekati versi Colab. ✅

---

## Fase 9: Demo "Database Copilot" dengan Gradio (±1 hari)

**Tujuan:** aplikasi web sederhana yang bisa ditunjukkan ke orang lain.

Fitur minimal `app/app.py`:
- [x] Pilihan database: `ecommerce.db` (default), atau upload file `.db` sendiri.
- [x] Panel skema: tampilkan `CREATE TABLE` yang dibaca otomatis dari `sqlite_master`.
- [x] Kotak pertanyaan → panggil Ollama `chat2sql` → tampilkan **query SQL** (`gr.Code(language="sql")`).
- [x] Jalankan query lewat **guardrail dan koneksi read-only** dari `execution_evaluator.py`, lalu tampilkan **tabel hasil** (`gr.Dataframe`, batasi misalnya 100 baris).
- [x] Pesan error yang ramah: "Query ditolak karena bukan SELECT" atau "Query error: …".
- [x] Beberapa tombol contoh pertanyaan supaya demo cepat dicoba.
- [x] Jalankan dengan `python app/app.py`, lalu buka `http://localhost:7860`.

> 📝 **Hasil Fase 9:** `python app/app.py` → `http://localhost:7860` (pakai `.venv`, Ollama harus menyala).
> - **Database:** 🛒 E-commerce Indonesia, 🎌 Koleksi Anime (`src/anime_db.py`: studio, anime, karakter, tontonan; skor bersifat ilustrasi), atau upload file SQLite sendiri. Database contoh dibuat otomatis saat app dijalankan.
> - **Model:** `chat2sql-v3` (default) atau model dasar `qwen2.5:1.5b`, sehingga keduanya bisa dibandingkan langsung.
> - **SQL bisa diedit** lalu dijalankan ulang, tetap lewat guardrail. `DELETE`/`DROP` ditolak dengan pesan ramah, baik dari model maupun dari ketikan pengguna.
> - **Eksperimen "contoh nilai kolom"** (`value_hints()` di `execution_evaluator.py`): nilai kolom teks yang pilihannya sedikit ditempel setelah skema (`-- transaksi.status: 'Dibatalkan', 'Dikirim', 'Selesai'`). Di 40 soal e-commerce fitur ini **tidak** menaikkan akurasi (v3: 52,5% → 52,5%; dasar: 65% → 57,5%; `eval_ecommerce.py --values`). Ejaan nilai memang jadi benar, tetapi format masukan yang belum pernah dilihat saat training membuat model lebih sering salah alias/JOIN. Karena itu fitur ini menjadi pilihan dengan default **mati**.
> - **Pertanyaan di luar topik** (ditemukan saat mencoba demo): model memaksakan SQL untuk "Siapa presiden Indonesia ke 7?" dan kadang menulis kode C++ untuk "buatkan kode C++". Perbaikannya ada dua. Pertama, output yang bukan SELECT/WITH ditolak (`looks_like_sql()`). Kedua, **penyaring relevansi** (`is_relevant()`, `qwen2.5:1.5b` menjawab YES/NO sebelum SQL dibuat). Diukur dengan `scripts/eval_relevance_gate.py`: 40/40 pertanyaan di luar topik tertangkap, 7/90 pertanyaan sah ikut ditolak, jadi penyaring bisa dimatikan lewat checkbox. Model fine-tuned tidak cocok sebagai penyaring (salah tolak 42/90), dan prompt yang lebih ketat malah lebih buruk (63/90). Dua contoh pertanyaan demo diganti: satu ikut ditolak penyaring, satu dijawab salah oleh model.
> - **Alur bertahap dengan rewriter** (ide pengguna setelah "coba join tabel studio dan anime" gagal di semua model). Tab demo baru: masukan → ① `qwen3.5:9b` menulis ulang jadi pertanyaan bahasa Inggris yang jelas → ② model SQL → ③ jalankan, dan setiap tahap bisa diedit. Tanpa contoh few-shot, `qwen3.5:9b` sering langsung menulis SQL; dengan 4 contoh (skema dosen/kelas yang berbeda dari data uji), 0/44 output berupa SQL. Hasil 40 soal e-commerce (`--rewrite qwen3.5:9b`): ID chat2sql-v3 52,5→65%, dasar 65→75%; EN chat2sql-v3 70→60%, dasar 75→67,5%. Kesimpulan: menulis ulang membantu masukan Indonesia/berantakan, tetapi merugikan pertanyaan Inggris yang sudah rapi. ±5 detik per pertanyaan.
> - Logika app diuji di `tests/test_app.py` (total 50 tes; `pytest` sekarang hanya membaca folder `tests/` lewat `pytest.ini`).

**Selesai jika:** kamu bisa mengetik pertanyaan bahasa Indonesia dan melihat SQL serta tabel hasilnya.

---

## Fase 10: Dokumentasi dan Penutupan (±3–4 jam)

- [x] `README.md`: penjelasan proyek, cara instalasi, cara menjalankan demo, **tabel hasil evaluasi** (baseline vs fine-tuned vs GGUF, dataset uji dan soal Indonesia), dan keterbatasan.
- [ ] Contoh screenshot demo (ambil sendiri dari browser, simpan di `docs/demo.png`, lalu tautkan di README).
- [x] `requirements.txt` dengan versi yang dikunci, dan `requirements-export.txt` untuk merge/GGUF (torch). Library Colab dicatat terpisah.
- [x] Notebook 01 dan 02 dijalankan ulang dari atas ke bawah tanpa error (data yang dihasilkan identik). Notebook 03/04 diuji di CPU dan sudah dijalankan di Colab untuk v1–v3.
- [x] Centang checklist deliverables di bawah.

### Checklist deliverables (dari deskripsi proyek)
- [x] Notebook QLoRA fine-tuning dan `execution_evaluator.py`
- [x] Model GGUF siap pakai via Ollama (`models/chat2sql-v3-q4_k_m.gguf` + `models/Modelfile.v3`, Ollama `chat2sql-v3`)
- [x] Demo Gradio "Database Copilot" dengan query SQL dan pratinjau tabel hasil

> 📝 **Hasil Fase 10:**
> - `README.md` berisi semua tabel hasil, temuan *shortcut learning* v1→v3, cara kerja, instalasi (dua cara memasang model di Ollama, keduanya sudah diuji), dan keterbatasan.
> - `src/client.py` adalah klien **mandiri** (hanya butuh `requests`) untuk aplikasi lain, misalnya proyek MyAnimeList. Isinya prompt, format skema, guardrail, dan class `Chat2SQL`. Kesamaannya dengan kode asli dijaga oleh `tests/test_client.py` (total 71 tes).

---

## Fase 11 (Stretch Goal): SQL Percakapan Multi-turn

Hanya dikerjakan jika semua fase di atas selesai.

- [x] Ubah demo menjadi `gr.Chatbot` (tab **💬 Percakapan**). Simpan riwayat: pertanyaan sebelumnya dan **SQL sebelumnya**.
- [x] Untuk pertanyaan lanjutan, kirim prompt berisi skema, SQL sebelumnya, dan instruksi baru (pendekatan **B: edit SQL**).
- [x] Cara paling sederhana: andalkan kemampuan model apa adanya. Ditambah pendekatan **A: gabung pertanyaan**, yaitu `qwen3.5:9b` menggabungkan pertanyaan sebelumnya + lanjutan menjadi satu pertanyaan utuh. (Fine-tune ulang dengan data sintetis "SQL lama + perintah ubah → SQL baru" tidak dikerjakan.)
- [x] Buat 10–20 skenario uji percakapan dan nilai keberhasilannya: 15 percakapan, 35 giliran, 20 di antaranya lanjutan (`scripts/build_conversations.py` → `eval/conversations.jsonl`).

> 📝 **Hasil Fase 11** (`scripts/eval_conversations.py`). Giliran lanjutan memakai hasil model sendiri dari giliran sebelumnya, jadi kesalahan ikut terbawa seperti pada pengguna sungguhan.
>
> | Model SQL | Pendekatan | Giliran pertama | Giliran lanjutan | Percakapan sukses penuh |
> |---|---|---|---|---|
> | chat2sql-v3 | B: edit SQL | 10/15 | 10/20 | 6/15 |
> | chat2sql-v3 | A: gabung (qwen3.5:9b) | 10/15 | 8/20 | 4/15 |
> | qwen2.5:1.5b | B: edit SQL | 13/15 | 13/20 | 9/15 |
> | qwen2.5:1.5b | A: gabung (qwen3.5:9b) | 13/15 | **14/20** | **10/15** |
>
> - **Penggabungan oleh `qwen3.5:9b` hampir selalu tepat.** Ke-20 pertanyaan gabungan maknanya benar. Ada 3 yang cacat pada nilai teks: "action" tanpa kutip dan huruf kapital (giliran 9.1, lalu terbawa ke 9.2), dan `'Pendukung'` yang ikut diterjemahkan jadi "supporting" (13.1). Kesalahan terbanyak ada di model SQL 1,5B: chat2sql-v3 tetap suka menambah JOIN, menghilangkan kolom, atau salah memilih kolom (`provinsi` alih-alih `kota`).
> - **Edit SQL bekerja baik kalau SQL sebelumnya benar**, karena perubahannya kecil. Kalau SQL sebelumnya salah, kesalahannya terbawa, dan kadang hasilnya aneh (`genre = 'Kalau buatan Kyoto Animation?'`). Kelebihannya: cepat dan tanpa model besar.
> - Selisih antar pendekatan hanya 1–2 giliran, jadi keduanya disediakan di demo. Defaultnya A, karena pertanyaan hasil gabungan **ditampilkan** ("🧩 Dipahami sebagai: ..."), sehingga pengguna bisa melihat apakah kesalahannya ada di pemahaman atau di SQL.
> - Hanya SQL yang **berhasil dijalankan** yang menjadi dasar giliran berikutnya. Mengganti database atau menekan "🧹 Percakapan baru" mengosongkan riwayat.

---

## Ringkasan Jadwal (perkiraan untuk pemula, ±3–4 minggu santai)

| Minggu | Fase |
|---|---|
| 1 | Fase 1–3: lingkungan, data, evaluator (fondasi) |
| 2 | Fase 4–6: baseline, fine-tuning, evaluasi |
| 3 | Fase 7–9: studi kasus Indonesia, GGUF dan Ollama, demo |
| 4 | Fase 10–11: dokumentasi dan stretch goal |

## Tips Umum

1. **Mulai kecil, lalu perbesar.** Setiap langkah dicoba dulu dengan 10–100 data sebelum dijalankan pada seluruh data.
2. **Satu sumber kebenaran untuk prompt** (`src/prompt.py`). Jangan menyalin-tempel prompt ke banyak tempat.
3. **Simpan semua hasil** (prediksi, metrik) ke file, jangan hanya dicetak di layar.
4. **Catat setiap eksperimen**: tanggal, pengaturan, dan hasil EX. Ini bahan cerita yang berharga di laporan akhir.
5. **Kalau error, baca pesan error dari baris paling bawah.** Biasanya penyebab utamanya ada di situ.
6. Kalau buntu, minta bantuan dengan menyebutkan fase dan langkahnya, misalnya *"bantu aku di Fase 3.2"*.
