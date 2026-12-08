# Proyek 5: Spesialis Text-to-SQL dengan Engine Verifikasi Eksekusi

**Tingkat:** Menengah | **Modul:** 04 + 06

---

### A. Latar Belakang Masalah
Pengambilan data bisnis sering terhambat oleh keterbatasan kemampuan non-teknis dalam menulis query SQL yang kompleks. Chatbot umum sering menghasilkan query SQL yang sekilas benar secara sintaks, tetapi keliru dalam relasi tabel (`JOIN`) atau salah memilih fungsi agregasi. Proyek ini melatih model bahasa kecil menjadi spesialis Text-to-SQL dengan fitur andalan: **verifikasi eksekusi di database SQLite nyata**, memastikan query yang dihasilkan benar-benar mengembalikan data yang valid.

### B. Dataset Publik Terverifikasi
* **Nama & Sumber:** `sql-create-context` di Hugging Face ([https://huggingface.co/datasets/b-mc2/sql-create-context](https://huggingface.co/datasets/b-mc2/sql-create-context)).
* **Lisensi:** CC-BY 4.0.
* **Karakteristik:** 78.500+ pasang data yang terdiri dari skema tabel (`CREATE TABLE`), pertanyaan bahasa alami, dan query SQL ground-truth.

### C. Arsitektur & Pipeline Verifikasi
* **Model & Fine-Tuning:** QLoRA 4-bit pada `Qwen/Qwen2.5-1.5B-Instruct` menggunakan TRL `SFTTrainer` (subsample 15.000 data). Prompt mengombinasikan skema DDL dan instruksi pembuatan query SQL.
* **In-Memory SQLite Sandbox:** Setiap query prediksi dijalankan di memori SQLite sementara yang telah diisi data baris dummy.
* **Safety Guardrail (Read-Only):** Sistem memblokir perintah berbahaya seperti `DROP`, `DELETE`, `UPDATE`, `ALTER`, dan `INSERT` untuk menjamin keamanan database.

### D. Metode Evaluasi & Metrik Kuantitatif
* **Syntax Validity Rate:** Persentase query keluaran yang dapat dieksekusi tanpa syntax error di SQLite.
* **Exact Match (EM):** Persentase kecocokan string teks query prediksi vs query gold.
* **Execution Accuracy (EX):** Persentase kesetaraan hasil eksekusi (membandingkan baris dan nilai tabel hasil query prediksi vs query gold, tanpa bergantung urutan penulisan klausa).
* **Studi Kasus Skema Bisnis Indonesia:** Pengujian tambahan pada skema e-commerce lokal (tabel pelanggan, transaksi, barang) buatan sendiri yang telah diisi data realistis.

### E. Deliverables & Checklist Selesai
* [ ] Notebook QLoRA fine-tuning dan modul evaluasi eksekusi SQLite (`execution_evaluator.py`).
* [ ] Model adapter GGUF siap pakai via Ollama.
* [ ] Demo interaktif Gradio/Streamlit "Database Copilot" yang menampilkan query SQL beserta pratinjau tabel hasil eksekusinya.

### F. Stretch Goal (Nilai Tambah)
Mendukung interaksi percakapan multi-turn (*Conversational SQL*), di mana pengguna dapat mengajukan pertanyaan tindak lanjut yang memodifikasi query sebelumnya ("Tampilkan hanya yang di atas 10 juta rupiah").