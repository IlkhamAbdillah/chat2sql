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
from inference import (  # noqa: E402
    GATE_MODEL, NOT_ANSWERABLE, OLLAMA_URL, REWRITE_MODEL,
    generate_sql, is_relevant, looks_like_sql, rewrite_question,
)
from conversation import followup_sql  # noqa: E402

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
APPROACHES = {   # label di demo → pendekatan di src/conversation.py (diukur oleh scripts/eval_conversations.py)
    "Gabung pertanyaan (qwen3.5:9b, ±5 detik)": "condense",
    "Edit SQL sebelumnya (cepat, tanpa model besar)": "edit",
}
REWRITERS = [REWRITE_MODEL, "qwen2.5:1.5b"]   # model penulis-ulang yang dicoba, urut prioritas
OLLAMA_DOWN = "🔌 **Tidak bisa menghubungi Ollama.** Pastikan aplikasi Ollama menyala (`ollama serve`) lalu coba lagi."


# ============================================================================
# LOGIKA (tanpa UI, bisa diuji langsung)
# ============================================================================

def ensure_sample_dbs() -> None:
    """Buat database contoh kalau belum ada (file .db tidak disimpan di git)."""
    if not Path(ECOMMERCE_DB).exists():
        create_ecommerce_db()
    if not Path(ANIME_DB).exists():
        create_anime_db()


def _ollama_models() -> set[str] | None:
    try:
        tags = requests.get(OLLAMA_URL.replace("/api/chat", "/api/tags"), timeout=3).json()
        return {m["name"].removesuffix(":latest") for m in tags.get("models", [])}
    except requests.RequestException:
        return None


def list_models() -> list[str]:
    """Model SQL yang ada di Ollama, urut sesuai PREFERRED. Kalau Ollama mati, pakai daftar default."""
    names = _ollama_models()
    found = [m for m in PREFERRED if names and m in names]
    return found or PREFERRED[:2]


def list_rewriters() -> list[str]:
    names = _ollama_models()
    found = [m for m in REWRITERS if names and m in names]
    return found or REWRITERS[:1]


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
        return "", None, OLLAMA_DOWN
    except requests.HTTPError as e:
        return "", None, f"🔌 **Ollama mengembalikan error:** `{e}`. Apakah model `{model}` sudah dibuat?"
    gen_s = time.perf_counter() - t0
    if not looks_like_sql(sql):
        return "", None, OFF_TOPIC
    df, status = execute(sql, db_path)
    return sql, df, f"{status} · model {gen_s:.1f} detik"


# --------------------------------------------------------- alur bertahap (rewrite → SQL → jalankan)

def step_rewrite(text: str, db_path: str, rewriter: str) -> tuple[str, str]:
    """Tahap 1: masukan bebas → pertanyaan rapi (bahasa Inggris). Return (pertanyaan, status)."""
    if not text or not text.strip():
        return "", "⚠️ Tulis masukan dulu."
    t0 = time.perf_counter()
    try:
        q = rewrite_question(read_schema(str(db_path)), text.strip(), model=rewriter)
    except requests.ConnectionError:
        return "", OLLAMA_DOWN
    except requests.HTTPError as e:
        return "", f"🔌 **Ollama mengembalikan error:** `{e}`. Apakah model `{rewriter}` sudah di-pull?"
    dt = time.perf_counter() - t0
    if q == NOT_ANSWERABLE or not q:
        return "", (f"🤔 **{rewriter}: permintaan ini tidak bisa dijawab dari database yang dipilih** "
                    f"({dt:.1f} detik). Kalau menurutmu bisa, tulis sendiri pertanyaannya di kotak tahap 2.")
    return q, f"✅ Ditulis ulang oleh `{rewriter}` dalam {dt:.1f} detik. Periksa/edit, lalu lanjut ke tahap 2."


def step_sql(question: str, db_path: str, model: str) -> tuple[str, str]:
    """Tahap 2: pertanyaan rapi → SQL (belum dijalankan). Return (sql, status)."""
    if not question or not question.strip():
        return "", "⚠️ Kotak pertanyaan tahap 2 masih kosong."
    t0 = time.perf_counter()
    try:
        sql, _ = generate_sql(read_schema(str(db_path)), question.strip(), model=model)
    except requests.ConnectionError:
        return "", OLLAMA_DOWN
    except requests.HTTPError as e:
        return "", f"🔌 **Ollama mengembalikan error:** `{e}`. Apakah model `{model}` sudah dibuat?"
    if not looks_like_sql(sql):
        return "", OFF_TOPIC
    return sql, f"✅ SQL dibuat oleh `{model}` dalam {time.perf_counter() - t0:.1f} detik. Lanjut ke tahap 3."


# --------------------------------------------------------- percakapan multi-turn (Fase 11)

