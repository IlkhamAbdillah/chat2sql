"""Memanggil model lewat Ollama dan merapikan output-nya menjadi SQL murni.

Dipakai di:
  - Fase 4  : baseline (model dasar qwen2.5:1.5b)
  - Fase 8  : evaluasi ulang model GGUF (chat2sql)
  - Fase 9  : demo Gradio
"""

from __future__ import annotations

import re
import time

import requests

from prompt import build_messages

OLLAMA_URL = "http://localhost:11434/api/chat"


def extract_sql(text: str) -> str:
    """Ambil query SQL dari output model.

    Model sering menulis lebih dari sekadar SQL, misalnya:
        ```sql
        SELECT ...;
        ```
        This query selects ...
    Fungsi ini mengambil SQL-nya saja.
    """
    t = text.strip()

    # 1) Jika ada blok kode ```...```, ambil isi blok pertama
    m = re.search(r"```(?:sql|sqlite)?\s*\n?(.*?)```", t, re.S | re.I)
    if m:
        t = m.group(1).strip()

    # 2) Mulai dari kata SELECT/WITH pertama (buang "Here is the query:" dsb.)
    #    Prioritas: di awal baris → huruf besar → apa saja (supaya kata "select"
    #    di kalimat penjelasan tidak ikut terambil)
    m = (re.search(r"^\s*(SELECT|WITH)\b", t, re.I | re.M)
         or re.search(r"\b(SELECT|WITH)\b", t)
         or re.search(r"\b(SELECT|WITH)\b", t, re.I))
    if m:
        t = t[m.start():]

    # 3) Berhenti di titik koma pertama (di luar teks '...') atau baris kosong
    out, in_str = [], False
    for i, ch in enumerate(t):
        if ch == "'":
            in_str = not in_str
        if not in_str and (ch == ";" or t.startswith("\n\n", i)):
            break
        out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


_SQL_START_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.I)


def looks_like_sql(sql: str) -> bool:
    """Apakah output model berupa query SELECT/WITH?

    Untuk permintaan di luar topik ("buatkan kode C++"), model hasil fine-tuning
    kadang menulis kode bahasa lain. Kode itu tidak akan pernah dijalankan (guardrail
    menolaknya), tetapi lebih jujur memberi tahu pengguna bahwa ini bukan pertanyaan database.
    """
    return bool(_SQL_START_RE.match(sql or ""))


# Penyaring relevansi: model dasar ditanya dulu apakah pertanyaan bisa dijawab dari database.
# Diukur oleh scripts/eval_relevance_gate.py: 40/40 pertanyaan di luar topik tertangkap,
# 7/90 pertanyaan sah ikut ditolak (karena itu demo menyediakan tombol untuk mematikannya).
GATE_MODEL = "qwen2.5:1.5b"
GATE_SYSTEM = ("You decide whether a question can be answered by querying the given SQLite database. "
               "Answer only YES or NO.")
GATE_USER = ("Schema:\n{schema}\n\nQuestion: {question}\n\n"
             "Can this question be answered with a SQL query on this database? Answer YES or NO.")


def is_relevant(schema: str, question: str, model: str = GATE_MODEL, timeout: float = 60) -> bool:
    """True jika pertanyaan tampaknya bisa dijawab dari database ini.

    Model Text-to-SQL selalu memaksakan SQL, juga untuk "Siapa presiden Indonesia ke 7?"
    (→ SELECT nama FROM pelanggan WHERE ...). Penyaring ini mencegahnya.
    Kalau Ollama error, dianggap relevan (gagal-terbuka) supaya demo tetap jalan.
    """
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": GATE_SYSTEM},
                     {"role": "user", "content": GATE_USER.format(schema=schema, question=question)}],
        "stream": False,
        "options": {"temperature": 0, "num_predict": 3},
    }
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=timeout)
        resp.raise_for_status()
        return not resp.json()["message"]["content"].strip().upper().startswith("NO")
    except (requests.RequestException, KeyError, ValueError):
        return True


