"""Fase 9 — Demo "Database Copilot".

Ketik pertanyaan dalam bahasa sehari-hari → model membuat query SQL →
query dijalankan dengan aman (hanya-baca) → tabel hasilnya ditampilkan.

Syarat: Ollama menyala dengan model chat2sql-v3 (Fase 8) dan/atau qwen2.5:1.5b.
    python app/app.py        → buka http://localhost:7860
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import gradio as gr
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from anime_db import DEFAULT_PATH as ANIME_DB, create_anime_db  # noqa: E402
from ecommerce_db import DEFAULT_PATH as ECOMMERCE_DB, create_ecommerce_db  # noqa: E402
from execution_evaluator import QueryError, open_readonly, read_schema, run_query  # noqa: E402
from inference import GATE_MODEL, OLLAMA_URL, generate_sql, is_relevant, looks_like_sql  # noqa: E402

MAX_SHOW = 100          # baris maksimum yang ditampilkan di tabel
OFF_TOPIC = ("🤔 **Model tidak menghasilkan query SQL.** Database Copilot hanya bisa menjawab pertanyaan "
             "tentang isi database yang dipilih (lihat skema di kiri), bukan membuat kode program atau "
             "menjawab pengetahuan umum. Coba tanyakan sesuatu tentang datanya.")
NOT_RELEVANT = ("🤔 **Pertanyaan ini sepertinya tidak bisa dijawab dari database yang dipilih** "
                "(misalnya pengetahuan umum atau permintaan membuat kode), jadi SQL tidak dibuat. "
                "Kalau ini memang pertanyaan tentang datanya, matikan **Penyaring relevansi** lalu coba lagi.")
UPLOAD = "📁 Database saya (upload)"

DATABASES = {
    "🛒 E-commerce Indonesia": ECOMMERCE_DB,
    "🎌 Koleksi Anime": ANIME_DB,
}
EXAMPLES = {
    "🛒 E-commerce Indonesia": [
        "Ada berapa pelanggan yang tinggal di Jakarta?",
        "Apa 3 barang termahal?",
        "Berapa total pendapatan dari transaksi berstatus Selesai?",
        "Tampilkan jumlah transaksi untuk setiap metode pembayaran.",
        "Siapa 5 pelanggan dengan total belanja terbesar?",
        "Kota mana yang memiliki pelanggan paling banyak?",
    ],
    "🎌 Koleksi Anime": [
        "Anime apa saja yang dirilis tahun 2022?",
        "Anime dengan skor tertinggi apa?",
        "Tampilkan judul anime buatan studio MAPPA.",
        "Studio mana yang paling banyak membuat anime?",
        "Anime apa yang kuberi rating pribadi 10?",
        "Anime apa saja yang berstatus Rencana di daftar tontonan?",
    ],
}
MODEL_INFO = {
    "chat2sql-v3": "hasil fine-tuning QLoRA (v3)",
    "chat2sql-v2": "hasil fine-tuning QLoRA (v2)",
    "chat2sql": "hasil fine-tuning QLoRA (v1)",
    "qwen2.5:1.5b": "model dasar, tanpa fine-tuning",
}
PREFERRED = ["chat2sql-v3", "qwen2.5:1.5b", "chat2sql-v2", "chat2sql"]


# ============================================================================
# LOGIKA (tanpa UI, bisa diuji langsung)
# ============================================================================

def ensure_sample_dbs() -> None:
    """Buat database contoh kalau belum ada (file .db tidak disimpan di git)."""
    if not Path(ECOMMERCE_DB).exists():
        create_ecommerce_db()
    if not Path(ANIME_DB).exists():
        create_anime_db()


def list_models() -> list[str]:
    """Model Ollama yang relevan, urut sesuai PREFERRED. Kalau Ollama mati, pakai daftar default."""
    try:
        tags = requests.get(OLLAMA_URL.replace("/api/chat", "/api/tags"), timeout=3).json()
        names = {m["name"].removesuffix(":latest") for m in tags.get("models", [])}
        found = [m for m in PREFERRED if m in names]
        return found or PREFERRED[:2]
    except requests.RequestException:
        return PREFERRED[:2]


def pretty_schema(schema: str) -> str:
    """Satu CREATE TABLE per baris supaya enak dibaca."""
    return schema.replace("; CREATE TABLE", ";\nCREATE TABLE")


def to_dataframe(cols: list[str], rows: list[tuple]) -> pd.DataFrame:
    """Kolom bernama sama (mis. dua COUNT(*)) diberi akhiran supaya tabel tetap valid."""
    seen: dict[str, int] = {}
    names = []
    for c in cols:
        seen[c] = seen.get(c, 0) + 1
        names.append(c if seen[c] == 1 else f"{c} ({seen[c]})")
    return pd.DataFrame(rows, columns=names)


def execute(sql: str, db_path: str) -> tuple[pd.DataFrame | None, str]:
    """Jalankan SQL lewat guardrail + koneksi hanya-baca. Return (tabel, pesan status)."""
    if not sql or not sql.strip():
        return None, "⚠️ Belum ada query untuk dijalankan."
    conn = open_readonly(str(db_path))
    t0 = time.perf_counter()
    try:
        cols, rows = run_query(conn, sql, max_rows=MAX_SHOW + 1)
    except QueryError as e:
        msg = str(e)
        if msg.startswith("Ditolak guardrail"):
            return None, ("🛡️ **Query ditolak.** Demo ini hanya boleh *membaca* data (SELECT); "
                          f"perintah yang mengubah database diblokir. Alasan: {msg.split(': ', 1)[-1]}")
        return None, f"⚠️ **Query error:** `{msg}`. Coba ubah kalimat pertanyaan atau perbaiki SQL di atas."
    finally:
        conn.close()
    ms = (time.perf_counter() - t0) * 1000
    if not rows:
        return to_dataframe(cols, []), f"✅ Query berhasil dijalankan ({ms:.0f} ms), tetapi **tidak ada baris** yang cocok."
    shown = rows[:MAX_SHOW]
    more = f"{MAX_SHOW} baris pertama (hasil lebih dari {MAX_SHOW})" if len(rows) > MAX_SHOW else f"{len(rows)} baris"
    return to_dataframe(cols, shown), f"✅ {more} · {ms:.0f} ms"


def ask(question: str, db_path: str, model: str, with_values: bool = False, gate: bool = False):
    """Pertanyaan → [penyaring relevansi] → SQL (model) → hasil. Return (sql, tabel, pesan status)."""
    if not question or not question.strip():
        return "", None, "⚠️ Tulis pertanyaan dulu."
    if gate and not is_relevant(read_schema(str(db_path)), question.strip()):
        return "", None, NOT_RELEVANT
    schema = read_schema(str(db_path), with_values=with_values)
    t0 = time.perf_counter()
    try:
        sql, raw = generate_sql(schema, question.strip(), model=model)
    except requests.ConnectionError:
        return "", None, ("🔌 **Tidak bisa menghubungi Ollama.** Pastikan aplikasi Ollama menyala "
                          "(`ollama serve`) lalu coba lagi.")
    except requests.HTTPError as e:
        return "", None, f"🔌 **Ollama mengembalikan error:** `{e}`. Apakah model `{model}` sudah dibuat?"
    gen_s = time.perf_counter() - t0
    if not looks_like_sql(sql):
        return "", None, OFF_TOPIC
    df, status = execute(sql, db_path)
    return sql, df, f"{status} · model {gen_s:.1f} detik"


# ============================================================================
# TAMPILAN (Gradio)
# ============================================================================

def db_path_for(choice: str, upload: str | None) -> str | None:
    if choice == UPLOAD:
        return upload
    return str(DATABASES[choice])


def on_database_change(choice: str, upload: str | None):
    """Dipanggil saat pilihan database / file upload berubah."""
    path = db_path_for(choice, upload)
    examples = EXAMPLES.get(choice, [])
    show_upload = gr.update(visible=choice == UPLOAD)
    ex_update = gr.update(samples=[[q] for q in examples], visible=bool(examples))
    if not path:
        return path, "-- Upload file database SQLite (.db / .sqlite) di atas.", show_upload, ex_update, None, ""
    try:
        schema = pretty_schema(read_schema(path))
    except Exception as e:  # file rusak / bukan SQLite
        return None, f"-- Gagal membaca database: {e}", show_upload, ex_update, None, ""
    if not schema:
        return None, "-- Database tidak berisi tabel.", show_upload, ex_update, None, ""
    return path, schema, show_upload, ex_update, None, ""


def build_ui() -> gr.Blocks:
    models = list_models()
    first_db = next(iter(DATABASES))

    with gr.Blocks(title="Database Copilot") as demo:
        db_state = gr.State(str(DATABASES[first_db]))

        gr.Markdown(
            "# 🧭 Database Copilot\n"
            "Tanya database dengan bahasa sehari-hari. Model membuat **query SQL**, lalu query "
            "dijalankan secara **hanya-baca** dan hasilnya ditampilkan sebagai tabel."
        )
        with gr.Row():
            with gr.Column(scale=1, min_width=300):
                db_choice = gr.Radio(list(DATABASES) + [UPLOAD], value=first_db, label="Database")
                upload = gr.File(label="File SQLite", file_types=[".db", ".sqlite", ".sqlite3"],
                                 type="filepath", visible=False)
                model = gr.Dropdown(
                    choices=[(f"{m} — {MODEL_INFO.get(m, '')}", m) for m in models],
                    value=models[0], label="Model",
                )
                gate = gr.Checkbox(
                    value=True, label="Penyaring relevansi",
                    info=f"Sebelum membuat SQL, {GATE_MODEL} memeriksa apakah pertanyaan bisa dijawab dari "
                         "database ini (menolak mis. \"Siapa presiden Indonesia?\"). Kadang ikut menolak "
                         "pertanyaan sah (±8%); matikan jika itu terjadi.",
                )
                with_values = gr.Checkbox(
                    value=False, label="Sertakan contoh nilai kolom (eksperimen)",
                    info="Mengirim nilai kolom teks (mis. status, kategori) ke model. Di uji 40 soal, "
                         "fitur ini tidak menaikkan akurasi, jadi defaultnya mati.",
                )
                schema_box = gr.Code(pretty_schema(read_schema(str(DATABASES[first_db]))),
                                     language="sql", label="Skema database", interactive=False,
                                     max_lines=18, wrap_lines=True)

            with gr.Column(scale=2):
                question = gr.Textbox(label="Pertanyaan", lines=2, placeholder="Contoh: Ada berapa pelanggan di Jakarta?")
                examples = gr.Dataset(components=[question], samples=[[q] for q in EXAMPLES[first_db]],
                                      label="Contoh pertanyaan (klik untuk memakai)")
                ask_btn = gr.Button("Buat SQL & jalankan", variant="primary")
                sql_box = gr.Code(language="sql", label="Query SQL (boleh diedit, lalu jalankan ulang)",
                                  interactive=True, wrap_lines=True)
                run_btn = gr.Button("▶ Jalankan SQL ini", size="sm")
                status = gr.Markdown()
                result = gr.Dataframe(label="Hasil", interactive=False, wrap=True, max_height=420)

        gr.Markdown(
            "<small>🛡️ Pengaman dua lapis: teks query diperiksa (hanya SELECT, satu perintah), "
            "lalu SQLite dibuka dalam mode hanya-baca dengan *authorizer* yang menolak operasi tulis. "
            f"Batas waktu 2 detik, maksimal {MAX_SHOW} baris ditampilkan.</small>"
        )

        db_outputs = [db_state, schema_box, upload, examples, result, status]
        db_choice.change(on_database_change, [db_choice, upload], db_outputs)
        upload.change(on_database_change, [db_choice, upload], db_outputs)
        examples.click(lambda s: s[0], examples, question)

        def _ask(q, path, m, v, g):
            if not path:
                return "", None, "⚠️ Pilih atau upload database dulu."
            return ask(q, path, m, v, g)

        def _run(sql, path):
            if not path:
                return None, "⚠️ Pilih atau upload database dulu."
            return execute(sql, path)

        ask_inputs = [question, db_state, model, with_values, gate]
        ask_btn.click(_ask, ask_inputs, [sql_box, result, status])
        question.submit(_ask, ask_inputs, [sql_box, result, status])
        run_btn.click(_run, [sql_box, db_state], [result, status])
    return demo


if __name__ == "__main__":
    ensure_sample_dbs()
    build_ui().launch(server_name="127.0.0.1", server_port=7860, theme=gr.themes.Soft())