def md_table(df: pd.DataFrame, max_rows: int = 10) -> str:
    """Tabel markdown kecil untuk ditampilkan di dalam chat."""
    if df is None or df.empty:
        return ""
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    lines = ["| " + " | ".join(esc(c) for c in df.columns) + " |",
             "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(esc(v) for v in row) + " |" for row in df.head(max_rows).itertuples(index=False)]
    if len(df) > max_rows:
        lines.append(f"\n*…dan {len(df) - max_rows} baris lagi (lihat tabel di bawah).*")
    return "\n".join(lines)


NOT_ABOUT_DB = ("🤔 Ini sepertinya bukan pertanyaan tentang database yang dipilih. "
                "Percakapan sebelumnya tetap tersimpan.")
KEPT_PREVIOUS = "_Percakapan tetap memakai query sebelumnya yang berhasil sebagai dasar._"


def chat_turn(message: str, state: dict, db_path: str, model: str, approach: str) -> dict:
    """Satu giliran percakapan, hasilnya terstruktur (dipakai Gradio dan web/server.py).

    state = {"question": pertanyaan utuh terakhir, "sql": SQL terakhir yang berhasil dijalankan}.
    Giliran pertama (state kosong) diperlakukan sebagai pertanyaan biasa.
    Return dict: error (pesan atau None), understood, sql, status, df, state.
    """
    state = dict(state or {})
    out = {"error": None, "understood": None, "sql": "", "status": "", "df": None, "state": state}
    schema = read_schema(str(db_path))
    try:
        if not state.get("sql"):
            sql, _ = generate_sql(schema, message.strip(), model=model)
            full_question = message.strip()
        else:
            sql, sent = followup_sql(schema, message.strip(), approach=approach, model=model,
                                     previous_question=state.get("question", ""), previous_sql=state["sql"])
            if sent == NOT_ANSWERABLE:
                return {**out, "error": NOT_ABOUT_DB}
            full_question = sent if approach == "condense" else message.strip()
            out["understood"] = sent if approach == "condense" else None
    except requests.ConnectionError:
        return {**out, "error": OLLAMA_DOWN}
    except requests.HTTPError as e:
        return {**out, "error": f"🔌 **Ollama mengembalikan error:** `{e}`"}
    if not looks_like_sql(sql):
        return {**out, "error": OFF_TOPIC, "understood": None}
    df, status = execute(sql, db_path)
    out.update(sql=sql, status=status, df=df)
    if df is not None:   # hanya SQL yang berhasil jadi dasar giliran berikutnya
        out["state"] = {"question": full_question, "sql": sql}
    return out


def chat_step(message: str, state: dict, db_path: str, model: str, approach: str):
    """Versi Gradio dari chat_turn. Return (balasan_markdown, state_baru, tabel)."""
    t = chat_turn(message, state, db_path, model, approach)
    if t["error"]:
        return t["error"], t["state"], None
    parts = []
    if t["understood"]:
        parts.append(f"🧩 *Dipahami sebagai:* {t['understood']}")
    parts += [f"```sql\n{t['sql']}\n```", t["status"]]
    parts.append(md_table(t["df"]) if t["df"] is not None else KEPT_PREVIOUS)
    return "\n\n".join(p for p in parts if p), t["state"], t["df"]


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

            with gr.Column(scale=2), gr.Tabs():
                with gr.Tab("⚡ Langsung"):
                    question = gr.Textbox(label="Pertanyaan", lines=2,
                                          placeholder="Contoh: Ada berapa pelanggan di Jakarta?")
                    examples = gr.Dataset(components=[question], samples=[[q] for q in EXAMPLES[first_db]],
                                          label="Contoh pertanyaan (klik untuk memakai)")
                    ask_btn = gr.Button("Buat SQL & jalankan", variant="primary")
                    sql_box = gr.Code(language="sql", label="Query SQL (boleh diedit, lalu jalankan ulang)",
                                      interactive=True, wrap_lines=True)
                    run_btn = gr.Button("▶ Jalankan SQL ini", size="sm")
                    status = gr.Markdown()
                    result = gr.Dataframe(label="Hasil", interactive=False, wrap=True, max_height=420)

                with gr.Tab("🔀 Alur bertahap (rewrite)"):
                    rewriters = list_rewriters()
                    gr.Markdown(
                        "Masukan bebas → **① model besar menulis ulang** jadi pertanyaan yang jelas → "
                        "**② model SQL** (pilihan *Model* di kiri) → **③ jalankan**. "
                        "Setiap hasil bisa dilihat dan diedit sebelum lanjut.\n\n"
                        "💡 Penulisan ulang paling membantu untuk masukan **berbahasa Indonesia atau berantakan** "
                        "(di 40 soal e-commerce: chat2sql-v3 52,5% → 65%, model dasar 65% → 75%). "
                        "Untuk pertanyaan yang sudah jelas dalam bahasa Inggris, tahap ① malah sedikit "
                        "menurunkan akurasi, jadi tulis langsung di kotak tahap ②. Tahap ① butuh ±5 detik."
                    )
                    with gr.Group():
                        f_input = gr.Textbox(label="Masukan bebas", lines=2,
                                             placeholder="Contoh: coba join tabel studio dan anime")
                        with gr.Row():
                            f_rewriter = gr.Dropdown(rewriters, value=rewriters[0], label="Model penulis-ulang",
                                                     scale=2)
                            f_rw_btn = gr.Button("① Tulis ulang", variant="primary", scale=1)
                    gr.Markdown("<div style='text-align:center;font-size:1.4em'>⬇</div>")
                    with gr.Group():
                        f_question = gr.Textbox(label="Pertanyaan hasil tulis ulang (boleh diedit)", lines=2)
                        f_rw_status = gr.Markdown()
                        f_sql_btn = gr.Button("② Buat SQL", variant="primary")
                    gr.Markdown("<div style='text-align:center;font-size:1.4em'>⬇</div>")
                    with gr.Group():
                        f_sql = gr.Code(language="sql", label="Query SQL (boleh diedit)", interactive=True,
                                        wrap_lines=True)
                        f_sql_status = gr.Markdown()
                        f_run_btn = gr.Button("③ Jalankan SQL", variant="primary")
                    gr.Markdown("<div style='text-align:center;font-size:1.4em'>⬇</div>")
                    f_status = gr.Markdown()
                    f_result = gr.Dataframe(label="Hasil", interactive=False, wrap=True, max_height=420)

                with gr.Tab("💬 Percakapan"):
                    gr.Markdown(
                        "Tanya, lalu lanjutkan dengan pertanyaan yang **mengubah query sebelumnya**, misalnya "
                        "*\"Tampilkan nama dan kota semua pelanggan.\"* → *\"Hanya yang dari Bandung.\"* → "
                        "*\"Urutkan berdasarkan nama.\"* Model SQL mengikuti pilihan *Model* di kiri."
                    )
                    c_approach = gr.Radio(list(APPROACHES), value=next(iter(APPROACHES)),
                                          label="Cara memahami pertanyaan lanjutan")
                    chatbot = gr.Chatbot(height=460, label="Percakapan")
                    with gr.Row():
                        c_input = gr.Textbox(show_label=False, scale=5,
                                             placeholder="Tulis pertanyaan atau pertanyaan lanjutan…")
                        c_send = gr.Button("Kirim", variant="primary", scale=1)
                    c_reset = gr.Button("🧹 Percakapan baru", size="sm")
                    c_result = gr.Dataframe(label="Tabel hasil terakhir (lengkap)", interactive=False, wrap=True,
                                            max_height=360)
                    chat_state = gr.State({})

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

        def _rewrite(text, path, rw):
            if not path:
                return "", "⚠️ Pilih atau upload database dulu.", "", "", None, ""
            q, st = step_rewrite(text, path, rw)
            return q, st, "", "", None, ""          # tahap berikutnya dikosongkan

        def _sql(q, path, m):
            if not path:
                return "", "⚠️ Pilih atau upload database dulu.", None, ""
            sql, st = step_sql(q, path, m)
            return sql, st, None, ""

        f_rw_btn.click(_rewrite, [f_input, db_state, f_rewriter],
                       [f_question, f_rw_status, f_sql, f_sql_status, f_result, f_status])
        f_input.submit(_rewrite, [f_input, db_state, f_rewriter],
                       [f_question, f_rw_status, f_sql, f_sql_status, f_result, f_status])
        f_sql_btn.click(_sql, [f_question, db_state, model], [f_sql, f_sql_status, f_result, f_status])
        f_run_btn.click(_run, [f_sql, db_state], [f_result, f_status])

        def _chat(msg, history, state, path, m, appr):
            history = list(history or [])
            if not msg or not msg.strip():
                return history, state, gr.update(), ""
            if not path:
                reply, state, df = "⚠️ Pilih atau upload database dulu.", state, None
            else:
                reply, state, df = chat_step(msg, state, path, m, APPROACHES[appr])
            history += [{"role": "user", "content": msg}, {"role": "assistant", "content": reply}]
            return history, state, (df if df is not None else gr.update()), ""

        chat_inputs = [c_input, chatbot, chat_state, db_state, model, c_approach]
        chat_outputs = [chatbot, chat_state, c_result, c_input]
        c_send.click(_chat, chat_inputs, chat_outputs)
        c_input.submit(_chat, chat_inputs, chat_outputs)
        reset = (lambda: ([], {}, None), None, [chatbot, chat_state, c_result])
        c_reset.click(*reset)
        db_choice.change(*reset)          # ganti database → percakapan dimulai ulang
        upload.change(*reset)
    return demo


if __name__ == "__main__":
    ensure_sample_dbs()
    build_ui().launch(server_name="127.0.0.1", server_port=7860, theme=gr.themes.Soft())
