# Chat2SQL: Spesialis Text-to-SQL dengan Verifikasi Eksekusi

Model bahasa kecil (**Qwen2.5-1.5B-Instruct**) yang di-fine-tune dengan **QLoRA 4-bit** untuk menerjemahkan pertanyaan bahasa sehari-hari menjadi query **SQLite**. Setiap query dinilai dengan cara **dijalankan** di database sungguhan, bukan sekadar dicocokkan teksnya, dan selalu lewat **guardrail hanya-baca**.

```
"Berapa total belanja semua pelanggan yang tinggal di Jakarta?"
        │  chat2sql-v3 (Ollama, GPU lokal, ±1 detik)
        ▼
SELECT SUM(T2.total_harga) FROM pelanggan AS T1 JOIN transaksi AS T2
  ON T1.id_pelanggan = T2.id_pelanggan WHERE T1.kota = 'Jakarta'
        │  guardrail (hanya SELECT) + SQLite mode read-only
        ▼
SUM(T2.total_harga)
50752000
```
(Output asli `python src/client.py eval/ecommerce.db "..."`.)

Deliverable:

| | Lokasi |
|---|---|
| Notebook QLoRA fine-tuning | [`notebooks/03_finetune_qlora.ipynb`](notebooks/03_finetune_qlora.ipynb) (Colab T4) |
| Modul evaluasi eksekusi | [`src/execution_evaluator.py`](src/execution_evaluator.py) |
| Model GGUF untuk Ollama | `models/chat2sql-v3-q4_k_m.gguf` (986 MB, tidak masuk git) + [`models/Modelfile.v3`](models/Modelfile.v3) |
| Adapter LoRA | Hugging Face: `IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora-v3` (juga `-lora`, `-lora-v2`) |
| Demo "Database Copilot" | [`app/app.py`](app/app.py) (Gradio) |
| Klien untuk aplikasi lain | [`src/client.py`](src/client.py) |

---

## Hasil

### 1. Benchmark: 1.000 soal test `sql-create-context`

Test set berisi 200 soal sulit (JOIN, GROUP BY, nested, set operation) + 800 soal mudah. Semua angka di bawah dari model **Q4_K_M lewat Ollama**, jadi format yang dibandingkan sama.

| Model | Syntax Validity | Exact Match | **Execution Accuracy** |
|---|---|---|---|
| `qwen2.5:1.5b` (dasar) | 94,1% | 50,0% | 60,4% |
| `chat2sql` (QLoRA v1) | 98,5% | 72,8% | **81,9%** |
| `chat2sql-v3` (QLoRA v3) | 97,1% | 67,1% | 78,3% |

EX per kategori:

| Kategori (n) | dasar | v1 | v3 |
|---|---|---|---|
| simple (601) | 72,4% | 88,2% | 85,5% |
| aggregate (199) | 48,2% | 74,9% | 71,9% |
| join (106) | 24,5% | 63,2% | 55,7% |
| group_by (41) | 65,9% | 87,8% | 80,5% |
| set_op (33) | 24,2% | 66,7% | 57,6% |
| nested (20) | 60,0% | 75,0% | 75,0% |

Quantization ke Q4_K_M **tidak** menurunkan akurasi: v1 versi HF fp16 di Colab mendapat EX 80,8%, versi Ollama Q4_K_M 81,9%.

### 2. Ketahanan: skema dengan tabel/kolom pengecoh (`test_noisy`)

Soal yang sama, tetapi skemanya diberi kolom dan tabel yang tidak relevan, seperti di database sungguhan.

| Model | EX |
|---|---|
| dasar (HF fp16) | 33,4% |
| v2 (HF fp16) | 73,2% |
| v3 (Ollama Q4_K_M) | **73,6%** |

### 3. Studi kasus: database e-commerce Indonesia

Database buatan sendiri ([`src/ecommerce_db.py`](src/ecommerce_db.py): 60 pelanggan, 30 barang, 400 transaksi) dan 40 soal tulisan tangan (14 mudah / 13 sedang / 13 sulit) dalam bahasa Indonesia dan Inggris ([`scripts/build_indo_questions.py`](scripts/build_indo_questions.py)). Dinilai dengan menjalankan query di database aslinya.