# Penulis-ulang (rewriter): model yang lebih besar merapikan masukan bebas menjadi pertanyaan
# berbahasa Inggris yang jelas, sesuai gaya data latih chat2sql. Diukur di eval_ecommerce.py --rewrite.
REWRITE_MODEL = "qwen3.5:9b"
NOT_ANSWERABLE = "NOT_ANSWERABLE"
REWRITE_SYSTEM = (
    "You turn a user's message into ONE clear English QUESTION about the data in a SQLite database. "
    "Another model will write the SQL, so you must NEVER write SQL.\n"
    "- Say which values/columns should be shown and keep every condition.\n"
    "- Keep text values exactly as written (original language and capitalization), in single quotes.\n"
    "- Write numbers as digits ('300 ribu' -> 300000, '1 juta' -> 1000000).\n"
    f"- If the message cannot be answered from the database, output exactly {NOT_ANSWERABLE}.\n"
    "Output only the question."
)
# Contoh (few-shot) memakai skema LAIN dari database uji, supaya tidak "mencontek".
# Tanpa contoh ini, qwen3.5:9b sering langsung menulis SQL walaupun dilarang.
_SHOT_SCHEMA = ("CREATE TABLE dosen (id_dosen INTEGER, nama VARCHAR, fakultas VARCHAR); "
                "CREATE TABLE kelas (id_kelas INTEGER, nama_kelas VARCHAR, id_dosen INTEGER, sks INTEGER)")
REWRITE_SHOTS = [
    ("gabungin tabel dosen sama kelas", "Show the name of each class and the name of the lecturer who teaches it."),
    ("fakultas mana aja yg dosennya lebih dari 5", "Which faculties have more than 5 lecturers?"),
    ("Berapa rata-rata sks kelas yang diajar dosen fakultas Teknik?",
     "What is the average sks of the classes taught by lecturers from the faculty 'Teknik'?"),
    ("Siapa penemu telepon?", NOT_ANSWERABLE),
]


def rewrite_question(schema: str, text: str, model: str = REWRITE_MODEL, timeout: float = 180) -> str:
    """Masukan bebas → satu pertanyaan bahasa Inggris yang jelas (atau NOT_ANSWERABLE)."""
    messages = [{"role": "system", "content": REWRITE_SYSTEM}]
    for user, answer in REWRITE_SHOTS:
        messages += [{"role": "user", "content": f"Schema:\n{_SHOT_SCHEMA}\n\nMessage: {user}"},
                     {"role": "assistant", "content": answer}]
    messages.append({"role": "user", "content": f"Schema:\n{schema}\n\nMessage: {text}"})
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,          # model "thinking" (mis. qwen3.x): langsung jawab, tanpa penalaran panjang
        "options": {"temperature": 0, "num_predict": 200},
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=timeout)
    resp.raise_for_status()
    out = resp.json()["message"]["content"]
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
    out = out.strip().strip('"').strip()
    return NOT_ANSWERABLE if NOT_ANSWERABLE in out else out.splitlines()[0].strip() if out else ""


def generate_sql(
    schema: str,
    question: str,
    model: str = "qwen2.5:1.5b",
    timeout: float = 120,
) -> tuple[str, str]:
    """Minta model membuat SQL. Return (sql_bersih, output_mentah).

    Kalau server Ollama sesekali error (misalnya 500), dicoba ulang sampai 3 kali.
    """
    payload = {
        "model": model,
        "messages": build_messages(schema, question),
        "stream": False,
        # temperature 0 → jawaban konsisten (tidak acak)
        # num_predict    → batasi panjang jawaban supaya model tidak "ngoceh"
        "options": {"temperature": 0, "num_predict": 256},
    }
    for attempt in range(3):
        try:
            resp = requests.post(OLLAMA_URL, json=payload, timeout=timeout)
            resp.raise_for_status()
            break
        except (requests.HTTPError, requests.ConnectionError):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    raw = resp.json()["message"]["content"]
    return extract_sql(raw), raw