| Model (Ollama Q4_K_M) | EX Indonesia | EX Inggris |
|---|---|---|
| `qwen2.5:1.5b` (dasar) | **65,0%** | **75,0%** |
| `chat2sql` (v1) | 22,5% | 25,0% |
| `chat2sql-v2` | 45,0% | 57,5% |
| `chat2sql-v3` | 52,5% | 70,0% |

Catatan: 40 soal adalah sampel kecil, karena 1 soal = 2,5 poin.

### 4. Alur bertahap: masukan ditulis ulang dulu oleh model yang lebih besar

`qwen3.5:9b` (tanpa fine-tuning, prompt few-shot di [`src/inference.py`](src/inference.py)) mengubah masukan bebas menjadi satu pertanyaan bahasa Inggris yang jelas, lalu model 1,5B membuat SQL-nya. Diukur dengan `eval_ecommerce.py --rewrite qwen3.5:9b`:

| Model SQL | EX Indonesia: langsung → ditulis ulang | EX Inggris: langsung → ditulis ulang |
|---|---|---|
| `chat2sql-v3` | 52,5% → **65,0%** | 70,0% → 60,0% |
| `qwen2.5:1.5b` (dasar) | 65,0% → **75,0%** | 75,0% → 67,5% |

- Untuk soal **bahasa Indonesia**, penulisan ulang membantu kedua model. Kombinasi `qwen3.5:9b` + model dasar mendapat skor tertinggi di seluruh studi kasus (75%).
- Untuk soal **bahasa Inggris** yang sudah rapi, penulisan ulang malah merugikan. Makna kadang bergeser sedikit ("Which city" → "Which cities"), dan perubahan kecil pada kalimat bisa membuat model 1,5B menambah JOIN.
- Rewriter juga menolak permintaan di luar topik (`NOT_ANSWERABLE`) dan memahami perintah gaya programmer ("coba join tabel studio dan anime" → "Show the name of each studio and the title of its anime.").
- Biayanya ±5 detik per pertanyaan.
- Catatan: selisih 10 poin = 4 soal, jadi angka dari 40 soal ini masih kasar.

### 5. Percakapan multi-turn (stretch goal)

Pertanyaan lanjutan yang mengubah query sebelumnya ("Hanya yang dari Bandung.", "Urutkan dari skor tertinggi."). Diukur di 15 percakapan / 20 giliran lanjutan ([`scripts/eval_conversations.py`](scripts/eval_conversations.py)). Ada dua pendekatan ([`src/conversation.py`](src/conversation.py)):
- **A. Gabung:** `qwen3.5:9b` menggabungkan pertanyaan sebelumnya + lanjutan menjadi satu pertanyaan utuh.
- **B. Edit SQL:** model SQL diberi SQL sebelumnya + perintah perubahan.

| Model SQL | Pendekatan | Giliran lanjutan benar | Percakapan sukses penuh |
|---|---|---|---|
| `chat2sql-v3` | B: edit SQL | 10/20 | 6/15 |
| `chat2sql-v3` | A: gabung | 8/20 | 4/15 |
| `qwen2.5:1.5b` | B: edit SQL | 13/20 | 9/15 |
| `qwen2.5:1.5b` | A: gabung | **14/20** | **10/15** |

Ke-20 pertanyaan gabungan dari model 9B maknanya benar. Ada 3 yang cacat pada nilai teks: "action" tanpa kutip dan huruf kapital (dua giliran berturut-turut), dan `'Pendukung'` yang ikut diterjemahkan. Hambatan utamanya tetap model SQL 1,5B.

---

## Temuan utama: benchmark tinggi ≠ bagus di database sungguhan

Fine-tuning menaikkan EX benchmark dari 60% ke 82%, tetapi model v1 **runtuh** di database e-commerce (22,5%). Penyebabnya adalah *shortcut learning*: model mempelajari pola kebetulan di dataset, bukan maksud kita. Polanya ditemukan dan diperbaiki satu per satu:

| Versi | Pola kebetulan di data | Akibat pada model | Perbaikan |
|---|---|---|---|
| v1 | Skema hanya berisi tabel/kolom yang dipakai jawaban (100% soal multi-tabel memakai semua tabelnya) | Meng-JOIN **semua** tabel yang ada | v2: tambahkan tabel & kolom pengecoh ([`scripts/augment_schema.py`](scripts/augment_schema.py)) |
| v2 | Tabel pengecoh tidak pernah berbagi kolom kunci; setiap contoh JOIN selalu berbagi kunci | "Ada kunci yang sama → JOIN" (28 dari 56 soal satu tabel diberi JOIN tak perlu) | v3: tabel pengecoh *terhubung* lewat kunci yang tidak dipakai jawaban (`--version v3`) |
| v3 | Label WikiSQL banyak memakai huruf kecil; data latih seluruhnya bahasa Inggris | Nilai teks salah huruf (`'E-wallet'`), "300 ribu" → `300`, soal Indonesia ±17 poin lebih rendah | belum diperbaiki (lihat Keterbatasan) |

Pelajaran: **kemiripan data latih dengan penggunaan nyata lebih penting daripada jumlahnya**. Akurasi benchmark saja tidak cukup; uji selalu di data yang mirip pemakaian sebenarnya.

Eksperimen tambahan: menempelkan contoh nilai kolom teks ke skema (`-- transaksi.status: 'Dibatalkan', 'Dikirim', 'Selesai'`) memperbaiki ejaan nilai, tetapi format masukan yang belum pernah dilihat saat training membuat model lebih sering salah JOIN. Hasil bersihnya tidak naik (v3 52,5% → 52,5%; dasar 65% → 57,5%). Di demo, fitur ini tersedia sebagai pilihan dengan default mati.

---

## Cara kerja

```
dataset (b-mc2/sql-create-context, 78k)
  └─ notebook 01: bersihkan, gabungkan CREATE TABLE ganda, buang yang tak bisa dieksekusi
       └─ 15.000 train / 500 val / 1.000 test   (+ augmentasi v2/v3)
            └─ notebook 03 (Colab T4): QLoRA 4-bit, r=16, α=32, 1 epoch, completion-only loss
                 └─ adapter LoRA → Hugging Face
                      └─ merge (fp16) → GGUF f16 → ollama create -q q4_K_M → chat2sql-v3
                           ├─ evaluasi: generate_predictions.py, eval_ecommerce.py
                           └─ demo: app/app.py   /   aplikasi lain: src/client.py
```

**Prompt** (satu sumber: [`src/prompt.py`](src/prompt.py), dipakai di training, evaluasi, Modelfile, dan demo):
```
[system] You are a SQL expert. Given the database schema, write one SQLite query
         that answers the question. Output only the SQL.
[user]   Schema:
         CREATE TABLE pelanggan (id_pelanggan INTEGER, nama VARCHAR, ...); CREATE TABLE ...

         Question: Ada berapa pelanggan yang tinggal di Jakarta?
```

**Evaluator** ([`src/execution_evaluator.py`](src/execution_evaluator.py)):
- **Sandbox in-memory.** Dataset hanya berisi `CREATE TABLE` tanpa data, jadi setiap soal dibuatkan 3 database SQLite di memori berisi data dummy. Nilai literal dari query gold ikut disisipkan supaya kondisi `WHERE` punya baris yang cocok dan yang tidak cocok.
- **Execution Accuracy.** Hasil query prediksi vs gold dibandingkan sebagai multiset (berurutan hanya jika ada `ORDER BY`). Urutan kolom boleh berbeda, seperti evaluator resmi Spider, dan float dibulatkan 4 desimal. Prediksi dianggap benar hanya jika cocok di **ketiga** database.
- **Uji alat ukur** ([`scripts/sanity_check_evaluator.py`](scripts/sanity_check_evaluator.py)): gold vs gold = 100%. Query yang sengaja dirusak (MAX↔MIN, `>`↔`<`, kondisi dihapus) terdeteksi salah 91–98%.
- **Guardrail dua lapis.**
  1. `is_safe()` memeriksa teks: hanya satu perintah `SELECT`/`WITH`, tanpa komentar, tanpa `DROP`/`DELETE`/`UPDATE`/`ALTER`/`INSERT`/`ATTACH`/`PRAGMA`/dll.
  2. SQLite dibuka dalam mode hanya-baca dengan *authorizer* yang menolak semua operasi tulis.

  Ditambah batas waktu 2 detik.

---

## Instalasi

Butuh Python 3.12 dan [Ollama](https://ollama.com).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### Memasang model di Ollama

**Pilihan A: dari file GGUF yang sudah di-quantize** (kalau punya `models/chat2sql-v3-q4_k_m.gguf`):
```bash
python scripts/make_modelfile.py --gguf chat2sql-v3-q4_k_m.gguf --out models/Modelfile.v3-q4
cd models && ollama create chat2sql-v3 -f Modelfile.v3-q4
```

**Pilihan B: dari adapter di Hugging Face.** Butuh venv terpisah berisi torch, lihat [`requirements-export.txt`](requirements-export.txt):
```bash
python scripts/merge_adapter.py --adapter IlkhamAbdillah/qwen2.5-1.5b-chat2sql-lora-v3 --out models/merged-v3
python llama.cpp/convert_hf_to_gguf.py models/merged-v3 --outfile models/chat2sql-v3-f16.gguf --outtype f16
python scripts/make_modelfile.py --gguf chat2sql-v3-f16.gguf --out models/Modelfile.v3
cd models && ollama create chat2sql-v3 -q q4_K_M -f Modelfile.v3
```

Untuk pembanding, pasang juga model dasarnya: `ollama pull qwen2.5:1.5b`.

---

## Menjalankan

### Demo Database Copilot
```bash
.venv/bin/python app/app.py
```
Lalu buka http://localhost:7860. Fitur demo:
- **Database:** 🛒 E-commerce Indonesia, 🎌 Koleksi Anime ([`src/anime_db.py`](src/anime_db.py); skor bersifat ilustrasi), atau **upload file SQLite sendiri**.
- **Model:** `chat2sql-v3` atau model dasar, untuk perbandingan langsung.
- **Tab 🔀 Alur bertahap:** masukan bebas → ① ditulis ulang oleh `qwen3.5:9b` → ② model SQL → ③ jalankan. Hasil tiap tahap bisa dilihat dan diedit (`ollama pull qwen3.5:9b`).
- **Tab 💬 Percakapan:** pertanyaan lanjutan yang mengubah query sebelumnya, dengan pilihan pendekatan "gabung pertanyaan" atau "edit SQL".
- **Penyaring relevansi:** pertanyaan di luar topik ("Siapa presiden Indonesia?") ditolak sebelum SQL dibuat. Bisa dimatikan.
- **Hasil:** query SQL yang bisa diedit lalu dijalankan ulang, dan tabel hasil (maksimal 100 baris).
- **Keamanan:** perintah yang mengubah data ditolak dengan pesan 🛡️, baik dari model maupun ketikan pengguna.

### Chat2SQL Studio (frontend web + FastAPI)
Tampilan alternatif bergaya dashboard database (tema gelap, daftar tabel, SQL editor, grid hasil). Logikanya sama persis dengan demo Gradio, karena [`web/server.py`](web/server.py) memanggil fungsi di `app/app.py`.
```bash
.venv/bin/python web/server.py
```
Lalu buka http://localhost:8000. Isinya:
- **SQL Editor:** kotak tanya AI dengan mode *Langsung* atau *Rewrite dulu* (hasil tulis ulang bisa diedit), editor SQL dengan pewarnaan sintaks (Ctrl+Enter untuk menjalankan), dan grid hasil.
- **Table Editor:** klik tabel di panel kiri untuk melihat kolom, tipe, kunci utama, dan 100 baris pertama.
- **Diagram Skema:** kartu per tabel (kolom, tipe, kunci) dan garis relasi. FOREIGN KEY yang dideklarasikan digambar garis penuh. Kalau tidak ada, relasi ditebak dari nama kolom (mis. `anime.id_studio` → `studio.id_studio`) dan digambar putus-putus. Kartu bisa digeser dan di-zoom.
- **Percakapan:** chat multi-turn. Setiap jawaban berisi SQL, status, tabel, dan tombol "Buka di editor".
- **Panel kiri:** pilih database atau upload file SQLite, daftar tabel beserta jumlah baris, dan status Ollama.

API-nya juga bisa dipakai aplikasi lain. Dokumentasi otomatis tersedia di http://localhost:8000/docs.

| Endpoint | Fungsi |
|---|---|
| `GET /api/meta` | Daftar database, model, rewriter, status Ollama |
| `GET /api/schema/{db}` | Tabel, kolom, jumlah baris, relasi antartabel, contoh pertanyaan |
| `GET /api/table/{db}/{tabel}` | 100 baris pertama sebuah tabel |
| `POST /api/upload` | Upload file SQLite (maks. 50 MB, dihapus saat server dimulai ulang) |
| `POST /api/ask` | Pertanyaan → [penyaring] → SQL → hasil |
| `POST /api/rewrite`, `POST /api/generate` | Alur bertahap: tulis ulang, lalu buat SQL |
| `POST /api/run` | Jalankan SQL lewat guardrail hanya-baca |
| `POST /api/chat` | Satu giliran percakapan (state dikirim balik oleh klien) |

### Evaluasi
```bash
# 1.000 soal test (atau --data dataset/test_noisy.jsonl), lalu nilai dengan evaluate()
.venv/bin/python scripts/generate_predictions.py --model chat2sql-v3 --out eval/results/x_preds.jsonl
# 40 soal e-commerce (ID + EN), ringkasan di eval/results/ecommerce_eval.json
.venv/bin/python scripts/eval_ecommerce.py ollama --model chat2sql-v3 --name ollama_chat2sql_v3
```

### Melatih ulang
Upload folder proyek (atau `chat2sql_colab.zip`) ke Google Drive, buka `notebooks/03_finetune_qlora.ipynb` di Colab dengan runtime **T4 GPU**, pilih `DATA_VERSION`, lalu jalankan. Waktunya ±1 jam untuk 15.000 contoh. Evaluasi versi HF ada di `notebooks/04_evaluasi_finetune.ipynb`.

### Tes
```bash
.venv/bin/python -m pytest        # 109 tes: evaluator, guardrail, inference, demo, API web, klien
```

---

## Memakai model dari aplikasi lain

Model ini **tidak terikat ke satu database**. Aplikasi lain cukup memanggil Ollama (`http://localhost:11434`) dengan mengikuti tiga aturan berikut. Model hanya mengenal format yang dipakai saat training, jadi menyimpang dari aturan ini menurunkan akurasi.

1. **Format prompt sama persis:** system prompt di atas, lalu pesan user `"Schema:\n{skema}\n\nQuestion: {pertanyaan}"`. Gunakan `temperature 0`.
2. **Format skema ringkas:** `CREATE TABLE t (kolom TIPE, ...); CREATE TABLE ...` dalam satu baris, tanpa `PRIMARY KEY`, komentar, atau `FOREIGN KEY`.
3. **Jangan pernah menjalankan SQL dari model tanpa guardrail.** Pakai validasi teks dan koneksi hanya-baca.

Semua aturan itu sudah dikemas di **[`src/client.py`](src/client.py)**: satu file mandiri yang hanya butuh `requests`. Salin file itu ke proyekmu:

```python
from client import Chat2SQL, QueryError

c = Chat2SQL("anime.db")                  # model default: chat2sql-v3
try:
    sql, cols, rows = c.ask("Anime apa yang kuberi skor 10?")
except QueryError as e:
    print("Query ditolak / error:", e)
```

Atau langsung dari terminal: `python src/client.py anime.db "Anime apa yang kuberi skor 10?"`.
Kesamaan isi `client.py` dengan kode aslinya dijaga oleh `tests/test_client.py`.

---

## Keterbatasan

- **Model dasar masih lebih baik di database bisnis nyata berbahasa Indonesia** (65% vs 52,5%). Untuk skema seperti itu, model dasar adalah pilihan yang lebih aman saat ini. Model fine-tuned unggul di skema yang mirip data latih (78% vs 60%) dan di skema yang penuh pengecoh.
- **JOIN tak perlu** masih terjadi (18 dari 56 soal satu tabel, model dasar 12). Akibatnya hasil bisa diam-diam salah. Contoh: "anime buatan studio Bones" di-JOIN dengan tabel `tontonan`, sehingga anime yang belum ada di daftar tontonan hilang dari hasil. **Selalu periksa SQL-nya**; itu sebabnya demo menampilkan query, bukan hanya hasilnya.
- **Nilai teks harus persis sama** (`'Selesai'` ≠ `'selesai'`). Model tidak melihat isi tabel dan cenderung menulis huruf kecil (warisan label WikiSQL).
- **Bahasa Indonesia** ±17 poin lebih rendah daripada bahasa Inggris, karena seluruh data latih berbahasa Inggris. Angka seperti "300 ribu" sering salah dibaca.
- **Pertanyaan di luar topik.** Model Text-to-SQL selalu memaksakan SQL. Contohnya, "Siapa presiden Indonesia ke 7?" dijawab `SELECT nama FROM pelanggan WHERE ... provinsi = 'Indonesia'`, dan "buatkan kode C++" kadang dijawab dengan kode C++. Ada dua pengaman:
  1. **Penyaring relevansi** (`is_relevant()`, default menyala di demo): sebelum membuat SQL, `qwen2.5:1.5b` ditanya apakah pertanyaan bisa dijawab dari database itu. Hasil ukur ([`scripts/eval_relevance_gate.py`](scripts/eval_relevance_gate.py)): **40/40** pertanyaan di luar topik tertangkap, tetapi **7/90** pertanyaan sah ikut ditolak (misalnya "Berapa harga Kopi Arabika Gayo 250g?"). Karena itu penyaring ini bisa dimatikan lewat checkbox. Menambah ±0,3 detik per pertanyaan.
  2. **Output bukan SQL ditolak** (`looks_like_sql()`), jadi kode bahasa lain tidak pernah ditampilkan sebagai query.

  Perbaikan tuntasnya lewat training: tambahkan contoh pertanyaan di luar topik dengan jawaban penolakan.
- **Hanya SQLite** dan hanya query baca. Fungsi dialek lain (`YEAR()`, `NOW()`) tidak didukung SQLite.
- **Evaluasi e-commerce kecil** (40 soal) dan soal/gold-nya ditulis oleh satu pihak.
- Sebagian kesalahan di benchmark berasal dari **label gold WikiSQL yang keliru** (misalnya "rank of 8" → `rank > 8`).

**Arah perbaikan:**
- Beberapa ratus data latih berbahasa Indonesia dengan skema bisnis realistis (multi-tabel, nilai berhuruf kapital).
- Contoh nilai kolom yang **ikut dilatih**, bukan hanya ditempel saat inference.

---

## Struktur proyek

```
chat2sql/
├── app/app.py                  demo Gradio "Database Copilot"
├── web/server.py               API FastAPI + Chat2SQL Studio (web/static: HTML/CSS/JS)
├── dataset/                    data mentah + train/val/test (v1, v2, v3, test_noisy)
├── eval/
│   ├── indo_questions.jsonl    40 soal e-commerce (ID + EN)
│   ├── conversations.jsonl     15 skenario percakapan multi-turn
│   └── results/                semua prediksi & metrik (*.jsonl, *.json)
├── models/                     Modelfile (*.gguf, merged/ tidak masuk git)
├── notebooks/
│   ├── 01_eksplorasi_data.ipynb    pembersihan & pembagian data
│   ├── 02_baseline.ipynb           baseline model dasar + analisis kesalahan
│   ├── 03_finetune_qlora.ipynb     QLoRA di Colab
│   └── 04_evaluasi_finetune.ipynb  evaluasi HF base vs QLoRA di Colab
├── scripts/                    augmentasi, evaluasi, merge, Modelfile, builder notebook
├── src/
│   ├── prompt.py               satu-satunya template prompt
│   ├── execution_evaluator.py  sandbox, metrik, guardrail
│   ├── inference.py            panggilan Ollama + ekstraksi SQL
│   ├── client.py               klien mandiri untuk aplikasi lain
│   ├── conversation.py         percakapan multi-turn (Fase 11)
│   ├── data_utils.py, error_analysis.py
│   └── ecommerce_db.py, anime_db.py   database contoh
├── tests/                      pytest
├── plan.md                     catatan proyek per fase (log eksperimen lengkap)
├── requirements.txt            lingkungan lokal
└── requirements-export.txt     merge adapter & GGUF (torch, CPU)
```

Catatan eksperimen lengkap per fase, termasuk angka antara dan alasan setiap keputusan, ada di [`plan.md`](plan.md).

## Lisensi & atribusi

- Dataset: [`b-mc2/sql-create-context`](https://huggingface.co/datasets/b-mc2/sql-create-context) (CC-BY 4.0), turunan dari WikiSQL dan Spider.
- Model dasar: [`Qwen/Qwen2.5-1.5B-Instruct`](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct) (Apache 2.0).
